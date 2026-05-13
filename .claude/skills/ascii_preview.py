"""ASCII preview renderer for the consulting-deck pipeline.

Two modes:
- skeleton: render a page from outline.json (before copy is drafted)
- filled:   render a page from content.json (after copy is drafted)

Both modes produce a fixed-width box with deterministic content. No
LLM calls. No file mutations. Read-only.

CLI:
    python3 ascii_preview.py --mode skeleton --outline outline.json \\
            --manifest manifest.json --page-number 13
    python3 ascii_preview.py --mode filled --content content.json \\
            --manifest manifest.json --page-number 13
"""
from __future__ import annotations

import argparse
import json
import sys
import textwrap
from pathlib import Path
from typing import Any


class ManifestContractError(Exception):
    """Raised when a page violates the manifest's slide_type contract."""


# Box-drawing characters. Set GLYPHS to ASCII fallback when --ascii is
# passed on the CLI (handled in main()).
GLYPHS = {
    "tl": "┌", "tr": "┐", "bl": "└", "br": "┘",
    "h": "─", "v": "│", "lt": "├", "rt": "┤",
}
ASCII_GLYPHS = {
    "tl": "+", "tr": "+", "bl": "+", "br": "+",
    "h": "-", "v": "|", "lt": "+", "rt": "+",
}


def _frame(width: int, glyphs: dict[str, str]) -> tuple[str, str, str]:
    """Top, separator, bottom lines of a box of given outer width."""
    inner = width - 2
    top = glyphs["tl"] + glyphs["h"] * inner + glyphs["tr"]
    sep = glyphs["lt"] + glyphs["h"] * inner + glyphs["rt"]
    bot = glyphs["bl"] + glyphs["h"] * inner + glyphs["br"]
    return top, sep, bot


def _row(text: str, width: int, glyphs: dict[str, str]) -> str:
    """One row of the box, content padded/truncated to fit inner width."""
    inner = width - 4  # 2 borders + 2 spaces of padding
    if len(text) > inner:
        text = text[: inner - 1] + "…"
    return glyphs["v"] + " " + text + " " * (inner - len(text)) + " " + glyphs["v"]


def _wrap(text: str, width: int) -> list[str]:
    """Wrap a paragraph to fit inside the box content area."""
    inner = width - 4
    if not text:
        return [""]
    return textwrap.wrap(text, width=inner, break_long_words=False, break_on_hyphens=False) or [""]


def _section_header(label: str) -> str:
    return label.upper()


def _format_field_spec(name: str, spec: dict[str, Any]) -> str:
    """One-line description of a field's contract from the manifest."""
    parts = [f"{name}"]
    typ = spec.get("type", "string")
    parts.append(f"[{typ}")
    if "char_limit" in spec:
        parts.append(f", ≤{spec['char_limit']} chars")
    if "word_limit" in spec:
        parts.append(f", ≤{spec['word_limit']} words")
    if "line_range" in spec:
        lo, hi = spec["line_range"]
        parts.append(f", {lo}–{hi} lines")
    parts.append("]")
    flag = "required" if spec.get("required") else "optional"
    return "".join(parts) + f"  → {flag}"


def _validate_slide_type(slide_type: str, manifest: dict[str, Any]) -> dict[str, Any]:
    types = manifest.get("slide_types") or {}
    if slide_type not in types:
        raise ManifestContractError(
            f"slide_type '{slide_type}' not declared in manifest "
            f"(known: {sorted(types.keys())})"
        )
    return types[slide_type]


def _header_lines(page: dict[str, Any], slide_type: str, width: int, glyphs: dict[str, str], total: int | None = None) -> list[str]:
    pn = page.get("page_number", "?")
    sn = page.get("section_number", 1)
    try:
        sn = int(sn)
    except (TypeError, ValueError):
        sn = 1
    name = page.get("section_name") or slide_type.replace("-", " ").title()
    line1 = f"Page {pn}" + (f" of {total}" if total else "") + f"  —  slide_type: {slide_type}"
    line2 = f"Section {sn:02d} / {name.upper()}"
    return [_row(line1, width, glyphs), _row(line2, width, glyphs)]


def render_skeleton(page: dict[str, Any], manifest: dict[str, Any], *, width: int = 80, ascii_only: bool = False, total: int | None = None) -> str:
    """Render an outline.json page entry as ASCII (no copy yet)."""
    glyphs = ASCII_GLYPHS if ascii_only else GLYPHS
    slide_type = page.get("slide_type", "")
    type_spec = _validate_slide_type(slide_type, manifest)
    field_contract = type_spec.get("field_contract", {})

    top, sep, bot = _frame(width, glyphs)
    lines: list[str] = [top]
    lines.extend(_header_lines(page, slide_type, width, glyphs, total=total))
    lines.append(sep)

    # Claim block
    lines.append(_row(_section_header("Claim"), width, glyphs))
    for w in _wrap(page.get("claim", ""), width):
        lines.append(_row("  " + w, width, glyphs))
    lines.append(_row("", width, glyphs))

    # Fields planned
    lines.append(_row(_section_header("Fields to be drafted"), width, glyphs))
    planned = page.get("fields_planned") or list(field_contract.keys())
    for fname in planned:
        spec = field_contract.get(fname, {"type": "string", "required": False})
        for w in _wrap("  " + _format_field_spec(fname, spec), width):
            lines.append(_row(w, width, glyphs))
    # Note any contract-required fields that the planner forgot
    missing_required = [
        n for n, s in field_contract.items()
        if s.get("required") and n not in planned
    ]
    if missing_required:
        lines.append(_row("", width, glyphs))
        lines.append(_row("  ! NOT IN PLAN but contract-required: " + ", ".join(missing_required), width, glyphs))
    lines.append(_row("", width, glyphs))

    # Evidence plan
    lines.append(_row(_section_header("Evidence plan"), width, glyphs))
    ev = page.get("evidence_plan") or []
    if not ev:
        lines.append(_row("  (none)", width, glyphs))
    else:
        for item in ev:
            claim = item.get("claim", "")
            tag = item.get("tag", "")
            for i, w in enumerate(_wrap(claim, width - 6)):
                prefix = "  - " if i == 0 else "    "
                lines.append(_row(prefix + w, width, glyphs))
            if tag:
                lines.append(_row("      " + tag, width, glyphs))

    lines.append(bot)
    return "\n".join(lines)


