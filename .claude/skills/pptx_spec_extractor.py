"""Extract intent specs from rendered HTML.

Walks rendered HTML in Playwright and reverse-looks-up every visible
element's computed style against the library's `manifest.tokens`. Emits a
`templates/{lib}/pptx-specs/{slide_type}.json` file describing each shape
(text-frame / rect / image / object-list / line) in semantic-token form
suitable for both default-mode and BYO-mode PPTX injection.

Usage:
    python3 .claude/skills/pptx_spec_extractor.py \\
        --library consulting-style-bold \\
        --slide-type cover \\
        --out templates/consulting-style-bold/pptx-specs/cover.json

For all slide types in a library:
    python3 .claude/skills/pptx_spec_extractor.py \\
        --library consulting-style-bold --all

Design rationale: docs/superpowers/specs/2026-05-03-pptx-output-design.md §4.
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

sys.path.insert(0, str(Path(__file__).resolve().parent))

REPO_ROOT = Path(__file__).resolve().parents[2]
TEMPLATES_ROOT = REPO_ROOT / "templates"


# ---- Errors --------------------------------------------------------------

class UntokenizedValueError(Exception):
    """Raised when a computed CSS value can't be reverse-looked-up to a
    `manifest.tokens` entry. Identifies the offending field, the literal,
    and (where possible) the source element."""


class ExtractorError(Exception):
    """Generic config / IO error."""


# ---- Renderer reuse ------------------------------------------------------
#
# We need to load the exact same HTML the production PDF pipeline produces,
# but for a SINGLE page (the slide_type's sample page). render.py is the
# source of truth; rather than import it (it has CLI side effects on import-
# time inside main()), we replicate the small slice we need.

def _format_date(value, fmt: str = "%B %-d, %Y") -> str:
    """Mirror of render.format_date — kept here so this module is self-
    contained and won't be affected if render.py is reshuffled later."""
    from datetime import datetime
    if not value:
        return ""
    try:
        return datetime.strptime(value, "%Y-%m-%d").strftime(fmt)
    except (ValueError, TypeError):
        return str(value)


def _render_field(ctx, field):
    """Mirror of render.render_field for typed-field partials (table/image)."""
    from jinja2 import pass_context  # noqa: F401  (decorator applied below)
    from markupsafe import Markup
    if not isinstance(field, dict):
        return field
    ftype = field.get("type")
    if ftype not in ("table", "image"):
        return str(field)
    env = ctx.environment
    partial = env.get_template(f"_{ftype}.html")
    return Markup(partial.render(field=field))


# Re-decorate _render_field as a context-aware filter — done at class-import
# time below.
from jinja2 import pass_context  # noqa: E402

_render_field = pass_context(_render_field)


def _load_manifest(library: str) -> dict:
    p = TEMPLATES_ROOT / library / "manifest.json"
    if not p.exists():
        raise ExtractorError(f"library '{library}' not found — expected {p}")
    return json.loads(p.read_text(encoding="utf-8"))


def _load_sample_content(library: str) -> dict:
    """Load the library's `samples/content.json` so we have dummy content
    for every slide type the manifest declares."""
    p = TEMPLATES_ROOT / library / "samples" / "content.json"
    if not p.exists():
        raise ExtractorError(f"sample content missing for '{library}': {p}")
    return json.loads(p.read_text(encoding="utf-8"))


def _pick_sample_page(content: dict, slide_type: str) -> dict:
    """Pick the first page in `samples/content.json` whose slide_type
    matches. Raise if none — sample coverage is part of the library
    contract."""
    for page in content["pages"]:
        if page.get("slide_type") == slide_type:
            return page
    raise ExtractorError(
        f"sample content has no page with slide_type='{slide_type}' — "
        f"every slide_type in the manifest must have a sample"
    )


def _build_jinja_env(library: str) -> Environment:
    """Mirror of render.render_page_sections's env construction. Same
    filters, StrictUndefined, autoescape — so the HTML produced here is
    byte-equivalent to the production renderer for a single page."""
    tpl_dir = TEMPLATES_ROOT / library / "templates"
    env = Environment(
        loader=FileSystemLoader(str(tpl_dir)),
        autoescape=select_autoescape(enabled_extensions=("html",)),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["format_date"] = _format_date
    env.filters["render_field"] = _render_field
    return env


def _build_shell(section_html: str, library: str, manifest: dict) -> str:
    """Mirror of render.build_shell, but for a single section. Inlines all
    three CSS files and rewrites the relative font URLs in base.css to
    absolute file:// so Playwright can load them under file:// origin."""
    lib_dir = TEMPLATES_ROOT / library
    tokens_css = (lib_dir / "styles" / "tokens.css").read_text(encoding="utf-8")
    base_css = (lib_dir / "styles" / "base.css").read_text(encoding="utf-8")
    components_css = (lib_dir / "styles" / "components.css").read_text(encoding="utf-8")

    assets_url = (lib_dir / "assets").resolve().as_uri()
    base_css = base_css.replace('url("../assets/', f'url("{assets_url}/')
    base_css = base_css.replace("url('../assets/", f"url('{assets_url}/")

    page_w = manifest["page_size"]["width_px"]
    page_h = manifest["page_size"]["height_px"]
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        "<title>Spec extraction sample</title>\n"
        "<style>\n"
        f"@page {{ size: {page_w}px {page_h}px; margin: 0; }}\n"
        f"{tokens_css}\n{base_css}\n{components_css}\n"
        "</style>\n"
        "</head>\n"
        f"<body>\n{section_html}\n</body>\n"
        "</html>\n"
    )


