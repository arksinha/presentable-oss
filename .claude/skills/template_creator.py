"""
template-creator — generates a named HTML template library from a
reference deck PDF and an author-provided visual spec.

This module provides the deterministic plumbing: PDF rasterization,
color clustering, manifest assembly, CSS-token generation, template
copy/adapt, and sample rendering. The vision-and-judgment layer
(picking the palette, classifying fonts, identifying layout patterns)
is performed by the driving agent — typically Claude reading the
rasterized page images via Claude Code's Read tool — and handed in as
a structured spec.

Canonical methodology lives at specs/template-creator.md.
Library file structure mirrors templates/consulting-style-bold/.
Slide-type field contracts are cross-library invariants per
specs/slide-templates.md.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Iterable

from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[2]
TEMPLATES_ROOT = REPO_ROOT / "templates"
RENDER_SCRIPT = REPO_ROOT / "render.py"

# The 13 slide types a v1 library must declare. Order is the order
# templates appear in the consulting-style-bold sample deck.
REQUIRED_SLIDE_TYPES = (
    "cover",
    "mandate-restatement",
    "workstream",
    "compare-2col",
    "timeline",
    "cross-cutting-insight",
    "lead-with-aside",
    "engagement-model",
    "close",
    "proof-grid",
    "stream-detail",
    "phase-detail",
    "section-break",
)


# ---------------------------------------------------------------------------
# Step 1 — Rasterize a reference PDF
# ---------------------------------------------------------------------------

def rasterize_pdf(pdf_path: Path, out_dir: Path, dpi: int = 200) -> list[Path]:
    """Convert each page of a PDF to a PNG. Returns the list of output paths.

    Uses pdf2image (which wraps poppler's pdftoppm). Both pdf2image and
    poppler must be installed.
    """
    try:
        from pdf2image import convert_from_path
    except ImportError as e:
        raise RuntimeError(
            "pdf2image is not installed. Install with `pip install pdf2image` "
            "and ensure the poppler binary is available (`brew install poppler` "
            "on macOS)."
        ) from e

    out_dir.mkdir(parents=True, exist_ok=True)
    images = convert_from_path(str(pdf_path), dpi=dpi)
    if len(images) < 5:
        raise ValueError(
            f"Reference PDF has only {len(images)} pages — too short for "
            f"reliable pattern extraction. Spec requires >= 5."
        )
    paths: list[Path] = []
    for i, img in enumerate(images, start=1):
        p = out_dir / f"page-{i:02d}.png"
        img.save(p, "PNG")
        paths.append(p)
    return paths


# ---------------------------------------------------------------------------
# Step 2 — Color palette extraction (sanity check on driver's eyeballed palette)
# ---------------------------------------------------------------------------

def extract_palette(
    image_paths: Iterable[Path], n_colors: int = 8, sample_stride: int = 4
) -> list[tuple[str, int]]:
    """Return the top n_colors hex codes by pixel count across all images.

    Uses a coarse quantization (rounds each channel to the nearest 16)
    so near-identical colors cluster instead of fragmenting. The driver
    uses this output to confirm or correct an eyeballed palette — it is
    not the source of truth for role classification.

    Returns [(hex_code, pixel_count), ...] sorted by count.
    """
    counter: Counter = Counter()
    for path in image_paths:
        img = Image.open(path).convert("RGB")
        # Downsample for speed; pixel-counts remain proportional.
        img.thumbnail((640, 480))
        for r, g, b in img.getdata():
            # Quantize each channel to nearest 16 to cluster near-identical hues.
            qr = (r // 16) * 16
            qg = (g // 16) * 16
            qb = (b // 16) * 16
            counter[(qr, qg, qb)] += 1
    top = counter.most_common(n_colors)
    return [(f"#{r:02X}{g:02X}{b:02X}", count) for (r, g, b), count in top]


# ---------------------------------------------------------------------------
# Step 3 — Logo handling
# ---------------------------------------------------------------------------

def integrate_logos(library_name: str, logo_paths: list[str | Path]) -> dict:
    """Copy supplied logo files into the library's assets/logos/ and return a
    `logo` block suitable for injection into the spec/manifest.

    Heuristic variant classification: the first logo file is the `primary`
    variant; if a second is supplied with `light` in its filename it becomes
    the `light` variant; otherwise additional logos are stored as
    `secondary`, `tertiary`, etc. The driver can supply richer hints in the
    spec to override.

    The manifest's `logo.variants[name]` carries `path`, `aspect_ratio`, and
    `clear_space_px`. Path is relative to the library's `assets/` directory
    (e.g., `assets/logos/wissen-logo.png`); render.py composes it with the
    library's absolute file:// assets URL when emitting img src tags.
    """
    if not logo_paths:
        return {}
    library_dir = TEMPLATES_ROOT / library_name
    logos_dir = library_dir / "assets" / "logos"
    logos_dir.mkdir(parents=True, exist_ok=True)

    variants: dict[str, dict] = {}
    fallback_names = ["primary", "secondary", "tertiary"]
    for i, src in enumerate(logo_paths):
        src_path = Path(src)
        if not src_path.is_absolute():
            src_path = REPO_ROOT / src_path
        if not src_path.exists():
            raise FileNotFoundError(f"Logo file not found: {src_path}")

        # Classify variant by filename heuristic: anything with "light" or
        # "white" in the name is the light variant; anything with "dark" or
        # explicit primary names goes to primary; otherwise positional.
        name = src_path.stem.lower()
        if "light" in name or "white" in name or "inverse" in name:
            variant_name = "light"
        elif i == 0:
            variant_name = "primary"
        else:
            variant_name = fallback_names[i] if i < len(fallback_names) else f"variant_{i}"

        # Copy the file; preserve extension.
        dst_name = f"{variant_name}{src_path.suffix.lower()}"
        dst = logos_dir / dst_name
        shutil.copy(src_path, dst)

        info = classify_logo(dst)
        variants[variant_name] = {
            "path": f"assets/logos/{dst_name}",
            "aspect_ratio": info.get("aspect_ratio") or 1.0,
            "clear_space_px": 16,
        }

    return {"variants": variants}


def classify_logo(path: Path) -> dict:
    """Inspect a logo file and return its basic properties."""
    img = Image.open(path).convert("RGBA")
    w, h = img.size
    aspect = round(w / h, 3) if h else 0
    # Dominant non-transparent pixel color
    pixels = [(r, g, b) for (r, g, b, a) in img.getdata() if a > 128]
    if not pixels:
        return {
            "path": str(path),
            "width": w,
            "height": h,
            "aspect_ratio": aspect,
            "is_transparent": True,
            "is_dark_on_light": None,
            "dominant_color": None,
        }
    avg_brightness = sum((r + g + b) / 3 for r, g, b in pixels) / len(pixels)
    return {
        "path": str(path),
        "width": w,
        "height": h,
        "aspect_ratio": aspect,
        "is_transparent": any(a < 255 for (_, _, _, a) in img.getdata()),
        "is_dark_on_light": avg_brightness < 128,
        "dominant_color_brightness": round(avg_brightness, 1),
    }


# ---------------------------------------------------------------------------
# Step 4 — Manifest and tokens.css generation
# ---------------------------------------------------------------------------

def _load_reference_manifest(src_library: str = "consulting-style-bold") -> dict:
    p = TEMPLATES_ROOT / src_library / "manifest.json"
    return json.loads(p.read_text())


def generate_manifest(spec: dict, out_path: Path, src_library: str = "consulting-style-bold") -> None:
    """Build manifest.json from a visual spec.

    The slide_types map (the field contracts) is copied verbatim from
    src_library — it's a cross-library invariant. Only the visual spec
    differs per library.

    Required spec keys:
      name, version, page_size, palette, typography
    Optional spec keys:
      description, footer, logo
    """
    src = _load_reference_manifest(src_library)

    manifest: dict = {
        "$schema": src.get("$schema", "https://json-schema.org/draft/2020-12/schema"),
        "name": spec["name"],
        "version": spec["version"],
        "description": spec.get("description", ""),
        "page_size": spec["page_size"],
        "grid": spec.get("grid", src.get("grid", {"columns": 12, "gutter_px": 24})),
        "palette": spec["palette"],
        "typography": spec["typography"],
        "footer": spec.get("footer", src.get("footer", {})),
    }
    if "logo" in spec:
        manifest["logo"] = spec["logo"]
    # Persist any implied inputs the user explicitly chose to omit. This is
    # documentation: the Verifier reads this from the manifest to make the
    # generation history self-contained, even though severity classification
    # is already encoded in the driver-supplied vision findings.
    omitted = spec.get("intentionally_omitted_implied_inputs")
    if omitted:
        manifest.setdefault("metadata", {})["intentionally_omitted_implied_inputs"] = omitted

    # Copy slide_types field contracts verbatim.
    manifest["slide_types"] = src["slide_types"]

    # Validate that every required slide type is present.
    missing = [t for t in REQUIRED_SLIDE_TYPES if t not in manifest["slide_types"]]
    if missing:
        raise ValueError(f"Source library is missing slide types: {missing}")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(manifest, indent=2) + "\n")


def generate_tokens_css(spec: dict, out_path: Path) -> None:
    """Render tokens.css from a visual spec.

    Token names follow the pattern in templates/consulting-style-bold/styles/tokens.css.
    """
    palette = spec["palette"]
    typo = spec["typography"]
    scale = typo.get("scale", {})
    geom = spec.get("page_size", {})
    width = geom.get("width_px", 1920)
    height = geom.get("height_px", 1080)
    margins = spec.get("margins", {"top": 96, "bottom": 96, "left": 120, "right": 120})

    lines = [":root {"]
    lines.append("  /* Palette */")
    for k, v in palette.items():
        lines.append(f"  {k}: {v};")
    lines.append("")
    lines.append("  /* Typography families */")
    heading = typo.get("heading_family", "Inter")
    body = typo.get("body_family", "Inter")
    metadata = typo.get("metadata_family", body)

    # Pick a fallback chain that matches the family's classification.
    # Sans families fall back to system sans; serif families fall back
    # to system serif. The fallback is what renders when the @font-face
    # in base.css fails to load (e.g., assets/fonts/ is missing).
    SERIF_HINTS = ("Serif", "Garamond", "Caslon", "Bodoni", "Didot", "Times",
                   "Georgia", "Crimson", "Fraunces", "Playfair", "Lora")
    def _fallback(family: str) -> str:
        is_serif = any(h.lower() in family.lower() for h in SERIF_HINTS)
        if is_serif:
            return 'Georgia, "Times New Roman", serif'
        return ('-apple-system, BlinkMacSystemFont, "Helvetica Neue", '
                'Helvetica, Arial, sans-serif')

    def _q(name: str) -> str:
        return f'"{name}"' if " " in name else name

    lines.append(f"  --font-heading: {_q(heading)}, {_fallback(heading)};")
    lines.append(f"  --font-body: {_q(body)}, {_fallback(body)};")
    lines.append(f"  --font-metadata: {_q(metadata)}, {_fallback(metadata)};")
    lines.append("")
    lines.append("  /* Type scale */")
    default_scale = {
        "h1": 48, "h2": 32, "h3": 22, "body": 18, "body-small": 15,
        "section-marker": 13, "section-label": 13, "label": 12, "metadata": 11,
    }
    for k, default in default_scale.items():
        v = scale.get(k, default)
        css_key = "--text-" + k
        lines.append(f"  {css_key}: {v}px;")
    lines.append("")
    lines.append("  /* Page geometry */")
    lines.append(f"  --page-width: {width}px;")
    lines.append(f"  --page-height: {height}px;")
    lines.append(f"  --margin-top: {margins['top']}px;")
    lines.append(f"  --margin-bottom: {margins['bottom']}px;")
    lines.append(f"  --margin-left: {margins['left']}px;")
    lines.append(f"  --margin-right: {margins['right']}px;")
    cw = width - margins["left"] - margins["right"]
    ch = height - margins["top"] - margins["bottom"]
    lines.append(f"  --content-width: {cw}px;")
    lines.append(f"  --content-height: {ch}px;")
    lines.append("")
    lines.append("  /* Grid */")
    grid = spec.get("grid", {"columns": 12, "gutter_px": 24})
    lines.append(f"  --grid-columns: {grid['columns']};")
    lines.append(f"  --grid-gutter: {grid['gutter_px']}px;")
    lines.append("")
    lines.append("  /* Detail */")
    detail = spec.get("detail", {})
    lines.append(f"  --metadata-tracking: {detail.get('metadata_tracking', '0.14em')};")
    lines.append(f"  --section-tracking: {detail.get('section_tracking', '0.24em')};")
    lines.append(f"  --rule-weight: {detail.get('rule_weight', '1px')};")
    lines.append("}")
    lines.append("")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines))


# ---------------------------------------------------------------------------
# Step 5 — Template copy / adapt
# ---------------------------------------------------------------------------

def copy_templates(
    library_name: str,
    src_library: str = "consulting-style-bold",
    components_overrides: dict | None = None,
) -> None:
    """Copy templates and styles from src_library to library_name.

    The HTML templates are copied verbatim — the field contracts are
    library-invariant, so the Jinja shape doesn't change. base.css is
    copied verbatim. components.css is copied and lightly mutated based
    on `components_overrides` if provided (driver edits the file in
    place after copy for non-trivial visual changes).

    tokens.css is NOT copied here — generate_tokens_css() writes it
    fresh from the spec.
    """
    src = TEMPLATES_ROOT / src_library
    dst = TEMPLATES_ROOT / library_name
    if not src.exists():
        raise FileNotFoundError(f"Source library not found: {src}")

    (dst / "templates").mkdir(parents=True, exist_ok=True)
    (dst / "styles").mkdir(parents=True, exist_ok=True)
    (dst / "samples").mkdir(parents=True, exist_ok=True)

    # Copy assets directory (fonts, etc.) — base.css references
    # url("../assets/fonts/...") via @font-face declarations; without
    # the fonts on disk the renderer falls back to system fonts,
    # which silently breaks the visual spec.
    src_assets = src / "assets"
    dst_assets = dst / "assets"
    if src_assets.exists() and not dst_assets.exists():
        shutil.copytree(src_assets, dst_assets)

    # Copy HTML templates
    for p in (src / "templates").glob("*.html"):
        shutil.copy(p, dst / "templates" / p.name)

    # Copy base.css verbatim
    shutil.copy(src / "styles" / "base.css", dst / "styles" / "base.css")

    # Copy components.css (driver edits afterwards)
    components_dst = dst / "styles" / "components.css"
    shutil.copy(src / "styles" / "components.css", components_dst)

    # Apply simple string replacements if requested
    if components_overrides:
        text = components_dst.read_text()
        for old, new in components_overrides.items():
            text = text.replace(old, new)
        components_dst.write_text(text)


def copy_sample_content(library_name: str, src_library: str = "consulting-style-bold") -> None:
    """Copy samples/content.json from src_library, swapping the library field."""
    src = TEMPLATES_ROOT / src_library / "samples" / "content.json"
    dst = TEMPLATES_ROOT / library_name / "samples" / "content.json"
    dst.parent.mkdir(parents=True, exist_ok=True)
    content = json.loads(src.read_text())
    content["library"] = library_name
    dst.write_text(json.dumps(content, indent=2) + "\n")


# ---------------------------------------------------------------------------
# Step 6 — Render the sample
# ---------------------------------------------------------------------------

def render_sample(library_name: str) -> tuple[int, str, str]:
    """Invoke render.py to produce templates/{library}/samples/sample.pdf.

    Returns (returncode, stdout, stderr).
    """
    library_dir = TEMPLATES_ROOT / library_name
    content_json = library_dir / "samples" / "content.json"
    output_pdf = library_dir / "samples" / "sample.pdf"
    cmd = [
        sys.executable,
        str(RENDER_SCRIPT),
        "--content", str(content_json),
        "--library", library_name,
        "--output", str(output_pdf),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    return proc.returncode, proc.stdout, proc.stderr


# ---------------------------------------------------------------------------
# Step 7 — creator-report.md
# ---------------------------------------------------------------------------

def write_creator_report(library_name: str, report: dict) -> Path:
    """Write a structured creator-report.md.

    `report` is a dict with keys: detected, defaults, uncertain,
    sample_render, fidelity_self_assessment.
    """
    dst = TEMPLATES_ROOT / library_name / "creator-report.md"
    lines: list[str] = []
    lines.append(f"# Creator Report — {library_name}")
    lines.append("")
    lines.append("## Detected")
    for k, v in report.get("detected", {}).items():
        lines.append(f"- **{k}:** {v}")
    lines.append("")
    lines.append("## Defaults applied")
    defaults = report.get("defaults", [])
    if defaults:
        for d in defaults:
            lines.append(f"- {d}")
    else:
        lines.append("- (none)")
    lines.append("")
    lines.append("## Uncertain / escalations")
    uncertain = report.get("uncertain", [])
    if uncertain:
        for u in uncertain:
            lines.append(f"- {u}")
    else:
        lines.append("- (none)")
    lines.append("")
    lines.append("## Sample render")
    sr = report.get("sample_render", {})
    lines.append(f"- Status: {sr.get('status', 'unknown')}")
    if sr.get("output"):
        lines.append(f"- Output: `{sr['output']}`")
    if sr.get("error"):
        lines.append(f"- Error: {sr['error']}")
    lines.append("")
    lines.append("## Visual-fidelity self-assessment")
    fa = report.get("fidelity_self_assessment", "(not assessed)")
    lines.append(fa)
    lines.append("")

    dst.write_text("\n".join(lines))
    return dst


# ---------------------------------------------------------------------------
# Implied-input detection — pre-generation handshake
# ---------------------------------------------------------------------------

def check_implied_inputs(
    implied_inputs: list[dict] | None,
    supplied_logos: list[str] | None = None,
    supplied_fonts: list[str] | None = None,
    accept_omissions: bool = False,
) -> dict:
    """Decide whether to escalate to the user before generating.

    The driver (Claude reading rasterized reference pages) supplies a list
    of implied inputs — visual elements that would require an external file
    to faithfully reproduce. Each entry is a dict like:

        {"type": "logo", "description": "Wissen wordmark top-right on every page"}
        {"type": "font",  "description": "Custom condensed display face used on cover headlines"}
        {"type": "illustration", "description": "Hand-drawn cover illustration"}

    The Creator does not perform the vision analysis itself — it consumes
    the assessment. This function checks whether the supplied input files
    cover the implied inputs, and returns either:

        {"action": "proceed", "missing": []}                       — all good
        {"action": "proceed_with_omission", "missing": [...]}      — accept_omissions=True
        {"action": "escalate",  "missing": [...], "reason": str}   — needs user

    The orchestrator inspects the action and either continues to generation,
    surfaces the escalation to the user, or proceeds-with-omission and
    records the omitted inputs in the spec so the Verifier knows.
    """
    if not implied_inputs:
        return {"action": "proceed", "missing": []}

    supplied_logos = supplied_logos or []
    supplied_fonts = supplied_fonts or []

    # Map implied-input types to the supplied-input lists they correspond to.
    # Anything outside these mapped types is treated as "unmappable to a
    # supplied-input list" and considered missing if any are listed.
    coverage = {"logo": supplied_logos, "font": supplied_fonts}

    missing: list[dict] = []
    for impl in implied_inputs:
        t = impl.get("type")
        # If a corresponding supplied list exists and has at least one entry,
        # treat as covered. (Coarse — assumes any logo file covers any
        # logo-type implied input. The driver can be more nuanced when needed.)
        if t in coverage and coverage[t]:
            continue
        missing.append(impl)

    if not missing:
        return {"action": "proceed", "missing": []}

    if accept_omissions:
        return {
            "action": "proceed_with_omission",
            "missing": missing,
        }

    summary = "; ".join(
        f"{i.get('type', 'unknown')}: {i.get('description', '(no description)')}"
        for i in missing
    )
    return {
        "action": "escalate",
        "missing": missing,
        "reason": (
            f"The reference deck implies {len(missing)} input file(s) that "
            f"would be required to faithfully reproduce its visual language: "
            f"{summary}. None of these were supplied to the Creator. Generate "
            f"anyway (accept omissions), supply the missing files, or cancel."
        ),
    }


# ---------------------------------------------------------------------------
# Remediation — apply targeted fixes based on Verifier findings
# ---------------------------------------------------------------------------

# Markers wrapped around remediation-injected CSS so re-runs don't accumulate
# duplicate rules. Idempotent.
_REMEDIATION_MARKERS = {
    "F4": ("/* === remediation:F4-dark-cover BEGIN === */",
           "/* === remediation:F4-dark-cover END === */"),
    "F6": ("/* === remediation:F6-top-accent-rule BEGIN === */",
           "/* === remediation:F6-top-accent-rule END === */"),
}


def _strip_block_between(text: str, begin: str, end: str) -> str:
    """Remove any existing remediation block to keep the operation idempotent."""
    if begin not in text:
        return text
    pre, _, rest = text.partition(begin)
    _, _, post = rest.partition(end)
    return (pre.rstrip() + "\n" + post.lstrip()).strip() + "\n"


def _remediate_F4_dark_cover(library_dir: Path) -> dict:
    """Append CSS overrides giving the cover a dark-bleed treatment.

    Targets components.css. Idempotent — wraps the injection in markers so
    repeat calls replace rather than accumulate. Uses --color-accent-dark for
    the background and --color-bg for foreground text, with a warm-gold accent
    rule echoing the F6 top rule when both are applied.
    """
    components = library_dir / "styles" / "components.css"
    if not components.exists():
        return {
            "status": "remediation_not_implemented",
            "reason": f"components.css not found at {components}",
            "files_modified": [],
        }
    text = components.read_text()
    begin, end = _REMEDIATION_MARKERS["F4"]
    text = _strip_block_between(text, begin, end)

    block = f"""
{begin}
/* Dark cover variant. Reference deck uses a full-bleed dark cover with light
   text. The cover wrapper is .page-cover (set by cover.html via
   {{% block page_class %}}page-cover{{% endblock %}}); inner elements use
   .cover-title, .cover-subtitle, .cover-meta-{{label,value}}. We override
   them all to a light-on-dark treatment. */
.page-cover {{
  background: var(--color-accent-dark);
  color: var(--color-bg);
}}
.page-cover .cover-title {{
  color: var(--color-bg);
}}
.page-cover .cover-subtitle {{
  color: var(--color-bg);
  opacity: 0.85;
}}
.page-cover .cover-meta-label {{
  color: var(--color-warm);
}}
.page-cover .cover-meta-value {{
  color: var(--color-bg);
}}
.page-cover hr,
.page-cover .cover-rule {{
  border-color: var(--color-warm);
  opacity: 0.5;
}}
{end}
""".strip() + "\n"

    components.write_text(text.rstrip() + "\n\n" + block)
    return {
        "status": "applied",
        "files_modified": [str(components.relative_to(REPO_ROOT))],
        "summary": "Appended dark-cover override block to components.css.",
    }


def _remediate_F6_top_accent_rule(library_dir: Path) -> dict:
    """Add a thin warm-gold horizontal rule across the top of every page.

    Targets base.css. Uses ::before on .page so no template change is needed.
    Idempotent via markers.
    """
    base_css = library_dir / "styles" / "base.css"
    if not base_css.exists():
        return {
            "status": "remediation_not_implemented",
            "reason": f"base.css not found at {base_css}",
            "files_modified": [],
        }
    text = base_css.read_text()
    begin, end = _REMEDIATION_MARKERS["F6"]
    text = _strip_block_between(text, begin, end)

    block = f"""
{begin}
/* Top accent rule. Reference has a thin warm-gold horizontal rule across the
   very top of every page. We render it via .page::before so no template
   markup change is needed. The rule sits above the section marker and is
   z-indexed under content. */
.page {{
  position: relative;
}}
.page::before {{
  content: '';
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  height: 2px;
  background: var(--color-warm);
  z-index: 0;
}}
{end}
""".strip() + "\n"

    base_css.write_text(text.rstrip() + "\n\n" + block)
    return {
        "status": "applied",
        "files_modified": [str(base_css.relative_to(REPO_ROOT))],
        "summary": "Appended top-accent-rule block to base.css.",
    }


def _remediate_C1_rogue_hex(library_dir: Path, finding: dict) -> dict:
    """Replace literal hex codes in CSS with the closest manifest-palette token.

    Heuristic: for each rogue hex code listed in the finding's description,
    find the manifest palette token whose value is closest in RGB space.
    Replace `#hexvalue` text with `var(--token-name)` in the offending file.
    """
    manifest = json.loads((library_dir / "manifest.json").read_text())
    palette = manifest.get("palette", {})
    if not palette:
        return {"status": "remediation_not_implemented", "reason": "manifest has no palette tokens"}

    # Parse rogue hex codes from the finding description: looks like
    # "...hex color(s) ['#a8b0be', '#f3f0ea'] not in manifest..."
    hex_re = re.compile(r"#([0-9A-Fa-f]{3,8})")
    targets = finding.get("specific_targets", [])
    if not targets:
        return {"status": "remediation_not_implemented", "reason": "no specific_targets in finding"}

    def parse_rgb(h: str) -> tuple[int, int, int] | None:
        h = h.lstrip("#")
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        if len(h) >= 6:
            try:
                return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
            except ValueError:
                return None
        return None

    def distance(a, b):
        return sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5

    palette_rgbs: list[tuple[str, tuple[int, int, int]]] = []
    for token, hexv in palette.items():
        rgb = parse_rgb(hexv)
        if rgb is not None:
            palette_rgbs.append((token, rgb))

    files_modified: list[str] = []
    substitutions: list[str] = []
    for tgt in targets:
        tgt_path = REPO_ROOT / tgt if not Path(tgt).is_absolute() else Path(tgt)
        if not tgt_path.exists() or tgt_path.suffix != ".css":
            continue
        content = tgt_path.read_text()
        original = content
        manifest_hex_set = {hexv.lower() for hexv in palette.values()}
        # Build a unique literal→token mapping (deduped) so each hex is
        # substituted exactly once. Building the mapping first and then
        # running re.sub with a word-boundary pattern avoids two bugs:
        #   1. str.replace() is global; running it inside a per-match loop
        #      compounds substitutions and produces nested wrappers.
        #   2. Embedding the literal hex in an inline comment means the
        #      replacement string itself contains a matchable hex, which
        #      gets re-substituted on subsequent iterations. (CSS comments
        #      don't nest, so nested wrappers also produce malformed CSS
        #      that browsers silently ignore.)
        mapping: dict[str, str] = {}
        for m in hex_re.finditer(original):
            literal = "#" + m.group(1)
            ll = literal.lower()
            if ll in manifest_hex_set or ll in {"#fff", "#ffffff", "#000", "#000000"}:
                continue
            if ll in mapping:
                continue
            rgb = parse_rgb(literal)
            if rgb is None:
                continue
            nearest_token, _ = min(palette_rgbs, key=lambda p: distance(rgb, p[1]))
            mapping[ll] = nearest_token

        # Apply each substitution exactly once via a regex that matches the
        # literal as a whole token (not inside an already-substituted
        # comment). The replacement is just var(--token) — documentation of
        # the swap goes in the substitutions list returned to the caller,
        # not into the CSS.
        for literal, token in mapping.items():
            # Match the literal hex when it appears as a CSS color value
            # (preceded by `:`, whitespace, or `,` and not already inside a
            # var() call). A simple word-boundary suffix is enough to avoid
            # matching inside a longer hex string.
            pattern = re.compile(re.escape(literal) + r"\b", re.IGNORECASE)
            new_content, n = pattern.subn(f"var({token})", content)
            if n > 0:
                content = new_content
                substitutions.append(f"{tgt}: {literal} → {token} ({n} occurrence{'s' if n != 1 else ''})")

        if content != original:
            tgt_path.write_text(content)
            files_modified.append(str(tgt_path.relative_to(REPO_ROOT)))

    if not files_modified:
        return {"status": "remediation_not_implemented", "reason": "no rogue hex codes substituted (already clean or no matches)"}
    return {
        "status": "applied",
        "files_modified": files_modified,
        "summary": f"Replaced {len(substitutions)} literal hex codes with closest manifest-palette tokens.",
        "substitutions": substitutions,
    }


def remediate(library_path: str | Path, verifier_findings: list[dict]) -> dict:
    """Apply targeted fixes to an existing library based on Verifier feedback.

    Iterates through ERROR-severity findings in finding order and calls the
    matching per-check remediation helper. WARNINGs that are clearly
    informational (F1 accent-token soft warnings, A1 visual-similarity,
    etc.) are skipped with explicit reasoning rather than silently ignored.

    Returns:
        {
            "remediation_attempts": [
                {
                    "finding_layer": str,
                    "finding_severity": str,
                    "status": "applied" | "remediation_not_implemented" | "skipped",
                    "reason": str (when not applied),
                    "summary": str (when applied),
                    "files_modified": [...],
                },
                ...
            ],
            "files_modified": [unique list of files changed across all attempts],
        }
    """
    if not isinstance(library_path, Path):
        library_path = Path(library_path)
    if not library_path.is_absolute():
        library_path = REPO_ROOT / library_path

    attempts: list[dict] = []
    all_files_modified: set[str] = set()

    # Sort findings: ERRORs first, then WARNINGs (NOTE/SKIPPED never trigger
    # remediation).
    sev_order = {"ERROR": 0, "WARNING": 1, "NOTE": 2, "SKIPPED": 3}
    sorted_findings = sorted(verifier_findings, key=lambda f: sev_order.get(f.get("severity", "NOTE"), 9))

    for f in sorted_findings:
        layer = f.get("layer", "")
        severity = f.get("severity", "")
        attempt: dict = {
            "finding_layer": layer,
            "finding_severity": severity,
        }

        if severity not in ("ERROR", "WARNING"):
            attempt["status"] = "skipped"
            attempt["reason"] = "Severity is NOTE/SKIPPED — no remediation needed."
            attempts.append(attempt)
            continue

        # ERROR-severity remediations (load-bearing fixes).
        if layer == "F4" and severity == "ERROR":
            result = _remediate_F4_dark_cover(library_path)
        elif layer == "F6" and severity == "ERROR":
            result = _remediate_F6_top_accent_rule(library_path)
        elif layer == "C1":
            # C1 rogue-hex remediation works for both ERROR and WARNING; the
            # heuristic substitution is the same.
            result = _remediate_C1_rogue_hex(library_path, f)
        # WARNINGs that are informational only — explicitly skip.
        elif layer == "F1" and severity == "WARNING":
            result = {
                "status": "skipped",
                "reason": "F1 accent-token warnings reflect pixel-area-clustering noise, not actual palette drift. Informational; no remediation.",
            }
        elif layer == "A1" and severity == "WARNING":
            result = {
                "status": "skipped",
                "reason": "A1 (visual similarity) is informational; resolution depends on F4/F6 remediation, which is handled separately.",
            }
        elif layer == "C2" and severity == "WARNING":
            # C2 (literal font-sizes) is implementable in principle but the
            # heuristic substitution is brittle — a 13px in components.css
            # could legitimately map to --text-section-marker (13px) or
            # --text-section-label (13px) and the wrong choice produces
            # invisible inconsistency. Mark as not-implemented for honesty
            # rather than producing an unsafe fix.
            result = {
                "status": "remediation_not_implemented",
                "reason": "C2 substitution is brittle — multiple --text-* tokens may share the same px value, making the safe replacement ambiguous. Recommend manual edit of the affected files.",
            }
        elif layer == "R3" and severity == "WARNING":
            # Render-overflow warnings reflect content not template — Writer's
            # job, not Creator's.
            result = {
                "status": "skipped",
                "reason": "R3 overflow warnings route to Writer (content too long), not Creator (template).",
            }
        else:
            result = {
                "status": "remediation_not_implemented",
                "reason": f"No remediation handler implemented for {layer} at severity {severity}.",
            }

        attempt.update(result)
        attempts.append(attempt)
        for fpath in result.get("files_modified") or []:
            all_files_modified.add(fpath)

    return {
        "remediation_attempts": attempts,
        "files_modified": sorted(all_files_modified),
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _cli() -> int:
    parser = argparse.ArgumentParser(
        description="Template Creator — generate a template library from a reference PDF."
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_r = sub.add_parser("rasterize", help="Convert PDF pages to PNG images.")
    p_r.add_argument("--pdf", required=True)
    p_r.add_argument("--out", required=True)
    p_r.add_argument("--dpi", type=int, default=200)

    p_p = sub.add_parser("palette", help="Extract top colors from a directory of images.")
    p_p.add_argument("--images", required=True, help="Directory of PNG images")
    p_p.add_argument("--top", type=int, default=8)

    p_g = sub.add_parser("generate", help="Generate a library from a spec JSON file.")
    p_g.add_argument("--spec", required=True)
    p_g.add_argument("--library", required=True)
    p_g.add_argument("--src-library", default="consulting-style-bold")

    p_s = sub.add_parser("render-sample", help="Render the sample PDF for a library.")
    p_s.add_argument("--library", required=True)

    args = parser.parse_args()

    if args.cmd == "rasterize":
        paths = rasterize_pdf(Path(args.pdf), Path(args.out), dpi=args.dpi)
        for p in paths:
            print(p)
        return 0

    if args.cmd == "palette":
        images = sorted(Path(args.images).glob("*.png"))
        if not images:
            print(f"No PNGs in {args.images}", file=sys.stderr)
            return 2
        for hex_code, count in extract_palette(images, n_colors=args.top):
            print(f"{hex_code}\t{count}")
        return 0

    if args.cmd == "generate":
        spec = json.loads(Path(args.spec).read_text())
        library = args.library
        out_dir = TEMPLATES_ROOT / library
        out_dir.mkdir(parents=True, exist_ok=True)

        copy_templates(library, src_library=args.src_library)
        generate_manifest(spec, out_dir / "manifest.json", src_library=args.src_library)
        generate_tokens_css(spec, out_dir / "styles" / "tokens.css")
        copy_sample_content(library, src_library=args.src_library)

        print(f"Generated library at {out_dir}")
        print(f"  manifest.json, styles/{{base,components,tokens}}.css, templates/*.html, samples/content.json")
        print(f"Run `--cmd render-sample --library {library}` to produce samples/sample.pdf")
        return 0

    if args.cmd == "render-sample":
        rc, out, err = render_sample(args.library)
        if out:
            print(out)
        if err:
            print(err, file=sys.stderr)
        return rc

    return 2


if __name__ == "__main__":
    raise SystemExit(_cli())
