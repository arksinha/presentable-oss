"""Plain-Python test harness for pptx_populator.

Run: python3 .claude/skills/test_pptx_populator.py
Exits 0 on all-pass, 1 on any failure.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pptx_populator as pop  # noqa: E402
import pptx_injector as inj  # noqa: E402
import pptx_master_builder as mb  # noqa: E402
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


REPO_ROOT = Path(__file__).resolve().parents[2]
LIB_PATH = REPO_ROOT / "templates" / "consulting-style-bold"


# A synthetic intent spec with placeholder text-frames + an object-list +
# an image + a table. Used across tasks 5.2, 5.3, 5.4, 5.5, 5.8 so we can
# exercise the populator before Phase 7 fills in the rest of the slide
# types' specs.
def _synthetic_spec() -> dict:
    return {
        "page_size_px": {"w": 1920, "h": 1080},
        "library":      "consulting-style-bold",
        "slide_type":   "synthetic-multi",
        "shapes": [
            {
                "id": "headline",
                "kind": "text-frame",
                "is_placeholder": True,
                "ph_type": "body",
                "binding": "fields.headline",
                "rect_px": {"x": 120, "y": 120, "w": 1680, "h": 80},
                "text": {
                    "value": "{{fields.headline}}",
                    "color_token":       "ink",
                    "font_family_token": "heading",
                    "size_pt":           36.0,
                    "weight":            500,
                },
            },
            {
                "id": "label",
                "kind": "text-frame",
                "is_placeholder": True,
                "ph_type": "body",
                "binding": "page.section_name",
                "rect_px": {"x": 120, "y": 60, "w": 600, "h": 24},
                "text": {
                    "value": "{{page.section_name}}",
                    "color_token":       "ink-muted",
                    "font_family_token": "metadata",
                    "size_pt":           9.75,
                    "weight":            500,
                    "transform":         "uppercase",
                },
            },
            {
                "id": "tiles",
                "kind": "object-list",
                "binding": "fields.tiles",
                "rect_px": {"x": 120, "y": 240, "w": 1680, "h": 320},
                "layout": {"cols": 3, "gap_px": 24, "max_items": 6},
            },
            {
                "id": "hero",
                "kind": "image",
                "binding": "fields.hero",
                "rect_px": {"x": 120, "y": 600, "w": 800, "h": 400},
            },
            {
                "id": "facts",
                "kind": "text-frame",
                "is_placeholder": True,
                "ph_type": "body",
                "binding": "fields.facts",
                "rect_px": {"x": 950, "y": 600, "w": 850, "h": 400},
                "text": {
                    "value": "{{fields.facts}}",
                    "color_token":       "ink",
                    "font_family_token": "body",
                    "size_pt":           14.0,
                },
            },
        ],
    }


# Inject_layout reads `templates/{lib}/pptx-specs/{slide_type}.json` and
# the friendly-name map. We work around the friendly-name map by reusing
# slide_type "cover" — since the cover spec has no placeholders, we
# write the synthetic spec into a temp library, but reuse consulting-
# serious's manifest for the resolver. Simpler: monkey-patch _load_spec.
def _inject_synthetic(master_path: Path, library: str = "consulting-style-bold") -> dict:
    """Inject the synthetic spec into the master under slide_type 'cover'
    so it has a friendly-name registered. Returns the spec used."""
    spec = _synthetic_spec()
    spec["slide_type"] = "cover"  # piggyback the friendly name
    # Patch _load_spec to return the synthetic spec for slide_type cover.
    orig_load = inj._load_spec
    def fake_load(_lib: str, _st: str) -> dict:
        if _st == "cover":
            return spec
        return orig_load(_lib, _st)
    inj._load_spec = fake_load  # type: ignore[assignment]
    try:
        inj.inject_layout(master_path, spec, library)
    finally:
        inj._load_spec = orig_load  # type: ignore[assignment]
    return spec


# =========================================================================
# Task 5.1 — _find_layout_by_slide_type
# =========================================================================
print("Task 5.1 — _find_layout_by_slide_type:")
from pptx import Presentation as _P  # noqa: E402

with tempfile.TemporaryDirectory() as td:
    master_path = Path(td) / "master.pptx"
    mb.build_master(LIB_PATH, master_path)

    prs0 = _P(str(master_path))
    layout0 = pop._find_layout_by_slide_type(prs0, "cover")
    check("returns None when slide_type not injected", layout0 is None)

    cover_spec = inj._load_spec("consulting-style-bold", "cover")
    inj.inject_layout(master_path, cover_spec, "consulting-style-bold")

    prs1 = _P(str(master_path))
    layout1 = pop._find_layout_by_slide_type(prs1, "cover")
    check("returns layout for injected slide_type",   layout1 is not None)
    check("returned layout has the friendly name",
          layout1 is not None and layout1.name == "Cover")

    layout_unknown = pop._find_layout_by_slide_type(prs1, "no-such-type")
    check("None for unknown slide_type",              layout_unknown is None)

    # Annotation reverse-lookup: the located layout's annotation matches.
    if layout1:
        ann = ox.parse_layout_annotation(layout1.element)
        check("located layout's annotation has matching slide_type",
              ann is not None and ann.get("slide_type") == "cover")


# =========================================================================
# Task 5.2 — populate_text_placeholder
# =========================================================================
print("\nTask 5.2 — populate_text_placeholder:")
with tempfile.TemporaryDirectory() as td:
    master_path = Path(td) / "master.pptx"
    mb.build_master(LIB_PATH, master_path)
    spec = _inject_synthetic(master_path)

    prs = _P(str(master_path))
    layout = pop._find_layout_by_slide_type(prs, "cover")
    check("synthetic layout located", layout is not None)

    # Walk the layout's spTree and find the headline + label placeholders
    # via their bind annotations.
    spTree = layout.element.find(f"{{{ox.NS_P}}}cSld/{{{ox.NS_P}}}spTree")
    sps = list(spTree.findall(f"{{{ox.NS_P}}}sp"))

    headline_sp = None
    label_sp = None
    for sp in sps:
        ann = pop._parse_bind_annotation(sp)
        if not ann:
            continue
        if ann.get("path") == "fields.headline":
            headline_sp = sp
        elif ann.get("path") == "page.section_name":
            label_sp = sp
    check("headline placeholder found", headline_sp is not None)
    check("label placeholder found",    label_sp is not None)

    if headline_sp is not None:
        ann = pop._parse_bind_annotation(headline_sp)
        check("headline bind has path",        ann.get("path") == "fields.headline")
        # bind annotation stores the *emitted* (scaled) size_pt so callers
        # see what's actually on the layout: 36 × (1/1.5) = 24.0.
        check("headline bind has size_pt (scaled)",
              ann.get("size_pt") == 24.0)
        check("headline bind has no transform",ann.get("transform") is None)

    if label_sp is not None:
        ann = pop._parse_bind_annotation(label_sp)
        check("label bind transform=uppercase",
              ann.get("transform") == "uppercase")

    # Substitute headline. Verify the <a:t> text changed.
    if headline_sp is not None:
        pop.populate_text_placeholder(None, headline_sp, "Hello World")
        a_t = headline_sp.find(
            f"{{{ox.NS_P}}}txBody/{{{ox.NS_A}}}p/{{{ox.NS_A}}}r/{{{ox.NS_A}}}t"
        )
        check("headline text substituted", a_t is not None and a_t.text == "Hello World")

        # rPr preserved (size, color, font ref).
        rPr = headline_sp.find(
            f"{{{ox.NS_P}}}txBody/{{{ox.NS_A}}}p/{{{ox.NS_A}}}r/{{{ox.NS_A}}}rPr"
        )
        check("headline rPr preserved",       rPr is not None)
        # 36pt × PPT_SIZE_SCALE (1/1.5) = 24pt → sz="2400". The injector
        # applies the scale at emit time to compensate for OOXML rendering
        # wider than CSS at the same size_pt.
        check("headline size scaled (2400)", rPr is not None and rPr.get("sz") == "2400")
        latin = rPr.find(f"{{{ox.NS_A}}}latin") if rPr is not None else None
        check("headline latin font preserved", latin is not None and latin.get("typeface") == "+mj-lt")

    # Substitute label with transform=uppercase. Verify text is upper-cased.
    if label_sp is not None:
        pop.populate_text_placeholder(None, label_sp, "Where to play",
                                      transform="uppercase")
        a_t = label_sp.find(
            f"{{{ox.NS_P}}}txBody/{{{ox.NS_A}}}p/{{{ox.NS_A}}}r/{{{ox.NS_A}}}t"
        )
        check("label text upper-cased", a_t is not None and a_t.text == "WHERE TO PLAY")


# =========================================================================
# Task 5.3 — populate_object_list
# =========================================================================
print("\nTask 5.3 — populate_object_list:")
with tempfile.TemporaryDirectory() as td:
    master_path = Path(td) / "master.pptx"
    mb.build_master(LIB_PATH, master_path)
    spec = _inject_synthetic(master_path)

    prs = _P(str(master_path))
    layout = pop._find_layout_by_slide_type(prs, "cover")
    spTree = layout.element.find(f"{{{ox.NS_P}}}cSld/{{{ox.NS_P}}}spTree")
    sps = list(spTree.findall(f"{{{ox.NS_P}}}sp"))

    exemplar = None
    for sp in sps:
        ann = pop._parse_item_template_annotation(sp)
        if ann and ann.get("binding") == "fields.tiles":
            exemplar = sp
            break
    check("exemplar shape located",       exemplar is not None)

    if exemplar is not None:
        ann = pop._parse_item_template_annotation(exemplar)
        check("exemplar cols=3",          ann.get("cols") == 3)
        check("exemplar max_items=6",     ann.get("max_items") == 6)

        # 3 items at cols=3 -> single row.
        items = ["Alpha", "Bravo", "Charlie"]
        page = {"page_number": 7}
        pop.populate_object_list(None, exemplar, items, page=page)

        # Re-walk spTree; exemplar should be gone, 3 new shapes present.
        sps_after = list(spTree.findall(f"{{{ox.NS_P}}}sp"))
        # Find clones via their text (`<a:t>` matches the stringified item).
        clone_texts = []
        clone_xs = []
        for sp in sps_after:
            a_t = sp.find(
                f"{{{ox.NS_P}}}txBody/{{{ox.NS_A}}}p/{{{ox.NS_A}}}r/{{{ox.NS_A}}}t"
            )
            if a_t is not None and a_t.text in items:
                clone_texts.append(a_t.text)
                xfrm = sp.find(f"{{{ox.NS_P}}}spPr/{{{ox.NS_A}}}xfrm")
                clone_xs.append(int(xfrm.find(f"{{{ox.NS_A}}}off").get("x")))
        check("3 clones populated",            len(clone_texts) == 3)
        check("clones have item text",         set(clone_texts) == set(items))

        # Exemplar removed.
        exemplar_still_there = False
        for sp in sps_after:
            a_t = sp.find(
                f"{{{ox.NS_P}}}txBody/{{{ox.NS_A}}}p/{{{ox.NS_A}}}r/{{{ox.NS_A}}}t"
            )
            if a_t is not None and a_t.text and "[*]" in (a_t.text or ""):
                exemplar_still_there = True
                break
        check("exemplar removed",              not exemplar_still_there)

        # Layout: rect 1680px wide @ 6350 EMU/px, gap 24px = 152400 EMU.
        # cell_w = (1680*6350 - 2*152400) // 3 = (10668000-304800)/3 = 3454400.
        # x[0] = base_x = 120*6350 = 762000
        # x[1] = 762000 + 3454400 + 152400 = 4368800
        # x[2] = 762000 + 2*(3454400+152400) = 7975600
        expected_xs = [762000, 4368800, 7975600]
        sorted_xs = sorted(clone_xs)
        check("clone x-positions match grid",  sorted_xs == expected_xs,
              detail=f"expected {expected_xs}, got {sorted_xs}")


print("\nTask 5.3 — overflow:")
with tempfile.TemporaryDirectory() as td:
    master_path = Path(td) / "master.pptx"
    mb.build_master(LIB_PATH, master_path)
    _inject_synthetic(master_path)
    prs = _P(str(master_path))
    layout = pop._find_layout_by_slide_type(prs, "cover")
    spTree = layout.element.find(f"{{{ox.NS_P}}}cSld/{{{ox.NS_P}}}spTree")
    exemplar = None
    for sp in list(spTree.findall(f"{{{ox.NS_P}}}sp")):
        if pop._parse_item_template_annotation(sp):
            exemplar = sp
            break
    overflow_items = ["a", "b", "c", "d", "e", "f", "g"]  # 7 > max 6
    raised = False
    try:
        pop.populate_object_list(None, exemplar, overflow_items,
                                 page={"page_number": 9})
    except pop.ObjectListOverflow:
        raised = True
    check("ObjectListOverflow on >max_items", raised)


# =========================================================================
# Task 5.3b — per-child binding substitution (object-list with sub_fields)
# =========================================================================
# When the item_template has >=1 entry with a relative `binding` (e.g. "label",
# "heading", "body"), the injector emits a per-child placeholder shape per
# entry — each carries `<pres:bind path="<binding_base>[].<subkey>">`. The
# populator's populate_object_list must resolve each subkey against the item
# dict and substitute into THAT specific child shape, not collapse to a
# single _stringify_item string.
print("\nTask 5.3b — per-child binding substitution:")


def _synthetic_per_child_spec() -> dict:
    """A synthetic spec with an object-list whose item_template carries 3
    sub-shapes, each with a relative `binding` (label / heading / body)."""
    return {
        "page_size_px": {"w": 1920, "h": 1080},
        "library":      "consulting-style-bold",
        "slide_type":   "cover",  # piggyback the friendly name
        "shapes": [
            {
                "id": "headline",
                "kind": "text-frame",
                "is_placeholder": True,
                "ph_type": "body",
                "binding": "fields.headline",
                "rect_px": {"x": 120, "y": 120, "w": 1680, "h": 80},
                "text": {
                    "value":             "{{fields.headline}}",
                    "color_token":       "ink",
                    "font_family_token": "heading",
                    "size_pt":           36.0,
                },
            },
            {
                "id": "tiles",
                "kind": "object-list",
                "binding": "fields.tiles",
                "rect_px": {"x": 120, "y": 240, "w": 1680, "h": 320},
                "layout": {"cols": 3, "gap_px": 24, "max_items": 6},
                "item_template": [
                    {
                        "id": "tile-label",
                        "kind": "text-frame",
                        "binding": "label",
                        "rect_px": {"x": 0, "y": 0, "w": 533, "h": 24},
                        "text": {
                            "value":             "{{label}}",
                            "color_token":       "accent",
                            "font_family_token": "metadata",
                            "size_pt":           9.0,
                            "weight":            600,
                            "transform":         "uppercase",
                        },
                    },
                    {
                        "id": "tile-heading",
                        "kind": "text-frame",
                        "binding": "heading",
                        "rect_px": {"x": 0, "y": 30, "w": 533, "h": 60},
                        "text": {
                            "value":             "{{heading}}",
                            "color_token":       "ink",
                            "font_family_token": "heading",
                            "size_pt":           18.0,
                        },
                    },
                    {
                        "id": "tile-body",
                        "kind": "text-frame",
                        "binding": "body",
                        "rect_px": {"x": 0, "y": 96, "w": 533, "h": 200},
                        "text": {
                            "value":             "{{body}}",
                            "color_token":       "ink-muted",
                            "font_family_token": "body",
                            "size_pt":           12.0,
                        },
                    },
                ],
            },
        ],
    }


with tempfile.TemporaryDirectory() as td:
    master_path = Path(td) / "master.pptx"
    mb.build_master(LIB_PATH, master_path)

    spec = _synthetic_per_child_spec()
    orig_load = inj._load_spec
    def _fake_load(_lib, _st):
        if _st == "cover":
            return spec
        return orig_load(_lib, _st)
    inj._load_spec = _fake_load  # type: ignore[assignment]
    try:
        inj.inject_layout(master_path, spec, "consulting-style-bold")
    finally:
        inj._load_spec = orig_load  # type: ignore[assignment]

    prs = _P(str(master_path))
    layout = pop._find_layout_by_slide_type(prs, "cover")
    spTree = layout.element.find(f"{{{ox.NS_P}}}cSld/{{{ox.NS_P}}}spTree")
    sps = list(spTree.findall(f"{{{ox.NS_P}}}sp"))

    # Locate the exemplar (carries pres:item-template) and the 3 per-child
    # template shapes (carry pres:bind with path "fields.tiles[].<subkey>").
    exemplar = None
    per_child_shapes_by_subkey: dict[str, object] = {}
    for sp in sps:
        if pop._parse_item_template_annotation(sp):
            exemplar = sp
            continue
        ann = pop._parse_bind_annotation(sp)
        if ann and ann.get("path", "").startswith("fields.tiles[]."):
            subkey = ann["path"].split("[].", 1)[1]
            per_child_shapes_by_subkey[subkey] = sp

    check("per-child: exemplar exists",        exemplar is not None)
    check("per-child: 3 sibling sub-shapes emitted",
          len(per_child_shapes_by_subkey) == 3,
          detail=f"got {sorted(per_child_shapes_by_subkey)}")
    check("per-child: label sub-shape present", "label" in per_child_shapes_by_subkey)
    check("per-child: heading sub-shape present", "heading" in per_child_shapes_by_subkey)
    check("per-child: body sub-shape present", "body" in per_child_shapes_by_subkey)

    if exemplar is not None and len(per_child_shapes_by_subkey) == 3:
        items = [
            {"label": "STREAM 01", "heading": "Reset",   "body": "Stop the bleed."},
            {"label": "STREAM 02", "heading": "Land",    "body": "Anchor accounts."},
            {"label": "STREAM 03", "heading": "Defend",  "body": "Renew the base."},
        ]
        page = {"page_number": 7}
        pop.populate_object_list(None, exemplar, items, page=page)

        sps_after = list(spTree.findall(f"{{{ox.NS_P}}}sp"))
        # Collect texts on per-child clones, indexed by subkey.
        # A per-child clone is identified by its bind-annotation path.
        clone_texts_by_subkey: dict[str, list[str]] = {
            "label":   [],
            "heading": [],
            "body":    [],
        }
        for sp in sps_after:
            ann = pop._parse_bind_annotation(sp)
            if not ann:
                continue
            path = ann.get("path", "")
            if not path.startswith("fields.tiles[]."):
                continue
            subkey = path.split("[].", 1)[1]
            a_t = sp.find(
                f"{{{ox.NS_P}}}txBody/{{{ox.NS_A}}}p/{{{ox.NS_A}}}r/{{{ox.NS_A}}}t"
            )
            if a_t is not None and a_t.text:
                clone_texts_by_subkey.setdefault(subkey, []).append(a_t.text)

        # 3 items × 3 sub-shapes = 9 cloned per-child shapes total. Each
        # subkey should appear 3 times with the right per-item value.
        check("per-child: 3 label clones",
              len(clone_texts_by_subkey["label"]) == 3,
              detail=f"got {clone_texts_by_subkey['label']!r}")
        check("per-child: 3 heading clones",
              len(clone_texts_by_subkey["heading"]) == 3,
              detail=f"got {clone_texts_by_subkey['heading']!r}")
        check("per-child: 3 body clones",
              len(clone_texts_by_subkey["body"]) == 3,
              detail=f"got {clone_texts_by_subkey['body']!r}")
        # Each clone holds the *correct* item field — not _stringify_item collapse.
        check("per-child: label clones have item labels",
              set(clone_texts_by_subkey["label"]) ==
              {"STREAM 01", "STREAM 02", "STREAM 03"},
              detail=f"got {clone_texts_by_subkey['label']!r}")
        check("per-child: heading clones have item headings",
              set(clone_texts_by_subkey["heading"]) ==
              {"Reset", "Land", "Defend"},
              detail=f"got {clone_texts_by_subkey['heading']!r}")
        check("per-child: body clones have item bodies",
              set(clone_texts_by_subkey["body"]) ==
              {"Stop the bleed.", "Anchor accounts.", "Renew the base."},
              detail=f"got {clone_texts_by_subkey['body']!r}")
        # No clone collapses to a "key=value, key=..." stringify form.
        all_clone_texts = (
            clone_texts_by_subkey["label"]
            + clone_texts_by_subkey["heading"]
            + clone_texts_by_subkey["body"]
        )
        check("per-child: no _stringify_item collapse leaked through",
              all("=" not in t or ", " not in t for t in all_clone_texts))


# =========================================================================
# Task 5.4 — populate_image
# =========================================================================
print("\nTask 5.4 — populate_image:")
WISSEN_LOGO = REPO_ROOT / "templates" / "consulting-style-bold" / "assets" / "logos" / "primary.png"
check("test asset exists",            WISSEN_LOGO.exists())

with tempfile.TemporaryDirectory() as td:
    master_path = Path(td) / "master.pptx"
    mb.build_master(LIB_PATH, master_path)
    _inject_synthetic(master_path)

    prs = _P(str(master_path))
    layout = pop._find_layout_by_slide_type(prs, "cover")

    # Build idx-keyed bind map from the layout (slide-instance placeholders
    # don't carry our extLst annotations — python-pptx rebuilds them).
    bindings = pop._layout_bindings_by_idx(layout.element)
    check("layout bindings discovered", len(bindings) > 0)

    # python-pptx slide-instance creation. We test populate_image
    # against a real slide because it needs SlidePart.get_or_add_image_part.
    slide = prs.slides.add_slide(layout)
    spTree = slide.element.find(f"{{{ox.NS_P}}}cSld/{{{ox.NS_P}}}spTree")
    sps = list(spTree.findall(f"{{{ox.NS_P}}}sp"))

    image_ph = None
    for sp in sps:
        idx = pop._placeholder_idx(sp)
        if idx is None:
            continue
        entry = bindings.get(idx)
        if entry and entry.get("bind", {}).get("path") == "fields.hero":
            image_ph = sp
            break
    check("image placeholder on slide", image_ph is not None)

    if image_ph is not None:
        cache: dict = {}
        # Use absolute path (not under consulting-style-bold/assets).
        idx = pop._placeholder_idx(image_ph)
        layout_rect = bindings[idx].get("rect_emu") if idx is not None else None
        pop.populate_image(slide, image_ph, str(WISSEN_LOGO),
                           library="consulting-style-bold", image_cache=cache,
                           fallback_rect_emu=layout_rect)

        # Verify a <p:pic> was inserted, the placeholder removed.
        pics = list(spTree.findall(f"{{{ox.NS_P}}}pic"))
        check("at least one <p:pic> in spTree", len(pics) >= 1)

        # Verify rId resolves to an image part.
        rels = slide.part.rels
        rt_image = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"
        image_rels = [r for r in rels.values() if r.reltype == rt_image]
        check("slide has image relationship", len(image_rels) >= 1)

        # Verify cache populated.
        check("cache key present",        str(WISSEN_LOGO.resolve()) in cache)

        # Calling again (same path) does not duplicate via cache.
        sp2 = None
        for sp in list(spTree.findall(f"{{{ox.NS_P}}}sp")):
            if pop._parse_bind_annotation(sp) and \
               pop._parse_bind_annotation(sp).get("path") == "fields.headline":
                sp2 = sp
                break

    # Missing asset path -> MissingAssetError.
    raised = False
    try:
        pop._resolve_image_path("/no/such/file.png", "consulting-style-bold")
    except pop.MissingAssetError:
        raised = True
    check("MissingAssetError on missing path", raised)

    # Typed-field dict form supported.
    typed_path = pop._resolve_image_path(
        {"type": "image", "path": str(WISSEN_LOGO)},
        "consulting-style-bold",
    )
    check("typed dict resolves",        typed_path == WISSEN_LOGO)

    # _compute_src_rect: matched aspect -> empty.
    sr = pop._compute_src_rect(800, 400, 800, 400)
    check("matched aspect: no crop",    sr == {})
    # Image wider than placeholder -> l/r crop.
    sr2 = pop._compute_src_rect(2000, 1000, 800, 800)  # img 2:1, ph 1:1
    check("wider image: l/r crop",      sr2.get("l", 0) > 0 and sr2.get("t", 1) == 0)
    # Image taller than placeholder -> t/b crop.
    sr3 = pop._compute_src_rect(1000, 2000, 800, 800)  # img 1:2, ph 1:1
    check("taller image: t/b crop",     sr3.get("t", 0) > 0 and sr3.get("l", 1) == 0)


# =========================================================================
# Task 5.5 — populate_table
# =========================================================================
print("\nTask 5.5 — populate_table:")
with tempfile.TemporaryDirectory() as td:
    master_path = Path(td) / "master.pptx"
    mb.build_master(LIB_PATH, master_path)
    _inject_synthetic(master_path)
    prs = _P(str(master_path))
    layout = pop._find_layout_by_slide_type(prs, "cover")
    bindings = pop._layout_bindings_by_idx(layout.element)

    slide = prs.slides.add_slide(layout)
    spTree = slide.element.find(f"{{{ox.NS_P}}}cSld/{{{ox.NS_P}}}spTree")

    # Reuse the "facts" placeholder as a stand-in for a table-bound shape.
    target = None
    for sp in spTree.findall(f"{{{ox.NS_P}}}sp"):
        idx = pop._placeholder_idx(sp)
        if idx and bindings.get(idx, {}).get("bind", {}).get("path") == "fields.facts":
            target = sp
            break
    check("table target placeholder found", target is not None)

    if target is not None:
        idx = pop._placeholder_idx(target)
        layout_rect = bindings[idx].get("rect_emu")
        table_value = {
            "type": "table",
            "headers": ["Metric", "FY24", "FY25"],
            "rows": [
                ["NDR (mid-market)", "118%", "127%"],
                ["NDR (enterprise)", "112%", "108%"],
            ],
        }
        pop.populate_table(slide, target, table_value,
                           fallback_rect_emu=layout_rect)

        # Verify a graphicFrame with a table is now in spTree.
        gframes = list(spTree.findall(f"{{{ox.NS_P}}}graphicFrame"))
        check("graphicFrame inserted",       len(gframes) >= 1)

        if gframes:
            tbl = gframes[0].find(
                f"{{{ox.NS_A}}}graphic/{{{ox.NS_A}}}graphicData/{{{ox.NS_A}}}tbl"
            )
            check("a:tbl present",            tbl is not None)
            tr = tbl.findall(f"{{{ox.NS_A}}}tr") if tbl is not None else []
            check("3 rows (header + 2 data)", len(tr) == 3)
            grid_cols = tbl.find(f"{{{ox.NS_A}}}tblGrid").findall(f"{{{ox.NS_A}}}gridCol") if tbl is not None else []
            check("3 grid columns",           len(grid_cols) == 3)

            # Header bold, body not.
            header_rPr = tr[0].find(
                f"{{{ox.NS_A}}}tc/{{{ox.NS_A}}}txBody/{{{ox.NS_A}}}p/{{{ox.NS_A}}}r/{{{ox.NS_A}}}rPr"
            ) if tr else None
            body_rPr = tr[1].find(
                f"{{{ox.NS_A}}}tc/{{{ox.NS_A}}}txBody/{{{ox.NS_A}}}p/{{{ox.NS_A}}}r/{{{ox.NS_A}}}rPr"
            ) if len(tr) > 1 else None
            check("header bold",              header_rPr is not None and header_rPr.get("b") == "1")
            check("body not bold",            body_rPr is not None and body_rPr.get("b") is None)


# =========================================================================
# Task 5.6 — populate_speaker_notes
# =========================================================================
print("\nTask 5.6 — populate_speaker_notes:")
with tempfile.TemporaryDirectory() as td:
    master_path = Path(td) / "master.pptx"
    mb.build_master(LIB_PATH, master_path)
    _inject_synthetic(master_path)
    prs = _P(str(master_path))
    layout = pop._find_layout_by_slide_type(prs, "cover")
    slide = prs.slides.add_slide(layout)

    # Empty speaker_notes -> no-op (no notes slide created).
    pop.populate_speaker_notes(slide, {"page_number": 1})
    check("empty notes -> has_notes_slide false",  slide.has_notes_slide is False)

    pop.populate_speaker_notes(slide, {"page_number": 1,
                                       "speaker_notes": "Walk through the title."})
    check("notes slide created when set",          slide.has_notes_slide is True)
    check("notes text matches",
          slide.notes_slide.notes_text_frame.text.strip().endswith("title."))

    # Missing key -> no-op.
    slide2 = prs.slides.add_slide(layout)
    pop.populate_speaker_notes(slide2, {})
    check("missing key -> no-op",                   slide2.has_notes_slide is False)


# =========================================================================
# Task 5.7 — populate_footer
# =========================================================================
print("\nTask 5.7 — populate_footer:")
with tempfile.TemporaryDirectory() as td:
    master_path = Path(td) / "master.pptx"
    mb.build_master(LIB_PATH, master_path)
    _inject_synthetic(master_path)
    prs = _P(str(master_path))
    layout = pop._find_layout_by_slide_type(prs, "cover")
    slide = prs.slides.add_slide(layout)

    meta = {"confidentiality": "Strictly Private & Confidential",
            "deck_date": "2026-04-30",
            "client_name": "Halcyon"}
    page = {"page_number": 5}

    pop.populate_footer(slide, meta, page, library="consulting-style-bold",
                        page_total=14)

    # Inspect placeholders by idx. ftr=15 (firm tagline), sldNum=16
    # ("NN / NN"), dt=17 (confidentiality). The library's manifest.footer.left
    # is "Decks built for decisions".
    plc = slide.placeholders
    ftr_text = sld_num_text = dt_text = None
    try: ftr_text = plc[15].text_frame.text
    except KeyError: pass
    try: sld_num_text = plc[16].text_frame.text
    except KeyError: pass
    try: dt_text = plc[17].text_frame.text
    except KeyError: pass

    check("footer placeholder = tagline",
          ftr_text and "Decks built" in ftr_text,
          detail=f"got {ftr_text!r}")
    check("page-number placeholder formatted NN / NN",
          sld_num_text == "05 / 14",
          detail=f"got {sld_num_text!r}")
    check("dt placeholder = confidentiality",
          dt_text and "Strictly" in dt_text,
          detail=f"got {dt_text!r}")


# =========================================================================
# Task 5.8 — populate_deck (orchestration)
# =========================================================================
print("\nTask 5.8 — populate_deck:")

# 5.8a — Synthetic spec, single page with all field types.
with tempfile.TemporaryDirectory() as td:
    master_path = Path(td) / "master.pptx"
    out_path = Path(td) / "deck.pptx"
    mb.build_master(LIB_PATH, master_path)
    _inject_synthetic(master_path)

    content = {
        "library":  "consulting-style-bold",
        "meta": {
            "client_name":     "Halcyon",
            "deck_date":       "2026-04-30",
            "confidentiality": "Strictly Private & Confidential",
        },
        "pages": [
            {
                "page_number":  1,
                "slide_type":   "cover",
                "slug":         "cover",
                "section_name": "Where to play",
                "fields": {
                    "headline": "From $180M to $500M",
                    "tiles":    ["Alpha", "Bravo", "Charlie"],
                    "hero":     str(WISSEN_LOGO),
                    "facts": {
                        "type":    "table",
                        "headers": ["Metric", "FY24", "FY25"],
                        "rows":    [["NDR (mid)", "118%", "127%"]],
                    },
                },
                "evidence": [],
                "speaker_notes": "Walk through the title.",
            }
        ],
    }
    result = pop.populate_deck(master_path, content, "consulting-style-bold", out_path)
    check("populate_deck succeeded",       isinstance(result, dict))
    check("pages_populated == 1",          result["pages_populated"] == 1)
    check("output file exists",            out_path.exists())

    prs = _P(str(out_path))
    check("1 slide in output",             len(prs.slides) == 1)
    slide = prs.slides[0]
    spTree = slide.element.find(f"{{{ox.NS_P}}}cSld/{{{ox.NS_P}}}spTree")
    pics = spTree.findall(f"{{{ox.NS_P}}}pic")
    check("at least 1 <p:pic> from image",  len(pics) >= 1)
    gframes = spTree.findall(f"{{{ox.NS_P}}}graphicFrame")
    check("at least 1 graphicFrame (table)",len(gframes) >= 1)

    # Headline text was substituted.
    found_headline = False
    for sp in spTree.findall(f"{{{ox.NS_P}}}sp"):
        for a_t in sp.findall(
            f"{{{ox.NS_P}}}txBody/{{{ox.NS_A}}}p/{{{ox.NS_A}}}r/{{{ox.NS_A}}}t"
        ):
            if a_t.text == "From $180M to $500M":
                found_headline = True
                break
    check("headline substituted",           found_headline)


# 5.8b — End-to-end smoke against the real cover from samples/content.json.
print("\nTask 5.8 (smoke) — real cover via samples/content.json:")
SAMPLES_CONTENT = LIB_PATH / "samples" / "content.json"
with tempfile.TemporaryDirectory() as td:
    master_path = Path(td) / "master.pptx"
    out_path = Path(td) / "deck.pptx"
    mb.build_master(LIB_PATH, master_path)
    cover_spec = inj._load_spec("consulting-style-bold", "cover")
    inj.inject_layout(master_path, cover_spec, "consulting-style-bold")

    content = json.loads(SAMPLES_CONTENT.read_text(encoding="utf-8"))
    # Trim to just the cover (page 1).
    content_cover = {
        "library": content["library"],
        "meta":    content["meta"],
        "pages":   [p for p in content["pages"] if p["slide_type"] == "cover"],
    }
    result = pop.populate_deck(master_path, content_cover,
                               "consulting-style-bold", out_path)
    check("smoke: populate_deck succeeded", isinstance(result, dict))
    check("smoke: pages_populated == 1",    result["pages_populated"] == 1)
    check("smoke: deck file present",       out_path.exists())

    prs = _P(str(out_path))
    check("smoke: 1 slide present",         len(prs.slides) == 1)
    slide = prs.slides[0]
    layout = slide.slide_layout
    ann = ox.parse_layout_annotation(layout.element)
    check("smoke: slide on cover layout",
          ann is not None and ann.get("slide_type") == "cover")

    # The cover suppresses the footer populator (per populate_deck), so the
    # slide-level spTree carries only its bound placeholders — title and
    # subtitle from content.json. Layout-static text (meta labels/values like
    # "April 30, 2026" and the confidentiality strip) lives on the layout,
    # not the slide.
    spTree = slide.element.find(f"{{{ox.NS_P}}}cSld/{{{ox.NS_P}}}spTree")
    all_text = " ".join(
        (a_t.text or "")
        for a_t in spTree.iter(f"{{{ox.NS_A}}}t")
    )
    check("smoke: title text in slide",   "From $180M" in all_text)
    check("smoke: subtitle text in slide", "go-to-market reset" in all_text)


# 5.8c — Missing layout halts.
print("\nTask 5.8 — missing-layout halt:")
with tempfile.TemporaryDirectory() as td:
    master_path = Path(td) / "master.pptx"
    out_path = Path(td) / "deck.pptx"
    mb.build_master(LIB_PATH, master_path)
    # No layout injected. populate_deck should raise.
    raised = False
    try:
        pop.populate_deck(
            master_path,
            {"library": "consulting-style-bold", "meta": {}, "pages": [
                {"page_number": 1, "slide_type": "cover", "slug": "x", "fields": {}, "evidence": []}
            ]},
            "consulting-style-bold", out_path,
        )
    except pop.LayoutMissingError:
        raised = True
    check("LayoutMissingError on missing layout", raised)


# =========================================================================
# Task 5.9 — heuristic text-fit warning
# =========================================================================
print("\nTask 5.9 — text-fit warning:")

# Direct unit test on _text_fit_warning.
short = pop._text_fit_warning("hi", {"size_pt": 36.0, "path": "fields.headline"},
                              page={"page_number": 1})
check("short text — no warning",      short is None)

long_big = pop._text_fit_warning("X" * 120,
                                 {"size_pt": 36.0, "path": "fields.headline"},
                                 page={"page_number": 7})
check("long + big font — warning",    long_big is not None)
check("warn mentions page",           long_big and "page 7" in long_big)
check("warn mentions field",          long_big and "fields.headline" in long_big)

# Through populate_deck: a too-long headline at 36pt collects a warning.
with tempfile.TemporaryDirectory() as td:
    master_path = Path(td) / "master.pptx"
    out_path = Path(td) / "deck.pptx"
    mb.build_master(LIB_PATH, master_path)
    _inject_synthetic(master_path)
    content = {
        "library": "consulting-style-bold",
        "meta":    {"client_name": "X", "deck_date": "2026-04-30",
                    "confidentiality": "Internal"},
        "pages":   [{
            "page_number": 9,
            "slide_type":  "cover",
            "slug":        "x",
            "fields": {
                "headline": "X" * 200,  # 200 chars at 36pt → warn
            },
            "evidence": [],
        }],
    }
    result = pop.populate_deck(master_path, content, "consulting-style-bold", out_path)
    check("warnings collected",       len(result["warnings"]) >= 1)
    check("warn formatted as WARN:",  any(w.startswith("WARN:") for w in result["warnings"]))
    # Critical: never halts.
    check("populate_deck did not raise", result["pages_populated"] == 1)


# =========================================================================
# Task 5.10 — CLI
# =========================================================================
print("\nTask 5.10 — CLI:")
import subprocess as _sub
POP_CLI = str(REPO_ROOT / ".claude" / "skills" / "pptx_populator.py")

with tempfile.TemporaryDirectory() as td:
    master_path = Path(td) / "master.pptx"
    out_path = Path(td) / "deck.pptx"
    content_path = Path(td) / "content.json"
    mb.build_master(LIB_PATH, master_path)
    cover_spec = inj._load_spec("consulting-style-bold", "cover")
    inj.inject_layout(master_path, cover_spec, "consulting-style-bold")

    samples = json.loads((LIB_PATH / "samples" / "content.json").read_text())
    cover_only = {
        "library": samples["library"],
        "meta":    samples["meta"],
        "pages":   [p for p in samples["pages"] if p["slide_type"] == "cover"],
    }
    content_path.write_text(json.dumps(cover_only), encoding="utf-8")

    res = _sub.run(
        ["python3", POP_CLI,
         "--master",  str(master_path),
         "--content", str(content_path),
         "--library", "consulting-style-bold",
         "--out",     str(out_path)],
        capture_output=True, text=True,
    )
    check("CLI exit 0",                res.returncode == 0,
          detail=f"stderr: {res.stderr}")
    check("CLI produced output deck",  out_path.exists())

    # Missing master -> exit 2.
    res2 = _sub.run(
        ["python3", POP_CLI,
         "--master", "/tmp/no-such.pptx",
         "--content", str(content_path),
         "--library", "consulting-style-bold",
         "--out", str(out_path)],
        capture_output=True, text=True,
    )
    check("CLI missing master -> exit 2", res2.returncode == 2)

    # Missing layout (fresh master without inject) -> exit 3.
    fresh_master = Path(td) / "fresh.pptx"
    fresh_out = Path(td) / "fresh-out.pptx"
    mb.build_master(LIB_PATH, fresh_master)
    res3 = _sub.run(
        ["python3", POP_CLI,
         "--master", str(fresh_master),
         "--content", str(content_path),
         "--library", "consulting-style-bold",
         "--out", str(fresh_out)],
        capture_output=True, text=True,
    )
    check("CLI missing layout -> exit 3", res3.returncode == 3)


print(f"\n{PASS} passed, {FAIL} failed")
for f in FAILURES:
    print(f"  - {f}")
sys.exit(0 if FAIL == 0 else 1)
