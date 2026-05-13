# Artifact Flow

Traces data from `presentations/{slug}/source/` (and the repo-root `./source/` for shared firm-level files) to `presentations/{slug}/deck.pdf`. Every artifact is produced by exactly one agent; downstream agents treat upstream artifacts as read-only unless the pipeline explicitly loops back.

## Archetype layer

Before any agent runs, the Coordinator selects an **archetype** from `archetypes/{id}.json` (see [`specs/archetypes.md`](./archetypes.md)) and writes its id into `presentations/{slug}/artifacts/.state.json` under the key `archetype`. Every agent and both validators read this archetype and apply its `pipeline.agents`, `voice`, `structure`, and `validators` overlays. Archetypes are how a single agent kernel serves 15 corporate deck use cases (proposal, company-intro, board, status review, postmortem, ...) without per-archetype prompt forks.

Resolution: callers use `.claude/skills/archetype_loader.py` (`load_for_pitch(slug)` / `load_archetype(id)` / `list_archetypes()`). If `.state.json` is missing the `archetype` key (legacy in-flight pitches), the loader defaults to `client-proposal`, which encodes the original pre-archetype behavior.

## End-to-end flow

```
archetypes/{id}.json                       presentations/{slug}/artifacts/.state.json
   │                                                      ▲
   └─ Coordinator selects ────────────────────────────────┘
                                                          │
                                                          ▼ read by every agent + validator
./source/*                                    (shared firm files, read by every pitch)
presentations/{slug}/source/*                 (pitch-specific user input)
   │
   ▼
Researcher  ──────────────► presentations/{slug}/artifacts/research-brief.md         (archetype-agnostic)
            (optional)  ──► presentations/{slug}/artifacts/company-research.md
   │
   ▼
Strategist  ──────────────► presentations/{slug}/artifacts/thesis.md                 (skipped by some archetypes)
   │
   ▼
Architect   ──────────────► presentations/{slug}/artifacts/outline.md + presentations/{slug}/artifacts/outline.json
   │                        (reads templates/{active}/manifest.json
   │                         AND archetype.structure.required_sequence)
   ▼
Writer      ──────────────► presentations/{slug}/artifacts/copy/page-{nn}-{slug}.md
            ──────────────► presentations/{slug}/artifacts/copy-full.md              (voice register from archetype)
   │
   ▼
Critic      ──────────────► presentations/{slug}/artifacts/critic-report.md          (skipped by some archetypes)
   │                        (evidence routing per archetype)
   ▼ (remediation loops back to Writer / Architect / Strategist / Researcher as routed)
   │
Producer    ──────────────► presentations/{slug}/artifacts/content.json
            ──────────────► presentations/{slug}/artifacts/master-augmented.pptx
            ──────────────► presentations/{slug}/artifacts/render-report.md
            ──────────────► presentations/{slug}/artifacts/pptx-render-report.md
            ──────────────► presentations/{slug}/deck.pdf
            ──────────────► presentations/{slug}/deck.pptx
            (BYO mode)  ──► presentations/{slug}/artifacts/byo-audit-report.md
                        ──► presentations/{slug}/artifacts/style-mapping.json
```

Render invocation (the orchestrator handles both formats in one call):

```
python3 render.py \
  --content presentations/{slug}/artifacts/content.json \
  --library {lib} \
  --output presentations/{slug}/deck.pdf \
  --pptx presentations/{slug}/deck.pptx \
  --artifacts-dir presentations/{slug}/artifacts \
  [--master presentations/{slug}/source/master.pptx [--remap]]
```

`--master` opts into BYO mode (host master.pptx must exist). `--remap`
forces re-prompting the style mapper, ignoring any saved mapping.

## Artifact details

### `presentations/{slug}/artifacts/research-brief.md`
- **Produced by:** Researcher
- **Format:** markdown
- **Required sections:**
  - `# Research brief — {client-name}` (H1)
  - `## Mode` — dump-led / conversation-led / hybrid
  - `## Coverage` — per-block table: Block | Status (Covered/Partial/Missing/N-A) | Notes
  - `## Block 1: Client` through `## Block 6: Constraints` — each section contains facts as bullets, every bullet ending in a provenance tag
  - `## Block 7: User's Gut` — only if user opted in
  - `## Unverified` — facts that surfaced but couldn't be tagged
  - `## Open gaps` — named gaps the Strategist should know about
