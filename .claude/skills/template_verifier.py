"""
template-verifier — four-layer quality gate for generated template
libraries. Layers 1–3 are deterministic; Layer 4 is bounded vision
review fed in by the driving agent.

Returns a structured verdict the Creator can consume in its retry loop
and writes a human-readable verification-report.md.

Canonical methodology lives at specs/template-verifier.md.
The post_render_validator (.claude/skills/post_render_validator.py) is reused
for Layer 3 R2 / R3 / R4 checks.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from dataclasses import dataclass, field, asdict
from datetime import date
from pathlib import Path
from typing import Iterable

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILLS_DIR = Path(__file__).resolve().parent
TEMPLATES_ROOT = REPO_ROOT / "templates"
RENDER_SCRIPT = REPO_ROOT / "render.py"
POST_RENDER_VALIDATOR = SKILLS_DIR / "post_render_validator.py"

# Universal hex-color exemptions for C1 — pure black and white are always fine.
UNIVERSAL_COLOR_EXEMPTIONS = {"#000", "#000000", "#fff", "#ffff", "#ffffff"}

# Perceptual-distance thresholds for F1.
# Using Euclidean distance in RGB space — coarse but fits the use case
# (matching extracted-from-PDF clusters to a manually-authored manifest
# palette). For primary colors we want a tighter bound; for accents,
# more tolerance.
F1_PRIMARY_THRESHOLD = 30   # RGB Euclidean distance
F1_ACCENT_THRESHOLD = 50

# Manifest palette tokens treated as "primary" — failures here are
# higher-severity than failures on accent/structural tokens. Only background
# and primary text count as "primary" because accent colors used sparingly
# (e.g., warm-rust at 3 places per spec) won't dominate pixel area in any
# rasterized reference and will always appear far from the top-N color
# clusters. Treating accents as primary produces false-positive ERRORs on
# self-checks of correct libraries; accents are WARNING max.
PRIMARY_TOKEN_NAMES = {"--color-bg", "--color-ink"}


# ---------------------------------------------------------------------------
# Structured finding type
# ---------------------------------------------------------------------------

@dataclass
class Finding:
    layer: str  # F1, F2, ..., F7, C1, ..., R1, ..., A1, A2
    severity: str  # ERROR | WARNING | NOTE | SKIPPED
    description: str
    remediation: str = ""
    specific_targets: list[str] = field(default_factory=list)
    # When True, this finding cannot be auto-fixed by the Creator's retry
    # loop — it requires user action (e.g., supplying a missing logo file,
    # changing the spec, accepting an omission). The orchestrator filters
    # these out of the retry feed and surfaces them separately.
    user_action_required: bool = False

    def to_dict(self) -> dict:
        return asdict(self)

    def is_creator_actionable(self) -> bool:
        """A finding is creator-actionable when it's an ERROR the retry loop
        could feasibly fix. user_action_required findings are by definition
        not creator-actionable.
        """
        return self.severity == "ERROR" and not self.user_action_required


# ---------------------------------------------------------------------------
# Color helpers
# ---------------------------------------------------------------------------

HEX_RE = re.compile(r"#([0-9A-Fa-f]{3,8})\b")


def _parse_hex(h: str) -> tuple[int, int, int] | None:
    """Parse #RGB / #RRGGBB / #RRGGBBAA into a (r, g, b) tuple."""
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) >= 6:
        try:
            r = int(h[0:2], 16)
            g = int(h[2:4], 16)
            b = int(h[4:6], 16)
            return r, g, b
        except ValueError:
            return None
    return None


