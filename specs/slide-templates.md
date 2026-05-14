# Slide Templates

The minimum set the hand-built reference library must support. Prompt 2 builds these; `template-creator` reproduces or adapts them per library. Every slide type has: structural elements, content field contract (what the Writer produces, what the Producer injects), and layout description. No HTML here — structural only.

Twelve types. The v1 set — workhorse structures for a thesis-led consulting pitch, without bloating the manifest.

---

## 1. `cover`

**Purpose:** The first impression. One claim, one client, one date, one firm mark.

**Structural elements:**
- Client name, prominent
- Deck title (derived from thesis one-liner, not the thesis verbatim)
- Subtitle (engagement descriptor, e.g., "Strategic assessment & path forward")
- Date
- Firm mark (bottom or opposite corner)
- Confidentiality tag (small, consistent with footer)
- Optional: client logo top-corner, if client brand asset provided and contrast clears

**Field contract (content.json → fields):**
- `title` — string, required, char_limit 80
- `subtitle` — string, optional, char_limit 80
- `client_name` — string, required (injected from meta)
- `deck_date` — date, required (injected from meta)
- `prepared_by` — string, optional (injected from meta)

**Layout:**
- 16:9 page, full-bleed
- Title vertically centered or anchored to one-third line
- No body text, no bullets
- Large negative space — the cover should feel restrained, not busy
- Firm mark in footer area, small-caps or wordmark

**Writer contract:** No body copy here. The title is the page.

---

## 2. `mandate-restatement`

**Purpose:** Restate what the client asked for, in the client's own words and frame. Signals "we heard you." Earns the right to argue.

**Structural elements:**
- Headline — a sharp one-liner of the ask
- Body — 2–4 sentences, the mandate as the client would frame it
- Pullquote — optional, verbatim from client if available
- Source attribution — e.g., "RFP §2.1, 2025-11-04"

**Field contract:**
- `headline` — string, required, char_limit 90
- `body` — paragraph, required, word_limit 80
- `pullquote` — string, optional, char_limit 240
- `pullquote_source` — string, optional
- `citation` — string, required, provenance-tagged

**Layout:**
- Headline top, left-aligned, generous leading
- Body below headline, constrained width (60–70ch)
- Optional pullquote right-column, offset
- Footer standard

**Writer contract:** Mandate is the client's, not ours. No softening, no reframe. If reframe is needed, that happens in a later page.

---

## 3. `workstream` (workstream / content page)

**Purpose:** The workhorse page. Makes a claim, supports it with evidence, carries the argument one beat forward.

**Structural elements:**
- Headline — one-sentence claim
- Body — the argument, 2–4 short paragraphs OR 3–5 bullets
- Evidence block — 1–3 citations, each tying to the research brief
- Optional: supporting visual (chart, matrix, diagram placeholder) — v1 may be text-only, visual support added later

**Field contract:**
- `headline` — string, required, char_limit 100
- `body` — paragraph or string_list, required, word_limit 120, line_range [6, 14]
- `visual` — optional, reserved for later

Evidence is carried at the page level in `content.json` (the `evidence` array), not as a field on this slide type. The manifest flag `requires_evidence: true` tells the pre-render-validator to check that the page-level array has at least one citation.

**Layout:**
- Two-zone: headline top, body + evidence below
- If body is paragraphs: single-column, constrained width
- If body is bullets: single-column, each bullet ≤ 2 lines rendered
- Evidence block styled smaller, right-aligned or footer-zone; the Producer injects it from the page-level `evidence` array
- Footer standard

**Writer contract:** Headline IS the claim — not a label ("Market context") but a sentence ("The SMB segment loses 3× more revenue to churn than enterprise"). Body supports. Evidence cites.

`requires_evidence: true`, `requires_specificity: true`.

---

## 4. `cross-cutting-insight`

**Purpose:** A page that stands above the workstream detail and names a pattern across the argument. The "zoom out" page. Usually one or two per deck.

**Structural elements:**
- Headline — the pattern
- Insight body — 2–3 sentences articulating the pattern
- 2–4 support points — not evidence rows, compressed references to workstream pages that illustrate the pattern

**Field contract:**
- `headline` — string, required, char_limit 100
- `insight_body` — paragraph, required, word_limit 80
- `support_points` — string_list, required, 2–4 items, each with an optional internal page reference (e.g., "see Page 4")

**Layout:**
- Headline prominent, larger than workstream headline
- Insight body centered or at anchor line
- Support points laid out as a row or 2×2 grid
- More negative space than workstream pages — this page signals "pause and notice"

**Writer contract:** Not a recap. Not a list. A named pattern the reader wouldn't have articulated on their own.

`requires_specificity: true`. Evidence cited implicitly via support points referencing other pages.

---

## 5. `engagement-model` (multi-phase)

