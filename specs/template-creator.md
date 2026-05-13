# Skill: template-creator

## Purpose
Generates a named HTML template library from a reference deck PDF (and optional logo files). Produces templates, a shared CSS file, a manifest, and a sample render. Hands the result to the `template-verifier` skill before returning control.

## Note on skill vs agent
I'd argue this sits on the edge of skill vs agent — visual analysis from a reference deck is judgment-heavy. Keeping it as a skill is defensible if the logic is tightly specified (below) and the Verifier catches bad output. Calling this out in `open-questions.md`.

## Invocation
- Called by Producer when `templates/` is empty or when the user explicitly requests a new library.
- Can also be invoked standalone by the user.

## Inputs
- Reference deck: `templates-input/{library-name}/reference.pdf` (required, unless "defaults" mode)
- Logo files: `templates-input/{library-name}/logos/*.{png,svg}` (optional, zero or more)
- Library name (string, slug)
- Mode: `from-reference` (default) | `defaults` (no reference, produce a neutral consulting library)

## Outputs
- `templates/{library-name}/templates/*.html.j2` — one per slide type
- `templates/{library-name}/styles/base.css` — shared styles
- `templates/{library-name}/assets/` — logos, fonts (self-hosted), any image assets
- `templates/{library-name}/manifest.json` — see `specs/artifact-flow.md` for schema
- `templates/{library-name}/sample/deck.pdf` — rendered sample with dummy content
- `templates/{library-name}/creator-report.md` — what was detected, what defaults were used, what's uncertain

## Logic flow

### Step 1: Ingest reference deck
- Convert each page of `reference.pdf` to a PNG at 200 DPI using `pdf2image` or equivalent
- Write images to a working dir; do not persist as template assets
- If `defaults` mode, skip to Step 3 with a predefined visual spec (see "Defaults mode" below)

### Step 2: Analyze visual language
Run vision analysis on the rendered page images to extract:
- **Color palette:** sample dominant colors; cluster; identify primary, secondary, neutral, accent. Record as hex values. Cap at 6.
- **Typography style:** infer a font family character (humanist sans, geometric sans, modern serif, slab, etc.) and a scale (heading vs body size ratio). Map to a specific self-hostable font (e.g., Inter, Source Sans, Crimson). Record intended vs. chosen.
- **Grid:** detect column count and gutter by analyzing element alignment on pages with multiple blocks. Default to 12-column if unclear.
- **Recurring slide layouts:** cluster pages into structural types. Minimum types to produce are declared in `specs/slide-templates.md`.
- **Structural elements:** page footer content, page numbers, header bars, logo placements, confidentiality marks.
- **Logo placement:** where the reference deck places its own logo on each layout.

### Step 3: Process logos (if provided)
- Validate files: load each, record dimensions, format, transparency
- Classify variants where multiple logos exist: mark, wordmark, horizontal lockup, vertical lockup, monochrome-light, monochrome-dark. Use filename heuristics first (e.g., `*-mono.svg`), dimensions second (aspect ratio), vision third.
- Detect whether logo has a clear-space requirement (heuristic: halve the x-height or use a stated rule if found in a brand guidelines file)
- Integrate as design tokens: `--logo-primary`, `--logo-mono-light`, `--logo-mono-dark`, each with a declared aspect ratio and clear-space

**Logo handling modes:**
- Reference deck + logos: place logos using the reference's placement pattern, scaled proportionally to the declared logo aspect ratio
- Reference deck only: use the reference's rendered logo placement as-is (logo is baked into templates as a path reference)
- Logos only (no reference): consulting-deck defaults — small logo bottom-left on every page except cover, larger logo top-right on cover. Footer carries wordmark.
- Neither: consulting-deck defaults with no logo block; leave a configurable `--logo-url` CSS variable that resolves to nothing.

**Contrast handling:** If the chosen logo-on-background combination fails WCAG contrast, flag in `creator-report.md` — do not silently pick a different logo variant. User decides.

### Step 4: Generate templates
For each required slide type (per `specs/slide-templates.md`):
- Emit `{slide-type}.html.j2` with Jinja placeholders bound to the field contract declared in the manifest
- Each template references `../styles/base.css` and `../assets/`
- Use CSS custom properties for all design tokens (colors, type scale, spacing, logo URLs)

### Step 5: Emit shared CSS and manifest
- `base.css` holds design tokens as custom properties, typography scale, reset, grid definitions, footer rules, logo rules
- `manifest.json` declares per-slide-type: field contract, headline char limit, body word limit, line ranges, requires_evidence, requires_specificity, page size, grid columns

### Step 6: Render sample deck
- Use `sample-content.json` (shipped with this skill) with dummy content for every slide type
- Render via the same Jinja → Playwright → PDF pipeline the Producer uses
- Save as `sample/deck.pdf`

### Step 7: Invoke Template Verifier
- Call `template-verifier` skill with the library path and reference PDF
- Receive layered verdict
- If fail, consume the structured feedback report and retry (up to 3 attempts)
- If still failing after 3, write `creator-report.md` with what was tried and escalate to user

## Defaults mode (no reference deck)
Predefined visual spec:
- Palette: near-black headline (#0B1220), deep-blue accent (#1F4B8C), neutral background (#FFFFFF), muted body (#3A4252), subtle rule (#D9DFE8)
- Type: Inter for body, Inter or Source Serif for headlines (configurable)
- Grid: 12 columns, 16px gutter
- Footer: client name left, date center, page number right, confidentiality mark small-caps under page number
- Logo block: empty unless provided

## Failure modes
- **Silent palette drift.** Picking "close enough" colors that don't match the reference. Use clustering with a tight tolerance and record the delta in the creator report.
- **Hallucinated layouts.** Producing slide types the reference doesn't actually use. Cap at the minimum required set plus any layouts clearly present in the reference.
- **Web-loaded fonts.** Do not depend on external font CDNs. Self-host in `assets/fonts/`.
- **Logo variants confused.** Putting the monochrome-light variant on a light background. Tag variants explicitly; the manifest declares which variant each slide type uses.
- **Missing manifest fields.** Every slide type in the templates directory has a contract in the manifest. A template without a manifest entry is dead on arrival at the Producer.
- **Verifier loop.** If the Verifier keeps failing on the same check, retries won't help. After 2 attempts on the same failing check, escalate rather than retry.