def render_filled(page: dict[str, Any], manifest: dict[str, Any], *, width: int = 80, ascii_only: bool = False, total: int | None = None) -> str:
    """Render a content.json page entry as ASCII (after copy)."""
    glyphs = ASCII_GLYPHS if ascii_only else GLYPHS
    slide_type = page.get("slide_type", "")
    type_spec = _validate_slide_type(slide_type, manifest)
    field_contract = type_spec.get("field_contract", {})
    fields = page.get("fields") or {}

    # Required-field check
    missing = [n for n, s in field_contract.items() if s.get("required") and n not in fields]
    if missing:
        raise ManifestContractError(
            f"page {page.get('page_number','?')} ({slide_type}): missing required fields: {missing}"
        )

    top, sep, bot = _frame(width, glyphs)
    lines: list[str] = [top]
    lines.extend(_header_lines(page, slide_type, width, glyphs, total=total))
    lines.append(sep)

    # Render each field that's actually present, in field_contract order
    # (so display is stable across calls).
    first = True
    for fname, spec in field_contract.items():
        if fname not in fields:
            continue
        if not first:
            lines.append(_row("", width, glyphs))
        first = False
        lines.append(_row(_section_header(fname.replace("_", " ")), width, glyphs))
        val = fields[fname]
        for r in _render_value(val, spec, width):
            lines.append(_row(r, width, glyphs))

    # Evidence
    ev = page.get("evidence") or []
    if ev:
        lines.append(_row("", width, glyphs))
        lines.append(_row(_section_header("Evidence"), width, glyphs))
        for item in ev:
            claim = item.get("claim", "")
            cit = item.get("citation", "")
            for i, w in enumerate(_wrap(claim, width - 6)):
                prefix = "  - " if i == 0 else "    "
                lines.append(_row(prefix + w, width, glyphs))
            if cit:
                lines.append(_row("      " + cit, width, glyphs))

    lines.append(bot)
    return "\n".join(lines)


def _render_value(val: Any, spec: dict[str, Any], width: int) -> list[str]:
    """Render one field's value as one or more wrapped lines (no border)."""
    typ = spec.get("type", "string")
    if typ == "string":
        return ["  " + w for w in _wrap(str(val), width - 2)]
    if typ == "paragraph":
        return ["  " + w for w in _wrap(str(val), width - 2)]
    if typ == "string_list":
        out: list[str] = []
        for s in val or []:
            wrapped = _wrap(str(s), width - 4)
            for i, w in enumerate(wrapped):
                out.append(("  - " if i == 0 else "    ") + w)
        return out
    if typ == "object_list":
        out: list[str] = []
        for i, obj in enumerate(val or [], start=1):
            head = f"[{i}] " + " — ".join(
                str(obj[k]) for k in ("label", "heading", "name", "period", "phase_name") if k in obj
            )
            out.extend(["  " + w for w in _wrap(head, width - 2)])
            body = obj.get("body") or obj.get("description") or ""
            if body:
                out.extend(["      " + w for w in _wrap(str(body), width - 6)])
        return out
    return ["  " + str(val)]


# ---- CLI -------------------------------------------------------------------


def _load_json(path: str) -> dict:
    p = Path(path)
    if not p.exists():
        print(f"error: file not found: {path}", file=sys.stderr)
        sys.exit(2)
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        print(f"error: invalid JSON in {path}: {e}", file=sys.stderr)
        sys.exit(2)


def _find_page(doc: dict, page_number: int) -> dict:
    pages = doc.get("pages") or []
    for p in pages:
        if p.get("page_number") == page_number:
            return p
    print(f"error: page_number {page_number} not found in input", file=sys.stderr)
    sys.exit(2)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["skeleton", "filled"], required=True)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--page-number", type=int, required=True)
    parser.add_argument("--outline", help="path to outline.json (skeleton mode)")
    parser.add_argument("--content", help="path to content.json (filled mode)")
    parser.add_argument("--width", type=int, default=80)
    parser.add_argument("--ascii", action="store_true", help="use ASCII glyphs")
    args = parser.parse_args(argv)

    manifest = _load_json(args.manifest)
    if args.mode == "skeleton":
        if not args.outline:
            print("error: --outline required in skeleton mode", file=sys.stderr)
            return 2
        doc = _load_json(args.outline)
        page = _find_page(doc, args.page_number)
        total = len(doc.get("pages") or [])
        try:
            print(render_skeleton(page, manifest, width=args.width, ascii_only=args.ascii, total=total))
        except ManifestContractError as e:
            print(f"manifest contract: {e}", file=sys.stderr)
            return 3
    else:
        if not args.content:
            print("error: --content required in filled mode", file=sys.stderr)
            return 2
        doc = _load_json(args.content)
        page = _find_page(doc, args.page_number)
        total = len(doc.get("pages") or [])
        try:
            print(render_filled(page, manifest, width=args.width, ascii_only=args.ascii, total=total))
        except ManifestContractError as e:
            print(f"manifest contract: {e}", file=sys.stderr)
            return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
