"""Plain-Python test harness for pptx_oxml.

Run: python3 .claude/skills/test_pptx_oxml.py
Exits 0 on all-pass, 1 on any failure.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pptx_oxml as ox  # noqa: E402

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


# ---- Namespaces -----------------------------------------------------------
print("namespaces:")
check("NS_A is drawingml/main",      ox.NS_A == "http://schemas.openxmlformats.org/drawingml/2006/main")
check("NS_P is presentationml/main", ox.NS_P == "http://schemas.openxmlformats.org/presentationml/2006/main")
check("NS_R is officeDocument/rels", ox.NS_R == "http://schemas.openxmlformats.org/officeDocument/2006/relationships")
check("NS_PRES is our marker URI",   ox.NS_PRES == "https://presentable.dev/ppt/v1")
check("EMU_PER_PX is 6350",          ox.EMU_PER_PX == 6350)


print("\npx_to_emu:")
check("px_to_emu(0) == 0",            ox.px_to_emu(0) == 0)
check("px_to_emu(1) == 6350",         ox.px_to_emu(1) == 6350)
check("px_to_emu(1920) == 12192000",  ox.px_to_emu(1920) == 12192000)
check("px_to_emu(1080) == 6858000",   ox.px_to_emu(1080) == 6858000)
check("px_to_emu rounds half",        ox.px_to_emu(0.5) == 3175)

print("\nemu_to_px:")
check("emu_to_px(0) == 0",            ox.emu_to_px(0) == 0)
check("emu_to_px(6350) == 1",         ox.emu_to_px(6350) == 1)
check("round-trip 1920",              ox.emu_to_px(ox.px_to_emu(1920)) == 1920)


print("\nsolid_fill_scheme:")
xml = ox.solid_fill_scheme("accent1")
check("contains a:solidFill",  "<a:solidFill" in xml)
check("contains a:schemeClr",  "<a:schemeClr" in xml)
check("references accent1",    'val="accent1"' in xml)
check("declares a: namespace", f'xmlns:a="{ox.NS_A}"' in xml)

# All 12 theme slots accepted
for slot in ["bg1","tx1","bg2","tx2","accent1","accent2","accent3","accent4","accent5","accent6","hlink","folHlink"]:
    check(f"slot {slot} accepted", slot in ox.solid_fill_scheme(slot))

# Bad slot rejected
try:
    ox.solid_fill_scheme("not-a-slot")
    check("bad slot raises", False, "expected ValueError")
except ValueError:
    check("bad slot raises", True)


print("\nsolid_fill_srgb:")
xml = ox.solid_fill_srgb("#1A2847")
check("uppercase hex preserved", 'val="1A2847"' in xml)
check("lowercase normalized",    'val="1A2847"' in ox.solid_fill_srgb("#1a2847"))
check("no leading hash",         'val="1A2847"' in ox.solid_fill_srgb("1a2847"))
try:
    ox.solid_fill_srgb("#xyz")
    check("bad hex raises", False, "expected ValueError")
except ValueError:
    check("bad hex raises", True)
try:
    ox.solid_fill_srgb("#12345")  # 5 chars, invalid
    check("short hex raises", False, "expected ValueError")
except ValueError:
    check("short hex raises", True)


print("\nfont_ref_scheme:")
check("heading -> +mj-lt", 'typeface="+mj-lt"' in ox.font_ref_scheme("heading"))
check("body -> +mn-lt",    'typeface="+mn-lt"' in ox.font_ref_scheme("body"))
check("metadata -> +mn-lt",'typeface="+mn-lt"' in ox.font_ref_scheme("metadata"))
try:
    ox.font_ref_scheme("display")
    check("unknown raises", False)
except ValueError:
    check("unknown raises", True)


print("\npres_layout_annotation:")
xml = ox.pres_layout_annotation(slide_type="workstream", lib="consulting-style-bold")
check("contains extLst",          "<p:extLst" in xml)
check("contains marker URI",      "{presentable-injector-v1}" in xml)
check("contains pres namespace",  ox.NS_PRES in xml)
check("contains slide_type attr", 'slide_type="workstream"' in xml)
check("contains lib attr",        'lib="consulting-style-bold"' in xml)
check("contains spec_version",    'spec_version="1"' in xml)


print("\ntext_run:")

def fake_resolver(token):
    return ("scheme", {"ink": "tx1", "accent": "accent1"}[token])

xml = ox.text_run(
    "Hello",
    font_token="body",
    color_token="ink",
    color_resolver=fake_resolver,
    size_pt=13.5,
)
check("a:r element",         "<a:r" in xml)
check("a:rPr element",       "<a:rPr" in xml)
check("text content",        "<a:t>Hello</a:t>" in xml)
check("size in 100ths",      'sz="1350"' in xml)  # 13.5 pt -> 1350
check("scheme color tx1",    'val="tx1"' in xml)
check("font scheme body",    'typeface="+mn-lt"' in xml)
check("escape XML special",  "&lt;" in ox.text_run("<x>", font_token="body", color_token="ink",
                                                    color_resolver=fake_resolver, size_pt=12))

# uppercase transform
upper = ox.text_run("hello", font_token="body", color_token="ink",
                    color_resolver=fake_resolver, size_pt=12, transform="uppercase")
check("uppercase transform", "<a:t>HELLO</a:t>" in upper)

# letter-spacing in 1/100 pt
spaced = ox.text_run("ABC", font_token="metadata", color_token="ink-muted",
                     color_resolver=lambda t: ("scheme", "tx2"), size_pt=9.75,
                     letter_spacing_em=0.24)
# 0.24em at 9.75pt = 2.34pt = 234 (1/100 pt)
check("letter-spacing spc",  'spc="234"' in spaced)

# bold
bold = ox.text_run("X", font_token="heading", color_token="ink",
                   color_resolver=fake_resolver, size_pt=36, weight=700)
check("bold weight",         'b="1"' in bold)


print("\ntext_frame:")
xml = ox.text_frame(
    rect_emu={"x": 100000, "y": 200000, "w": 1000000, "h": 300000},
    runs=["<a:r xmlns:a=\"...\"/>"],
    autofit=True,
)
check("p:txBody",     "<p:txBody" in xml)
check("a:bodyPr",     "<a:bodyPr" in xml)
check("normAutofit",  "<a:normAutofit/>" in xml)
no_af = ox.text_frame(rect_emu={"x":0,"y":0,"w":1,"h":1}, runs=[], autofit=False)
check("no autofit",   "<a:normAutofit/>" not in no_af)


print("\nplaceholder_sp:")
sp = ox.placeholder_sp(
    name="headline",
    ph_type="body",
    idx=10,
    rect_emu={"x": 762000, "y": 1016000, "w": 10668000, "h": 1397000},
    body_xml="<p:txBody xmlns:p=\"...\" xmlns:a=\"...\"/>",
    shape_id=2,
)
check("p:sp wrapper",        "<p:sp" in sp)
check("nvSpPr",              "<p:nvSpPr" in sp)
check("name attr",           'name="headline"' in sp)
check("ph type",             'type="body"' in sp)
check("ph idx",              'idx="10"' in sp)
check("xfrm offset",         'x="762000"' in sp and 'y="1016000"' in sp)
check("xfrm extent",         'cx="10668000"' in sp and 'cy="1397000"' in sp)
check("shape_id emitted",    'id="2"' in sp)
check("no hardcoded id=0",   'id="0"' not in sp)

# shape_id is required (TypeError when omitted)
try:
    ox.placeholder_sp(
        name="x", ph_type="body", idx=1,
        rect_emu={"x":0,"y":0,"w":1,"h":1},
    )
    check("missing shape_id raises", False, "expected TypeError")
except TypeError:
    check("missing shape_id raises", True)

# A second shape_id flows through verbatim
sp42 = ox.placeholder_sp(
    name="x", ph_type="body", idx=1,
    rect_emu={"x":0,"y":0,"w":1,"h":1},
    shape_id=42,
)
check("shape_id=42 flows through", 'id="42"' in sp42)

# Non-positive shape_ids are rejected
try:
    ox.placeholder_sp(
        name="x", ph_type="body", idx=1,
        rect_emu={"x":0,"y":0,"w":1,"h":1},
        shape_id=0,
    )
    check("shape_id=0 raises", False, "expected ValueError")
except ValueError:
    check("shape_id=0 raises", True)


print("\nrect_shape:")
fill = ox.solid_fill_scheme("accent1")
sp = ox.rect_shape(rect_emu={"x":100,"y":200,"w":300,"h":4}, fill_xml=fill, shape_id=7)
check("p:sp",              "<p:sp" in sp)
check("prstGeom rect",     'prst="rect"' in sp)
check("fill embedded",     "schemeClr" in sp and 'val="accent1"' in sp)
check("offset/extent",     'x="100"' in sp and 'cx="300"' in sp)
check("shape_id emitted",  'id="7"' in sp)
check("no hardcoded id=0", 'id="0"' not in sp)

ln = ox.rect_shape(rect_emu={"x":0,"y":0,"w":1000,"h":1}, fill_xml=fill, prst="line", shape_id=8)
check("line preset",       'prst="line"' in ln)
check("line shape_id",     'id="8"' in ln)

try:
    ox.rect_shape(rect_emu={"x":0,"y":0,"w":1,"h":1}, fill_xml=fill)
    check("rect_shape missing shape_id raises", False, "expected TypeError")
except TypeError:
    check("rect_shape missing shape_id raises", True)


print("\nIdAllocator:")
alloc = ox.IdAllocator()
check("default starts at 2",   alloc.next() == 2)
check("monotonic increment",   alloc.next() == 3 and alloc.next() == 4)
check("peek without advance",  alloc.peek() == 5 and alloc.peek() == 5)
alloc2 = ox.IdAllocator(start=100)
check("custom start",          alloc2.next() == 100 and alloc2.next() == 101)
try:
    ox.IdAllocator(start=0)
    check("start=0 raises", False)
except ValueError:
    check("start=0 raises", True)
try:
    ox.IdAllocator(start=-1)
    check("start=-1 raises", False)
except ValueError:
    check("start=-1 raises", True)


print("\nparse_layout_annotation:")
from lxml import etree as _et
xml = (
    '<p:sldLayout xmlns:p="' + ox.NS_P + '" xmlns:pres="' + ox.NS_PRES + '">'
    '<p:cSld><p:extLst><p:ext uri="{presentable-injector-v1}">'
    '<pres:layout slide_type="cover" spec_version="1" lib="consulting-style-bold"/>'
    '</p:ext></p:extLst></p:cSld>'
    '</p:sldLayout>'
)
elem = _et.fromstring(xml)
ann = ox.parse_layout_annotation(elem)
check("annotation found",         ann is not None)
check("slide_type extracted",     ann["slide_type"] == "cover")
check("lib extracted",            ann["lib"] == "consulting-style-bold")
check("spec_version extracted",   ann["spec_version"] == "1")

# Layout without our annotation -> None
plain = _et.fromstring(f'<p:sldLayout xmlns:p="{ox.NS_P}"><p:cSld/></p:sldLayout>')
check("missing annotation None",  ox.parse_layout_annotation(plain) is None)


print(f"\n{PASS} passed, {FAIL} failed")
if FAIL:
    for f in FAILURES:
        print(f"  - {f}")
sys.exit(1 if FAIL else 0)
