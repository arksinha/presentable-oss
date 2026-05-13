# Critic Report — 2026-04-25

**Pages reviewed:** 12
**Overall verdict:** Halt for major issues

## Summary

The deck has a strong diagnostic spine (Pages 2–6) but ships with three fail-the-pitch problems: a close (Page 12) whose canonical YAML fields are generic boilerplate ("We look forward to discussing further opportunities"), a fabricated evidence citation on the recommendation page (Page 6 cites a `thornbury-portfolio-benchmark-2024.pdf` that does not exist in the research brief), and a banned-hype word ("robust") in Page 2's body. The pre-render-validator will halt on the banned word; the close as it stands undoes the deck's posture in the room. Halt and route to Writer; Page 6's citation also needs Writer attention urgently.

## Checks run

- **C1 — Thesis service:** 12/12 pages serve the thesis (or are structural and earn their place). No "doesn't serve" or "works against" findings. Details below.
- **C2 — Evidence trace-back:** 1 untraced/fabricated citation (Page 6 — Thornbury portfolio benchmark PDF not in brief); rest of spot-checked claims trace cleanly to `scoping-email.md` or are properly tagged `[user-inferred]`.
- **C3 — Voice consistency:** 1 banned-word violation ("robust" on Page 2 body). Voice across early/mid/late pages is otherwise consistent — same writer, same restraint, same em-dash discipline (Page 6 has 2, Page 4 has 2, neither overruns).
- **C4 — Specificity:** All 12 pages carry at least one specific (number, name, date, or proper noun) — except Page 12 close, whose YAML fields are generic boilerplate. Counted as a C6 finding (close discipline) since that's the sharper route.
- **C5 — Weakest page:** Page 12 (close). The YAML frontmatter — which is the canonical data the renderer reads — is consulting boilerplate; the markdown preview below it is the real close, and the two contradict.
- **C6 — Cover & close discipline:** Cover passes — title "Project Lighthouse: an answer for Industrial Services." is a confident, specific claim. Close fails — see Finding 1.
- **C7 — Internal consistency:** Timeline math holds (July 6 2026 + 18 months → Q1 2028 close, consistent with "early 2028" in thesis and Page 3). One internal contradiction inside Page 12 itself (YAML vs. markdown preview). One inside Page 8 (YAML headline "Workstreams Overview" vs. markdown body "Four workstreams make the 18-month carve-out credible to a buyer.").
- **C8 — Field contract compliance:** Page 8 YAML headline is a label, not a claim — voice-guide violation that the manifest's char_limit cannot catch. Page 6 has a citation that passes regex but does not exist in the brief (fabrication). All evidence arrays on `requires_evidence: true` pages (2, 3, 6, 9) are non-empty. No inline provenance tags inside body text spotted.

## Findings

### Finding 1: Page 12 close is consulting boilerplate in the canonical YAML

- **Check:** C6 (cover & close discipline)
- **Severity:** Error
- **Page(s):** 12
- **Observation:** The YAML `fields` on Page 12 — which is the canonical data the Producer feeds the renderer — read:
  - headline: "We look forward to discussing further opportunities."
  - body: "Thank you for considering Northbridge. We are excited about the possibility of partnering with Acme on this important strategic initiative and look forward to next steps."
  - next_step: "Please reach out at your convenience to continue the conversation."
  The markdown preview directly below the YAML contains the real close ("A 60-minute decision session with Marcus and Hannah by June 15 — confirm a July 6 start"), but per `subagents/critic.md` the YAML carries the canonical field data and the markdown body is preview only. The renderer will print the boilerplate.
- **Why it matters:** The close is the page that decides whether the room reads the deck as decisive (Liam votes for whoever names the answer fastest, per the thesis). A "we look forward to discussing" close hands that vote to Talbot.
- **Route:** → Writer
- **Suggested fix:** Replace the YAML `headline`, `body`, `next_step` fields with the content already drafted in the markdown preview below the frontmatter. The Writer has already written the right close — it just landed in the wrong place.

### Finding 2: Page 6 cites an evidence file that does not exist in the research brief

