#!/usr/bin/env python3
"""tools/diff_pptx — structural diff between two .pptx files.

Compares two decks at the OOXML level, intentionally ignoring noise that
shifts on every render even when content is identical:
  - Document timestamps (`<dcterms:created>`, modified, etc).
  - Relationship IDs (rIds re-numbered on every save).
  - File ordering inside the zip.

What IS compared:
  - Layout count + names + slide_type annotations.
  - Slide count + slide_type per slide (resolved via the layout the
    slide references).
  - Placeholder names per slide (sorted, since rId-driven ordering is
    not stable).
  - Theme color slot hex values (12 slots).
  - Embedded font filenames (just the typeface set, not the binary blobs).

Usage:
    python3 tools/diff_pptx.py <a.pptx> <b.pptx>

Exit codes:
    0  — structurally identical (modulo timestamps + rIds).
    1  — differences found (printed to stdout).
    2  — one of the inputs cannot be opened.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / ".claude" / "skills"))

import pptx_oxml as ox  # noqa: E402


def _profile(pptx_path: Path) -> dict:
    """Return a structural fingerprint of a .pptx for diffing."""
    from pptx import Presentation
    from lxml import etree

    prs = Presentation(str(pptx_path))

    # --- Layouts (annotated only — those are the ones we control) ---
    layouts: list[dict] = []
    layout_by_part: dict = {}
    for layout in prs.slide_masters[0].slide_layouts:
        elem = layout.element
        cSld = elem.find(f"{{{ox.NS_P}}}cSld")
        name = cSld.get("name") if cSld is not None else None
        ann = ox.parse_layout_annotation(elem)
        layouts.append({
            "name": name,
            "slide_type": ann.get("slide_type") if ann else None,
            "lib": ann.get("lib") if ann else None,
            "spec_version": ann.get("spec_version") if ann else None,
        })
        layout_by_part[layout.part.partname] = (
            ann.get("slide_type") if ann else None
        )

    # --- Slides ---
    slides: list[dict] = []
    for slide_idx, slide in enumerate(prs.slides, start=1):
        # Resolve the slide's layout via the slide-part relationships.
        slide_type = None
        layout_name = None
        for rel in slide.part.rels.values():
            if rel.reltype.endswith("/slideLayout"):
                target_pn = rel.target_part.partname
                slide_type = layout_by_part.get(target_pn)
                cSld = rel.target_part._element.find(  # type: ignore[attr-defined]
                    f"{{{ox.NS_P}}}cSld"
                )
                layout_name = cSld.get("name") if cSld is not None else None
                break

        # Placeholder names (sorted for stability).
        spTree = slide.element.find(
            f"{{{ox.NS_P}}}cSld/{{{ox.NS_P}}}spTree"
        )
        names = []
        if spTree is not None:
            for sp in spTree.findall(f"{{{ox.NS_P}}}sp"):
                ph = sp.find(
                    f"{{{ox.NS_P}}}nvSpPr/{{{ox.NS_P}}}nvPr/{{{ox.NS_P}}}ph"
                )
                if ph is None:
                    continue
                cnvpr = sp.find(
                    f"{{{ox.NS_P}}}nvSpPr/{{{ox.NS_P}}}cNvPr"
                )
                names.append(cnvpr.get("name") if cnvpr is not None else "?")
        slides.append({
            "idx": slide_idx,
            "slide_type": slide_type,
            "layout_name": layout_name,
            "placeholder_names": sorted(names),
        })

    # --- Theme color slots ---
    theme_colors: dict = {}
    for rel in prs.slide_masters[0].part.rels.values():
        if not rel.reltype.endswith("/theme"):
            continue
        try:
            blob = rel.target_part.blob
            root = etree.fromstring(blob)
        except Exception:
            break
        nsmap = {"a": ox.NS_A}
        clr_scheme = root.find(
            "a:themeElements/a:clrScheme", namespaces=nsmap
        )
        if clr_scheme is None:
            break
        for slot in ox.THEME_COLOR_SLOTS:
            slot_el = clr_scheme.find(f"a:{slot}", namespaces=nsmap)
            if slot_el is None:
                theme_colors[slot] = None
                continue
            srgb = slot_el.find("a:srgbClr", namespaces=nsmap)
            sysclr = slot_el.find("a:sysClr", namespaces=nsmap)
            if srgb is not None and srgb.get("val"):
                theme_colors[slot] = srgb.get("val").upper()
            elif sysclr is not None:
                v = sysclr.get("lastClr") or sysclr.get("val")
                theme_colors[slot] = (v or "").upper() or None
            else:
                theme_colors[slot] = None
        break

    # --- Embedded font typefaces ---
    embedded_fonts: set[str] = set()
    try:
        root = etree.fromstring(prs.part.blob)
        nsmap = {"p": ox.NS_P}
        for ef in root.findall(
            "p:embeddedFontLst/p:embeddedFont", namespaces=nsmap
        ):
            font = ef.find("p:font", namespaces=nsmap)
            if font is not None and font.get("typeface"):
                embedded_fonts.add(font.get("typeface"))
    except Exception:
        pass

    return {
        "layouts": layouts,
        "slides": slides,
        "theme_colors": theme_colors,
        "embedded_fonts": sorted(embedded_fonts),
    }


def diff_profiles(a: dict, b: dict) -> list[str]:
    """Compare two profiles and return a list of human-readable diffs.
    Empty list = structurally identical."""
    diffs: list[str] = []

    # Layouts — sort by slide_type for stable comparison (rIds may differ
    # so layout order in the master is not stable).
    a_layouts_by_st = {
        l["slide_type"]: l for l in a["layouts"] if l["slide_type"]
    }
    b_layouts_by_st = {
        l["slide_type"]: l for l in b["layouts"] if l["slide_type"]
    }
    if set(a_layouts_by_st) != set(b_layouts_by_st):
        only_a = sorted(set(a_layouts_by_st) - set(b_layouts_by_st))
        only_b = sorted(set(b_layouts_by_st) - set(a_layouts_by_st))
        if only_a:
            diffs.append(
                f"layouts only in A (annotated slide_types): {only_a}"
            )
        if only_b:
            diffs.append(
                f"layouts only in B (annotated slide_types): {only_b}"
            )
    for st in sorted(set(a_layouts_by_st) & set(b_layouts_by_st)):
        la, lb = a_layouts_by_st[st], b_layouts_by_st[st]
        if la["name"] != lb["name"]:
            diffs.append(
                f"layout '{st}' name differs: "
                f"A={la['name']!r} vs B={lb['name']!r}"
            )
        if la["lib"] != lb["lib"]:
            diffs.append(
                f"layout '{st}' lib differs: "
                f"A={la['lib']!r} vs B={lb['lib']!r}"
            )
        if la["spec_version"] != lb["spec_version"]:
            diffs.append(
                f"layout '{st}' spec_version differs: "
                f"A={la['spec_version']!r} vs B={lb['spec_version']!r}"
            )

    # Also report unannotated layout count (Blank etc.) for sanity.
    a_unann = sum(1 for l in a["layouts"] if not l["slide_type"])
    b_unann = sum(1 for l in b["layouts"] if not l["slide_type"])
    if a_unann != b_unann:
        diffs.append(
            f"unannotated layout count differs: A={a_unann} vs B={b_unann}"
        )

    # Slides — compared positionally (slide order matters).
    if len(a["slides"]) != len(b["slides"]):
        diffs.append(
            f"slide count differs: A={len(a['slides'])} vs "
            f"B={len(b['slides'])}"
        )
    for sa, sb in zip(a["slides"], b["slides"]):
        if sa["slide_type"] != sb["slide_type"]:
            diffs.append(
                f"slide {sa['idx']}: slide_type differs: "
                f"A={sa['slide_type']!r} vs B={sb['slide_type']!r}"
            )
        if sa["placeholder_names"] != sb["placeholder_names"]:
            diffs.append(
                f"slide {sa['idx']}: placeholder names differ: "
                f"A={sa['placeholder_names']} vs "
                f"B={sb['placeholder_names']}"
            )

    # Theme colors.
    if a["theme_colors"] != b["theme_colors"]:
        for slot in sorted(set(a["theme_colors"]) | set(b["theme_colors"])):
            va = a["theme_colors"].get(slot)
            vb = b["theme_colors"].get(slot)
            if va != vb:
                diffs.append(
                    f"theme color slot '{slot}': A={va!r} vs B={vb!r}"
                )

    # Embedded fonts.
    if a["embedded_fonts"] != b["embedded_fonts"]:
        diffs.append(
            f"embedded fonts differ: A={a['embedded_fonts']} vs "
            f"B={b['embedded_fonts']}"
        )

    return diffs


def diff_pptx(a_path: "Path | str", b_path: "Path | str") -> list[str]:
    """Public API — open both decks, profile, diff. Returns diff list."""
    a = _profile(Path(a_path))
    b = _profile(Path(b_path))
    return diff_profiles(a, b)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("a", help="first .pptx")
    ap.add_argument("b", help="second .pptx")
    args = ap.parse_args()

    a_path = Path(args.a)
    b_path = Path(args.b)
    if not a_path.exists():
        print(f"error: {a_path} not found", file=sys.stderr)
        return 2
    if not b_path.exists():
        print(f"error: {b_path} not found", file=sys.stderr)
        return 2

    try:
        diffs = diff_pptx(a_path, b_path)
    except Exception as e:  # noqa: BLE001
        print(f"error opening one of the decks: {e}", file=sys.stderr)
        return 2

    if not diffs:
        print(f"structurally identical: {a_path} == {b_path}")
        return 0
    print(f"diffs ({len(diffs)}):")
    for d in diffs:
        print(f"  - {d}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
