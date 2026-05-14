"""Propose and persist a manifest-token → host-theme-slot mapping.

Usage (CLI):
    python3 .claude/skills/pptx_style_mapper.py \\
        --library consulting-style-bold \\
        --master presentations/{slug}/source/master.pptx \\
        [--out artifacts/{slug}/style-mapping.json] \\
        [--remap]

Public API:
    propose_mapping(manifest_tokens, host_theme) -> list[dict]
    format_proposal_table(rows) -> str
    prompt_for_confirmation(rows, input_fn=input) -> tuple[str, list[dict]]
    save_mapping(rows, out_path) -> None
    load_mapping(in_path) -> list[dict]

Reads the host theme via `pptx_byo_audit.audit_master`, extracts library
manifest tokens, and proposes the closest mapping per token. Emits a
table for the user to accept / edit / cancel.

Design rationale: docs/superpowers/specs/2026-05-03-pptx-output-design.md §8.2.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pptx_byo_audit as ba  # noqa: E402
import pptx_oxml as ox  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]
TEMPLATES_ROOT = REPO_ROOT / "templates"


# =========================================================================
# Task 10.1 — Color: hex → CIE Lab
# =========================================================================
def _color_to_lab(hex_value: str) -> tuple[float, float, float]:
    """Convert sRGB hex (#RRGGBB or RRGGBB) to CIE Lab (D65 illuminant).

    Pipeline: hex → linear sRGB → XYZ (D65) → Lab.
    Returns (L, a, b) tuple of floats.

    L: 0..100 (lightness).
    a: green↔red.
    b: blue↔yellow.
    """
    s = hex_value.lstrip("#")
    if len(s) != 6:
        raise ValueError(f"invalid hex: {hex_value!r}")
    r = int(s[0:2], 16) / 255.0
    g = int(s[2:4], 16) / 255.0
    b = int(s[4:6], 16) / 255.0

    # sRGB → linear (gamma decode)
    def _srgb_to_linear(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    rl = _srgb_to_linear(r)
    gl = _srgb_to_linear(g)
    bl = _srgb_to_linear(b)

    # linear sRGB → XYZ (D65, sRGB primaries) — IEC 61966-2-1.
    x = rl * 0.4124564 + gl * 0.3575761 + bl * 0.1804375
    y = rl * 0.2126729 + gl * 0.7151522 + bl * 0.0721750
    z = rl * 0.0193339 + gl * 0.1191920 + bl * 0.9503041

    # XYZ → Lab. D65 reference white.
    Xn, Yn, Zn = 0.95047, 1.00000, 1.08883
    fx = _f_lab(x / Xn)
    fy = _f_lab(y / Yn)
    fz = _f_lab(z / Zn)
    L = 116.0 * fy - 16.0
    A = 500.0 * (fx - fy)
    B = 200.0 * (fy - fz)
    return (L, A, B)


def _f_lab(t: float) -> float:
    """The f(t) function in the Lab transform. Threshold (6/29)^3 ≈ 0.008856."""
    delta = 6.0 / 29.0
    if t > delta ** 3:
        return t ** (1.0 / 3.0)
    return t / (3.0 * delta * delta) + 4.0 / 29.0


# =========================================================================
# Task 10.2 — Lab distance (CIE76)
# =========================================================================
def _delta_e(lab1: tuple[float, float, float], lab2: tuple[float, float, float]) -> float:
    """CIE76 ΔE: Euclidean distance in Lab. Adequate for v1 — close-enough
    perceptual ranking. CIEDE2000 is more accurate but adds ~30 lines for
    no measurable benefit on the bucketing thresholds we use."""
    return math.sqrt(
        (lab1[0] - lab2[0]) ** 2
        + (lab1[1] - lab2[1]) ** 2
        + (lab1[2] - lab2[2]) ** 2
    )


# =========================================================================
# Task 10.3 — Font kind classifier
# =========================================================================
# Substring-match heuristics. Order matters: more specific first. Lowercased.
_SERIF_HINTS = (
    "serif", "georgia", "times", "garamond", "minion", "didot",
    "baskerville", "playfair", "merriweather", "lora", "fraunces",
    "caslon", "bodoni", "cambria",
)
_MONO_HINTS = (
    "mono", "courier", "consolas", "menlo", "monaco", "fira code",
    "source code", "ibm plex mono", "jetbrains",
)
_DISPLAY_HINTS = (
    "display", "decorative", "script", "blackletter", "fraktur",
)
_SANS_HINTS = (
    "sans", "inter", "helvetica", "arial", "söhne", "roboto",
    "ibm plex sans", "open sans", "noto sans", "calibri", "segoe",
    "verdana", "tahoma", "lato", "nunito", "work sans", "manrope",
)


def _classify_font_kind(family_name: str) -> str:
    """Return one of: 'serif', 'sans', 'mono', 'display'.

    Heuristic substring match. Order: mono > display > serif > sans.
    Mono first because "DejaVu Sans Mono" should classify mono not sans.
    Display before serif so "Playfair Display" (a serif display face)
    classifies serif (more useful for our matching)... actually invert:
    we treat "display" as a fallback bucket only when nothing else fits.
    Default for unknowns is sans (most common).
    """
    s = (family_name or "").lower()
    for hint in _MONO_HINTS:
        if hint in s:
            return "mono"
    for hint in _SERIF_HINTS:
        if hint in s:
            return "serif"
    for hint in _SANS_HINTS:
        if hint in s:
            return "sans"
    for hint in _DISPLAY_HINTS:
        if hint in s:
            return "display"
    return "sans"


# =========================================================================
# Task 10.4 / 10.5 — Mapping proposal + confidence bucketing
# =========================================================================
# Tokens we expect every library to expose under tokens.color. Other
# tokens are still mapped if present, but these are the canonical set.
_CANONICAL_COLOR_TOKENS = (
    "ink", "ink-muted", "rule", "bg",
    "accent", "warm", "accent-tint", "accent-dark",
    "paper", "ink-on-dark-muted",
)
# Per-token semantic role hint that breaks ties. Theme XML uses dk*/lt*
# element names, not the bg*/tx* clrMap-resolved scheme references.
_ROLE_HINTS: dict[str, str] = {
    "ink":          "dk1",
    "ink-muted":    "dk2",
    "bg":           "lt1",
    "accent-tint":  "lt2",
    "accent":       "accent1",
    "accent-dark":  "accent2",
    "warm":         "accent3",
    "rule":         "near-grey",  # special tie-break
}

_FONT_TOKENS = ("heading", "body", "metadata")


def _bucket_confidence(delta_e: float) -> str:
    if delta_e < 2.0:
        return "exact"
    if delta_e < 8.0:
        return "close"
    if delta_e < 20.0:
        return "approximate"
    return "no-match"


def _is_near_grey(hex_value: str, tolerance: float = 5.0) -> bool:
    """Return True if `hex_value` is within `tolerance` ΔE of #888."""
    try:
        return _delta_e(_color_to_lab(hex_value), _color_to_lab("888888")) <= tolerance
    except Exception:
        return False


def propose_mapping(manifest_tokens: dict, host_theme: dict) -> list[dict]:
    """Build the proposal rows.

    `manifest_tokens` is `manifest["tokens"]` (with `color` and `font`
    sub-dicts). `host_theme` matches `pptx_byo_audit.audit_master`'s
    `host_theme` key — `{"colors": {slot: hex}, "fonts": {"major":..., "minor":...}}`.
    """
    rows: list[dict] = []
    color_tokens = manifest_tokens.get("color", {})
    host_colors = host_theme.get("colors", {})

    # Pre-compute Lab values for all 12 host slots that have a value.
    host_labs: dict[str, tuple[float, float, float]] = {}
    for slot, hex_val in host_colors.items():
        if hex_val:
            try:
                host_labs[slot] = _color_to_lab(hex_val)
            except Exception:
                pass

    # Color rows: walk canonical tokens first (for stable order), then any
    # extras the library declares.
    seen: set[str] = set()
    walk_order = list(_CANONICAL_COLOR_TOKENS) + [
        t for t in color_tokens.keys() if t not in _CANONICAL_COLOR_TOKENS
    ]
    for token in walk_order:
        if token in seen or token not in color_tokens:
            continue
        seen.add(token)
        token_hex = color_tokens[token]
        try:
            token_lab = _color_to_lab(token_hex)
        except Exception:
            rows.append({
                "token": token, "kind": "color",
                "best_match": None, "confidence": "no-match",
                "delta_e": None, "host_value": None,
                "token_value": token_hex,
            })
            continue
        # Compute ΔE to every host slot.
        candidates = [
            (slot, _delta_e(token_lab, lab)) for slot, lab in host_labs.items()
        ]
        if not candidates:
            rows.append({
                "token": token, "kind": "color",
                "best_match": None, "confidence": "no-match",
                "delta_e": None, "host_value": None,
                "token_value": token_hex,
            })
            continue
        candidates.sort(key=lambda x: x[1])
        # Tie-break with role hint when within 1.0 ΔE of the literal-closest.
        role_hint = _ROLE_HINTS.get(token)
        best_slot, best_d = candidates[0]
        if role_hint == "near-grey":
            # Prefer the closest near-grey accent slot, but only if it's
            # within 1.0 ΔE of the literal-closest match — otherwise the
            # literal-closest is already correct (e.g. accent4=#d4d4d4
            # for a light-grey rule beats accent6=#808080 mid-grey).
            grey_choices = [
                (s, d) for s, d in candidates
                if s.startswith("accent") and _is_near_grey(host_colors.get(s, ""))
            ]
            if grey_choices:
                grey_choices.sort(key=lambda x: x[1])
                gs, gd = grey_choices[0]
                if gd <= best_d + 1.0:
                    best_slot, best_d = gs, gd
        elif role_hint and role_hint in {s for s, _ in candidates}:
            # If the role hint is within 1.0 ΔE of the best, prefer it.
            for s, d in candidates:
                if s == role_hint and d <= best_d + 1.0:
                    best_slot, best_d = role_hint, d
                    break
        rows.append({
            "token": token,
            "kind":  "color",
            "best_match": best_slot,
            "confidence": _bucket_confidence(best_d),
            "delta_e":    round(best_d, 2),
            "host_value": "#" + host_colors[best_slot].upper(),
            "token_value": token_hex,
        })

    # Font rows.
    font_tokens = manifest_tokens.get("font", {})
    host_fonts = host_theme.get("fonts", {})
    for token in _FONT_TOKENS:
        if token not in font_tokens:
            continue
        token_family = font_tokens[token]
        token_kind = _classify_font_kind(token_family)
        # Heading -> major, body/metadata -> minor.
        slot_name = "+mj-lt" if token == "heading" else "+mn-lt"
        host_key = "major" if token == "heading" else "minor"
        host_family = host_fonts.get(host_key) or ""
        host_kind = _classify_font_kind(host_family) if host_family else "?"
        confidence = (
            "kind-match" if token_kind == host_kind and host_family
            else ("kind-mismatch" if host_family else "no-match")
        )
        rows.append({
            "token": token,
            "kind":  "font",
            "best_match": slot_name,
            "confidence": confidence,
            "host_value": host_family or None,
            "token_value": token_family,
            "token_kind":  token_kind,
            "host_kind":   host_kind,
        })

    return rows


# =========================================================================
# Task 10.6 — Proposal table formatter
# =========================================================================
def format_proposal_table(rows: list[dict]) -> str:
    """Render the proposal as a plain-text aligned table."""
    if not rows:
        return "Mapping proposal: (no rows)\n"

    # Compute column widths.
    token_w = max(len("token"), max(len(r["token"]) for r in rows))
    slot_w = max(
        len("slot"),
        max(len(str(r.get("best_match") or "—")) for r in rows),
    )
    val_w = max(
        len("value"),
        max(len(str(r.get("host_value") or "—")) for r in rows),
    )

    out: list[str] = []
    out.append("Mapping proposal:")
    out.append("")

    for r in rows:
        token = r["token"].ljust(token_w)
        slot = str(r.get("best_match") or "—").ljust(slot_w)
        value = str(r.get("host_value") or "—").ljust(val_w)
        confidence = r.get("confidence", "?")
        marker, note = _confidence_marker(confidence, r)
        line = f"  {token} → {slot}   {value}   {marker} {confidence}{note}"
        out.append(line)

    out.append("")
    out.append("Accept this mapping? [accept / edit / cancel]")
    return "\n".join(out)


def _confidence_marker(confidence: str, row: dict) -> tuple[str, str]:
    """Return (icon, suffix) for the confidence column."""
    if confidence in ("exact", "kind-match"):
        return ("[ok]", "")
    if confidence == "close":
        return ("[ok]", f" (delta_e {row.get('delta_e', '?')})")
    if confidence == "approximate":
        return ("[!]", f" (delta_e {row.get('delta_e', '?')})")
    if confidence == "kind-mismatch":
        tk = row.get("token_kind", "?")
        hk = row.get("host_kind", "?")
        return ("[!]", f" ({tk} -> {hk})")
    if confidence == "no-match":
        return ("[x]", "")
    return ("[?]", "")


# =========================================================================
# Task 10.7 — Interactive prompt
# =========================================================================
def prompt_for_confirmation(
    rows: list[dict],
    input_fn=None,
    output_fn=None,
) -> tuple[str, list[dict]]:
    """Prompt the user; return ("accept"|"cancel", possibly-edited rows).

    `input_fn` defaults to the built-in `input`. Tests pass a stub.
    `output_fn` defaults to `print`. Tests can capture or silence output.
    Returns "cancel" if the user cancels at any point.
    """
    if input_fn is None:
        input_fn = input
    if output_fn is None:
        output_fn = print

    output_fn(format_proposal_table(rows))

    while True:
        try:
            choice = input_fn("> ").strip().lower()
        except EOFError:
            return ("cancel", rows)
        if choice in ("accept", "a", "yes", "y"):
            return ("accept", rows)
        if choice in ("cancel", "c", "quit", "q", "no", "n"):
            return ("cancel", rows)
        if choice in ("edit", "e"):
            rows = _edit_loop(rows, input_fn, output_fn)
            output_fn("")
            output_fn(format_proposal_table(rows))
            continue
        output_fn(
            "  unrecognized; type 'accept', 'edit', or 'cancel'."
        )


def _edit_loop(rows, input_fn, output_fn) -> list[dict]:
    """Per-row override loop. User types `<idx> <new_slot>` or `done`."""
    output_fn("")
    output_fn(
        "Edit mode: type '<idx> <new_value>' to override a row, "
        "or 'done' to finish."
    )
    while True:
        for i, r in enumerate(rows):
            output_fn(
                f"  {i:>2}: {r['token']} -> {r.get('best_match') or '—'} "
                f"(host {r.get('host_value') or '—'})"
            )
        try:
            line = input_fn("edit> ").strip()
        except EOFError:
            return rows
        if not line or line.lower() == "done":
            return rows
        parts = line.split(maxsplit=1)
        if len(parts) != 2 or not parts[0].isdigit():
            output_fn("  bad format; use '<idx> <new_value>' or 'done'")
            continue
        idx = int(parts[0])
        if idx < 0 or idx >= len(rows):
            output_fn(f"  idx out of range: 0..{len(rows)-1}")
            continue
        rows[idx] = {**rows[idx], "best_match": parts[1], "confidence": "user-override"}
        output_fn(f"  row {idx}: {rows[idx]['token']} -> {parts[1]}")
    # unreachable


# =========================================================================
# Task 10.8 — Persistence
# =========================================================================
def save_mapping(rows: list[dict], out_path: "Path | str") -> None:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")


def load_mapping(in_path: "Path | str") -> list[dict]:
    in_path = Path(in_path)
    return json.loads(in_path.read_text(encoding="utf-8"))


# =========================================================================
# Convenience: run audit + propose in one call
# =========================================================================
def propose_for_master(library_path: Path, master_path: Path) -> tuple[dict, list[dict]]:
    """Audit the master, then propose the mapping. Returns (audit_report, rows).

    Caller is responsible for halting on audit failure.
    """
    report = ba.audit_master(master_path, library_path)
    if not report["passed"]:
        return (report, [])
    manifest = json.loads((library_path / "manifest.json").read_text(encoding="utf-8"))
    tokens = manifest.get("tokens", {})
    rows = propose_mapping(tokens, report["host_theme"])
    return (report, rows)


# =========================================================================
# CLI
# =========================================================================
def main() -> int:
    parser = argparse.ArgumentParser(
        description="Propose and persist a token → host-theme mapping."
    )
    parser.add_argument("--library", required=True, help="library name under templates/")
    parser.add_argument("--master", required=True, help=".pptx host master path")
    parser.add_argument(
        "--out",
        default=None,
        help="output JSON path (default: artifacts/style-mapping.json)",
    )
    parser.add_argument(
        "--remap", action="store_true",
        help="ignore existing mapping at --out and re-prompt",
    )
    args = parser.parse_args()

    library_path = TEMPLATES_ROOT / args.library
    if not library_path.exists():
        print(f"error: library not found: {library_path}", file=sys.stderr)
        return 2
    master_path = Path(args.master)
    if not master_path.exists():
        print(f"error: master not found: {master_path}", file=sys.stderr)
        return 2
    out_path = Path(args.out) if args.out else Path("artifacts/style-mapping.json")

    if out_path.exists() and not args.remap:
        rows = load_mapping(out_path)
        print(f"existing mapping at {out_path} ({len(rows)} rows); use --remap to re-prompt.")
        return 0

    audit_report, rows = propose_for_master(library_path, master_path)
    if not audit_report["passed"]:
        print("error: audit failed; run pptx_byo_audit and fix before mapping.",
              file=sys.stderr)
        return 2

    decision, rows = prompt_for_confirmation(rows)
    if decision == "cancel":
        print("cancelled by user.", file=sys.stderr)
        return 3
    save_mapping(rows, out_path)
    print(f"mapping saved: {out_path} ({len(rows)} rows).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