def _rgb_distance(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    """Euclidean distance in RGB space."""
    return sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5


def _normalize_hex(h: str) -> str:
    rgb = _parse_hex(h)
    if rgb is None:
        return h.lower()
    return "#{:02x}{:02x}{:02x}".format(*rgb)


# ---------------------------------------------------------------------------
# Layer 1 — Fidelity (deterministic part: F1)
# ---------------------------------------------------------------------------

def _extract_reference_palette(reference_pdf: Path, top_n: int = 10) -> list[tuple[tuple[int, int, int], int]]:
    """Extract dominant colors from a reference PDF.

    Returns [((r, g, b), pixel_count), ...] sorted by count.
    Reuses the Creator's palette-extraction approach (coarse quantization
    on rasterized pages).
    """
    sys.path.insert(0, str(SKILLS_DIR))
    try:
        import template_creator as tc
    except ImportError:
        return []

    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        out_dir = Path(tmp)
        try:
            paths = tc.rasterize_pdf(reference_pdf, out_dir, dpi=120)
        except Exception:
            return []
        # Use existing extract_palette helper, then re-parse hex back to rgb tuples.
        palette = tc.extract_palette(paths, n_colors=top_n)
        result: list[tuple[tuple[int, int, int], int]] = []
        for hex_code, count in palette:
            rgb = _parse_hex(hex_code)
            if rgb is not None:
                result.append((rgb, count))
        return result


def check_F1_palette(library_dir: Path, reference_pdf: Path) -> list[Finding]:
    """For each manifest palette token, find the nearest reference color.

    ERROR if a primary token has no reference color within F1_PRIMARY_THRESHOLD.
    WARNING if an accent token has no reference color within F1_ACCENT_THRESHOLD.
    """
    findings: list[Finding] = []
    manifest_path = library_dir / "manifest.json"
    if not manifest_path.exists():
        return [Finding("F1", "ERROR", f"Library has no manifest.json at {manifest_path}", "Generate a valid manifest.", [str(manifest_path)])]

    manifest = json.loads(manifest_path.read_text())
    palette = manifest.get("palette", {})
    if not palette:
        return [Finding("F1", "ERROR", "Manifest has empty palette.", "Populate manifest.palette.", [str(manifest_path)])]

    if not reference_pdf.exists():
        return [Finding("F1", "SKIPPED", f"Reference PDF not found at {reference_pdf}", "Provide a reference PDF or run in defaults mode.", [])]

    ref_palette = _extract_reference_palette(reference_pdf, top_n=12)
    if not ref_palette:
        return [Finding("F1", "SKIPPED", "Could not extract reference palette (rasterization failed or image library unavailable).", "Verify pdf2image/Pillow/poppler are installed.", [])]

    ref_rgbs = [rgb for rgb, _ in ref_palette]

    for token, hex_value in palette.items():
        rgb = _parse_hex(hex_value)
        if rgb is None:
            findings.append(Finding(
                "F1", "WARNING",
                f"Manifest palette token {token} has unparseable hex value {hex_value!r}.",
                "Verify the hex format in the manifest.",
                [str(manifest_path)],
            ))
            continue
        distances = [_rgb_distance(rgb, rref) for rref in ref_rgbs]
        nearest_idx = min(range(len(distances)), key=lambda i: distances[i])
        nearest_dist = distances[nearest_idx]
        nearest_rgb = ref_rgbs[nearest_idx]
        nearest_hex = "#{:02X}{:02X}{:02X}".format(*nearest_rgb)
        is_primary = token in PRIMARY_TOKEN_NAMES
        threshold = F1_PRIMARY_THRESHOLD if is_primary else F1_ACCENT_THRESHOLD
        if nearest_dist > threshold:
            sev = "ERROR" if is_primary else "WARNING"
            findings.append(Finding(
                "F1", sev,
                f"Palette token {token} ({hex_value}) has no near-match in the reference's dominant colors. "
                f"Nearest: {nearest_hex} (distance={nearest_dist:.1f}, threshold={threshold}).",
                f"Either pick a hex closer to {nearest_hex} from the reference's palette, or confirm the divergence is intentional.",
                [str(manifest_path), str(library_dir / "styles" / "tokens.css")],
            ))
    if not findings:
        findings.append(Finding(
            "F1", "NOTE",
            f"Palette match: all {len(palette)} manifest tokens have a near-match within tolerance among the top {len(ref_palette)} reference colors.",
            "",
            [],
        ))
    return findings


# ---------------------------------------------------------------------------
# Layer 2 — Internal consistency (deterministic)
# ---------------------------------------------------------------------------

def _scan_files(library_dir: Path, suffixes: tuple[str, ...]) -> list[Path]:
    out: list[Path] = []
    for sub in ("styles", "templates"):
        d = library_dir / sub
        if d.exists():
            for ext in suffixes:
                out.extend(d.rglob(f"*.{ext}"))
    return out


def check_C1_single_palette(library_dir: Path) -> list[Finding]:
    """Hex codes in CSS+HTML must be in manifest palette, or universally exempt."""
    findings: list[Finding] = []
    manifest = json.loads((library_dir / "manifest.json").read_text())
    palette_hexes = {_normalize_hex(v) for v in manifest.get("palette", {}).values()}

    rogue_by_file: dict[str, set[str]] = {}
    files = _scan_files(library_dir, ("css", "html"))
    for f in files:
        text = f.read_text()
        for m in HEX_RE.finditer(text):
            full = "#" + m.group(1)
            norm = _normalize_hex(full)
            if norm in UNIVERSAL_COLOR_EXEMPTIONS:
                continue
            if norm in palette_hexes:
                continue
            rogue_by_file.setdefault(str(f.relative_to(library_dir)), set()).add(norm)

    for fpath, hexes in sorted(rogue_by_file.items()):
        findings.append(Finding(
            "C1", "WARNING",
            f"{fpath}: hex color(s) {sorted(hexes)} not in manifest palette and not in universal exemption list.",
            "Move the color into the manifest palette as a named token, or replace the literal with the closest existing token.",
            [str(library_dir / fpath)],
        ))
    if not findings:
        findings.append(Finding(
            "C1", "NOTE",
            f"Single palette: scanned {len(files)} CSS+HTML files; all non-exempt hex codes are in the manifest palette.",
            "",
            [],
        ))
    return findings


def check_C2_type_scale(library_dir: Path) -> list[Finding]:
    """font-size declarations should reference --text-* tokens, not literal px.

    Tokens.css itself declares --text-* values; ignore that file. Other CSS
    files should use var(--text-*) rather than literal sizes.
    """
    findings: list[Finding] = []
    fixed_size_re = re.compile(r"font-size:\s*([0-9]+(?:\.[0-9]+)?px)\s*;", re.IGNORECASE)
    rogue: dict[str, list[str]] = {}
    for f in _scan_files(library_dir, ("css",)):
        if f.name == "tokens.css":
            continue
        for m in fixed_size_re.finditer(f.read_text()):
            rel = str(f.relative_to(library_dir))
            rogue.setdefault(rel, []).append(m.group(1))
    for fpath, sizes in sorted(rogue.items()):
        findings.append(Finding(
            "C2", "WARNING",
            f"{fpath}: literal font-size value(s) {sizes} — should reference --text-* tokens.",
            "Replace literal pixel sizes with var(--text-*) tokens declared in tokens.css.",
            [str(library_dir / fpath)],
        ))
    if not findings:
        findings.append(Finding(
            "C2", "NOTE",
            "Type scale: no literal font-size declarations outside tokens.css. All sizes route through --text-* tokens.",
            "",
            [],
        ))
    return findings


def check_C3_footer_consistency(library_dir: Path) -> list[Finding]:
    """All content templates should inherit footer from _base.html (or override consistently)."""
    findings: list[Finding] = []
    tpl_dir = library_dir / "templates"
    if not tpl_dir.exists():
        return [Finding("C3", "ERROR", "templates/ directory missing.", "Restore the templates directory.", [str(tpl_dir)])]
    base = tpl_dir / "_base.html"
    if not base.exists():
        return [Finding("C3", "ERROR", "_base.html missing — no shared footer block.", "Add _base.html with a footer block.", [str(base)])]

    overrides: list[str] = []
    for f in tpl_dir.glob("*.html"):
        if f.name == "_base.html":
            continue
        text = f.read_text()
        # Templates are Jinja; an override of footer block looks like:
        #   {% block footer %}...{% endblock %}
        if re.search(r"\{%\s*block\s+footer\s*%\}", text):
            overrides.append(f.name)

    # In consulting-style-bold, cover.html and section-break.html legitimately
    # override the footer (no footer on those slides). So overrides are only
    # a problem if MANY templates override — that suggests inconsistency.
    if len(overrides) > 4:
        findings.append(Finding(
            "C3", "WARNING",
            f"{len(overrides)} templates override the footer block: {overrides}. "
            f"Expected 0–4 (cover, section-break typically don't carry the footer).",
            "Audit the footer overrides for consistency; consider centralizing in _base.html.",
            [str(tpl_dir / name) for name in overrides],
        ))
    else:
        findings.append(Finding(
            "C3", "NOTE",
            f"Footer treatment: {len(overrides)} expected overrides ({overrides}); rest inherit from _base.html.",
            "",
            [],
        ))
    return findings


def check_C4_section_marker_consistency(library_dir: Path) -> list[Finding]:
    """Section-marker block override pattern check."""
    findings: list[Finding] = []
    tpl_dir = library_dir / "templates"
    overrides: list[str] = []
    for f in tpl_dir.glob("*.html"):
        if f.name == "_base.html":
            continue
        text = f.read_text()
        if re.search(r"\{%\s*block\s+section_(marker|number)\s*%\}", text):
            overrides.append(f.name)
    if len(overrides) > 4:
        findings.append(Finding(
            "C4", "WARNING",
            f"{len(overrides)} templates override the section_marker / section_number block: {overrides}.",
            "Audit overrides — typically only cover, close, section-break override.",
            [str(tpl_dir / name) for name in overrides],
        ))
    else:
        findings.append(Finding(
            "C4", "NOTE",
            f"Section-marker treatment: {len(overrides)} overrides; rest inherit.",
            "",
            [],
        ))
    return findings


def check_C5_logo_consistency(library_dir: Path) -> list[Finding]:
    """If the manifest declares logo variants, all relevant slide types reference them."""
    findings: list[Finding] = []
    manifest = json.loads((library_dir / "manifest.json").read_text())
    logo_block = manifest.get("logo")
    if not logo_block:
        findings.append(Finding(
            "C5", "NOTE",
            "Manifest does not declare a logo block — logo placement check N/A.",
            "",
            [],
        ))
        return findings
    # If logo is declared, every slide_type with a logo_variant key in its
    # entry should have a matching variant defined in logo.variants.
    declared_variants = set((logo_block.get("variants") or {}).keys())
    misses: list[str] = []
    for st_name, st_def in manifest.get("slide_types", {}).items():
        variant = st_def.get("logo_variant")
        if variant and variant not in declared_variants:
            misses.append(f"{st_name} → {variant}")
    if misses:
        findings.append(Finding(
            "C5", "ERROR",
            f"Slide types reference undefined logo variants: {misses}.",
            "Add the missing variant entries to manifest.logo.variants, or remove the logo_variant key from the slide type.",
            [str(library_dir / "manifest.json")],
        ))
    else:
        findings.append(Finding(
            "C5", "NOTE",
            f"Logo placement: {len(declared_variants)} variants declared; all slide-type references resolve.",
            "",
            [],
        ))
    return findings


# ---------------------------------------------------------------------------
# Layer 3 — Render quality (mechanical)
# ---------------------------------------------------------------------------

def check_R1_renders_successfully(library_dir: Path) -> list[Finding]:
    """Render the library's sample. Pass = exit 0. Fail = exit non-zero."""
    library_name = library_dir.name
    content_json = library_dir / "samples" / "content.json"
    output_pdf = library_dir / "samples" / "sample.pdf"
    if not content_json.exists():
        return [Finding(
            "R1", "ERROR",
            f"Library has no samples/content.json at {content_json}.",
            "Add a sample content file (the Creator's copy_sample_content() helper produces one).",
            [str(content_json)],
        )]
    cmd = [
        sys.executable, str(RENDER_SCRIPT),
        "--content", str(content_json),
        "--library", library_name,
        "--output", str(output_pdf),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode == 0:
        return [Finding(
            "R1", "NOTE",
            f"Sample rendered successfully: {output_pdf}",
            "",
            [],
        )]
    return [Finding(
        "R1", "ERROR",
        f"render.py exited {proc.returncode}. stderr (truncated): {proc.stderr.strip()[:600]}",
        "Inspect the rendered HTML and Jinja templates; the most common cause is a missing field in samples/content.json or a slide_type not in the manifest.",
        [str(content_json), str(library_dir / "manifest.json")],
    )]


def check_post_render(library_dir: Path) -> list[Finding]:
    """Run the existing post_render_validator against the library's sample.

    Folds its findings into R2 (fonts) / R3 (overflow) / R4 (contrast) buckets.
    """
    findings: list[Finding] = []
    content_json = library_dir / "samples" / "content.json"
    if not content_json.exists():
        return [Finding("R3", "SKIPPED", "No samples/content.json — cannot run post-render checks.", "Add a sample content file.", [str(content_json)])]
    library_name = library_dir.name
    out_json = library_dir / "samples" / "post-render-report.json"
    out_md = library_dir / "samples" / "post-render-report.md"
    cmd = [
        sys.executable, str(POST_RENDER_VALIDATOR),
        "--content", str(content_json),
        "--library", library_name,
        "--out-json", str(out_json),
        "--out-md", str(out_md),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if not out_json.exists():
        return [Finding(
            "R3", "ERROR",
            f"post-render-validator failed to produce a report. stderr: {proc.stderr.strip()[:400]}",
            "Investigate post_render_validator.py invocation; this typically means Playwright isn't installed or chromium isn't downloaded.",
            [str(POST_RENDER_VALIDATOR)],
        )]
    report = json.loads(out_json.read_text())
    sub_findings = report.get("findings", [])
    if not sub_findings:
        findings.append(Finding(
            "R3", "NOTE",
            f"Post-render validator passed cleanly on {report.get('pages', '?')} pages.",
            "",
            [],
        ))
        return findings

    # Map post-render check IDs to verifier R-buckets:
    # L1 (overflow) → R3; L6 (font fallback) → R2; L7 (contrast) → R4; rest → R3
    map_layer = {"L1": "R3", "L6": "R2", "L7": "R4"}
    map_severity = {"error": "ERROR", "warning": "WARNING"}
    for sf in sub_findings:
        rid = map_layer.get(sf.get("check"), "R3")
        sev = map_severity.get(sf.get("severity", "warning"), "WARNING")
        findings.append(Finding(
            rid, sev,
            f"post-render {sf.get('check')} on page {sf.get('page', '?')}: {sf.get('message', '')}",
            f"Routed by post_render_validator to {sf.get('routes_to', 'Producer')}.",
            [str(out_md)],
        ))
    return findings


# ---------------------------------------------------------------------------
# Layer 4 + driver-vision Layer 1 (F2-F6) — fold-in helper
# ---------------------------------------------------------------------------

def fold_vision_findings(vision_findings: dict | None) -> list[Finding]:
    """Convert a dict of driver-supplied vision findings into Finding objects.

    Expected keys: F2, F3, F4, F5, F6, F7, A1, A2.

    F2-F6 and A1-A2 are single findings (one dict per key). F7 is special:
    it is a discovery-driven check ("which persistent reference elements
    are missing from the library?"), so its value can be EITHER a single
    finding dict OR a list of finding dicts.

    Findings may include `user_action_required: true` to signal that the
    finding cannot be auto-fixed by the Creator's retry loop (e.g., F5
    Mode B — reference shows a wordmark but no logo file was supplied).

    Missing keys are reported as SKIPPED so the report is honest about
    what was assessed.
    """
    single_keys = ["F2", "F3", "F4", "F5", "F6", "A1", "A2"]
    out: list[Finding] = []

    def _to_finding(key: str, v: dict) -> Finding:
        return Finding(
            layer=key,
            severity=v.get("severity", "NOTE"),
            description=v.get("description", ""),
            remediation=v.get("remediation", ""),
            specific_targets=v.get("specific_targets", []),
            user_action_required=bool(v.get("user_action_required", False)),
        )

    if vision_findings is None:
        for k in single_keys + ["F7"]:
            out.append(Finding(k, "SKIPPED", f"{k}: vision assessment not provided. Driver-side judgment required.", "", []))
        return out

    for k in single_keys:
        v = vision_findings.get(k)
        if v is None:
            out.append(Finding(k, "SKIPPED", f"{k}: vision assessment not provided.", "", []))
        else:
            out.append(_to_finding(k, v))

    # F7 — discovery-driven, may be a list of findings.
    f7 = vision_findings.get("F7")
    if f7 is None:
        out.append(Finding(
            "F7", "SKIPPED",
            "F7: vision assessment not provided. Driver-side judgment required (looking for persistent reference elements missing from the library).",
            "", [],
        ))
    elif isinstance(f7, list):
        if not f7:
            out.append(Finding(
                "F7", "NOTE",
                "F7: persistent-element completeness check ran; no missing persistent elements identified beyond what F4/F6 already cover.",
                "", [],
            ))
        else:
            for v in f7:
                out.append(_to_finding("F7", v))
    else:
        # single dict treated as a one-element list
        out.append(_to_finding("F7", f7))

    return out


# ---------------------------------------------------------------------------
# Verdict assembly
# ---------------------------------------------------------------------------

def compute_verdict(findings: list[Finding], retry_count: int) -> tuple[str, int]:
    """Compute final verdict from finding severities.

    Verdict logic:
    - Any creator-actionable ERROR (severity=ERROR, user_action_required=False)
      → NEEDS_RETRY (or ESCALATE_TO_USER if retry budget exhausted).
    - Else if any WARNING or any user_action_required ERROR → PASS_WITH_NOTES.
      (User-action ERRORs don't block PASS_WITH_NOTES because retrying won't
      help; the orchestrator surfaces them separately for user attention.)
    - Else → PASS.

    Returns (verdict, retry_budget_remaining).
    """
    creator_actionable_errors = [f for f in findings if f.is_creator_actionable()]
    user_action_findings = [f for f in findings if f.user_action_required]
    has_warning = any(f.severity == "WARNING" for f in findings)
    retry_budget = max(0, 3 - retry_count)

    if creator_actionable_errors:
        if retry_budget == 0:
            return "ESCALATE_TO_USER", 0
        return "NEEDS_RETRY", retry_budget
    if has_warning or user_action_findings:
        return "PASS_WITH_NOTES", retry_budget
    return "PASS", retry_budget


# ---------------------------------------------------------------------------
# Report writer
# ---------------------------------------------------------------------------

def _layer_for(check_id: str) -> str:
    if check_id.startswith("F"):
        return "Layer 1 — Fidelity"
    if check_id.startswith("C"):
        return "Layer 2 — Internal consistency"
    if check_id.startswith("R"):
        return "Layer 3 — Render quality"
    if check_id.startswith("A"):
        return "Layer 4 — Aesthetic match"
    return "Other"


def write_verification_report(library_dir: Path, verdict: str, retry_count: int, retry_budget_remaining: int, findings: list[Finding], reference: Path | None) -> Path:
    dst = library_dir / "verification-report.md"
    today = date.today().isoformat()

    # Group by layer
    grouped: dict[str, list[Finding]] = {}
    for f in findings:
        grouped.setdefault(_layer_for(f.layer), []).append(f)

    lines: list[str] = []
    lines.append(f"# Verification Report — {library_dir.name}")
    lines.append("")
    lines.append(f"**Date:** {today}")
    lines.append(f"**Reference:** {reference if reference else '(none)'}")
    lines.append(f"**Verdict:** **{verdict}**")
    lines.append(f"**Retry pass:** {retry_count} (budget remaining: {retry_budget_remaining})")
    lines.append("")
    counts = {"ERROR": 0, "WARNING": 0, "NOTE": 0, "SKIPPED": 0}
    for f in findings:
        counts[f.severity] = counts.get(f.severity, 0) + 1
    user_action_count = sum(1 for f in findings if f.user_action_required)
    lines.append(f"**Findings:** {counts['ERROR']} error · {counts['WARNING']} warning · {counts['NOTE']} note · {counts['SKIPPED']} skipped")
    if user_action_count:
        lines.append(f"**User action required on:** {user_action_count} finding(s) (see section below)")
    lines.append("")

    for layer in ["Layer 1 — Fidelity", "Layer 2 — Internal consistency", "Layer 3 — Render quality", "Layer 4 — Aesthetic match"]:
        layer_findings = grouped.get(layer, [])
        if not layer_findings:
            continue
        lines.append(f"## {layer}")
        lines.append("")
        for f in layer_findings:
            lines.append(f"### {f.layer} — {f.severity}")
            lines.append("")
            lines.append(f"{f.description}")
            if f.remediation:
                lines.append("")
                lines.append(f"**Remediation:** {f.remediation}")
            if f.specific_targets:
                lines.append("")
                lines.append("**Targets:**")
                for t in f.specific_targets:
                    lines.append(f"- `{t}`")
            lines.append("")

    # User-action section — surfaced separately because retry won't fix these
    user_action_findings = [f for f in findings if f.user_action_required]
    if user_action_findings:
        lines.append("## User action required")
        lines.append("")
        lines.append("These findings cannot be auto-fixed by the Creator's retry loop. "
                     "They require user input (supplying a missing file, accepting an "
                     "omission, or changing the spec).")
        lines.append("")
        for f in user_action_findings:
            lines.append(f"- **{f.layer}** ({f.severity}): {f.description}")
            if f.remediation:
                lines.append(f"  - Remediation: {f.remediation}")
        lines.append("")

    # Routing summary for retry consumers — partitioned into creator-actionable
    # and user-actionable groups. The orchestrator feeds only the
    # creator-actionable group into the Creator's retry loop.
    creator_errors = [f for f in findings if f.is_creator_actionable()]
    if creator_errors or user_action_findings:
        lines.append("## Retry guidance (structured)")
        lines.append("")
        lines.append("```json")
        retry_payload = {
            "verdict": verdict,
            "retry_count": retry_count,
            "retry_budget_remaining": retry_budget_remaining,
            "creator_actionable": [f.to_dict() for f in creator_errors],
            "user_actionable": [f.to_dict() for f in user_action_findings],
        }
        lines.append(json.dumps(retry_payload, indent=2))
        lines.append("```")
        lines.append("")

    dst.write_text("\n".join(lines))
    return dst


# ---------------------------------------------------------------------------
# Top-level verify()
# ---------------------------------------------------------------------------

def verify(
    library: str | Path,
    reference: str | Path | None = None,
    vision_findings: dict | None = None,
    retry_count: int = 0,
    threshold: str = "moderate",
) -> dict:
    """Run all four layers and produce a verdict.

    Args:
        library: path to the library directory (e.g., "templates/consulting-style-bold").
        reference: path to the reference PDF (Layer 1 + Layer 4). If None,
                   Layer 1 fidelity is skipped.
        vision_findings: optional dict of driver-supplied vision findings.
                         See fold_vision_findings() for the expected shape.
        retry_count: which retry pass we're on (0 = first run).
        threshold: layer-4 similarity threshold (informational).

    Returns the structured result + writes verification-report.md.
    """
    if not isinstance(library, Path):
        library = Path(library)
    if not library.is_absolute():
        library = REPO_ROOT / library
    if reference is not None:
        if not isinstance(reference, Path):
            reference = Path(reference)
        if not reference.is_absolute():
            reference = REPO_ROOT / reference

    findings: list[Finding] = []

    # Pre-flight
    if not library.exists():
        return {
            "verdict": "ESCALATE_TO_USER",
            "retry_count": retry_count,
            "retry_budget_remaining": 0,
            "findings": [Finding("R1", "ERROR", f"Library directory missing: {library}", "Generate the library first.", [str(library)]).to_dict()],
            "report_path": None,
        }
    manifest_path = library / "manifest.json"
    if not manifest_path.exists():
        return {
            "verdict": "ESCALATE_TO_USER",
            "retry_count": retry_count,
            "retry_budget_remaining": 0,
            "findings": [Finding("C5", "ERROR", f"Library has no manifest.json", "Run the Creator's manifest generation step.", [str(manifest_path)]).to_dict()],
            "report_path": None,
        }

    # Layer 1 — Fidelity (deterministic part: F1 only)
    if reference is not None:
        findings.extend(check_F1_palette(library, reference))
    else:
        findings.append(Finding("F1", "SKIPPED", "No reference PDF supplied — Layer 1 fidelity checks skipped.", "Provide a reference PDF if visual fidelity matters.", []))

    # Layer 1 vision (F2–F6) — fold in driver findings, or mark skipped
    findings.extend([f for f in fold_vision_findings(vision_findings) if f.layer.startswith("F")])

    # Layer 2 — Internal consistency (deterministic)
    findings.extend(check_C1_single_palette(library))
    findings.extend(check_C2_type_scale(library))
    findings.extend(check_C3_footer_consistency(library))
    findings.extend(check_C4_section_marker_consistency(library))
    findings.extend(check_C5_logo_consistency(library))

    # Layer 3 — Render quality (mechanical)
    r1 = check_R1_renders_successfully(library)
    findings.extend(r1)
    # Only run post-render checks if the render itself succeeded
    if all(f.severity != "ERROR" for f in r1):
        findings.extend(check_post_render(library))

    # Layer 4 — Aesthetic (driver-vision A1/A2)
    findings.extend([f for f in fold_vision_findings(vision_findings) if f.layer.startswith("A")])

    # Compute verdict
    verdict, retry_budget_remaining = compute_verdict(findings, retry_count)

    report_path = write_verification_report(
        library, verdict, retry_count, retry_budget_remaining, findings,
        reference=reference,
    )

    return {
        "verdict": verdict,
        "retry_count": retry_count,
        "retry_budget_remaining": retry_budget_remaining,
        "findings": [f.to_dict() for f in findings],
        "report_path": str(report_path),
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _cli() -> int:
    import argparse
    parser = argparse.ArgumentParser(description="Template Verifier")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_v = sub.add_parser("verify", help="Run the full verification.")
    p_v.add_argument("--library", required=True)
    p_v.add_argument("--reference", default=None)
    p_v.add_argument("--vision-findings", default=None, help="Path to a JSON file with driver-supplied vision findings.")
    p_v.add_argument("--retry-count", type=int, default=0)

    args = parser.parse_args()
    if args.cmd == "verify":
        vf = None
        if args.vision_findings:
            vf = json.loads(Path(args.vision_findings).read_text())
        result = verify(
            library=args.library,
            reference=args.reference,
            vision_findings=vf,
            retry_count=args.retry_count,
        )
        # Emit a single-line JSON summary on stdout
        print(json.dumps({
            "verdict": result["verdict"],
            "retry_budget_remaining": result["retry_budget_remaining"],
            "findings_count": len(result["findings"]),
            "report": result["report_path"],
        }))
        return 0 if result["verdict"] in ("PASS", "PASS_WITH_NOTES") else 3

    return 2


if __name__ == "__main__":
    raise SystemExit(_cli())
