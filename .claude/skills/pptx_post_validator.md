# pptx_post_validator — methodology

Companion spec for `pptx_post_validator.py`. Mirrors the shape of
`post_render_validator.md` (the HTML/PDF sibling): same return contract,
same exit codes, same routing convention.

## What it checks

Eleven structural checks (P1-P11) on a populated `.pptx`. Each check
returns findings shaped like:

```json
{ "check": "P5", "status": "warning|error", "page": 3,
  "field": "ph[idx=100]", "detail": "...", "routes_to": "producer" }
```

| ID  | Name                       | Scope                                                      | Routes to |
|-----|----------------------------|------------------------------------------------------------|-----------|
| P1  | Layout coverage            | every page's `slide_type` resolves to an annotated layout  | producer  |
| P2  | Placeholder coverage       | every required field is bound on the layout's placeholders | producer  |
| P3  | Theme reference integrity  | no `<a:srgbClr>` literals in injected layout shapes (except literal-by-design tokens, see below) | producer  |
| P4  | Font reference integrity   | only `+mj-lt` / `+mn-lt` typefaces in injected layouts     | producer  |
| P5  | Auto-shrink applied        | every layout placeholder has `<a:bodyPr><a:normAutofit/>`  | producer  |
| P6  | Image-fit                  | image intrinsic aspect ≈ placeholder aspect (±2%)          | producer  |
| P7  | No orphan placeholders     | no slide-instance text contains `{{...}}` mustaches        | producer  |
| P8  | Object-list bounds         | `len(items) ≤ <pres:item-template max_items>`              | writer    |
| P9  | Embedded-font integrity    | theme major/minor fonts are in `<p:embeddedFontLst>`       | producer  |
| P10 | Theme color slots          | all 12 OOXML theme color slots populated                   | producer  |
| P11 | Annotated-layout round-trip| every `<pres:layout>` annotation parses cleanly            | producer  |

## What it does *not* check

- **Visual fidelity vs the PDF render.** Rasterizing the PPTX and the PDF and
  diff-ing pixels is brittle and noisy across PowerPoint versions, OS-rendered
  fonts, and chromium rendering quirks. The intent-spec contract is the
  bridge between renderers; we trust it. If pixels diverge, the HTML/PDF
  side flags it; the OOXML side enforces structure.
- **Final-on-screen rendering** by PowerPoint or Keynote or Google Slides.
  We have no emulator. Given valid OOXML and the trusted theme + autofit
  invariants, we assume the consumer renders it.
- **Font availability on a recipient's machine.** P9 reports embed status,
  but if a font is licensed unembeddable (fsType=12) the recipient must
  install the font themselves. Out of our reach.
- **Text overflow inside placeholders.** `<a:normAutofit/>` absorbs it;
  P5 confirms autofit is on. Fine-grained "did the text shrink to 11pt
  instead of 10pt" determinations require running PowerPoint, which we
  do not.
- **Slide-master mutations downstream of populate.** If a host opens the
  deck, edits the master, and re-saves, our annotations may be stripped
  or re-ordered. P11 catches the obvious case (missing slide_type) but
  cannot re-derive lost intent.

## OOXML elements scanned per check

Each P-check inspects a tightly bounded subtree of the deck's OOXML graph:

- **P1** — `<p:sldLayoutIdLst>` + each layout's `<p:cSld><p:extLst>` for
  `<pres:layout slide_type="...">`. Cross-references `content.json`'s
  `pages[].slide_type`.
- **P2** — each annotated layout's `<p:cSld><p:spTree>` for
  `<pres:bind path>` and `<pres:item-template binding>` annotations,
  cross-referenced with `manifest.slide_types[type].field_contract`'s
  `required` fields.
- **P3** — each annotated layout's `<p:spTree>` is recursively walked for
  `<a:srgbClr>` elements. Master placeholders (in `slideMaster1.xml`) are
  not scanned — they're allowed to carry literals.

  **Literal-by-design policy.** PPTX themes have a fixed budget of 12
  color slots (`bg1`, `tx1`, `bg2`, `tx2`, `accent1..6`, `hlink`,
  `folHlink`). A manifest may declare more `tokens.color` entries than
  there are slots. Tokens not present in `manifest.theme_mapping`'s
  `from_token` set fall through to literal `<a:srgbClr>` in the injected
  XML — PowerPoint will still respect the color but won't theme-edit it.
  P3 whitelists those literals when their hex matches such a token (case
  insensitive). Tokens that ARE mapped to a theme slot must always reach
  the XML as `<a:schemeClr>`; literals for those remain P3 errors.

  When `check_p3` is called without a manifest (defensive path), it falls
  back to strict mode — every literal is flagged. The orchestrator
  (`validate()`) always passes the manifest, so production runs use the
  literal-by-design policy.
