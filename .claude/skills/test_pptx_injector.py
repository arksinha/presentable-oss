"""Plain-Python test harness for pptx_injector.

Run: python3 .claude/skills/test_pptx_injector.py
Exits 0 on all-pass, 1 on any failure.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pptx_injector as inj  # noqa: E402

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
LIB_PATH = REPO_ROOT / "templates" / "consulting-style-bold"
MANIFEST = json.load(open(LIB_PATH / "manifest.json"))


# =========================================================================
# Task 4.1 — _load_spec + overrides merge
# =========================================================================
print("Task 4.1 — _load_spec:")
spec = inj._load_spec("consulting-style-bold", "cover")
check("returns dict",                  isinstance(spec, dict))
check("has slide_type",                spec.get("slide_type") == "cover")
check("has library",                   spec.get("library") == "consulting-style-bold")
check("has page_size_px",              spec.get("page_size_px") == {"w": 1920, "h": 1080})
check("has shapes list",               isinstance(spec.get("shapes"), list))
check("11 shapes (page rect + logo image + title + subtitle + meta-rule + 3 meta-label/value pairs)",
      len(spec["shapes"]) == 11,
      detail=f"got {len(spec['shapes'])}")

# Overrides take precedence over the base. cover.overrides.json replaces
# the entire `shapes` array. The base + overrides happen to specify the
# same content, so we assert the merge ran cleanly + the array is from
# the override (which we can verify by checking that shape order/types
# match what's in the overrides file).
check("first shape rect (page bg)",    spec["shapes"][0]["kind"] == "rect")
check("second shape image (logo)",     spec["shapes"][1]["kind"] == "image")
check("third shape text-frame (title)", spec["shapes"][2]["kind"] == "text-frame")
check("title size_pt 54",              spec["shapes"][2]["text"]["size_pt"] == 54.0)
check("subtitle size_pt 18",           spec["shapes"][3]["text"]["size_pt"] == 18.0)
check("meta value size_pt 12.75",      spec["shapes"][6]["text"]["size_pt"] == 12.75)


# Synthetic deep-merge test: arrays replace, dicts merge.
base = {"a": 1, "b": {"c": 2, "d": 3}, "e": [1, 2, 3]}
ovr = {"b": {"c": 99}, "e": [9]}
merged = inj._deep_merge_overrides(base, ovr)
check("dict deep-merge",          merged["b"] == {"c": 99, "d": 3})
check("array replace",            merged["e"] == [9])
check("untouched key preserved",  merged["a"] == 1)

# Missing spec -> FileNotFoundError
try:
    inj._load_spec("consulting-style-bold", "does-not-exist")
    check("missing spec raises", False)
except FileNotFoundError:
    check("missing spec raises", True)


# =========================================================================
# Task 4.2 — _resolve_token_default_mode
# =========================================================================
print("\nTask 4.2 — _resolve_token_default_mode:")
resolver = inj._resolve_token_default_mode(MANIFEST)

# Color: 'ink' is mapped via theme_mapping to tx1 -> ("scheme", "tx1")
check("color ink -> scheme tx1",       resolver.color("ink") == ("scheme", "tx1"))
# 'accent' -> accent1
check("color accent -> scheme accent1", resolver.color("accent") == ("scheme", "accent1"))
# 'ink-muted' -> tx2
check("color ink-muted -> tx2",        resolver.color("ink-muted") == ("scheme", "tx2"))
# 'warm' -> accent3 (per consulting-style-bold manifest)
check("color warm -> accent3",         resolver.color("warm") == ("scheme", "accent3"))
# 'bg' -> bg1
check("color bg -> bg1",               resolver.color("bg") == ("scheme", "bg1"))

# Font tokens -> scheme slots
check("font heading -> +mj-lt",        resolver.font("heading") == ("scheme", "+mj-lt"))
check("font body -> +mn-lt",           resolver.font("body") == ("scheme", "+mn-lt"))
check("font metadata -> +mn-lt",       resolver.font("metadata") == ("scheme", "+mn-lt"))

# Resolver is callable directly (used as color_resolver= by text_run)
check("__call__ delegates to color",   resolver("ink") == ("scheme", "tx1"))

# Token absent from theme_mapping but present in tokens.color -> srgb fallback.
synthetic = {
    "theme_mapping": {"bg1": {"from_token": "bg"}},
    "tokens": {"color": {"bg": "#fdfdfc", "weird": "#abcdef"}},
}
fallback = inj._resolve_token_default_mode(synthetic)
check("srgb fallback for unmapped token",
      fallback.color("weird") == ("srgb", "ABCDEF"))

# Unknown color token -> KeyError
try:
    fallback.color("nonexistent")
    check("unknown color raises", False)
except KeyError:
    check("unknown color raises", True)

# Unknown font token -> KeyError
try:
    resolver.font("nonexistent")
    check("unknown font raises", False)
except KeyError:
    check("unknown font raises", True)


# =========================================================================
# Task 4.3 — _emit_text_frame_xml
# =========================================================================
print("\nTask 4.3 — _emit_text_frame_xml:")

# A free, non-placeholder text-frame shape (e.g. a decorative line of
# layout-only copy). The cover spec evolved across phases: in Phase 4
# shapes[1] (cover-title) was non-placeholder, but Phase 7a binds it to
# fields.title for content substitution. Pick the first remaining
# non-placeholder text-frame instead so this test still exercises the
# non-placeholder branch of _emit_text_frame_xml.
title_shape = next(
    s for s in spec["shapes"]
    if s.get("kind") == "text-frame" and not s.get("is_placeholder")
)
idx_gen = inj._ph_idx_counter()
id_alloc = inj.ox.IdAllocator(start=2)
xml = inj._emit_text_frame_xml(title_shape, resolver, idx_gen=idx_gen, id_alloc=id_alloc)
check("text-frame returns <p:sp>",     "<p:sp" in xml)
check("text-frame has txBody",         "<p:txBody" in xml or "<p:txBody>" in xml or "<p:txBody " in xml)
check("text-frame has no <p:ph>",      "<p:ph " not in xml)
# rect_px x=120 -> 120*6350 = 762000 EMU (every layout-static text-frame
# in the cover spec sits at x=120, the page margin).
check("text-frame x EMU = 762000",     'x="762000"' in xml)
# cover-meta-label size_pt=9.75 in spec → 9.75 × (1/1.5) = 6.5pt at
# emit time → sz=650. The injector applies PPT_SIZE_SCALE to compensate
# for OOXML's wider rendering vs CSS metrics; specs stay CSS-derived.
check("text-frame size scaled (650)",  'sz="650"' in xml)
# metadata font -> +mn-lt
check("metadata -> +mn-lt",            '+mn-lt' in xml)
# warm -> accent3 schemeClr (style-bold cover labels use the warm/olive accent)
check("warm -> accent3 schemeClr",     'val="accent3"' in xml)
# Literal text shows up because is_placeholder is False. cover-meta-label
# applies transform=uppercase, so the rendered text is the uppercase form.
check("literal text rendered",         "PREPARED FOR" in xml)


# Placeholder text-frame with explicit binding.
ph_shape = {
    "id": "title",
    "kind": "text-frame",
    "rect_px": {"x": 120, "y": 200, "w": 1500, "h": 80},
    "is_placeholder": True,
    "binding": "fields.title",
    "ph_type": "title",
    "text": {
        "value": "Example title",
        "color_token": "ink",
        "font_family_token": "heading",
        "size_pt": 54.0,
        "weight": 350,
    },
}
xml_ph = inj._emit_text_frame_xml(ph_shape, resolver, idx_gen=idx_gen, id_alloc=id_alloc)
check("placeholder has <p:ph",         "<p:ph " in xml_ph)
check("placeholder type=title",        'type="title"' in xml_ph)
check("placeholder name=title",        'name="title"' in xml_ph)
check("placeholder binding marker",    "{{fields.title}}" in xml_ph)
check("placeholder pres:bind path",    'path="fields.title"' in xml_ph)
check("placeholder NOT literal text",  "Example title" not in xml_ph)
check("placeholder autofit ON",        "<a:normAutofit" in xml_ph)


# Italic, uppercase transform, letter-spacing carried through.
fancy_shape = {
    "id": "label",
    "kind": "text-frame",
    "rect_px": {"x": 0, "y": 0, "w": 100, "h": 20},
    "text": {
        "value": "Prepared for",
        "color_token": "ink-muted",
        "font_family_token": "metadata",
        "size_pt": 9.75,
        "weight": 500,
        "transform": "uppercase",
        "letter_spacing_em": 0.14,
    },
}
xml_fancy = inj._emit_text_frame_xml(fancy_shape, resolver, idx_gen=idx_gen, id_alloc=id_alloc)
check("uppercase applied",        "PREPARED FOR" in xml_fancy)
check("letter spacing emitted",   ' spc="' in xml_fancy)
check("metadata -> +mn-lt",       '+mn-lt' in xml_fancy)
check("ink-muted -> tx2",         'val="tx2"' in xml_fancy)
check("weight 500 NOT bold",      ' b="1"' not in xml_fancy)


# Bold weight (>=600) should produce b="1".
bold_shape = {
    "id": "bold",
    "kind": "text-frame",
    "rect_px": {"x": 0, "y": 0, "w": 100, "h": 20},
    "text": {"value": "Bold", "color_token": "ink",
             "font_family_token": "body", "size_pt": 14.0, "weight": 700},
}
xml_bold = inj._emit_text_frame_xml(bold_shape, resolver, idx_gen=idx_gen, id_alloc=id_alloc)
check("weight 700 -> bold",       ' b="1"' in xml_bold)


# =========================================================================
# Task 4.4 — _emit_rect_xml + _emit_line_xml
# =========================================================================
print("\nTask 4.4 — _emit_rect_xml / _emit_line_xml:")

# Page rect from real spec. The style-bold cover is dark-navy filled, so
# the page rect uses fill_token=accent which resolves to accent1.
page_rect = spec["shapes"][0]
rect_xml = inj._emit_rect_xml(page_rect, resolver, id_alloc=id_alloc)
check("rect returns <p:sp>",            "<p:sp" in rect_xml)
check("rect has prstGeom rect",         'prst="rect"' in rect_xml)
# accent -> accent1
check("rect accent fill -> accent1",    'val="accent1"' in rect_xml)
# 1920px -> 1920*6350 = 12192000 EMU
check("rect cx EMU = 12192000",         'cx="12192000"' in rect_xml)
check("rect h cy EMU = 6858000",        'cy="6858000"' in rect_xml)

# Rect with no fill_token -> noFill
plain_rect = {"id": "spacer", "kind": "rect",
              "rect_px": {"x": 0, "y": 0, "w": 100, "h": 100}}
plain_xml = inj._emit_rect_xml(plain_rect, resolver, id_alloc=id_alloc)
check("rect with no token -> noFill",   "<a:noFill" in plain_xml)
check("rect with no token, no schemeClr",
      "schemeClr" not in plain_xml or 'val="bg1"' not in plain_xml)

# Rect with srgb-fallback token (token in tokens.color but not theme_mapping
# from_token). Use the synthetic resolver from earlier.
fallback_rect = {"id": "weird-rect", "kind": "rect",
                 "rect_px": {"x": 0, "y": 0, "w": 10, "h": 10},
                 "fill_token": "weird"}
fb_xml = inj._emit_rect_xml(fallback_rect, fallback, id_alloc=id_alloc)
check("rect srgb fallback uses srgbClr", "srgbClr" in fb_xml)
check("rect srgb fallback has hex",      'val="ABCDEF"' in fb_xml)

# Line shape
line_shape = {"id": "rule", "kind": "line",
              "rect_px": {"x": 120, "y": 100, "w": 80, "h": 1},
              "fill_token": "rule"}
line_xml = inj._emit_line_xml(line_shape, resolver, id_alloc=id_alloc)
check("line returns <p:sp>",            "<p:sp" in line_xml)
check("line has prstGeom line",         'prst="line"' in line_xml)
# 'rule' -> accent4
check("line rule fill -> accent4",      'val="accent4"' in line_xml)


# =========================================================================
# Task 4.5 — _emit_image_xml
# =========================================================================
print("\nTask 4.5 — _emit_image_xml:")
img_shape = {
    "id": "logo",
    "kind": "image",
    "rect_px": {"x": 100, "y": 100, "w": 400, "h": 200},
    "binding": "fields.logo",
}
img_xml = inj._emit_image_xml(img_shape, idx_gen=idx_gen, id_alloc=id_alloc)
check("image returns <p:sp>",            "<p:sp" in img_xml)
check("image has <p:ph",                 "<p:ph " in img_xml)
check("image type=pic",                  'type="pic"' in img_xml)
check("image name = field key (logo)",   'name="logo"' in img_xml)
check("image bind annotation present",   'path="fields.logo"' in img_xml)
check("image has NO txBody",             "<p:txBody" not in img_xml)
# 100*6350 = 635000
check("image x EMU = 635000",            'x="635000"' in img_xml)


# =========================================================================
# Task 4.6 — _emit_object_list_xml exemplar
# =========================================================================
print("\nTask 4.6 — _emit_object_list_xml:")
ol_shape = {
    "id": "tiles",
    "kind": "object-list",
    "rect_px": {"x": 120, "y": 200, "w": 400, "h": 300},
    "binding": "fields.tiles",
    "layout": {"cols": 3, "gap_px": 24, "max_items": 6},
}
ol_xml = inj._emit_object_list_xml(ol_shape, resolver, idx_gen=idx_gen, id_alloc=id_alloc)
check("object-list returns <p:sp>",       "<p:sp" in ol_xml)
check("object-list has <p:ph",            "<p:ph " in ol_xml)
check("object-list has item-template",    "<pres:item-template" in ol_xml)
check("object-list cols=3",               'cols="3"' in ol_xml)
check("object-list gap_px=24",            'gap_px="24' in ol_xml)
check("object-list max_items=6",          'max_items="6"' in ol_xml)
check("object-list binding fields.tiles", 'binding="fields.tiles"' in ol_xml)
check("object-list name = tiles",         'name="tiles"' in ol_xml)


# =========================================================================
# Task 4.7 — _build_layout_xml
# =========================================================================
print("\nTask 4.7 — _build_layout_xml:")
layout_xml = inj._build_layout_xml(spec, "consulting-style-bold", resolver)

# Top-level checks
check("XML declaration",         layout_xml.startswith('<?xml '))
check("root <p:sldLayout>",      "<p:sldLayout " in layout_xml)
check("xmlns:p declared",        f'xmlns:p="{inj.ox.NS_P}"' in layout_xml)
check("xmlns:a declared",        f'xmlns:a="{inj.ox.NS_A}"' in layout_xml)
check("type=cust (CT_SlideLayoutType enum)", 'type="cust"' in layout_xml)
check("preserve=1",              'preserve="1"' in layout_xml)

# Friendly name
check("cSld name=Cover",         '<p:cSld name="Cover">' in layout_xml)

# spTree boilerplate
check("nvGrpSpPr present",       '<p:nvGrpSpPr>' in layout_xml)
check("grpSpPr present",         '<p:grpSpPr>' in layout_xml)

# Annotation inside cSld extLst
check("pres:layout annotation",  '<pres:layout' in layout_xml)
check("annotation slide_type",   'slide_type="cover"' in layout_xml)
check("annotation lib",          'lib="consulting-style-bold"' in layout_xml)
check("annotation in cSld",      "</p:spTree><p:extLst>" in layout_xml)

# clrMapOvr
check("clrMapOvr masterClrMapping", "<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>" in layout_xml)

# Shape count: 11 shapes from cover spec, all emitted
# Count <p:sp opening tags (excluding nvSpPr/spPr substring overlaps)
import re
sp_open_count = len(re.findall(r"<p:sp[ >]", layout_xml))
check("11 shapes in spTree",     sp_open_count == 11, detail=f"got {sp_open_count}")

# Layout parses as well-formed XML
from lxml import etree as _et
try:
    elem = _et.fromstring(layout_xml.encode("utf-8"))
    check("layout parses as XML",  True)
except Exception as e:
    check("layout parses as XML",  False, detail=str(e))

# parse_layout_annotation finds our annotation
ann = inj.ox.parse_layout_annotation(elem)
check("parse_layout_annotation finds it",  ann is not None)
check("annotation slide_type=cover",      ann["slide_type"] == "cover")

# Test friendly name fallback for known slide_types
xml_workstream = inj._build_layout_xml(
    {"slide_type": "workstream", "shapes": []}, "consulting-style-bold", resolver
)
check("workstream -> Workstream",         '<p:cSld name="Workstream">' in xml_workstream)
xml_compare = inj._build_layout_xml(
    {"slide_type": "compare-2col", "shapes": []}, "consulting-style-bold", resolver
)
check("compare-2col -> Compare 2-Col",    '<p:cSld name="Compare 2-Col">' in xml_compare)


# =========================================================================
# Task 4.8 — inject_layout (master integration)
# =========================================================================
print("\nTask 4.8 — inject_layout:")
import tempfile
import pptx_master_builder as mb  # noqa: E402
from pptx import Presentation as _P

with tempfile.TemporaryDirectory() as td:
    master_path = Path(td) / "master.pptx"
    mb.build_master(LIB_PATH, master_path)
    # Master starts with 1 layout (Blank). Inject cover -> 2 layouts.
    inj.inject_layout(master_path, spec, "consulting-style-bold")

    prs = _P(str(master_path))
    layouts = prs.slide_masters[0].slide_layouts
    check("inject -> 2 layouts",         len(layouts) == 2,
          detail=f"got {len(layouts)}: {[l.name for l in layouts]}")
    names = {l.name for l in layouts}
    check("Cover layout present",        "Cover" in names)
    blank_names = ("Blank", "Blank Layout")
    check("Blank layout still present",  any(n in blank_names for n in names))

    # The new layout has the pres:layout annotation
    cover_layout = next(l for l in layouts if l.name == "Cover")
    ann = inj.ox.parse_layout_annotation(cover_layout.element)
    check("Cover has annotation",        ann is not None)
    check("annotation slide_type=cover", ann["slide_type"] == "cover" if ann else False)
    check("annotation lib correct",      ann["lib"] == "consulting-style-bold" if ann else False)

    # Cover has placeholders matching the cover spec. Phase 4 had no
    # is_placeholder=True shapes; Phase 7a's cover.overrides.json fix
    # binds cover-title to fields.title (ph_type=title) and cover-subtitle
    # to fields.subtitle (ph_type=body) so the populator can substitute
    # content.json values into the slide. The cover layout therefore now
    # carries exactly 2 layout-level <p:ph> placeholders.
    NS_P = inj.ox.NS_P
    cSld = cover_layout.element.find(f"{{{NS_P}}}cSld")
    spTree = cSld.find(f"{{{NS_P}}}spTree")
    sps = spTree.findall(f"{{{NS_P}}}sp")
    check(">=11 shapes in cover layout",  len(sps) >= 11, detail=f"got {len(sps)}")
    placeholders = [
        sp for sp in sps
        if sp.find(f"{{{NS_P}}}nvSpPr/{{{NS_P}}}nvPr/{{{NS_P}}}ph") is not None
    ]
    # style-bold cover marks 3 layout-level placeholders: cover-title,
    # cover-subtitle, and page-logo (a pic placeholder).
    check("3 placeholders (cover-title + cover-subtitle + page-logo)",
          len(placeholders) == 3, detail=f"got {len(placeholders)}")

    # sldLayoutIdLst now has 2 entries
    sld_layout_id_lst = prs.slide_masters[0].element.find(f"{{{NS_P}}}sldLayoutIdLst")
    check("sldLayoutIdLst has 2 entries", len(list(sld_layout_id_lst)) == 2,
          detail=f"got {len(list(sld_layout_id_lst))}")

    # Last entry's r:id resolves to a real layout part
    NS_R = inj.ox.NS_R
    last_entry = list(sld_layout_id_lst)[-1]
    last_rId = last_entry.get(f"{{{NS_R}}}id")
    check("last entry has r:id",         bool(last_rId))
    rel = prs.slide_masters[0].part.rels.get(last_rId)
    check("rId resolves to a part",      rel is not None)
    if rel is not None:
        check("part is a slideLayout",   rel.reltype.endswith("/slideLayout"))


# =========================================================================
# Task 4.9 — Idempotency on re-run
# =========================================================================
print("\nTask 4.9 — idempotency:")
with tempfile.TemporaryDirectory() as td:
    master_path = Path(td) / "master.pptx"
    mb.build_master(LIB_PATH, master_path)
    inj.inject_layout(master_path, spec, "consulting-style-bold")

    prs1 = _P(str(master_path))
    layouts_1 = list(prs1.slide_masters[0].slide_layouts)
    n_layouts_1 = len(layouts_1)
    rId_to_partname_1 = {}
    NS_R = inj.ox.NS_R
    sld_layout_id_lst_1 = prs1.slide_masters[0].element.find(
        f"{{{inj.ox.NS_P}}}sldLayoutIdLst"
    )
    rIds_1 = [child.get(f"{{{NS_R}}}id") for child in sld_layout_id_lst_1]
    check("after 1st inject: 2 layouts",  n_layouts_1 == 2,
          detail=f"got {n_layouts_1}")

    # Re-inject the same spec - layout count must remain 2.
    inj.inject_layout(master_path, spec, "consulting-style-bold")
    prs2 = _P(str(master_path))
    layouts_2 = list(prs2.slide_masters[0].slide_layouts)
    n_layouts_2 = len(layouts_2)
    sld_layout_id_lst_2 = prs2.slide_masters[0].element.find(
        f"{{{inj.ox.NS_P}}}sldLayoutIdLst"
    )
    rIds_2 = [child.get(f"{{{NS_R}}}id") for child in sld_layout_id_lst_2]
    check("after 2nd inject: still 2 layouts",  n_layouts_2 == 2,
          detail=f"got {n_layouts_2}")
    check("Cover annotation still present after re-inject",
          inj.ox.parse_layout_annotation(
              next(l for l in layouts_2 if l.name == "Cover").element
          ) is not None)
    # The rId for the cover layout should be preserved (same set of rIds).
    check("rIds preserved across re-inject",
          set(rIds_1) == set(rIds_2),
          detail=f"first={rIds_1}, second={rIds_2}")


# =========================================================================
# Task 4.10 — LayoutNameCollision
# =========================================================================
print("\nTask 4.10 — LayoutNameCollision halt:")
from lxml import etree as _et2
with tempfile.TemporaryDirectory() as td:
    master_path = Path(td) / "master.pptx"
    mb.build_master(LIB_PATH, master_path)

    # Rename the existing Blank layout to "Cover" to simulate a host
    # master that ships its own layout named "Cover" without our
    # annotation. Save, then attempt to inject our cover - should raise.
    p_setup = _P(str(master_path))
    blank_layout = p_setup.slide_masters[0].slide_layouts[0]
    cSld = blank_layout.element.find(f"{{{inj.ox.NS_P}}}cSld")
    cSld.set("name", "Cover")
    p_setup.save(str(master_path))

    # Sanity check: Cover layout exists with no annotation.
    p_verify = _P(str(master_path))
    coll_layout = next(l for l in p_verify.slide_masters[0].slide_layouts
                       if l.name == "Cover")
    check("preset Cover layout exists",      coll_layout is not None)
    check("preset has NO annotation",
          inj.ox.parse_layout_annotation(coll_layout.element) is None)

    # Inject - should raise LayoutNameCollision
    raised = False
    err_msg = ""
    try:
        inj.inject_layout(master_path, spec, "consulting-style-bold")
    except inj.LayoutNameCollision as e:
        raised = True
        err_msg = str(e)
    check("LayoutNameCollision raised",       raised)
    check("error mentions 'Cover'",           "Cover" in err_msg)


# =========================================================================
# Task 4.11 — CLI helpers (subprocess smoke for the binary)
# =========================================================================
print("\nTask 4.11 — CLI:")
import subprocess

# _list_specs_for_library returns just slide_type names (no .overrides files)
specs = inj._list_specs_for_library("consulting-style-bold")
check("specs list nonempty",     len(specs) >= 1, detail=f"got {specs}")
check("specs contains cover",    "cover" in specs)
check("specs excludes overrides",
      not any(s.endswith(".overrides") for s in specs))

# CLI smoke: build a master, inject via CLI, re-open and verify.
INJECTOR_CLI = str(Path(__file__).resolve().parent / "pptx_injector.py")
with tempfile.TemporaryDirectory() as td:
    master_path = Path(td) / "master.pptx"
    mb.build_master(LIB_PATH, master_path)
    # --slide-type cover
    res = subprocess.run(
        ["python3", INJECTOR_CLI,
         "--master", str(master_path),
         "--library", "consulting-style-bold",
         "--slide-type", "cover"],
        capture_output=True, text=True,
    )
    check("CLI --slide-type cover exit 0", res.returncode == 0,
          detail=f"stderr: {res.stderr}")
    p = _P(str(master_path))
    check("CLI --slide-type cover -> Cover layout exists",
          any(l.name == "Cover" for l in p.slide_masters[0].slide_layouts))

    # --all (only injects cover for now since that's the only spec)
    master_all = Path(td) / "master_all.pptx"
    mb.build_master(LIB_PATH, master_all)
    res2 = subprocess.run(
        ["python3", INJECTOR_CLI,
         "--master", str(master_all),
         "--library", "consulting-style-bold",
         "--all"],
        capture_output=True, text=True,
    )
    check("CLI --all exit 0",       res2.returncode == 0,
          detail=f"stderr: {res2.stderr}")

    # Missing master -> exit 2
    res3 = subprocess.run(
        ["python3", INJECTOR_CLI,
         "--master", "/tmp/does_not_exist_zzz.pptx",
         "--library", "consulting-style-bold",
         "--slide-type", "cover"],
        capture_output=True, text=True,
    )
    check("CLI missing master -> exit 2",  res3.returncode == 2)


# =========================================================================
# Phase 4 sign-off — Python proxy for the desktop PowerPoint smoke test
# (full GUI smoke — open in PowerPoint, click "New Slide → Cover" — is
# desktop-only and tracked in specs/pptx-renderer.md follow-ups).
# =========================================================================
print("\nPhase 4 sign-off:")
with tempfile.TemporaryDirectory() as td:
    master_path = Path(td) / "master.pptx"
    mb.build_master(LIB_PATH, master_path)
    inj.inject_layout(master_path, spec, "consulting-style-bold")

    p1 = _P(str(master_path))
    layouts1 = list(p1.slide_masters[0].slide_layouts)
    check("phase 4 sign-off: 2 layouts after inject",  len(layouts1) == 2,
          detail=f"got {len(layouts1)}: {[l.name for l in layouts1]}")
    cover1 = next((l for l in layouts1 if l.name == "Cover"), None)
    check("phase 4 sign-off: Cover layout present",     cover1 is not None)
    if cover1:
        ann1 = inj.ox.parse_layout_annotation(cover1.element)
        check("phase 4 sign-off: pres:layout annotation present",  ann1 is not None)
        check("phase 4 sign-off: annotation slide_type=cover",
              ann1.get("slide_type") == "cover" if ann1 else False)
        # Count <p:ph> elements; both is_placeholder=True text-frames and
        # image-kind shapes (which always emit a pic placeholder) contribute.
        ph_count = sum(
            1 for sp in cover1.element.findall(
                f"{{{inj.ox.NS_P}}}cSld/{{{inj.ox.NS_P}}}spTree/{{{inj.ox.NS_P}}}sp"
            )
            if sp.find(
                f"{{{inj.ox.NS_P}}}nvSpPr/{{{inj.ox.NS_P}}}nvPr/{{{inj.ox.NS_P}}}ph"
            ) is not None
        )
        spec_ph_count = sum(
            1 for s in spec["shapes"]
            if s.get("is_placeholder") or s.get("kind") == "image"
        )
        check("phase 4 sign-off: placeholder count matches spec",
              ph_count == spec_ph_count,
              detail=f"layout has {ph_count}, spec marks {spec_ph_count}")

    # Idempotent re-inject -> still 2 layouts.
    inj.inject_layout(master_path, spec, "consulting-style-bold")
    p2 = _P(str(master_path))
    check("phase 4 sign-off: idempotent re-inject (still 2 layouts)",
          len(p2.slide_masters[0].slide_layouts) == 2)


# =========================================================================
# Phase 10 — BYO mode resolver (additive)
# =========================================================================
print("\nPhase 10 — _resolve_token_byo_mode:")
# Case 1: mapping resolves manifest tokens to host slots
mapping = [
    {"token": "ink",     "kind": "color", "best_match": "tx2"},        # remap ink to tx2
    {"token": "accent",  "kind": "color", "best_match": "accent4"},     # remap accent to accent4
    {"token": "warm",    "kind": "color", "best_match": "#FFAA00"},     # literal hex
    {"token": "heading", "kind": "font",  "best_match": "+mn-lt"},      # swap heading slot
    {"token": "body",    "kind": "font",  "best_match": "+mn-lt"},
]
byo = inj._resolve_token_byo_mode(MANIFEST, mapping)
check("byo ink -> scheme tx2",          byo.color("ink") == ("scheme", "tx2"))
check("byo accent -> scheme accent4",   byo.color("accent") == ("scheme", "accent4"))
check("byo warm -> srgb FFAA00",        byo.color("warm") == ("srgb", "FFAA00"))
check("byo heading -> +mn-lt",          byo.font("heading") == ("scheme", "+mn-lt"))
check("byo body -> +mn-lt",             byo.font("body") == ("scheme", "+mn-lt"))
# Token not in mapping -> falls back to default-mode resolution
check("byo unmapped falls back to default",
      byo.color("ink-muted") == ("scheme", "tx2"))
# __call__ delegates to color
check("byo __call__ delegates",         byo("ink") == ("scheme", "tx2"))

# Case 2: empty mapping -> behaves identically to default mode
empty_byo = inj._resolve_token_byo_mode(MANIFEST, [])
default_resolver = inj._resolve_token_default_mode(MANIFEST)
check("byo empty mapping == default for ink",
      empty_byo.color("ink") == default_resolver.color("ink"))
check("byo empty mapping == default for accent",
      empty_byo.color("accent") == default_resolver.color("accent"))
check("byo empty mapping == default for heading font",
      empty_byo.font("heading") == default_resolver.font("heading"))

# Case 3: None mapping -> no rows
none_byo = inj._resolve_token_byo_mode(MANIFEST, None)
check("byo None mapping treated as empty",
      none_byo.color("ink") == default_resolver.color("ink"))

# Case 4: mapping with bogus best_match value -> falls through to default
bad_mapping = [
    {"token": "ink", "kind": "color", "best_match": "not-a-slot"},
]
bad_byo = inj._resolve_token_byo_mode(MANIFEST, bad_mapping)
check("byo bogus best_match falls back to default",
      bad_byo.color("ink") == default_resolver.color("ink"))


# =========================================================================
# inject_layout BYO-mode pass-through
# =========================================================================
print("\nPhase 10 — inject_layout(resolver=byo):")
with tempfile.TemporaryDirectory() as td:
    master_path = Path(td) / "master.pptx"
    mb.build_master(LIB_PATH, master_path)
    # Build a BYO resolver that remaps `ink` to a literal hex.
    # Map a token the cover spec actually uses (warm — on the meta labels).
    custom_mapping = [
        {"token": "warm", "kind": "color", "best_match": "#DEADBE"},
    ]
    custom_resolver = inj._resolve_token_byo_mode(MANIFEST, custom_mapping)

    # inject_layout still backwards-compatible (no resolver= -> default)
    inj.inject_layout(master_path, spec, "consulting-style-bold")
    prs_default = _P(str(master_path))
    layouts_default = prs_default.slide_masters[0].slide_layouts
    check("inject_layout no-resolver still works",
          len(layouts_default) == 2)

    # Re-inject with custom resolver -> XML now contains the literal hex
    # instead of a scheme reference for warm-coloured runs.
    inj.inject_layout(master_path, spec, "consulting-style-bold",
                      resolver=custom_resolver)
    prs_byo = _P(str(master_path))
    layouts_byo = prs_byo.slide_masters[0].slide_layouts
    cover = next(l for l in layouts_byo if l.name == "Cover")
    cover_xml = cover.element  # element tree
    from lxml import etree as _etree
    cover_blob = _etree.tostring(cover_xml)
    check("inject_layout(resolver=byo) writes literal hex",
          b"DEADBE" in cover_blob.upper())

    # Re-inject with default resolver -> literal hex gone, scheme refs back.
    inj.inject_layout(master_path, spec, "consulting-style-bold")
    prs_back = _P(str(master_path))
    cover_back = next(
        l for l in prs_back.slide_masters[0].slide_layouts if l.name == "Cover"
    )
    back_blob = _etree.tostring(cover_back.element)
    check("default-mode re-inject removes literal hex",
          b"DEADBE" not in back_blob.upper())


print(f"\n{PASS} passed, {FAIL} failed")
for f in FAILURES:
    print(f"  - {f}")
sys.exit(1 if FAIL else 0)