def _render_sample_html(library: str, slide_type: str) -> str:
    """Render exactly one page of the library's sample content for the
    given slide_type, returning the same HTML the PDF renderer would have
    produced if it stopped at the body shell.

    Step 1 of the extraction pipeline.
    """
    manifest = _load_manifest(library)
    content = _load_sample_content(library)
    page = _pick_sample_page(content, slide_type)

    if slide_type not in manifest.get("slide_types", {}):
        raise ExtractorError(
            f"slide_type '{slide_type}' not declared in {library}/manifest.json"
        )
    template_file = manifest["slide_types"][slide_type]["template_file"]

    env = _build_jinja_env(library)
    tpl = env.get_template(template_file)

    assets_url = (TEMPLATES_ROOT / library / "assets").resolve().as_uri()
    section_html = tpl.render(
        page=page,
        meta=content["meta"],
        page_total=len(content["pages"]),
        manifest=manifest,
        assets_url=assets_url,
    )

    return _build_shell(section_html, library, manifest)


# ---- Reverse-resolvers (Tasks 3.3 / 3.4 / 3.5) ---------------------------
#
# Each resolver maps one computed-CSS value back onto a `manifest.tokens.*`
# entry. They are deliberately strict: the spec layer only ever talks in
# tokens, so any unmatched literal is a CSS-tokenization bug we want to
# surface early (per design §4.6). UntokenizedValueError carries the
# offending literal so the user sees exactly what failed.

import re

_RGB_RE = re.compile(
    r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)(?:\s*,\s*[^)]+)?\)"
)
_HEX_RE = re.compile(r"#?([0-9a-fA-F]{6})")


def _normalize_color_to_hex(value: str) -> str:
    """Accept `rgb(R, G, B)`, `rgba(R, G, B, A)`, or `#RRGGBB` /
    `RRGGBB` and return a 6-char uppercase hex string with no leading
    `#`. Alpha channel is ignored — PPTX shapes don't carry per-fill
    alpha in v1."""
    if not value:
        raise UntokenizedValueError(f"empty color literal")
    s = value.strip()
    m = _RGB_RE.match(s)
    if m:
        r, g, b = int(m.group(1)), int(m.group(2)), int(m.group(3))
        return f"{r:02X}{g:02X}{b:02X}"
    m = _HEX_RE.fullmatch(s)
    if m:
        return m.group(1).upper()
    raise UntokenizedValueError(
        f"could not parse color literal: {value!r}"
    )


def _hex_to_rgb(hex6: str) -> tuple[int, int, int]:
    return int(hex6[0:2], 16), int(hex6[2:4], 16), int(hex6[4:6], 16)


def _delta_e_cie76(c1: str, c2: str) -> float:
    """Tiny inline CIE76 ΔE — small detour through Lab via standard
    sRGB→XYZ→Lab. We avoid pulling scipy/colormath; one helper is
    cheaper than the dependency. Inputs are 6-char uppercase hex."""
    def srgb_to_lin(u: float) -> float:
        u /= 255.0
        return u / 12.92 if u <= 0.04045 else ((u + 0.055) / 1.055) ** 2.4

    def f_lab(t: float) -> float:
        eps = 216 / 24389
        kap = 24389 / 27
        return t ** (1 / 3) if t > eps else (kap * t + 16) / 116

    def to_lab(hex6: str) -> tuple[float, float, float]:
        r, g, b = (srgb_to_lin(v) for v in _hex_to_rgb(hex6))
        # D65 reference white, sRGB matrix (Bradford).
        x = (0.4124564 * r + 0.3575761 * g + 0.1804375 * b) / 0.95047
        y = (0.2126729 * r + 0.7151522 * g + 0.0721750 * b) / 1.00000
        z = (0.0193339 * r + 0.1191920 * g + 0.9503041 * b) / 1.08883
        L = 116 * f_lab(y) - 16
        a = 500 * (f_lab(x) - f_lab(y))
        bb = 200 * (f_lab(y) - f_lab(z))
        return L, a, bb

    L1, a1, b1 = to_lab(c1)
    L2, a2, b2 = to_lab(c2)
    return ((L1 - L2) ** 2 + (a1 - a2) ** 2 + (b1 - b2) ** 2) ** 0.5


