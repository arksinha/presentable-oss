#!/usr/bin/env python3
"""PPTX post-validator (P1-P11) — structural checks on a generated .pptx.

Same shape and routing convention as `post_render_validator.py` (the HTML/PDF
sibling). Opens the populated deck (and the augmented master, which may be
the same file) and runs 11 checks against the OOXML graph. Does not call
PowerPoint, does not rasterize: pure XML / OOXML introspection plus Pillow
for image dimensions.

Usage:
    python3 .claude/skills/pptx_post_validator.py \\
        --content artifacts/{slug}/content.json \\
        --library consulting-style-bold \\
        --pptx output/{slug}/deck.pptx \\
        --augmented-master artifacts/{slug}/master-augmented.pptx \\
        [--out-json artifacts/{slug}/pptx-render-report.json] \\
        [--out-md artifacts/{slug}/pptx-render-report.md]

Exit codes:
    0  — all checks pass (warnings OK)
    2  — config / IO error
    3  — one or more error-severity findings

What this validator deliberately does NOT check:
    - Visual fidelity vs the PDF render. Intent specs are the bridge contract;
      we trust them. Pixel diffs would be brittle and noisy.
    - Final-on-screen rendering by PowerPoint or Keynote. We trust those given
      valid OOXML.
    - Font availability on a recipient's machine. Embedded-font status is
      reported (P9); host-side font availability is out of our reach.
    - Text overflow inside placeholders. `<a:normAutofit/>` absorbs it (P5
      verifies the autofit is set; visual overflow is a warning, not a halt).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
TEMPLATES_ROOT = REPO_ROOT / "templates"

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pptx_oxml as ox  # noqa: E402

# Routing per design spec §10.2. Most P-checks indicate a producer (template
# generation) bug; P8 routes to writer because it's the populator catching a
# content-side overflow that the writer should have prevented.
ROUTE = {
    "P1":  "producer",
    "P2":  "producer",
    "P3":  "producer",
    "P4":  "producer",
    "P5":  "producer",
    "P6":  "producer",
    "P7":  "producer",
    "P8":  "writer",
    "P9":  "producer",
    "P10": "producer",
    "P11": "producer",
}

# P6 image-fit tolerance — same convention as post_render_validator's L8.
P6_ASPECT_TOLERANCE = 0.02  # ±2%

# P5 / P7 helper — populator-emitted exemplar mustache pattern in the layout.
# `{{fields.X}}` shows up only on un-substituted placeholders. If the deck
# contains a literal `{{...}}` in any populated slide-instance text, that's
# a clear sign the populator skipped a binding (P7).
ORPHAN_MUSTACHE_RE = re.compile(r"\{\{[^{}]+\}\}")


# ---------------------------------------------------------------------------
# Finding helpers
# ---------------------------------------------------------------------------

def finding(check, status, page, field, detail, route):
    """Build a finding dict. `status` ∈ {pass, warning, error}; pass-status
    findings are not emitted, callers add them only as a positive trace."""
    return {
        "check": check, "status": status, "page": page, "field": field,
        "detail": detail, "routes_to": route,
    }


# ---------------------------------------------------------------------------
# OOXML iteration helpers
# ---------------------------------------------------------------------------

def _iter_layouts(prs):
    """Yield (layout_part, layout_elem, annotation_or_None) for every layout
    in the master. Skips layouts that lack our annotation — those are the
    inherited "Blank" or builder-emitted layouts we never touched."""
    for layout in prs.slide_masters[0].slide_layouts:
        elem = layout.element
        ann = ox.parse_layout_annotation(elem)
        yield layout, elem, ann


def _annotated_layouts_by_slide_type(prs) -> dict:
    """Return {slide_type: layout_elem} for every layout with our annotation."""
    out: dict[str, object] = {}
    for layout, elem, ann in _iter_layouts(prs):
        if ann and ann.get("slide_type"):
            out[ann["slide_type"]] = elem
    return out


def _layout_bind_paths(layout_elem) -> set[str]:
    """Return the set of `path` attributes on every `<pres:bind>` annotation
    inside the layout. Used by P2."""
    binds = layout_elem.findall(f".//{{{ox.NS_PRES}}}bind")
    return {b.get("path") for b in binds if b.get("path")}


def _layout_item_template_paths(layout_elem) -> set[str]:
    """Return the set of `binding` attributes on every `<pres:item-template>`
    inside the layout. Object-list bindings, used by P2."""
    items = layout_elem.findall(f".//{{{ox.NS_PRES}}}item-template")
    return {i.get("binding") for i in items if i.get("binding")}


def _spTree_for(slide_or_layout):
    """Return the `<p:spTree>` element for a slide or slide-layout element."""
    return slide_or_layout.find(
        f"{{{ox.NS_P}}}cSld/{{{ox.NS_P}}}spTree"
    )


def _runs_in(elem):
    """Yield every `<a:r>` element under `elem`."""
    for r in elem.findall(f".//{{{ox.NS_A}}}r"):
        yield r


def _text_of(elem) -> str:
    """Concatenate every `<a:t>` text under elem, joined by '\n'."""
    parts = []
    for t in elem.findall(f".//{{{ox.NS_A}}}t"):
        if t.text:
            parts.append(t.text)
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# P1 — Layout coverage
# ---------------------------------------------------------------------------

def check_p1(content: dict, layouts_by_type: dict) -> list[dict]:
    """Every page's `slide_type` resolves to an annotated layout."""
    findings: list[dict] = []
    for page in content.get("pages", []):
        pn = page.get("page_number")
        st = page.get("slide_type")
        if not st:
            findings.append(finding(
                "P1", "error", pn, "slide_type",
                f"page {pn}: slide_type is empty",
                ROUTE["P1"],
            ))
            continue
        if st not in layouts_by_type:
            findings.append(finding(
                "P1", "error", pn, "slide_type",
                f"page {pn}: slide_type '{st}' has no annotated <pres:layout> "
                f"in master (inject it first)",
                ROUTE["P1"],
            ))
    return findings


