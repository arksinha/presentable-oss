# Archetypes

A deck **archetype** is a declarative recipe that specializes the pipeline for a particular use case (client proposal, internal status review, company intro, postmortem, etc.). Archetypes are the bridge between the generic agent kernel and the generic visual template library: they tell the Coordinator which agents run, the Architect which slide-type sequence is required, the Writer which voice register to adopt, and the validators which checks to apply or relax.

Without archetypes, the pipeline is hard-coded for one shape (a thesis-led consulting proposal). With archetypes, the same agents and templates serve every common corporate deck type with no agent-prompt forking.

## Where archetypes live

```
archetypes/
  client-proposal.json
  company-intro.json
  status-review.json
  ...
  _schema.json                  — JSON-Schema for archetype files
```

`archetypes/` is a peer of `templates/` and `presentations/`. Each archetype is one self-contained JSON file. The Coordinator loads the chosen archetype once at the start of a pitch and writes the choice into `presentations/{slug}/artifacts/.state.json` so downstream agents read the same recipe.

## How archetypes plug into the pipeline

```
User → Coordinator
          │
          ├─ asks: "what kind of deck is this?"  (menu of archetypes; "other" → short Q&A)
          │
          ├─ loads archetypes/{id}.json
          │
          └─ for each pipeline phase:
                read archetype.pipeline.agents — skip agents not listed
                read archetype.pipeline.overrides — pass per-agent flags
                read archetype.voice            — pass register tokens to Writer + Critic
                read archetype.structure        — pass required-sequence to Architect
                read archetype.validators       — pass overlay rules to validators
```

**Agents are not forked per archetype.** There is one Researcher, one Strategist, one Architect, one Writer, one Critic, one Producer. Each reads the active archetype and adapts behavior. An archetype that has no defensible thesis to lock (e.g., status review, all-hands) simply omits `strategist` from `pipeline.agents`.

The only case where a dedicated subagent variant is justified is when an archetype's discipline is structurally incompatible with the default — e.g., a Critic for a postmortem evaluates blame-free framing and root-cause depth, not thesis defensibility. Such variants live as separate prompt files (e.g., `.claude/agents/critic-postmortem.md`) and are referenced in the archetype's `pipeline.overrides`.

## Archetype schema

```jsonc
{
  "id": "client-proposal",                          // matches filename
  "name": "Client proposal",
  "description": "Thesis-led pitch responding to a client's stated problem.",
  "when_to_use": [                                  // shown in Coordinator's intake menu
    "Client has asked for a proposal or POV on a stated problem.",
    "There is a defensible thesis you want to lock and defend."
  ],
  "audience": "external",                           // external | internal | mixed
  "default_length_pages": [12, 18],                 // soft min/max — Architect uses as guide

  "pipeline": {
    "agents": [                                     // agents that run, in order
      "researcher", "strategist", "architect",
      "writer", "critic", "producer"
    ],
    "overrides": {                                  // per-agent flags read by the agent's prompt
      "researcher": { "web_research": "encouraged" },
      "strategist": { "thesis_required": true, "stress_test_rounds": 2 },
      "critic":     { "evidence_routing": "strict" }
    }
  },

  "voice": {
    "register": "consulting-formal",                // see voice-registers.md (TBD)
    "tense": "future",                              // future | present | past | mixed
    "person": "first-plural",                       // first-singular | first-plural | third
    "hedging": "moderate",                          // none | moderate | high
    "cta": "explicit",                              // none | soft | explicit
    "voice_guide_overrides": {                      // overlay on specs/voice-guide.md
      "additional_banned_words": [],
      "lifted_bans": []
    }
  },

  "structure": {
    "required_sequence": [                          // ordered slot list
      { "slide_type": "cover",                "count": 1, "position": "first" },
      { "slide_type": "mandate-restatement",  "count": 1 },
      { "slide_type": "cross-cutting-insight","count": [1, 3] },
      { "slide_type": "workstream",           "count": [1, 4] },
      { "slide_type": "stream-detail",        "count": [1, 8] },
      { "slide_type": "engagement-model",     "count": 1 },
      { "slide_type": "close",                "count": 1, "position": "last" }
    ],
    "allowed_slide_types": [                        // any from the active library's manifest
      "cover", "mandate-restatement", "cross-cutting-insight",
      "compare-2col", "proof-grid", "timeline", "workstream",
      "stream-detail", "phase-detail", "engagement-model",
      "section-break", "close"
    ],
    "banned_slide_types": []
  },

  "data_artifacts": {                               // see "Tables and images" below
    "tables_supported": true,
    "image_fields_supported": true,
    "native_charts_supported": false                // v1: false everywhere
  },

  "validators": {                                   // overlay on default validator behavior
    "evidence_required_pages": "default",           // default | strict | relaxed | off
    "specificity_required_pages": "default",
    "caveat_density": "default"
  },

  "intake": {                                       // Coordinator's first-turn questions
    "required": [
      { "key": "client_name",        "prompt": "Who is the client?" },
      { "key": "stated_problem",     "prompt": "What problem have they asked you to address?" }
    ],
    "optional": [
      { "key": "budget_range",       "prompt": "Have you been briefed on a budget or scope?" },
      { "key": "decision_timeline",  "prompt": "When does the client need to decide?" }
    ]
  }
}
```