def _resolve_color_to_token(
    css_value: str, manifest: dict, *, delta_e_threshold: float = 2.0
) -> str:
    """Reverse-look-up a computed CSS color (rgb/rgba/hex) against
    `manifest.tokens.color`. Returns the token name (e.g. ``accent``).
    Exact hex match wins; falls back to perceptual ΔE within
    `delta_e_threshold`. Raises `UntokenizedValueError` if nothing
    inside the threshold matches.

    Why ΔE rather than per-channel tolerance: Chromium's computed
    color readouts can drift by 1 in any channel due to gamma/sub-px
    rounding; CIE76 collapses that into a single perceptual number
    that's easier to reason about.
    """
    target = _normalize_color_to_hex(css_value)
    color_tokens: dict = manifest.get("tokens", {}).get("color", {})
    # Exact match first.
    for name, tok_hex in color_tokens.items():
        if _normalize_color_to_hex(tok_hex) == target:
            return name
    # ΔE pass.
    best_name = None
    best_de = float("inf")
    for name, tok_hex in color_tokens.items():
        de = _delta_e_cie76(target, _normalize_color_to_hex(tok_hex))
        if de < best_de:
            best_de = de
            best_name = name
    if best_name is not None and best_de < delta_e_threshold:
        return best_name
    raise UntokenizedValueError(
        f"color {target} (literal: {css_value!r}) not in manifest.tokens.color "
        f"— closest was {best_name} at ΔE={best_de:.2f}"
    )


# Class fragments that lean a Inter-using element toward `metadata` rather
# than `body` when the manifest defines both as the same family. The match
# is substring-based so .footer-zone, .footer-left, .cover-meta-label,
# .section-marker, .section-label, etc. all light up.
_METADATA_CLASS_HINTS = (
    "section-marker",
    "section-label",
    "footer",
    "metadata",
    "label",
)


def _parse_font_family_first(stack: str) -> str:
    """Return the first family in a CSS font-family stack, with quotes
    stripped: ``"Source Serif 4", Georgia, serif`` -> ``Source Serif 4``."""
    if not stack:
        return ""
    head = stack.split(",", 1)[0].strip()
    # Strip optional surrounding ' " or ` quotes.
    if len(head) >= 2 and head[0] in {'"', "'"} and head[-1] == head[0]:
        head = head[1:-1].strip()
    return head


def _resolve_font_to_token(
    css_value: str, manifest: dict, *, class_hints: list[str] | None = None
) -> str:
    """Look up a CSS font-family stack against `manifest.tokens.font`.

    Match is on the **first** family in the stack (the actually-resolved
    web font), case-insensitively. When multiple tokens share the same
    family (e.g. consulting-style-bold has both `body` and `metadata`
    pointing at "Inter"), `class_hints` disambiguates: if any hint
    fragment in `_METADATA_CLASS_HINTS` matches one of the element's
    class names, we return `metadata`; otherwise `body`.
    """
    primary = _parse_font_family_first(css_value)
    if not primary:
        raise UntokenizedValueError(f"empty font stack: {css_value!r}")
    primary_lc = primary.lower()
    font_tokens: dict = manifest.get("tokens", {}).get("font", {})
    matches = [
        name for name, fam in font_tokens.items()
        if fam.strip().lower() == primary_lc
    ]
    if not matches:
        raise UntokenizedValueError(
            f"font {primary!r} (stack: {css_value!r}) not in manifest.tokens.font"
        )
    if len(matches) == 1:
        return matches[0]
    # Multiple tokens point at the same family — disambiguate by class hint.
    hints_lc = [c.lower() for c in (class_hints or [])]
    if "metadata" in matches and any(
        any(frag in cls for frag in _METADATA_CLASS_HINTS) for cls in hints_lc
    ):
        return "metadata"
    # Default to `body` (the prose-text token) if it exists, else first.
    return "body" if "body" in matches else matches[0]


def _parse_px(value: str) -> float:
    """Parse `'18px'` → `18.0`. Returns NaN on parse failure (caller
    decides whether to halt)."""
    if not value:
        return float("nan")
    s = value.strip().lower()
    if s.endswith("px"):
        s = s[:-2]
    try:
        return float(s)
    except ValueError:
        return float("nan")


# Conversion factor: 1pt = 1.333... CSS px (96dpi vs. 72dpi). Match within
# half a point — Chromium can round font-size by ~0.5px in either direction
# when web fonts haven't fully laid out.
_PX_PER_PT = 96.0 / 72.0  # 1.333...
_SIZE_TOL_PT = 0.5