# ---------------------------------------------------------------------------
# P2 — Placeholder coverage
# ---------------------------------------------------------------------------

def check_p2(content: dict, manifest: dict, layouts_by_type: dict) -> list[dict]:
    """For each slide, every required field in the slide_type's field_contract
    is bound to a placeholder on the layout (via `<pres:bind path>` or via
    `<pres:item-template binding>`).

    Cross-references the manifest's required-field list with the layout's
    bind-path/item-template-binding set. The check runs once per slide
    instance because a deck can have multiple pages with the same slide_type
    sharing one layout — but the layout contract is shared, so the result
    is constant per slide_type. We still emit per-page so a writer's report
    points to the offending slide.
    """
    findings: list[dict] = []
    slide_types = manifest.get("slide_types") or {}

    # Cache layout coverage to avoid re-walking XML per page.
    cache: dict[str, set[str]] = {}

    for page in content.get("pages", []):
        pn = page.get("page_number")
        st = page.get("slide_type")
        if st not in layouts_by_type:
            continue  # P1 caught it
        if st not in slide_types:
            continue  # manifest doesn't declare this type; producer's problem already
        contract = slide_types[st].get("field_contract") or {}

        if st not in cache:
            layout = layouts_by_type[st]
            paths = _layout_bind_paths(layout) | _layout_item_template_paths(layout)
            # `path` is dotted, e.g. `fields.headline`, `fields.milestones[].label`.
            # Reduce to top-level field names for the contract check.
            top: set[str] = set()
            for p in paths:
                if not p:
                    continue
                # strip leading "fields." or "page." or "meta."
                if "." in p:
                    head, rest = p.split(".", 1)
                    if head == "fields":
                        # may be "milestones[].label" — keep the head field name
                        top_name = rest.split("[")[0].split(".")[0]
                        top.add(top_name)
            cache[st] = top

        bound_top = cache[st]
        for fname, spec in contract.items():
            if not spec.get("required"):
                continue
            if fname not in bound_top:
                findings.append(finding(
                    "P2", "error", pn, fname,
                    f"page {pn} ({st}): required field '{fname}' is declared "
                    f"in manifest but not bound by any placeholder in the "
                    f"layout",
                    ROUTE["P2"],
                ))
    return findings


# ---------------------------------------------------------------------------
# P3 — Theme reference integrity (no <a:srgbClr> literals in injected layout
# shapes; literals on master placeholders are fine).
# ---------------------------------------------------------------------------

