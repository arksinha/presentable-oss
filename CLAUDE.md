# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A multi-agent pipeline that turns raw client context in `presentations/{slug}/source/` (plus shared firm-level material in `./source/` at the repo root) into a polished consulting PDF at `presentations/{slug}/deck.pdf` and a native, editable PPTX alongside it. Three layers coexist:
- `specs/*.md` — canonical methodology for every agent, skill, and artifact contract.
- `.claude/agents/*.md` — system prompts (with frontmatter `tools:` allowlists) for seven agents: a **coordinator** that orchestrates workflow, plus the six pipeline agents that do the substantive work — **researcher, strategist, architect, writer, critic, producer**. The coordinator is the user's entry point and invokes the others; it does not research, strategize, outline, draft, critique, or render itself. Claude is dispatched with these. Auto-discovered by Claude Code when the repo is opened.
- `.claude/skills/*.py` + `.claude/skills/*.md` — implemented Python modules for the deterministic skills (PDF + PPTX renderers, pre/post-render validators, template creator/verifier, library generator orchestrator, web research helpers). Each `.py` has a sibling `.md` with the methodology.

Read `specs/artifact-flow.md` first — it is the canonical map of what flows between agents and the schema for every artifact. Reference template library: `templates/consulting-style-bold/`. New libraries are generated on demand by the Coordinator via `library_generator.py`.

## Getting started

To start (or resume) a pitch, invoke the **coordinator** subagent. It is the entry point: it sets up `presentations/{slug}/{source,artifacts}/` (and seeds the repo-root `./source/` on first use), detects pipeline state from artifacts on disk, invokes the right agent for the current phase, and walks Critic findings back to the responsible upstream agent.

In Claude Code, type `@coordinator` (or use the agent picker), then describe the pitch. The coordinator handles the rest of the orchestration — it does not do research, strategy, outlining, copy, critique, or render itself.

### Per-pitch directory layout

Every pitch lives under one slug-named tree at the repo root. Co-locating inputs, intermediate state, and final outputs makes a pitch a single unit you can archive, share, or delete cleanly. Shared firm-level input (firm bio, house style, default logos, boilerplate capability decks) lives once at the repo root in `./source/` and is read by the Researcher on every pitch in addition to the per-slug folder:

```
./source/                — shared firm-level input files (read by every pitch)

presentations/{slug}/
  source/                — pitch-specific input files (PDFs, transcripts, BYO master.pptx, client logos)
  artifacts/             — pipeline intermediate state (research-brief, thesis, outline,
                           copy/, copy-full, critic-report, content.json,
                           pre-/post-render reports, render-report,
                           style-mapping.json, master-augmented.pptx, .state.json)
  deck.pdf  /  deck.pptx — final deliverables
```

The Researcher reads both `./source/` and `presentations/{slug}/source/`. Files from the shared folder are tagged `[from-file: common/<name>]` in the research brief; per-slug files get `[from-file: <name>]`. On filename collision the per-slug file wins and the brief preamble notes the shadow.

Templates (`templates/{library}/`) and test fixtures live at the repo root and are not pitch-scoped.

## Commands

### Render a deck (PDF + PPTX)

```bash
# PDF only (existing behavior, unchanged)
python3 render.py --content <path-to-content.json> --output <path-to.pdf> [--library <name>] [--keep-html]

# PDF + PPTX (default mode — synthesizes a theme-only master from the library manifest, injects all 13 layouts)
python3 render.py --content <path> --output <pdf-path> --pptx <pptx-path> [--library <name>]

# PDF + PPTX (BYO master — user supplies a host .pptx; same injector adds our layouts inside the host's theme)
python3 render.py --content <path> --output <pdf-path> --pptx <pptx-path> --master <client.pptx> [--remap]

# PPTX only (no --output)
python3 render.py --content <path> --pptx <pptx-path> [--library <name>] [--master <client.pptx> [--remap]]

# PPTX-only smoke for one slide type (debugging a single layout)
tools/smoke_pptx.sh <library> <slide_type>
```