def _resolve_size_to_token(
    css_value: str, manifest: dict, *, tol_pt: float = _SIZE_TOL_PT
) -> tuple[str, float]:
    """Reverse-look-up a CSS font-size (`'NNpx'`) against
    `manifest.tokens.size_pt`. Returns ``(token_name, canonical_pt)``.
    The canonical pt comes from the manifest, not the raw division —
    that way two slightly-drifted readouts of the same intended size
    converge on the same emitted spec value.

    Raises `UntokenizedValueError` when no token is within `tol_pt`.
    """
    px = _parse_px(css_value)
    if px != px:  # NaN
        raise UntokenizedValueError(f"could not parse size: {css_value!r}")
    pt = px / _PX_PER_PT
    size_tokens: dict = manifest.get("tokens", {}).get("size_pt", {})
    best_name = None
    best_diff = float("inf")
    for name, tok_pt in size_tokens.items():
        diff = abs(float(tok_pt) - pt)
        if diff < best_diff:
            best_diff = diff
            best_name = name
    if best_name is not None and best_diff <= tol_pt:
        return best_name, float(size_tokens[best_name])
    raise UntokenizedValueError(
        f"size {pt:.2f}pt (literal: {css_value!r}) not in manifest.tokens.size_pt "
        f"— closest was {best_name} at diff={best_diff:.2f}pt"
    )


# ---- DOM walker (Task 3.2) ------------------------------------------------
#
# We load the rendered HTML in headless Chromium under file:// (the same
# discipline render.py uses to keep absolute font URLs valid), wait for
# `networkidle` AND `document.fonts.ready` (skipping the second causes
# fallback-font computed style readouts), then run a JS pass that walks
# every element in document order. For each visible element we capture:
#   - tag, classList, id, text  (text only for "leaf-ish" elements)
#   - bbox via getBoundingClientRect()
#   - computed style (font, color, backgroundColor, border-top, opacity,
#     display, position, z-index, textTransform, letterSpacing, lineHeight)
#
# Visibility filters (applied in JS, cheaper than round-tripping):
#   display: none, visibility: hidden, opacity: 0, area <= 0.

_DOM_WALK_JS = r"""
() => {
  const els = Array.from(document.body.querySelectorAll('*'));
  const out = [];
  for (const el of els) {
    const cs = window.getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden') continue;
    const opacity = parseFloat(cs.opacity || '1');
    if (!isFinite(opacity) || opacity <= 0) continue;

    const r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) continue;

    // Leaf-ish text: only count textContent if no element-children OR all
    // children are inline (e.g. <span> inside <p>). For consistency with
    // PPTX text frames (one shape per "text region"), prefer the deepest
    // node that owns the run.
    let text = '';
    const hasElChildren = el.children && el.children.length > 0;
    if (!hasElChildren) {
      text = (el.textContent || '').trim();
    } else {
      // If every child is an inline-level element with no nested element
      // children, treat this as a leaf (e.g. <p>foo <em>bar</em></p>).
      let allInlineLeaves = true;
      for (const c of el.children) {
        const ccs = window.getComputedStyle(c);
        if (!['inline', 'inline-block'].includes(ccs.display)) {
          allInlineLeaves = false; break;
        }
        if (c.children && c.children.length > 0) { allInlineLeaves = false; break; }
      }
      if (allInlineLeaves) text = (el.textContent || '').trim();
    }

    out.push({
      tag: el.tagName.toLowerCase(),
      id: el.id || '',
      classList: Array.from(el.classList || []),
      text: text,
      bbox: { x: r.x, y: r.y, w: r.width, h: r.height },
      computed: {
        color: cs.color,
        backgroundColor: cs.backgroundColor,
        font: {
          family: cs.fontFamily,
          size: cs.fontSize,
          weight: cs.fontWeight,
          style: cs.fontStyle,
          letterSpacing: cs.letterSpacing,
          lineHeight: cs.lineHeight,
          textTransform: cs.textTransform,
        },
        border: {
          topWidth: cs.borderTopWidth,
          topColor: cs.borderTopColor,
          topStyle: cs.borderTopStyle,
          leftWidth: cs.borderLeftWidth,
          leftColor: cs.borderLeftColor,
          leftStyle: cs.borderLeftStyle,
          radius: cs.borderTopLeftRadius,
        },
        opacity: cs.opacity,
        display: cs.display,
        position: cs.position,
        zIndex: cs.zIndex,
        gridTemplateColumns: cs.gridTemplateColumns || '',
      },
    });
  }
  return out;
}
"""


def _walk_dom(html: str, viewport: dict) -> list[dict]:
    """Load the HTML in headless Chromium and return a flat list of every
    visible element with its bbox + computed style. Each entry has the
    shape documented in `_DOM_WALK_JS`.

    The `viewport` dict must carry `w` and `h` in CSS px — the same numbers
    `manifest.page_size.{width_px,height_px}` use, so the bboxes line up
    with the spec's `rect_px` units 1:1.
    """
    # Lazy-import Playwright so test files can fail-fast on simpler
    # checks without paying the import cost.
    from playwright.sync_api import sync_playwright

    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".html", delete=False, encoding="utf-8"
    ) as tmp:
        tmp.write(html)
        tmp_path = Path(tmp.name)

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            try:
                ctx = browser.new_context(
                    viewport={"width": int(viewport["w"]), "height": int(viewport["h"])}
                )
                page = ctx.new_page()
                page.goto(tmp_path.resolve().as_uri(), wait_until="networkidle")
                # Without this wait the computed font-family is the fallback
                # stack rather than the loaded web font — same trap render.py
                # documents.
                page.evaluate("() => document.fonts.ready")
                elements = page.evaluate(_DOM_WALK_JS)
            finally:
                browser.close()
    finally:
        tmp_path.unlink(missing_ok=True)

    return elements


