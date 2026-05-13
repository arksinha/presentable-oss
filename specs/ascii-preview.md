# ASCII preview skill

Deterministic text-mode renderer for a single deck page. Used by:
- the Architect agent's Move 6 (structural review gate) to render a
  skeleton from `presentations/{slug}/artifacts/outline.json`
- the Coordinator agent's copy-polish review loop to render a filled
  page from `presentations/{slug}/artifacts/content.json`

The skill makes no LLM calls. It does not modify any artifact. It is
read-only.

## Modes

### `skeleton`

Input: one `outline.json` page entry plus the active library manifest.

Output: ASCII box showing
1. Header — page number, slide type, section number/name
2. Claim — the architect's one-sentence claim
3. Fields-to-be-drafted — each field from the manifest's
   `field_contract` for this slide type, with type, char/word/line
   limit, and required/optional flag
4. Evidence plan — the architect's listed evidence pointers, each
   with its provenance tag

### `filled`

Input: one `content.json` page entry plus the active library manifest.

Output: ASCII box showing
1. Header — same as skeleton
2. Each filled field — rendered with the field name as a section
   label, content wrapped to box width
3. Evidence — claims + citations from the page's `evidence` array

## Output contract

- 80 columns by default; configurable via `--width`
- Unicode box-drawing by default; `--ascii` flag falls back to `+ - |`
- Every page renders within the box; long fields wrap, never
  truncate, never break the frame
- In skeleton mode, only fields listed in `fields_planned` are
  shown; an empty `evidence_plan` is rendered as `(none)`. In
  filled mode, optional fields absent from `fields` are omitted
  entirely.

## Exit codes (CLI)

- `0` — render succeeded, output to stdout
- `2` — input file missing or unreadable, or `--page-number` not
  found in the input
- `3` — manifest contract violation (slide_type not declared; required
  field absent from content.json in filled mode)

## What this skill does NOT do

- It does not parse `outline.md` (only `outline.json`) — Architect
  must emit the JSON sibling
- It does not validate copy length or specificity (that's the
  pre-render validator's job)
- It does not modify any artifact
- It does not call out to any other tool
