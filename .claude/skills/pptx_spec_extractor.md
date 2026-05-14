# pptx_spec_extractor

`pptx_spec_extractor.py` reverse-engineers a semantic intent spec from a
rendered slide. The spec is the bridge between our PDF-rendering HTML/CSS
templates and the PPTX injector: every text-frame, rect, image, and
object-list on the slide is captured with its bounding box and its
**token name** rather than its computed CSS literal. Two consumers — the
default-mode injector and the BYO-mode injector — read the same spec and
resolve tokens differently (manifest literal vs. host theme reference).

Design rationale: `docs/superpowers/specs/2026-05-03-pptx-output-design.md` §4.

## Pipeline

```
samples/content.json (slide_type page)
    +
templates/{lib}/templates/{slide_type}.html
    +
manifest.tokens
        │
        ▼
    Jinja render (1 page)        ← _render_sample_html
        │
        ▼
    Playwright HTML load + DOM walk    ← _walk_dom
        │  (visible elements only; computed style + bbox)
        ▼
    Reverse-resolvers              ← _resolve_color_to_token
                                     _resolve_font_to_token
                                     _resolve_size_to_token
        │
        ▼
    Shape grouping + object-list detection    ← extract_spec / _detect_object_lists
        │
        ▼
    Overrides deep-merge           ← _deep_merge_overrides
        │
        ▼
    templates/{lib}/pptx-specs/{slide_type}.json
```

## DOM walker contract

`_walk_dom(html, viewport)` runs a JS pass inside headless Chromium that
returns one entry per visible element with this shape:

```json
{
  "tag": "h1",
  "id": "",
  "classList": ["cover-title"],
  "text": "From $180M ...",
  "bbox": {"x": 120, "y": 651, "w": 1500, "h": 156},
  "computed": {
    "color": "rgb(26,26,26)",
    "backgroundColor": "rgba(0,0,0,0)",
    "font": {"family": "...", "size": "72px", "weight": "350", ...},
    "border": { ... },
    "opacity": "1", "display": "block", "position": "static",
    "zIndex": "auto", "gridTemplateColumns": ""
  }
}
```

Filters applied in JS (cheaper than a Python pass):

- `display: none` / `visibility: hidden` / `opacity: 0`
- zero-area bounding boxes
- text is attached only when the element is leaf-ish — no element
  children, or all element children are inline with no further nesting.
  This keeps each PPTX text frame aligned with one HTML text run.

The walker calls `page.evaluate("() => document.fonts.ready")` before
the DOM pass — without it, computed font-family readouts return the
fallback stack and resolver matches break.

## Reverse-resolvers

All three resolvers raise `UntokenizedValueError` when the literal can't
be matched. The error message carries the offending literal, the
closest token, and where applicable the perceptual delta — designed so
CSS-tokenization bugs surface where they live.

### `_resolve_color_to_token(css_value, manifest)`
- Accepts `rgb(R, G, B)`, `rgba(R, G, B, A)` (alpha ignored), or `#RRGGBB`.
- Exact hex match against `manifest.tokens.color` preferred.
- Falls back to perceptual ΔE (CIE76) within 2.0 — absorbs sub-px gamma
  drift in Chromium's computed-style readouts without taking a scipy
  dependency.

### `_resolve_font_to_token(css_value, manifest, *, class_hints=None)`
- Reads the **first** family in the CSS font-family stack
  (case-insensitively).