# ---- Shape grouping + extract_spec orchestration (Task 3.6) --------------
#
# Walks the flat element list and emits one shape per visual element. The
# decision tree:
#
#   1. <img> → image shape (geometry only; populator embeds bytes later).
#   2. element classified as object-list container by the Task 3.7
#      heuristic → object-list shape; descendants skipped.
#   3. leaf-ish text element with non-empty text → text-frame shape.
#   4. element with opaque background-color and area >= 4 sq px → rect shape.
#   5. otherwise: structural container, skipped.
#
# `strict=True` (default) propagates UntokenizedValueError immediately. With
# `strict=False`, unresolved tokens are stored as None alongside the raw
# literal so a debugging hand-review can see what wasn't matched.

_TRANSPARENT = {
    "rgba(0, 0, 0, 0)", "rgba(0,0,0,0)", "transparent", ""
}


def _bbox_area(b: dict) -> float:
    return float(b.get("w", 0)) * float(b.get("h", 0))


def _is_inside(child: dict, parent: dict, *, slack: float = 0.5) -> bool:
    """Return True iff child's bbox is geometrically inside parent's bbox
    (allowing `slack` px of tolerance on each edge)."""
    cb, pb = child["bbox"], parent["bbox"]
    return (
        cb["x"] >= pb["x"] - slack
        and cb["y"] >= pb["y"] - slack
        and cb["x"] + cb["w"] <= pb["x"] + pb["w"] + slack
        and cb["y"] + cb["h"] <= pb["y"] + pb["h"] + slack
    )


def _try_resolve(fn, *args, strict: bool, fallback=None, **kwargs):
    """Run a resolver; on UntokenizedValueError, propagate if strict
    else return `fallback`."""
    try:
        return fn(*args, **kwargs)
    except UntokenizedValueError:
        if strict:
            raise
        return fallback


def _round_bbox(b: dict) -> dict:
    return {k: round(float(b[k]), 2) for k in ("x", "y", "w", "h")}


def _direct_children_indices(parent_idx: int, elements: list[dict]) -> list[int]:
    """Return indices of elements geometrically inside `parent_idx` that
    are not themselves contained within another non-parent ancestor in
    `elements`. Approximation: for each candidate-inside child, ensure no
    other inside-parent element strictly contains it. Cheap O(n^2) but
    n is small (~50 visible elements per slide)."""
    parent = elements[parent_idx]
    inside = [
        j for j, e in enumerate(elements)
        if j != parent_idx and _is_inside(e, parent)
    ]
    direct: list[int] = []
    for j in inside:
        ej = elements[j]
        nested = False
        for k in inside:
            if k == j:
                continue
            ek = elements[k]
            # ek strictly contains ej (and is itself inside parent).
            if (
                ek["bbox"]["w"] * ek["bbox"]["h"]
                > ej["bbox"]["w"] * ej["bbox"]["h"]
                and _is_inside(ej, ek)
            ):
                nested = True
                break
        if not nested:
            direct.append(j)
    return direct


def _detect_object_lists(elements: list[dict]) -> list[int]:
    """Detect repeating-tile containers. Heuristic:

      1. element's computed `display` is `grid` or `flex`;
      2. it has at least 2 direct children;
      3. those children all share at least one class name in common.

    Returns the indices of matching containers. Children of a detected
    container are never themselves detected (we walk top-down and skip
    descendants of an already-flagged list).

    The grid-template-columns track count, when present, is the
    authoritative `cols` value; the populator falls back to bbox-derived
    inference if it's empty/auto.
    """
    flagged: list[int] = []
    consumed: set[int] = set()
    for i, el in enumerate(elements):
        if i in consumed:
            continue
        display = (el.get("computed", {}).get("display") or "").lower()
        if display not in ("grid", "flex"):
            continue
        kids = _direct_children_indices(i, elements)
        if len(kids) < 2:
            continue
        # Direct children must share IDENTICAL class lists. This filters
        # out fixed-N composition patterns like the cover's meta-strip,
        # whose `cover-meta-firm` modifier on the middle item gives the
        # children different class lists despite sharing one class —
        # those are layout slots, not repeating tiles. True tile
        # containers (workstream `.tile`, phase-detail `.phase`, etc.)
        # produce children with identical class lists.
        kid_class_sets = [
            tuple(sorted(elements[k].get("classList") or [])) for k in kids
        ]
        if not kid_class_sets or len(set(kid_class_sets)) != 1:
            continue
        if not kid_class_sets[0]:  # all-empty class lists
            continue
        flagged.append(i)
        for k in kids:
            consumed.add(k)
    return flagged


