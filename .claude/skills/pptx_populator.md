# pptx_populator

Methodology for `pptx_populator.py`. Companion to `pptx_master_builder.md`,
`pptx_injector.md`, `pptx_oxml.md`, and `pptx_spec_extractor.md`. Lives at
the end of the PPTX subsystem pipeline:

```
content.json + augmented master  →  pptx_populator.py  →  presentations/{slug}/deck.pptx
```

Design rationale: `docs/superpowers/specs/2026-05-03-pptx-output-design.md §6`.
Spec contract: `specs/pptx-renderer.md`.

## What it does

Walks `content.pages`, finds the matching slide layout in the augmented
master via the `<pres:layout slide_type=...>` annotation the injector
emits, calls `prs.slides.add_slide(layout)`, then for each placeholder
on the slide:

1. Looks up the layout's `<pres:bind path>` annotation by `<p:ph idx>`.
2. Resolves the binding path against `(page, meta)`.
3. Dispatches by typed-field shape:
   - `dict {"type":"image"}` → `populate_image`
   - `dict {"type":"table"}` → `populate_table`
   - `list` (with `<pres:item-template>` exemplar) → `populate_object_list`
   - `string` (or any scalar) → `populate_text_placeholder`
   - bare string into a `ph_type="pic"` slot → `populate_image`
4. Emits a heuristic text-fit warning if the run is likely to auto-shrink.

Then per-slide: `populate_footer` (confidentiality / page number / date)
and `populate_speaker_notes`.

## Binding resolution

Path forms accepted by `_resolve_binding`:
- `fields.X` → `page["fields"][X]`
- `page.X` → `page[X]` (e.g., `page.section_name`, `page.section_number`)
- `meta.X` → `meta[X]` (e.g., `meta.client_name`)

Missing keys silently resolve to `None` and the placeholder is skipped.
Empty strings are also skipped (the layout's binding marker text remains
visible — useful for "fill me" prompts in PowerPoint).

## Why python-pptx loses our annotations on slide creation

`prs.slides.add_slide(layout)` rebuilds layout placeholders into the slide
without copying our custom `<p:nvSpPr><p:nvPr><p:extLst>` entries. The
populator therefore reads bindings off the **layout** keyed by `<p:ph idx>`,
then matches against slide placeholders by the same idx. The injector
emits unique idxs starting at 100; master placeholders use 15-18.

Geometry is also stripped: slide-instance placeholders inherit `<a:xfrm>`
from the layout. `populate_image` and `populate_table` accept a
`fallback_rect_emu` derived from the layout's rect for this reason.

For object-list exemplars, the populator re-injects the
`<pres:item-template>` annotation onto the slide-instance shape before
calling `populate_object_list`, so the clone-and-substitute logic can
read its parameters.

## Object-list expansion

Each item becomes one cloned `<p:sp>`. Position is computed from
`(col, row)` against the exemplar's rect:

```
cell_w = (rect_w - (cols - 1) * gap) / cols
x = base_x + col * (cell_w + gap)
y = base_y + row * (cell_h + gap)
```

Item stringification (`_stringify_item`):
- `str` → unchanged
- `dict` → first of `label`, `text`, `value`, `title`; else `key=value` join
- otherwise `str(item)`