- **Provenance tag format:** see [`specs/provenance-format.md`](./provenance-format.md) — that file is the canonical source for the five tag types (`[user-stated]`, `[user-inferred]`, `[user-gut]`, `[from-file:]`, `[from-web:]`) and the regex validators use. Do not duplicate the format here.
- **Consumed by:** Strategist (primary input), Architect (secondary — evidence requirements), Writer (citations), Critic (trace-back)

### `presentations/{slug}/artifacts/company-research.md`
- **Produced by:** Researcher via `web-research` skill
- **Format:** markdown, grouped by category (the six from `web-research.md`)
- **Required per category section:**
  - Summary paragraph (what was found, or "no material findings")
  - Bulleted facts with `[from-web: …]` tags
  - "Verbatim passages" subsection with quoted source text mapped to each fact
- **Consumed by:** Strategist, Writer (for citations)

### `presentations/{slug}/artifacts/thesis.md`
- **Produced by:** Strategist
- **Format:** markdown per the Strategist spec (Claim / Why it wins / What has to be true / How the deck will argue it / Known risks / Locked)
- **Consumed by:** Architect, Writer, Critic

### `presentations/{slug}/artifacts/outline.md`
- **Produced by:** Architect
- **Format:** markdown
- **Required sections:**
  - Deck shape + rationale
  - Thesis arc (one-line)
  - Page list, each page as a block: `Page {n}`, `Slide type`, `Claim`, `Required content`, `Required evidence`, `Serves thesis by`
  - Page count with rationale
- **Consumed by:** Writer, Critic, Producer

### `presentations/{slug}/artifacts/outline.json`

Machine-readable companion to `outline.md`. Same content, structured
for downstream consumption (the ASCII preview skill, future automation).
Architect writes both files in the same pass and keeps them in sync.

```json
{
  "deck_shape": "diagnosis-led",
  "library": "consulting-style-bold",
  "pages": [
    {
      "page_number": 1,
      "slide_type": "cover",
      "claim": "Front-office acceleration, proven in a live build.",
      "section_number": 1,
      "section_name": "Cover",
      "fields_planned": ["title", "subtitle"],
      "evidence_plan": []
    },
    {
      "page_number": 13,
      "slide_type": "proof-grid",
      "claim": "Three productized capabilities our practice runs today.",
      "section_number": 2,
      "section_name": "AI CoE",
      "fields_planned": ["headline", "intro", "tiles", "closing_strip"],
      "evidence_plan": [
        {
          "claim": "Document extractor — packaged accelerator.",
          "tag": "[user-stated]"
        }
      ]
    }
  ]
}
```

Required keys: `deck_shape`, `library`, `pages`. Each page entry
requires `page_number`, `slide_type`, `claim`, `fields_planned`.
Optional: `section_number`, `section_name`, `evidence_plan`, `kicker`.

The pre-render validator does not consume this file (it consumes
`content.json`). It exists solely for tooling that operates before
Writer drafts copy.