def _enrich_object_list(shape: dict, parent: dict, kids_elements: list[dict],
                         manifest: dict, *, strict: bool) -> None:
    """Fill `layout` (cols, gap_px, max_items) and `item_template` from
    the detected children. Mutates `shape` in place.

    cols: prefer count of tracks in `gridTemplateColumns`; else 1.
    gap_px: derived from the bbox gap between adjacent children in the
            same row (cheap nearest-neighbour pass).
    item_template: shapes derived from the first child plus its
                    descendants, with rect_px rebased to (0, 0).
    """
    layout: dict = {"cols": 1, "gap_px": 0, "max_items": len(kids_elements)}
    grid_cols = parent["computed"].get("gridTemplateColumns") or ""
    if grid_cols and grid_cols not in ("none", "auto"):
        # `repeat()` would already be expanded by Chromium into
        # individual track widths.
        track_count = len([t for t in grid_cols.split() if t])
        if track_count >= 1:
            layout["cols"] = track_count
    else:
        # Bbox heuristic: how many children share the first row?
        first_row_y = kids_elements[0]["bbox"]["y"]
        same_row = sum(
            1 for k in kids_elements
            if abs(k["bbox"]["y"] - first_row_y) <= 4.0
        )
        if same_row >= 1:
            layout["cols"] = same_row
    # Gap: x-gap between first and second child on the same row.
    if len(kids_elements) >= 2:
        a, b = kids_elements[0], kids_elements[1]
        if abs(a["bbox"]["y"] - b["bbox"]["y"]) <= 4.0:
            gap = (b["bbox"]["x"]) - (a["bbox"]["x"] + a["bbox"]["w"])
            if gap > 0:
                layout["gap_px"] = round(gap, 2)
    shape["layout"] = layout

    # Use first child as the template. Build the item_template by
    # treating the child + its inside-shapes as a small DOM.
    template_elements = [kids_elements[0]]
    # No deeper nesting in the shipped templates' tile contents typically;
    # but we still walk the synthetic / rendered list. We can't easily
    # access the descendant elements here without re-walking; the caller
    # will provide them via `kids_elements` already filtered.
    item_template_shapes: list[dict] = []
    for el in template_elements:
        ts = _emit_text_frame(el, manifest, strict=strict)
        if ts is not None:
            item_template_shapes.append(ts)
            continue
        rs = _emit_rect(el, manifest, strict=strict)
        if rs is not None:
            item_template_shapes.append(rs)
    # Rebase rect_px so (0, 0) is the top-left of the first child — the
    # spec's item_template coordinates are local to the cell.
    base_x = kids_elements[0]["bbox"]["x"]
    base_y = kids_elements[0]["bbox"]["y"]
    for s in item_template_shapes:
        s["rect_px"] = {
            "x": round(s["rect_px"]["x"] - base_x, 2),
            "y": round(s["rect_px"]["y"] - base_y, 2),
            "w": s["rect_px"]["w"],
            "h": s["rect_px"]["h"],
        }
    shape["item_template"] = item_template_shapes


def _emit_text_frame(el: dict, manifest: dict, *, strict: bool) -> dict | None:
    text = (el.get("text") or "").strip()
    if not text:
        return None
    cs = el["computed"]
    classes = el.get("classList") or []
    color_token = _try_resolve(
        _resolve_color_to_token, cs.get("color"), manifest,
        strict=strict, fallback=None,
    )
    font_token = _try_resolve(
        _resolve_font_to_token, cs["font"]["family"], manifest,
        strict=strict, fallback=None, class_hints=classes,
    )
    size_res = _try_resolve(
        _resolve_size_to_token, cs["font"]["size"], manifest,
        strict=strict, fallback=None,
    )
    size_token = size_res[0] if isinstance(size_res, tuple) else None
    size_pt = size_res[1] if isinstance(size_res, tuple) else None

    text_block: dict = {
        "value": text,
        "color_token": color_token,
        "font_family_token": font_token,
        "size_token": size_token,
        "size_pt": size_pt,
    }
    # Capture style modifiers that PPTX cares about.
    weight = cs["font"].get("weight")
    if weight and weight not in ("400", "normal"):
        try:
            text_block["weight"] = int(weight)
        except (ValueError, TypeError):
            text_block["weight"] = weight
    if cs["font"].get("style") and cs["font"]["style"] != "normal":
        text_block["style"] = cs["font"]["style"]
    if cs["font"].get("textTransform") and cs["font"]["textTransform"] != "none":
        text_block["transform"] = cs["font"]["textTransform"]
    ls = cs["font"].get("letterSpacing", "")
    if ls and ls != "normal":
        # Letter-spacing is reported in px; convert to em via fontSize px.
        ls_px = _parse_px(ls)
        size_px = _parse_px(cs["font"].get("size", ""))
        if ls_px == ls_px and size_px and size_px > 0:
            text_block["letter_spacing_em"] = round(ls_px / size_px, 4)
    lh = cs["font"].get("lineHeight", "")
    if lh and lh != "normal":
        lh_px = _parse_px(lh)
        size_px = _parse_px(cs["font"].get("size", ""))
        if lh_px == lh_px and size_px and size_px > 0:
            text_block["leading_pct"] = round((lh_px / size_px) * 100, 1)

    # Attach class-derived semantic hint (e.g. cover-title, section-marker).
    semantic_id = el.get("id") or (classes[0] if classes else el.get("tag"))

    return {
        "id": semantic_id,
        "kind": "text-frame",
        "rect_px": _round_bbox(el["bbox"]),
        "text": text_block,
        "_classes": classes,
        "_tag": el.get("tag"),
    }


