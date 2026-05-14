"""Audit a user-supplied (BYO) .pptx master for compatibility.

Usage (CLI):
    python3 .claude/skills/pptx_byo_audit.py \\
        --master presentations/{slug}/source/master.pptx \\
        --library consulting-style-bold \\
        [--out artifacts/byo-audit-report.md]

Public API:
    audit_master(master_path, library_path) -> dict
    write_audit_report(report, out_path) -> None

Inspects the host master without modifying it. Halts (via exit code 3 in
the CLI) on any halt-class issue routed to the user. Emits a markdown
report listing every check + status + detail.

Halt-class checks (each their own task in the plan):
- Aspect ratio ≈ 16:9 within 0.5% (`ratio`)
- Theme present + 12 OOXML color slots populated (`theme_present`,
  `twelve_color_slots`)
- Major and minor font scheme defined (`font_scheme`)
- Embedded fonts not all fsType=12 (no-embed); pass with no embedded
  fonts is allowed but warned (`fsType_embeddability`)
- File integrity (`file_integrity`)

Warn-only:
- Multi-master count >1 (`single_master`) — we always pick masters[0].

Design rationale: docs/superpowers/specs/2026-05-03-pptx-output-design.md §8.1.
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

# 16:9 = 1.7777... — accept within 0.5%.
RATIO_TARGET = 16.0 / 9.0
RATIO_TOLERANCE = 0.005  # ±0.5%

# OOXML schema requires every theme to declare these 12 children of <a:clrScheme>.
# Order matters in the spec but we just care about presence.
# Theme XML uses dk*/lt* element names (not the bg*/tx* scheme references
# that shape XML uses). The slide master's <p:clrMap> maps between them.
# ECMA-376 §20.1.6.2 (CT_ColorScheme).
REQUIRED_COLOR_SLOTS = (
    "dk1", "lt1", "dk2", "lt2",
    "accent1", "accent2", "accent3", "accent4", "accent5", "accent6",
    "hlink", "folHlink",
)


# ---- Check primitives -----------------------------------------------------
def _check_ratio(prs) -> dict:
    """Aspect ratio within 0.5% of 16:9. Halt-class on miss."""
    if prs.slide_width is None or prs.slide_height is None or prs.slide_height == 0:
        return {
            "id": "ratio",
            "status": "fail",
            "detail": "slide_width or slide_height missing or zero",
        }
    ratio = prs.slide_width / prs.slide_height
    deviation = abs(ratio - RATIO_TARGET) / RATIO_TARGET
    if deviation <= RATIO_TOLERANCE:
        return {
            "id": "ratio",
            "status": "pass",
            "detail": (
                f"slide ratio {ratio:.4f} within {RATIO_TOLERANCE*100:.2f}% "
                f"of 16:9 ({RATIO_TARGET:.4f})"
            ),
        }
    return {
        "id": "ratio",
        "status": "fail",
        "detail": (
            f"slide ratio {ratio:.4f} ({prs.slide_width}x{prs.slide_height} EMU) "
            f"deviates {deviation*100:.2f}% from 16:9 ({RATIO_TARGET:.4f}); "
            f"convert master to 16:9 before BYO"
        ),
    }


def _find_theme_blob(master_part) -> bytes | None:
    """Walk a slide-master part's relationships and return the theme blob, or None."""
    for rel in master_part.rels.values():
        if rel.reltype.endswith("/theme"):
            return rel.target_part.blob
    return None


def _check_theme_present(master) -> tuple[dict, bytes | None]:
    """slideMaster1 has a /theme relationship with a non-empty XML blob."""
    blob = _find_theme_blob(master.part)
    if blob is None:
        return (
            {
                "id": "theme_present",
                "status": "fail",
                "detail": "slideMaster1 has no /theme relationship",
            },
            None,
        )
    if len(blob) < 16 or b"theme" not in blob:
        return (
            {
                "id": "theme_present",
                "status": "fail",
                "detail": f"theme part exists but blob looks empty/invalid ({len(blob)} bytes)",
            },
            None,
        )
    return (
        {
            "id": "theme_present",
            "status": "pass",
            "detail": f"theme part present ({len(blob)} bytes)",
        },
        blob,
    )