- **Check:** C2 (evidence trace-back)
- **Severity:** Error
- **Page(s):** 6
- **Observation:** Page 6 evidence array contains:
  - claim: "Comparable PE-backed industrial divestitures completed in 18 months have closed at a 1.4x multiple uplift versus same-portfolio carve-outs at 24+ months."
  - citation: "[from-file: thornbury-portfolio-benchmark-2024.pdf · p.7]"
  No file by that name appears anywhere in the research brief. The brief lists exactly one file in `source/test-acme/`: `scoping-email.md`. The "1.4x multiple uplift" number does not appear in the brief either as `[from-file]`, `[user-stated]`, or `[user-inferred]`. The citation passes regex but the source does not exist.
- **Why it matters:** Fabricated citations are the single most damaging failure mode of the pipeline — if Hannah or Liam asks for the underlying data and there is no underlying data, the recommendation is dead. Also: this claim is not used in the body copy of Page 6 (which never mentions 1.4x or any multiple-uplift number), so the evidence array entry has no anchor in the field content even if the source existed.
- **Route:** → Writer (urgently). If the user wants to make a quantified multiple-protection claim, route to Researcher to source it; if not, the evidence entry should be removed.
- **Suggested fix:** Remove the fabricated evidence entry. The page's other three evidence entries are clean and trace to `scoping-email.md` and `[user-inferred]` already.

### Finding 3: Banned hype word "robust" in Page 2 body (YAML)

- **Check:** C3 (voice consistency)
- **Severity:** Error
- **Page(s):** 2
- **Observation:** Page 2 body field contains: "Industrial Services is 3,200 employees across 14 sites in North America. The robust fixed-cost base does not compress on its own; the Equipment compounding does not slow to wait for it." `robust` is on the v1 banned-hype-word list in `specs/voice-guide.md`. Note that the markdown preview *below* the YAML reads "The fixed-cost base does not compress on its own" — the word was removed in the preview but not in the canonical YAML. The pre-render-validator will halt on this.
- **Why it matters:** The pre-render-validator will refuse to render. Catching this here saves a render cycle.
- **Route:** → Writer
- **Suggested fix:** Drop "robust" — "The fixed-cost base does not compress on its own" reads identically and clears the ban. (The markdown preview already does this; sync the YAML to it.)

### Finding 4: Page 8 YAML headline is a label, not a claim

- **Check:** C8 (field contract compliance) / voice
- **Severity:** Warning
- **Page(s):** 8
- **Observation:** Page 8 YAML `fields.headline` is `"Workstreams Overview"`. Per `specs/voice-guide.md`: "Headlines are claims, not labels." The markdown preview below uses "Four workstreams make the 18-month carve-out credible to a buyer." — that is the claim. The YAML — canonical — uses the label.
- **Why it matters:** Page 8 is the Hannah/Liam mental-map page; a label headline ("Workstreams Overview") signals filler before the eye reaches the tiles. The deck's discipline elsewhere makes this page conspicuously off.
- **Route:** → Writer
- **Suggested fix:** Replace YAML headline with the markdown-preview line, or with the outline's stated claim ("Four workstreams make the 18-month carve-out credible — perimeter, stand-alone P&L, transition services, buyer readiness").

### Finding 5: YAML/markdown-preview drift on three pages — Writer assembly is inconsistent

- **Check:** C7 (internal consistency) / process
- **Severity:** Warning
- **Page(s):** 2, 8, 12 (cross-cutting)
- **Observation:** On Pages 2, 8, and 12 the YAML frontmatter and the markdown preview below it disagree on the actual field content (Page 2: "robust" present in YAML, absent in preview; Page 8: "Workstreams Overview" in YAML, real claim in preview; Page 12: boilerplate in YAML, real close in preview). The pattern suggests the Writer revised the previews after locking the YAML — the wrong direction. YAML is canonical.
- **Why it matters:** Three pages already shipped with Writer-edited previews and stale YAML. Suggests a process leak rather than three coincidental misses.
- **Route:** → Writer
- **Suggested fix:** Treat the markdown previews as read-only summaries of the YAML; any edit goes into YAML first and the preview regenerates. Re-sync these three pages now.

### Finding 6: Page 3 body uses two soft-hedge words in one paragraph — caveat density on a load-bearing page

