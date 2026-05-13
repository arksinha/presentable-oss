# pptx_oxml — methodology

Low-level OOXML helpers for the PPTX subsystem. No business logic. No LLM calls. No file I/O. Pure string/XML builders + reverse-lookup helpers.

## Public API

| Symbol | Purpose |
|---|---|
| `NS_A`, `NS_P`, `NS_R`, `NS_PRES` | Namespace URIs (constants) |
| `EMU_PER_PX` | 6350; PowerPoint-standard 13.33×7.5″ ÷ 1920×1080 px |
| `THEME_COLOR_SLOTS` | 12-tuple of valid OOXML theme color slots |
| `px_to_emu(px)`, `emu_to_px(emu)` | Round-trip-safe coordinate conversion |
| `solid_fill_scheme(slot)` | `<a:solidFill><a:schemeClr val="..."/></a:solidFill>` |
| `solid_fill_srgb(hex)` | `<a:solidFill><a:srgbClr val="..."/></a:solidFill>` |
| `font_ref_scheme(token)` | `<a:latin typeface="+mj-lt|+mn-lt"/>` |
| `pres_layout_annotation(...)` | Idempotency annotation for injected layouts |
| `text_run(text, ...)` | `<a:r>` with theme-ref color + font, transforms |
| `text_frame(...)` | `<p:txBody>` with bodyPr + lstStyle + paragraph |
| `placeholder_sp(...)` | `<p:sp>` placeholder (nvSpPr + spPr + body); requires `shape_id` |
| `rect_shape(...)` | `<p:sp>` non-placeholder shape with preset geometry; requires `shape_id` |
| `IdAllocator(start=2)` | Mints unique positive `<p:cNvPr id>` values per spTree |
| `parse_layout_annotation(elem)` | Reverse: find our annotation on a layout element |

### Shape id discipline

Every `<p:cNvPr id>` inside one `<p:spTree>` (slide / layout / master) must be **distinct and non-zero** per ECMA-376 §19.3.1.12. Collisions trigger PowerPoint's "this file needs repair" dialog. The `<p:nvGrpSpPr>` group root reserves `id="1"`; populate every other shape with `IdAllocator(start=2).next()`. When appending into an already-populated spTree (slide-instance footer cloning, populator-driven inserts), pre-seed the allocator with `(max-existing-id + 1)`. Both `placeholder_sp` and `rect_shape` reject `shape_id <= 0` and require the kwarg — there is no fallback to `id="0"`.

## Tests

`python3 .claude/skills/test_pptx_oxml.py` — exits 0 on all-pass, 1 on failure.

## OOXML spec citations

- Theme color slots: ECMA-376 part 1 §20.1.6 (`a:clrScheme`)
- `<a:schemeClr>`: ECMA-376 part 1 §20.1.2.3.29
- `<a:srgbClr>`: ECMA-376 part 1 §20.1.2.3.32
- `<a:latin>` typeface: ECMA-376 part 1 §20.1.4.2.16
- `<p:ph>` placeholder: ECMA-376 part 1 §19.3.1.36
- `<p:extLst>`: ECMA-376 part 1 §19.2.1.12 (presentation), §19.3.1.20 (slide)