### `presentations/{slug}/artifacts/copy/page-{nn}-{slug}.md`
- **Produced by:** Writer
- **Format:** markdown with YAML frontmatter. **All field data lives in the frontmatter.** The markdown body below the closing `---` is a human-readable preview only and is **not parsed** by the Producer.
- **Frontmatter:**
  - `page_number: {n}` — integer, 1-indexed
  - `slide_type: {type}` — must match a key in the active library manifest
  - `slug: {kebab-slug}` — echoes the filename slug
  - `approved: {bool}` — Producer refuses to render unless `true`
  - `approved_at: {ISO-8601 timestamp}` — populated on user approval
  - `section_number: {n}` — optional
  - `section_name: {string}` — optional
  - `fields: { ... }` — a nested mapping containing every field declared in the slide type's manifest contract. Leaf values are typed per the contract (`string`, `paragraph` → multi-line scalar, `string_list` → YAML sequence, `object_list` → YAML sequence of mappings). **Field content carries claim text only — provenance tags do not appear inline within field values.** All citations live in the page-level `evidence` array (see below) using the provenance-tag format defined in [`specs/provenance-format.md`](./provenance-format.md). The pre-render-validator's C5 check reads the page-level array; field content is not scanned for tags.
  - `evidence: [ ... ]` — page-level evidence array per the `content.json` schema. Each entry has `claim` and `citation`. **This array is the single source of truth for citations on a page.** For slide types whose `requires_evidence` flag is `true` in the manifest (e.g., `workstream`, `stream-detail`), this array must be non-empty. The Writer pairs each citation entry with its supporting field content by matching `claim` text to the relevant bullet (in a `string_list`-typed field) or paragraph passage; the renderer surfaces citations in the page's evidence block, not inline within the field text.
  - `speaker_notes: {string}` — optional, multi-line. Free prose the
    Writer wants the deliverer to read (talk track, transitions,
    nuances). Rendered into the PPTX `notesSlide` part by the populator
    (`populate_speaker_notes`). The PDF render ignores it. Empty/absent
    → no notesSlide is emitted. Plain text only — no markdown formatting
    is preserved across the PPTX boundary.
- **Body (below the second `---`):** free markdown, human-readable only. Typical content is a rendering of the same field values for review; **the Producer does not parse this body**. Writers may omit it entirely.
- **Consumed by:** Critic (reads both frontmatter and body for readable review), Producer (reads frontmatter via `yaml.safe_load` only).

**Why YAML frontmatter instead of markdown sections.** An earlier draft of this spec had each field as its own `## field_name` section in the markdown body. That round-trips cleanly for simple string and paragraph fields but is fragile for `object_list` fields (e.g., `tiles`, `milestones`, `phases`, `metadata`) where each item is itself a mapping of sub-fields. Expressing those in markdown either needs embedded YAML code-fences or a custom dialect that a parser has to special-case. YAML in frontmatter handles nested structures natively, has a canonical parser (`yaml.safe_load`), and the markdown body remains free for human-readable use without serving double duty as a data carrier.

**Example.** A simplified workstream page:

```markdown
---
page_number: 3
slide_type: workstream
slug: where-to-play
approved: true
approved_at: "2026-04-20T14:22:00Z"
section_number: 2
section_name: Where to play
fields:
  headline: "Mid-market is the growth engine, not enterprise — the gap widens on retention."
  body: |
    The story the CRO tells is straightforward: enterprise deals are larger,
    so enterprise compounds faster. The math only works if you look at new ARR.

    Layer in net retention, expansion velocity, and CAC and the picture inverts.
evidence:
  - claim: "Mid-market NDR ran 127% versus enterprise 108% in FY25."
    citation: "[from-file: halcyon-fy25-board-pack.pdf · p.14]"
  - claim: "Enterprise CAC grew 41% YoY while mid-market CAC grew 6%."
    citation: "[from-file: halcyon-gtm-metrics-q4.xlsx · tab: CAC]"
---

# Page 3 — Where to play

**Mid-market is the growth engine, not enterprise — the gap widens on retention.**

The story the CRO tells is straightforward: enterprise deals are larger, so
enterprise compounds faster. The math only works if you look at new ARR.

Layer in net retention, expansion velocity, and CAC and the picture inverts.

_(human preview — not parsed)_
```

An `object_list` field follows the same pattern with nested sequences:

```yaml
fields:
  tiles:
    - label: "STREAM 01"
      heading: "Segment cut"
      body: "Redraw account ownership between mid-market and enterprise…"
    - label: "STREAM 02"
      heading: "Quota & comp"
      body: "Rebuild plans around expansion ARR, not only new logos…"
```

### `presentations/{slug}/artifacts/copy-full.md`
- **Produced by:** Writer (assembled view)
- **Format:** concatenation of all `page-*.md` with page breaks; read-only for the Critic
- **Consumed by:** Critic

### `presentations/{slug}/artifacts/critic-report.md`
- **Produced by:** Critic
- **Format:** per Critic spec (Summary / Checks run / Findings with routes)
- **Consumed by:** Writer / Architect / Strategist / Researcher (depending on route); Producer checks that all findings are resolved or deferred before rendering