### Field semantics

- **`pipeline.agents`** is the *only* source of truth for which agents run. Omitting `strategist` means there is no thesis phase — the Architect reads the brief directly.
- **`structure.required_sequence`** is enforced by the pre-render validator (a new check, C10): every required slide-type slot must be filled the right number of times in the right order. `count` may be an integer or `[min, max]`; `position: "first"` / `"last"` pins the slot.
- **`structure.allowed_slide_types`** is the union the Architect may pick from; anything in the library manifest but not in this list is off-limits for this archetype.
- **`validators.*_required_pages`** is an overlay, not a replacement — `"default"` keeps the manifest's per-slide-type flag, `"off"` suppresses the check, `"strict"` raises severity from warning to error.
- **`voice.voice_guide_overrides.lifted_bans`** lets, e.g., a recruiting deck say "world-class" without failing C6. Use sparingly; each lift requires a stated reason in the archetype file's comments.

## Coordinator intake flow

The Coordinator's first turn after `presentations/{slug}/source/` is set up:

1. Present a menu of archetypes (read from `archetypes/*.json`, grouped by `audience`).
2. If user picks one → load it, ask the archetype's `intake.required` questions in one batch.
3. If user says "other" or hedges → 2–3 clarifying questions (audience, has-thesis, has-mandate, time horizon) and propose the closest archetype for confirmation.
4. Write `archetype: <id>` into `presentations/{slug}/artifacts/.state.json`.
5. Hand off to the first agent in `pipeline.agents`.

**Archetype mis-selection must be cheap to undo.** The research brief is archetype-agnostic and reusable. Switching archetype mid-pitch invalidates `thesis.md` (if it existed), `outline.md`, `copy/*`, and `content.json` — but not `research-brief.md`. The Coordinator surfaces this cost before switching.

## Tables and images

Two new field types are introduced to support archetypes that need quantitative content (PE pitch, investor pitch, business case, QBR, board, status review, M&A).

### `table` field type

A 2D structured value that any slide type's `field_contract` may declare. Renders as an HTML table styled by the active library's `components.css`.

```jsonc
// in content.json, on a page's fields:
"financials": {
  "type": "table",
  "headers": ["Metric", "FY24", "FY25", "FY26E"],
  "rows": [
    ["Revenue ($M)",      120, 145, 178],
    ["Gross margin (%)",   62,  64,  66],
    ["EBITDA ($M)",        18,  27,  41]
  ],
  "caption": "Figures from internal management reporting [from-file: fy26-budget.xlsx]",
  "emphasis_col": 3                                 // optional — bold the highlighted column
}
```

Validators:
- Pre-render: every numeric cell must be a number (not a string), every row must have `headers.length` cells, captions ending in a provenance tag pass C5 evidence-presence on `requires_evidence` pages.
- Post-render: table must fit within the page-body grid (extends L1 overflow check).

### `image` field type

A path or URL plus alt text and caption. Used for charts the user produced elsewhere (Excel, Tableau, Figma) and for diagrams.

```jsonc
"market_chart": {
  "type": "image",
  "src": "presentations/acme-pitch/source/charts/tam-2026.png",
  "alt": "Total addressable market 2024-2030, segmented by region",
  "caption": "Source: Gartner 2025 [from-web: gartner.com · 2025-11 · tier-A]"
}
```

