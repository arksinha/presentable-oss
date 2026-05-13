# Skill: template-creator

Generates a named HTML template library (`templates/{library}/`) from a
reference deck PDF (and optional logo files). Produces a manifest, CSS
tokens + shared styles, one HTML template per slide type, and a sample
render. Hands the result to `template-verifier` (when invoked from the
Producer flow) before returning control.

Canonical behavior spec lives at `specs/template-creator.md`. This file
is the runtime guide the Researcher / Producer / user reads when
invoking the skill. Helpers live in `.claude/skills/template_creator.py`.

## Invocation model

The skill has two layers:

1. **Deterministic Python helpers** in `.claude/skills/template_creator.py` —
   PDF rasterization, color clustering, manifest assembly, CSS token
   generation, template copy / adapt, sample render orchestration. All
   computable. No LLM calls.

2. **Vision and judgment performed by the driver** (Claude in the main
   session, or the Producer agent). The driver reads the rasterized
   page images via Claude Code's Read tool — that's the "vision-LLM"
   layer the spec calls for — and authors the visual spec (palette,
   typography, layout patterns) based on what it sees. The driver then
   passes that spec to the Python helpers, which generate the files.

This split avoids embedding a paid Anthropic API call inside a Python
script. The judgment-heavy step (read the deck, decide on the palette
and fonts) is done by the agent that already has vision capabilities.
The deterministic plumbing is scripted.

## Inputs

| Input | Required? | Path |
|---|---|---|
| Reference PDF | yes (in `from-reference` mode) | `presentations/{slug}/source/{deck}.pdf` or any path the user supplies |
| Logo files | optional | `templates-input/{library}/logos/*.{png,svg}` |
| Library name (slug) | yes | argument |
| Mode | default `from-reference` | `defaults` skips PDF analysis and uses the predefined neutral spec |

## Outputs

```
templates/{library-name}/
  manifest.json
  styles/
    tokens.css         — palette, typography, geometry, structural tokens
    base.css           — layout primitives, shared by all libraries
    components.css     — per-slide-type component styles
  templates/
    _base.html         — shared shell (section marker, page-body, footer)
    {slide-type}.html  — one per slide type declared in the manifest
  assets/
    logos/             — only when logos provided
    fonts/             — when custom fonts are self-hostable
  samples/
    content.json       — dummy content for every slide type
    sample.pdf         — rendered output
  creator-report.md    — what was detected, what defaults were used, what's uncertain
```

The slide-type set is **fixed** at the 12 declared in
`specs/slide-templates.md` (cover, mandate-restatement, workstream,
compare-2col, timeline, cross-cutting-insight, engagement-model, close,
proof-grid, stream-detail, phase-detail, section-break). The Creator
does not invent new slide types. If the reference deck has a layout
that doesn't map cleanly to one of the 12, that's a finding logged in
`creator-report.md`, not a new slide type.

## Process

### Step 1 — Rasterize the reference PDF

```python
from skills import template_creator as tc
images = tc.rasterize_pdf(pdf_path, out_dir, dpi=200)
# returns list of PNG paths, one per page
```

Requires `pdf2image` (Python) and `poppler` (system binary —
`pdftoppm` and `pdfinfo`). Both must be installed.

If the PDF has fewer than 5 pages, halt and escalate — the deck is too
short to extract reliable patterns.

### Step 2a — Implied-inputs detection (driver-side, pre-generation)

Before authoring the visual spec, the driver inspects the rasterized
reference for **implied inputs** — visual elements that would require
an external file from the user to faithfully reproduce. Examples:

- **Logos / wordmarks** that appear on every reference page (logo file
  needed)
- **Custom display fonts** the reference uses that aren't on Google
  Fonts (font file needed)
- **Photographic backgrounds** or **branded illustrations** (image
  files needed)

The driver records each implied input as:

```json
{"type": "logo", "description": "Wissen wordmark top-right on every page"}
```

The orchestrator (or the user invoking the Creator directly) calls
`tc.check_implied_inputs(implied_inputs, supplied_logos, supplied_fonts,
accept_omissions)` which returns:

- `{"action": "proceed", "missing": []}` — all implied inputs are
  covered by supplied files.
- `{"action": "escalate", "missing": [...], "reason": str}` — implied
  inputs aren't supplied AND `accept_omissions` is False. The
  orchestrator surfaces this to the user before any generation work.