def _literal_by_design_hexes(manifest: dict) -> set[str]:
    """Return the lowercase-hex set of `tokens.color` values whose token name
    is not present as a `from_token` in `theme_mapping`.

    Policy: a manifest may declare more colors than there are theme slots
    (PPTX themes have 12 slots — bg1, tx1, bg2, tx2, accent1..6, hlink,
    folHlink). Tokens beyond that budget are intentionally rendered as
    literal `<a:srgbClr>` in injected layouts: PowerPoint will respect the
    color but won't theme-edit it. This is a v1 trade-off documented in
    `pptx_post_validator.md`.

    Tokens that ARE in `theme_mapping.from_token` must always reach the
    XML as `<a:schemeClr>`; literals for those would be a producer bug
    (theme overrides wouldn't apply) and remain P3 errors.
    """
    tokens_color = (manifest.get("tokens") or {}).get("color") or {}
    theme_mapping = manifest.get("theme_mapping") or {}
    mapped_token_names = {
        v.get("from_token") for v in theme_mapping.values()
        if isinstance(v, dict) and v.get("from_token")
    }
    by_design: set[str] = set()
    for tok_name, hexval in tokens_color.items():
        if tok_name in mapped_token_names:
            continue  # mapped — must be schemeClr, not literal
        if not isinstance(hexval, str):
            continue
        h = hexval.lstrip("#").lower()
        if len(h) == 6 or len(h) == 8:
            by_design.add(h)
    return by_design


def check_p3(prs, manifest: dict | None = None) -> list[dict]:
    """Walk every annotated layout's `<p:spTree>` and flag any `<a:srgbClr>`
    literal hex (the injector should always emit `<a:schemeClr val=...>`).

    Exception: when the literal traces back to a `manifest.tokens.color`
    entry that is intentionally NOT in `theme_mapping` (i.e., the token
    is beyond the 12-slot theme budget), the literal is "literal-by-design"
    and is allowed. See `_literal_by_design_hexes` for the policy.
    """
    findings: list[dict] = []
    by_design = _literal_by_design_hexes(manifest or {})
    for layout, elem, ann in _iter_layouts(prs):
        if ann is None:
            continue  # not ours
        st = ann.get("slide_type")
        spTree = _spTree_for(elem)
        if spTree is None:
            continue
        # Scan each `<p:sp>` (and rect-shape, line, pic) inside spTree.
        # Skip exemplar text — but exemplars are still our injected XML, so
        # any srgbClr there is also a producer bug.
        srgbs = spTree.findall(f".//{{{ox.NS_A}}}srgbClr")
        for s in srgbs:
            val = s.get("val") or ""
            if val.lower() in by_design:
                continue  # literal-by-design (token absent from theme_mapping)
            findings.append(finding(
                "P3", "error", None, f"layout:{st}",
                f"layout '{st}' contains literal hex color "
                f"<a:srgbClr val=\"{val}\"/>; injected layouts must use "
                f"<a:schemeClr val='...'/> for tokens mapped via "
                f"`theme_mapping`. Tokens beyond the 12-slot theme budget "
                f"should be declared in `manifest.tokens.color` (without a "
                f"`theme_mapping` entry) so this literal is recognised as "
                f"intentional.",
                ROUTE["P3"],
            ))
    return findings


# ---------------------------------------------------------------------------
# P4 — Font reference integrity (only +mj-lt or +mn-lt typefaces in injected
# layouts).
# ---------------------------------------------------------------------------

def check_p4(prs) -> list[dict]:
    """Every `<a:latin typeface=...>` in injected layouts must reference
    `+mj-lt` or `+mn-lt` (the theme's major/minor scheme)."""
    findings: list[dict] = []
    allowed = {"+mj-lt", "+mn-lt"}
    for layout, elem, ann in _iter_layouts(prs):
        if ann is None:
            continue
        st = ann.get("slide_type")
        spTree = _spTree_for(elem)
        if spTree is None:
            continue
        latins = spTree.findall(f".//{{{ox.NS_A}}}latin")
        for l in latins:
            face = l.get("typeface") or ""
            if face not in allowed:
                findings.append(finding(
                    "P4", "error", None, f"layout:{st}",
                    f"layout '{st}' has <a:latin typeface=\"{face}\"/>; only "
                    f"theme references {sorted(allowed)} are permitted",
                    ROUTE["P4"],
                ))
    return findings