**Purpose:** How we'd do the work. Phases, team, timing, deliverables. Answers "what does it look like if we say yes."

**Structural elements:**
- Headline — the engagement name or shape
- Phase blocks — typically 3–4 phases, each with: phase name, duration, key activities (bullets), deliverables (bullets)
- Team line — composition at a glance (e.g., "1 partner, 2 EMs, 3 associates — 6 FTE")
- Optional: timeline strip showing phases as time-boxed bars

**Field contract:**
- `headline` — string, required, char_limit 100
- `phases` — array, required, 2–5 items, each with:
  - `name` — string, required, char_limit 40
  - `duration` — string, required (e.g., "Weeks 1–4")
  - `activities` — string_list, required, 2–5 items
  - `deliverables` — string_list, required, 1–3 items
- `team_summary` — string, required, char_limit 120

**Layout:**
- Headline top
- Phase blocks as horizontal row (if ≤ 4 phases) or 2×2 grid (if 4)
- Each block is a named column with activities and deliverables stacked
- Team line below phase blocks, centered or right-aligned
- Footer standard

**Writer contract:** Duration is specific (weeks, not "phase 1"). Activities are verbs-first. Deliverables are nouns-first. No hype about the team.

`requires_specificity: true`.

---

## 6. `close`

**Purpose:** Ends with an ask. Not "thank you." Not credentials. A specific next step.

**Structural elements:**
- Headline — the ask, one sentence
- Body — 1–2 sentences framing the ask
- Next step block — explicit: what would need to happen, by when, by whom
- Firm mark (restrained)
- Optional: primary contact names

**Field contract:**
- `headline` — string, required, char_limit 100
- `body` — paragraph, required, word_limit 60
- `next_step` — string, required, char_limit 200
- `contact` — string, optional, char_limit 100

**Layout:**
- Visual echo of cover — same scale, same restraint
- Headline prominent
- Body compact below headline
- Next step called out, distinct from body
- Contact discreet if present
- Footer standard

**Writer contract:** The ask is specific. "Let's work together" is not an ask. "We'd like a 60-minute decision session with you and {CFO} by {date}" is. No hedging, no more-than-one caveat, no thanks.

`requires_specificity: true`.

---

## 7. `compare-2col`

**Purpose:** Side-by-side two-column comparison. Two things, meaningfully different, contrasted on one page.

**Structural elements:**
- Headline — the point of the comparison, one sentence
- Optional framing sentence above the columns
- Two equal columns, each with a label and body
- Footer standard

**Field contract:**
- `headline` — string, required, char_limit 100
- `framing` — paragraph, optional, word_limit 40
- `left_label` — string, required, char_limit 40
- `left_body` — paragraph or string_list, required, word_limit 80
- `right_label` — string, required, char_limit 40
- `right_body` — paragraph or string_list, required, word_limit 80

**Layout:**
- Headline top, full-width
- Optional framing sentence below headline, left-aligned, constrained width
- Two equal columns below, separated by a thin rule or a generous gutter
- Each column: label as sub-head, body below
- Footer standard

**Writer contract:** The two columns must actually contrast. If the left and right bodies could be swapped without loss of meaning, this is the wrong template — use `workstream`. Labels are nouns-forward ("Incumbent approach" / "Our approach"), not sentences.

`requires_specificity: true`.

---

## 8. `timeline`

**Purpose:** A sequential progression — milestones along a named spine. Dates, phases, or named events.

**Structural elements:**
- Headline — what's being sequenced and why
- Optional intro sentence
- 3–7 milestones, each with a period, a label, and an optional description
- Footer standard

**Field contract:**
- `headline` — string, required, char_limit 100
- `intro` — paragraph, optional, word_limit 40
- `milestones` — object_list, required, 3–7 items, each with:
  - `period` — string, required, char_limit 30
  - `label` — string, required, char_limit 60
  - `description` — paragraph, optional, word_limit 30

**Layout:**
- Headline top
- Optional intro below headline, constrained width
- Milestones:
  - ≤ 5 milestones: horizontal strip with periods anchored on a baseline, labels above, optional descriptions below
  - 6–7 milestones: vertical list, periods left-aligned, labels and descriptions stacked
- Footer standard

**Writer contract:** Periods are specific — "Q3 2025", "Weeks 1–4", "Post-close Day 30". Not "soon", "near-term", "eventually" — those are failure modes, not milestones. Labels are noun-forward event names ("Design freeze", "Wave 1 live"), not mini-sentences.

`requires_specificity: true`.

---

## 9. `proof-grid`

**Purpose:** A grid of 3–6 labeled tiles that names the shape of something complex at a glance — "our six workstreams", "four pillars of the diagnostic", "the three bets". Gives the reader a mental map before the detail pages arrive.