- `{"action": "proceed_with_omission", "missing": [...]}` — user
  accepted the omission via `--accept-omissions`. The orchestrator
  records the omitted inputs in the spec under
  `intentionally_omitted_implied_inputs`, which `generate_manifest`
  persists to `manifest.metadata.intentionally_omitted_implied_inputs`
  for documentation. The Verifier's F5 Mode B / F7 fire as
  `user_action_required: true` WARNINGs against the omitted inputs,
  surfacing them in the user-action section of the verification report
  rather than the retry feed.

This handshake is **structural** — implied-input detection is what
prevents the Creator from silently generating a known-incomplete
library. Section markers, footers, and page numbers are NOT implied
inputs (the library renders them from text); the discriminator is
"would this require an external file to reproduce?"

### Step 2 — Visual analysis (driver-side)

The driver reads representative pages via the Read tool:

- Page 1 (cover) — establishes title typography, palette accents,
  logo placement
- 1–2 mid-deck content pages — establish body typography, structural
  conventions (section markers, footers, rules), grid
- Last page (close) — confirms close conventions, typically echoes
  cover

For each, the driver records:

- **Color palette.** 5–8 hex codes, classified by role: background,
  ink, ink-muted, primary accent, secondary accent (warm), structural
  rule, dark accent (for section breaks).
- **Typography.** Heading family classification (serif / sans /
  modern / humanist) + closest Google Fonts match. Body family same
  treatment. Note any small-caps or letter-spacing patterns.
- **Page geometry.** Aspect ratio (16:9, 16:10, 4:3), approximate
  margins (in % of page width), column count, gutter feel.
- **Structural elements.** Section marker style (top-left
  small-caps?), footer treatment, page numbering style, recurring
  rules / dividers, accent line patterns.
- **Logo placement.** If logos appear in the deck, where and how
  large.

The driver then calls `tc.extract_palette()` as a sanity-check on
its color picks — pure pixel-clustering, used to confirm or correct
the eyeballed palette.

### Step 3 — Logo handling

If logos provided:

- `tc.classify_logo(path)` returns `{aspect_ratio, dominant_color,
  is_dark_on_light, is_transparent}`
- The driver inspects the logo and decides placement
- Logo file copies are placed at
  `templates/{library}/assets/logos/{filename}`
- Manifest references logos via the `logo.variants` map per
  `specs/artifact-flow.md` schema

If no logo: the manifest's `logo` block is omitted entirely (the
existing schema makes it optional).

If logo variant missing for slide types that need both
light-on-dark and dark-on-light backgrounds: **escalate to the user**.
Do not silently substitute.

### Step 4 — Generate manifest and CSS tokens

```python
spec = {
    "name": "consulting-style-bold",
    "version": "0.1.0",
    "page_size": {"width_px": 1920, "height_px": 1080, "ratio": "16:9"},
    "palette": {
        "--color-bg": "#FAF7F2",
        "--color-ink": "#0E1626",
        "--color-accent": "#0E1626",
        # ...
    },
    "typography": {
        "heading_family": "Inter",
        "body_family": "Inter",
        "scale": {"h1": 56, "h2": 36, "h3": 24, "body": 18, ...},
    },
    "footer": {"left": "{client_name}", "center": "{deck_date}", "right": "{page_number}"},
}

tc.generate_manifest(spec, out_dir / "manifest.json")
tc.generate_tokens_css(spec, out_dir / "styles" / "tokens.css")
```

The manifest's `slide_types` map is **copied verbatim** from
`templates/consulting-serious/manifest.json` — same slide-type IDs,
same `field_contract` per type, same `requires_evidence` and
`requires_specificity` flags, same `template_file` paths. The
contract is a cross-library invariant; only the visual spec changes
per library.

### Step 5 — Generate HTML templates

```python
tc.copy_templates(
    src_library="consulting-serious",
    dst_library=library_name,
    overrides={  # optional CSS class adjustments
        # e.g., if the new library uses sans throughout and the
        # reference uses serif, the .heading class can be overridden
        # in components.css rather than per-template
    },
)
```

Templates are copied from `consulting-serious` because the field
contracts are identical. Visual differences are expressed in
`tokens.css` (palette, fonts) and `components.css` (component
styling). The HTML structure is library-invariant.