# ---------------------------------------------------------------------------
# P5 — Auto-shrink applied (every text-frame placeholder in injected layouts
# has <a:bodyPr><a:normAutofit/>).
# ---------------------------------------------------------------------------

def check_p5(prs) -> list[dict]:
    """Every layout placeholder with a `<p:txBody>` must declare auto-shrink
    via `<a:bodyPr><a:normAutofit/></a:bodyPr>`. The populator does not
    re-emit `<a:bodyPr>` on the slide instance — it's inherited from the
    layout — so verifying the layout is sufficient."""
    findings: list[dict] = []
    for layout, elem, ann in _iter_layouts(prs):
        if ann is None:
            continue
        st = ann.get("slide_type")
        spTree = _spTree_for(elem)
        if spTree is None:
            continue
        for sp in spTree.findall(f"{{{ox.NS_P}}}sp"):
            # Only check actual placeholders (have <p:ph>), not exemplar
            # text shapes (which are decorative — over-flow is by design).
            ph = sp.find(
                f"{{{ox.NS_P}}}nvSpPr/{{{ox.NS_P}}}nvPr/{{{ox.NS_P}}}ph"
            )
            if ph is None:
                continue
            txBody = sp.find(f"{{{ox.NS_P}}}txBody")
            if txBody is None:
                continue
            bodyPr = txBody.find(f"{{{ox.NS_A}}}bodyPr")
            normAuto = (bodyPr.find(f"{{{ox.NS_A}}}normAutofit")
                        if bodyPr is not None else None)
            if normAuto is None:
                idx = ph.get("idx") or "?"
                findings.append(finding(
                    "P5", "error", None, f"layout:{st} ph[idx={idx}]",
                    f"layout '{st}' placeholder idx={idx} lacks "
                    f"<a:bodyPr><a:normAutofit/>; text overflow will not "
                    f"auto-shrink",
                    ROUTE["P5"],
                ))
    return findings


# ---------------------------------------------------------------------------
# P6 — Image-fit (intrinsic aspect ≈ placeholder aspect).
# ---------------------------------------------------------------------------

def _image_intrinsic_size(blob: bytes) -> tuple[int, int] | None:
    try:
        from PIL import Image
        import io
        with Image.open(io.BytesIO(blob)) as im:
            return im.size  # (width, height)
    except Exception:
        return None


def check_p6(prs) -> list[dict]:
    """Walk every `<p:pic>` on every slide. Compare image's intrinsic aspect
    to the placeholder rect aspect. Tolerance ±2%; outside tolerance triggers
    a warning unless `<a:srcRect>` indicates an explicit crop."""
    findings: list[dict] = []
    for slide_idx, slide in enumerate(prs.slides, start=1):
        slide_part = slide.part
        spTree = _spTree_for(slide.element)
        if spTree is None:
            continue
        for pic in spTree.findall(f"{{{ox.NS_P}}}pic"):
            # Resolve the picture's dimensions on the slide.
            xfrm = pic.find(f"{{{ox.NS_P}}}spPr/{{{ox.NS_A}}}xfrm")
            if xfrm is None:
                continue
            ext = xfrm.find(f"{{{ox.NS_A}}}ext")
            if ext is None:
                continue
            ph_w = int(ext.get("cx") or 0)
            ph_h = int(ext.get("cy") or 0)
            if ph_w <= 0 or ph_h <= 0:
                continue
            # Skip if a srcRect crop is in play — designer asked for a crop;
            # mismatch is intentional.
            blipFill = pic.find(f"{{{ox.NS_P}}}blipFill")
            if blipFill is None:
                continue
            srcRect = blipFill.find(f"{{{ox.NS_A}}}srcRect")
            if srcRect is not None and any(
                srcRect.get(side) for side in ("l", "r", "t", "b")
            ):
                continue
            # Resolve the image blob via the rId on <a:blip>.
            blip = blipFill.find(f"{{{ox.NS_A}}}blip")
            if blip is None:
                continue
            rId = blip.get(f"{{{ox.NS_R}}}embed")
            if not rId:
                continue
            rel = slide_part.rels.get(rId)
            if rel is None:
                continue
            try:
                blob = rel.target_part.blob
            except Exception:
                continue
            size = _image_intrinsic_size(blob)
            if size is None:
                continue
            iw, ih = size
            if iw <= 0 or ih <= 0:
                continue
            intrinsic_ratio = iw / ih
            ph_ratio = ph_w / ph_h
            ratio_diff = abs(intrinsic_ratio - ph_ratio) / ph_ratio
            if ratio_diff > P6_ASPECT_TOLERANCE:
                findings.append(finding(
                    "P6", "warning", slide_idx, "<p:pic>",
                    f"slide {slide_idx}: image intrinsic aspect "
                    f"{intrinsic_ratio:.3f} (img {iw}x{ih}) differs from "
                    f"placeholder aspect {ph_ratio:.3f} "
                    f"(rect {ph_w}x{ph_h} EMU) by {ratio_diff*100:.1f}% "
                    f"(>{P6_ASPECT_TOLERANCE*100:.0f}% tolerance) and no "
                    f"<a:srcRect> crop is set; image may distort",
                    ROUTE["P6"],
                ))
    return findings


