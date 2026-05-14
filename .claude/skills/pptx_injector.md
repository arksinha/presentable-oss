# pptx_injector

Inject library slide layouts into a theme-only `.pptx` master.

## What this is

`pptx_injector.py` consumes intent specs under `templates/{lib}/pptx-specs/{slide_type}.json` (with optional `*.overrides.json` deep-merge) plus a master built by `pptx_master_builder.py`, and produces an augmented master where each declared slide_type appears as a real PowerPoint layout in the "New Slide" menu.

Design rationale: `docs/superpowers/specs/2026-05-03-pptx-output-design.md` §5.

## Inputs

- **Master**: a `.pptx` from `pptx_master_builder.build_master(...)` (theme-only, single Blank layout, four master placeholders).
- **Library**: a directory under `templates/` whose `manifest.json` provides `theme_mapping` (token → slot) and `tokens.color` / `tokens.font` for the default-mode resolver.
- **Specs**: one `templates/{lib}/pptx-specs/{slide_type}.json` per slide_type the layout system supports, optionally augmented by `{slide_type}.overrides.json`. Same merge convention as `pptx_spec_extractor`: arrays replace, dicts merge.

## Layout naming map

PowerPoint's "New Slide" menu shows the friendly names declared in `LAYOUT_FRIENDLY_NAMES`:

| slide_type             | friendly name           |
|------------------------|-------------------------|
| `cover`                | Cover                   |
| `mandate-restatement`  | Mandate                 |
| `workstream`           | Workstream              |
| `compare-2col`         | Compare 2-Col           |
| `timeline`             | Timeline                |
| `cross-cutting-insight`| Cross-Cutting Insight   |
| `engagement-model`     | Engagement Model        |
| `close`                | Close                   |
| `proof-grid`           | Proof Grid              |
| `stream-detail`        | Stream Detail           |
| `phase-detail`         | Phase Detail            |
| `section-break`        | Section Break           |

Same names across all libraries — the recipient sees a consistent UI regardless of which library the consultant authored against.

## Idempotency mechanism

Every layout we create carries an invisible OOXML annotation under `<p:cSld><p:extLst>`:

```xml
<p:ext uri="{presentable-injector-v1}">
  <pres:layout xmlns:pres="https://presentable.dev/ppt/v1"
               slide_type="cover" spec_version="1" lib="consulting-style-bold"/>
</p:ext>
```

PowerPoint ignores unknown extLst entries, so this is invisible in the UI. `pptx_oxml.parse_layout_annotation(layout_elem)` reads it.

On re-run:

1. Annotated layout with the same `slide_type` exists → **rewrite its XML body in place**, preserving the relationship and `rId`. Any slide instance built on it stays valid.
2. No annotated layout for that slide_type → **append a new layout part** (`/ppt/slideLayouts/slideLayoutN.xml`), register it via a `slideLayout` relationship from the master, append a `<p:sldLayoutId id=N r:id=...>` entry.
3. Un-annotated layout with the same friendly name exists → **halt** with `LayoutNameCollision`. Caller (Producer) routes to the user.

## Shape-kind mapping

| Spec `kind`     | OOXML emitter             | Notes                                                                                                         |
|-----------------|---------------------------|---------------------------------------------------------------------------------------------------------------|
| `text-frame`    | `_emit_text_frame_xml`    | Placeholder when `is_placeholder=True`; free shape otherwise. Auto-shrink (`<a:normAutofit/>`) always on. |
| `rect`          | `_emit_rect_xml`          | Non-placeholder `<p:sp>` with `prstGeom prst="rect"`. Fill resolves through the resolver.                  |
| `line`          | `_emit_line_xml`          | Same as rect with `prst="line"`.                                                                              |
| `image`         | `_emit_image_xml`         | Picture placeholder (`<p:ph type="pic"/>`); populator embeds bytes later.                                     |
| `object-list`   | `_emit_object_list_xml`   | Single exemplar shape carrying a `<pres:item-template binding cols gap_px max_items/>` annotation.            |

All builders compose `pptx_oxml` helpers (`solid_fill_*`, `font_ref_scheme`, `text_run`, `text_frame`, `placeholder_sp`, `rect_shape`). The injector ships one local helper, `_non_placeholder_text_sp`, for free text shapes — `pptx_oxml.placeholder_sp` is intentionally placeholder-only.

## Token resolution (default mode)

`_resolve_token_default_mode(manifest)` returns a small adapter:

- `.color(token)` — returns `("scheme", slot)` when any `manifest.theme_mapping[slot].from_token == token`; falls back to `("srgb", hex)` from `manifest.tokens.color[token]`. Raises `KeyError` if neither resolves.
- `.font(token)` — `heading → ("scheme", "+mj-lt")`, `body`/`metadata → ("scheme", "+mn-lt")`. Mirrors `pptx_oxml._FONT_TOKEN_TO_SCHEME` exactly.
- `__call__(token)` — delegates to `.color(token)` so the resolver can be passed directly as `color_resolver=` to `pptx_oxml.text_run`.

BYO mode (Phase 10/11) replaces this with a mapped resolver; the injector code itself does not change.

## Object-list exemplar protocol

PowerPoint has no native list concept. The injector emits exactly one exemplar shape per `object-list` spec entry, marked with `<pres:item-template>` carrying:

```xml
<pres:item-template binding="fields.tiles" cols="3" gap_px="24" max_items="6"/>
```

At populate time (Phase 5), the populator reads the layout block, computes per-item positions, clones the exemplar N times with bindings substituted, and removes the exemplar from the slide instance. The exemplar's geometry IS the first cell's geometry.

## Font-size scaling: PPT_SIZE_SCALE

Text emitted to OOXML at the same `size_pt` renders ~1.5× larger than the PDF pipeline does for the equivalent CSS px. Two compounding causes: OOXML default paragraph leading is ~1.2 vs CSS ~1.0, and macOS-installed Inter / Source Serif 4 are wider than Chromium's hinted web variants at the same px size. Net visual effect on a 54pt cover headline: fits 2 lines in PDF, wraps to 3 in PPTX/Keynote and overflows the rect.

The injector compensates by scaling every emitted `<a:rPr sz>` value by `1/1.5` (constant: `PPT_SIZE_SCALE = 1.0 / 1.5`, helper: `_scaled_size_pt`). Specs stay authored in CSS-derived `size_pt` (consistent with the PDF render); the translation to OOXML applies this scale uniformly at emit time.

**Implications for new template libraries:**

- Author specs in CSS-derived `size_pt` exactly as rendered by the PDF pipeline. Do **not** pre-divide. The injector handles compensation.
- This applies to **every** size emission: cover-title, headers, body copy, metadata labels, object-list children, and sub-shapes. There is no per-spec opt-out.
- The `pres:bind` annotation written into each layout records the *emitted* (scaled) `size_pt`, so the populator sees what's actually on the layout — not the raw spec value.
- If a future template library reports text *too small* in PowerPoint despite identical CSS-derived sizing, audit the renderer first; the scale factor is a system-wide constant tuned against the macOS Inter / Source Serif 4 stack and should not be edited per-library.

## Halt conditions

- **`LayoutNameCollision`** (exit 3 from CLI): a layout exists with our target friendly name but lacks our annotation (or carries a different `slide_type`). The host master shipped its own "Cover" layout. Resolution: rename the host layout, or v2 will offer `--layout-prefix`.
- **`FileNotFoundError`** (exit 2 from CLI): missing master, library, or spec JSON.

## CLI

```bash
# Inject one slide_type
python3 .claude/skills/pptx_injector.py \
    --master /tmp/master.pptx \
    --library consulting-style-bold \
    --slide-type cover

# Inject every spec under templates/{lib}/pptx-specs/
python3 .claude/skills/pptx_injector.py \
    --master /tmp/master.pptx \
    --library consulting-style-bold \
    --all
```

The master is mutated in place. The CLI refuses to run if the master path or library directory is missing (exit 2). Re-running is idempotent.

## OOXML access discipline

Per the design doc §5.6, `python-pptx` `_element` / `oxml` access is isolated to `pptx_injector.py` and `pptx_oxml.py`. The injector touches `_element` only on `master.element` (to read/append `<p:sldLayoutIdLst>`) and `layout_part._blob` (to rewrite an annotated layout's body in place during idempotent re-injection). All other XML synthesis goes through `pptx_oxml`.

## Spec citations (ECMA-376)

- `<p:sldLayout>`: §19.3.1.39
- `<p:cSld>`: §19.3.1.16
- `<p:sldLayoutIdLst>` / `<p:sldLayoutId>`: §19.3.1.41 / §19.3.1.40
- `<p:ph type="pic">`: §19.3.1.36 (placeholder type "pic")
- `<p:extLst>`: §19.3.1.20 (slide-level)
- `<p:clrMapOvr>`: §19.3.1.7
- slideLayout relationship type: ECMA-376 part 2, OPC §10.4

## Related modules

- `pptx_oxml.py` — every XML helper this module composes
- `pptx_master_builder.py` — produces the input master
- `pptx_spec_extractor.py` — produces the input specs
- `pptx_populator.py` (Phase 5) — reads the augmented master + content.json, emits the final deck
