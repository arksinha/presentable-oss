# Provenance Tag Format

Canonical definition of the five provenance tags used to track the source of every fact across the pipeline. **This file is the single source of truth** — every other spec and every validator implementation references it rather than redefining the format.

## Purpose

Every fact that enters the pipeline carries a tag that names where it came from. The tags let the Critic trace any claim back to its source, let the pre-render validator (check C5) enforce citation on evidence-bearing pages, and let the user distinguish a load-bearing data point (`[from-file:]`, `[from-web:]`) from an opinion (`[user-gut]`) when approving copy.

## The five tag types

Used in research briefs (`presentations/{slug}/artifacts/research-brief.md`), company-research briefs (`presentations/{slug}/artifacts/company-research.md`), copy artifacts (`presentations/{slug}/artifacts/copy/page-*.md`), and in the `evidence` array of `presentations/{slug}/artifacts/content.json`.

| Tag | Meaning |
|---|---|
| `[user-stated]` | User asserted as fact during the interview. |
| `[user-inferred]` | User's reasoning from known facts — logically derived, not directly attested. |
| `[user-gut]` | User's intuition. Not evidence-backed. Triggers a soft-warning in pre-render C5 and should be replaced with a harder tag where possible. |
| `[from-file: {filename}]` | Filename is relative to `presentations/{slug}/source/`. An optional `common/` prefix marks files from the repo-root `./source/` shared folder. Optional suffixes: `· p.{n}` (page reference) or `· §{section}` (section reference). Examples: `[from-file: halcyon-rfp-2026-03.pdf · §2.1]`, `[from-file: common/firm-bio.pdf]` |
| `[from-web: {url} · {YYYY-MM-DD} · {tier}]` | URL accessed on the ISO date, sourced at the stated tier. Tier ∈ `{primary, reputable-secondary, analyst, aggregator, social}`. Example: `[from-web: https://example.com · 2026-04-12 · primary]` |

## Canonical regex

Validators pattern-match all five tag types with:

```python
r"\[(user-stated|user-inferred|user-gut|from-file:[^\]]+|from-web:[^\]]+)\]"
```

- Case-insensitive match (`re.IGNORECASE`).
- `[^\]]+` matches any characters up to the closing bracket, tolerating the `· p.N` / `· §X` / `· YYYY-MM-DD · tier` suffixes — and the optional `common/` prefix on filenames — without hard-coding their internal structure.
- The pattern is embedded at exactly one location in Python: `.claude/skills/pre_render_validator.py` (check C5). Future validators that match provenance tags should import or copy that constant and add a comment pointing back here.

## Usage rules

1. **Every fact in a research brief ends with exactly one tag.** A fact without a tag is inadmissible and goes to the brief's `## Unverified` section, not into the block body.
2. **Copy artifacts reproduce the tag verbatim** from the research brief. Do not paraphrase or shorten. If the research brief says `[from-file: halcyon-rfp-2026-03.pdf · §2.1]`, the copy citation is the same string character-for-character.
3. **The `content.json` `evidence[].citation` field holds the tag verbatim.** Pre-render C5 fails a requires-evidence page whose citation doesn't match the regex.
4. **`[user-gut]` is soft provenance.** It's allowed but pre-render C5 emits a warning on each use. Before lock, prefer to either (a) get the user to reframe their gut into an inferred fact backed by stated inputs, producing `[user-inferred]`, or (b) run targeted web research to convert it into `[from-web:]`.
5. **Authenticity of web tiers.** `primary` = first-party source (the company's own SEC filing, their press release, the regulator's publication). `reputable-secondary` = top-tier trade press or established analyst coverage of the primary. `analyst` = paid analyst reports. `aggregator` = data aggregators (Crunchbase, PitchBook snapshot). `social` = posts, forums, threads — minimum trust, use only where the social channel is the primary source (e.g., a CEO's own tweet stating strategy).
6. **The `common/` prefix on `[from-file:]` denotes a file from the shared `./source/` folder at the repo root.** Files without the prefix are in `presentations/{slug}/source/`. The Researcher applies the prefix when ingesting; downstream agents reproduce it verbatim like any other tag. On filename collision between the two folders, the per-slug file wins (no `common/` prefix) and the brief's preamble notes the shadow.

## Who references this spec

| Location | How |
|---|---|
| `specs/artifact-flow.md` | Per-page and evidence-array field definitions refer here instead of re-listing tags. |
| `specs/researcher.md` | Provenance-tags section refers here for the canonical list and regex. |
| `.claude/skills/pre_render_validator.py` | Comment above the C5 regex constant points here as the source of truth; keeps implementation and spec in lockstep. |

## Change management

To add, remove, or reshape a tag:

1. Edit this file first — define the new shape and its semantics.
2. Update the regex above and the one in `.claude/skills/pre_render_validator.py` in the same commit.
3. Walk the referencing specs (`artifact-flow.md`, `researcher.md`) — none of them duplicate the format, but they may reference specific tag names; update if the name-set changed.
4. Re-run the integration test on the Halcyon sample to confirm existing content still validates.

A tag-format change is a v1 → v2 kind of change. Do not make it silently.
