"""Low-level OOXML helpers for the PPTX subsystem.

Every other pptx_*.py module imports from here. No business logic — just
namespace constants, EMU conversion, and small XML element builders.
Where this module touches python-pptx internals (the `_element` accessor),
each call site cites the OOXML spec section it implements.

ECMA-376 spec citations live next to each builder.
"""
from __future__ import annotations

import re
from html import escape as _xml_escape

# ---- Namespaces -----------------------------------------------------------
# OOXML standard namespaces. Constants so callers don't typo URIs.
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
# Our private namespace for layout annotations (idempotency).
NS_PRES = "https://presentable.dev/ppt/v1"

# ---- Shape id allocation --------------------------------------------------
class IdAllocator:
    """Mint monotonically-increasing positive `<p:cNvPr id>` values.

    Every shape under a single `<p:spTree>` (i.e. a single slide / layout /
    master) must have a distinct, non-zero `<p:cNvPr id>` per ECMA-376
    §19.3.1.12. Collisions trigger PowerPoint's "this file needs repair"
    dialog. The convention here: the `<p:nvGrpSpPr>` group root takes
    `id="1"` (assigned by the surrounding scaffold), and every shape inside
    the spTree comes from `IdAllocator(start=2)`.

    Construct one allocator per spTree. `next()` returns the next id and
    advances the counter. Pre-seed `start` to (max-existing-id + 1) when
    appending into an already-populated spTree (slide-instance footer
    cloning, populator-driven inserts).
    """

    def __init__(self, start: int = 2) -> None:
        if not isinstance(start, int) or start <= 0:
            raise ValueError(f"start must be a positive int, got {start!r}")
        self._n = start

    def next(self) -> int:
        v = self._n
        self._n += 1
        return v

    def peek(self) -> int:
        return self._n


# ---- Coordinate conversion ------------------------------------------------
# PowerPoint-standard 16:9 slide is 13.33" × 7.5" = 12,192,000 × 6,858,000 EMU.
# Intent specs are authored in 1920×1080 px coordinates from the HTML reference.
# 12,192,000 / 1920 = 6,350 EMU per px.
EMU_PER_PX = 6350


def px_to_emu(px: float) -> int:
    """Convert pixel coordinate to EMU. Rounds to nearest int."""
    return int(round(px * EMU_PER_PX))


def emu_to_px(emu: int) -> float:
    """Convert EMU to pixel coordinate. Returns float; caller decides rounding."""
    return emu / EMU_PER_PX


# ---- Theme color references ----------------------------------------------
THEME_COLOR_SLOTS = (
    "bg1", "tx1", "bg2", "tx2",
    "accent1", "accent2", "accent3", "accent4", "accent5", "accent6",
    "hlink", "folHlink",
)


def solid_fill_scheme(slot: str) -> str:
    """Build a <a:solidFill><a:schemeClr val="..."/></a:solidFill> XML string.

    `slot` must be one of the 12 OOXML theme color slots. Returns standalone
    XML with the `a:` namespace declared so it can be embedded anywhere.
    """
    if slot not in THEME_COLOR_SLOTS:
        raise ValueError(f"unknown theme slot: {slot!r}; valid: {THEME_COLOR_SLOTS}")
    return (
        f'<a:solidFill xmlns:a="{NS_A}">'
        f'<a:schemeClr val="{slot}"/>'
        f'</a:solidFill>'
    )


_HEX_RE = re.compile(r"^[0-9A-Fa-f]{6}$")


def solid_fill_srgb(hex_value: str) -> str:
    """Build a <a:solidFill><a:srgbClr val="HHHHHH"/></a:solidFill> XML string.

    Accepts '#1a2847', '1a2847', or '1A2847'. Normalizes to uppercase, no hash.
    """
    s = hex_value.lstrip("#")
    if not _HEX_RE.match(s):
        raise ValueError(f"invalid hex color: {hex_value!r}; expected 6 hex digits")
    return (
        f'<a:solidFill xmlns:a="{NS_A}">'
        f'<a:srgbClr val="{s.upper()}"/>'
        f'</a:solidFill>'
    )


# ---- Font references ------------------------------------------------------
# Manifest font tokens map to OOXML major/minor font slots.
# Heading uses major (+mj-lt); body and metadata use minor (+mn-lt).
_FONT_TOKEN_TO_SCHEME = {
    "heading":  "+mj-lt",
    "body":     "+mn-lt",
    "metadata": "+mn-lt",
}


def font_ref_scheme(font_token: str) -> str:
    """Build a <a:latin typeface="+mj-lt|+mn-lt"/> reference for a token."""
    if font_token not in _FONT_TOKEN_TO_SCHEME:
        raise ValueError(
            f"unknown font token: {font_token!r}; valid: {tuple(_FONT_TOKEN_TO_SCHEME)}"
        )
    return f'<a:latin xmlns:a="{NS_A}" typeface="{_FONT_TOKEN_TO_SCHEME[font_token]}"/>'