`base.css` is copied as-is — it carries layout primitives (page
frame, grid system, generic typography) that don't change between
libraries.

`components.css` is copied and **the driver edits it** to match the
visual language of the new library. Specific edits the driver should
make based on visual analysis:

- Heading font-family swap (if the new library uses a different
  heading family from `consulting-serious`'s Source Serif 4)
- Section-marker treatment (color, tracking, weight)
- Cover layout style (left-aligned vs centered, rule weight, etc.)
- Section-break background color and text treatment
- Accent rule and divider patterns

### Step 6 — Render sample and verify

```python
tc.copy_sample_content(library_name)  # copies dummy content from consulting-serious/samples/
tc.render_sample(library_name)  # invokes render.py
```

`samples/content.json` is copied from the consulting-serious sample
(adjusting only the `library` field). This tests that field
contracts are preserved AND gives the new library a real render to
inspect.

If the render fails, `creator-report.md` records the error and the
Creator escalates.

### Step 7 — Write creator-report.md

A short markdown report covering:

- What was detected (palette, fonts, structural patterns)
- What defaults were applied
- What was uncertain (escalations)
- What the sample render produced
- Visual-fidelity self-assessment (driver's read on whether the
  generated library actually looks like the reference)

## Escalation gates

The Creator escalates rather than silently proceeding when:

- **PDF < 5 pages.** Insufficient for pattern extraction.
- **Vision analysis low-confidence on font family.** Two close
  candidates with no clear signal — driver presents both.
- **Color palette ambiguous.** Two candidate primary accents with
  similar prevalence and no clear role-distinguishing pattern.
- **Logo variant missing.** One variant provided when both
  light-on-dark and dark-on-light are needed.
- **Slide type mapping ambiguous.** Reference has a layout that
  doesn't map to any of the 12 standard types.
- **Render failure.** Generated library produces broken renders.

Escalation messages should name what's ambiguous, propose 2–3
specific options, and ask the user to choose. Do not silently make
the wrong call.

## Defaults mode

`defaults` mode skips PDF analysis and uses a predefined neutral
visual spec (per `specs/template-creator.md`):

- Palette: near-black headline (#0B1220), deep-blue accent
  (#1F4B8C), neutral background (#FFFFFF), muted body (#3A4252),
  subtle rule (#D9DFE8)
- Typography: Inter for body, Source Serif for headings
- Grid: 12 columns, 24px gutter
- Footer: client name left, date center, page number right

## CLI

```bash
# Rasterize a PDF (driver uses this before doing visual analysis)
python3 .claude/skills/template_creator.py rasterize \
    --pdf presentations/{slug}/source/Wissen_CS_Acceleration_Deck.pdf \
    --out /tmp/wissen-pages --dpi 200

# Sanity-check palette extraction
python3 .claude/skills/template_creator.py palette \
    --images /tmp/wissen-pages --top 8

# Generate a library from a spec JSON file (the driver authors the spec
# based on visual analysis and saves it to a temp file)
python3 .claude/skills/template_creator.py generate \
    --spec /tmp/wissen-spec.json \
    --library consulting-style-bold \
    --src-library consulting-serious

# Render the sample
python3 .claude/skills/template_creator.py render-sample \
    --library consulting-style-bold
```

## Failure modes

- **Silent palette drift.** Picking "close enough" colors that don't
  match the reference. Use clustering with a tight tolerance and
  record the delta in the creator report.
- **Hallucinated layouts.** Producing slide types the reference
  doesn't actually use. The 12-type set is fixed; not every type has
  to look distinctly different from the reference library.
- **Web-loaded fonts.** v1 may rely on Google Fonts; long-term plan
  is to self-host. Note in `creator-report.md` if Google Fonts is
  used.
- **Logo variants confused.** Putting a monochrome-light variant on
  a light background. Tag variants explicitly; the manifest declares
  which variant each slide type uses.
- **Missing manifest fields.** Every slide type in the templates
  directory has a contract in the manifest. A template without a
  manifest entry is dead on arrival at the Producer.
- **Verifier loop.** If the Verifier (when invoked) keeps failing on
  the same check, retries won't help. After 2 attempts on the same
  failing check, escalate rather than retry.
