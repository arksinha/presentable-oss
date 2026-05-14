"""Populate an augmented .pptx master with slides from `content.json`.

Usage (CLI):
    python3 .claude/skills/pptx_populator.py \
        --master <augmented.pptx> --content <content.json> \
        --library <lib> --out <deck.pptx>

Public API:
    populate_deck(master_path, content, library, out_path) -> dict
    LayoutMissingError, ObjectListOverflow, MissingAssetError (exceptions)

Reads layout annotations (`<pres:layout>`) and per-shape bindings
(`<pres:bind path>`, `<pres:item-template>`) emitted by
`pptx_injector`. Resolves binding paths against (page, meta), dispatches
typed-field values (table/image), clones object-list exemplars, and
populates the master's footer / page-number / date placeholders.

Design rationale: docs/superpowers/specs/2026-05-03-pptx-output-design.md §6.
Spec: specs/pptx-renderer.md.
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


# ---- Errors ---------------------------------------------------------------
class LayoutMissingError(Exception):
    """A page references a slide_type whose layout is not present in the
    augmented master. Routes to the producer (must inject the layout
    before populating)."""


class ObjectListOverflow(Exception):
    """A page provides more items than the exemplar's max_items. Routes
    to the writer (cut the list down) per the locked design choice in
    specs §6.4."""


class MissingAssetError(Exception):
    """An image typed-field references a path that does not resolve
    against the library's `assets/` directory or as an absolute path.
    Routes to the producer."""


# ---- Layout lookup --------------------------------------------------------
def _find_layout_by_slide_type(prs, slide_type: str):
    """Find the slide layout in `prs` annotated with the given slide_type.

    Iterates `prs.slide_masters[0].slide_layouts`, calling
    `pptx_oxml.parse_layout_annotation` on each layout's XML element.
    Returns the python-pptx `SlideLayout` whose annotation matches, or
    None if no layout is annotated with this slide_type.

    Used by `populate_deck` to bind a content page to the right layout.
    """
    if not prs.slide_masters:
        return None
    master = prs.slide_masters[0]
    for layout in master.slide_layouts:
        ann = ox.parse_layout_annotation(layout.element)
        if ann and ann.get("slide_type") == slide_type:
            return layout
    return None


def _placeholder_idx(sp_elem) -> int | None:
    """Read the <p:ph idx="..."/> value off a placeholder shape."""
    ph = sp_elem.find(
        f"{{{ox.NS_P}}}nvSpPr/{{{ox.NS_P}}}nvPr/{{{ox.NS_P}}}ph"
    )
    if ph is None:
        return None
    v = ph.get("idx")
    return int(v) if v and v.isdigit() else None


def _max_shape_id(spTree_elem) -> int:
    """Return the max <p:cNvPr id> across every shape in this spTree.

    Walks p:sp / p:pic / p:graphicFrame / p:grpSp / p:cxnSp descendants
    and the group-level <p:nvGrpSpPr><p:cNvPr/>. Used to seed a per-slide
    IdAllocator when appending shapes (footer clones, object-list clones)
    so we never collide with an existing id.
    """
    p_ns = f"{{{ox.NS_P}}}"
    max_id = 0
    for cNvPr in spTree_elem.iter(f"{p_ns}cNvPr"):
        v = cNvPr.get("id")
        if v and v.isdigit():
            n = int(v)
            if n > max_id:
                max_id = n
    return max_id


def _max_placeholder_idx(spTree_elem) -> int:
    """Return the max <p:ph idx> across every placeholder in this spTree.

    Used to seed unique idx values for object-list clones — each clone
    placeholder needs a distinct idx so PowerPoint doesn't merge content
    by inheritance from the layout's exemplar (the dominant cause of the
    "vertical bullet collapse" on the timeline).
    """
    p_ns = f"{{{ox.NS_P}}}"
    max_idx = -1
    for ph in spTree_elem.iter(f"{p_ns}ph"):
        v = ph.get("idx")
        if v and v.isdigit():
            n = int(v)
            if n > max_idx:
                max_idx = n
    return max_idx


def _set_cnvpr_id(elem, p_ns: str, new_id: int) -> None:
    """Set the FIRST `<p:cNvPr>` descendant of `elem` to `new_id`. Walks
    `<p:sp>` / `<p:pic>` / `<p:graphicFrame>` shapes (their nv*Pr container
    holds exactly one cNvPr — the shape's own id)."""
    cNvPr = elem.find(f".//{p_ns}cNvPr")
    if cNvPr is not None:
        cNvPr.set("id", str(new_id))


def _set_placeholder_idx(elem, p_ns: str, new_idx: int) -> None:
    """Set the FIRST `<p:ph idx>` descendant of `elem` to `new_idx`."""
    ph = elem.find(f".//{p_ns}ph")
    if ph is not None:
        ph.set("idx", str(new_idx))


def _layout_bindings_by_idx(layout_elem) -> dict[int, dict]:
    """Build {idx: annotation_dict} for every placeholder in the layout.

    Annotation_dict has `bind` / `item_template` / `rect_emu` keys, plus
    `txBody_xml` (serialized layout txBody). Used by the populator to
    cross-reference a slide-instance placeholder back to the layout's
    annotation AND to copy the layout's full styled text body onto the
    slide instance — python-pptx rebuilds slide placeholders with empty
    txBody/rPr, losing all the layout's font/size/color styling, so we
    can't rely on inheritance.
    """
    from lxml import etree

    out: dict[int, dict] = {}
    spTree = layout_elem.find(f"{{{ox.NS_P}}}cSld/{{{ox.NS_P}}}spTree")
    if spTree is None:
        return out
    for sp in spTree.findall(f"{{{ox.NS_P}}}sp"):
        idx = _placeholder_idx(sp)
        if idx is None:
            continue
        entry: dict = {}
        bind = _parse_bind_annotation(sp)
        if bind:
            entry["bind"] = bind
        item_tpl = _parse_item_template_annotation(sp)
        if item_tpl:
            entry["item_template"] = item_tpl
        # Layout shape's geometry is needed for object-list grid math.
        off, ext = _get_xfrm_off_ext(sp)
        if off is not None and ext is not None:
            entry["rect_emu"] = {
                "x": int(off.get("x")),
                "y": int(off.get("y")),
                "w": int(ext.get("cx")),
                "h": int(ext.get("cy")),
            }
        # Capture the layout's full <p:txBody> so the populator can copy
        # all the run-property styling onto the slide instance.
        txBody = sp.find(f"{{{ox.NS_P}}}txBody")
        if txBody is not None:
            entry["txBody_xml"] = etree.tostring(txBody)
        if entry:
            out[idx] = entry
    return out


def _parse_bind_annotation(placeholder_elem) -> dict | None:
    """Read the <pres:bind/> annotation under a placeholder's nvSpPr.

    Returns dict with `path`, optional `transform`, optional `size_pt`,
    or None if the placeholder is not bound (i.e., it's an exemplar or
    a master placeholder we don't want to substitute).
    """
    nsmap = {"p": ox.NS_P, "pres": ox.NS_PRES}
    found = placeholder_elem.find(
        "p:nvSpPr/p:nvPr/p:extLst/p:ext[@uri='{presentable-injector-v1}']/pres:bind",
        namespaces=nsmap,
    )
    if found is None:
        return None
    out: dict = {"path": found.get("path")}
    if found.get("transform"):
        out["transform"] = found.get("transform")
    sz = found.get("size_pt")
    if sz:
        try:
            out["size_pt"] = float(sz)
        except ValueError:
            pass
    return out


def _parse_item_template_annotation(placeholder_elem) -> dict | None:
    """Read the <pres:item-template/> annotation marking object-list exemplars.

    Returns dict with `binding`, `cols`, `gap_px`, `max_items`, or None
    if the shape is not an exemplar.
    """
    nsmap = {"p": ox.NS_P, "pres": ox.NS_PRES}
    found = placeholder_elem.find(
        "p:nvSpPr/p:nvPr/p:extLst/p:ext[@uri='{presentable-injector-v1}']/pres:item-template",
        namespaces=nsmap,
    )
    if found is None:
        return None
    return {
        "binding":   found.get("binding"),
        "cols":      int(found.get("cols", "1")),
        "gap_px":    float(found.get("gap_px", "0")),
        "max_items": int(found.get("max_items", "1")),
    }


# ---- Text placeholder population -----------------------------------------
def populate_text_placeholder(
    slide,
    placeholder_elem,
    value: str,
    *,
    transform: str | None = None,
    layout_txBody_xml: bytes | None = None,
) -> None:
    """Substitute the placeholder's text body with `value`.

    `add_slide(layout)` rebuilds slide-instance placeholders with an
    empty `<p:txBody>` — losing all the layout's run-property styling
    (font, size, color, weight). PowerPoint inheritance is unreliable
    for non-canonical placeholders, so when `layout_txBody_xml` is
    provided we replace the slide-instance's empty body with a clone of
    the layout's fully-styled body, then swap the text in the first
    `<a:t>`.

    `transform="uppercase"` re-applies the spec's text-transform, since
    PPTX has no runtime text-transform.
    """
    from lxml import etree

    a_ns = f"{{{ox.NS_A}}}"
    p_ns = f"{{{ox.NS_P}}}"
    txBody = placeholder_elem.find(f"{p_ns}txBody")
    if txBody is None:
        return

    # If the slide-instance txBody is bare (no <a:r>), clone the layout's
    # full styled txBody onto the slide instance — that's where all the
    # font/size/color rPr lives. Doing this BEFORE the text swap ensures
    # the substituted text picks up the right styling.
    if (
        layout_txBody_xml is not None
        and txBody.find(f"{a_ns}p/{a_ns}r") is None
    ):
        new_txBody = etree.fromstring(layout_txBody_xml)
        parent = txBody.getparent()
        idx = parent.index(txBody)
        parent.remove(txBody)
        parent.insert(idx, new_txBody)
        txBody = new_txBody

    rendered = value if value is not None else ""
    if transform == "uppercase":
        rendered = rendered.upper()

    # Paragraph splitting: if the rendered value carries explicit
    # paragraph breaks (`\n\n`), emit one `<a:p>` per chunk using the
    # first paragraph's run-properties as the styling template. The
    # text-placeholder otherwise emits a single line that wraps,
    # collapsing list items and multi-paragraph bodies into a wall of
    # comma- or space-separated text.
    paragraphs = [p.strip() for p in rendered.split("\n\n") if p.strip()]
    if not paragraphs:
        paragraphs = [rendered]

    existing_ps = list(txBody.findall(f"{a_ns}p"))
    template_p = existing_ps[0] if existing_ps else None

    if template_p is None:
        # Defensive: build a minimal `<a:p><a:r><a:t/></a:r></a:p>`.
        template_p = etree.SubElement(txBody, f"{a_ns}p")
        template_r = etree.SubElement(template_p, f"{a_ns}r")
        etree.SubElement(template_r, f"{a_ns}t")

    # Make sure the template paragraph has a run + text element; some
    # bodies arrive with only `<a:pPr/>` + `<a:endParaRPr/>`.
    template_r = template_p.find(f"{a_ns}r")
    if template_r is None:
        template_r = etree.SubElement(template_p, f"{a_ns}r")
        etree.SubElement(template_r, f"{a_ns}t")
    elif template_r.find(f"{a_ns}t") is None:
        etree.SubElement(template_r, f"{a_ns}t")

    template_p.find(f"{a_ns}r/{a_ns}t").text = paragraphs[0]

    # Drop any extra paragraphs from the layout body (we re-emit our own).
    for extra in existing_ps[1:]:
        txBody.remove(extra)

    # Clone the template paragraph for each additional rendered chunk so
    # the run properties (font, size, color, italic, etc.) carry across.
    parent_idx = list(txBody).index(template_p)
    for offset, chunk in enumerate(paragraphs[1:], start=1):
        clone = etree.fromstring(etree.tostring(template_p))
        clone.find(f"{a_ns}r/{a_ns}t").text = chunk
        txBody.insert(parent_idx + offset, clone)


# ---- Object-list population ----------------------------------------------
def _get_xfrm_off_ext(sp_elem):
    """Return (off, ext) elements for a <p:sp>'s a:xfrm. Both are required
    on layout-emitted shapes (the injector always writes them)."""
    a_ns = f"{{{ox.NS_A}}}"
    xfrm = sp_elem.find(f"{{{ox.NS_P}}}spPr/{a_ns}xfrm")
    if xfrm is None:
        return (None, None)
    return (xfrm.find(f"{a_ns}off"), xfrm.find(f"{a_ns}ext"))


def _stringify_item(item) -> str:
    """Reduce a list item to a single display string.

    Backstop used only when an object-list exemplar carries no per-child
    bindings (a plain text-only exemplar — no item_template entries with
    relative `binding`). With per-child bindings present, the populator
    substitutes each subkey into its own clone shape and never reaches
    here.

    Strings pass through; dicts prefer `label`, then `name`, `text`,
    `value`, `title` — covering the common cases (proof-grid uses
    `label`, engagement-model uses `name`, free-form items use `text`).
    Any unrecognised dict shape falls back to a `key=value, …` join so
    the slide still shows something instead of going blank.
    """
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        for k in ("label", "name", "text", "value", "title"):
            if k in item and isinstance(item[k], str):
                return item[k]
        return ", ".join(f"{k}={v}" for k, v in item.items())
    return str(item)


def _strip_item_template_annotation(clone, p_ns: str) -> None:
    """Remove the `<pres:item-template>` annotation from a clone (the
    clone is populated content, not a template anymore)."""
    from lxml import etree

    nvSpPr = clone.find(f"{p_ns}nvSpPr")
    nvPr = nvSpPr.find(f"{p_ns}nvPr") if nvSpPr is not None else None
    extLst = nvPr.find(f"{p_ns}extLst") if nvPr is not None else None
    if extLst is None:
        return
    for ext_elem in list(extLst):
        for child in ext_elem:
            tag = etree.QName(child.tag)
            if tag.localname == "item-template":
                nvPr.remove(extLst)
                return


def _set_first_a_t_text(clone, *, p_ns: str, a_ns: str, text: str,
                         transform: str | None = None) -> None:
    """Substitute the first `<a:t>` inside `clone` with `text`. Recreates
    the run scaffold defensively if a slide-instance rebuild stripped it."""
    from lxml import etree

    rendered = text.upper() if transform == "uppercase" else text
    txBody = clone.find(f"{p_ns}txBody")
    if txBody is None:
        txBody = etree.SubElement(clone, f"{p_ns}txBody")
        etree.SubElement(txBody, f"{a_ns}bodyPr")
        etree.SubElement(txBody, f"{a_ns}lstStyle")
    a_p = txBody.find(f"{a_ns}p")
    if a_p is None:
        a_p = etree.SubElement(txBody, f"{a_ns}p")
    a_r = a_p.find(f"{a_ns}r")
    if a_r is None:
        a_r = etree.SubElement(a_p, f"{a_ns}r")
    a_t = a_r.find(f"{a_ns}t")
    if a_t is None:
        a_t = etree.SubElement(a_r, f"{a_ns}t")
    a_t.text = rendered


def _find_per_child_template_shapes(
    parent_elem,
    *,
    binding_base: str,
    p_ns: str,
) -> list[tuple[object, str]]:
    """Find sibling `<p:sp>` shapes whose `<pres:bind path>` starts with
    `<binding_base>[].`. Returns a list of (sp_elem, subkey) tuples. The
    populator clones each per item and substitutes `item[subkey]` into the
    first `<a:t>`."""
    out: list[tuple[object, str]] = []
    prefix = f"{binding_base}[]."
    for sp in parent_elem.findall(f"{p_ns}sp"):
        ann = _parse_bind_annotation(sp)
        if not ann:
            continue
        path = ann.get("path", "")
        if not path or not path.startswith(prefix):
            continue
        subkey = path[len(prefix):]
        if not subkey or "." in subkey or "[" in subkey:
            # We only handle one level of sub-keys for v1 — nested paths
            # like fields.tiles[].meta.x are out of scope.
            continue
        out.append((sp, subkey))
    return out


def populate_object_list(
    slide,
    exemplar_elem,
    items: list,
    *,
    page,
    per_child_templates: list | None = None,
) -> None:
    """Clone the exemplar once per item, position each clone in a grid.

    Reads the `<pres:item-template>` annotation off the exemplar to get
    `cols`, `gap_px`, `max_items`, then computes each clone's offset from
    the exemplar's rect and the cell's (col, row).

    Per-child branch (preferred): if `per_child_templates` is non-empty,
    treats each entry as a per-cell sub-shape template. Each entry is a
    tuple `(sp_elem, subkey, transform)`; the sp_elem holds the layout's
    geometry and styled run, subkey is the item-dict field to substitute
    (e.g. "label", "name"), transform is an optional text transform.
    For each item, clones every per-child template, repositions it at
    the cell origin (preserving its local offset relative to the anchor),
    and substitutes `item[subkey]` into that specific clone's `<a:t>`.
    The anchor exemplar's text body is left empty.

    If `per_child_templates` is None or empty, the populator looks for
    sibling shapes carrying `<pres:bind path="<binding>[].<subkey>">`
    in the same spTree (works on the layout XML where annotations live).
    On slide instances python-pptx strips the extLst annotations, so
    callers must pre-inject the bindings or pass `per_child_templates`
    explicitly — the orchestrator in `populate_deck` does this.

    Single-text fallback: if no per-child template is available, clones
    the exemplar's text body and substitutes the result of
    `_stringify_item` on the item — original v1 behaviour for specs
    without a populated `item_template`.

    The original exemplar AND each per-child sibling template are
    removed from the slide instance after cloning — only the per-item
    clones remain.

    On more items than max_items, raises `ObjectListOverflow` (routes to
    writer per spec §6.4).
    """
    from lxml import etree

    ann = _parse_item_template_annotation(exemplar_elem)
    if not ann:
        return  # not an exemplar
    if len(items) > ann["max_items"]:
        page_n = page.get("page_number", "?") if isinstance(page, dict) else "?"
        raise ObjectListOverflow(
            f"page {page_n} {ann['binding']}: "
            f"{len(items)} items > max {ann['max_items']}"
        )

    cols = ann["cols"]
    gap_px = ann["gap_px"]
    gap_emu = int(round(gap_px * ox.EMU_PER_PX))
    binding_base = ann["binding"]

    off, ext = _get_xfrm_off_ext(exemplar_elem)
    if off is None or ext is None:
        return
    base_x = int(off.get("x"))
    base_y = int(off.get("y"))
    total_w = int(ext.get("cx"))
    total_h = int(ext.get("cy"))
    # Cell width = (total - (cols-1) * gap) / cols. Same formula horizontally
    # and vertically (we leave row height = exemplar height for v1; rows
    # extend downward as items overflow the first row).
    cell_w = (total_w - (cols - 1) * gap_emu) // cols if cols > 0 else total_w
    cell_h = total_h  # one row of cells; multi-row items shift vertically

    parent = exemplar_elem.getparent()
    a_ns = f"{{{ox.NS_A}}}"
    p_ns = f"{{{ox.NS_P}}}"

    # Resolve the per-child template list. The caller may pass it
    # explicitly (typically the orchestrator, which has the layout
    # bindings map and can pair slide-instance shapes by idx). When not
    # given, fall back to scanning sibling bind annotations — works for
    # tests that operate directly on the layout XML.
    if per_child_templates:
        # Coerce explicit-passed entries into the (sp, subkey, transform)
        # shape; allow either 2- or 3-tuples.
        per_child_pairs = []
        for entry in per_child_templates:
            if len(entry) == 2:
                sp_elem, subkey = entry
                transform = None
            else:
                sp_elem, subkey, transform = entry  # type: ignore[misc]
            per_child_pairs.append((sp_elem, subkey, transform))
    else:
        sibling_pairs = _find_per_child_template_shapes(
            parent, binding_base=binding_base, p_ns=p_ns,
        )
        per_child_pairs = []
        for sp_elem, subkey in sibling_pairs:
            ann_bind = _parse_bind_annotation(sp_elem) or {}
            per_child_pairs.append((sp_elem, subkey, ann_bind.get("transform")))

    # Re-serialize each template (anchor + per-child sub-shapes) so each
    # clone is a fresh element tree. Capture per-child local offsets
    # relative to the anchor before serialization (we'll re-apply them at
    # the cell origin).
    anchor_blob = etree.tostring(exemplar_elem)
    sub_template_blobs: list[tuple[bytes, str, dict, dict, str | None]] = []
    for sub_sp, subkey, sub_transform in per_child_pairs:
        sub_off, sub_ext = _get_xfrm_off_ext(sub_sp)
        if sub_off is None or sub_ext is None:
            continue
        local = {
            "dx": int(sub_off.get("x")) - base_x,
            "dy": int(sub_off.get("y")) - base_y,
        }
        size = {
            "cx": int(sub_ext.get("cx")),
            "cy": int(sub_ext.get("cy")),
        }
        sub_template_blobs.append(
            (etree.tostring(sub_sp), subkey, local, size, sub_transform)  # type: ignore[arg-type]
        )

    # Insert the clones at the exemplar's position in the spTree so the
    # XML order is stable. We append after exemplar; deletion of exemplar
    # and sub-templates comes last.
    insert_at = parent.index(exemplar_elem) + 1
    inserted = 0
    # Allocate fresh cNvPr/@id and <p:ph idx> for every clone. Without this,
    # all 5 timeline cells share the exemplar's idx → PowerPoint collapses
    # them onto one stack and discards the per-clone <a:xfrm>, producing the
    # vertical-bullet catastrophe seen in the wild. ECMA-376: cNvPr/@id must
    # be unique per spTree (§20.4.2.3); <p:ph idx> must be unique within
    # cSld/spTree (§19.3.1.34).
    next_shape_id = _max_shape_id(parent) + 1
    next_idx = _max_placeholder_idx(parent) + 1
    for i, item in enumerate(items):
        col = i % cols
        row = i // cols
        cell_x = base_x + col * (cell_w + gap_emu)
        cell_y = base_y + row * (cell_h + gap_emu)

        # Anchor clone for this cell.
        anchor_clone = etree.fromstring(anchor_blob)
        a_off, a_ext = _get_xfrm_off_ext(anchor_clone)
        if a_off is not None:
            a_off.set("x", str(cell_x))
            a_off.set("y", str(cell_y))
        if a_ext is not None:
            a_ext.set("cx", str(cell_w))
            a_ext.set("cy", str(cell_h))
        _strip_item_template_annotation(anchor_clone, p_ns)
        _set_cnvpr_id(anchor_clone, p_ns, next_shape_id); next_shape_id += 1
        _set_placeholder_idx(anchor_clone, p_ns, next_idx); next_idx += 1

        if sub_template_blobs:
            # Per-child branch: anchor is decorative only — its sub-shapes
            # carry the cell's text. Strip the anchor's <p:ph/> entirely so
            # PowerPoint/Keynote treat it as a regular shape rather than an
            # unfilled placeholder. With <p:ph> present (and no run), Keynote
            # in particular shows "Click to add text" prompts on every
            # cloned anchor — five of them on the timeline, four on
            # phase-detail. Removing <p:ph> + giving the txBody a single
            # styled-empty paragraph eliminates the prompt.
            nv = anchor_clone.find(f"{p_ns}nvSpPr")
            if nv is not None:
                nvPr = nv.find(f"{p_ns}nvPr")
                if nvPr is not None:
                    ph_elem = nvPr.find(f"{p_ns}ph")
                    if ph_elem is not None:
                        nvPr.remove(ph_elem)
            txBody = anchor_clone.find(f"{p_ns}txBody")
            if txBody is not None:
                for old_p in list(txBody.findall(f"{a_ns}p")):
                    txBody.remove(old_p)
                empty_p = etree.SubElement(txBody, f"{a_ns}p")
                etree.SubElement(empty_p, f"{a_ns}endParaRPr").set(
                    "lang", "en-US"
                )
            parent.insert(insert_at + inserted, anchor_clone)
            inserted += 1

            for blob, subkey, local, size, sub_transform in sub_template_blobs:
                sub_clone = etree.fromstring(blob)
                s_off, s_ext = _get_xfrm_off_ext(sub_clone)
                if s_off is not None:
                    s_off.set("x", str(cell_x + local["dx"]))
                    s_off.set("y", str(cell_y + local["dy"]))
                if s_ext is not None:
                    s_ext.set("cx", str(size["cx"]))
                    s_ext.set("cy", str(size["cy"]))
                _set_cnvpr_id(sub_clone, p_ns, next_shape_id); next_shape_id += 1
                _set_placeholder_idx(sub_clone, p_ns, next_idx); next_idx += 1
                # Resolve item[subkey]; coerce list values to a comma-separated
                # one-liner since the per-cell sub-shape is a single text frame.
                val = item.get(subkey) if isinstance(item, dict) else None
                if val is None:
                    text_val = ""
                elif isinstance(val, list):
                    text_val = ", ".join(str(v) for v in val)
                else:
                    text_val = str(val)
                _set_first_a_t_text(
                    sub_clone, p_ns=p_ns, a_ns=a_ns,
                    text=text_val,
                    transform=sub_transform,
                )
                parent.insert(insert_at + inserted, sub_clone)
                inserted += 1
        else:
            # Single-text fallback (legacy v1 behaviour for specs without
            # populated item_template).
            _set_first_a_t_text(
                anchor_clone, p_ns=p_ns, a_ns=a_ns,
                text=_stringify_item(item),
            )
            parent.insert(insert_at + inserted, anchor_clone)
            inserted += 1

    # Remove the exemplar AND each per-child sub-template — those were
    # templates, the populated clones replaced them.
    parent.remove(exemplar_elem)
    for sub_sp, _, _ in per_child_pairs:
        if sub_sp.getparent() is parent:
            parent.remove(sub_sp)


# ---- Image placeholder population ----------------------------------------
# Slide types whose page background is the library's dark accent. The
# `primary` logo variant (dark ink) is invisible on these, so we route to
# the `light` variant instead. The PDF render handles this in CSS via
# `.page-cover` / `.page-section-break` class rules.
_DARK_BG_SLIDE_TYPES = frozenset({"cover", "section-break"})


def _manifest_logo_path(library: str, slide_type: str | None = None) -> Path | None:
    """Resolve the library's logo path from the manifest, picking the
    variant that contrasts with the slide's background.

    Returns None if the manifest has no logo block or the declared file
    is missing — the page-logo branch in the populator drops the shape
    in that case, matching the prior behavior.
    """
    import json as _json

    manifest_path = TEMPLATES_ROOT / library / "manifest.json"
    if not manifest_path.exists():
        return None
    try:
        manifest = _json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    variants = manifest.get("logo", {}).get("variants", {})
    variant_key = (
        "light" if slide_type in _DARK_BG_SLIDE_TYPES else "primary"
    )
    variant = variants.get(variant_key) or variants.get("primary") or {}
    rel = variant.get("path")
    if not rel:
        return None
    p = Path(rel)
    if not p.is_absolute():
        p = TEMPLATES_ROOT / library / rel
    return p if p.exists() else None


def _resolve_image_path(value, library: str) -> Path:
    """Resolve an image typed-field value to an absolute file path.

    `value` may be a string path or a typed dict {"type":"image","path":...}.
    Relative paths resolve against `templates/{library}/assets/`. Absolute
    paths are used as-is. Raises MissingAssetError if the file does not
    exist (routes to producer)."""
    if isinstance(value, dict):
        path = value.get("path") or value.get("src")
    else:
        path = value
    if not path:
        raise MissingAssetError(f"image value has no path: {value!r}")
    p = Path(path)
    if not p.is_absolute():
        p = TEMPLATES_ROOT / library / "assets" / path
    if not p.exists():
        raise MissingAssetError(f"image asset not found: {p}")
    return p


def _compute_src_rect(img_w: int, img_h: int, ph_w: int, ph_h: int) -> dict:
    """Compute <a:srcRect> for a center-cover crop.

    Image is scaled to cover the placeholder; the overflowing dimension is
    cropped equally on both sides via `srcRect` percentages (in 1/1000 of
    a percent — ECMA-376 §20.1.10.50, fraction × 100000).

    If aspects match within 2%, returns an empty dict (no crop needed).
    """
    if img_w <= 0 or img_h <= 0 or ph_w <= 0 or ph_h <= 0:
        return {}
    img_aspect = img_w / img_h
    ph_aspect = ph_w / ph_h
    if abs(img_aspect - ph_aspect) / max(ph_aspect, 1e-9) <= 0.02:
        return {}
    if img_aspect > ph_aspect:
        # Image is wider than placeholder → crop left/right.
        scale = img_h / ph_h
        crop_w = img_w - (ph_w * scale)
        l = r = int(round((crop_w / 2 / img_w) * 100000))
        return {"l": l, "r": r, "t": 0, "b": 0}
    # Image is taller than placeholder → crop top/bottom.
    scale = img_w / ph_w
    crop_h = img_h - (ph_h * scale)
    t = b = int(round((crop_h / 2 / img_h) * 100000))
    return {"l": 0, "r": 0, "t": t, "b": b}


def _build_pic_xml(
    *,
    name: str,
    rId: str,
    rect_emu: dict,
    shape_id: int,
    src_rect: dict | None = None,
) -> str:
    """Build a <p:pic> XML string. ECMA-376 §19.3.1.37.

    `shape_id` is the unique non-zero `<p:cNvPr id>` for this shape;
    callers seed it from `_max_shape_id(spTree) + 1`.
    """
    if not isinstance(shape_id, int) or shape_id <= 0:
        raise ValueError(f"shape_id must be a positive int, got {shape_id!r}")
    sr = src_rect or {}
    sr_attrs = " ".join(f'{k}="{v}"' for k, v in sr.items()) if sr else ""
    src_rect_xml = f"<a:srcRect {sr_attrs}/>" if sr_attrs else "<a:srcRect/>"
    return (
        f'<p:pic xmlns:p="{ox.NS_P}" xmlns:a="{ox.NS_A}" xmlns:r="{ox.NS_R}">'
        f'<p:nvPicPr>'
        f'<p:cNvPr id="{shape_id}" name="{name}"/>'
        f'<p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr>'
        f'<p:nvPr/>'
        f'</p:nvPicPr>'
        f'<p:blipFill>'
        f'<a:blip r:embed="{rId}"/>'
        f'{src_rect_xml}'
        f'<a:stretch><a:fillRect/></a:stretch>'
        f'</p:blipFill>'
        f'<p:spPr>'
        f'<a:xfrm>'
        f'<a:off x="{rect_emu["x"]}" y="{rect_emu["y"]}"/>'
        f'<a:ext cx="{rect_emu["w"]}" cy="{rect_emu["h"]}"/>'
        f'</a:xfrm>'
        f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>'
        f'</p:spPr>'
        f'</p:pic>'
    )


def populate_image(
    slide,
    placeholder_elem,
    value,
    *,
    library: str,
    image_cache: dict | None = None,
    fallback_rect_emu: dict | None = None,
) -> None:
    """Embed an image and replace the placeholder shape with a <p:pic>.

    `value` is either a typed-field dict ({"type":"image","path":...,
    "alt":...}) or a plain string path. Relative paths resolve against
    `templates/{library}/assets/`.

    Image bytes embedded once per slide via python-pptx's
    SlidePart.get_or_add_image_part — package-level dedup means the same
    asset across slides reuses the underlying part. We additionally pass a
    per-populator `image_cache` (keyed by absolute path) to avoid
    re-reading bytes when the same asset appears on multiple slides.

    Cover-or-contain policy: cover (center-crop on aspect mismatch >2%).
    Mirrors the existing post-render L8 image-fit guidance.
    """
    from lxml import etree
    from pptx.parts.image import Image
    from PIL import Image as PILImage

    img_path = _resolve_image_path(value, library)
    cache = image_cache if image_cache is not None else {}

    # SlidePart.get_or_add_image_part dedupes the underlying image part at
    # the package level (same SHA-1 → same part) but MUST be called once
    # per slide to mint the slide-local relationship rId — slide-N rels
    # are independent files. Caching the rId across slides leaves slide 2+
    # pointing at a non-existent rId. Cache only the natural image size,
    # which is path-stable.
    abs_key = str(img_path.resolve())
    slide_part = slide.part
    image_part, rId = slide_part.get_or_add_image_part(str(img_path))
    if abs_key in cache:
        _, img_w, img_h = cache[abs_key]
    else:
        with PILImage.open(img_path) as pil_img:
            img_w, img_h = pil_img.size
        cache[abs_key] = (rId, img_w, img_h)

    # Read placeholder geometry off the slide-instance <a:xfrm> if present;
    # python-pptx omits xfrm on slide instances when the placeholder
    # inherits its geometry from the layout, so fall back to the layout's
    # rect when the slide shape is bare.
    off, ext = _get_xfrm_off_ext(placeholder_elem)
    if off is not None and ext is not None:
        rect_emu = {
            "x": int(off.get("x")),
            "y": int(off.get("y")),
            "w": int(ext.get("cx")),
            "h": int(ext.get("cy")),
        }
    elif fallback_rect_emu:
        rect_emu = dict(fallback_rect_emu)
    else:
        return
    src_rect = _compute_src_rect(img_w, img_h, rect_emu["w"], rect_emu["h"])

    # Read the placeholder name (alt text fallback uses it).
    nvSpPr = placeholder_elem.find(f"{{{ox.NS_P}}}nvSpPr")
    cNvPr = nvSpPr.find(f"{{{ox.NS_P}}}cNvPr") if nvSpPr is not None else None
    name = (cNvPr.get("name") if cNvPr is not None else None) or "image"

    parent = placeholder_elem.getparent()
    spTree = parent  # parent of an <p:sp> placeholder IS the spTree
    pic_shape_id = _max_shape_id(spTree) + 1
    pic_xml = _build_pic_xml(name=name, rId=rId, rect_emu=rect_emu,
                             src_rect=src_rect or None,
                             shape_id=pic_shape_id)
    pic_elem = etree.fromstring(pic_xml.encode("utf-8"))

    idx = parent.index(placeholder_elem)
    parent.remove(placeholder_elem)
    parent.insert(idx, pic_elem)


# ---- Table placeholder population ----------------------------------------
def _build_table_xml(
    *,
    name: str,
    rect_emu: dict,
    headers: list[str],
    rows: list[list],
    column_widths: list[int] | None,
    row_height_emu: int,
    shape_id: int,
) -> str:
    """Build a <p:graphicFrame> wrapping an <a:tbl> with header + body.

    Header row uses scheme color `accent1` fill + bold text. Body cells
    use `tx1` text on transparent background. Column widths default to
    equal split if not given. Citation: ECMA-376 §19.3.1.21 (graphicFrame),
    §21.1.3 (table model).
    """
    from html import escape as _esc

    cols = len(headers) if headers else (max(len(r) for r in rows) if rows else 1)
    if not column_widths:
        per = rect_emu["w"] // cols
        column_widths = [per] * cols
    grid_xml = "".join(f'<a:gridCol w="{w}"/>' for w in column_widths)

    def _cell(text: str, *, header: bool) -> str:
        bold = ' b="1"' if header else ""
        fill = (
            f'<a:solidFill><a:schemeClr val="accent1"/></a:solidFill>'
            if header else ""
        )
        text_color = (
            f'<a:solidFill><a:schemeClr val="bg1"/></a:solidFill>'
            if header
            else f'<a:solidFill><a:schemeClr val="tx1"/></a:solidFill>'
        )
        return (
            f'<a:tc>'
            f'<a:txBody>'
            f'<a:bodyPr wrap="square" anchor="ctr"/>'
            f'<a:lstStyle/>'
            f'<a:p>'
            f'<a:r>'
            f'<a:rPr lang="en-US"{bold} sz="1100">'
            f'{text_color}'
            f'<a:latin typeface="+mn-lt"/>'
            f'</a:rPr>'
            f'<a:t>{_esc(str(text))}</a:t>'
            f'</a:r>'
            f'</a:p>'
            f'</a:txBody>'
            f'<a:tcPr>{fill}</a:tcPr>'
            f'</a:tc>'
        )

    rows_xml = ""
    if headers:
        cells = "".join(_cell(h, header=True) for h in headers)
        # Pad header row to col count.
        if len(headers) < cols:
            cells += "".join(_cell("", header=True) for _ in range(cols - len(headers)))
        rows_xml += f'<a:tr h="{row_height_emu}">{cells}</a:tr>'
    for row in rows:
        cells = "".join(_cell(c, header=False) for c in row)
        if len(row) < cols:
            cells += "".join(_cell("", header=False) for _ in range(cols - len(row)))
        rows_xml += f'<a:tr h="{row_height_emu}">{cells}</a:tr>'

    return (
        f'<p:graphicFrame xmlns:p="{ox.NS_P}" xmlns:a="{ox.NS_A}">'
        f'<p:nvGraphicFramePr>'
        f'<p:cNvPr id="{shape_id}" name="{name}"/>'
        f'<p:cNvGraphicFramePr><a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr>'
        f'<p:nvPr/>'
        f'</p:nvGraphicFramePr>'
        f'<p:xfrm>'
        f'<a:off x="{rect_emu["x"]}" y="{rect_emu["y"]}"/>'
        f'<a:ext cx="{rect_emu["w"]}" cy="{rect_emu["h"]}"/>'
        f'</p:xfrm>'
        f'<a:graphic>'
        f'<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/table">'
        f'<a:tbl>'
        f'<a:tblPr firstRow="1"/>'
        f'<a:tblGrid>{grid_xml}</a:tblGrid>'
        f'{rows_xml}'
        f'</a:tbl>'
        f'</a:graphicData>'
        f'</a:graphic>'
        f'</p:graphicFrame>'
    )


def populate_table(
    slide,
    placeholder_elem,
    value: dict,
    *,
    fallback_rect_emu: dict | None = None,
) -> None:
    """Replace the placeholder shape with a native PPTX table.

    `value` is a typed-field dict: {"type":"table","headers":[...],
    "rows":[[...],...],"column_widths"?:[...]}. Mirrors the schema render.py
    accepts via the `_table.html` partial — same producer contract.

    Geometry comes from the slide-instance <a:xfrm> if present, else from
    `fallback_rect_emu` (the layout's rect). Row height is the placeholder
    height divided across rows (header + body)."""
    from lxml import etree

    headers = value.get("headers") or []
    rows = value.get("rows") or []
    column_widths = value.get("column_widths")

    off, ext = _get_xfrm_off_ext(placeholder_elem)
    if off is not None and ext is not None:
        rect_emu = {
            "x": int(off.get("x")),
            "y": int(off.get("y")),
            "w": int(ext.get("cx")),
            "h": int(ext.get("cy")),
        }
    elif fallback_rect_emu:
        rect_emu = dict(fallback_rect_emu)
    else:
        return

    total_rows = (1 if headers else 0) + len(rows)
    row_h = (rect_emu["h"] // total_rows) if total_rows > 0 else rect_emu["h"]

    nvSpPr = placeholder_elem.find(f"{{{ox.NS_P}}}nvSpPr")
    cNvPr = nvSpPr.find(f"{{{ox.NS_P}}}cNvPr") if nvSpPr is not None else None
    name = (cNvPr.get("name") if cNvPr is not None else None) or "table"

    # Coerce column_widths from px to EMU if they look like px (small ints).
    if column_widths:
        # Heuristic: widths > 1e6 are EMU, else px.
        col_w_emu = [
            int(w) if int(w) > 1_000_000 else ox.px_to_emu(int(w))
            for w in column_widths
        ]
    else:
        col_w_emu = None

    parent = placeholder_elem.getparent()
    table_shape_id = _max_shape_id(parent) + 1
    table_xml = _build_table_xml(
        name=name,
        rect_emu=rect_emu,
        headers=headers,
        rows=rows,
        column_widths=col_w_emu,
        row_height_emu=row_h,
        shape_id=table_shape_id,
    )
    new_elem = etree.fromstring(table_xml.encode("utf-8"))

    idx = parent.index(placeholder_elem)
    parent.remove(placeholder_elem)
    parent.insert(idx, new_elem)


# ---- Speaker notes -------------------------------------------------------
def populate_speaker_notes(slide, page: dict) -> None:
    """If `page.speaker_notes` is non-empty, write to the slide's notes.

    python-pptx auto-creates the notes slide on first access via
    `slide.notes_slide`. Empty / missing speaker_notes is a no-op (no
    notes part is created)."""
    notes = page.get("speaker_notes") if isinstance(page, dict) else None
    if not notes:
        return
    slide.notes_slide.notes_text_frame.text = notes


# ---- Footer + page number + date -----------------------------------------
def _clone_master_placeholder(slide, master_ph_elem, *, override_text: str) -> None:
    """Clone a master placeholder shape into the slide's spTree.

    The master placeholder carries its own <a:xfrm> + styled text body.
    We clone it, swap in the override text on the first <a:t>, and append
    to the slide's spTree. PowerPoint reads the slide-instance copy first;
    Keynote and Google Slides do too. This is more reliable than relying
    on master-inheritance for printed values.
    """
    from lxml import etree

    a_ns = f"{{{ox.NS_A}}}"
    p_ns = f"{{{ox.NS_P}}}"

    spTree = slide.element.find(f"{p_ns}cSld/{p_ns}spTree")
    if spTree is None:
        return
    # Deep-clone the master placeholder via re-serialize.
    blob = etree.tostring(master_ph_elem)
    clone = etree.fromstring(blob)
    # Reassign cNvPr/@id (master ftr=2/sldNum=3/dt=4 collide with layout
    # title=3/text-placeholder=4 in the slide spTree). Keep ph/@idx as-is:
    # master uses 15/16/17, layouts use 101+, so no idx collision; tests
    # also look up these placeholders by their canonical idx.
    next_id = _max_shape_id(spTree) + 1
    _set_cnvpr_id(clone, p_ns, next_id)
    a_t = clone.find(f"{p_ns}txBody/{a_ns}p/{a_ns}r/{a_ns}t")
    if a_t is None:
        # Fall back: build a minimal run.
        txBody = clone.find(f"{p_ns}txBody")
        if txBody is None:
            return
        a_p = txBody.find(f"{a_ns}p")
        if a_p is None:
            a_p = etree.SubElement(txBody, f"{a_ns}p")
        a_r = etree.SubElement(a_p, f"{a_ns}r")
        a_t = etree.SubElement(a_r, f"{a_ns}t")
    a_t.text = override_text
    spTree.append(clone)


def populate_footer(
    slide,
    meta: dict,
    page: dict,
    *,
    library: str | None = None,
    page_total: int | None = None,
) -> None:
    """Bake the three footer slots onto this slide instance.

    Mirrors the PDF render's three-column footer:
      - idx 15 (ftr, leftmost wide column)  → firm tagline from
        `manifest.footer.left` (e.g. "Decks built for decisions"),
        falling back to `meta.firm_name`.
      - idx 17 (dt, center)                  → `meta.confidentiality`.
      - idx 16 (sldNum, right)               → "NN / NN" (page / total).

    python-pptx does not auto-inherit master-only placeholders into new
    slides, so we either (a) update an existing slide-instance copy or
    (b) clone the master placeholder into the slide with the override
    text baked in. Approach (b) ensures the printed values render
    reliably across PowerPoint, Keynote, and Google Slides.

    Missing master placeholders are silent no-ops (a custom library may
    drop a slot).
    """
    confidentiality = (meta or {}).get("confidentiality", "")
    page_number = (page or {}).get("page_number")

    # Firm tagline — the left-column footer text. Prefer the manifest's
    # footer.left token; fall back to meta.firm_name.
    tagline = ""
    if library:
        try:
            import json as _json

            manifest_path = TEMPLATES_ROOT / library / "manifest.json"
            if manifest_path.exists():
                manifest = _json.loads(
                    manifest_path.read_text(encoding="utf-8")
                )
                tagline = (
                    (manifest.get("footer") or {}).get("left") or ""
                )
        except Exception:
            tagline = ""
    if not tagline:
        tagline = (meta or {}).get("firm_name", "")

    # Page-number column: "NN / NN" (padded). Falls back to bare number
    # when total is missing (defensive — callers should pass page_total).
    if page_number is not None and page_total:
        page_label = f"{page_number:02d} / {page_total:02d}"
    elif page_number is not None:
        page_label = str(page_number)
    else:
        page_label = ""

    try:
        slide_plc = slide.placeholders
    except Exception:
        slide_plc = None

    def _try_update(idx, value):
        if not value or slide_plc is None:
            return False
        try:
            ph = slide_plc[idx]
        except KeyError:
            return False
        ph.text_frame.text = str(value)
        return True

    updated = {
        15: _try_update(15, tagline),
        16: _try_update(16, page_label),
        17: _try_update(17, confidentiality),
    }

    # For any idx not present on the slide, clone from the master.
    prs = slide.part.package.presentation_part.presentation
    master = prs.slide_masters[0]
    master_phs_by_idx: dict[int, object] = {}
    for sp in master.element.findall(
        f"{{{ox.NS_P}}}cSld/{{{ox.NS_P}}}spTree/{{{ox.NS_P}}}sp"
    ):
        idx = _placeholder_idx(sp)
        if idx is not None:
            master_phs_by_idx[idx] = sp

    for idx, value in ((15, tagline),
                       (16, page_label),
                       (17, confidentiality)):
        if updated.get(idx):
            continue
        if not value:
            continue
        master_ph = master_phs_by_idx.get(idx)
        if master_ph is not None:
            _clone_master_placeholder(slide, master_ph, override_text=value)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Populate an augmented PPTX master from content.json."
    )
    parser.add_argument("--master", required=True, help="augmented .pptx master")
    parser.add_argument("--content", required=True, help="content.json path")
    parser.add_argument("--library", required=True, help="library name under templates/")
    parser.add_argument("--out", required=True, help="output .pptx path")
    args = parser.parse_args()

    master_path = Path(args.master)
    content_path = Path(args.content)
    out_path = Path(args.out)
    if not master_path.exists():
        print(f"error: master not found: {master_path}", file=sys.stderr)
        return 2
    if not content_path.exists():
        print(f"error: content not found: {content_path}", file=sys.stderr)
        return 2

    content = json.loads(content_path.read_text(encoding="utf-8"))
    try:
        result = populate_deck(master_path, content, args.library, out_path)
    except (LayoutMissingError, ObjectListOverflow, MissingAssetError) as e:
        print(f"halt: {e}", file=sys.stderr)
        return 3

    for w in result.get("warnings", []):
        print(w)
    return 0


# ---- Binding resolution --------------------------------------------------
def _resolve_binding(path: str, *, page: dict, meta: dict):
    """Resolve a `pres:bind` path against (page, meta).

    Path forms:
      `fields.X`        → `page['fields'][X]`
      `page.X`          → `page[X]` (e.g. `page.section_name`,
                          `page.section_number`)
      `meta.X`          → `meta[X]`

    Missing keys return None — the populator skips placeholders whose
    binding doesn't resolve.
    """
    if not path:
        return None
    head, *rest = path.split(".")
    if head == "fields":
        cur = (page or {}).get("fields", {})
    elif head == "page":
        cur = page or {}
    elif head == "meta":
        cur = meta or {}
    else:
        return None
    for part in rest:
        if isinstance(cur, dict):
            cur = cur.get(part)
        else:
            return None
        if cur is None:
            return None
    return cur


# ---- Deck orchestration --------------------------------------------------
def populate_deck(master_path, content: dict, library: str, out_path) -> dict:
    """Drive the per-page populate flow end-to-end.

    For each `page in content.pages`:
      1. Find layout for `page.slide_type`. Halt if missing.
      2. add_slide(layout) — python-pptx copies inheritable placeholders.
      3. Build {idx: bind/item-template} from the layout XML.
      4. For each placeholder on the slide, look up its bind by idx,
         resolve the value, dispatch:
            typed dict {"type":"image"} → populate_image
            typed dict {"type":"table"} → populate_table
            list (and exemplar present) → populate_object_list
            string                       → populate_text_placeholder
      5. populate_footer + populate_speaker_notes.

    Returns:
      {"warnings": [...], "pages_populated": N, "deck_path": str}

    Halts on:
      - LayoutMissingError (producer): unknown slide_type.
      - ObjectListOverflow (writer): too many items.
      - MissingAssetError (producer): unresolvable image path.
    """
    from pptx import Presentation
    from lxml import etree

    master_path = Path(master_path)
    out_path = Path(out_path)

    prs = Presentation(str(master_path))
    meta = content.get("meta", {})
    pages = content.get("pages", []) or []

    warnings: list[str] = []
    image_cache: dict = {}
    pages_populated = 0

    for page in pages:
        slide_type = page.get("slide_type")
        layout = _find_layout_by_slide_type(prs, slide_type)
        if layout is None:
            raise LayoutMissingError(
                f"no layout for slide_type={slide_type!r} "
                f"(page {page.get('page_number')}). Inject it first."
            )
        slide = prs.slides.add_slide(layout)
        bindings = _layout_bindings_by_idx(layout.element)

        spTree = slide.element.find(f"{{{ox.NS_P}}}cSld/{{{ox.NS_P}}}spTree")
        if spTree is None:
            continue

        # Iterate placeholders by idx. Snapshot the list because
        # populate_object_list / populate_image / populate_table mutate
        # spTree.
        for sp in list(spTree.findall(f"{{{ox.NS_P}}}sp")):
            idx = _placeholder_idx(sp)
            if idx is None:
                continue
            entry = bindings.get(idx)
            if not entry:
                continue
            layout_rect = entry.get("rect_emu")

            # Materialise <a:xfrm> on the slide-instance shape from the
            # layout's geometry. PowerPoint inheritance for non-canonical
            # placeholders (idx > 0 with type="title", or many type="body"
            # placeholders) is unreliable — slides render with all bodies
            # collapsed onto the default content area. Setting xfrm
            # explicitly bypasses inheritance lookup entirely.
            if layout_rect:
                s_off, s_ext = _get_xfrm_off_ext(sp)
                if s_off is None:
                    spPr = sp.find(f"{{{ox.NS_P}}}spPr")
                    if spPr is not None:
                        xfrm = etree.SubElement(spPr, f"{{{ox.NS_A}}}xfrm")
                        a_off = etree.SubElement(xfrm, f"{{{ox.NS_A}}}off")
                        a_off.set("x", str(layout_rect["x"]))
                        a_off.set("y", str(layout_rect["y"]))
                        a_ext = etree.SubElement(xfrm, f"{{{ox.NS_A}}}ext")
                        a_ext.set("cx", str(layout_rect["w"]))
                        a_ext.set("cy", str(layout_rect["h"]))

            if "item_template" in entry:
                # Object list. The exemplar is on the slide; substitute
                # item-template's rect with layout's via geometry on
                # exemplar (which inherits from layout).
                tpl = entry["item_template"]
                items = _resolve_binding(tpl["binding"],
                                         page=page, meta=meta) or []
                # If exemplar lacks <a:xfrm> (inherited from layout), we
                # need to inject it before clone math runs.
                off, ext = _get_xfrm_off_ext(sp)
                if off is None and layout_rect:
                    spPr = sp.find(f"{{{ox.NS_P}}}spPr")
                    if spPr is not None:
                        xfrm = etree.SubElement(spPr, f"{{{ox.NS_A}}}xfrm")
                        a_off = etree.SubElement(xfrm, f"{{{ox.NS_A}}}off")
                        a_off.set("x", str(layout_rect["x"]))
                        a_off.set("y", str(layout_rect["y"]))
                        a_ext = etree.SubElement(xfrm, f"{{{ox.NS_A}}}ext")
                        a_ext.set("cx", str(layout_rect["w"]))
                        a_ext.set("cy", str(layout_rect["h"]))
                # Replace the slide-instance exemplar's empty txBody with
                # the layout's fully-styled body so each clone inherits
                # the spec's font / size / color rPr.
                exemplar_layout_txBody = entry.get("txBody_xml")
                exemplar_txBody = sp.find(f"{{{ox.NS_P}}}txBody")
                exemplar_has_run = (
                    exemplar_txBody is not None
                    and exemplar_txBody.find(
                        f"{{{ox.NS_A}}}p/{{{ox.NS_A}}}r"
                    ) is not None
                )
                if exemplar_layout_txBody and not exemplar_has_run:
                    new_body = etree.fromstring(exemplar_layout_txBody)
                    if exemplar_txBody is not None:
                        sp.remove(exemplar_txBody)
                    sp.append(new_body)
                # Inject the item-template annotation onto the slide-instance
                # exemplar (it was stripped by python-pptx when the slide
                # was built) so populate_object_list can find it.
                nvSpPr = sp.find(f"{{{ox.NS_P}}}nvSpPr")
                nvPr = nvSpPr.find(f"{{{ox.NS_P}}}nvPr") if nvSpPr is not None else None
                if nvPr is not None:
                    extLst = nvPr.find(f"{{{ox.NS_P}}}extLst")
                    if extLst is None:
                        extLst = etree.SubElement(nvPr, f"{{{ox.NS_P}}}extLst")
                    ann_xml = (
                        f'<p:ext xmlns:p="{ox.NS_P}" '
                        f'uri="{{presentable-injector-v1}}">'
                        f'<pres:item-template xmlns:pres="{ox.NS_PRES}" '
                        f'binding="{tpl["binding"]}" cols="{tpl["cols"]}" '
                        f'gap_px="{tpl["gap_px"]}" '
                        f'max_items="{tpl["max_items"]}"/>'
                        f'</p:ext>'
                    )
                    extLst.append(etree.fromstring(ann_xml.encode("utf-8")))

                # Discover per-child sub-shapes by idx — siblings whose
                # bind path starts with `<binding>[].`. Pair each with the
                # slide-instance shape (matched by idx) and ensure its
                # <a:xfrm> is materialised (slide instances inherit
                # geometry from the layout when not overridden).
                binding_base = tpl["binding"]
                per_child_idxs: list[tuple[int, str, str | None]] = []
                for sub_idx, sub_entry in bindings.items():
                    sub_bind = sub_entry.get("bind")
                    if not sub_bind:
                        continue
                    path = sub_bind.get("path", "")
                    prefix = f"{binding_base}[]."
                    if not path.startswith(prefix):
                        continue
                    subkey = path[len(prefix):]
                    if not subkey or "." in subkey or "[" in subkey:
                        continue
                    per_child_idxs.append(
                        (sub_idx, subkey, sub_bind.get("transform"))
                    )

                per_child_templates: list = []
                for sub_idx, subkey, sub_transform in per_child_idxs:
                    sub_layout_entry = bindings.get(sub_idx, {})
                    sub_layout_rect = sub_layout_entry.get("rect_emu")
                    sub_layout_txBody = sub_layout_entry.get("txBody_xml")
                    sub_sp = None
                    for cand in spTree.findall(f"{{{ox.NS_P}}}sp"):
                        if _placeholder_idx(cand) == sub_idx:
                            sub_sp = cand
                            break
                    if sub_sp is None:
                        continue
                    # Materialise <a:xfrm> from layout rect if absent on
                    # the slide-instance.
                    s_off, s_ext = _get_xfrm_off_ext(sub_sp)
                    if s_off is None and sub_layout_rect:
                        sub_spPr = sub_sp.find(f"{{{ox.NS_P}}}spPr")
                        if sub_spPr is not None:
                            sub_xfrm = etree.SubElement(
                                sub_spPr, f"{{{ox.NS_A}}}xfrm"
                            )
                            sub_a_off = etree.SubElement(
                                sub_xfrm, f"{{{ox.NS_A}}}off"
                            )
                            sub_a_off.set("x", str(sub_layout_rect["x"]))
                            sub_a_off.set("y", str(sub_layout_rect["y"]))
                            sub_a_ext = etree.SubElement(
                                sub_xfrm, f"{{{ox.NS_A}}}ext"
                            )
                            sub_a_ext.set("cx", str(sub_layout_rect["w"]))
                            sub_a_ext.set("cy", str(sub_layout_rect["h"]))
                    # Replace the slide-instance's empty <p:txBody> with the
                    # layout's fully-styled body before this sub-shape gets
                    # cloned per-item. Otherwise every clone inherits a bare
                    # text body and runs render in PowerPoint's theme default
                    # (giant Helvetica) instead of the spec's font/size/color.
                    sub_txBody = sub_sp.find(f"{{{ox.NS_P}}}txBody")
                    sub_has_run = (
                        sub_txBody is not None
                        and sub_txBody.find(
                            f"{{{ox.NS_A}}}p/{{{ox.NS_A}}}r"
                        ) is not None
                    )
                    if sub_layout_txBody and not sub_has_run:
                        new_body = etree.fromstring(sub_layout_txBody)
                        if sub_txBody is not None:
                            sub_sp.remove(sub_txBody)
                        sub_sp.append(new_body)
                    per_child_templates.append((sub_sp, subkey, sub_transform))

                if items:
                    populate_object_list(
                        slide, sp, items, page=page,
                        per_child_templates=per_child_templates or None,
                    )
                continue

            bind = entry.get("bind")
            if not bind:
                continue
            value = _resolve_binding(bind["path"], page=page, meta=meta)

            # Dispatch by typed-field shape (or placeholder ph_type for
            # bare-string image bindings).
            ph_elem = sp.find(
                f"{{{ox.NS_P}}}nvSpPr/{{{ox.NS_P}}}nvPr/{{{ox.NS_P}}}ph"
            )
            ph_type = ph_elem.get("type") if ph_elem is not None else None

            if value is None or value == "":
                # `page-logo` is a layout-static brand mark (the firm's
                # word-mark in the top-right of every page). Content.json
                # never carries it; instead fall back to the manifest's
                # primary logo so the slide renders with the same chrome
                # as the PDF. The PDF's `_base.html` already pulls the
                # same asset from `manifest.logo.variants.primary`.
                # Detection is via the binding path — python-pptx renames
                # cloned placeholders ("Picture Placeholder 1"), but the
                # layout's `pres:bind path="fields.page-logo"` survives.
                if ph_type == "pic" and bind.get("path") == "fields.page-logo":
                    logo_path = _manifest_logo_path(library, slide_type)
                    if logo_path is not None:
                        populate_image(
                            slide, sp, str(logo_path),
                            library=library,
                            image_cache=image_cache,
                            fallback_rect_emu=layout_rect,
                        )
                        continue
                # Picture placeholder bound to a missing field would inherit
                # the layout's "Click icon to add picture" prompt at render
                # time. Drop the shape from the slide instance so PowerPoint
                # has nothing to fall back on. Text placeholders stay (the
                # layout has the right empty body and no prompt leaks).
                if ph_type == "pic":
                    parent = sp.getparent()
                    if parent is not None:
                        parent.remove(sp)
                continue

            if isinstance(value, dict):
                vtype = value.get("type")
                if vtype == "image":
                    populate_image(
                        slide, sp, value,
                        library=library,
                        image_cache=image_cache,
                        fallback_rect_emu=layout_rect,
                    )
                    continue
                if vtype == "table":
                    populate_table(
                        slide, sp, value,
                        fallback_rect_emu=layout_rect,
                    )
                    continue
                # Unknown dict shape -> coerce to string.
                value = str(value)
            elif isinstance(value, str) and ph_type == "pic":
                # Placeholder is a picture slot; the bare string is a path.
                populate_image(
                    slide, sp, value,
                    library=library,
                    image_cache=image_cache,
                    fallback_rect_emu=layout_rect,
                )
                continue

            if isinstance(value, list):
                # Lists without an exemplar (e.g., stream-detail's
                # left_column_points, lead-with-aside's aside_points,
                # section-break's preview_items) get joined with paragraph
                # breaks rather than commas — populate_text_placeholder
                # then renders each item as its own `<a:p>` so the slide
                # shows separate lines, matching the PDF's `<li>` rows.
                value = "\n\n".join(_stringify_item(v) for v in value)

            # Plain string (or coerced) — text substitution.
            transform = (bind.get("transform"))
            populate_text_placeholder(
                slide, sp, str(value),
                transform=transform,
                layout_txBody_xml=entry.get("txBody_xml"),
            )

            # Heuristic text-fit warning (Task 5.9).
            warn = _text_fit_warning(value, bind, page=page)
            if warn:
                warnings.append(warn)

        # Per-slide footer + notes. `cover` and `section-break` are
        # full-bleed display pages — the PDF render (via `_base.html`'s
        # `{% block footer %}{% endblock %}` override on those templates)
        # suppresses the footer, and we mirror that here so the printed
        # confidentiality / date / page-number chrome doesn't compete
        # with the display title.
        if slide_type not in _DARK_BG_SLIDE_TYPES:
            populate_footer(
                slide, meta, page,
                library=library,
                page_total=len(pages),
            )
        populate_speaker_notes(slide, page)
        pages_populated += 1

    # Save.
    out_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_path))

    return {
        "warnings": warnings,
        "pages_populated": pages_populated,
        "deck_path": str(out_path),
    }