**Structural elements:**
- Headline — the framing claim or title
- Optional intro sentence below the headline
- 3–6 tiles, each with a small-caps category label, a serif heading, and supporting body text
- Optional closing strip at the bottom — a distinct band used for point-of-view commentary, a synthesis line, or a "what connects them" note

**Field contract:**
- `headline` — string, required, char_limit 120
- `intro` — paragraph, optional, word_limit 60
- `tiles` — object_list, required, 3–6 items, each with:
  - `label` — string, required, char_limit 30 (small-caps category tag, e.g., "STREAM 01")
  - `heading` — string, required, char_limit 60 (1–2 lines)
  - `body` — paragraph, required, word_limit 40 (2–4 lines)
- `closing_strip` — paragraph, optional, word_limit 60

**Layout:**
- Headline top, full-width
- Optional intro below headline, constrained width
- Tiles in a grid:
  - 3 tiles: single row of 3
  - 4 tiles: 2×2 or a single row of 4 (template picks based on body length)
  - 5 tiles: 3 + 2 balanced
  - 6 tiles: 2 rows of 3
- Each tile: small-caps label, serif heading below, body below that
- Tiles unified by thin rule separators or subtle background banding — not boxed cards
- Optional closing strip spans full width in a visually distinct band at the bottom

**Writer contract:** Labels are a tag system, not sentences ("STREAM 01", "PILLAR A", "CAPABILITY"). Headings are nouns or short noun phrases — the name of the thing, not a claim about it. Body is what the tile is, not a sales line. The closing strip is where a "so what" sentence lives if the deck needs one — otherwise omit.

`requires_specificity: true`.

---

## 10. `stream-detail`

**Purpose:** A full-page drill-down on a single workstream, pillar, or theme. Pairs known facts against a proposed lever, and surfaces open questions the engagement would answer.

**Structural elements:**
- Optional sub-section marker header (e.g., "06 / SIX STREAMS")
- Headline — the claim or positioning line for this stream
- Optional subhead — context-setting in a lighter weight
- Two labeled columns below:
  - Left column: a label and a bulleted/dashed list of known points ("WHAT WE KNOW TO VALIDATE")
  - Right column: a label and a paragraph of proposed action or position ("ACCELERATION LEVER")
- Optional questions list at the bottom — each item marked distinctively (e.g., "? {item}")

**Field contract:**
- `section_header` — string, optional, char_limit 40
- `headline` — string, required, char_limit 120
- `subhead` — paragraph, optional, word_limit 60
- `left_column_label` — string, required, char_limit 40
- `left_column_points` — string_list, required, 2–5 items
- `right_column_label` — string, required, char_limit 40
- `right_column_body` — paragraph, required, word_limit 80
- `questions` — string_list, optional, 2–5 items

**Layout:**
- Sub-section header in small caps, top-left, above the headline
- Headline prominent below the sub-section header
- Subhead below headline in a lighter weight, constrained width
- Two columns below — label in small caps with a thin rule, content below
- Questions list at the bottom in a visually distinct treatment (separated by a rule, each item prefixed with a marker like "?")

**Writer contract:** The left column is facts. Each bullet in `left_column_points` is the fact statement only — **no inline provenance tag**. Citations live in the page-level `evidence` array on this page (one entry per fact bullet that warrants citation, with `claim` matching the bullet text and `citation` carrying the provenance tag verbatim). The right column is position — active voice, one lever per page. Questions are real (they name what the engagement would resolve), not rhetorical. If there is nothing genuinely open, omit the questions block.

`requires_evidence: true`, `requires_specificity: true`.

---

## 11. `phase-detail`

**Purpose:** Zoomed-in view of a single engagement phase when the `engagement-model` overview isn't enough. Full-page treatment for one phase — who it engages, what the client gets, and the shape of the work.

**Structural elements:**
- Optional sub-section marker header
- Phase label — a large prominent tag (e.g., "PHASE 0")
- Phase name — the phase's title (e.g., "Acceleration Plan")
- Metadata block — 2–5 key/value pairs (Duration, Team, Cadence, Start) in a distinct visual area
- Two labeled bulleted columns below, in parallel:
  - Left: "WHO WE ENGAGE" — stakeholder groups, 2–6 items
  - Right: "WHAT THE CLIENT GETS" — outputs, 2–6 items

**Field contract:**
- `section_header` — string, optional, char_limit 40
- `phase_label` — string, required, char_limit 20
- `phase_name` — string, required, char_limit 60
- `metadata` — object_list, required, 2–5 items, each with:
  - `key` — string, required, char_limit 30
  - `value` — string, required, char_limit 60
- `left_column_label` — string, required, char_limit 40
- `left_column_points` — string_list, required, 2–6 items
- `right_column_label` — string, required, char_limit 40
- `right_column_points` — string_list, required, 2–6 items