def _read_clr_scheme(theme_blob: bytes) -> dict:
    """Parse the theme blob and return {slot: hex_or_None} for each of 12 slots.

    Each slot's child is either <a:srgbClr val="HHHHHH"/> or
    <a:sysClr val="windowText" lastClr="HHHHHH"/>. We extract whichever is
    present. If the slot tag itself is missing, the value is None.
    """
    from lxml import etree

    root = etree.fromstring(theme_blob)
    nsmap = {"a": ox.NS_A}
    clr_scheme = root.find("a:themeElements/a:clrScheme", namespaces=nsmap)
    if clr_scheme is None:
        return {slot: None for slot in REQUIRED_COLOR_SLOTS}

    out: dict = {}
    for slot in REQUIRED_COLOR_SLOTS:
        slot_elem = clr_scheme.find(f"a:{slot}", namespaces=nsmap)
        if slot_elem is None:
            out[slot] = None
            continue
        srgb = slot_elem.find("a:srgbClr", namespaces=nsmap)
        sysclr = slot_elem.find("a:sysClr", namespaces=nsmap)
        if srgb is not None and srgb.get("val"):
            out[slot] = srgb.get("val").upper()
        elif sysclr is not None:
            # Prefer lastClr (the literal fallback). If absent, accept the val attribute.
            last = sysclr.get("lastClr")
            if last:
                out[slot] = last.upper()
            else:
                out[slot] = sysclr.get("val")
        else:
            out[slot] = None
    return out


def _check_twelve_color_slots(theme_blob: bytes) -> tuple[dict, dict]:
    """Every slot in `<a:clrScheme>` populated with srgbClr or sysClr."""
    if theme_blob is None:
        return (
            {
                "id": "twelve_color_slots",
                "status": "fail",
                "detail": "no theme blob to read",
            },
            {},
        )
    colors = _read_clr_scheme(theme_blob)
    missing = [slot for slot, val in colors.items() if not val]
    if missing:
        return (
            {
                "id": "twelve_color_slots",
                "status": "fail",
                "detail": (
                    f"missing or empty color slots: {', '.join(missing)}; "
                    f"all 12 must be populated"
                ),
            },
            colors,
        )
    return (
        {
            "id": "twelve_color_slots",
            "status": "pass",
            "detail": "all 12 color slots populated",
        },
        colors,
    )


def _read_font_scheme(theme_blob: bytes) -> dict:
    """Return {"major": "FamilyName", "minor": "FamilyName"}. None for missing."""
    from lxml import etree

    root = etree.fromstring(theme_blob)
    nsmap = {"a": ox.NS_A}
    out: dict = {"major": None, "minor": None}
    for kind, key in (("majorFont", "major"), ("minorFont", "minor")):
        font = root.find(
            f"a:themeElements/a:fontScheme/a:{kind}/a:latin",
            namespaces=nsmap,
        )
        if font is not None:
            face = font.get("typeface")
            if face:
                out[key] = face
    return out


def _check_font_scheme(theme_blob: bytes) -> tuple[dict, dict]:
    """Major and minor latin typefaces declared and non-empty."""
    if theme_blob is None:
        return (
            {
                "id": "font_scheme",
                "status": "fail",
                "detail": "no theme blob to read",
            },
            {"major": None, "minor": None},
        )
    fonts = _read_font_scheme(theme_blob)
    missing = [k for k in ("major", "minor") if not fonts.get(k)]
    if missing:
        return (
            {
                "id": "font_scheme",
                "status": "fail",
                "detail": (
                    f"missing typeface(s): {', '.join(missing)}; "
                    "both <a:majorFont><a:latin/> and <a:minorFont><a:latin/> required"
                ),
            },
            fonts,
        )
    return (
        {
            "id": "font_scheme",
            "status": "pass",
            "detail": f"major={fonts['major']!r}, minor={fonts['minor']!r}",
        },
        fonts,
    )


def _read_embedded_fonts(prs) -> list[dict]:
    """Return one dict per `<p:embeddedFont>` in presentation.xml.

    Each dict: {"typeface": str, "fsType": int|None}.

    fsType is read from the underlying TTF's OS/2 table by following the
    <p:regular> relationship and parsing the binary. None if read fails.
    """
    from lxml import etree

    pres_part = prs.part
    pres_blob = pres_part.blob
    try:
        root = etree.fromstring(pres_blob)
    except Exception:
        return []
    nsmap = {"p": ox.NS_P, "r": ox.NS_R}
    out: list[dict] = []
    for ef in root.findall("p:embeddedFontLst/p:embeddedFont", namespaces=nsmap):
        font_elem = ef.find("p:font", namespaces=nsmap)
        typeface = font_elem.get("typeface") if font_elem is not None else None

        # Try each face slot (regular, bold, italic, boldItalic) for an rId.
        fs_type: int | None = None
        for face_tag in ("regular", "bold", "italic", "boldItalic"):
            face = ef.find(f"p:{face_tag}", namespaces=nsmap)
            if face is None:
                continue
            rId = face.get(f"{{{ox.NS_R}}}id")
            if not rId:
                continue
            rel = pres_part.rels.get(rId)
            if rel is None:
                continue
            try:
                blob = rel.target_part.blob
                fs_type = _read_fstype_from_ttf(blob)
            except Exception:
                fs_type = None
            if fs_type is not None:
                break
        out.append({"typeface": typeface or "", "fsType": fs_type})
    return out