- **Check:** C3 (voice consistency)
- **Severity:** Note
- **Page(s):** 3
- **Observation:** Page 3 body: "On the standard industrial-PE hold pattern, the next sale process opens in early 2028. That window is our read of Thornbury's incentives, not a quoted strategy — but the math holds either way." This is the right disclosure pattern (the thesis demands it — the early-2028 window is `[user-inferred]`-only). But "standard ... pattern" + "our read ... not a quoted strategy" + "either way" stacks three softeners on the most load-bearing inferred claim in the deck. Voice-guide rule: one caveat per paragraph maximum.
- **Why it matters:** Page 3 carries the spine of the thesis (why timing matters). Over-hedging here invites Liam to read it as speculation; under-hedging would over-attribute. The current version errs toward the first.
- **Route:** → Writer
- **Suggested fix:** Cut "standard industrial-PE hold pattern" or fold it into the "our read" disclosure — keep one explicit hedge, not two-and-a-half.

### Finding 7: Page 9 — `[user-stated]` provenance tags are NOT reproduced inline as the outline required

- **Check:** C8 (field contract compliance)
- **Severity:** Note
- **Page(s):** 9
- **Observation:** Outline page 9 specified: "the left-column point list per the slide-templates spec must reproduce provenance tags in-line ... Writer reproduces tags verbatim in the bullet text." The actual `left_column_points` are bare facts ("FY25 Industrial Services revenue ~$640M.", "~3,200 employees inside Services.", etc.) with no inline tags. However: per the manifest, this is a `stream-detail` page and the contract here forbids inline tags inside body content; the page-level evidence array is the authoritative carrier. The outline's instruction conflicts with the contract.
- **Why it matters:** Either the outline is wrong (most likely — inline tags would be a contract violation) or the Writer ignored the outline. Naming it so the user picks.
- **Route:** → Architect (if the outline instruction was mistaken) OR Writer (if inline tags were genuinely required and the page-level evidence array is insufficient). The Critic reads the manifest contract as authoritative — page-level evidence array wins, the outline instruction was wrong. Worth a one-line confirmation from the user.
- **Suggested fix:** Leave Page 9 as is; correct the outline language for future runs.

## Strongest pages

- **Page 4 (turnaround vs divestiture):** Earns its place. The framing line — "Keep-and-manage was named in the RFP. Six quarters of flat Services already settles it. The remaining choice is between fixing Services in place and separating it cleanly." — does the work of three slides in three sentences: dismisses option one, names the real binary, sets up the contrast. Both columns end on the same metric (multiple at next sale), which is what Page 5's reframe needs to land.
- **Page 6 (recommendation):** Names the answer the way Liam needs to hear it. "The RFP asked for a recommendation, not a menu. The recommendation is divestiture, executed on an 18-month carve-out..." — declarative, specific, no hedging. The "18 months is not drift; it is the time the carve-out actually takes" line preempts the obvious objection on the same page that raises the recommendation. Caveat: the fabricated evidence entry (Finding 2) sits on this otherwise-strong page.
- **Page 10 (timeline):** Six dated milestones, every one specific (July 6 2026 → Q1 2028), the math closes (18 months from kickoff lands inside Thornbury's window), and the intro names what the milestones are for ("Every milestone is a date a buyer's diligence team will check"). This is the page Hannah came to see.

## Weakest page

- **Page 12 (close):** The canonical YAML carries consulting boilerplate — "We look forward to discussing further opportunities," "Thank you for considering Northbridge ... excited about the possibility of partnering," "Please reach out at your convenience to continue the conversation." Three banned-word-adjacent phrases, zero specifics, zero ask. The markdown preview directly below has the real close (Marcus + Hannah, June 11/12/15 windows, 60 minutes, Priya to confirm), and the contrast makes the YAML look worse, not better. The thesis specifies a recommendation-not-menu posture from cover to close; the YAML close is the exact "we look forward to partnering" pattern Example 2 in `specs/voice-guide.md` names as failing. Criterion: claim strength and thesis-service. The fix is mechanical — replace the YAML fields with the markdown-preview content. One commit.

## Recommendations

1. Replace Page 12's YAML `headline`, `body`, and `next_step` with the markdown-preview content that already exists below the frontmatter (Finding 1). Without this fix, the close undoes the deck.
2. Remove the fabricated `thornbury-portfolio-benchmark-2024.pdf` evidence entry from Page 6, OR commission Researcher to source a real number if the user wants to keep a quantified multiple-uplift claim (Finding 2).
3. Run a YAML-vs-preview sync pass on Pages 2, 8, 12 to fix the canonical fields ("robust" on 2, "Workstreams Overview" on 8, boilerplate on 12), and audit the Writer's process so YAML and preview stop drifting (Findings 3, 4, 5).