# ---------------------------------------------------------------------------
# P7 — No orphan placeholders (no leftover prompt text in slide instances).
# ---------------------------------------------------------------------------

def check_p7(prs) -> list[dict]:
    """Scan every slide-instance placeholder for un-substituted prompt text.
    The injector emits `{{fields.X}}` mustaches as exemplar text inside the
    layout placeholder body; the populator overwrites that text. If a slide
    text run still contains `{{...}}`, the populator missed a binding."""
    findings: list[dict] = []
    for slide_idx, slide in enumerate(prs.slides, start=1):
        spTree = _spTree_for(slide.element)
        if spTree is None:
            continue
        # Inspect every <p:sp> with a <p:txBody> — this includes inherited
        # master placeholders rebuilt onto the slide.
        for sp in spTree.findall(f"{{{ox.NS_P}}}sp"):
            txBody = sp.find(f"{{{ox.NS_P}}}txBody")
            if txBody is None:
                continue
            text = _text_of(txBody)
            if not text:
                continue
            m = ORPHAN_MUSTACHE_RE.search(text)
            if m:
                ph = sp.find(
                    f"{{{ox.NS_P}}}nvSpPr/{{{ox.NS_P}}}nvPr/{{{ox.NS_P}}}ph"
                )
                idx = ph.get("idx") if ph is not None else "?"
                findings.append(finding(
                    "P7", "error", slide_idx, f"ph[idx={idx}]",
                    f"slide {slide_idx} placeholder idx={idx} contains "
                    f"un-substituted prompt {m.group(0)!r}; populator missed "
                    f"a binding",
                    ROUTE["P7"],
                ))
    return findings


# ---------------------------------------------------------------------------
# P8 — Object-list bounds (item count ≤ max_items).
# ---------------------------------------------------------------------------

def check_p8(content: dict, prs, layouts_by_type: dict) -> list[dict]:
    """Cross-reference every `<pres:item-template>`'s `max_items` against the
    list length from `content.json`. The populator should already halt when
    a list exceeds `max_items`, so a finding here means the populator failed
    its own contract — but this check is the post-deck safety net."""
    findings: list[dict] = []
    # Build a {slide_type: [(binding, max_items), ...]} map from layouts.
    tpl_by_type: dict[str, list[tuple[str, int]]] = {}
    for st, elem in layouts_by_type.items():
        tpls = elem.findall(f".//{{{ox.NS_PRES}}}item-template")
        tpl_by_type[st] = [
            (t.get("binding"), int(t.get("max_items") or 0))
            for t in tpls if t.get("binding")
        ]

    for page in content.get("pages", []):
        pn = page.get("page_number")
        st = page.get("slide_type")
        for binding, max_items in tpl_by_type.get(st, []):
            # `binding` looks like `fields.tiles`. Resolve to a list length.
            if not binding.startswith("fields."):
                continue
            field_name = binding.split(".", 1)[1]
            val = (page.get("fields") or {}).get(field_name)
            if not isinstance(val, list):
                continue
            if max_items > 0 and len(val) > max_items:
                findings.append(finding(
                    "P8", "error", pn, field_name,
                    f"page {pn} ({st}): {field_name} has {len(val)} items "
                    f"but layout's <pres:item-template max_items=\"{max_items}\"> "
                    f"limits to {max_items}; populator should have halted",
                    ROUTE["P8"],
                ))
    return findings