Validators:
- Pre-render: file exists or URL resolves; alt is non-empty and ≥ 10 chars; caption ends in a provenance tag if the page is `requires_evidence`.
- Post-render: image fits its declared box; contrast of any embedded text isn't checked (out of scope — user-supplied asset).

### Native chart generation: deferred

A chart-as-data-spec field type (Vega-Lite-style) was considered and deferred. Rationale: the failure mode of an LLM-generated chart with hallucinated numbers — authoritative-looking, hard for the Critic to catch — outweighs the convenience for v1. Revisit after archetype rollout has surfaced the actual demand and the right validation discipline.

## Worked example: `client-proposal.json`

Already shown above as the schema example. Notes:
- Full pipeline runs.
- Strategist is required and stress-tested.
- Critic is strict on evidence routing.
- `mandate-restatement` and `engagement-model` are required slots.

## Worked example: `company-intro.json`

```jsonc
{
  "id": "company-intro",
  "name": "Company introduction",
  "description": "First-meeting deck that explains who the company is and earns a second meeting.",
  "when_to_use": [
    "First meeting with a prospective client.",
    "No specific problem has been scoped yet — this is awareness, not closing."
  ],
  "audience": "external",
  "default_length_pages": [8, 14],

  "pipeline": {
    "agents": ["researcher", "architect", "writer", "critic", "producer"],
    "overrides": {
      "researcher": { "web_research": "encouraged", "focus": "company-self" },
      "critic":     { "evidence_routing": "relaxed" }
    }
  },

  "voice": {
    "register": "confident-positioning",
    "tense": "present",
    "person": "first-plural",
    "hedging": "none",
    "cta": "soft",
    "voice_guide_overrides": {
      "additional_banned_words": [],
      "lifted_bans": []
    }
  },

  "structure": {
    "required_sequence": [
      { "slide_type": "cover",                "count": 1, "position": "first" },
      { "slide_type": "cross-cutting-insight","count": 1 },
      { "slide_type": "workstream",           "count": [1, 2] },
      { "slide_type": "proof-grid",           "count": [1, 2] },
      { "slide_type": "compare-2col",         "count": [0, 1] },
      { "slide_type": "close",                "count": 1, "position": "last" }
    ],
    "allowed_slide_types": [
      "cover", "cross-cutting-insight", "workstream",
      "proof-grid", "compare-2col", "section-break", "close"
    ],
    "banned_slide_types": [
      "mandate-restatement",
      "engagement-model",
      "phase-detail",
      "stream-detail",
      "timeline"
    ]
  },

  "data_artifacts": {
    "tables_supported": false,
    "image_fields_supported": true,
    "native_charts_supported": false
  },

  "validators": {
    "evidence_required_pages": "relaxed",
    "specificity_required_pages": "default",
    "caveat_density": "relaxed"
  },

  "intake": {
    "required": [
      { "key": "company_name",   "prompt": "Which company are you introducing?" },
      { "key": "audience_type",  "prompt": "Who is the audience? (industry / role)" }
    ],
    "optional": [
      { "key": "meeting_context","prompt": "What prompted this meeting?" },
      { "key": "soft_cta",       "prompt": "What's the desired next step? (follow-up call, scoping workshop, ...)" }
    ]
  }
}
```

Notes on what changed vs. `client-proposal`:
- `strategist` is **omitted** — no thesis to lock. The Architect reads the brief and the company's positioning directly.
- `critic.evidence_routing` is **relaxed** — first-meeting decks are awareness, not litigation; one citation per proof-grid is enough.
- `mandate-restatement` and `engagement-model` are **banned** — premature for a first meeting.
- Voice register shifts to `confident-positioning`: present-tense, no hedging, soft CTA.
- Length is shorter (8–14) than a proposal (12–18).

## Status — shipped 2026-05-03

The archetype layer is implemented end-to-end on branch `feat/archetypes`. What's on disk:

