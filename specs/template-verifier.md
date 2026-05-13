# Skill: template-verifier

## Purpose
Four-layer quality gate for generated template libraries. Three layers are computable; the fourth is optional vision-LLM review with bounded structured questions. Produces structured feedback the Creator can act on.

## Invocation
- Called by `template-creator` skill after generating a library and rendering a sample
- Can be invoked standalone by the user against any `templates/{library-name}/`

## Inputs
- `templates/{library-name}/` (library to verify)
- Reference PDF (for Layer 1 fidelity checks; optional if `defaults` mode)
- Rendered `sample/deck.pdf` and intermediate HTML pages

## Outputs
- Pass/fail verdict per layer, plus overall
- `verifier-report.md` — layered findings, each with structured failure data the Creator can consume
- Retry flag and guidance (which layer failed, which check, suggested action)

## Layer 1 — Fidelity to reference (computable)
Skipped if `defaults` mode.

### 1.1 Color palette match
- Sample colors from reference PDF pages, cluster
- Compare to palette declared in library's `base.css` custom properties
- Each primary and secondary color must be within ΔE2000 ≤ 5 of the nearest reference cluster
- Fail reports: `{css-var, declared-hex, nearest-reference-hex, delta-e}`

### 1.2 Typography style match
- Heuristic: detect font style classification of reference (serif vs sans, weight, x-height)
- Library's chosen font must match classification (not the exact font — license-free substitutes acceptable)
- Fail reports: `{reference-class, chosen-font, mismatch-reason}`

### 1.3 Grid proportions
- Column count in library manifest vs detected column count in reference (tolerance ±1)
- Gutter within ±4px
- Fail reports: `{reference-grid, library-grid}`

### 1.4 Structural elements present
- Footer, page numbers, logo placement detected in reference must exist in library templates
- Fail reports: `{element, reference-page-example, library-missing-from}`

## Layer 2 — Internal consistency (computable)
Always run.

### 2.1 Single palette across templates
- All templates reference only the custom properties declared in `base.css` palette tokens
- No inline colors, no hardcoded hex outside tokens
- Fail reports: `{template, selector, offending-declaration}`

### 2.2 Consistent typography scale
- Font sizes used across templates come from a declared scale in `base.css` (e.g., `--text-xs` through `--text-5xl`)
- No arbitrary sizes (`font-size: 13.7px`)
- Fail reports: `{template, selector, offending-size}`

### 2.3 Consistent footer, logo, page-number treatment
- Footer contains the same tokens across all templates (client name, date, page number, confidentiality mark)
- Logo variant used per slide type is declared in manifest and matches rendered template
- Fail reports: `{template, expected, actual}`

## Layer 3 — Render quality (computable, via Playwright on `sample/deck.pdf` and HTML)
Always run.

### 3.1 No overflow with dummy content
- Run `post-render-validator` L1 checks against sample render
- Fail reports: same format as post-render-validator

### 3.2 Fonts load
- `post-render-validator` L6 against sample render

### 3.3 Contrast adequate
- `post-render-validator` L7 against sample render
- Logo-specific: every slide type's rendered logo has contrast ≥ 3:1 against its adjacent background — when it fails, report the variant-background pair and route to user, not Creator

## Layer 4 — Subjective aesthetic match (optional, vision-LLM, lower weight)
Skipped unless `--vision-review` flag is set or user opts in. Never the sole failure reason.

Bounded structured questions (not "does it look good"):
1. Does the deck read as consulting-tier or as a consumer marketing deck? (consulting | consumer | ambiguous)
2. Is the cover restrained or busy? (restrained | busy | overstated)
3. Do any pages feel template-y or AI-generated? (none | 1-2 pages | most pages)
4. Does typography match the reference's character? (matches | close | off)
5. Is the logo placement proportional to the reference's intent? (proportional | too small | too large | misplaced)

Vision-LLM answers each from a fixed list. Layer 4 fails only on (3 = most pages) OR (5 = misplaced). Other answers inform the Creator but do not block.

## Logic flow
```
1. Parse library + reference
2. Run Layer 1 (skip if defaults mode)
3. Run Layer 2
4. Run Layer 3
5. Optionally run Layer 4
6. Assemble verifier-report.md with per-layer outcomes and structured failure data
7. Return verdict + retry guidance
```

## Retry guidance format (consumed by Creator)
```
{
  "layer": 1 | 2 | 3 | 4,
  "checks_failed": ["1.1", "2.3"],
  "action_hints": [
    "Palette drift on --color-accent: declared #2A4C9A, reference cluster #1F4B8C",
    "Footer missing page number on close.html.j2"
  ],
  "retry_budget_remaining": 2
}
```

## Failure modes
- **Vision judgment weighted as hard fail.** Layer 4 is soft by design. If treated as blocking, Creator loops against subjective disagreement. Layers 1–3 are the real gate.
- **Palette clustering noise.** Small rendered elements (icons, chart legends) pollute the palette. Restrict sampling to large-area regions.
- **Retry loop on the same failing check.** If Layer 1 fails on the same check twice, escalate — retrying without changed logic won't help.
- **Logo contrast as Creator-fix.** Creator can't fix the user's logo. Route contrast failures on the user's own assets to the user, not back to Creator.
- **Silent pass when reference PDF is missing.** In `defaults` mode, Layer 1 is skipped but the verifier must record the skip explicitly.