# ---- Heuristic text-fit warning (Task 5.9) -------------------------------
def _text_fit_warning(value, bind: dict, *, page: dict) -> str | None:
    """Estimate whether PowerPoint's auto-shrink will engage on this run.

    Cheap monospace approximation:
      chars * (font_size_pt * 0.55) > placeholder_width_emu / EMU_PER_PT
    where EMU_PER_PT = 12700.

    Returns a one-line WARN string or None. Never raises. The producer
    surfaces these in pptx-render-report.md per spec §6.5; never halts."""
    if value is None:
        return None
    text = str(value)
    if not text:
        return None
    size_pt = bind.get("size_pt")
    if not size_pt:
        return None
    # We stored size_pt on the bind annotation but not the rect width.
    # The populator doesn't have a direct width here; the heuristic
    # uses the binding's path field as a label and assumes a coarse
    # 1-line wrap. Without a rect, we can only flag pathologically long
    # strings (>120 chars at 18pt+ where a slot tends to be ≤ a column).
    # This intentionally minimal — refined via spec rect lookup if/when
    # _layout_bindings_by_idx grows to expose width.
    chars = len(text)
    if size_pt >= 24 and chars > 80:
        path = bind.get("path", "?")
        pn = page.get("page_number") if isinstance(page, dict) else "?"
        return f"WARN: text-fit likely shrunk on page {pn} field {path}"
    if size_pt >= 18 and chars > 200:
        path = bind.get("path", "?")
        pn = page.get("page_number") if isinstance(page, dict) else "?"
        return f"WARN: text-fit likely shrunk on page {pn} field {path}"
    return None


if __name__ == "__main__":
    sys.exit(main())
