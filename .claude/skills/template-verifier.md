# Skill: template-verifier

Four-layer quality gate that runs after the Template Creator produces a
library. Layers 1–3 are deterministic; Layer 4 is bounded vision review
that informs but does not gate. Produces a `verification-report.md` and
a structured retry feedback dict the Creator can act on.

Canonical behavior spec lives at `specs/template-verifier.md`. This file
is the runtime guide. Helpers live in `.claude/skills/template_verifier.py`.

## Invocation model

The skill has two layers, mirroring the Creator:

1. **Deterministic Python helpers** — palette extraction & comparison,
   manifest parsing, CSS scans, sample render invocation, post-render
   validator integration. All computable. No LLM calls.
2. **Driver-side vision** — F2–F6 fidelity checks and Layer 4 use the
   driving agent's vision (Claude reading rasterized pages with the
   Read tool). The driver supplies structured findings that the
   Verifier folds into the final report.

Verdicts:

| Verdict | Meaning |
|---|---|
| `PASS` | All Layer 1–3 checks passed. Layer 4 informational. Library is ready for use. |
| `PASS_WITH_NOTES` | Warnings exist or user-action findings (e.g., missing logo input) exist but no creator-actionable errors. Library is usable; the user-action section names what would still need user input to close the gap. |
| `NEEDS_RETRY` | **Creator-actionable** errors exist (severity=ERROR AND `user_action_required` is False). User-action findings do NOT trigger retry — the Creator has nothing to fix without user input. |
| `ESCALATE_TO_USER` | Retries exhausted, OR Layer 1 failures the Creator structurally cannot fix, OR Layer 4 strongly disagrees with the other layers. |

### Finding `user_action_required` flag

A finding may carry `user_action_required: true` to signal that the
finding cannot be auto-fixed by the Creator's retry loop — it requires
user input (e.g., supplying a missing logo file, changing the spec, or
accepting an omission). User-action findings:

- Don't trigger `NEEDS_RETRY` — `compute_verdict` only counts
  creator-actionable errors (severity=ERROR AND `user_action_required`
  is False).
- Are surfaced in a dedicated **"User action required"** section in
  the verification report, separate from the main findings list.
- Appear in the `user_actionable` partition of the retry-guidance JSON
  (`creator_actionable` is the partition the orchestrator feeds back
  into `tc.remediate()`).

## Inputs

| Input | Required? | Path |
|---|---|---|
| Library directory | yes | `templates/{library-name}/` |
| Reference PDF | yes (Layer 1, Layer 4) | the deck the library is supposed to match — pass `templates/{lib}/samples/sample.pdf` for self-check |
| Vision findings | optional | structured dict the driver supplies for F2–F6 and Layer 4 |
| Retry count | optional, default 0 | which retry pass we're on; affects escalation logic |
| Threshold | optional, default `moderate` | Layer 4 similarity threshold |

## Outputs

```
templates/{library-name}/
  verification-report.md
```

Plus the function returns a dict:

```python
{
    "verdict": "PASS" | "PASS_WITH_NOTES" | "NEEDS_RETRY" | "ESCALATE_TO_USER",
    "retry_count": int,
    "retry_budget_remaining": int,  # 3 - retry_count when verdict == NEEDS_RETRY
    "findings": [
        {
            "layer": "F1" | "F2" | ... | "C1" | ... | "R1" | ... | "A1" | "A2",
            "severity": "ERROR" | "WARNING" | "NOTE",
            "description": str,
            "remediation": str,
            "specific_targets": [str],   # files the Creator should edit
        },
        ...
    ],
    "report_path": str,
}
```

## The four layers

### Layer 1 — Fidelity to reference

Skipped if reference is missing or `defaults` mode. Six checks.

| Check | Type | What |
|---|---|---|
| **F1** color palette match | deterministic | Compare manifest palette colors to the reference's most-prevalent colors (perceptual distance). Failures specify which manifest color didn't have a near-match in the reference and the nearest-found-distance. |
| **F2** typography family | driver-vision | Reference uses serif vs sans vs mixed for headings vs body? Library manifest declares the same? |
| **F3** section marker presence | driver-vision | Reference has small-caps/tracked section markers on content pages? Library renders them? |
| **F4** cover treatment | driver-vision | Reference cover background light or dark? Headline color? Library cover matches? |
| **F5** logo placement | driver-vision | Two modes. **Mode A**: logo file was supplied to the Creator but the library doesn't render it → ERROR (creator-actionable). **Mode B**: reference shows a persistent logo/wordmark on every page but no logo file was supplied as input → WARNING with `user_action_required: true` (the user must supply the logo file or accept the omission; the Creator can't auto-fix). |
| **F6** structural elements | driver-vision | Top accent rules, divider patterns, side bars in reference? Library has them? |
| **F7** persistent-element completeness | driver-vision | Discovery-driven: which visual elements appear on every (or nearly every) reference page but are missing from the library? List-valued — multiple findings possible. Each finding is classified: structural-and-creator-fixable (ERROR), implied-input-missing (WARNING + `user_action_required: true`), or unfixable (WARNING + `user_action_required: true`). Differs from F4/F6 by being open-ended discovery, not a check against a predefined element. |

