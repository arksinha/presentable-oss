# Critic Report — 2026-04-25

**Pages reviewed:** 12
**Overall verdict:** Pass with notes

## Summary

The deck is shippable. The thesis is named explicitly by Page 6, the diagnosis (Pages 2–3) carries the financial divergence the recommendation rests on, and the back half (Pages 8–11) gives Hannah and Liam a concrete carve-out path with dates, headcount, and fee. Two real refinements before render: the word "close" is overloaded on Page 11 (engagement-end vs. deal-close), and the Page 9 "model before June 8" headline can be read as inconsistent with the Page 10 "stand-alone P&L locked Q4 2026" milestone. Both route to the Writer.

## Checks run

- **C1 — Thesis service:** 12/12 serve. Every page has a one-phrase chain to the thesis (cover sets posture, 2–3 establish divergence and Thornbury logic, 4 forces the contrast, 5 reframes, 6 names the recommendation in the user's restated form, 7 pivots, 8–10 build the carve-out, 11 makes it operable, 12 asks for the room). Pages 5 and 7 are the most at-risk slide types per the rubric (cross-cutting-insight, section-break) and both earn their place.
- **C2 — Evidence trace-back:** 4 load-bearing claims spot-checked; 4 traced. The "Services flat 6Q / Equipment 9% YoY" claim, the "$640M / 3,200 employees / 14 sites" claim, the "Thornbury 2023 take-private" claim, and the "[user-inferred] Thornbury exit-window" claim all match the brief verbatim with the same provenance tags. The load-bearing `[user-inferred]` exit-window claim is correctly tagged on Page 3 and Page 6 (no over-attribution).
- **C3 — Voice consistency:** Pass. Page 2 (early diagnosis), Page 6 (mid-deck recommendation), and Page 12 (close) read as one writer — short declarative sentences, named subjects, contrast-over-assertion ("not a timing artefact and it is not the back end of a cycle"; "is not drift; it is the time the carve-out actually takes"; "named the answer and shown the path"). Banned-word scan across all field content: zero hits. Em-dash usage is disciplined (max two per page; never three).
- **C4 — Specificity:** 12/12. Every content page carries a number, date, name, or proper noun. Cover names date and parties; Pages 2–3 carry $640M, 9%, six quarters, 14 sites, 3,200 employees, 2028; Page 6 names the 18-month window; Page 9 names the June 8 modeling deadline; Page 10 names six dated milestones; Page 11 names David Chen, 7 FTE, $1.8M; Page 12 names Marcus, Hannah, Priya, June 11/12/15.
- **C5 — Weakest page:** Page 5 (cross-cutting-insight). Reasoning under "Weakest page" below.
- **C6 — Cover & close discipline:** Pass. Cover title makes a confident claim — "an answer for Industrial Services" (not "Strategic Assessment"). Close ends with a specific ask — three named windows, named participants, named confirmer, named agenda lead-time. Both clear the stricter bar.
- **C7 — Internal consistency:** Two soft tensions, no hard contradictions. (a) Page 9's "Hannah models the stand-alone before June 8" sits next to Page 10's "Stand-alone P&L locked Q4 2026" milestone — two different events under similar wording, worth a Writer pass. (b) Page 11 uses "close" to mean engagement-end ("walk the package with Hannah and Marcus before close") while the rest of the deck uses "close" for deal close (Page 10, Q1 2028). The 18-month / Q1 2028 timeline is internally self-consistent: signing Q4 2027 (~17 months from July 6, 2026 kickoff) is the divestiture milestone the thesis "within 18 months" actually rides on; close Q1 2028 is the post-signing settlement.
- **C8 — Field contract compliance:** Pass on what Critic can see. Page 6 body is 118 words against a 120-word ceiling — substantively dense, not filler-padded. Page 9 (`requires_evidence: true`, stream-detail) carries a non-empty 2-entry evidence array; both citations match the brief. No inline provenance tags inside field content (page-level array is the source). Manifest-level limits will be re-confirmed by pre-render-validator.

## Findings

### Finding 1: "Close" is used in two senses on Page 11

- **Check:** C7
- **Severity:** Warning
- **Page(s):** 11
- **Observation:** Phase 3 activities list ends with "Walk the package with Hannah and Marcus before close." In context this means before *engagement* end (week 12). Elsewhere in the deck (Page 10 milestones, Page 6 body, Page 12 next-step), "close" reads as deal close (Q1 2028) or decision (June 15). Two distinct meanings inside the same draft.
- **Why it matters:** Hannah and Liam read carefully; "close" without a qualifier next to a Q4 2027 signing milestone is the sort of ambiguity a CFO flags out loud.
- **Route:** → Writer
- **Suggested fix:** Disambiguate the Phase 3 line — name the actual moment (e.g., "before week 12") rather than "before close."

### Finding 2: Page 9 / Page 10 phrasing tension on the modeling cut

- **Check:** C7
- **Severity:** Warning
- **Page(s):** 9, 10
- **Observation:** Page 9 headline: "The Services P&L cuts cleanly enough that Hannah models the stand-alone before June 8 — without a banker pass." Page 10 milestone: "Q4 2026 — Stand-alone P&L locked." A careful read reconciles them (Page 9 = what Hannah can model from what's shown on June 8; Page 10 = when Northbridge's locked deliverable lands), but the headlines do not advertise that distinction.
- **Why it matters:** Hannah's modelability before June 8 is "What has to be true #1" in the thesis. If Liam reads Page 9's headline as promising a delivered locked P&L by June 8 and then sees Q4 2026 on Page 10, the gap reads as the firm walking back its own claim.
- **Route:** → Writer
- **Suggested fix:** Tighten Page 9's headline to name what Hannah models *off the deck* on June 8 vs. what she gets *out of the engagement* in Q4 2026. The subhead already does this work ("the lever Northbridge runs on the right; the open items the engagement closes at the bottom") — the headline should reflect it too.

### Finding 3: Page 5 is the structurally thinnest content page

- **Check:** C1, C5
- **Severity:** Note
- **Page(s):** 5
- **Observation:** Page 5 (cross-cutting-insight) reframes "three options is the surface question; multiple-protection is the real one" — but its support_points are all back-references to Pages 2/3/4 ("(Page 2)", "(Page 3)", "(Page 4)"). The page does the reframe, but it does not carry a fact of its own; it is carried by its predecessors.
- **Why it matters:** The reframe is real and earns its place — but on a deck this disciplined, the closest-to-weak page is the one that depends on others for its evidence. If page count needs to come down, this is the first cut.
- **Route:** → Architect (whether to keep) or Writer (whether to harden with one specific the prior pages don't already carry)
- **Suggested fix:** Either keep as-is (the back-references are explicit and work) or pull one fact onto the page — e.g., the specific phrasing of "EBITDA concentrated in Equipment" as Thornbury's exit narrative — so the page has at least one beat that does not exist on Pages 2/3/4.

### Finding 4: Page 6 body density worth a final read for line-range

- **Check:** C8
- **Severity:** Note
- **Page(s):** 6
- **Observation:** Page 6 body is 118 words against the 120-word ceiling and contains two long em-dash subordinate clauses ("perimeter freeze, stand-alone P&L, transition services, buyer outreach"; "a $640M aftermarket business with 3,200 people and a defensible installed base"). Substantively dense, not filler.
- **Why it matters:** workstream contract is `line_range: [6, 14]`. At 118 words across two paragraphs, the rendered-line count is the post-render-validator's call, not Critic's; flagging here so it gets a second look at render time.
- **Route:** → Producer (post-render-validator will verify line range)
- **Suggested fix:** None at copy stage. If post-render flags overflow, route back to Writer to compress one of the em-dash lists.

### Finding 5: Diagnosis section spans Pages 2–6 but section_number stays 1

- **Check:** C8
- **Severity:** Note
- **Page(s):** 2–6
- **Observation:** Pages 2–6 all carry `section_number: 1, section_name: "Diagnosis"`. Page 7 (section-break) introduces "PART TWO" without a Part One marker earlier; Pages 8–11 carry `section_number: 2, section_name: "Carve-out path"`. The pattern is internally coherent (the section-break on Page 7 is the bridge), but the cover and Page 1's lack of a section_number is a minor presentation choice the user may want to confirm.
- **Why it matters:** Cosmetic; does not affect argument. The renderer will default missing fields per the spec.
- **Route:** → User (judgment call on whether the deck wants a "PART ONE" framing on Page 2 to mirror Page 7's "PART TWO")
- **Suggested fix:** None required. If the user wants the symmetry, the Architect adds a section-break before Page 2 — but that adds a page to a 12-page deck and may not be worth it.

## Strongest pages

- **Page 6 (recommendation-divest).** This is the thesis page and it earns the role. The headline names the recommendation in the user's restated form ("divest Industrial Services within 18 months on a credible carve-out"), and the body refuses to hedge: "Eighteen months is not drift; it is the time the carve-out actually takes — perimeter freeze, stand-alone P&L, transition services, buyer outreach — done in a sequence the next buyer will read as clean." Liam reads this as decisive on first pass.
- **Page 4 (turnaround-vs-divestiture).** The contrast lands hard because both columns argue at the same level — turnaround on its own terms, then rejected on the calendar that matters: "a turnaround that has not yet bent the growth curve in 2027 still presents to the next buyer as a flat line attached to a compounding one — which is the multiple problem you started with." Steel-mans turnaround (defends the operator's instinct), then dismantles it. This is what good consulting comparison looks like.
- **Page 12 (close).** The close is the discipline the spec rewards: "Northbridge holds three windows on June 11, 12, and 15 for a 60-minute session with Marcus Reyes and Hannah Okonkwo. Priya Mehta to confirm; Northbridge sends the agenda 48 hours ahead." Named participants, named confirmer, named dates, named lead-time. No "we look forward to."

## Weakest page

- **Page 5 (multiple-protection-frame).** Closest-to-weak by the **claim-strength** criterion. The reframe ("three options is the surface question; multiple-protection is the real one") is a real insight, and the page is positioned correctly between Page 4's contrast and Page 6's recommendation. But all three support_points end with explicit back-references to Pages 2, 3, and 4 — the page carries no specific that doesn't already exist on a prior page. On a 12-page deck this is acceptable structural work; on a tighter deck it would be the first cut. The one fix that would harden it: pull one beat (e.g., the literal "EBITDA concentrated in Equipment" framing the next buyer hears) onto the page so the reframe has a fact of its own rather than only being a synthesis.

## Recommendations

1. Writer pass on Page 9's headline to disambiguate "model the stand-alone before June 8" from Page 10's "Stand-alone P&L locked Q4 2026" milestone (Finding 2). Highest-value refinement — touches the thesis's "What has to be true #1."
2. Writer pass on Page 11's "before close" phrasing in the Phase 3 activities list (Finding 1). Single-word fix; removes a real ambiguity for Hannah and Liam.
3. Architect/Writer judgment call on Page 5 (Finding 3). Keep as-is is defensible; harden with one page-native specific is better. Page count is 12; not under pressure to cut.
