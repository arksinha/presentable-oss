# Outline

**Library:** consulting-serious
**Page count:** 12
**Deck shape:** Diagnosis-led — the room is aligned on the mandate ("a recommendation, not a menu"), so the deck skips a mandate-restatement, opens with the Services-vs-Equipment financial divergence as the structural diagnosis, names divestiture by page 6, and uses the back half to walk the carve-out mechanics Hannah needs to model and the timeline Liam needs to read as compatible with a clean 2028 exit.
**Thesis arc:** Diagnosis (Pages 2–3 — Services flat 6Q vs Equipment 9% YoY; the drag compounds into Thornbury's exit multiple) → forced contrast (Page 4 — turnaround vs divestiture, rejecting the Bain framing) → reframe (Page 5 — only one of the three named options protects the next-sale narrative) → recommendation (Page 6 — divest within 18 months on a credible carve-out plan) → pivot (Page 7 — section break) → carve-out path (Pages 8–10 — workstream map, P&L Hannah can model, 18-month timeline) → engagement (Page 11) → close (Page 12 — specific decision-session ask).

---

## Page 1
**Slide type:** cover
**Claim:** Northbridge's response to Project Lighthouse — a recommendation for the Industrial Services question, not a menu.
**Required content:** title (string, ≤80ch), subtitle (string, optional, ≤80ch). client_name, deck_date, prepared_by are injected from meta.
**Required evidence:** none — structural.
**Serves thesis by:** Sets the recommendation-not-menu posture from page one — Liam reads the deck as decisive before a single argument lands.

## Page 2
**Slide type:** workstream
**Claim:** Industrial Services has been flat for six quarters while the Equipment business compounds at 9% YoY — the drag is structural, not a cyclical read.
**Required content:** headline (string, ≤100ch — one-sentence claim per the workstream contract), body (paragraph, ≤120 words, 6–14 lines — argument that the divergence is structural). Page-level `evidence` array carries citations.
**Required evidence:**
- "The Services division has been flat for six quarters while the Equipment business compounds at 9% YoY. [from-file: scoping-email.md]"
- "Acme Industries is the client; the engagement subject is their **Industrial Services division** (FY25 revenue ~$640M, ~3,200 employees across 14 sites in North America). [from-file: scoping-email.md]"
**Serves thesis by:** Establishes the financial divergence the entire recommendation rests on — without this page the divestiture call reads as a posture, not a diagnosis.

## Page 3
**Slide type:** workstream
**Claim:** Thornbury's hold period closes in early 2028, so every additional quarter the Services drag stays attached compounds into a lower exit multiple at the next sale.
**Required content:** headline (string, ≤100ch), body (paragraph, ≤120 words, 6–14 lines — frame the exit-window logic as Northbridge's read of Thornbury's incentives, not as quoted strategy, per the thesis's known-risk handling note).
**Required evidence:**
- "Acme was public until 2023, when **Thornbury Capital** took them private. [user-stated] / [from-file: scoping-email.md] (file confirms 2023 take-private by Thornbury Capital)"
- "Hidden mandate read: Thornbury's hold period ends in early 2028; they need a credible exit narrative for the next sale process. With Services flat for six quarters, the Services drag tanks the next sale multiple. The 'three options' framing is real but the answer the sponsor likely wants is divestiture or aggressive carve-out — anything that lets them tell the next buyer that EBITDA is concentrated in Equipment. [user-inferred]"
- "Hidden-mandate read above is not direct attribution; user has not heard this said explicitly by anyone at Acme or Thornbury. [user-stated]"
**Serves thesis by:** Names the spine of the thesis — why timing matters and why divestiture (not turnaround) is the only option that protects the 2028 narrative. Writer must hold the `[user-inferred]` framing visibly so the page reads as a firm read, not a quoted Thornbury strategy.

## Page 4
**Slide type:** compare-2col
**Claim:** The room's real choice is turnaround versus divestiture — and only one of those protects the next-sale multiple.
**Required content:** headline (string, ≤100ch — the contrast claim), framing (paragraph, optional, ≤40 words — one-sentence frame that names the two-way choice), left_label (≤40ch, e.g., "Turnaround"), left_body (paragraph, ≤80 words — what turnaround defends and where it falls short on the multiple), right_label (≤40ch, e.g., "Divestiture"), right_body (paragraph, ≤80 words — what divestiture protects on the multiple and on the 2028 narrative).
**Required evidence:** none — structural contrast page; the supporting facts are carried by Pages 2 and 3 immediately preceding. The Writer should reference, not re-cite, the Services-flat-6Q and Equipment-9%-YoY divergence already established.
**Serves thesis by:** Forces the rejected-by-Bain framing onto the page explicitly — the deck names turnaround as the alternative and rejects it on the metric that matters (multiple at exit). Talbot will also pitch divestiture; the contrast is sharper than theirs because it's anchored to Thornbury's exit logic, not to a generic carve-out case study.

## Page 5
**Slide type:** cross-cutting-insight
**Claim:** The RFP names three options, but only one of them is compatible with telling the next buyer that EBITDA is concentrated in Equipment.
**Required content:** headline (string, ≤100ch — the named pattern), insight_body (paragraph, ≤80 words — the reframe: structural-drag/turnaround/divestiture is the surface frame; multiple-protection-or-not is the real frame), support_points (string_list, 2–4 items — compressed references back to the Services-flat data, the 2028 exit window, and the contrast on Page 4).
**Required evidence:** none — pattern page; evidence cited implicitly via support_points referencing prior pages.
**Serves thesis by:** Reframes the room's decision so that when the recommendation lands on Page 6, divestiture reads as inevitable rather than aggressive. This is the page that makes Liam read the answer as decisive.

## Page 6
**Slide type:** workstream
**Claim:** Northbridge recommends Acme divest Industrial Services within 18 months on a credible carve-out plan that protects the Equipment-concentrated EBITDA story Thornbury needs at next sale.
**Required content:** headline (string, ≤100ch — the recommendation, one sentence, named explicitly), body (paragraph, ≤120 words, 6–14 lines — why 18 months, why carve-out, why now; the 18-month window framed as the transition runway that makes the call executable, not as drift).
**Required evidence:**
- "The Services division has been flat for six quarters while the Equipment business compounds at 9% YoY. [from-file: scoping-email.md]"
- "Stated mandate: strategy review of the Industrial Services division — recommendation across three options: **structural drag (keep-and-manage), turnaround, or divestiture**. The RFP explicitly asks for 'a recommendation, not a menu.' [from-file: scoping-email.md]"
- "Hidden mandate read: Thornbury's hold period ends in early 2028; they need a credible exit narrative for the next sale process. With Services flat for six quarters, the Services drag tanks the next sale multiple. The 'three options' framing is real but the answer the sponsor likely wants is divestiture or aggressive carve-out — anything that lets them tell the next buyer that EBITDA is concentrated in Equipment. [user-inferred]"
**Serves thesis by:** This is the thesis page — names the answer in the exact form the user restated at lock. Liam votes for whoever names the answer fastest; this page is that moment.

## Page 7
**Slide type:** section-break
**Claim:** Structural pivot — diagnosis closes, the carve-out path opens.
**Required content:** section_number (string, ≤20ch — e.g., "PART TWO"), section_title (string, ≤80ch — short, 2–5 words, naming the carve-out path), framing (paragraph, optional, ≤40 words — one-sentence frame of what the next pages establish), preview_items (string_list, optional, 2–5 items — noun-phrase preview of the back half: workstreams, P&L, timeline, engagement).
**Required evidence:** none — structural page, no claim carried.
**Serves thesis by:** The deck pivots from "why divest" to "how the carve-out works"; the pause prevents the back half from reading as continued argument and signals to Hannah that the modeling-relevant pages start now.

## Page 8
**Slide type:** proof-grid
**Claim:** Four workstreams make the 18-month carve-out credible — perimeter definition, stand-alone economics, transition services, and buyer readiness.
**Required content:** headline (string, ≤120ch), intro (paragraph, optional, ≤60 words — one frame sentence), tiles (object_list, 3–6 items — each tile: label ≤30ch small-caps tag like "STREAM 01", heading ≤60ch noun-phrase name of the workstream, body ≤40 words / 2–4 lines describing what the workstream is). Closing strip optional — recommend omit unless a "what connects them" line is needed.
**Required evidence:** none — preview page that maps the back half. Evidence sits on Page 9 (stream-detail) and Page 10 (timeline).
**Serves thesis by:** Gives Hannah and Liam the mental map of the carve-out before the detail page lands — credibility on this page is the precondition for the modeling page being read as ready, not exploratory.

## Page 9
**Slide type:** stream-detail
**Claim:** The carve-out P&L can be cut cleanly enough that Hannah can model the stand-alone Services entity before June 8 without a second pass with a banker.
**Required content:** section_header (string, optional, ≤40ch — e.g., "08 / CARVE-OUT ECONOMICS"), headline (string, ≤120ch — claim about modelability), subhead (paragraph, optional, ≤60 words — frame the modeling cut), left_column_label (≤40ch — e.g., "WHAT WE KNOW"), left_column_points (string_list, 2–5 items — known facts about the Services P&L pulled from the brief, each ending in its provenance tag), right_column_label (≤40ch — e.g., "ACCELERATION LEVER"), right_column_body (paragraph, ≤80 words — the proposed P&L cut and how Northbridge stages it inside the 12-week engagement), questions (string_list, optional, 2–5 items — real open items the engagement would resolve, e.g., shared-services allocation methodology).
**Required evidence:** none required by manifest (`requires_evidence: false`); however, the left-column point list per the slide-templates spec must reproduce provenance tags in-line. Pull from the brief: "Industrial Services division (FY25 revenue ~$640M, ~3,200 employees across 14 sites in North America). [from-file: scoping-email.md]" and "The Services division has been flat for six quarters... [from-file: scoping-email.md]" — Writer reproduces tags verbatim in the bullet text.
**Serves thesis by:** This is the page Hannah came to see. If the modeling cut is credible to her, "What has to be true #1" from the thesis is satisfied — she does not need a banker pass before June 8. The page exists to give the modeler the math, not to argue.

## Page 10
**Slide type:** timeline
**Claim:** Eighteen months, sequenced milestone-by-milestone, lands the divestiture cleanly inside Thornbury's 2028 exit window with transition runway protected.
**Required content:** headline (string, ≤100ch), intro (paragraph, optional, ≤40 words), milestones (object_list, 3–7 items — each with period ≤30ch (specific dates/quarters/named events, not "soon" or "near-term"), label ≤60ch (noun-forward event name), description optional ≤30 words). Recommend 5–6 milestones spanning kickoff → perimeter freeze → stand-alone P&L → buyer outreach → signing → close, anchored to the engagement July 6 start and a close inside Thornbury's hold window.
**Required evidence:** none — milestone specificity is what carries the page. The dates that anchor it (engagement starts July 6, 2026; Thornbury hold ends early 2028) are established on Page 3 and elsewhere.
**Serves thesis by:** Frames the 18-month window as Tom Whitaker's transition runway (per thesis-handling note: do not name him, but the timeline must visibly accommodate transition) AND as a clean fit inside Thornbury's exit window. Lands "What has to be true #2" (Liam reads 18 months as compatible with the 2028 narrative) and "What has to be true #3" (the timeline is Tom's feature, not managed-around-him).

## Page 11
**Slide type:** engagement-model
**Claim:** Northbridge runs the 12 weeks in three phases — diagnostic, carve-out design, buyer-ready package — built around Hannah's modeling cadence and a single carve-out lead the room reads as accountable.
**Required content:** headline (string, ≤100ch), phases (object_list, 2–5 items — each with name ≤40ch, duration ≤40ch (specific weeks, not "phase 1"), activities (string_list, 2–5 items, verb-first), deliverables (string_list, 1–3 items, noun-first)), team_summary (string, ≤120ch — composition at a glance: partners, EMs, associates, FTE count, no hype).
**Required evidence:** none — engagement structure is positional, not claim-bearing. Anchored to the 12-week / July 6 / $1.8M ±15% constraints from the brief.
**Serves thesis by:** Answers "what does it look like if we say yes" specifically enough that the budget question doesn't open in Q&A. Differentiates from Bain (incumbent, will hedge) and Talbot (case-study volume) on shape-of-work, not on case-study count.

## Page 12
**Slide type:** close
**Claim:** Northbridge requests a 60-minute decision session with Marcus and Hannah on or before June 15 to walk the carve-out P&L cut and confirm the engagement start.
**Required content:** headline (string, ≤100ch — the ask, one sentence), body (paragraph, ≤60 words, 1–2 sentences framing the ask), next_step (string, ≤200ch — explicit: what would happen, by when, by whom; references the June 15 decision date from the brief), contact (string, optional, ≤100ch — David Chen as primary contact).
**Required evidence:** none — structural close. The decision-session request is anchored to the brief's stated decision date of June 15, 2026.
**Serves thesis by:** Closes with a specific, scheduled next step rather than a thank-you — matches the recommendation-not-menu posture set on the cover. Asks for the right room (Marcus + Hannah) to lock the deal.
