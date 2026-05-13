# Skill: pre-render-validator

## Purpose
Deterministic content-level checks on `content.json` before HTML generation. All checks are computable — no AI judgment. Failures block the render and route to the upstream agent best positioned to fix.

## Invocation
- Called by Producer immediately after building `content.json` from approved copy.
- Must pass before Jinja binding.

## Inputs
- `content.json` (per the JSON schema in `specs/artifact-flow.md`)
- `templates/{active-library}/manifest.json` (for field contracts)
- `specs/voice-guide.md` banned-word list (loaded at runtime)

## Outputs
- Pass/fail boolean
- Failure list: `{page_number, page_id, check_id, severity, message, route}`
- Appended to `presentations/{slug}/artifacts/render-report.md`

## Checks (run all, report all failures — do not short-circuit)

### C1 — Schema validity
Each page in `content.json` conforms to the slide type's field contract in the manifest. Missing required field, wrong type, or extra unknown field → fail.
**Route:** Writer (missing field) or Producer (extra field suggests pipeline bug).

### C2 — Headline present and within limit
Every page that declares a `headline` field in its contract has non-empty content. Character limit from manifest per slide type; default 80.
**Route:** Writer.

### C3 — Body word limit
Per-page body content within the word limit declared in the manifest for that slide type. Default: varies by type (cover ≤ 25, workstream ≤ 120, close ≤ 60).
**Route:** Writer.

### C4 — Required page types present
At minimum: `cover`, `close`. If `outline.md` declared a `mandate-restatement`, enforce it. Manifest may declare additional required types (e.g., confidentiality).
**Route:** Architect.

### C5 — Evidence citations on substantive pages
For each page with `requires_evidence: true` in its manifest contract, at least one citation in the page's `evidence` or `citation` field, matching the provenance format from the research brief (`[from-file:]`, `[from-web:]`, `[user-stated]`, `[user-inferred]`, `[user-gut]` — though `user-gut` triggers a soft warning).
**Route:** Writer (missing citation), Researcher (if the evidence itself is missing from research).

### C6 — Banned hype words absent
Case-insensitive scan across all text fields (headline, body, bullets, caption) against the banned list in `voice-guide.md`. Any hit → fail with the page, field, and offending token.
**Route:** Writer.

### C7 — Specificity on substantive pages
Pages with `requires_specificity: true` in the manifest contract must contain at least one of: a digit-bearing token (number, percent, currency, date) OR a proper noun (capitalized non-sentence-initial token matching a simple heuristic — first-pass; see failure mode).
**Route:** Writer.

### C8 — Footer and confidentiality marks
Every page carries the footer tokens declared in the manifest (typically client name, date, confidentiality mark). Missing → fail.
**Route:** Producer (if the template injects these — fix pipeline) or Writer (if the field contract makes them copy responsibility).

### C9 — Caveat density
No paragraph in any body field contains more than one hedging word from a configured list (`often`, `typically`, `generally`, `in many cases`, `may`, `might`, `could`). Two or more in the same paragraph → fail.
**Route:** Writer.

### C10 — Required-sequence (archetype overlay)
For the active archetype's `structure.required_sequence`, every entry's `slide_type` count and `position` (`first` / `last`) must be satisfied. Banned slide types must not appear; allowed-list entries must be respected when set.
**Route:** Architect.

### C11 — PPTX field-type gate
**Only fires when the pipeline is going to emit PPTX (`--format pptx` or `--format both`).** For each typed field on each page, verify it is one of the natively-renderable kinds (`table`, `image`). Future archetypes adding `chart` / `embed` / etc. halt with a Writer-routed finding pointing at the archetype's `controls` block.

Also enforces the active archetype's `controls.tables_supported` and `controls.image_fields_supported` knobs: a `table` field on an archetype with `tables_supported=false` halts; same for `image_fields_supported=false`.

The PDF pipeline is format-agnostic for typed fields — it falls through to the typed-field partials (`_table.html`, `_image.html`) — so C11 is silent under `--format pdf`. C1–C10 remain format-agnostic.

**Route:** Writer (re-author the field as a flattened table or image).
**Rationale:** `2026-05-03-pptx-output-design.md` §10.1.

## Severity
- **Block** — must be fixed before render (C1, C2, C4, C5, C6, C8, C10, C11)
- **Warn** — logged but does not block (C7 proper-noun heuristic false positives, C9 in prose-heavy pages)

v1 has no user override path. A block is a block. (See `open-questions.md` — this is a known friction point; recommending a future explicit override with logging rather than a silent bypass.)

## Logic flow
```
1. Load content.json and manifest
2. For each page in declared order:
   a. Run C1–C9 (always); C10 if archetype loaded; C11 if `--format` includes pptx
   b. Collect failures with page, field, severity, route
3. Aggregate. If any Block-severity failure, return fail.
4. Emit failure list to Producer.
```

## Failure modes
- **False positives on specificity.** Proper-noun detection via capitalization heuristic misses lowercase brands (e.g., "eBay") and flags sentence-initial caps. Acceptable for v1 as a Warn; revisit if it causes pain.
- **Banned-word false positives.** "Robust" can appear in legitimate contexts (statistical robustness). v1 bans the word; Writer rephrases. Preferred to false negatives.
- **Citation format drift.** If research-brief tags don't match the regex the validator expects, this throws false failures. Keep tag format in one place (`artifact-flow.md`) and validate against that.
- **Silent pass on missing manifest.** If the manifest doesn't declare a contract for a slide type, the validator should fail loud, not skip silently.