def _emit_rect(el: dict, manifest: dict, *, strict: bool) -> dict | None:
    bg = el["computed"].get("backgroundColor", "")
    if bg.strip() in _TRANSPARENT:
        return None
    if _bbox_area(el["bbox"]) < 4:
        return None
    fill_token = _try_resolve(
        _resolve_color_to_token, bg, manifest, strict=strict, fallback=None
    )
    classes = el.get("classList") or []
    return {
        "id": el.get("id") or (classes[0] if classes else el.get("tag")),
        "kind": "rect",
        "rect_px": _round_bbox(el["bbox"]),
        "fill_token": fill_token,
        "_classes": classes,
        "_tag": el.get("tag"),
    }


def _emit_image(el: dict) -> dict:
    classes = el.get("classList") or []
    return {
        "id": el.get("id") or (classes[0] if classes else el.get("tag")),
        "kind": "image",
        "rect_px": _round_bbox(el["bbox"]),
        "_classes": classes,
        "_tag": el.get("tag"),
    }


def _strip_internal_keys(shape: dict) -> dict:
    """Remove leading-underscore debug keys before serializing."""
    out = {k: v for k, v in shape.items() if not k.startswith("_")}
    if "item_template" in out and isinstance(out["item_template"], list):
        out["item_template"] = [_strip_internal_keys(s) for s in out["item_template"]]
    return out


def extract_spec(library: str, slide_type: str, *, strict: bool = True) -> dict:
    """Render the library's `slide_type` sample, walk the DOM, classify
    each visible element into a shape, and emit a JSON-serializable
    intent spec dict per design §4.

    `strict=True` (default) raises `UntokenizedValueError` on the first
    unresolved color / font / size literal. `strict=False` keeps going
    and stores `None` for unresolved tokens — useful only for hand
    debugging.
    """
    manifest = _load_manifest(library)
    page_w = manifest["page_size"]["width_px"]
    page_h = manifest["page_size"]["height_px"]
    html = _render_sample_html(library, slide_type)
    elements = _walk_dom(html, {"w": page_w, "h": page_h})

    # Object-list pass: mark which elements are list containers, plus the
    # set of descendants we should skip (their content lives under
    # `item_template` of the parent).
    list_indices = set(_detect_object_lists(elements))
    skipped: set[int] = set()
    list_kids: dict[int, list[int]] = {}
    for li in list_indices:
        # Direct children for the item template; all-descendants for
        # skip-tracking so deep nodes aren't double-emitted.
        list_kids[li] = _direct_children_indices(li, elements)
        for j, e in enumerate(elements):
            if j == li:
                continue
            if _is_inside(e, elements[li]):
                skipped.add(j)

    shapes: list[dict] = []
    for i, el in enumerate(elements):
        if i in skipped and i not in list_indices:
            continue
        if i in list_indices:
            ol_shape = {
                "id": el.get("id") or (el.get("classList") or [el.get("tag")])[0],
                "kind": "object-list",
                "rect_px": _round_bbox(el["bbox"]),
                "layout": {},
                "item_template": [],
                "_classes": el.get("classList") or [],
                "_tag": el.get("tag"),
            }
            kid_indices = list_kids.get(i, [])
            kids = [elements[k] for k in kid_indices]
            if kids:
                _enrich_object_list(
                    ol_shape, el, kids, manifest, strict=strict
                )
            shapes.append(ol_shape)
            continue
        tag = el.get("tag", "")
        if tag == "img":
            shapes.append(_emit_image(el))
            continue
        # Text frame takes precedence over rect when the element carries
        # a non-empty text payload — otherwise the same span would also
        # match the rect rule via its inherited transparent bg.
        text_shape = _emit_text_frame(el, manifest, strict=strict)
        if text_shape is not None:
            shapes.append(text_shape)
            continue
        rect_shape = _emit_rect(el, manifest, strict=strict)
        if rect_shape is not None:
            shapes.append(rect_shape)

    # Strip debug fields before returning.
    shapes_clean = [_strip_internal_keys(s) for s in shapes]
    return {
        "slide_type": slide_type,
        "library": library,
        "page_size_px": {"w": page_w, "h": page_h},
        "shapes": shapes_clean,
    }