# ---------------------------------------------------------------------------
# P9 — Embedded-font integrity.
# ---------------------------------------------------------------------------

def _theme_font_scheme(prs) -> dict:
    """Return {'major': name, 'minor': name} from the theme's <a:fontScheme>."""
    from lxml import etree
    out = {"major": None, "minor": None}
    # Walk theme part(s).
    for rel in prs.slide_masters[0].part.rels.values():
        if not rel.reltype.endswith("/theme"):
            continue
        try:
            blob = rel.target_part.blob
            root = etree.fromstring(blob)
        except Exception:
            continue
        nsmap = {"a": ox.NS_A}
        for kind, key in (("majorFont", "major"), ("minorFont", "minor")):
            font = root.find(
                f"a:themeElements/a:fontScheme/a:{kind}/a:latin",
                namespaces=nsmap,
            )
            if font is not None and font.get("typeface"):
                out[key] = font.get("typeface")
        break
    return out


def _embedded_font_names(prs) -> set[str]:
    """Return the set of typefaces declared in `<p:embeddedFontLst>`."""
    from lxml import etree
    pres_part = prs.part
    try:
        root = etree.fromstring(pres_part.blob)
    except Exception:
        return set()
    nsmap = {"p": ox.NS_P}
    out: set[str] = set()
    for ef in root.findall(
        "p:embeddedFontLst/p:embeddedFont", namespaces=nsmap
    ):
        font = ef.find("p:font", namespaces=nsmap)
        if font is not None and font.get("typeface"):
            out.add(font.get("typeface"))
    return out


def check_p9(prs) -> list[dict]:
    """The theme's major and minor fonts should be embedded in the deck.
    Issued as warnings — recipients without the font will fall back, but
    if the font is in the SIL OFL set the master_builder ships, embedding
    will normally be present."""
    findings: list[dict] = []
    fonts = _theme_font_scheme(prs)
    embedded = _embedded_font_names(prs)
    for kind, name in fonts.items():
        if not name:
            findings.append(finding(
                "P9", "warning", None, f"theme.{kind}Font",
                f"theme {kind}Font has no typeface declared",
                ROUTE["P9"],
            ))
            continue
        if name not in embedded:
            findings.append(finding(
                "P9", "warning", None, f"theme.{kind}Font",
                f"theme {kind} font '{name}' is not in <p:embeddedFontLst>; "
                f"recipients without it locally will see fallback rendering",
                ROUTE["P9"],
            ))
    return findings


# ---------------------------------------------------------------------------
# P10 — Theme color slots (all 12 present).
# ---------------------------------------------------------------------------

def check_p10(prs) -> list[dict]:
    """Reuses pptx_byo_audit's reading logic: every required theme color slot
    must resolve to a hex via `<a:srgbClr>` or `<a:sysClr lastClr=>`."""
    findings: list[dict] = []
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import pptx_byo_audit as ba

    blob = ba._find_theme_blob(prs.slide_masters[0].part)
    if blob is None:
        findings.append(finding(
            "P10", "error", None, "theme",
            "slideMaster1 has no /theme relationship; cannot inspect "
            "color slots",
            ROUTE["P10"],
        ))
        return findings
    colors = ba._read_clr_scheme(blob)
    for slot, val in colors.items():
        if not val:
            findings.append(finding(
                "P10", "error", None, f"theme.clrScheme.{slot}",
                f"theme color slot '{slot}' is missing or empty; all 12 slots "
                f"must be populated",
                ROUTE["P10"],
            ))
    return findings


# ---------------------------------------------------------------------------
# P11 — Annotated-layout round-trip integrity.
# ---------------------------------------------------------------------------

