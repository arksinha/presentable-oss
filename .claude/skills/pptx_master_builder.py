"""Build a theme-only .pptx from a library's manifest.

Usage (CLI):
    python3 .claude/skills/pptx_master_builder.py \
        --library consulting-style-bold \
        --out artifacts/master-default.pptx

Public API:
    build_master(library_path: Path, out_path: Path) -> None
    build_theme_xml(manifest: dict) -> str

Design rationale: docs/superpowers/specs/2026-05-03-pptx-output-design.md §7.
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


# ---- Theme slot resolution ------------------------------------------------
def _resolve_theme_slot(slot: str, manifest: dict) -> str:
    """Resolve a theme slot to a hex literal via manifest.theme_mapping +
    manifest.tokens.color, applying fallbacks.

    Returns 6-char uppercase hex (no leading '#').
    """
    mapping = manifest.get("theme_mapping", {})
    tokens = manifest.get("tokens", {}).get("color", {})
    rule = mapping.get(slot)
    if rule and "from_token" in rule and rule["from_token"] in tokens:
        return tokens[rule["from_token"]].lstrip("#").upper()
    if rule and "derive" in rule:
        # Minimal v1 derivations.
        if rule["derive"] == "mid-grey":
            return "808080"
    # Hardcoded last-resort defaults per slot.
    fallbacks = {
        "bg1": "FFFFFF", "tx1": "1A1A1A",
        "bg2": "F4F4F4", "tx2": "808080",
        "accent5": "F4F4F4", "accent6": "808080",
        "hlink": "0563C1", "folHlink": "954F72",
    }
    return fallbacks.get(slot, "808080")


def build_theme_xml(manifest: dict) -> str:
    """Build the <a:theme> XML for ppt/theme/theme1.xml.

    Drives clrScheme from manifest.theme_mapping → tokens.color, and
    fontScheme from manifest.tokens.font.heading / .body.
    """
    fonts = manifest["tokens"]["font"]
    major = fonts["heading"]
    minor = fonts["body"]

    # OOXML theme `<a:clrScheme>` uses fixed element names: dk1/lt1/dk2/lt2
    # plus accent1..6, hlink, folHlink. The slide master's <p:clrMap> routes
    # the scheme names (bg1/tx1/bg2/tx2 used in shape <a:schemeClr val>) to
    # these theme-element names: bg1→lt1, tx1→dk1, bg2→lt2, tx2→dk2.
    # Emitting <a:bg1> inside a theme is a schema violation that makes
    # PowerPoint refuse the whole file with "PowerPoint can't read ^0".
    # ECMA-376 §20.1.6.2 (CT_ColorScheme).
    _SCHEME_TO_THEME_ELEM = {
        "bg1": "lt1", "tx1": "dk1", "bg2": "lt2", "tx2": "dk2",
        # accent1..6, hlink, folHlink are the same in both vocabularies.
    }
    color_elems = []
    for slot in ox.THEME_COLOR_SLOTS:
        hex_val = _resolve_theme_slot(slot, manifest)
        elem = _SCHEME_TO_THEME_ELEM.get(slot, slot)
        if slot in ("bg1", "tx1"):
            # lt1/dk1 may use sysClr with lastClr fallback for accessibility.
            sys_val = "window" if slot == "bg1" else "windowText"
            color_elems.append(
                f'<a:{elem}><a:sysClr val="{sys_val}" lastClr="{hex_val}"/></a:{elem}>'
            )
        else:
            color_elems.append(
                f'<a:{elem}><a:srgbClr val="{hex_val}"/></a:{elem}>'
            )

    return (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<a:theme xmlns:a="{ox.NS_A}" name="Presentable">'
        f'<a:themeElements>'
        f'<a:clrScheme name="Presentable">'
        + "".join(color_elems) +
        f'</a:clrScheme>'
        f'<a:fontScheme name="Presentable">'
        f'<a:majorFont>'
        f'<a:latin typeface="{major}"/>'
        f'<a:ea typeface=""/>'
        f'<a:cs typeface=""/>'
        f'</a:majorFont>'
        f'<a:minorFont>'
        f'<a:latin typeface="{minor}"/>'
        f'<a:ea typeface=""/>'
        f'<a:cs typeface=""/>'
        f'</a:minorFont>'
        f'</a:fontScheme>'
        f'<a:fmtScheme name="Presentable">'
        f'<a:fillStyleLst>'
        f'<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
        f'<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
        f'<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
        f'</a:fillStyleLst>'
        f'<a:lnStyleLst>'
        f'<a:ln w="6350"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln>'
        f'<a:ln w="12700"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln>'
        f'<a:ln w="19050"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln>'
        f'</a:lnStyleLst>'
        f'<a:effectStyleLst>'
        f'<a:effectStyle><a:effectLst/></a:effectStyle>'
        f'<a:effectStyle><a:effectLst/></a:effectStyle>'
        f'<a:effectStyle><a:effectLst/></a:effectStyle>'
        f'</a:effectStyleLst>'
        f'<a:bgFillStyleLst>'
        f'<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
        f'<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
        f'<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
        f'</a:bgFillStyleLst>'
        f'</a:fmtScheme>'
        f'</a:themeElements>'
        f'<a:objectDefaults/>'
        f'<a:extraClrSchemeLst/>'
        f'</a:theme>'
    )


def build_master(library_path: Path, out_path: Path) -> None:
    """Generate a theme-only .pptx for the given library.

    Strategy: start from python-pptx's bundled blank deck (master + theme +
    minimal layouts), patch slide size to 13.33"x7.5" PowerPoint-standard
    16:9, overwrite the theme XML with our manifest-derived one, prune
    bundled layouts down to a single Blank, embed library fonts (when
    fsType permits), and add four master placeholders for footer / date /
    page number / section marker.
    """
    from pptx import Presentation
    from pptx.util import Emu

    manifest = json.loads((library_path / "manifest.json").read_text())

    prs = Presentation()
    # 16:9 PowerPoint-standard 13.33" x 7.5" (12,192,000 x 6,858,000 EMU).
    prs.slide_width = Emu(12192000)
    prs.slide_height = Emu(6858000)
    # python-pptx's Presentation() defaults to type="screen4x3" — leaving
    # it stale after we set 16:9 dimensions makes PowerPoint refuse to
    # open the file (the type/dimension contradiction triggers a fatal
    # parse rejection: "PowerPoint can't read ..."). ECMA-376 §19.2.1.36.
    sldSz = prs.part._element.find(
        f"{{{ox.NS_P}}}sldSz"
    )
    if sldSz is not None:
        sldSz.set("type", "screen16x9")

    master = prs.slide_masters[0]

    # 1) Replace theme XML on the first master.
    _replace_theme_xml(master, manifest)

    # 2) Prune bundled layouts down to a single blank one.
    _prune_layouts_to_blank(master)

    # 3) Embed library fonts so recipients see brand fonts even without
    # local installation. Earlier disablement was a red herring — the
    # actual fatal-parse cause was sldLayout type="custom" (now "cust").
    # ECMA-376 §15.2.13 (fntdata) accepts the embedded font format the
    # platform uses; modern PowerPoint reads TTF directly in fntdata
    # for many cases. fsType-gated.
    fonts = _load_library_fonts(library_path)
    embeddable = [f for f in fonts if f["fsType"] in (0, 4, 8) and f.get("blob")]
    if embeddable:
        _embed_fonts_in_presentation(prs, embeddable, manifest)

    # 4) Replace bundled master placeholders with the four we want.
    _install_master_placeholders(master, manifest)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_path))


def _replace_theme_xml(master, manifest: dict) -> None:
    """Mutate the bundled theme in-place: swap clrScheme colors + fontScheme
    typefaces, but preserve ALL structural plumbing (lnStyleLst with required
    cap/cmpd/algn attrs, gradFill stops, objectDefaults, effectStyleLst, etc.).

    Reconstructing the theme from scratch produced schema-incomplete XML that
    PowerPoint rejected with a fatal "PowerPoint can't read ^0" error. The
    bundled theme already has every required attribute and child; we just
    rename the color slots and update the latin typefaces. ECMA-376 §20.1.6.
    """
    from lxml import etree

    NSMAP = {"a": ox.NS_A}

    for rel in master.part.rels.values():
        if not rel.reltype.endswith("/theme"):
            continue
        theme_part = rel.target_part
        root = etree.fromstring(theme_part.blob)

        # 1) clrScheme: swap each slot's child color element to our manifest
        # value. The bundled scheme has the right element names (dk1/lt1/...),
        # the right attributes, and the right structure — we only edit values.
        clr = root.find("a:themeElements/a:clrScheme", namespaces=NSMAP)
        if clr is not None:
            # bg1→lt1, tx1→dk1, bg2→lt2, tx2→dk2 (clrMap maps these directions)
            # See ECMA-376 §20.1.6.2.
            scheme_to_theme = {
                "bg1": "lt1", "tx1": "dk1", "bg2": "lt2", "tx2": "dk2",
            }
            for scheme_slot in ox.THEME_COLOR_SLOTS:
                theme_slot = scheme_to_theme.get(scheme_slot, scheme_slot)
                hex_val = _resolve_theme_slot(scheme_slot, manifest)
                slot_elem = clr.find(f"a:{theme_slot}", namespaces=NSMAP)
                if slot_elem is None:
                    continue
                # Strip existing color child; append a fresh srgbClr or sysClr.
                for child in list(slot_elem):
                    slot_elem.remove(child)
                if theme_slot in ("lt1", "dk1"):
                    sys_val = "window" if theme_slot == "lt1" else "windowText"
                    sys_clr = etree.SubElement(
                        slot_elem, f"{{{ox.NS_A}}}sysClr"
                    )
                    sys_clr.set("val", sys_val)
                    sys_clr.set("lastClr", hex_val)
                else:
                    srgb = etree.SubElement(
                        slot_elem, f"{{{ox.NS_A}}}srgbClr"
                    )
                    srgb.set("val", hex_val)

        # 2) fontScheme: update latin typeface for major/minor fonts.
        fonts_t = manifest["tokens"]["font"]
        for slot, family in (("majorFont", fonts_t["heading"]),
                             ("minorFont", fonts_t["body"])):
            font_elem = root.find(
                f"a:themeElements/a:fontScheme/a:{slot}", namespaces=NSMAP
            )
            if font_elem is None:
                continue
            latin = font_elem.find("a:latin", namespaces=NSMAP)
            if latin is not None:
                latin.set("typeface", family)

        # 3) Theme name (cosmetic; appears in PowerPoint's theme picker).
        root.set("name", "Presentable")
        clr_scheme_name = root.find(
            "a:themeElements/a:clrScheme", namespaces=NSMAP
        )
        if clr_scheme_name is not None:
            clr_scheme_name.set("name", "Presentable")
        fmt_scheme = root.find(
            "a:themeElements/a:fmtScheme", namespaces=NSMAP
        )
        if fmt_scheme is not None:
            fmt_scheme.set("name", "Presentable")
        font_scheme = root.find(
            "a:themeElements/a:fontScheme", namespaces=NSMAP
        )
        if font_scheme is not None:
            font_scheme.set("name", "Presentable")

        theme_part._blob = etree.tostring(  # type: ignore[attr-defined]
            root,
            xml_declaration=True,
            standalone=True,
            encoding="UTF-8",
        )
        return
    raise RuntimeError("no theme relationship found on slide master")


def _prune_layouts_to_blank(master) -> None:
    """Remove every layout from the master except a single Blank.

    PPTX requires at least one slide layout per master, so we keep the
    bundled "Blank" (or the first layout if no Blank exists). All other
    layout relationships and <p:sldLayoutId> entries are dropped. The
    injector adds named layouts on top of this minimal start.
    """
    blank_layout = None
    layouts_to_remove = []
    for lay in master.slide_layouts:
        if lay.name == "Blank" and blank_layout is None:
            blank_layout = lay
        else:
            layouts_to_remove.append(lay)
    if blank_layout is None and master.slide_layouts:
        blank_layout = master.slide_layouts[0]
        layouts_to_remove = list(master.slide_layouts)[1:]

    sld_layout_id_lst = master.element.find(f"{{{ox.NS_P}}}sldLayoutIdLst")
    if sld_layout_id_lst is None:
        return

    for lay in layouts_to_remove:
        target_rId = None
        for child in list(sld_layout_id_lst):
            rId = child.get(f"{{{ox.NS_R}}}id")
            related = master.part.rels.get(rId)
            if related is not None and related.target_part is lay.part:
                sld_layout_id_lst.remove(child)
                target_rId = rId
                break
        if target_rId is not None:
            master.part.drop_rel(target_rId)


def _load_library_fonts(library_path: Path) -> list[dict]:
    """Inventory font binaries under templates/{lib}/assets/fonts/.

    Returns one dict per font file with keys:
      - path: pathlib.Path of source font on disk
      - family: family name (OpenType name table nameID 1) or "" if missing
      - fsType: int OS/2 fsType bits (0 = installable embedding allowed,
                4 = preview/print, 8 = editable, 12 = no embedding)
      - blob: bytes — TTF binary for embedding into the pptx package
      - italic: bool — true when fsSelection bit 0 is set
      - bold: bool — true when fsSelection bit 5 is set
      - error (optional): present when reading the font failed; blob/family
                          are best-effort in that case

    Source fonts may be .ttf, .otf, or .woff2. WOFF2 binaries are
    transparently decompressed to TTF in memory so they can be embedded
    in OOXML (which only accepts TTF/OTF in <p:embeddedFont>).
    """
    from fontTools.ttLib import TTFont

    fonts_dir = library_path / "assets" / "fonts"
    if not fonts_dir.exists():
        return []

    paths: list[Path] = []
    for ext in ("*.ttf", "*.otf", "*.woff2"):
        paths.extend(sorted(fonts_dir.glob(ext)))
    # Stable order across patterns.
    paths = sorted(paths)

    out: list[dict] = []
    for path in paths:
        try:
            tt = TTFont(str(path))
            os2 = tt["OS/2"]
            family = ""
            for rec in tt["name"].names:
                if rec.nameID == 1:  # family
                    family = rec.toUnicode()
                    break
            fs_sel = int(getattr(os2, "fsSelection", 0))
            italic = bool(fs_sel & 0x01)  # OS/2 fsSelection bit 0
            bold = bool(fs_sel & 0x20)    # OS/2 fsSelection bit 5
            # Serialize back to TTF bytes (decompresses woff2 if needed).
            import io
            buf = io.BytesIO()
            tt.flavor = None  # write as plain TTF/OTF, never woff/woff2
            tt.save(buf)
            blob = buf.getvalue()
            out.append({
                "path":   path,
                "family": family,
                "fsType": int(os2.fsType),
                "blob":   blob,
                "italic": italic,
                "bold":   bold,
            })
        except Exception as e:  # surface but don't fail the whole inventory
            out.append({
                "path":   path,
                "family": "",
                "fsType": -1,
                "blob":   b"",
                "italic": False,
                "bold":   False,
                "error":  str(e),
            })
    return out


def _classify_font_to_theme_face(font: dict, theme_faces: list[str]) -> str | None:
    """Map an embedded font's family name to one of the theme's typeface
    names (heading / body), so the `<p:embeddedFont typeface=...>` matches
    the theme's `<a:fontScheme>` reference and recipients without the font
    locally pick up the embedded blob.

    Strategy: case-insensitive substring match between the font's
    OpenType nameID-1 family (e.g. "Inter Variable") and each theme face
    (e.g. "Inter"). Returns the theme face string on a match, else None.
    """
    fam = (font.get("family") or font.get("path").stem).lower()
    for face in theme_faces:
        f = (face or "").strip()
        if not f:
            continue
        if f.lower() in fam or fam.startswith(f.lower()):
            return face
    return None


def _embed_fonts_in_presentation(prs, fonts: list[dict],
                                 manifest: dict) -> None:
    """Embed library fonts as parts under ppt/fonts/ and register them in
    presentation.xml via <p:embeddedFontLst>.

    Each `<p:embeddedFont>` carries `<p:font typeface="...">` whose value
    matches the theme's major or minor typeface — *not* the font's
    OpenType family name (which often diverges, e.g. "Inter Variable" vs
    the theme's "Inter"). This lets P9 (post-validator embedded-font
    integrity) confirm both theme faces are actually embedded.

    Bold and italic variants of the same family are grouped under a
    single `<p:embeddedFont>` per family, with `<p:regular>` /
    `<p:italic>` / `<p:bold>` / `<p:boldItalic>` siblings of `<p:font>`,
    each pointing at its own font part rId. Fonts that don't classify
    into a theme face fall back to their OpenType family name (still
    valid OOXML; just won't match the theme reference).

    Citation: ECMA-376 §19.2.1.10 (embeddedFontLst), §19.2.1.11 (embeddedFont),
    §13.3.5 (font part: application/x-fontdata).
    """
    from pptx.opc.constants import CONTENT_TYPE
    from pptx.opc.package import Part
    from pptx.opc.packuri import PackURI
    from lxml import etree

    if not fonts:
        return

    pres_part = prs.part
    pres_elem = pres_part._element
    font_reltype = (
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/font"
    )

    # Per ECMA-376 schema, <p:embeddedFontLst> sits between <p:notesSz> and
    # <p:custShowLst>/<p:defaultTextStyle>. Insert at that position when
    # creating, so the document validates against the schema.
    eflst = pres_elem.find(f"{{{ox.NS_P}}}embeddedFontLst")
    if eflst is None:
        eflst = etree.SubElement(pres_elem, f"{{{ox.NS_P}}}embeddedFontLst")
        # Move it just after notesSz (which is always present in a default deck).
        notes_sz = pres_elem.find(f"{{{ox.NS_P}}}notesSz")
        if notes_sz is not None:
            pres_elem.remove(eflst)
            notes_sz.addnext(eflst)

    # Theme faces from the manifest. The build_theme_xml call uses the
    # same names; embedded faces must match for P9 to pass.
    tokens_font = (manifest or {}).get("tokens", {}).get("font", {}) or {}
    theme_faces = [tokens_font.get("heading"), tokens_font.get("body")]
    theme_faces = [f for f in theme_faces if f]

    # Group: typeface_name -> {regular: font, italic: font, bold: font, ...}
    # Preserves first-seen order so iteration is deterministic.
    # Only embed fonts that classify to a theme face — extra fonts shipped
    # in templates/{lib}/assets/fonts/ but not referenced by the theme
    # (e.g. Source Serif 4 sitting in consulting-style-bold which uses Inter for
    # everything) confuse Keynote and trigger spurious "missing font"
    # warnings. Skip them.
    groups: dict[str, dict[str, dict]] = {}
    for font in fonts:
        face = _classify_font_to_theme_face(font, theme_faces)
        if not face:
            continue
        slot = "regular"
        if font.get("italic") and font.get("bold"):
            slot = "boldItalic"
        elif font.get("italic"):
            slot = "italic"
        elif font.get("bold"):
            slot = "bold"
        bucket = groups.setdefault(face, {})
        # If two fonts share a slot (e.g. two italics), the second is dropped
        # to keep the manifest clean. Stable across runs.
        if slot not in bucket:
            bucket[slot] = font

    package = pres_part.package
    part_idx = 0
    for typeface, slots in groups.items():
        ef = etree.SubElement(eflst, f"{{{ox.NS_P}}}embeddedFont")
        font_elem = etree.SubElement(ef, f"{{{ox.NS_P}}}font")
        font_elem.set("typeface", typeface)

        # ECMA-376 declares regular / bold / italic / boldItalic in that
        # order. Only emit slots we have a font for.
        for slot in ("regular", "bold", "italic", "boldItalic"):
            font = slots.get(slot)
            if font is None:
                continue
            part_idx += 1
            partname = PackURI(f"/ppt/fonts/font{part_idx}.fntdata")
            font_part = Part(
                partname,
                CONTENT_TYPE.X_FONTDATA,
                package,
                blob=font["blob"],
            )
            rId = pres_part.relate_to(font_part, font_reltype)
            slot_elem = etree.SubElement(ef, f"{{{ox.NS_P}}}{slot}")
            slot_elem.set(f"{{{ox.NS_R}}}id", rId)
        # Defensive: ensure at least one slot was emitted; otherwise drop
        # the empty <p:embeddedFont> to keep the schema valid.
        if len(ef) == 1:  # only <p:font>, no slot child
            eflst.remove(ef)


# Default master placeholder geometry (px, in 1920x1080 reference space).
# Footer y=1040 sits 40px from the bottom edge, matching the
# page-footer.bottom: 48px CSS rule with a small inset for the section
# marker line above it. Section marker at y=64 matches the cover/section
# header positioning. These can be overridden per-library by extending
# manifest with a `pptx_master.placeholders` block in a future revision.
_PLACEHOLDER_GEOM_PX = {
    # Three equal-width footer columns mirroring the PDF render's
    # 1fr 1fr 1fr `.page-footer` grid: left = firm tagline, center =
    # confidentiality, right = "NN / NN" page indicator. Old geometry
    # had a 900-wide left + two 120-wide stubs at x=900 and x=1740,
    # which overlapped and wrapped the center text.
    "footer":         {"x": 120,  "y": 1040, "w": 560, "h": 30},
    "date":           {"x": 680,  "y": 1040, "w": 560, "h": 30},
    "page-number":    {"x": 1240, "y": 1040, "w": 560, "h": 30},
    "section-marker": {"x": 120,  "y": 64,   "w": 600, "h": 24},
}


def _emu_rect(name: str) -> dict:
    g = _PLACEHOLDER_GEOM_PX[name]
    return {
        "x": ox.px_to_emu(g["x"]),
        "y": ox.px_to_emu(g["y"]),
        "w": ox.px_to_emu(g["w"]),
        "h": ox.px_to_emu(g["h"]),
    }


def _install_master_placeholders(master, manifest: dict) -> None:
    """Strip the bundled master placeholders and install ours.

    The default python-pptx deck ships a master with 5 placeholders
    (title, body, dt, ftr, sldNum). We want exactly four:
      - footer       (ph_type=ftr,    idx=15)
      - date         (ph_type=dt,     idx=17)
      - page-number  (ph_type=sldNum, idx=16)
      - section-marker (ph_type=body, idx=18) — body is the spec-correct
        type for a custom text-only placeholder; it's distinguished from
        any future "content body" by its idx and its name.

    All four use the body font (`+mn-lt`) and the tx2 scheme color, which
    in our theme maps to `ink-muted` — exactly what the printed footer
    uses in the PDF render.
    """
    from lxml import etree

    cSld = master.element.find(f"{{{ox.NS_P}}}cSld")
    spTree = cSld.find(f"{{{ox.NS_P}}}spTree")

    # Remove every existing <p:sp> that carries a <p:ph/>; non-placeholder
    # shapes (background fills, decorations) are kept.
    for sp in list(spTree.findall(f"{{{ox.NS_P}}}sp")):
        nvSpPr = sp.find(f"{{{ox.NS_P}}}nvSpPr")
        nvPr = nvSpPr.find(f"{{{ox.NS_P}}}nvPr") if nvSpPr is not None else None
        ph = nvPr.find(f"{{{ox.NS_P}}}ph") if nvPr is not None else None
        if ph is not None:
            spTree.remove(sp)

    # Build the four placeholders. tx2 -> ink-muted; +mn-lt -> body font.
    # font_token "metadata" resolves to +mn-lt via pptx_oxml's mapping.
    color_resolver = lambda token: ("scheme", "tx2")  # noqa: E731

    metadata_size_pt = manifest["tokens"]["size_pt"].get("metadata", 8.25)

    specs = [
        ("footer",         "ftr",     15, "Footer Placeholder",
         "{firm_name}",  "l"),
        ("date",           "dt",      17, "Date Placeholder",
         "",             "ctr"),
        ("page-number",    "sldNum",  16, "Slide Number Placeholder",
         "",             "r"),
        ("section-marker", "body",    18, "Section Marker Placeholder",
         "",             "l"),
    ]

    # Allocate unique non-zero <p:cNvPr id> values across the master spTree.
    # The <p:nvGrpSpPr> group root is id=1 (set by python-pptx's scaffold);
    # all sibling shapes start at 2 and increment per shape. ECMA-376 §19.3.1.12
    # requires distinct ids per spTree; collisions trigger PowerPoint's
    # "this file needs repair" dialog.
    id_alloc = ox.IdAllocator(start=2)

    for geom_name, ph_type, idx, name, default_text, align in specs:
        rect = _emu_rect(geom_name)
        # Always emit a styled run, even with empty text. Master placeholders
        # for dt/sldNum get their text swapped in by the populator at slide
        # assembly time; the populator preserves the run's <a:rPr> styling
        # but does NOT add new <a:rPr> if none exists. So if we leave the
        # master with bare <a:p><a:pPr/></a:p>, the populated text inherits
        # no theme-font reference and renders in the system fallback font.
        runs = [ox.text_run(
            text=default_text or "",
            font_token="metadata",
            color_token="tx2",
            color_resolver=color_resolver,
            size_pt=metadata_size_pt,
            transform="uppercase" if default_text else None,
        )]
        body_xml = ox.text_frame(
            rect_emu=rect,
            runs=runs,
            autofit=True,
            anchor="t",
            align=align,
        )
        sp_xml = ox.placeholder_sp(
            name=name,
            ph_type=ph_type,
            idx=idx,
            rect_emu=rect,
            body_xml=body_xml,
            shape_id=id_alloc.next(),
        )
        sp_elem = etree.fromstring(sp_xml.encode("utf-8"))
        spTree.append(sp_elem)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a theme-only .pptx from a library manifest.")
    parser.add_argument("--library", required=True, help="library name under templates/")
    parser.add_argument("--out", required=True, help="output .pptx path")
    args = parser.parse_args()
    library_path = TEMPLATES_ROOT / args.library
    if not library_path.exists():
        print(f"error: library not found: {library_path}", file=sys.stderr)
        return 2
    build_master(library_path, Path(args.out))
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