- When the manifest has multiple tokens pointing at the same family
  (e.g. `body` and `metadata` both → `Inter`), `class_hints` (the
  element's classList) tips the resolver: any of `section-marker`,
  `footer`, `metadata`, `label` substring matches → `metadata`. Else
  `body`.

### `_resolve_size_to_token(css_value, manifest, *, tol_pt=0.5)`
- Parses `'NNpx'`; converts via 1pt = 1.333 px (96/72).
- Snaps to the closest token in `manifest.tokens.size_pt` within
  ±0.5 pt.
- Returns `(token_name, canonical_pt)` — the canonical pt is from the
  manifest, not the raw division, so two readouts of the same intended
  size emit identical spec values.

> **Sizes stay CSS-derived.** Specs and overrides record the canonical
> CSS-derived `size_pt`, the same value the PDF pipeline renders. The
> injector applies `PPT_SIZE_SCALE = 1.0 / 1.5` at OOXML emit time to
> compensate for the engine difference (OOXML's wider default leading
> plus macOS-installed Inter / Source Serif 4 being wider than Chromium's
> hinted web variants at the same px). Never pre-scale a `size_pt` in a
> spec or overrides file — future template libraries inherit the
> compensation automatically. See `pptx_injector.md` § "Font-size scaling"
> for the full rationale.

## Shape grouping (`extract_spec`)

For each visible element, classified once:

| Element | → | Shape kind |
|---|---|---|
| `<img>` | → | `image` (geometry only) |
| Detected object-list container | → | `object-list` (children consumed) |
| Leaf-ish text, non-empty | → | `text-frame` |
| Opaque background, area ≥ 4 px² | → | `rect` |
| Otherwise | → | (skipped — structural container) |

`strict=True` (default) propagates `UntokenizedValueError` immediately on
the first unresolved literal. `strict=False` keeps going and stores
`None` alongside raw literals — useful only for hand debugging of a new
slide type before its overrides file is written.

## Object-list heuristic (`_detect_object_lists`)

A container is a repeating-tile shape when:

1. its computed `display` is `grid` or `flex`,
2. it has at least 2 direct children (not just descendants), and
3. those children share **identical classLists**.

The identical-classList rule (rather than "share at least one class")
filters out fixed-N composition patterns like the cover's meta-strip,
where a `.cover-meta-firm` modifier on the middle item disqualifies the
strip as a tile container despite the shared base class. True tile
containers (workstream `.tile`, phase-detail `.phase`) emit children
with stable classLists.

When detected, the parent is emitted as `object-list` and its inside
descendants are skipped. The shape's `layout`:

- `cols` from `gridTemplateColumns` track count; falls back to same-row
  child count when grid tracks aren't declared.
- `gap_px` from the bbox gap between adjacent same-row children.
- `max_items` set to the number of detected children in the sample.

The first child's shapes become `item_template`, with each rect_px
rebased so (0, 0) is the top-left of the cell.

## Overrides protocol

`templates/{lib}/pptx-specs/{slide_type}.overrides.json` deep-merges on
top of the extractor output at injection time:

- Mappings recurse — override keys win at any nesting depth.
- **Arrays are replaced wholesale** (not concatenated). The most common
  override is therefore a hand-curated `shapes` array carrying the
  corrections inline, since the merge can't surgically patch a single
  shape's field through array indices.

Use overrides for:

- one-off display sizes that legitimately don't belong as new manifest
  tokens (e.g. cover-title's 54 pt headline);
- mis-classifications the extractor can't fix automatically (rare —
  prefer pushing the discipline upstream into CSS or the heuristic).

The CLI logs `(overrides applied)` to stderr when a merge takes effect
so spec authors can audit drift.

## CLI

```
python3 .claude/skills/pptx_spec_extractor.py \
    --library consulting-style-bold \
    --slide-type cover \
    --out templates/consulting-style-bold/pptx-specs/cover.json

python3 .claude/skills/pptx_spec_extractor.py \
    --library consulting-style-bold --all
```

`--all` iterates every slide type declared in the library's manifest
and writes `templates/{lib}/pptx-specs/{slide_type}.json` for each.

`--no-strict` downgrades untokenized literals from halt to `null`
tokens — pair with an overrides file to keep extraction running while
the corrections are pending.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | success |
| 2 | config / IO error (bad library, missing sample, malformed JSON) |
| 3 | untokenized-value halt (strict mode) |

## Design constraints inherited from §4 of the design doc

- Every color and font in `templates/{lib}/styles/components.css` must
  resolve to a `manifest.tokens` entry. The extractor's strict mode is
  the enforcement mechanism for that discipline.
- The spec layer never carries literal hex codes or font names —
  injectors emit theme references, never srgbClr literals.
- Specs are reviewable artefacts checked into git; overrides are
  reviewable artefacts checked into git; both sit alongside the
  template they describe.