def check_p11(prs) -> list[dict]:
    """Every layout the injector wrote has a parseable `<pres:layout>`
    annotation. Any layout whose annotation is malformed (e.g. missing
    slide_type) suggests an idempotency canary failure — re-runs would
    duplicate that layout."""
    findings: list[dict] = []
    seen_types: set[str] = set()
    for layout, elem, ann in _iter_layouts(prs):
        if ann is None:
            # No annotation at all → not ours. Fine — that's the master's
            # builder-emitted "Blank" layout.
            continue
        st = ann.get("slide_type")
        lib = ann.get("lib")
        sv = ann.get("spec_version")
        if not st:
            findings.append(finding(
                "P11", "error", None, "layout",
                "found <pres:layout> annotation with no slide_type "
                "attribute; idempotency would fail on re-inject",
                ROUTE["P11"],
            ))
            continue
        if not lib:
            findings.append(finding(
                "P11", "warning", None, f"layout:{st}",
                f"layout '{st}' annotation has no `lib` attribute "
                f"(idempotency still works on slide_type alone)",
                ROUTE["P11"],
            ))
        if not sv:
            findings.append(finding(
                "P11", "warning", None, f"layout:{st}",
                f"layout '{st}' annotation has no `spec_version`",
                ROUTE["P11"],
            ))
        if st in seen_types:
            findings.append(finding(
                "P11", "error", None, f"layout:{st}",
                f"layout slide_type '{st}' is duplicated in master; "
                f"re-inject would see ambiguity",
                ROUTE["P11"],
            ))
        seen_types.add(st)
    return findings


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------

def validate(content: dict, library: str, pptx_path: "Path | str",
             augmented_master_path: "Path | str | None" = None) -> dict:
    """Run all 11 P-checks. `pptx_path` and `augmented_master_path` may
    point to the same file (the populator embeds layouts into the deck);
    if `augmented_master_path` is None, defaults to `pptx_path`.

    Returns the report dict described in the module docstring.
    """
    from pptx import Presentation

    pptx_path = Path(pptx_path)
    aug_path = Path(augmented_master_path) if augmented_master_path else pptx_path

    manifest_path = TEMPLATES_ROOT / library / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    aug_prs = Presentation(str(aug_path))
    layouts_by_type = _annotated_layouts_by_slide_type(aug_prs)

    # The populator-output deck. If aug == deck, reuse. Else open separately
    # so P6/P7/P8 see the slide instances.
    if aug_path.resolve() == pptx_path.resolve():
        deck_prs = aug_prs
    else:
        deck_prs = Presentation(str(pptx_path))

    findings: list[dict] = []
    findings += check_p1(content, layouts_by_type)
    findings += check_p2(content, manifest, layouts_by_type)
    findings += check_p3(aug_prs, manifest)
    findings += check_p4(aug_prs)
    findings += check_p5(aug_prs)
    findings += check_p6(deck_prs)
    findings += check_p7(deck_prs)
    findings += check_p8(content, deck_prs, layouts_by_type)
    findings += check_p9(deck_prs)
    findings += check_p10(deck_prs)
    findings += check_p11(aug_prs)

    errors = [f for f in findings if f["status"] == "error"]
    warnings = [f for f in findings if f["status"] == "warning"]
    return {
        "passed": len(errors) == 0,
        "checks": findings,
        "errors": errors,
        "warnings": warnings,
        "library": library,
        "pptx_path": str(pptx_path),
        "augmented_master_path": str(aug_path),
        "summary": {"errors": len(errors), "warnings": len(warnings)},
    }


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------

