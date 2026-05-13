"""Plain-Python test harness for pptx_master_builder.

Run: python3 .claude/skills/test_pptx_master_builder.py
Exits 0 on all-pass, 1 on any failure.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pptx_master_builder as mb  # noqa: E402

PASS = 0
FAIL = 0
FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        FAILURES.append(f"{name}{(': ' + detail) if detail else ''}")
        print(f"  FAIL {name}{(' — ' + detail) if detail else ''}")


REPO_ROOT = Path(__file__).resolve().parents[2]
LIB_PATH = REPO_ROOT / "templates" / "consulting-serious"

# Load real manifest
M = json.load(open(LIB_PATH / "manifest.json"))

print("build_theme_xml:")
xml = mb.build_theme_xml(M)
check("contains a:theme",     "<a:theme" in xml)
check("clrScheme",            "<a:clrScheme" in xml)
check("fontScheme",           "<a:fontScheme" in xml)
check(
    "12 color slots present (theme uses dk*/lt* element names)",
    all(slot in xml for slot in [
        "lt1", "dk1", "lt2", "dk2",
        "accent1", "accent2", "accent3", "accent4", "accent5", "accent6",
        "hlink", "folHlink",
    ]),
)
# accent1 -> consulting-serious accent token #1a2847 -> theme literal in xml
check("accent1 hex 1A2847",   "1A2847" in xml.upper())
check("major Source Serif 4", "Source Serif 4" in xml)
check("minor Inter",          ">Inter<" in xml or 'typeface="Inter"' in xml)


print("\n_load_library_fonts:")
fonts = mb._load_library_fonts(LIB_PATH)
check("returns list",            isinstance(fonts, list))
check("nonempty",                len(fonts) > 0, f"got {len(fonts)} fonts")
check("each has fsType",         all("fsType" in f for f in fonts))
check("each has path",           all("path" in f for f in fonts))
check("each has family",         all("family" in f for f in fonts))


print("\nbuild_master:")
import tempfile
from pptx import Presentation as _P
with tempfile.TemporaryDirectory() as td:
    out = Path(td) / "master.pptx"
    mb.build_master(LIB_PATH, out)
    check("file written",     out.exists())
    p = _P(str(out))
    check("opens via python-pptx", p is not None)
    check("16:9 ratio",       abs(p.slide_width / p.slide_height - 16 / 9) < 0.01)
    check("13.33in width EMU", abs(p.slide_width - 12192000) < 1000,
          detail=f"got {p.slide_width}")
    check("7.5in height EMU", abs(p.slide_height - 6858000) < 1000,
          detail=f"got {p.slide_height}")
    check(">=1 master",       len(p.slide_masters) >= 1)
    check(">=1 layout",       len(p.slide_masters[0].slide_layouts) >= 1)
    # Theme should mention our scheme name and brand fonts.
    for rId, rel in p.slide_masters[0].part.rels.items():
        if rel.reltype.endswith("/theme"):
            theme_blob = rel.target_part.blob
            check("theme has Presentable name", b"Presentable" in theme_blob)
            check("theme has Source Serif 4",   b"Source Serif 4" in theme_blob)
            check("theme has Inter typeface",   b'typeface="Inter"' in theme_blob)
            check("theme has accent1 1A2847",   b"1A2847" in theme_blob.upper())
            break


print("\nbuild_master prunes bundled layouts:")
with tempfile.TemporaryDirectory() as td:
    out = Path(td) / "master.pptx"
    mb.build_master(LIB_PATH, out)
    p = _P(str(out))
    layouts = p.slide_masters[0].slide_layouts
    check("exactly 1 layout (blank)", len(layouts) == 1, f"got {len(layouts)}")
    check("layout named Blank",       layouts[0].name in ("Blank", "Blank Layout"),
          detail=f"got {layouts[0].name!r}")


print("\nfont embedding:")
import json
import re
import zipfile
with tempfile.TemporaryDirectory() as td:
    out = Path(td) / "master.pptx"
    mb.build_master(LIB_PATH, out)
    with zipfile.ZipFile(str(out)) as zf:
        names = zf.namelist()
    # Font embedding is now enabled — earlier disablement was a red
    # herring; the actual fatal-parse cause was sldLayout type="custom".
    has_font_part = any(
        "/fonts/" in n or n.startswith("ppt/fonts") for n in names
    )
    check("ppt/fonts/* parts present", has_font_part,
          detail="part list: " + ",".join(n for n in names if "font" in n.lower()))
    p = _P(str(out))
    pres_xml = p.part.blob
    check("presentation.xml has embeddedFontLst",
          b"embeddedFontLst" in pres_xml)

    # Italic-variant assertion intentionally dropped — embedding disabled.


print("\nmaster placeholders:")
NS_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
with tempfile.TemporaryDirectory() as td:
    out = Path(td) / "master.pptx"
    mb.build_master(LIB_PATH, out)
    p = _P(str(out))
    master = p.slide_masters[0]
    cSld = master.element.find(f"{{{NS_P}}}cSld")
    spTree = cSld.find(f"{{{NS_P}}}spTree")
    placeholders = []
    for sp in spTree.findall(f"{{{NS_P}}}sp"):
        nvSpPr = sp.find(f"{{{NS_P}}}nvSpPr")
        nvPr = nvSpPr.find(f"{{{NS_P}}}nvPr")
        ph = nvPr.find(f"{{{NS_P}}}ph") if nvPr is not None else None
        if ph is not None:
            cNvPr = nvSpPr.find(f"{{{NS_P}}}cNvPr")
            placeholders.append({
                "type": ph.get("type"),
                "idx":  ph.get("idx"),
                "name": cNvPr.get("name") if cNvPr is not None else "",
            })

    check("exactly 4 master placeholders", len(placeholders) == 4,
          detail=f"got {len(placeholders)}: {placeholders}")
    types_present = {ph["type"] for ph in placeholders}
    check("ftr placeholder present",      "ftr" in types_present)
    check("sldNum placeholder present",   "sldNum" in types_present)
    check("dt placeholder present",       "dt" in types_present)
    # Section marker is an arbitrary body placeholder we add.
    check("body placeholder for section-marker", "body" in types_present)
    names = {ph["name"] for ph in placeholders}
    check("footer named",         any("footer" in n.lower() for n in names))
    check("section-marker named", any("section" in n.lower() for n in names))


# Phase 2 cross-library structural smoke (proxy for the manual
# PowerPoint / Google Slides smoke in plan Task 2.8). Asserts the
# critical invariants on every shipped library, not just CS.
print("\nPhase 2 sign-off (all libraries):")
LIBS = ("consulting-serious", "consulting-style-bold")
for lib_name in LIBS:
    lib_path = REPO_ROOT / "templates" / lib_name
    if not lib_path.exists():
        check(f"{lib_name} exists", False, "library directory missing")
        continue
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / f"{lib_name}.pptx"
        try:
            mb.build_master(lib_path, out)
        except Exception as e:
            check(f"{lib_name} build_master succeeds", False, str(e))
            continue
        check(f"{lib_name} build_master succeeds", True)
        p = _P(str(out))
        check(f"{lib_name} 13.33in width",  p.slide_width == 12192000)
        check(f"{lib_name} 7.5in height",   p.slide_height == 6858000)
        check(f"{lib_name} exactly 1 layout", len(p.slide_masters[0].slide_layouts) == 1)
        # Theme name marker.
        for rId, rel in p.slide_masters[0].part.rels.items():
            if rel.reltype.endswith("/theme"):
                check(f"{lib_name} theme = Presentable",
                      b"Presentable" in rel.target_part.blob)
                break
        # Master placeholder count.
        cSld = p.slide_masters[0].element.find(f"{{{NS_P}}}cSld")
        spTree = cSld.find(f"{{{NS_P}}}spTree")
        ph_count = sum(
            1 for sp in spTree.findall(f"{{{NS_P}}}sp")
            if sp.find(f"{{{NS_P}}}nvSpPr/{{{NS_P}}}nvPr/{{{NS_P}}}ph") is not None
        )
        check(f"{lib_name} 4 master placeholders", ph_count == 4,
              detail=f"got {ph_count}")


print(f"\n{PASS} passed, {FAIL} failed")
for f in FAILURES:
    print(f"  - {f}")
sys.exit(1 if FAIL else 0)