### `presentations/{slug}/artifacts/content.json`
- **Produced by:** Producer
- **Format:** JSON, one object per page, in outline order
- **Schema:** see below
- **Consumed by:** Jinja rendering, pre-render-validator

### `presentations/{slug}/artifacts/render-report.md`
- **Produced by:** Producer (orchestrator writes the baseline; Producer
  augments with validator outcomes)
- **Format:** markdown; combined PDF + PPTX status, library used, page
  count, output paths, validator findings
- **Consumed by:** user

### `presentations/{slug}/artifacts/master-augmented.pptx`
- **Produced by:** Producer (via `pptx_master_builder` in default mode
  or copy-of-user-master + `pptx_injector` in BYO mode)
- **Format:** OOXML `.pptx`. Slide-master-only file with all 12
  annotated layouts injected.
- **Consumed by:** the populator (loads it, appends slides) and the
  PPTX post-validator (reads the layouts and theme).

### `presentations/{slug}/artifacts/byo-audit-report.md` (BYO mode only)
- **Produced by:** `pptx_byo_audit` (called by the orchestrator before
  injection)
- **Format:** markdown; pass/fail per audit check (12 color slots,
  font scheme, fsType, single master, aspect ratio, theme present,
  file integrity)
- **Consumed by:** user (audit failures route to user; halt 8)

### `presentations/{slug}/artifacts/style-mapping.json` (BYO mode only)
- **Produced by:** `pptx_style_mapper` (proposed table; user accepts /
  edits)
- **Format:** JSON list of mapping rows: `{token, theme_slot,
  delta_e, confidence, source}`
- **Consumed by:** the BYO resolver in `pptx_injector` (translates
  manifest tokens to host theme slots when emitting layout XML)

### `presentations/{slug}/artifacts/pptx-render-report.md`
- **Produced by:** `pptx_post_validator` (P1-P11 checks)
- **Format:** markdown; routed findings per P-check
- **Consumed by:** user; producer (for re-render); writer (P8)

### `presentations/{slug}/deck.pdf`
- **Produced by:** Producer (PDF flow)
- **Format:** PDF
- **Consumed by:** user

### `presentations/{slug}/deck.pptx`
- **Produced by:** Producer (PPTX flow)
- **Format:** OOXML `.pptx`
- **Consumed by:** user

