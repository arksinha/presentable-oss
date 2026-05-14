# Skill: pre-render-validator

Deterministic content-level checks on `content.json` **before** HTML
generation. Invoked by the Producer agent after it has assembled
`presentations/{slug}/artifacts/content.json` from the Writer's per-page copy. Halts the
pipeline when any error-severity finding is emitted. No AI judgement
inside — every check is computable from `content.json` plus the active
library manifest plus the voice-guide banned list.

Canonical behavior spec lives at `specs/pre-render-validator.md`. This
file is the invocation / CLI contract for the script.

## Invocation

```bash
python3 .claude/skills/pre_render_validator.py \
    --content presentations/{slug}/artifacts/content.json \
    --library consulting-style-bold \
    --out-json presentations/{slug}/artifacts/pre-render-report.json \
    --out-md  presentations/{slug}/artifacts/pre-render-report.md
```

Arguments:

| flag | required | meaning |
|---|---|---|
| `--content` | yes | path to assembled `content.json` |
| `--library` | no (default `consulting-style-bold`) | library name under `templates/` |
| `--out-json` | yes | structured report path |
| `--out-md` | yes | human-readable report path |

Exit codes:

| code | meaning |
|---|---|
| 0 | passed — zero error-severity findings (warnings OK) |
| 2 | config / IO error (bad paths, malformed JSON, missing manifest) |
| 3 | one or more error-severity findings — **render must not proceed** |

Stdout on success/failure is a single JSON line summarising the run:

```json
{"passed": true, "errors": 0, "warnings": 1, "report_md": "...", "report_json": "..."}
```

The Producer parses that line to decide whether to continue.

## Checks

Implemented per `specs/pre-render-validator.md`:

| id | check | severity | route |
|---|---|---|---|
| C1 | headline present (declared-but-empty) | error | Writer |
| C2 | headline + string-field `char_limit` not exceeded (applies to sub-fields too) | error | Writer |
| C3 | body `word_limit` not exceeded | error | Writer |
| C4 | required fields per manifest contract present + non-empty | error | Writer (missing field) / Architect (unknown slide type) |
| C5 | `requires_evidence: true` → evidence array non-empty + provenance-tag format | error (warning if `[user-gut]`) | Writer / Researcher |
| C6 | banned hype words from `specs/voice-guide.md` absent | error | Writer |
| C6 companion | caveat density — max one hedge per paragraph | warning | Writer |
| C7 | `requires_specificity: true` → body has a digit, currency/percent, or proper noun | warning (heuristic) | Writer |
| C8 | meta block has `client_name`, `deck_date`, `confidentiality` | error | Producer |
| C9 | `content.library` matches `manifest.name`; manifest version present | error (warning if missing version) | Architect |

Any check not listed above is a v1 scope cut — see `specs/open-questions.md`.

## Findings shape

```json
{
  "passed": false,
  "checks_run": 9,
  "library": "consulting-style-bold",
  "pages": 12,
  "summary": {"errors": 1, "warnings": 0},
  "findings": [
    {
      "check": "C2",
      "severity": "error",
      "page": 3,
      "field": "headline",
      "message": "page 3 (workstream): headline 127 chars exceeds char_limit 120",
      "routes_to": "Writer"
    }
  ]
}
```

`page: 0` means the finding is deck-level (e.g., missing `meta.deck_date`).

## Why no override in v1

The spec deliberately ships without an override for error-severity findings.
If a block is a block, fix the content — don't render through it. This is
called out in `specs/open-questions.md` as a known friction point and is
the recommended trade-off for v1. A future revision may allow a logged
user override; do not add one silently here.

## Voice-guide banned list

Parsed at runtime from the fenced code block under the `## Banned hype
words` heading in `specs/voice-guide.md`. Adding/removing a word there is
the *only* supported way to change the enforced list. Token match is
word-boundary-aware and case-insensitive; context-insensitive by design
per the voice-guide note.

## Failure modes deliberately accepted

- **False positives on C7 specificity.** The proper-noun heuristic is
  capitalisation-based. It misses lowercase brands ("eBay") and
  over-accepts initial-caps of subordinate clauses. C7 is warning-only
  for this reason.
- **C6 false positives.** "Robust statistical model" will fail. Writer
  rephrases. The spec prefers this over false negatives.
- **Missing manifest entry for a slide type** fails C4 loudly rather
  than silently skipping checks for that page.