### Layer 2 — Internal consistency

Always runs. Five checks, all deterministic.

| Check | What |
|---|---|
| **C1** single palette | All hex codes in CSS+HTML are in the manifest's declared palette (or in the universal exemption list — pure white/black). Failures list rogue hex codes and where they appear. |
| **C2** type scale | Font sizes in CSS files match the manifest's declared `--text-*` tokens. No arbitrary `font-size: 13.7px`. |
| **C3** footer treatment | All content templates inherit the same footer block from `_base.html` (or override consistently). |
| **C4** section marker | Same — content templates use the section_marker block consistently. |
| **C5** logo placement | If the manifest declares a logo, all relevant templates use the same placement and size. |

### Layer 3 — Render quality

Always runs. Four checks.

| Check | How |
|---|---|
| **R1** sample renders | Invoke `render.py` with the library's `samples/content.json`. Capture exit code and stderr. |
| **R2** fonts load | Delegated to `post_render_validator.py` L6. |
| **R3** no overflow | Delegated to `post_render_validator.py` L1. |
| **R4** contrast adequate | Delegated to `post_render_validator.py` L7. |

### Layer 4 — Subjective aesthetic match

Driver-vision only. Two questions, each with a fixed answer set:

| Check | Question | Answer set |
|---|---|---|
| **A1** visual similarity | Render a sample page; show alongside the reference's same-type page. Same visual language? | `high` / `moderate` / `low` |
| **A2** aesthetic coherence | Show all 12 rendered slide types. Do they feel like one design system? | `coherent` / `mostly coherent` / `inconsistent` |

Layer 4 is **informational**. A1=`low` or A2=`inconsistent` is escalated as a soft warning to the user but does not by itself trigger `NEEDS_RETRY`.

## Routing failures back to the Creator

When Layer 1, 2, or 3 produces ERROR-severity findings, the Verifier's
return value carries structured feedback. Each finding has:

- `layer`: which check
- `severity`: ERROR / WARNING / NOTE
- `description`: specific (page, file, hex code, ratio number)
- `remediation`: actionable (named file to edit, named change to make)
- `specific_targets`: list of file paths the Creator should edit

The Creator consumes this and attempts a remediation pass. The
Verifier re-runs after each remediation. Maximum **3 retry cycles**
before escalating.

## Escalation gates

The Verifier returns `ESCALATE_TO_USER` when:

- **3 retries exhausted** without `PASS`. Creator can't converge.
- **Layer 1 failure the Creator structurally can't fix.** E.g.,
  reference uses a font that doesn't exist on Google Fonts and the
  Creator's token-only approach can't add a self-hosted font without
  user input. Detected by: same Layer 1 check failing on retry 2.
- **Layer 4 disagrees strongly** with Layers 1–3 PASS verdict.
  "Looks fine programmatically but feels off."

Escalation messages are specific: name what failed, what was tried,
what the user's options are.

## Procedure

```
1. Verify inputs exist (library dir, manifest.json, reference PDF if expected)
2. Run Layer 2 (deterministic, always runs)
3. Run Layer 3 (deterministic, always runs)
4. Run Layer 1 deterministic checks (F1 only — palette)
5. If vision_findings supplied, fold in F2–F6 + A1–A2 results
   else mark them "skipped — driver assessment needed"
6. Compute verdict from severities
7. Write verification-report.md
8. Return structured dict with verdict + findings + retry guidance
```

## Failure modes

- **Reference and library aren't comparable** (different page counts,
  different layouts). Don't fail Layer 1 just because they differ in
  length. Layer 1 checks visual language, not page-by-page match.
- **Vision-LLM hallucination.** Driver-supplied findings should be
  structured (yes/no, hex codes, classified categories), not free-form.
- **Verifier flagging issues the Creator can't fix.** If Layer 1
  fails on the same check across two retries, escalate to user
  rather than burning the third retry.
- **Layer 4 over-influencing the verdict.** Layer 4 informs; doesn't
  gate.
- **Silent pass when reference PDF is missing.** Record the skip
  explicitly; do not silently produce PASS.

## CLI

```bash
# Full verification (deterministic only — vision findings recorded as pending)
python3 .claude/skills/template_verifier.py verify \
    --library templates/consulting-style-bold \
    --reference presentations/{slug}/source/Wissen_CS_Acceleration_Deck.pdf

# With pre-computed vision findings (driver supplies after visual analysis)
python3 .claude/skills/template_verifier.py verify \
    --library templates/consulting-style-bold \
    --reference presentations/{slug}/source/Wissen_CS_Acceleration_Deck.pdf \
    --vision-findings /tmp/wissen-vision.json
```
