# Skill: post-render-validator

## Purpose
Deterministic layout checks on rendered HTML pages via Playwright DOM introspection. Catches overflow, boundary violations, font failures, and contrast issues that content-level validation cannot see. Runs against HTML before PDF concatenation — PDFs are harder to introspect.

## Invocation
- Called by Producer after Jinja renders HTML for all pages.
- Runs page by page; aggregates results before concatenating to PDF.

## Inputs
- List of HTML file paths (one per page)
- `templates/{active-library}/manifest.json` (for declared page size, grid, and tolerance values)
- A Playwright browser context

## Outputs
- Pass/fail boolean
- Failure list: `{page_number, check_id, element_selector, measured, allowed, route}`
- Appended to `presentations/{slug}/artifacts/render-report.md`

## Checks (run all pages, collect all failures)

### L1 — Container overflow
For every text block with a declared container (headline, body, bullet, caption), compare `scrollHeight` to `clientHeight` and `scrollWidth` to `clientWidth`. Report measured vs container dimensions.

Severity follows a three-tier noise-floor rule rather than a strict "any mismatch = fail":

| scroll/client delta | severity | effect |
|---|---|---|
| ≤ 8px | ignored | below the noise floor |
| 9–23px | warning | reported, pipeline continues |
| ≥ 24px | **error** | halts; routes to Writer |

**Rationale.** A literal "any overflow = fail" rule produces false positives on every serif heading in the current library. `scrollHeight` captures the natural ascender + descender height of the text's glyphs, which for display-size serifs like Source Serif 4 regularly exceeds the `line-height`-derived `clientHeight` by 4–10px. No clipping is visible in rendering — the overhang is absorbed by the surrounding layout — but the numeric mismatch is real. The noise floor discards this expected geometry; the error floor catches genuine "copy exceeds its container" overflow (a paragraph that busts its grid row, a caption that needs a third line the template wasn't shaped for).

**Calibration.** Thresholds are tuned against the `consulting-serious` library and Source Serif 4 / Inter metrics. Other fonts — particularly slabs, hand-written scripts, or variable-weight fonts at unusually high weight axes — may warrant re-calibration. When adding a new library, render its sample with known-good copy and tune `OVERFLOW_NOISE_PX` / `OVERFLOW_ERROR_PX` in `.claude/skills/post_render_validator.py` if the warning band fires on content that's actually fine.

**Route:** Writer (copy too long) — most common failure mode when the error tier trips.

### L2 — Page boundary
No rendered element bounding box extends past the declared page dimensions (from manifest). Use `getBoundingClientRect()` on every visible descendant; compare against page width and height.
**Route:** Producer (template bug) — copy fitting in containers but templates sized wrong.

### L3 — Grid alignment
Template declares a grid (column count, gutter). For each element declared as grid-bound, verify its left edge aligns within tolerance (default 2px) to a grid column. Reports drift in pixels.
**Route:** Producer (template bug).

### L4 — Image padding
Every `<img>` has a computed margin/padding meeting the minimum declared in the manifest. Typical: 8px minimum on all sides, except full-bleed images flagged `bleed: true`.
**Route:** Producer.

### L5 — Line count within expected range
For each text block with a `line_range: [min, max]` in the manifest, count rendered lines (via `getClientRects()` length on text nodes). Under min → body too thin. Over max → overflow caught here even if L1 misses it.
**Route:** Writer (if over), Writer or Architect (if under — page may not warrant the real estate).

### L6 — Fonts loaded correctly
`document.fonts.ready`, then iterate through required fonts from manifest. For each text element, compare `getComputedStyle(el).fontFamily` against the declared family. If the rendered family is a fallback (system, serif, sans-serif), fail.
**Route:** Producer (asset pipeline issue).

### L7 — Contrast
For each text element, compute background color (traverse ancestors if transparent) and foreground. Calculate WCAG relative luminance ratio. Fail if below 4.5:1 for body text, 3:1 for headlines ≥ 24px.
**Route:** Producer (template issue) or user decision (if the user's logo forces a low-contrast combination on a specific page — surface as a decision, not a silent pass).

## Logic flow
```
1. Launch Playwright, open each HTML page at the manifest's declared viewport (page size)
2. For each page:
   a. Wait for document.fonts.ready and a stability tick (100ms after load)
   b. Run L1–L7 via page.evaluate with DOM queries
   c. Collect failures with selector, measured, allowed
3. Close browser
4. Aggregate failures; return pass/fail
```

## Failure modes
- **Timing:** running checks before fonts load produces false positives. Always await `document.fonts.ready`.
- **Overflow false negatives from clipped `overflow: hidden`.** Text cut off silently is worse than overflow. Temporarily set `overflow: visible` during measurement, then restore.
- **Dynamic reflow.** If a template uses media queries that assume screen, the print viewport may behave unexpectedly. Use the manifest's declared page-size viewport.
- **Playwright headless differences.** Font rendering can differ slightly between headless and headed. Keep one canonical environment and document it.
- **Contrast check too strict on intentional low-contrast overlays.** Provide a per-element opt-out via template annotation rather than skipping the check globally.
- **No override in v1 for content-driven overflow.** If copy won't fit, Writer cuts it. Don't auto-shrink font sizes.

## Sibling validator: PPTX post-validator (P1–P11)

When the pipeline emits a `.pptx` (default-mode or BYO-mode), the
`pptx_post_validator.py` skill runs structural checks on the deck's
OOXML — same return shape, same exit codes (0/2/3), same routing
convention as L-checks above. Different scope:

- **L-checks** introspect the rendered HTML via Playwright (overflow,
  boundary, contrast, font load) — visual-layer concerns.
- **P-checks** introspect the deck's XML graph (layout coverage,
  placeholder bindings, theme references, autofit, image-fit, orphan
  prompts, embedded fonts, theme color slots, annotation round-trip)
  — structural-layer concerns.

The two are complementary. A deck can pass every P-check and still have
copy that overflows visually (autofit will absorb it; that's by design
for PPTX). Conversely, a deck can pass every L-check on the HTML side
and still ship broken OOXML if the producer skipped a binding or wrote
a literal hex into a layout. Run both gates when emitting both formats.

| ID  | Name                       | Routes to |
|-----|----------------------------|-----------|
| P1  | Layout coverage            | producer  |
| P2  | Placeholder coverage       | producer  |
| P3  | Theme reference integrity  | producer  |
| P4  | Font reference integrity   | producer  |
| P5  | Auto-shrink applied        | producer  |
| P6  | Image-fit                  | producer  |
| P7  | No orphan placeholders     | producer  |
| P8  | Object-list bounds         | writer    |
| P9  | Embedded-font integrity    | producer  |
| P10 | Theme color slots          | producer  |
| P11 | Annotated-layout round-trip| producer  |

See [`.claude/skills/pptx_post_validator.md`](../.claude/skills/pptx_post_validator.md)
for per-check methodology and the ECMA-376 citations. The full check
list and design rationale lives in
[`docs/superpowers/plans/2026-05-03-pptx-output.md`](../docs/superpowers/plans/2026-05-03-pptx-output.md)
§10.2.