# ---- Layout annotation (idempotency) --------------------------------------
def pres_layout_annotation(*, slide_type: str, lib: str, spec_version: str = "1") -> str:
    """Build the extLst annotation that marks an injected layout as ours.

    The annotation lives inside <p:cSld><p:extLst>. The injector reads it
    on subsequent runs to find layouts to replace (idempotency). PowerPoint
    ignores unknown extLst entries, so this is invisible in the UI.
    """
    return (
        f'<p:extLst xmlns:p="{NS_P}">'
        f'<p:ext uri="{{presentable-injector-v1}}">'
        f'<pres:layout xmlns:pres="{NS_PRES}" '
        f'slide_type="{slide_type}" spec_version="{spec_version}" lib="{lib}"/>'
        f'</p:ext>'
        f'</p:extLst>'
    )


# ---- Text run -------------------------------------------------------------
def text_run(
    text: str,
    *,
    font_token: str,
    color_token: str,
    color_resolver,
    size_pt: float,
    weight: int | None = None,
    italic: bool = False,
    letter_spacing_em: float = 0,
    transform: str | None = None,
) -> str:
    """Build an <a:r><a:rPr.../><a:t>...</a:t></a:r> text run.

    `color_resolver(token)` returns `("scheme", slot)` or `("srgb", hex)`.
    Lets default-mode and BYO-mode resolvers share this builder.
    `transform="uppercase"` upper-cases the rendered text (PPTX has no
    runtime text-transform).
    """
    rendered_text = text.upper() if transform == "uppercase" else text
    sz_attr = f'sz="{int(round(size_pt * 100))}"'
    spc_attr = ""
    if letter_spacing_em:
        # spc is in 1/100 pt
        spc_pt_x100 = int(round(letter_spacing_em * size_pt * 100))
        spc_attr = f' spc="{spc_pt_x100}"'
    bold_attr = ' b="1"' if weight and weight >= 600 else ""
    italic_attr = ' i="1"' if italic else ""

    color_kind, color_value = color_resolver(color_token)
    if color_kind == "scheme":
        fill = f'<a:solidFill><a:schemeClr val="{color_value}"/></a:solidFill>'
    else:
        fill = f'<a:solidFill><a:srgbClr val="{color_value.lstrip("#").upper()}"/></a:solidFill>'

    font_typeface = _FONT_TOKEN_TO_SCHEME.get(font_token, "+mn-lt")

    return (
        f'<a:r xmlns:a="{NS_A}">'
        f'<a:rPr lang="en-US"{bold_attr}{italic_attr} {sz_attr}{spc_attr}>'
        f'{fill}'
        f'<a:latin typeface="{font_typeface}"/>'
        f'</a:rPr>'
        f'<a:t>{_xml_escape(rendered_text)}</a:t>'
        f'</a:r>'
    )


# ---- Text frame -----------------------------------------------------------
def text_frame(
    *,
    rect_emu: dict,
    runs: list[str],
    autofit: bool = True,
    anchor: str = "t",      # t/ctr/b
    align: str = "l",       # l/ctr/r/just
) -> str:
    """Build a <p:txBody> with body properties + paragraph + runs.

    `rect_emu` is informational here — geometry is set by the surrounding
    <p:sp><p:spPr><a:xfrm/></p:spPr>; the text frame itself only carries
    body properties and runs. Caller wraps in <p:sp>.
    """
    autofit_xml = "<a:normAutofit/>" if autofit else ""
    body = (
        f'<a:bodyPr wrap="square" anchor="{anchor}" rtlCol="0">'
        f'{autofit_xml}'
        f'</a:bodyPr>'
    )
    list_style = "<a:lstStyle/>"
    paragraph_body = "".join(runs) if runs else ""
    # Explicit `<a:buNone/>` overrides the master's body-style bullet
    # (`<a:buChar char="•"/>`) that placeholders inherit. `marL="0"
    # indent="0"` overrides the master's bodyStyle hanging indent
    # (typically marL=342900 indent=-342900 for bullet hang) — without
    # this, paragraph continuation lines appear indented relative to the
    # first line on every wrap. None of our text frames render as
    # PowerPoint-native bulleted lists — list-typed bindings are joined
    # to separate paragraphs by the populator and grid layouts build
    # per-item object-list shapes — so both the inherited bullet and
    # the hanging indent are always leaks.
    paragraph = (
        f'<a:p>'
        f'<a:pPr marL="0" indent="0" algn="{align}"><a:buNone/></a:pPr>'
        f'{paragraph_body}'
        f'</a:p>'
    )
    return (
        f'<p:txBody xmlns:p="{NS_P}" xmlns:a="{NS_A}">'
        f'{body}{list_style}{paragraph}'
        f'</p:txBody>'
    )