## `content.json` schema

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "required": ["library", "meta", "pages"],
  "properties": {
    "library": { "type": "string", "description": "Name of the active template library" },
    "meta": {
      "type": "object",
      "required": ["client_name", "deck_date", "confidentiality"],
      "properties": {
        "client_name": { "type": "string" },
        "deck_date": { "type": "string", "format": "date" },
        "confidentiality": { "type": "string", "enum": ["Confidential", "Private & Confidential", "Strictly Private & Confidential", "Public"] },
        "prepared_by": { "type": "string" },
        "firm_name": { "type": "string", "description": "The consulting firm producing the deck; used in the footer. Falls back to prepared_by when absent." }
      }
    },
    "pages": {
      "type": "array",
      "minItems": 1,
      "items": {
        "type": "object",
        "required": ["page_number", "slide_type", "fields"],
        "properties": {
          "page_number": { "type": "integer", "minimum": 1 },
          "slide_type": { "type": "string", "description": "Must match a key in the library manifest" },
          "slug": { "type": "string" },
          "section_number": { "type": "integer", "minimum": 1, "description": "Section the page belongs to; rendered in the top-left section marker on templates that show one." },
          "section_name": { "type": "string", "description": "Display name for the section (e.g., 'Where to play'). Rendered upper-cased in the section marker." },
          "fields": {
            "type": "object",
            "description": "Key-value pairs matching the slide type's field contract in the manifest"
          },
          "evidence": {
            "type": "array",
            "description": "Page-level evidence is authoritative for all citation checks. Field-level evidence fields are not used.",
            "items": {
              "type": "object",
              "required": ["claim", "citation"],
              "properties": {
                "claim": { "type": "string" },
                "citation": { "type": "string", "description": "Provenance tag verbatim from the research brief" }
              }
            }
          }
        }
      }
    }
  }
}
```

## Template manifest schema — `templates/{library-name}/manifest.json`

Central contract. Architect validates slide types against it; Writer reads field contracts; Producer binds data to Jinja per it; validators enforce its declared limits.

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "required": ["name", "version", "page_size", "grid", "palette", "typography", "slide_types"],
  "properties": {
    "name": { "type": "string" },
    "version": { "type": "string", "description": "Semver; bumped when slide_types change" },
    "description": { "type": "string", "description": "One-line summary shown to user when multiple libraries exist" },
    "page_size": {
      "type": "object",
      "required": ["width_px", "height_px", "ratio"],
      "properties": {
        "width_px": { "type": "integer" },
        "height_px": { "type": "integer" },
        "ratio": { "type": "string", "enum": ["16:9", "4:3", "A4-landscape"] }
      }
    },
    "grid": {
      "type": "object",
      "required": ["columns", "gutter_px"],
      "properties": {
        "columns": { "type": "integer" },
        "gutter_px": { "type": "integer" }
      }
    },
    "palette": {
      "type": "object",
      "description": "CSS custom property name → hex",
      "additionalProperties": { "type": "string", "pattern": "^#[0-9A-Fa-f]{6}$" }
    },
    "typography": {
      "type": "object",
      "required": ["body_family", "heading_family", "scale"],
      "properties": {
        "body_family": { "type": "string" },
        "heading_family": { "type": "string" },
        "scale": {
          "type": "object",
          "description": "Named size → px",
          "additionalProperties": { "type": "integer" }
        }
      }
    },
    "logo": {
      "type": "object",
      "description": "Optional — declared only if library uses a client logo",
      "properties": {
        "variants": {
          "type": "object",
          "additionalProperties": {
            "type": "object",
            "required": ["path", "aspect_ratio"],
            "properties": {
              "path": { "type": "string" },
              "aspect_ratio": { "type": "number" },
              "clear_space_px": { "type": "integer" }
            }
          }
        }
      }
    },
    "footer": {
      "type": "object",
      "properties": {
        "left": { "type": "string", "description": "Token or literal, e.g., {client_name}" },
        "center": { "type": "string" },
        "right": { "type": "string" }
      }
    },
    "slide_types": {
      "type": "object",
      "description": "Key is slide type id (e.g., 'cover', 'workstream')",
      "additionalProperties": {
        "type": "object",
        "required": ["template_file", "field_contract"],
        "properties": {
          "template_file": { "type": "string", "description": "Path relative to templates/{lib}/templates/" },
          "requires_evidence": { "type": "boolean", "default": false },
          "requires_specificity": { "type": "boolean", "default": false },
          "logo_variant": { "type": "string", "description": "Which logo variant, if any, this slide type uses" },
          "field_contract": {
            "type": "object",
            "description": "Field name → constraints. For fields with type 'object_list', sub_fields declares the schema of each item (one level deep — sub-fields cannot themselves be object_list).",
            "additionalProperties": {
              "type": "object",
              "required": ["type", "required"],
              "properties": {
                "type": { "type": "string", "enum": ["string", "string_list", "paragraph", "rich_text", "object_list"] },
                "required": { "type": "boolean" },
                "char_limit": { "type": "integer" },
                "word_limit": { "type": "integer" },
                "line_range": {
                  "type": "array",
                  "items": { "type": "integer" },
                  "minItems": 2,
                  "maxItems": 2
                },
                "sub_fields": {
                  "type": "object",
                  "description": "Only valid when type is 'object_list'. Keys are sub-field names; values are leaf field contracts — same shape as the outer contract but type must not be 'object_list' (no further nesting).",
                  "additionalProperties": {
                    "type": "object",
                    "required": ["type", "required"],
                    "properties": {
                      "type": { "type": "string", "enum": ["string", "string_list", "paragraph", "rich_text"] },
                      "required": { "type": "boolean" },
                      "char_limit": { "type": "integer" },
                      "word_limit": { "type": "integer" },
                      "line_range": {
                        "type": "array",
                        "items": { "type": "integer" },
                        "minItems": 2,
                        "maxItems": 2
                      }
                    }
                  }
                }
              }
            }
          }
        }
      }
    }
  }
}
```