Per-child binding substitution (each cell's nested fields) lands when
Phase 7 fills in richer exemplars. For Phase 5 the exemplar carries one
text body and one `<a:t>` marker; the clone replaces that one text run.

If `len(items) > max_items`, raises `ObjectListOverflow` (routes to
**writer**: shorten the list).

## Typed-field dispatch

Mirrors `render.py`'s `render_field` filter: the populator accepts the
same dict shapes the producer hands the HTML renderer.

### Image

`{"type": "image", "path": "...", "alt": "..."}` or a plain string path.

- Relative paths resolve against `templates/{library}/assets/`.
- Absolute paths used as-is.
- Image bytes are embedded once per package via
  `SlidePart.get_or_add_image_part`, which dedupes by SHA-1 inside
  python-pptx. The populator additionally caches by absolute file path
  per-run to avoid re-reading bytes.
- Aspect mismatch >2% → center-cover crop via `<a:srcRect>`. Mirrors
  the existing post-render `L8 image-fit` policy.
- Missing assets raise `MissingAssetError` (routes to **producer**).

### Table

`{"type": "table", "headers": [...], "rows": [[...], ...], "column_widths"?: [...]}`

Builds a native `<p:graphicFrame>` wrapping `<a:tbl>`. Header row uses
`accent1` fill + bold. Body uses `tx1` text on transparent background.
Column widths default to equal split; widths in px (`<1e6`) are converted
to EMU.

## Text-fit (auto-shrink) warning policy

PowerPoint's `<a:bodyPr><a:normAutofit/>` is set on every text-frame the
injector emits — PowerPoint shrinks long text at presentation time. The
populator does **not** halt on overflow (locked design choice, spec §6.5).

Before substituting, `_text_fit_warning` estimates whether shrink will
engage based on `(chars, font_size_pt)`:

```
size_pt >= 24 and chars > 80    → WARN
size_pt >= 18 and chars > 200   → WARN
otherwise                       → no warning
```

The warning is appended to the populator's `warnings` list and surfaced
via the return value:
`WARN: text-fit likely shrunk on page {N} field {path}`. The Coordinator
or producer can reroute to **writer** to shorten copy.

## Footer / page number / date

The default master places these in idx 15 (`ftr`), 16 (`sldNum`), and 17
(`dt`). python-pptx does not auto-inherit master-only placeholders into
new slides. `populate_footer` therefore:

1. Tries to update an inherited slide-instance copy first (set its text).
2. If absent, clones the master's placeholder shape into the slide's
   spTree with the override text baked in. This works reliably across
   PowerPoint, Keynote, and Google Slides.

Date strings in ISO format (`2026-04-30`) format to `April 30, 2026`,
matching `render.py`'s `format_date` Jinja filter.

## Halt classes

| Exception            | Routes to | Recovery                                              |
|----------------------|-----------|-------------------------------------------------------|
| `LayoutMissingError` | producer  | Inject the missing layout via `pptx_injector` first.  |
| `ObjectListOverflow` | writer    | Shorten the list to ≤ `max_items`.                    |
| `MissingAssetError`  | producer  | Fix the path or place the asset under `assets/`.      |

All halt-class exceptions exit the CLI with code 3. Schema or IO
problems exit 2. Success exits 0 (warnings printed but non-fatal).

## CLI

```bash
python3 .claude/skills/pptx_populator.py \
    --master <augmented.pptx> \
    --content <content.json> \
    --library <library_name> \
    --out <deck.pptx>
```

The CLI prints any warnings to stdout and exits 0. Halt-class
exceptions print `halt: <message>` to stderr and exit 3.

## What this module does NOT do

- No content validation. The pre-render validator (`pre_render_validator.py`)
  runs first; the populator assumes its halt-class checks have already
  passed. Banned-word checks, headline-limit checks, evidence-presence
  checks all happen upstream.
- No theme resolution. The injector and master_builder bake theme refs
  (`+mj-lt`, `accent1`, etc.) into the layout's runs. The populator
  preserves them by editing only `<a:t>` text.
- No HTML / Jinja rendering. The populator never imports `render.py`.
  Typed-field dispatch is parallel: same shape, different output target.
- No master mutation. The populator only writes to `out_path`; the
  augmented master is read-only.

## Test fixtures

`tests/fixtures` does not exist; tests use a synthetic spec inline in
`test_pptx_populator.py`. The synthetic spec covers:
- placeholder text-frame (with + without `transform: uppercase`)
- object-list exemplar with cols=3, max_items=6
- image placeholder
- text-frame placeholder for use as a stand-in table target

Tests use python-pptx to inspect the output XML for substitution,
clone counts, embedded image rels, and table structure.