# ---- Placeholder shape ----------------------------------------------------
_VALID_PH_TYPES = {
    "title", "ctrTitle", "subTitle", "body", "pic", "tbl", "chart",
    "dgm", "media", "sldImg", "sldNum", "ftr", "dt", "hdr", "obj",
}


def placeholder_sp(
    *,
    name: str,
    ph_type: str,
    idx: int,
    rect_emu: dict,
    shape_id: int,
    body_xml: str = "",
    extra_extLst: str = "",
) -> str:
    """Build a <p:sp> placeholder shape. `body_xml` is a pre-built <p:txBody>
    or empty for picture/blank placeholders. `extra_extLst` is appended into
    <p:nvSpPr><p:nvPr><p:extLst>...</p:extLst></p:nvPr> when nonempty
    (used by object-list exemplar markers).

    `shape_id` is the unique non-zero `<p:cNvPr id>` for this shape. ECMA-376
    requires every cNvPr id in a single spTree to be distinct and non-zero;
    PowerPoint shows the "this file needs repair" dialog when ids collide.
    Use `IdAllocator` (or a per-spTree counter) to mint ids, never hardcode.
    """
    if ph_type not in _VALID_PH_TYPES:
        raise ValueError(f"invalid placeholder type: {ph_type!r}")
    if not isinstance(shape_id, int) or shape_id <= 0:
        raise ValueError(f"shape_id must be a positive int, got {shape_id!r}")
    ph_extlst = f"<p:extLst>{extra_extLst}</p:extLst>" if extra_extLst else ""
    return (
        f'<p:sp xmlns:p="{NS_P}" xmlns:a="{NS_A}">'
        f'<p:nvSpPr>'
        f'<p:cNvPr id="{shape_id}" name="{name}"/>'
        f'<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
        f'<p:nvPr><p:ph type="{ph_type}" idx="{idx}"/>{ph_extlst}</p:nvPr>'
        f'</p:nvSpPr>'
        f'<p:spPr>'
        f'<a:xfrm>'
        f'<a:off x="{rect_emu["x"]}" y="{rect_emu["y"]}"/>'
        f'<a:ext cx="{rect_emu["w"]}" cy="{rect_emu["h"]}"/>'
        f'</a:xfrm>'
        f'</p:spPr>'
        f'{body_xml}'
        f'</p:sp>'
    )


# ---- Non-placeholder rect / line shape ------------------------------------
def rect_shape(
    *,
    rect_emu: dict,
    fill_xml: str,
    shape_id: int,
    prst: str = "rect",
    line_xml: str = "<a:ln><a:noFill/></a:ln>",
) -> str:
    """Build a non-placeholder <p:sp> with a preset geometry and a fill.

    Use for rules, bands, dividers — anything geometric that's not editable
    text. `fill_xml` is what solid_fill_scheme/srgb returned (full element
    with <a:solidFill> wrapper).

    `shape_id` is the unique non-zero `<p:cNvPr id>` for this shape. See
    `placeholder_sp` for why this is required.
    """
    if not isinstance(shape_id, int) or shape_id <= 0:
        raise ValueError(f"shape_id must be a positive int, got {shape_id!r}")
    return (
        f'<p:sp xmlns:p="{NS_P}" xmlns:a="{NS_A}">'
        f'<p:nvSpPr>'
        f'<p:cNvPr id="{shape_id}" name="{prst}-shape"/>'
        f'<p:cNvSpPr/>'
        f'<p:nvPr/>'
        f'</p:nvSpPr>'
        f'<p:spPr>'
        f'<a:xfrm>'
        f'<a:off x="{rect_emu["x"]}" y="{rect_emu["y"]}"/>'
        f'<a:ext cx="{rect_emu["w"]}" cy="{rect_emu["h"]}"/>'
        f'</a:xfrm>'
        f'<a:prstGeom prst="{prst}"><a:avLst/></a:prstGeom>'
        f'{fill_xml}'
        f'{line_xml}'
        f'</p:spPr>'
        f'</p:sp>'
    )


# ---- Annotation reverse-lookup --------------------------------------------
def parse_layout_annotation(layout_element):
    """Find the <pres:layout/> annotation under a layout's cSld/extLst.

    Returns dict with `slide_type`, `lib`, `spec_version` if found, else None.
    Used by the injector to identify our previously-injected layouts.
    """
    nsmap = {"p": NS_P, "pres": NS_PRES}
    found = layout_element.find(
        "p:cSld/p:extLst/p:ext[@uri='{presentable-injector-v1}']/pres:layout",
        namespaces=nsmap,
    )
    if found is None:
        return None
    return {
        "slide_type":   found.get("slide_type"),
        "lib":          found.get("lib"),
        "spec_version": found.get("spec_version"),
    }