def _read_fstype_from_ttf(blob: bytes) -> int | None:
    """Parse a TTF/OTF blob and return OS/2.fsType, or None on failure."""
    try:
        from fontTools.ttLib import TTFont
        import io

        tt = TTFont(io.BytesIO(blob))
        os2 = tt["OS/2"]
        return int(os2.fsType)
    except Exception:
        return None


def _check_fstype_embeddability(prs) -> tuple[dict, list[dict]]:
    """Halt only if all embedded fonts have fsType=12 (no-embed)."""
    fonts = _read_embedded_fonts(prs)
    if not fonts:
        return (
            {
                "id": "fsType_embeddability",
                "status": "warn",
                "detail": (
                    "no embedded fonts in master; recipient must have brand fonts "
                    "installed locally for fidelity"
                ),
            },
            fonts,
        )
    # If we couldn't read fsType for some, treat unknowns as "embeddable enough".
    determinable = [f for f in fonts if f["fsType"] is not None]
    if not determinable:
        return (
            {
                "id": "fsType_embeddability",
                "status": "warn",
                "detail": (
                    f"{len(fonts)} embedded font(s) but fsType could not be read "
                    "from any of them; assuming embeddable"
                ),
            },
            fonts,
        )
    all_no_embed = all(f["fsType"] == 12 for f in determinable)
    if all_no_embed:
        names = ", ".join(f["typeface"] or "?" for f in fonts)
        return (
            {
                "id": "fsType_embeddability",
                "status": "fail",
                "detail": (
                    f"all {len(determinable)} embedded fonts have fsType=12 "
                    f"(no-embed): {names}; license-restricted fonts cannot ship "
                    "in the deck"
                ),
            },
            fonts,
        )
    summary = ", ".join(
        f"{f['typeface'] or '?'}=fsType{f['fsType']}" for f in fonts
    )
    return (
        {
            "id": "fsType_embeddability",
            "status": "pass",
            "detail": f"{len(fonts)} embedded font(s): {summary}",
        },
        fonts,
    )


def _check_single_master(prs) -> dict:
    """Warn-only: more than one master means we pick masters[0]."""
    n = len(prs.slide_masters)
    if n <= 0:
        # Should never happen — file_integrity catches this — but be defensive.
        return {
            "id": "single_master",
            "status": "fail",
            "detail": "no slide masters found",
        }
    if n == 1:
        return {
            "id": "single_master",
            "status": "pass",
            "detail": "exactly 1 slide master",
        }
    return {
        "id": "single_master",
        "status": "warn",
        "detail": (
            f"{n} slide masters present; will use slide_masters[0] and ignore "
            "the rest"
        ),
    }


def _check_file_integrity(master_path: Path) -> tuple[dict, object | None]:
    """Open the .pptx through python-pptx; halt-class on exception."""
    try:
        from pptx import Presentation

        prs = Presentation(str(master_path))
        return (
            {
                "id": "file_integrity",
                "status": "pass",
                "detail": f"opened cleanly via python-pptx ({master_path.name})",
            },
            prs,
        )
    except Exception as e:
        return (
            {
                "id": "file_integrity",
                "status": "fail",
                "detail": f"python-pptx failed to open file: {e!r}",
            },
            None,
        )


# ---- Top-level audit ------------------------------------------------------
def audit_master(master_path: "Path | str", library_path: "Path | str") -> dict:
    """Run every check and return the structured report dict.

    The library path is reserved for future "context" checks (e.g. require
    a specific footer/section-marker scheme). v1 doesn't read from it but
    surfaces it in the report header so the audit knows what the user
    intends to overlay.
    """
    master_path = Path(master_path)
    library_path = Path(library_path)
    checks: list[dict] = []
    host_theme: dict = {"colors": {}, "fonts": {"major": None, "minor": None}}

    # 1) File integrity first; everything downstream depends on prs being valid.
    integrity, prs = _check_file_integrity(master_path)
    checks.append(integrity)
    if prs is None:
        report = _finalize(checks, host_theme, master_path, library_path)
        return report

    # 2) Aspect ratio.
    checks.append(_check_ratio(prs))

    # 3) Theme present.
    master = prs.slide_masters[0] if prs.slide_masters else None
    if master is None:
        checks.append({
            "id": "theme_present",
            "status": "fail",
            "detail": "no slide masters in presentation",
        })
        theme_blob = None
    else:
        theme_check, theme_blob = _check_theme_present(master)
        checks.append(theme_check)

    # 4) 12 color slots.
    color_check, colors = _check_twelve_color_slots(theme_blob) if theme_blob else (
        {
            "id": "twelve_color_slots",
            "status": "fail",
            "detail": "skipped: no theme",
        },
        {},
    )
    checks.append(color_check)
    host_theme["colors"] = colors

    # 5) Font scheme.
    font_check, fonts = _check_font_scheme(theme_blob) if theme_blob else (
        {
            "id": "font_scheme",
            "status": "fail",
            "detail": "skipped: no theme",
        },
        {"major": None, "minor": None},
    )
    checks.append(font_check)
    host_theme["fonts"] = fonts

    # 6) Embedded font fsType.
    embed_check, _ = _check_fstype_embeddability(prs)
    checks.append(embed_check)

    # 7) Single master.
    checks.append(_check_single_master(prs))

    return _finalize(checks, host_theme, master_path, library_path)