| Layer | Artifact | State |
|---|---|---|
| Schema | `archetypes/_schema.json` | Draft-07 JSON-Schema; enforces every archetype file. |
| Recipes | `archetypes/{id}.json` × 15 | All 15 archetypes from the agreed catalog. Listed below. |
| Loader | `.claude/skills/archetype_loader.py` + `.md` | `load_archetype` / `load_for_pitch` / `list_archetypes`; CLI subcommands. |
| Coordinator | `.claude/agents/coordinator.md` | Step 2 of new-pitch setup is archetype selection from the menu; `.state.json` shape includes `archetype`; switching-cost subsection. |
| Agents | `.claude/agents/{researcher,strategist,architect,writer,critic,producer}.md` | Each reads the active archetype, halts if not in `pipeline.agents`, applies per-agent override keys. |
| Validators | `.claude/skills/pre_render_validator.py` | C10 required-sequence check; C5/C7/caveat-density overlay (`off`/`relaxed`/`default`/`strict`); T1–T3 (table) and I1–I3 (image) typed-field checks. |
| Validators | `.claude/skills/post_render_validator.py` | L1 extended to `.table-figure`/`.image-figure`; new L8 image-fit check. |
| Render | `render.py` + `templates/consulting-style-bold/templates/_table.html` + `_image.html` | `render_field` Jinja filter dispatches typed dicts to partials; strings pass through. |
| Sample | `templates/consulting-style-bold/samples/company-intro/` | End-to-end proof: 6-page deck, 0 pre-render issues, 0 post-render errors. |

The 15 archetypes:

| ID | Audience | Pipeline shape (skips) | Defining choice |
|---|---|---|---|
| client-proposal | external | full | Encodes pre-archetype behavior. |
| company-intro | external | skips strategist | Relaxed evidence; bans mandate-restatement / engagement-model. |
| investor-pitch | external | full | Confident-positioning; tables enabled. |
| pe-pitch-firm-to-pe | external | full | Variant of investor-pitch for PE audience. |
| findings-readout | external | full | No engagement-model; thesis_required=false (informational, not argumentative). |
| conference-talk | external | skips strategist | First-singular, narrative-pov, no CTA. |
| recruiting | external | skips strategist | Lifts ban on `world-class`; relaxed evidence. |
| board-meeting | internal | skips strategist | Governance-formal; tables enabled; strict evidence. |
| strategy-planning | internal | full | Future-tense, multi-horizon, phase-detail enabled. |
| business-case | internal | full | ROI logic; mandate-restatement required; tables enabled. |
| qbr | internal | skips strategist | Governance-conversational; relaxed caveats. |
| m-and-a-recommendation | internal | full | Mandate + compare-2col required; tables enabled. |
| status-review | internal | skips strategist + critic | Lightweight; relaxed evidence; relaxed caveats. |
| postmortem | internal | skips strategist | Critic uses `evidence_routing: blame-free`. |
| all-hands | internal | skips researcher + strategist + critic | Conversational-warm; evidence/caveat checks `off`. |

## Open questions — resolved

- **`voice.register` free-form vs. enum** → kept **free-form** for v1. Each archetype file documents the intended register; `specs/voice-registers.md` (TBD, future work) will codify the registers actually used in the catalog and at that point the schema can swap to an enum without breaking authored files. Going free-form first lets archetype authors prototype new registers without a schema-change PR.
- **`pipeline.agents` re-ordering vs. inclusion/exclusion only** → kept **inclusion/exclusion only**. The schema enforces array-of-strings drawn from a fixed enum; the order in the file is the order agents run, but no archetype today reorders the canonical sequence (researcher → strategist → architect → writer → critic → producer). Re-ordering remains technically possible (the schema doesn't pin order) but has no use case yet; if one emerges, we'll add a validator check.
- **Library pairing hint** → **deferred**. No archetype yet pairs to one library exclusively. The Coordinator picks the library separately (today via a dedicated step in `.state.json`); a `data_artifacts.preferred_library` field can be added if pairings emerge.
- **Postmortem-Critic: dedicated subagent or inline override?** → **inline override** chosen. The `critic` agent's prompt documents `evidence_routing: blame-free` as a recognized override mode. A dedicated `critic-postmortem.md` would be cleaner if blame-free routing grows substantially more nuanced; for v1 the inline approach keeps maintenance to one prompt.

## Open questions — still open

- The pre-render validator's hedge-words check (under `C6` / caveat-density) treats month name "May" as the hedge "may". Real false positive that bit the company-intro sample author; fix is upstream (case-aware match or context-window check). Tracked separately; not blocking this work.
- The validator emits both banned-words and caveat-density findings under code `C6`. The B4 overlay discriminates by message text ("hedging words"). A clean fix is to give caveat-density its own check id; that's a small refactor when a future PR touches the validator anyway.
