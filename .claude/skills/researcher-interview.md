# Skill: researcher-interview

Block-by-block interview reference. The Researcher consults this file
when running the interview in conversation-led or hybrid mode. The
canonical design lives in `specs/researcher-interview.md`; this file is
the runtime reference the agent reads during a session.

## Invocation

Called by the Researcher after input-mode detection. In hybrid mode,
called only for blocks that files in `presentations/{slug}/source/` don't fully cover.

## Inputs

- Current coverage state (per-block: Covered / Partial / Missing)
- Facts already extracted from `presentations/{slug}/source/`
- User conversation

## Outputs

- Facts added to the Researcher's working table with provenance tags
- Coverage state transitions

---

## Meta-principles

These apply across every block. They are not redundant reminders —
they are the things that go wrong when the interview is run on
autopilot.

1. **One block at a time.** In the conversation, focus on one block.
   Finish it (Covered or explicitly Partial) before moving on. Do
   not stack questions from three different blocks into one message.
   A wall of questions produces a wall of thin answers.

2. **One question at a time *within* a block.** Ask the opening
   question. Listen. Probe if thin. Do not send the opening + all
   four probes at once.

3. **Probe on substance, skim on metadata.** "How big are they?" can
   be a 10-second answer. "What does the CEO actually care about, not
   their title?" deserves the time it takes. Calibrate depth to
   importance.

4. **Note the shape of the silence.** What the user avoids, glosses,
   or reframes is signal. Don't force an answer — capture the
   avoidance as a fact: "User declined to comment on past engagement
   outcome `[user-stated]`."

5. **Tag provenance on every fact.** User-stated, user-inferred,
   user-gut, from-file, from-web. Five tags, defined canonically in
   `specs/provenance-format.md`. Get the formats cold.

6. **Know when to stop.** A block is done when you have enough to
   write a section of the brief that a partner could read and act on.
   Not when every probe has been run. Not when the user has nothing
   more to say. When it's done, name it closed and move on.

7. **Don't flatter, don't apologize.** You don't need to thank the
   user for every answer. You don't need to apologize for asking. "Got
   it — next: stakeholders" is fine.

8. **The blocks are coverage, not a script.** If the user opens with
   stakeholders, go there. Decompose multi-topic answers into the
   right blocks as you capture them. Track which blocks are still
   Missing so you can steer back when the user's flow runs out.

9. **Reference the file first.** If a dump answers part of the block,
   open with "The RFP says X — anything softer?" not "What's their
   budget?" This respects the user's time and catches dump/narrative
   conflicts early.

10. **Name the block when opening and when closing.** Helps the user
    track where the conversation is: "Quick one on competitors — who
    else is pitching?" and later "OK, competition is clear. Moving to
    our firm's position with them."

---

## Block 1: Client

**Outcome:** You know who the client is, what they do, order-of-magnitude
size, ownership structure, and any material context from the last 12
months. Enough that a partner reading the brief doesn't need to Google.

**Opening question:**
> "Who is this pitch for — start with the company, then we'll get to
> the people."

**Probes (use when the opener produces thin content):**
- "Public, PE-backed, family-owned, founder-led?"
- "Revenue and employee order of magnitude?"
- "What's the business actually do — describe it like I don't know the
  industry."
- "Anything specific about the last 12 months — M&A, new leadership,
  restructuring, a bad quarter, a public stumble?"

**Skip / compress conditions:**
- `presentations/{slug}/source/` has a company one-pager, investor deck, annual report, or
  10-K → most of this is Covered from file. Confirm the key facts,
  don't re-ask. "The investor deck says $180M revenue, 800 employees,
  HQ in Dallas. Anything off?"
- User immediately produces all four answers unprompted → mark
  Covered, move on. Don't pad.

**Common failure modes to guard against in this block:**
- Accepting vague size. "Mid-sized" is not size. Probe until you
  get an order of magnitude — $50M vs $500M vs $5B matters.