def _finalize(
    checks: list[dict],
    host_theme: dict,
    master_path: Path,
    library_path: Path,
) -> dict:
    errors = [c for c in checks if c["status"] == "fail"]
    warnings = [c for c in checks if c["status"] == "warn"]
    return {
        "passed": len(errors) == 0,
        "checks": checks,
        "errors": errors,
        "warnings": warnings,
        "host_theme": host_theme,
        "master_path": str(master_path),
        "library_path": str(library_path),
    }


# ---- Markdown report ------------------------------------------------------
def write_audit_report(report: dict, out_path: "Path | str") -> None:
    """Write the audit report as markdown."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(_format_audit_markdown(report), encoding="utf-8")


def _format_audit_markdown(report: dict) -> str:
    lines: list[str] = []
    lines.append("# BYO master audit report")
    lines.append("")
    lines.append(f"- master: `{report.get('master_path', '?')}`")
    lines.append(f"- library: `{report.get('library_path', '?')}`")
    lines.append(f"- result: {'**PASS**' if report['passed'] else '**FAIL**'}")
    lines.append("")

    # Summary line
    n = len(report["checks"])
    n_fail = len(report["errors"])
    n_warn = len(report["warnings"])
    n_pass = n - n_fail - n_warn
    lines.append("## Summary")
    lines.append("")
    lines.append(f"- {n_pass}/{n} passing, {n_warn} warnings, {n_fail} errors")
    lines.append("")

    lines.append("## Checks")
    lines.append("")
    for c in report["checks"]:
        lines.append(f"- [{c['status'].upper()}] {c['id']}: {c['detail']}")
    lines.append("")

    if report["errors"]:
        lines.append("## Errors")
        lines.append("")
        for c in report["errors"]:
            lines.append(f"- **{c['id']}** — {c['detail']}")
        lines.append("")

    if report["warnings"]:
        lines.append("## Warnings")
        lines.append("")
        for c in report["warnings"]:
            lines.append(f"- **{c['id']}** — {c['detail']}")
        lines.append("")

    lines.append("## Host theme")
    lines.append("")
    colors = report["host_theme"].get("colors", {})
    if colors:
        lines.append("Colors:")
        lines.append("")
        for slot in REQUIRED_COLOR_SLOTS:
            val = colors.get(slot) or "—"
            lines.append(f"- `{slot}` → `#{val}`" if val != "—" else f"- `{slot}` → —")
        lines.append("")
    fonts = report["host_theme"].get("fonts", {})
    if fonts:
        lines.append("Fonts:")
        lines.append("")
        lines.append(f"- major (`+mj-lt`) → `{fonts.get('major') or '—'}`")
        lines.append(f"- minor (`+mn-lt`) → `{fonts.get('minor') or '—'}`")
        lines.append("")

    return "\n".join(lines)


# ---- CLI ------------------------------------------------------------------
DEFAULT_OUT = Path("artifacts/byo-audit-report.md")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Audit a user-supplied .pptx master for compatibility."
    )
    parser.add_argument(
        "--master", required=True, help="path to user-supplied .pptx master"
    )
    parser.add_argument(
        "--library", required=True, help="library name under templates/"
    )
    parser.add_argument(
        "--out",
        default=str(DEFAULT_OUT),
        help=f"output markdown path (default: {DEFAULT_OUT})",
    )
    args = parser.parse_args()

    master_path = Path(args.master)
    if not master_path.exists():
        print(f"error: master not found: {master_path}", file=sys.stderr)
        return 2
    library_path = TEMPLATES_ROOT / args.library
    if not library_path.exists():
        print(f"error: library not found: {library_path}", file=sys.stderr)
        return 2

    report = audit_master(master_path, library_path)
    write_audit_report(report, args.out)

    if report["passed"]:
        print(
            f"audit PASS — {len(report['warnings'])} warning(s); "
            f"report: {args.out}"
        )
        return 0
    print(
        f"audit FAIL — {len(report['errors'])} error(s), "
        f"{len(report['warnings'])} warning(s); report: {args.out}",
        file=sys.stderr,
    )
    return 3


if __name__ == "__main__":
    sys.exit(main())