**Layout:**
- Sub-section header small caps top-left
- Phase label as a large display element
- Phase name below the label in serif display weight
- Metadata block beneath — a bordered strip or vertical column, each row is key in small caps + value in body
- Two columns below metadata, each with a label in small caps and a bulleted list
- Bullets use a consistent marker — an arrow or dash

**Writer contract:** Metadata values are specific — durations in weeks, cadences as frequencies, teams as FTE counts. "Who we engage" names roles or functions, not individuals. "What the client gets" names artefacts, not outcomes ("Locked operating plan", not "clarity"). If the phase is still being scoped, this template is premature — go back to the engagement-model.

`requires_specificity: true`.

---

## 12. `section-break`

**Purpose:** A deliberate narrative pause between major sections of the deck. Full-bleed dark background, one focal point, minimum ornament. Signals "the argument has moved on" without narrating the move. Typically one or two per deck — too many dilutes the effect.

**Structural elements:**
- A short section number or part label at the top, in the library's warm accent
- A serif section title anchored toward the lower-middle of the page
- Optional single-sentence framing below the title
- Optional short list of preview items in the lower zone, quiet typography

**Field contract:**
- `section_number` — string, required, char_limit 20 (e.g., "PART TWO", "SECTION 03")
- `section_title` — string, required, char_limit 80
- `framing` — paragraph, optional, word_limit 40
- `preview_items` — string_list, optional, 2–5 items

**Layout:**
- Full-bleed background in the library's darkest accent tone (no letterboxing, no margin frame)
- All text in light tones (off-white primary, muted off-white secondary)
- Section number near the top in small caps with heavy letter-spacing, in the warm accent color
- Section title as a large serif heading (comparable in scale to the cover title), anchored toward the one-third-from-bottom line
- Framing line directly below the title, italic serif, constrained width
- Preview items in the lower zone as a short list, metadata-style small caps, muted
- No top-left section marker (this page *is* the section marker; a duplicate would be wrong)
- No footer (the footer is content-page furniture and would compete with the breath this page is meant to create)

**Writer contract:** Title is short — ideally 2–5 words. Framing is one sentence, no more. Preview items are nouns or noun phrases, not sentences. This page earns its place when the argument genuinely pivots; otherwise cut it.

`requires_specificity: false` — this is a structural page, not a content page.

---

## 13. `lead-with-aside`

**Purpose:** A content page where one argument carries the page and a short bullet list sits next to it as supporting context. The 2/3 + 1/3 split is the load-bearing visual cue: the lead body is the page's claim, the aside is "what to remember alongside it" (key takeaways, why-this-matters callouts, caveats). Use when a single argument needs reinforcement that wouldn't be a peer column — i.e., it shouldn't be a `compare-2col`, and the support isn't symmetric evidence the way a `proof-grid` would be.

**Structural elements:**
- Optional thin top strip — section header / kicker text, treated like `stream-detail`'s `section_header`
- Headline — the claim on the page
- Lead body (2/3 of the content width) — the argument itself, one or two paragraphs
- Aside (1/3 of the content width) — a short bullet list, optionally labeled

**Field contract:**
- `section_header` — string, optional, char_limit 40
- `headline` — string, required, char_limit 120
- `lead_body` — paragraph, required, word_limit 120
- `aside_label` — string, optional, char_limit 40 (e.g., "Why this leads", "Key takeaways")
- `aside_points` — string_list, required, 2–5 items

**Layout:**
- Section-header strip at the top in the standard section-marker style (uppercase, accent, small)
- Headline in the library's primary heading size, full content-width
- Two-column grid below: lead body left at 2fr, aside right at 1fr, with a comfortable column gap
- Aside is visually distinct from the lead — a left rule in the restrained library, a bordered card with accent-top in the bolder library
- No top section-marker chip when `section_header` is set (the chip is replaced by the strip)

**Writer contract:** The lead body is one argument, not a recap. The aside is not a duplicate of the lead — it is the "alongside" content that helps the reader hold the page in memory. Bullets should be self-contained phrases, not sentence fragments cut off mid-thought.

`requires_specificity: true`. `requires_evidence: false` — evidence belongs in `workstream` or `stream-detail`; this page argues from named claims, not from evidence rows.

---

## Cross-cutting contract rules

Every slide type's field contract must declare:
- `type` — value shape
- `required` — boolean
- Any applicable limits (`char_limit`, `word_limit`, `line_range`)

Validators consult the manifest; this spec describes intent. Manifests are authoritative for limits; tune limits per library.

## What this does not include (v1)

- Chart / data-viz templates (could be added as a `chart` slide type)
- 3-column compare page (the 2-column variant covers most pitch needs)
- Matrix / 2×2 (could be added as `matrix`)
- Quote / testimonial (not typical for a thesis-led pitch)

These are deliberate cuts to keep v1 tight. Expect additions once the pipeline works end-to-end. See `open-questions.md`.