# ---- Overrides merge (Task 3.8) ------------------------------------------
#
# Per-slide-type override files at
# `templates/{lib}/pptx-specs/{slide_type}.overrides.json` deep-merge on
# top of the extracted spec. Keys in the override win at any nesting
# depth; **arrays are replaced wholesale** rather than concatenated, so
# a one-line override that replaces e.g. `shapes` with a hand-curated
# list does the obvious thing.

def _deep_merge_overrides(base: dict, override: dict) -> dict:
    """Return a new dict with `override` deep-merged onto `base`. Mappings
    recurse; everything else (including lists) is replaced. Inputs are
    not mutated."""
    if not isinstance(base, dict) or not isinstance(override, dict):
        return override
    out: dict = {}
    keys = set(base.keys()) | set(override.keys())
    for k in keys:
        if k in override and k in base:
            bv, ov = base[k], override[k]
            if isinstance(bv, dict) and isinstance(ov, dict):
                out[k] = _deep_merge_overrides(bv, ov)
            else:
                out[k] = ov  # arrays + scalars: override replaces
        elif k in override:
            out[k] = override[k]
        else:
            out[k] = base[k]
    return out


def _load_overrides(library: str, slide_type: str) -> dict:
    """Load `templates/{lib}/pptx-specs/{slide_type}.overrides.json` if
    it exists; return empty dict otherwise. Use of overrides is
    semantically logged by the CLI so spec authors can audit drift."""
    p = TEMPLATES_ROOT / library / "pptx-specs" / f"{slide_type}.overrides.json"
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise ExtractorError(f"overrides file is not valid JSON: {p} ({e})")


# ---- CLI scaffold (filled in Task 3.9) -----------------------------------

def _write_spec(spec: dict, out_path: Path, *, used_overrides: bool) -> None:
    """Write the spec dict to `out_path` as pretty-printed JSON. Logs a
    note to stderr when overrides were applied so spec authors can audit
    drift between extracted output and the on-disk artefact."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8")
    note = " (overrides applied)" if used_overrides else ""
    print(f"wrote {out_path}{note}", file=sys.stderr)


def _extract_and_persist(
    library: str, slide_type: str, out_path: Path, *, strict: bool
) -> None:
    spec = extract_spec(library, slide_type, strict=strict)
    overrides = _load_overrides(library, slide_type)
    used = bool(overrides)
    if used:
        spec = _deep_merge_overrides(spec, overrides)
    _write_spec(spec, out_path, used_overrides=used)


def _default_spec_path(library: str, slide_type: str) -> Path:
    return TEMPLATES_ROOT / library / "pptx-specs" / f"{slide_type}.json"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Extract intent specs from rendered HTML."
    )
    parser.add_argument("--library", required=True,
                        help="Library name under templates/")
    parser.add_argument("--slide-type",
                        help="One slide type to extract (mutually exclusive "
                             "with --all)")
    parser.add_argument("--out",
                        help="Output JSON path (defaults to "
                             "templates/{lib}/pptx-specs/{slide_type}.json "
                             "for single-slide mode)")
    parser.add_argument("--all", action="store_true",
                        help="Extract every slide type declared in the "
                             "library's manifest")
    parser.add_argument("--no-strict", action="store_true",
                        help="Don't halt on untokenized literals; emit "
                             "tokens as null instead. Use for hand "
                             "debugging only.")
    args = parser.parse_args(argv)
    strict = not args.no_strict

    try:
        manifest = _load_manifest(args.library)
    except ExtractorError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    if args.all:
        if args.slide_type:
            print("error: --slide-type and --all are mutually exclusive",
                  file=sys.stderr)
            return 2
        slide_types = list(manifest.get("slide_types", {}).keys())
        if not slide_types:
            print(f"error: no slide_types in {args.library}/manifest.json",
                  file=sys.stderr)
            return 2
        try:
            for st in slide_types:
                out_path = (
                    Path(args.out) / f"{st}.json" if args.out
                    else _default_spec_path(args.library, st)
                )
                _extract_and_persist(args.library, st, out_path, strict=strict)
        except UntokenizedValueError as e:
            print(f"untokenized value: {e}", file=sys.stderr)
            return 3
        except ExtractorError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        return 0

    if not args.slide_type:
        print("error: pass --slide-type X or --all", file=sys.stderr)
        return 2
    out_path = Path(args.out) if args.out else _default_spec_path(
        args.library, args.slide_type
    )
    try:
        _extract_and_persist(
            args.library, args.slide_type, out_path, strict=strict
        )
    except UntokenizedValueError as e:
        print(f"untokenized value: {e}", file=sys.stderr)
        return 3
    except ExtractorError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