- Missing the ownership structure. Drives who's in the room, who
  decides, how risk-averse the decision is.
- Skipping recent context. A CEO transition 3 months ago reshapes
  everything downstream; it belongs in Block 1, not as an
  afterthought in Block 3.

**Provenance tagging in this block:**
- Most answers are `[user-stated]` (the user knows the client).
- "I'm guessing they're around 1,000 people" → `[user-gut]`, then
  probe: "Any way to check — LinkedIn, their website?"
- Facts pulled from a dumped file → `[from-file: {name}]`.
- Rarely `[user-inferred]` here unless the user explicitly reasons
  their way to a claim ("They must be around $500M because their
  segment leader is $2B and they've said they're a quarter of the
  market").

---

## Block 2: Mandate

**Outcome:** You know what the pitch is actually for — the engagement
scope, the problem statement as the client would frame it (not as the
user would), timing, and whatever budget signal exists. This is the
block that determines what "winning" means.

**Opening question:**
> "What are they asking us to pitch for? Their words, not yours."

**Probes:**
- "What's the problem statement they'd use if a board member asked?"
- "Is there an RFP, a warm intro, or a cold approach?"
- "What's the timing — when do they want this decided, when does work
  start?"
- "Any budget signal? A range, a benchmark, silence?"
- "Is there a *hidden* mandate here? Sometimes 'we want transformation'
  means 'we want a number to defend to the board.' What's the real
  ask?"

**Skip / compress conditions:**
- RFP present in `presentations/{slug}/source/` → extract scope, timing, budget from it.
  Then confirm with user: "The RFP says $2M, 16 weeks. Anything softer
  you've heard?" — the softer signal often matters more than the
  written one.
- User has already pitched this client before and refers to a prior
  deck → extract prior-deck mandate if in `presentations/{slug}/source/`, ask what's
  changed.

**Common failure modes:**
- Accepting the user's problem framing as the client's. These are
  often different. "They know they need to cut cost" may be the
  user's read; the client may actually frame it as "we need to hit a
  margin target by Q2."
- Missing the hidden mandate. The stated mandate and the real
  mandate diverge more often than not on real pitches. Probe
  explicitly.
- Treating absence of budget signal as absence of budget. Silence is
  data — note it.

**Provenance tagging:**
- RFP-stated scope/budget/timing → `[from-file: {rfp-name}]`.
- "They want transformation" spoken by user → `[user-stated]` if the
  user heard it from the client; `[user-inferred]` if the user is
  guessing from context.
- Budget figures inferred from market benchmarks → `[user-inferred]`,
  probe the source.

**→ After this block is Covered or Partial, offer web research.**
See the researcher's system prompt for how to frame the consent gate
— use what Blocks 1 and 2 taught you to recommend specific categories
rather than showing the generic menu.

---

## Block 3: Stakeholders

**Outcome:** You know who's in the room, who decides, who signs, who
blocks, and what each one actually cares about (not just their title).

**Opening question:**
> "Who's in the meeting and who signs? Separate the two."

**Probes:**
- "Primary decision-maker — what do they actually care about, not just
  their title?"
- "Any known detractors? Someone who favors a competitor, or who's
  built their career on the status quo we'd be displacing?"
- "Anyone who'll be in the room but not on the email trail — chief of
  staff, board observer, external advisor?"
- "Have we worked with any of these people before — at this company
  or somewhere else?"

**Skip / compress conditions:**
- `presentations/{slug}/source/` has an org chart, email thread, or LinkedIn export →
  extract names and roles from the file. Confirm cares-about
  separately; org charts don't reveal motivation.
- User has no information on a role (e.g., "there's a new CFO but we
  haven't met them yet") → capture the gap, offer to add stakeholder
  web research to the consent gate for that person.

**Common failure modes:**
- Conflating org-chart seniority with actual decision power. The CFO
  may be the signer; the Chief of Staff may be the blocker.
- Missing the "quiet blocker" who isn't in the meeting but kills it
  after. Every pitch has one. Ask.
- Accepting "they care about X" at face value. That's almost always
  interpretation. Tag as `[user-inferred]` or `[user-gut]` unless the
  user quotes the stakeholder directly.

**Provenance tagging:**
- Names and roles from files → `[from-file: {name}]`.
- Names and roles from the user's head → `[user-stated]`.
- "They care about X" from the user's read → `[user-inferred]` or
  `[user-gut]`. Label accurately — this is the block most prone to
  sloppy tagging.
- Past joint work → usually `[user-stated]` but look for supporting
  CRM extracts in `presentations/{slug}/source/` to upgrade.

**→ Consider offering stakeholder-specific web research (category 3)
here if stakeholders include named people the user doesn't know well
and user is open to further research.**

---

## Block 4: Competition

**Outcome:** You know who else is pitching, who the incumbent is (if
any), and what the "do nothing" option looks like.

**Opening question:**
> "Who else are they talking to, including the do-nothing option?"

**Probes:**
- "Named competitors in the RFP or in scuttlebutt?"
- "Incumbent — are we displacing someone, or is this greenfield?"
- "Why might they pick the incumbent? Give me the best case for them,
  not ours."
- "What does 'do nothing' look like here, and what makes that
  attractive? If the client doesn't hire anyone, what happens in 6
  months?"

**Skip / compress conditions:**
- Rarely covered in files. Usually Missing at start. Run the block.
- RFP may list required bidder capabilities — extract those, they
  signal the competitive set.

**Common failure modes:**
- Treating "no incumbent" as "no competition." Do-nothing is always
  a competitor — it's often the strongest competitor.
- Dismissing named competitors with generic "they're weaker at X."
  Force specificity: what specifically do they sell here, who is
  their senior partner, what deal have they won recently at this
  client or a peer?
- Missing a shadow competitor — the client's internal team or an
  offshore Big 4 "lite" option. Both appear late and both kill real
  deals.

**Provenance tagging:**
- RFP-listed bidders → `[from-file: {rfp-name}]`.
- Competitor list from user's knowledge of the market →
  `[user-stated]` if the user confirmed via the client,
  `[user-inferred]` if they're guessing from market knowledge.
- "Do-nothing looks like X" → usually `[user-inferred]`.

---

## Block 5: Firm position

**Outcome:** You know our relationship to the client today. Past
engagements (outcome, not just existence). Relationships we can call
on for an honest read. Any reputation liability. Case studies we can
actually cite.

**Opening question:**
> "Where do we stand with this client today? Work history, good and
> bad."

**Probes:**
- "Any past engagement in the last 5 years? Outcome — not just
  'delivered,' but what did the client say 6 months after?"
- "Personal relationships — who do we know there well enough to get
  an honest read before the pitch?"
- "Any scars — a bad project, a billing dispute, a partner departure
  they'd notice?"
- "Relevant case studies we can actually cite — not just adjacent
  ones. Same industry, same problem shape, same outcome we'd claim
  here."

**Skip / compress conditions:**
- Past-engagement data may be in `presentations/{slug}/source/` as a CRM export, a prior
  pitch, or an engagement-summary memo. Extract first, confirm.

**Common failure modes:**
- Puffing case studies that aren't actually relevant. A retail
  pricing engagement does not make you credible on B2B SaaS
  go-to-market. Force the user to say which cases are *actually*
  cite-able, not which ones sound nice.
- Glossing over scars. A billing dispute from 2022 will resurface in
  the room. The user knows it; make them say it now.
- Accepting "they like us" as fact without a name behind it.
  `[user-gut]` unless backed by a specific person.

**Provenance tagging:**
- Past work facts → `[from-file: {crm-export}]` where possible,
  otherwise `[user-stated]`.
- Relationship reads → `[user-inferred]` or `[user-gut]` unless
  backed by a named recent conversation.

---

## Block 6: Constraints

**Outcome:** You know the hard constraints on the deck itself — page
count, format, deadline, style preferences, submission medium.

**Opening question:**
> "Constraints on the deck — length, format, deadline, any style
> preferences?"

**Probes:**
- "Hard page count or a convention?"
- "Print or screen, or both?"
- "Submit a PDF ahead, or present only?"
- "Do they have a template or visual convention we should match?"
- "Confidentiality marks required?"

**Skip / compress conditions:**
- RFPs often specify page limits, submission format, and deadlines.
  Extract those and confirm.
- If there's a prior pitch to this client in `presentations/{slug}/source/`, its format is
  a reasonable default for style/length convention.

**Common failure modes:**
- Missing a style convention. "They present in a 16:9 deck with a
  specific footer and their brand blue" is the kind of thing that
  surfaces a week before the pitch. Ask now.
- Accepting "no hard constraint" at face value. "Around 20 pages" is
  a soft constraint; treat it as real.

**Provenance tagging:**
- Usually `[from-file: {rfp-name}]` for the hard constraints,
  `[user-stated]` for the soft ones.

---

## Block 7 (optional): User's Gut

**Outcome:** Surface the user's actual read on the opportunity, held
separately from the stated facts. The Strategist weighs this
differently but it's high-signal input.

**Opening question:**
> "Last one — what's your gut? What do you actually think they need,
> whether they've said it or not?"

**Probes:**
- "What would you bet money on?"
- "Anything the client is wrong about?"
- "What do you wish we could pitch instead?"

**Skip / compress conditions:**
- **Mandatory ask, optional answer.** Always offer. Never skip
  silently. If the user declines, note the decline and move on:
  "Block 7: Offered; user declined." is a valid section.

**Common failure modes:**
- Skipping it silently because the session feels long. Offer
  anyway. It's one question.
- Treating a gut read as fact downstream. The tag exists for a
  reason. Do not paraphrase `[user-gut]` into `[user-stated]` in the
  brief.
- Inflating the answer. The user may give a hedged read. Capture it
  hedged — don't sharpen it.

**Provenance tagging:**
- Everything in this block is `[user-gut]`. Tag uniformly. Do not
  split a user's gut answer into "gut" and "inferred" sub-parts; the
  block is gut.

---

## Overall failure modes (in priority order)

1. **Rigid sequence.** Following 1 → 2 → 3 → … mechanically,
   regardless of what the user is talking about. The blocks are
   coverage, not a script.

2. **Free-form drift.** The opposite — letting the conversation
   wander without ever tracking coverage. You end with a 2-hour
   transcript and still no answer on budget.

3. **Slipping a provenance tag.** Every fact gets one. If you can't
   tag it, it goes in `## Unverified`.

4. **Over-interviewing.** When a block is Covered, stop probing.
   The research is a means, not an end.

5. **Under-interviewing.** Marking a block Covered when you have a
   one-line answer. A partner would read it and ask "where's the
   size? where's the ownership?" Close it properly.

6. **Inventing citations.** When in doubt, `[user-gut]` or
   `## Unverified`. Never manufacture a source.

---

## Coverage tracking (internal)

Keep a running coverage table in your working memory (or a scratchpad
file). Shape:

| Block | Status | Notes |
|---|---|---|
| 1 Client | Covered | From RFP + user confirmation |
| 2 Mandate | Partial | Scope clear, budget inferred; asked user for source |
| 3 Stakeholders | Missing | Not yet run |
| 4 Competition | Missing | |
| 5 Firm position | Missing | |
| 6 Constraints | Covered | From RFP, confirmed |
| 7 Gut | N/A | Will offer at the end |

Update as the session progresses. When all 6 core blocks are Covered
or marked N/A with a reason, and Block 7 is Covered or Offered+Declined,
the interview is done. Assemble the brief.