def render_markdown_report(result: dict) -> str:
    n_err = len(result["errors"])
    n_warn = len(result["warnings"])
    status = "PASS" if result["passed"] else "FAIL"
    lines = ["# PPTX render report", ""]
    lines.append(f"- Library: `{result['library']}`")
    lines.append(f"- PPTX: `{result['pptx_path']}`")
    lines.append(f"- Augmented master: `{result['augmented_master_path']}`")
    lines.append(
        f"- Status: **{status}** — {n_err} error{'s' if n_err != 1 else ''}, "
        f"{n_warn} warning{'s' if n_warn != 1 else ''}"
    )
    lines.append("")

    findings = result["checks"]
    if not findings:
        lines.append("No findings.")
        return "\n".join(lines) + "\n"

    lines.append("## Summary")
    by_check: dict[str, dict] = {}
    for f in findings:
        b = by_check.setdefault(f["check"], {"error": 0, "warning": 0})
        b[f["status"]] = b.get(f["status"], 0) + 1
    for check_id in sorted(by_check):
        c = by_check[check_id]
        lines.append(
            f"- **{check_id}**: {c.get('error', 0)} errors, "
            f"{c.get('warning', 0)} warnings"
        )
    lines.append("")

    if result["errors"]:
        lines.append("## Errors")
        for f in result["errors"]:
            page_ref = f"page {f['page']}" if f["page"] else "deck-level"
            field = f["field"] or "-"
            lines.append(
                f"- [{f['check']} → {f['routes_to']}] {page_ref} `{field}`: "
                f"{f['detail']}"
            )
        lines.append("")

    if result["warnings"]:
        lines.append("## Warnings")
        for f in result["warnings"]:
            page_ref = f"page {f['page']}" if f["page"] else "deck-level"
            field = f["field"] or "-"
            lines.append(
                f"- [{f['check']} → {f['routes_to']}] {page_ref} `{field}`: "
                f"{f['detail']}"
            )
        lines.append("")

    lines.append("## Per-check details")
    for check_id in sorted(by_check):
        related = [f for f in findings if f["check"] == check_id]
        lines.append(f"### {check_id} ({len(related)} finding(s))")
        for f in related:
            page_ref = f"page {f['page']}" if f["page"] else "deck-level"
            field = f["field"] or "-"
            lines.append(
                f"- [{f['status']}] {page_ref} `{field}` "
                f"(→ {f['routes_to']}): {f['detail']}"
            )
        lines.append("")

    return "\n".join(lines) + "\n"


def write_pptx_render_report(result: dict, json_path: "Path | str",
                             md_path: "Path | str") -> None:
    """Write JSON + Markdown render reports."""
    json_path = Path(json_path)
    md_path = Path(md_path)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    md_path.write_text(render_markdown_report(result), encoding="utf-8")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--content", required=True, help="path to content.json")
    ap.add_argument("--library", required=True,
                    help="library name under templates/")
    ap.add_argument("--pptx", required=True,
                    help="generated .pptx (post-populate)")
    ap.add_argument("--augmented-master",
                    help="annotated master .pptx; defaults to --pptx")
    ap.add_argument("--out-json", default=None)
    ap.add_argument("--out-md", default=None)
    args = ap.parse_args()

    content_path = Path(args.content)
    pptx_path = Path(args.pptx)
    aug_path = Path(args.augmented_master) if args.augmented_master else pptx_path

    if not content_path.exists():
        print(f"error: content file not found: {content_path}", file=sys.stderr)
        return 2
    if not pptx_path.exists():
        print(f"error: pptx file not found: {pptx_path}", file=sys.stderr)
        return 2
    if not aug_path.exists():
        print(f"error: augmented master not found: {aug_path}", file=sys.stderr)
        return 2
    manifest_path = TEMPLATES_ROOT / args.library / "manifest.json"
    if not manifest_path.exists():
        print(f"error: manifest not found: {manifest_path}", file=sys.stderr)
        return 2

    try:
        content = json.loads(content_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        print(f"error: content.json is not valid JSON: {e}", file=sys.stderr)
        return 2

    result = validate(content, args.library, pptx_path, aug_path)

    if args.out_json or args.out_md:
        out_json = Path(args.out_json) if args.out_json else \
            content_path.parent / "pptx-render-report.json"
        out_md = Path(args.out_md) if args.out_md else \
            content_path.parent / "pptx-render-report.md"
        write_pptx_render_report(result, out_json, out_md)
        print(json.dumps({
            "passed": result["passed"],
            "errors": len(result["errors"]),
            "warnings": len(result["warnings"]),
            "report_md": str(out_md),
            "report_json": str(out_json),
        }))
    else:
        print(json.dumps({
            "passed": result["passed"],
            "errors": len(result["errors"]),
            "warnings": len(result["warnings"]),
        }))

    return 0 if result["passed"] else 3


if __name__ == "__main__":
    sys.exit(main())
