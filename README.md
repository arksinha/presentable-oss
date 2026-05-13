# Presentable

A multi-agent pipeline that turns raw client context into a polished consulting deck (PDF + editable PPTX). You drop input files in a folder, talk to one agent, and a team of specialists drafts the deck, critiques it, and renders it.

---

## Quick Start

### Prerequisites

```bash
# Python 3 + dependencies
pip install -r requirements.txt

# One-time browser fetch for the PDF renderer
python3 -m playwright install chromium
```

You'll also need [Claude Code](https://claude.com/claude-code) (the CLI is the host for the agents).

### Talk to the Coordinator

The **Coordinator** is your single point of contact. You never invoke other agents directly — the Coordinator routes work to them and walks you through phase handoffs.

In Claude Code, open this repo and type:

```
@coordinator
```

Then describe your pitch in plain English:

> "I'm pitching to Acme Logistics for an operating model review. I've got their RFP and a scoping email from their COO."

The Coordinator picks an archetype (proposal, board, company-intro, etc.), proposes a slug like `acme-logistics`, and scaffolds the workspace:

```
./source/                       # shared firm-level files (read by every pitch)
presentations/acme-logistics/
  source/                       # this pitch's PDFs, transcripts, logos
  artifacts/                    # everything the agents produce
  deck.pdf  /  deck.pptx        # final outputs (after Render phase)
```

Drop your input files in `presentations/acme-logistics/source/`. Shared material (firm bio, capability decks, default logos) goes in the repo-root `./source/` once and applies to every pitch.

### (Optional) Generate a template library first

Two template libraries ship in the repo: `consulting-serious` and `consulting-style-bold`. If neither matches the visual identity you want, ask the Coordinator to make a new one **before** starting the pitch:

> "Before we start the pitch, can you generate a new template library? I have a reference deck I'd like to match."

The Coordinator will ask for:

- **Reference deck PDF** — a deck whose visual style you want to match.
- **Library name** — kebab-case (e.g., `acme-house-style`).
- **Logo files** (optional) — for the library's default brand assets.

It produces the visual spec from the reference PDF, then invokes the library generator. After a few minutes you get `templates/{name}/` with a sample render to review.

### Walk through the pipeline

Once your input files are in place, confirm to the Coordinator and it invokes each agent in sequence. You're asked to approve at every phase boundary — nothing happens silently.

| Phase | What happens | Approves what |
|---|---|---|
| **Research** | The Researcher reads your files + asks targeted questions. | A research brief tagged with provenance. |
| **Strategy** | The Strategist proposes 2–4 candidate theses; you pick and restate one in your own words. | A locked thesis. |
| **Outline** | The Architect proposes a deck shape (slide types in order). | An outline. |
| **Drafting** | The Writer drafts copy page by page in consulting voice. | Per-page copy. |
| **Review** | The Critic adversarially reviews the draft and routes findings back upstream. | A critic report. |
| **Revision** | Upstream agents re-run for flagged findings only. | The fixes. |
| **Render** | The Producer assembles `content.json`, runs validators, renders PDF + PPTX. | `deck.pdf` and `deck.pptx`. |

When the Coordinator says "All artifacts present — want me to render via the Producer?", say yes and you'll get `presentations/{slug}/deck.pdf` and `deck.pptx` a minute later.

### Bring your own master (PPTX)

If your client uses a custom PowerPoint theme, drop their `master.pptx` in `presentations/{slug}/source/`. The Producer detects it, audits it for compatibility, and proposes a color/font mapping you can accept or edit before the render runs.

---

## How it works

### The agents

Seven agents collaborate. One coordinates; six do the substantive work.

| Agent | Role |
|---|---|
| **Coordinator** | Your entry point. Sets up the workspace, invokes pipeline agents in order, walks you through Critic findings, drives template-library generation on request. Never does the substantive work itself. |
| **Researcher** | Ingests files + interviews you. Produces a provenance-tagged research brief. Optionally runs consent-gated web research. |
| **Strategist** | Forces a defensible thesis to be locked before anything else gets written. Skeptical by default. |
| **Architect** | Designs the deck shape — picks slide types per the active template library's manifest. |
| **Writer** | Drafts page-by-page copy in a restrained consulting voice. |
| **Critic** | Adversarial review. Routes findings to the agent best positioned to fix each one. |
| **Producer** | Mechanical render execution. Assembles `content.json`, runs pre/post-render validators, emits PDF + PPTX. Halts on validator failure rather than silently patching. |

Each agent has a system prompt in `.claude/agents/{name}.md` and corresponding methodology in `specs/{name}.md`.

### The pipeline

```
./source/  +  presentations/{slug}/source/
   │
   ▼
Researcher → Strategist → Architect → Writer → Critic → Producer → deck.pdf + deck.pptx
                                                  │
                                                  └─ routes findings back upstream as needed
```

Every artifact has exactly one producer; downstream agents treat upstream artifacts as read-only unless the Critic loops back explicitly. State lives in `presentations/{slug}/artifacts/`.

The canonical map is `specs/artifact-flow.md` — read it if you want to understand what flows between agents.

### Template libraries

A template library defines what a finished deck looks like — page size, palette, typography, slide types, and the HTML/CSS that renders them.

| Library | When to use |
|---|---|
| `consulting-serious` | Default. Conservative consulting voice + restrained typography. |
| `consulting-style-bold` | Heavier headlines, bordered card tiles, dark-navy POV callout, italic footer tagline. |

Custom libraries are generated on demand — ask the Coordinator (see Quick Start above) or invoke `.claude/skills/library_generator.py` directly with a reference PDF + spec.

### Skills

Skills are deterministic Python modules the agents call to do mechanical work. You generally don't invoke them directly — the agents do. Grouped by purpose:

- **Render pipeline** — `pdf_renderer`, `pre-render-validator`, `post-render-validator`, `pptx_post_validator`. Build, validate, output the deck.
- **PPTX subsystem** — `pptx_oxml`, `pptx_master_builder`, `pptx_injector`, `pptx_populator`, `pptx_spec_extractor`, `pptx_byo_audit`, `pptx_style_mapper`. Produces native, editable PPTX with theme refs, placeholders, and named layouts.
- **Template creation** — `template-creator`, `template-verifier`, `library_generator`. Used by the Coordinator when you ask for a new library.
- **Research helpers** — `researcher-interview` (7-block coverage script), `web-research` (consent-gated, tier-tagged).
- **Other** — `ascii-preview` (text-mode review of outlines/decks), `archetype_loader` (reads the active archetype config).

Each skill has its methodology documented at `.claude/skills/{name}.md`.

---

## Project layout

```
./source/                    shared firm-level input files
./templates/{library}/       template libraries (HTML/CSS + manifest)
./presentations/{slug}/      per-pitch workspace (source/, artifacts/, deck.pdf, deck.pptx)
./specs/                     canonical methodology — one file per agent + cross-cutting specs
./.claude/agents/            agent system prompts (auto-discovered by Claude Code)
./.claude/skills/            Python modules + methodology docs
./archetypes/                deck-archetype configs (proposal, board, postmortem, etc.)
./render.py                  the renderer entry point (call directly only for sample renders)
./CLAUDE.md                  context loaded by Claude Code — read it if you're modifying the codebase
```

---

## Further reading

- `CLAUDE.md` — full repo guidance, including renderer flags, validator usage, and the conventions that will bite you if ignored.
- `specs/artifact-flow.md` — the canonical map of artifacts and contracts.
- `specs/archetypes.md` — how 15 different deck use cases share one agent kernel.
- `docs/superpowers/specs/` — design docs for major features (PPTX subsystem, source-folder layout, etc.).