## Review gates (optional, human-in-the-loop)

Two opt-in gates surface the deck to the user mid-pipeline. Both are
**off by default** and require an explicit yes from the user before
running. Neither gate replaces the Critic's adversarial review — the
Critic runs after both gates as the final structural sweep.

### Gate 1 — Architect-time structural walkthrough

Triggered after Architect writes `outline.md` + `outline.json`,
before handing off to Writer. The user is prompted:

> "Want a slide-by-slide review of the spine before drafting?"

Yes → Architect walks through each page using the ASCII preview
skill in `skeleton` mode. The user can:
- merge / split / reorder pages
- swap slide types
- add or rewrite a page's claim
- add / remove / reword evidence pointers
- request additional research (routed back to Researcher)

Edits are applied in-place to `outline.md` + `outline.json`. The
loop ends when the user says "ship it" (or equivalent). Architect
then continues to handoff.

### Gate 2 — Coordinator-time copy-polish walkthrough

Triggered after Writer marks all pages `approved: true` and
`copy-full.md` is assembled, before Critic invocation. The
Coordinator prompts:

> "Want a slide-by-slide review of the drafted copy before
> the Critic runs?"

Yes → Coordinator walks through each page using the ASCII preview
skill in `filled` mode. The user can:
- rewrite a headline, body, label, or any other field on a single page
- merge / split / reorder pages (routed to Architect, which re-emits
  outline + outline.json and marks the affected Writer pages stale)
- request additional research (routed to Researcher)

Coordinator routes each instruction to the correct upstream agent
(Writer for copy edits; Architect for structural edits; Researcher
for missing facts) and re-invokes that agent with a tightly-scoped
prompt. The user sees the regenerated page (filled-mode ASCII) and
either approves or iterates again. Loop ends when the user says
"ship it"; Coordinator then invokes Critic.

## Rework loops

The Critic and the two review gates can each route findings or edits
back upstream. When a loop is triggered:

- The affected agent re-runs on their artifact only
- Downstream artifacts that depended on the changed artifact are
  marked stale in `presentations/{slug}/artifacts/.state.json` and regenerated in order
- The user sees the stale set before regeneration — they can choose
  to accept minor drift without re-running the full chain

### `presentations/{slug}/artifacts/.state.json` schema

```json
{
  "version": 1,
  "last_updated": "2026-04-26T18:00:00Z",
  "stages": {
    "research-brief":   { "status": "fresh", "by": "researcher",  "at": "..." },
    "company-research": { "status": "fresh", "by": "researcher",  "at": "..." },
    "thesis":           { "status": "fresh", "by": "strategist",  "at": "..." },
    "outline":          { "status": "fresh", "by": "architect",   "at": "..." },
    "copy":             {
      "status": "partial-stale",
      "by": "writer",
      "at": "...",
      "stale_pages": [4, 5]
    },
    "copy-full":        { "status": "stale", "by": "writer", "at": "..." },
    "critic-report":    { "status": "absent" },
    "content":          { "status": "absent" }
  }
}
```

Status values: `absent`, `fresh`, `stale`, `partial-stale` (with
`stale_pages: [int]`). `fresh` means the artifact reflects the
latest upstream input. `stale` means an upstream artifact changed
and this one needs regeneration. `partial-stale` is used for `copy`
when only some pages are affected.

Staleness propagation rules:
- `research-brief` changes → `thesis` may go stale (user decides)
- `thesis` changes → `outline`, `copy-full`, `content` go stale
- `outline` changes (full) → `copy-full`, `content` go stale; `copy`
  goes `partial-stale` for affected page numbers
- `outline` changes (single page edit) → `copy` goes
  `partial-stale` with that one page; `copy-full` and `content` go
  stale
- `copy` changes (single page) → `copy-full` and `content` go stale
- `copy-full` changes → `critic-report` and `content` go stale

v1 enforcement is manual — the user decides what to rerun — but
the file is the canonical source of truth for "where are we?".
