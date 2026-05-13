"""Inject library slide layouts into a theme-only master.

Usage (CLI):
    python3 .claude/skills/pptx_injector.py \
        --master <path> --library <lib> [--slide-type X | --all]

Public API:
    inject_layout(master_path, spec, library) -> None
    LayoutNameCollision (exception)

Reads `templates/{lib}/pptx-specs/{slide_type}.json` (+ optional
`.overrides.json` deep-merge), translates each shape into OOXML via
`pptx_oxml`, builds a `<p:sldLayout>` part, registers it on the master,
and writes back. Idempotent: re-running replaces the matching layout in
place (preserving its rId).

Design rationale: docs/superpowers/specs/2026-05-03-pptx-output-design.md §5.
Spec: specs/pptx-renderer.md.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pptx_oxml as ox  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]
TEMPLATES_ROOT = REPO_ROOT / "templates"


# ---- Layout friendly names -----------------------------------------------
# Visible "New Slide" menu name per slide_type. Hardcoded — every library
# uses the same friendly names so a recipient sees a consistent UI.
LAYOUT_FRIENDLY_NAMES: dict[str, str] = {
    "cover":                  "Cover",
    "mandate-restatement":    "Mandate",
    "workstream":             "Workstream",
    "compare-2col":           "Compare 2-Col",
    "timeline":               "Timeline",
    "cross-cutting-insight":  "Cross-Cutting Insight",
    "engagement-model":       "Engagement Model",
    "close":                  "Close",
    "proof-grid":             "Proof Grid",
    "stream-detail":          "Stream Detail",
    "phase-detail":           "Phase Detail",
    "section-break":          "Section Break",
}


# ---- Errors ---------------------------------------------------------------
class LayoutNameCollision(Exception):
    """A layout with the friendly name already exists but lacks our
    annotation (or carries a different slide_type). Halts injection so
    the user can rename the host layout or pass --layout-prefix (v2)."""


# ---- Spec loading + overrides merge --------------------------------------
def _deep_merge_overrides(base: dict, override: dict) -> dict:
    """Mirrors pptx_spec_extractor._deep_merge_overrides:
    mappings recurse; everything else (including lists) is replaced."""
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
                out[k] = ov
        elif k in override:
            out[k] = override[k]
        else:
            out[k] = base[k]
    return out


# ---- Token resolver (default mode) ---------------------------------------
# OOXML font tokens map to major/minor latin slots in the theme's font scheme.
# Mirrors pptx_oxml._FONT_TOKEN_TO_SCHEME exactly.
_FONT_TOKEN_TO_SCHEME = {
    "heading":  "+mj-lt",
    "body":     "+mn-lt",
    "metadata": "+mn-lt",
}


def _resolve_color_token(token: str, manifest: dict) -> tuple[str, str]:
    """Resolve a color token to a theme reference or a literal hex.

    Strategy: if any theme slot in `manifest.theme_mapping` declares
    `from_token == token`, return ("scheme", slot). Otherwise fall back
    to ("srgb", hex) using `manifest.tokens.color[token]`.
    """
    mapping = manifest.get("theme_mapping", {})
    for slot, rule in mapping.items():
        if isinstance(rule, dict) and rule.get("from_token") == token:
            return ("scheme", slot)
    tokens = manifest.get("tokens", {}).get("color", {})
    if token in tokens:
        return ("srgb", tokens[token].lstrip("#").upper())
    raise KeyError(f"unknown color token: {token!r}")


def _resolve_font_token(token: str) -> tuple[str, str]:
    """Resolve a font token to ("scheme", "+mj-lt") or ("scheme", "+mn-lt")."""
    if token not in _FONT_TOKEN_TO_SCHEME:
        raise KeyError(f"unknown font token: {token!r}")
    return ("scheme", _FONT_TOKEN_TO_SCHEME[token])


def _resolve_token_default_mode(manifest: dict):
    """Build a small adapter callable for the default-mode token resolver.

    Returned object has attributes `color(token)` and `font(token)`. The
    `color` attribute matches the `color_resolver` signature expected by
    `pptx_oxml.text_run` so it can be passed straight through. Default
    mode means "no BYO style mapping": all color tokens resolve to a
    theme slot if the manifest covers them, else fall back to literal hex.
    """

    class _DefaultResolver:
        def color(self, token: str) -> tuple[str, str]:
            return _resolve_color_token(token, manifest)

        def font(self, token: str) -> tuple[str, str]:
            return _resolve_font_token(token)

        # `pptx_oxml.text_run` calls `color_resolver(token)` directly.
        def __call__(self, token: str) -> tuple[str, str]:
            return self.color(token)

    return _DefaultResolver()


# ---- Token resolver (BYO mode) -------------------------------------------
def _resolve_token_byo_mode(manifest: dict, mapping: list[dict]):
    """Build a resolver that consults a user-confirmed `style-mapping.json`.

    `mapping` is the list of rows produced by `pptx_style_mapper.propose_mapping`
    (and possibly hand-edited by the user). Each row has:

      - "token": str           — manifest token name
      - "kind":  "color"|"font"
      - "best_match": str|None — host theme slot name (e.g. "tx1", "+mj-lt")
                                 or "user-override" literal hex / face name

    Color resolution policy:
      - If a row exists for the token AND `best_match` is one of the 12 OOXML
        color slots → return ("scheme", slot).
      - If `best_match` looks like a 6-char hex (or a 7-char #-prefixed hex) →
        return ("srgb", hex).
      - Otherwise (no row, or unmappable) → fall back to default-mode resolution
        against `manifest`. This keeps mapping files small (mappers can omit
        rows for tokens that don't need overriding) and degrades gracefully.

    Font resolution policy:
      - If a row exists for `heading|body|metadata` AND `best_match` is one of
        "+mj-lt" / "+mn-lt" → return ("scheme", that slot).
      - Otherwise fall back to `_resolve_font_token`.

    Mirrors the (kind, value) tuple shape of default-mode so callers (notably
    `pptx_oxml.text_run`) need no changes.
    """
    by_token: dict[str, dict] = {}
    for row in mapping or []:
        tok = row.get("token")
        if tok:
            by_token[tok] = row

    import re as _re
    _hex6 = _re.compile(r"^#?[0-9A-Fa-f]{6}$")

    class _ByoResolver:
        def color(self, token: str) -> tuple[str, str]:
            row = by_token.get(token)
            if row and row.get("kind") == "color":
                best = row.get("best_match")
                if isinstance(best, str):
                    if best in ox.THEME_COLOR_SLOTS:
                        return ("scheme", best)
                    if _hex6.match(best):
                        return ("srgb", best.lstrip("#").upper())
            # Fall through to default-mode resolution against the manifest.
            return _resolve_color_token(token, manifest)

        def font(self, token: str) -> tuple[str, str]:
            row = by_token.get(token)
            if row and row.get("kind") == "font":
                best = row.get("best_match")
                if best in ("+mj-lt", "+mn-lt"):
                    return ("scheme", best)
            return _resolve_font_token(token)

        def __call__(self, token: str) -> tuple[str, str]:
            return self.color(token)

    return _ByoResolver()


def _load_spec(library: str, slide_type: str) -> dict:
    """Load `templates/{lib}/pptx-specs/{slide_type}.json`, deep-merge with
    `{slide_type}.overrides.json` if present, and return the merged dict.
    """
    base_path = TEMPLATES_ROOT / library / "pptx-specs" / f"{slide_type}.json"
    if not base_path.exists():
        raise FileNotFoundError(f"spec not found: {base_path}")
    spec = json.loads(base_path.read_text(encoding="utf-8"))
    overrides_path = (
        TEMPLATES_ROOT / library / "pptx-specs" / f"{slide_type}.overrides.json"
    )
    if overrides_path.exists():
        overrides = json.loads(overrides_path.read_text(encoding="utf-8"))
        spec = _deep_merge_overrides(spec, overrides)
    return spec


# ---- Geometry scaling -----------------------------------------------------
def _scale_rect(rect_px: dict) -> dict:
    """Convert {x,y,w,h} in px to {x,y,w,h} in EMU."""
    return {
        "x": ox.px_to_emu(rect_px["x"]),
        "y": ox.px_to_emu(rect_px["y"]),
        "w": ox.px_to_emu(rect_px["w"]),
        "h": ox.px_to_emu(rect_px["h"]),
    }


# ---- Font size scaling (PPT vs web rendering) ----------------------------
# Text emitted to OOXML at the same `size_pt` renders ~1.5× larger than the
# PDF pipeline does for the equivalent CSS px. Two compounding causes:
# OOXML default paragraph leading is ~1.2 vs CSS ~1.0, and macOS-installed
# Inter / Source Serif 4 are wider than Chromium's hinted web variants at
# the same px size. Net visual effect on a 54pt cover headline: fits 2 lines
# in PDF, wraps to 3 in PPTX/Keynote and overflows the rect.
#
# Compensate by scaling every emitted `<a:rPr sz>` value by 1/1.5. Specs
# stay authored in CSS-derived size_pt (consistent with PDF render); the
# injector's translation to OOXML applies this scale uniformly. Future
# template libraries inherit the fix automatically — no per-spec hand-tuning.
#
# This affects ONLY the OOXML output; the PDF render reads CSS px directly.
PPT_SIZE_SCALE = 1.0 / 1.5


def _scaled_size_pt(size_pt: float) -> float:
    """Scale a CSS-derived size_pt for OOXML emission. See PPT_SIZE_SCALE."""
    return float(size_pt) * PPT_SIZE_SCALE


# ---- Non-placeholder shape helper ----------------------------------------
# pptx_oxml.placeholder_sp wraps in <p:ph>; we sometimes want a free shape
# with a <p:txBody> (for layout-only decorative text that the populator
# does not bind to). Build that locally so pptx_oxml stays placeholder-only.
def _non_placeholder_text_sp(
    *, name: str, rect_emu: dict, body_xml: str, shape_id: int
) -> str:
    """Build a free <p:sp> (no <p:ph>) carrying a text body. Used for
    layout-only decorative text frames that the populator does not bind.

    `shape_id` is the unique non-zero <p:cNvPr id> for this shape; see
    pptx_oxml.placeholder_sp for the contract.
    """
    if not isinstance(shape_id, int) or shape_id <= 0:
        raise ValueError(f"shape_id must be a positive int, got {shape_id!r}")
    return (
        f'<p:sp xmlns:p="{ox.NS_P}" xmlns:a="{ox.NS_A}">'
        f'<p:nvSpPr>'
        f'<p:cNvPr id="{shape_id}" name="{name}"/>'
        f'<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
        f'<p:nvPr/>'
        f'</p:nvSpPr>'
        f'<p:spPr>'
        f'<a:xfrm>'
        f'<a:off x="{rect_emu["x"]}" y="{rect_emu["y"]}"/>'
        f'<a:ext cx="{rect_emu["w"]}" cy="{rect_emu["h"]}"/>'
        f'</a:xfrm>'
        f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>'
        f'<a:noFill/>'
        f'</p:spPr>'
        f'{body_xml}'
        f'</p:sp>'
    )


# ---- Shape XML emitters --------------------------------------------------
def _ph_idx_counter():
    """Independent placeholder idx generator. PPTX requires unique idx
    values per layout. We start at 10 to leave room for master placeholders
    (15-18) and standard ones (1-9), and skip the master idxs."""
    n = 100
    used = set()
    def nxt() -> int:
        nonlocal n
        while n in used:
            n += 1
        v = n
        used.add(v)
        n += 1
        return v
    return nxt


def _binding_placeholder(binding: str | None, fallback_id: str) -> str:
    """Return the runtime substitution string the populator will swap.

    `binding` like "fields.title" -> "{{fields.title}}". When absent, use
    the shape id as the binding ("{{fields.<id>}}"). The populator reads
    the binding off the placeholder name, not this text — this string is
    only displayed in PowerPoint while the layout is empty (acts as a
    prompt marker for the user)."""
    name = binding if binding else f"fields.{fallback_id}"
    return "{{" + name + "}}"


def _emit_text_frame_xml(shape: dict, resolver, *, idx_gen, id_alloc) -> str:
    """Emit a <p:sp> for a `text-frame` shape.

    If `shape['is_placeholder']` is truthy, the result is a <p:ph>-wrapped
    placeholder bound by name (`shape['binding']` or `fields.<id>`),
    auto-shrink ON. Otherwise it's a free shape carrying the literal text
    from the spec — useful for decorative or layout-only text the
    populator does not touch.

    `id_alloc` is the per-spTree IdAllocator; mints the shape's <p:cNvPr id>.
    """
    rect = _scale_rect(shape["rect_px"])
    text = shape.get("text", {})
    color_token = text.get("color_token", "ink")
    font_token = text.get("font_family_token", "body")
    size_pt = _scaled_size_pt(text.get("size_pt", 12.0))
    weight = text.get("weight")
    italic = (text.get("style") == "italic")
    transform = text.get("transform")
    letter_spacing_em = float(text.get("letter_spacing_em", 0) or 0)

    is_placeholder = bool(shape.get("is_placeholder"))
    if is_placeholder:
        # Placeholder: text content is a binding marker. Populator
        # substitutes by placeholder name.
        binding = shape.get("binding")
        text_value = _binding_placeholder(binding, shape.get("id", "field"))
    else:
        text_value = text.get("value", "")

    run = ox.text_run(
        text_value,
        font_token=font_token,
        color_token=color_token,
        color_resolver=resolver.color,
        size_pt=size_pt,
        weight=weight,
        italic=italic,
        transform=transform,
        letter_spacing_em=letter_spacing_em,
    )
    body = ox.text_frame(
        rect_emu=rect,
        runs=[run],
        autofit=True,
        anchor=shape.get("anchor", "t"),
        align=shape.get("align", "l"),
    )

    if is_placeholder:
        ph_type = shape.get("ph_type", "body")
        idx = shape.get("ph_idx") or idx_gen()
        binding = shape.get("binding") or f"fields.{shape.get('id', 'field')}"
        # Placeholder name = binding's last segment (the field key).
        # PowerPoint treats `name` purely as a label, but we hang the
        # full binding off it via a `pres:bind` annotation in extLst so
        # the populator can resolve nested paths.
        ph_name = binding.split(".")[-1]
        # Preserve text-transform on the annotation so the populator can
        # re-apply it after substituting the binding marker. The base
        # text run had transform applied to the marker text already; it's
        # the *substituted* text that needs uppercase too.
        transform_attr = f' transform="{transform}"' if transform else ""
        size_attr = f' size_pt="{size_pt}"'
        bind_annotation = (
            f'<p:ext uri="{{presentable-injector-v1}}">'
            f'<pres:bind xmlns:pres="{ox.NS_PRES}" path="{binding}"'
            f'{transform_attr}{size_attr}/>'
            f'</p:ext>'
        )
        return ox.placeholder_sp(
            name=ph_name,
            ph_type=ph_type,
            idx=int(idx),
            rect_emu=rect,
            body_xml=body,
            extra_extLst=bind_annotation,
            shape_id=id_alloc.next(),
        )
    return _non_placeholder_text_sp(
        name=shape.get("id", "text-frame"),
        rect_emu=rect,
        body_xml=body,
        shape_id=id_alloc.next(),
    )


def _resolve_fill_xml(token: str | None, resolver) -> str:
    """Resolve a `fill_token` to a <a:solidFill>... XML string. None -> noFill."""
    if not token:
        return f'<a:noFill xmlns:a="{ox.NS_A}"/>'
    kind, val = resolver.color(token)
    if kind == "scheme":
        return ox.solid_fill_scheme(val)
    return ox.solid_fill_srgb(val)


def _emit_rect_xml(shape: dict, resolver, *, id_alloc) -> str:
    """Emit a <p:sp> with prstGeom rect for a `rect` shape.

    `shape['fill_token']` resolves through the color resolver. Absent or
    null token -> <a:noFill/>. Stroke is suppressed (rules use rect with
    a small h).
    """
    rect = _scale_rect(shape["rect_px"])
    fill_xml = _resolve_fill_xml(shape.get("fill_token"), resolver)
    return ox.rect_shape(rect_emu=rect, fill_xml=fill_xml, prst="rect", shape_id=id_alloc.next())


def _emit_line_xml(shape: dict, resolver, *, id_alloc) -> str:
    """Emit a <p:sp> with prstGeom line for a `line` shape.

    Same fill semantics as rect; thin stroke handled via the surrounding
    line geometry (a 1-px-tall rect or a true line preset).
    """
    rect = _scale_rect(shape["rect_px"])
    fill_xml = _resolve_fill_xml(shape.get("fill_token"), resolver)
    return ox.rect_shape(rect_emu=rect, fill_xml=fill_xml, prst="line", shape_id=id_alloc.next())


def _emit_image_xml(shape: dict, *, idx_gen, id_alloc) -> str:
    """Emit a `<p:sp>` picture placeholder for an `image` shape.

    Layouts only declare the crop frame; the populator embeds bytes
    later (creates a `<p:pic>` element on the slide instance and points
    it at the placeholder). The placeholder name = field key from the
    binding so the populator can resolve it by name.

    Citation: ECMA-376 §19.3.1.43 (picture placeholder = ph type "pic").
    """
    rect = _scale_rect(shape["rect_px"])
    binding = shape.get("binding") or f"fields.{shape.get('id', 'image')}"
    ph_name = binding.split(".")[-1]
    idx = shape.get("ph_idx") or idx_gen()
    bind_annotation = (
        f'<p:ext uri="{{presentable-injector-v1}}">'
        f'<pres:bind xmlns:pres="{ox.NS_PRES}" path="{binding}"/>'
        f'</p:ext>'
    )
    return ox.placeholder_sp(
        name=ph_name,
        ph_type="pic",
        idx=int(idx),
        rect_emu=rect,
        body_xml="",
        extra_extLst=bind_annotation,
        shape_id=id_alloc.next(),
    )


def _emit_object_list_xml(shape: dict, resolver, *, idx_gen, id_alloc) -> str:
    """Emit one exemplar `<p:sp>` (the cell anchor) for an `object-list`
    shape, plus one per-child sub-shape `<p:sp>` per `item_template`
    entry that carries a relative `binding`.

    The anchor exemplar holds the `<pres:item-template>` annotation
    (binding, cols, gap_px, max_items). Its geometry IS the first cell's
    rect; the populator reads it to compute the cell offset for each
    grid position.

    Per-child sub-shapes carry a `<pres:bind path="<binding>[].<subkey>">`
    annotation. Their rect is `anchor.rect + child.rect_px` (item_template
    coordinates are local to the cell, rebased to (0,0)). The populator
    finds these by binding-path prefix and clones one of each per item,
    substituting `item[subkey]` into each clone's `<a:t>`.

    When `item_template` is empty (or contains no entries with a relative
    `binding`), only the anchor exemplar is emitted — the populator falls
    back to `_stringify_item` on the anchor's text body. Backward-compatible
    with specs that haven't been migrated to the per-child idiom yet.
    """
    rect = _scale_rect(shape["rect_px"])
    layout = shape.get("layout", {}) or {}
    cols = int(layout.get("cols", 1))
    gap_px = float(layout.get("gap_px", 0))
    max_items = int(layout.get("max_items", 1))
    binding = shape.get("binding") or f"fields.{shape.get('id', 'items')}"
    ph_name = binding.split(".")[-1]
    idx = shape.get("ph_idx") or idx_gen()
    # The annotation: full info needed by the populator at clone time.
    item_annotation = (
        f'<p:ext uri="{{presentable-injector-v1}}">'
        f'<pres:item-template xmlns:pres="{ox.NS_PRES}" '
        f'binding="{binding}" cols="{cols}" gap_px="{gap_px}" '
        f'max_items="{max_items}"/>'
        f'</p:ext>'
    )
    # Anchor exemplar: when per-child sub-shapes are emitted alongside it,
    # the anchor has no visible text (the visible content lives in the
    # per-child siblings). Otherwise the anchor still carries a marker
    # text run for the v1 single-string fallback path.
    item_template = shape.get("item_template") or []
    per_child_entries = [
        e for e in item_template
        if isinstance(e, dict)
        and e.get("kind") == "text-frame"
        and isinstance(e.get("binding"), str)
        and e["binding"]
        and "." not in e["binding"]
        and "[" not in e["binding"]
    ]
    has_per_child = len(per_child_entries) >= 1
    if has_per_child:
        # Empty body — anchor is a geometric stake only.
        body = ox.text_frame(
            rect_emu=rect,
            runs=[ox.text_run(
                "",
                font_token="body",
                color_token="ink-muted",
                color_resolver=resolver.color,
                size_pt=10.0,
            )],
            autofit=True,
        )
    else:
        exemplar_text = "{{" + binding + "[*]}}"
        body = ox.text_frame(
            rect_emu=rect,
            runs=[ox.text_run(
                exemplar_text,
                font_token="body",
                color_token="ink-muted",
                color_resolver=resolver.color,
                size_pt=10.0,
            )],
            autofit=True,
        )
    anchor_xml = ox.placeholder_sp(
        name=ph_name,
        ph_type="body",
        idx=int(idx),
        rect_emu=rect,
        body_xml=body,
        extra_extLst=item_annotation,
        shape_id=id_alloc.next(),
    )

    # Per-child sub-shapes. Each one is an independent <p:sp> placeholder
    # with its own bind annotation; rect = anchor + child-local rect_px.
    sub_xmls: list[str] = []
    for entry in per_child_entries:
        sub_xmls.append(
            _emit_object_list_subshape_xml(
                entry,
                anchor_binding=binding,
                anchor_rect_px=shape["rect_px"],
                resolver=resolver,
                idx_gen=idx_gen,
                id_alloc=id_alloc,
            )
        )
    return anchor_xml + "".join(sub_xmls)


def _emit_object_list_subshape_xml(
    entry: dict,
    *,
    anchor_binding: str,
    anchor_rect_px: dict,
    resolver,
    idx_gen,
    id_alloc,
) -> str:
    """Emit a single per-child placeholder `<p:sp>` for an item_template
    entry.

    `entry["binding"]` is a relative subkey (e.g. "label", "name"). The
    full binding path written into `<pres:bind>` is
    `<anchor_binding>[].<subkey>` — the populator pattern-matches that
    prefix to know which sub-shapes belong to which object-list.

    The entry's `rect_px` is rebased to (0,0) of the cell; we add it
    back onto the anchor's origin so the sub-shape's geometry sits
    inside the first cell at the layout level.
    """
    subkey = entry["binding"]
    full_binding = f"{anchor_binding}[].{subkey}"
    text = entry.get("text", {}) or {}
    color_token = text.get("color_token", "ink")
    font_token = text.get("font_family_token", "body")
    size_pt = _scaled_size_pt(text.get("size_pt", 12.0))
    weight = text.get("weight")
    italic = (text.get("style") == "italic")
    transform = text.get("transform")
    letter_spacing_em = float(text.get("letter_spacing_em", 0) or 0)
    # Place the per-child sub-shape inside the anchor cell.
    rect_px_local = entry.get("rect_px", {"x": 0, "y": 0, "w": 0, "h": 0})
    rect_px_abs = {
        "x": anchor_rect_px.get("x", 0) + rect_px_local.get("x", 0),
        "y": anchor_rect_px.get("y", 0) + rect_px_local.get("y", 0),
        "w": rect_px_local.get("w", 0),
        "h": rect_px_local.get("h", 0),
    }
    rect_emu = _scale_rect(rect_px_abs)
    # Marker text: surfaces the relative binding in PowerPoint when the
    # layout is empty. Replaced at populate time with `item[subkey]`.
    marker = "{{" + subkey + "}}"
    run = ox.text_run(
        marker,
        font_token=font_token,
        color_token=color_token,
        color_resolver=resolver.color,
        size_pt=size_pt,
        weight=weight,
        italic=italic,
        transform=transform,
        letter_spacing_em=letter_spacing_em,
    )
    body = ox.text_frame(rect_emu=rect_emu, runs=[run], autofit=True)
    transform_attr = f' transform="{transform}"' if transform else ""
    size_attr = f' size_pt="{size_pt}"'
    bind_annotation = (
        f'<p:ext uri="{{presentable-injector-v1}}">'
        f'<pres:bind xmlns:pres="{ox.NS_PRES}" path="{full_binding}"'
        f'{transform_attr}{size_attr}/>'
        f'</p:ext>'
    )
    ph_name = subkey
    return ox.placeholder_sp(
        name=ph_name,
        ph_type="body",
        idx=int(idx_gen()),
        rect_emu=rect_emu,
        body_xml=body,
        extra_extLst=bind_annotation,
        shape_id=id_alloc.next(),
    )


def _emit_shape_xml(shape: dict, resolver, *, idx_gen, id_alloc) -> str | None:
    """Dispatch a shape to its kind-specific emitter. Unknown kinds -> None
    (logged but skipped — matches the producer's silent-failure-is-bad rule
    by surfacing missing kinds in the verifier rather than swallowing).

    `id_alloc` is the per-spTree IdAllocator; threaded into every emitter so
    each shape gets a distinct, non-zero `<p:cNvPr id>` (ECMA-376 §19.3.1.12).
    """
    kind = shape.get("kind")
    if kind == "text-frame":
        return _emit_text_frame_xml(shape, resolver, idx_gen=idx_gen, id_alloc=id_alloc)
    if kind == "rect":
        return _emit_rect_xml(shape, resolver, id_alloc=id_alloc)
    if kind == "line":
        return _emit_line_xml(shape, resolver, id_alloc=id_alloc)
    if kind == "image":
        return _emit_image_xml(shape, idx_gen=idx_gen, id_alloc=id_alloc)
    if kind == "object-list":
        return _emit_object_list_xml(shape, resolver, idx_gen=idx_gen, id_alloc=id_alloc)
    return None


def _build_layout_xml(spec: dict, library: str, resolver) -> str:
    """Build a `<p:sldLayout>` XML element for a slide_type spec.

    Returns a single string containing the full layout part body
    (XML declaration + root). Caller persists it as a part on the
    presentation. Includes:
      - `<p:cSld name="Friendly Name">` per LAYOUT_FRIENDLY_NAMES
      - `<p:spTree>` with all shapes from the spec
      - `<p:cSld><p:extLst>` with our `<pres:layout/>` annotation
      - `<p:clrMapOvr><a:masterClrMapping/>` to inherit the theme
    """
    slide_type = spec.get("slide_type", "")
    friendly = LAYOUT_FRIENDLY_NAMES.get(slide_type, slide_type.title() or "Layout")
    spec_version = str(spec.get("spec_version", "1"))
    idx_gen = _ph_idx_counter()
    # Per-spTree id allocator. The <p:nvGrpSpPr> group root reserves id=1
    # (set in sp_tree_header below); shapes start at 2 to keep the root
    # collision-free. ECMA-376 §19.3.1.12 requires distinct ids per spTree.
    id_alloc = ox.IdAllocator(start=2)

    shape_xmls: list[str] = []
    for shape in spec.get("shapes", []):
        s = _emit_shape_xml(shape, resolver, idx_gen=idx_gen, id_alloc=id_alloc)
        if s:
            shape_xmls.append(s)

    # Annotation lives inside cSld's extLst (NOT spTree's). Build it inline
    # so the namespaces are already in scope.
    annotation_extlst = (
        f'<p:extLst>'
        f'<p:ext uri="{{presentable-injector-v1}}">'
        f'<pres:layout xmlns:pres="{ox.NS_PRES}" '
        f'slide_type="{slide_type}" spec_version="{spec_version}" '
        f'lib="{library}"/>'
        f'</p:ext>'
        f'</p:extLst>'
    )

    # The standard nvGrpSpPr / grpSpPr boilerplate every spTree needs.
    sp_tree_header = (
        f'<p:nvGrpSpPr>'
        f'<p:cNvPr id="1" name=""/>'
        f'<p:cNvGrpSpPr/>'
        f'<p:nvPr/>'
        f'</p:nvGrpSpPr>'
        f'<p:grpSpPr>'
        f'<a:xfrm>'
        f'<a:off x="0" y="0"/>'
        f'<a:ext cx="0" cy="0"/>'
        f'<a:chOff x="0" y="0"/>'
        f'<a:chExt cx="0" cy="0"/>'
        f'</a:xfrm>'
        f'</p:grpSpPr>'
    )

    return (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<p:sldLayout xmlns:p="{ox.NS_P}" xmlns:a="{ox.NS_A}" '
        # type="cust" is the schema-correct value for "custom" layouts.
        # ECMA-376 §19.3.1.39 (CT_SlideLayoutType) enumerates valid values;
        # `custom` (six letters) is NOT one of them — `cust` (four) is.
        # Emitting `custom` made PowerPoint reject the package with a
        # fatal "PowerPoint can't read ^0" parse error.
        f'xmlns:r="{ox.NS_R}" type="cust" preserve="1">'
        f'<p:cSld name="{friendly}">'
        f'<p:spTree>'
        f'{sp_tree_header}'
        + "".join(shape_xmls) +
        f'</p:spTree>'
        f'{annotation_extlst}'
        f'</p:cSld>'
        f'<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>'
        f'</p:sldLayout>'
    )


# ---- Master injection -----------------------------------------------------
# OOXML reltype URI for a slideLayout part. Must match what python-pptx
# emits for its bundled layouts so PowerPoint treats ours identically.
_LAYOUT_RELTYPE = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout"
)


def _next_layout_partname(prs) -> "PackURI":  # type: ignore[name-defined]
    """Allocate the next available /ppt/slideLayouts/slideLayoutN.xml URI."""
    from pptx.opc.packuri import PackURI

    used: set[int] = set()
    for part in prs.part.package.iter_parts():
        pn = part.partname
        if pn.startswith("/ppt/slideLayouts/slideLayout") and pn.endswith(".xml"):
            tail = pn[len("/ppt/slideLayouts/slideLayout"):-4]
            if tail.isdigit():
                used.add(int(tail))
    n = 1
    while n in used:
        n += 1
    return PackURI(f"/ppt/slideLayouts/slideLayout{n}.xml")


def _next_layout_id(sld_layout_id_lst) -> int:
    """Pick the next free `<p:sldLayoutId id=...>` value. PPTX uses values
    >= 2147483648 (high u32 range) — start above the highest existing one."""
    used: list[int] = []
    for child in list(sld_layout_id_lst):
        v = child.get("id")
        if v and v.isdigit():
            used.append(int(v))
    base = 2147483649
    if used:
        return max(used) + 1
    return base


def _find_existing_layout(master, slide_type: str):
    """Return (rId, layout_part, layout_elem) for the master's layout
    annotated with this slide_type, or None if absent. Used for idempotency
    + collision detection."""
    for rId, rel in list(master.part.rels.items()):
        if not rel.reltype.endswith("/slideLayout"):
            continue
        layout_part = rel.target_part
        layout_elem = layout_part._element  # type: ignore[attr-defined]
        ann = ox.parse_layout_annotation(layout_elem)
        if ann and ann.get("slide_type") == slide_type:
            return (rId, layout_part, layout_elem)
    return None


def _layout_friendly_name(layout_elem) -> str | None:
    """Read <p:cSld name="..."/>"""
    cSld = layout_elem.find(f"{{{ox.NS_P}}}cSld")
    if cSld is None:
        return None
    return cSld.get("name")


def inject_layout(
    master_path: "Path | str",  # type: ignore[name-defined]
    spec: dict,
    library: str,
    resolver=None,
) -> None:
    """Inject the layout described by `spec` into the .pptx at `master_path`.

    Mutates the file in place. On re-run with the same slide_type, replaces
    the existing layout's body in place (preserves its rId).

    Halts (LayoutNameCollision) if a layout with the friendly name already
    exists but isn't ours.

    `resolver` is optional. When None (the default), a default-mode resolver
    is built from the library's manifest — byte-equivalent to historical
    behavior. Callers in BYO mode pass in a `_resolve_token_byo_mode(...)`
    resolver consulting their saved `style-mapping.json`.
    """
    from pathlib import Path
    from pptx import Presentation
    from pptx.opc.constants import CONTENT_TYPE
    from pptx.opc.package import Part
    from lxml import etree

    master_path = Path(master_path)
    prs = Presentation(str(master_path))
    master = prs.slide_masters[0]
    slide_type = spec.get("slide_type", "")
    friendly = LAYOUT_FRIENDLY_NAMES.get(slide_type, slide_type.title() or "Layout")

    if resolver is None:
        # Default-mode behavior: build resolver from this library's manifest.
        manifest_path = TEMPLATES_ROOT / library / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        resolver = _resolve_token_default_mode(manifest)

    layout_xml = _build_layout_xml(spec, library, resolver)
    new_blob = etree.tostring(
        etree.fromstring(layout_xml.encode("utf-8")),
        xml_declaration=True,
        standalone=True,
        encoding="UTF-8",
    )

    # 1) Idempotency: replace in place if a layout with this slide_type
    #    annotation exists. python-pptx serializes XmlParts from `_element`,
    #    not from a cached blob — so we must replace the underlying element
    #    and refresh the part's element reference. Setting `_blob` alone
    #    is silently ignored.
    existing = _find_existing_layout(master, slide_type)
    if existing is not None:
        rId, layout_part, layout_elem = existing
        new_root = etree.fromstring(new_blob)
        # Swap the element on the part so XmlPart.blob serialization picks it up.
        layout_part._element = new_root  # type: ignore[attr-defined]
        # Keep the cached blob coherent for any reader that prefers it.
        layout_part._blob = new_blob  # type: ignore[attr-defined]
        prs.save(str(master_path))
        return

    # 2) Collision detection: friendly name in use by an un-annotated layout?
    for rId, rel in master.part.rels.items():
        if not rel.reltype.endswith("/slideLayout"):
            continue
        other = rel.target_part._element  # type: ignore[attr-defined]
        other_name = _layout_friendly_name(other)
        ann = ox.parse_layout_annotation(other)
        if other_name == friendly and (ann is None or ann.get("slide_type") != slide_type):
            raise LayoutNameCollision(
                f"layout named {friendly!r} already exists in master "
                f"{master_path} but lacks our annotation; rename or remove it"
            )

    # 3) Append a new layout part + relationship + sldLayoutIdLst entry.
    partname = _next_layout_partname(prs)
    package = prs.part.package
    layout_part = Part(
        partname,
        CONTENT_TYPE.PML_SLIDE_LAYOUT,
        package,
        blob=new_blob,
    )
    new_rId = master.part.relate_to(layout_part, _LAYOUT_RELTYPE)
    # Layout parts also need a back-relationship to the master.
    layout_part.relate_to(
        master.part,
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster",
    )

    sld_layout_id_lst = master.element.find(f"{{{ox.NS_P}}}sldLayoutIdLst")
    if sld_layout_id_lst is None:
        # Should already exist from build_master, but guard anyway.
        sld_layout_id_lst = etree.SubElement(
            master.element, f"{{{ox.NS_P}}}sldLayoutIdLst"
        )
    new_id = _next_layout_id(sld_layout_id_lst)
    new_entry = etree.SubElement(sld_layout_id_lst, f"{{{ox.NS_P}}}sldLayoutId")
    new_entry.set("id", str(new_id))
    new_entry.set(f"{{{ox.NS_R}}}id", new_rId)

    prs.save(str(master_path))


def _list_specs_for_library(library: str) -> list[str]:
    """Return sorted slide_type names for every `*.json` (excluding
    `*.overrides.json`) under `templates/{library}/pptx-specs/`."""
    specs_dir = TEMPLATES_ROOT / library / "pptx-specs"
    if not specs_dir.exists():
        return []
    out: list[str] = []
    for path in sorted(specs_dir.glob("*.json")):
        name = path.name
        if name.endswith(".overrides.json"):
            continue
        out.append(name[: -len(".json")])
    return out


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Inject library slide layouts into a theme-only master."
    )
    parser.add_argument("--master", required=True, help=".pptx master path (mutated in place)")
    parser.add_argument("--library", required=True, help="library name under templates/")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--slide-type", help="single slide_type to inject")
    group.add_argument("--all", action="store_true",
                       help="inject every spec under templates/{lib}/pptx-specs/")
    args = parser.parse_args()

    master_path = Path(args.master)
    if not master_path.exists():
        print(f"error: master not found: {master_path}", file=sys.stderr)
        return 2
    library_path = TEMPLATES_ROOT / args.library
    if not library_path.exists():
        print(f"error: library not found: {library_path}", file=sys.stderr)
        return 2

    if args.all:
        slide_types = _list_specs_for_library(args.library)
        if not slide_types:
            print(
                f"error: no specs under templates/{args.library}/pptx-specs/",
                file=sys.stderr,
            )
            return 2
    else:
        slide_types = [args.slide_type]

    for st in slide_types:
        try:
            spec = _load_spec(args.library, st)
        except FileNotFoundError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        try:
            inject_layout(master_path, spec, args.library)
        except LayoutNameCollision as e:
            print(f"halt: {e}", file=sys.stderr)
            return 3
        print(f"injected {args.library}/{st}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