- **P4** — same scope as P3 but searching `<a:latin typeface=...>`. Allowed
  values: `{+mj-lt, +mn-lt}`.
- **P5** — each annotated layout's `<p:cSld><p:spTree><p:sp>` with a
  `<p:nvSpPr><p:nvPr><p:ph>` placeholder element; the placeholder's
  `<p:txBody><a:bodyPr>` must have an `<a:normAutofit/>` child. Slide
  instances inherit `bodyPr` from the layout, so checking layouts is
  authoritative.
- **P6** — each slide's `<p:cSld><p:spTree><p:pic>`. The `<p:blipFill>`'s
  `<a:blip r:embed=...>` resolves to a relationship on the slide part,
  whose target part's blob is read via Pillow to extract intrinsic
  width × height. The placeholder rect comes from `<p:spPr><a:xfrm><a:ext>`.
  An explicit `<a:srcRect>` (any of l/r/t/b set) suppresses the warning —
  the designer asked for a crop.
- **P7** — every slide-instance shape with a `<p:txBody>`, regex-matched
  against `\{\{[^{}]+\}\}`. Includes inherited master placeholders that
  the populator rebuilt onto the slide; if any of those still carry the
  layout's exemplar mustache text, the populator missed a binding.
- **P8** — every annotated layout's `<pres:item-template binding max_items>`,
  cross-referenced with `content.json`'s `pages[].fields[<binding>]`
  list length.
- **P9** — `presentation.xml`'s `<p:embeddedFontLst>` typeface attributes
  vs the theme's `<a:fontScheme>` major/minor `<a:latin typeface>`.
- **P10** — `theme.xml`'s `<a:clrScheme>` slots: bg1, tx1, bg2, tx2,
  accent1-6, hlink, folHlink. Each must resolve to a hex via `<a:srgbClr>`
  or `<a:sysClr lastClr=...>`.
- **P11** — every layout's `<p:cSld><p:extLst>` for our annotation, then
  parsed via `pptx_oxml.parse_layout_annotation`.

## Routing rationale

Almost every check routes to the **producer**. The producer agent is
responsible for translating intent specs into valid OOXML; failures in P1
through P11 (excluding P8) are template-generation bugs.

P8 (object-list bounds) routes to the **writer**: the populator should
have halted on overflow, and the underlying cause is content authoring
(too many items in a list). Surfacing P8 here is a safety net — if it
fires, the populator's halt logic regressed or the content grew between
populator and post-validate phases.

P3, P4, P5, P11 are static layout properties (set once at injection time);
P1, P2 cross-reference layouts × content; P6, P7, P8 inspect slide instances.

## Why some checks are warnings, not errors

- **P6 image-fit** — a misfit image still renders, just with possible
  letterbox or stretch. The user may accept this for known-aspect content
  (logos, icons). Warning + `<a:srcRect>` opt-out.
- **P9 embedded-font integrity** — a recipient with the font installed
  locally will see correct rendering even without embedding; recipients
  without will see fallback. This is a deliverability concern, not a
  validity concern.

P3, P4, P5, P10 are errors: missing them produces decks that don't
respond to theme changes, can't auto-shrink overflow, or have incomplete
themes. P1, P2, P7, P8, P11 are errors: each indicates an upstream
contract was broken (intent spec, manifest, populator, or injector).

## Exit codes

- **0** — all checks pass; warnings allowed.
- **2** — config / IO error: missing content file, missing pptx, missing
  manifest, malformed JSON.
- **3** — one or more error-severity findings.

Same convention as `pre_render_validator` and `post_render_validator`.

## Usage from the producer agent

```bash
python3 .claude/skills/pptx_post_validator.py \
    --content presentations/{slug}/artifacts/content.json \
    --library consulting-style-bold \
    --pptx presentations/{slug}/deck.pptx \
    --augmented-master presentations/{slug}/artifacts/master-augmented.pptx \
    --out-json presentations/{slug}/artifacts/pptx-render-report.json \
    --out-md presentations/{slug}/artifacts/pptx-render-report.md
```

`--augmented-master` is optional. The populator-emitted deck contains the
augmented master's layouts (the populator opens the master and saves the
result with slides appended); pass the deck path for both flags when there
is no separate master file.

## Test pattern

Real fixtures via `test_pptx_post_validator.py`: build a real deck via
the existing pipeline, then mutate the OOXML in memory (re-zip with
modified parts) to introduce specific failures (strip a `<a:normAutofit/>`,
inject an `<a:srgbClr>`, replace a typeface, drop an annotation attribute).
This avoids checking in fixture decks while still exercising every
P-check against realistic OOXML.