- Default library is `consulting-style-bold`. Libraries live under `templates/{name}/`.
- `--keep-html` writes the assembled HTML next to the PDF — use this when debugging layout.
- `--master` is meaningful only with `--pptx`; `--remap` is meaningful only with `--master` (forces re-running the style mapper instead of reusing the cached `style-mapping.json`).
- `--artifacts-dir` overrides the directory for intermediate render artifacts (default `<repo>/artifacts`). Pipeline agents pass `presentations/{slug}/artifacts` so per-pitch state stays co-located with inputs and outputs. The smoke test and standalone debugging may use the default.
- The render fails hard (non-zero exit) on: missing content file (2), bad JSON / schema violation / manifest contract violation (3), BYO audit halt (3), PPTX populator fatal finding (3).
- The PPTX subsystem produces native, editable PPTX (theme refs not literals; placeholders not free shapes; layouts named for PowerPoint's "New Slide" menu and idempotently annotated via extLst). See `specs/pptx-renderer.md` for the methodology and `docs/superpowers/specs/2026-05-03-pptx-output-design.md` for design rationale.

### Render the reference sample

```bash
# PDF
python3 render.py --content templates/consulting-style-bold/samples/content.json --output templates/consulting-style-bold/samples/sample.pdf
# PDF + PPTX (the full smoke that exercises the orchestrator)
python3 render.py --content templates/consulting-style-bold/samples/content.json --output templates/consulting-style-bold/samples/sample.pdf --pptx templates/consulting-style-bold/samples/sample.pptx
```

These are the smoke tests — if `sample.pdf` or `sample.pptx` in git stop matching a fresh render, something in the pipeline broke. Use `tools/diff_pptx.py <a.pptx> <b.pptx>` for the structural-equivalence check (ignores rId churn + timestamps).

### Dependencies

Python 3 with `jinja2`, `jsonschema`, `playwright`, `Pillow`, `python-pptx==0.6.23`, `fontTools>=4.50`. Pinned in `requirements.txt`. After installing Playwright, the chromium browser must be fetched once: `python3 -m playwright install chromium`.

There is **no pytest test suite or lint config**. Tests are plain-Python `check()`-style harnesses under `.claude/skills/test_*.py` and `tools/test_*.py`; run individually with `python3 .claude/skills/test_<module>.py`. The renderer is the only end-user executable; everything else is markdown specs.

### Run validators

For per-pitch runs, substitute `presentations/{slug}/artifacts/...` and `presentations/{slug}/deck.{pdf,pptx}` in the paths below.

```bash
# Pre-render (content.json shape + voice). C11 is PPTX-aware; pass --format pptx when targeting PPTX.
python3 .claude/skills/pre_render_validator.py  --content presentations/{slug}/artifacts/content.json --library consulting-style-bold --out-json presentations/{slug}/artifacts/pre-render-report.json  --out-md presentations/{slug}/artifacts/pre-render-report.md
# Post-render PDF (Playwright DOM walk on assembled HTML).
python3 .claude/skills/post_render_validator.py --content presentations/{slug}/artifacts/content.json --library consulting-style-bold --out-json presentations/{slug}/artifacts/post-render-report.json --out-md presentations/{slug}/artifacts/post-render-report.md
# Post-render PPTX (P1–P11 checks on the generated .pptx).
python3 .claude/skills/pptx_post_validator.py   --content presentations/{slug}/artifacts/content.json --library consulting-style-bold --pptx presentations/{slug}/deck.pptx
```

Exit codes: `0` pass, `2` config/IO error, `3` error-severity findings.

### Structural diff between two .pptx files

```bash
python3 tools/diff_pptx.py <a.pptx> <b.pptx>
```

Used by Phase 18 sample regression checks. Compares layout names + annotations, slide counts + slide-type-per-slide, placeholder names, theme color slots, and embedded font filenames. Ignores noise that shifts on every render (timestamps, rIds, intra-zip ordering). Exits `0` on structural equivalence, `1` on differences, `2` on unreadable input.

### Generate a template library

```bash
python3 .claude/skills/library_generator.py --reference path/to/Deck.pdf --library-name some-style --spec /path/to/visual-spec.json [--vision-findings vf.json] [--logos a.png b.png] [--accept-omissions]
```

Orchestrates Creator → Verifier → retry (max 3). The vision-and-judgment layer is supplied by the driving agent via `--spec` / `--vision-findings`; the modules themselves do no LLM calls. `template_creator.py` and `template_verifier.py` also have direct subcommands (rasterize/palette/generate/sample, verify/remediate) — see `--help`.

## Architecture

### The pipeline (specs/artifact-flow.md is authoritative)

```
./source/*                                    (shared firm files, read by every pitch)
presentations/{slug}/source/*  →  Researcher  →  artifacts/research-brief.md (+ optional company-research.md)
                               →  Strategist  →  artifacts/thesis.md
                               →  Architect   →  artifacts/outline.md          (validates slide types; structural review gate)
                               →  Writer      →  artifacts/copy/page-{nn}-{slug}.md  +  artifacts/copy-full.md  (optional copy-polish review)
                               →  Critic      →  artifacts/critic-report.md    (routes findings back upstream; downstream regenerates)
                               →  Producer    →  artifacts/content.json  +  artifacts/render-report.md  +  deck.pdf  +  deck.pptx
```

All artifact paths above are relative to `presentations/{slug}/`. Every artifact has exactly one producer; downstream agents treat upstream artifacts as read-only unless the Critic explicitly loops back. `presentations/{slug}/artifacts/.state.json` (manual in v1) tracks staleness when a loop reruns an earlier stage.

### Two top-level contracts tie the system together

1. **`content.json` schema** — what the Producer hands the renderer. Top-level shape is enforced by `CONTENT_SCHEMA` in `render.py`; per-page field validation is enforced against the active library's manifest. Authoritative schema lives in `specs/artifact-flow.md`.
2. **Library manifest** — `templates/{library}/manifest.json`. Declares page size, palette, typography, footer tokens, and a `slide_types` map. Each slide type declares a `template_file`, a `field_contract` (typed per field, with `char_limit` / `word_limit` / `line_range`), and flags `requires_evidence` / `requires_specificity` consumed by validators. Authoritative schema also in `specs/artifact-flow.md`.

When adding a slide type: update the manifest AND add the matching Jinja template AND update `specs/slide-templates.md` (the cross-library intent spec). Missing any one breaks the pipeline at a different stage.

### Render pipeline (`render.py`)

1. Load `content.json`, validate against `CONTENT_SCHEMA`.
2. Load the library's `manifest.json`; check that every page's `slide_type` is declared and that all `required` fields on each contract are present.
3. For each page, pick `manifest.slide_types[type].template_file` and render it with Jinja. `Environment` uses `StrictUndefined` — any missing variable raises. Autoescape is on for `.html`.
4. Concatenate all page sections into one HTML document. The three CSS files (`styles/tokens.css`, `styles/base.css`, `styles/components.css`) are inlined into a single `<style>` block. Google Fonts are loaded via `<link>` per the manifest's typography (Inter-only for `consulting-style-bold`).
5. Playwright (chromium, headless) loads the HTML at the manifest's declared viewport, waits for `networkidle` AND `document.fonts.ready` (critical — omitting the fonts wait produces fallback-font PDFs), then `page.pdf()` with `prefer_css_page_size` and zero margins.

The `@page` rule in `build_shell` uses the manifest's `width_px` / `height_px`, matching what Playwright is told to use. Keep those in sync when changing page size.

The renderer deliberately does two validation passes (schema + manifest contract) so Jinja failures on missing fields are caught with a useful error before StrictUndefined blows up in a template.

### Template library layout

```
templates/{library}/
  manifest.json                 — contract; see schema in specs/artifact-flow.md
  templates/
    _base.html                  — page shell (section marker, page-body, footer); other templates extend this
    {slide_type}.html           — one per slide type declared in the manifest
  styles/
    tokens.css                  — CSS custom properties from manifest.palette + typography
    base.css                    — layout primitives (page frame, grid, typography)
    components.css              — per-slide-type component styles
  samples/
    content.json                — dummy content for every slide type; used as the smoke test
    sample.html, sample.pdf     — checked in; regenerate when templates change
```

Everything that renders onto the page goes through `_base.html` unless a slide type overrides the `section_number` or `footer` blocks (the cover typically does — see how `slide-templates.md` describes it).

### Validators and review gates

Two validators run between the Producer and the renderer:

- **`.claude/skills/pre_render_validator.py`** (spec: `specs/pre-render-validator.md`) — deterministic checks on `content.json` before Jinja binding. Checks C1–C9: schema, headline limits, body word limits, required page types, evidence presence on `requires_evidence` pages, banned hype words from `specs/voice-guide.md`, specificity on `requires_specificity` pages, footer tokens, caveat density. All error-severity findings stop the render; v1 has no override.
- **`.claude/skills/post_render_validator.py`** (spec: `specs/post-render-validator.md`) — Playwright DOM introspection on rendered HTML (not the PDF). Checks L1–L7: overflow, page boundary, grid alignment, image padding, line-count ranges, font-load verification (must call `document.fonts.ready` first or false positives), and WCAG contrast. Overflow routes to Writer; layout drift routes to Producer; contrast issues against user-supplied logos route to the user.
- **`.claude/skills/pptx_post_validator.py`** — OOXML introspection on the generated `.pptx`. Checks P1–P11: layout count + names, annotation idempotence, placeholder presence per slide, theme-ref vs literal color, font scheme refs, slide-type → layout coverage, image embedding integrity, table well-formedness, speaker_notes presence, content fidelity vs `content.json`, and BYO theme passthrough. All error-severity findings stop the render.
- **`.claude/skills/ascii_preview.py`** (spec: `specs/ascii-preview.md`) — read-only text-mode renderer for review gates. Used by the Architect's structural review (renders `outline.json` skeleton) and the Coordinator's optional copy-polish loop (renders `content.json` filled). Makes no LLM calls, does not modify artifacts.

The banned-word list in `specs/voice-guide.md` is load-bearing for C6. Edit that file, not the validator, to adjust voice rules.

### Template creation

Three template-creation modules under `.claude/skills/` (the validators and `web_research.py` are documented in their own sections above):
- `template_creator.py` — rasterizes the reference PDF, clusters palette, copies/adapts the source library (defaults to `consulting-style-bold`), generates manifest + tokens.css, renders the sample. Exposes `remediate(library_path, verifier_findings)` for the retry loop.
- `template_verifier.py` — four-layer quality gate: F1–F7 fidelity to reference (Layer 1, skipped in `defaults` mode), C1–C? internal consistency (Layer 2), R1–R? render quality via Playwright (Layer 3, reuses `post_render_validator.py`), optional A1–A2 bounded vision review (Layer 4, never blocking alone).
- `library_generator.py` — orchestrates Creator → Verifier → retry (budget 3). Escalates if findings persist or grow across retries, or if the same check fails twice. Writes `templates/{lib}/generation-report.md` and `verification-report.md`.

The vision-and-judgment work (palette picking, font classification, layout pattern recognition) is performed by the driving agent reading rasterized pages and handed in as a structured spec. The Python modules are mechanical — no LLM calls.

### Render orchestration (`render.py`, `pdf_renderer.py`, PPTX subsystem)

`render.py` is now a thin orchestrator: it parses CLI flags, validates `content.json` once, then dispatches to the PDF and/or PPTX renderers. The PDF logic lives in `.claude/skills/pdf_renderer.py` (extracted from the old `render.py`). The PPTX subsystem is a chain of skills under `.claude/skills/`:

- `pptx_oxml.py` — low-level OOXML helpers: namespace constants, EMU math, theme/scheme color refs, placeholder builders, the `{presentable-injector-v1}` extLst annotation read/write helpers.
- `pptx_master_builder.py` — synthesizes a theme-only `.pptx` master from a library manifest (`tokens.color`, `tokens.font`, `theme_mapping`). Used in default mode.
- `pptx_spec_extractor.py` — Playwright DOM walk over rendered library samples, emits a semantic intent spec per `(library, slide_type)`. Build-time only; results checked in under `templates/{lib}/pptx-specs/{slide_type}.json`.
- `pptx_injector.py` — adds 12 named, idempotently-annotated layouts to a master (synthesized or BYO). Token references are resolved through a resolver — default mode uses theme-slot refs from the manifest's `theme_mapping`; BYO mode uses the user's `style-mapping.json`.
- `pptx_populator.py` — opens an augmented master, finds layouts by extLst annotation, fills placeholders by name from `content.json`, expands object-lists, embeds images, builds tables.
- `pptx_byo_audit.py` — audits a host `.pptx` for compatibility (slide ratio, theme presence, font fsType). Halts the BYO flow on errors; warnings surface in the render-report.
- `pptx_style_mapper.py` — proposes a manifest-token → host-theme-slot mapping using CIE Lab distance, persists to `<artifacts-dir>/style-mapping.json` (where `<artifacts-dir>` is the `--artifacts-dir` passed to `render.py`, normally `presentations/{slug}/artifacts/`). With `--remap` the orchestrator regenerates and overwrites; without, it reuses any cached mapping.
- `pptx_post_validator.py` — see Validators above.

Companion artifacts the PPTX subsystem reads or writes:

- `templates/{lib}/pptx-specs/{slide_type}.json` (+ optional `.overrides.json`) — semantic intent specs. Hand-reviewed; checked in. Bumping `spec_version` is a breaking change.
- `templates/{lib}/samples/sample.pptx` — regression sample, regenerated when templates or specs change. Diff against a fresh render with `tools/diff_pptx.py`.
- `presentations/{slug}/artifacts/master-augmented.pptx` — the per-render master after layout injection (default mode: synthesized; BYO: user's master + injected layouts).
- `presentations/{slug}/artifacts/style-mapping.json` — BYO token→theme-slot mapping; reused across runs unless `--remap`.
- `presentations/{slug}/artifacts/byo-audit-report.md` — written only when audit fails.
- `presentations/{slug}/deck.pdf` and `presentations/{slug}/deck.pptx` — end-user outputs.

## Conventions that will bite you if ignored

- **Provenance tags are structural, not decorative.** Every fact in research artifacts ends in a tag: `[user-stated]`, `[user-inferred]`, `[user-gut]`, `[from-file: name]`, `[from-web: url · YYYY-MM-DD · tier]`. The Critic and the pre-render validator both pattern-match on these. Format is defined in `specs/artifact-flow.md` and `specs/researcher.md`.
- **StrictUndefined is on.** Missing any field in `page.fields` that a template references will raise inside Jinja. The second validation pass in `render.py` catches declared-required fields early; optional fields that happen to be referenced in a template will still blow up if absent. `page.fields` is a plain dict, so a missing key resolves to `Undefined` and `{% if page.fields.foo %}` raises immediately under StrictUndefined — use `{% if page.fields.get('foo') %}` (or `{% if 'foo' in page.fields %}`) to guard optional fields.
- **`section_number` + `section_name` are optional per-page.** `_base.html` defaults section_number to 1 and derives section_name from `slide_type`. The cover overrides the block to empty.
- **Evidence is page-level, not field-level.** The `evidence` array on each page is authoritative for citation checks; do not add per-field citation structures.
- **Silent fixing is a failure mode in every spec.** If validation fails the Producer does not patch content; it surfaces the failure with a route (Writer / Architect / Researcher / user). Preserve this discipline when implementing agents.
