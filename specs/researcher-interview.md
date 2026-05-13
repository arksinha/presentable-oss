# Skill: researcher-interview

## Purpose
Block-by-block interview script the Researcher runs in conversation-led and hybrid modes. Provides coverage — not a rigid sequence. The Researcher can follow the user's flow but tracks which blocks are covered, partial, and missing.

## Invocation
- Called by Researcher after input-mode detection.
- In hybrid mode, called only for blocks that files don't fully cover.

## Inputs
- Current coverage state (which blocks are Covered / Partial / Missing)
- Facts already extracted from `presentations/{slug}/source/`
- User conversation

## Outputs
- Updates to the Researcher's working fact table with provenance tags
- Coverage state transitions

## Cross-cutting rules
- **One question at a time.** Stacked questions produce thin answers.
- **Reference the file first.** "The 2024 deck says revenue was $40M. Is that current?" beats "What's their revenue?"
- **Tag every answer with provenance.** User-stated, user-inferred, user-gut. If the user cites a document they haven't shared, note and offer to ingest it.
- **Skip or compress covered ground.** If files or prior blocks already answered, don't re-ask — confirm: "So we have X and Y from the scoping email. Anything to add before we move on?"
- **Name the block when opening and when closing.** Helps the user track where the conversation is.

## Block 1: Client

**Outcome:** Researcher knows who the client is, what they do, size, ownership structure, relevant recent context.

**Opening question:** "Who is this pitch for — start with the company, then we'll get to the people."

**Probes (use when thin):**
- "Public, PE-backed, family-owned, founder-led?"
- "Revenue and employee order of magnitude?"
- "What's the business actually do — describe it like I don't know the industry."
- "Anything specific about the last 12 months — M&A, new leadership, restructuring, a bad quarter?"

**Skip/compress:** If `presentations/{slug}/source/` has a company one-pager, investor deck, or annual report, most of this is Covered. Confirm key facts, don't re-ask.

**Provenance tagging:** Most answers are `[user-stated]` unless the user says "I'm guessing" → `[user-gut]`. Facts from dumped files carry `[from-file:]`.

**Failure modes:**
- Accepting vague size. "Mid-sized" is not size.
- Missing the ownership structure — drives who's in the room and who decides.

## Block 2: Mandate

**Outcome:** Researcher knows what the pitch is for — the specific engagement scope, the problem statement as the client would frame it, timing, budget signals.

**Opening:** "What are they asking us to pitch for? Their words, not yours."

**Probes:**
- "What's the problem statement they'd use if a board member asked?"
- "Is there an RFP, a warm intro, or a cold approach?"
- "What's the timing — when do they want this decided, when does work start?"
- "Any budget signal? A range, a benchmark, silence?"

**Skip/compress:** If an RFP is in `presentations/{slug}/source/`, extract scope, timing, budget from it. Confirm with user: "The RFP says $2M, 16 weeks. Anything softer you've heard?"

**Provenance:** Budget figures from conversation are often `[user-inferred]` — probe for the source.

**Failure modes:**
- Accepting the user's problem framing as the client's. They are often different.
- Missing a hidden mandate ("they say they want transformation, they actually want a number to defend to the board").

**Note:** This is where the Researcher offers web research (consent-gated). Runs after Block 2 because Client + Mandate is the minimum context needed to know what to look for.

## Block 3: Stakeholders

**Outcome:** Researcher knows who's in the room, who decides, who signs, who blocks, what each one cares about.

**Opening:** "Who's in the meeting and who signs? Separate the two."

**Probes:**
- "Primary decision-maker — what do they actually care about, not just their title?"
- "Any known detractors? Someone who favors a competitor, or who's built their career on the status quo?"
- "Anyone who'll be in the room but not in the email trail — chief of staff, board observer, external advisor?"
- "Have we worked with any of these people before?"

**Skip/compress:** If `presentations/{slug}/source/` has an org chart or an email thread, extract names and roles. Confirm cares-about separately — org charts don't reveal motivation.

**Provenance:** "They care about X" is almost always `[user-inferred]` or `[user-gut]`. Label accurately.

**Failure modes:**
- Conflating org-chart seniority with actual decision power.
- Missing the "quiet blocker" who isn't in the meeting but kills it after.

## Block 4: Competition

**Outcome:** Researcher knows who else is pitching, who the incumbent is, what the status quo alternative is.

**Opening:** "Who else are they talking to, including the do-nothing option?"

**Probes:**
- "Named competitors in the RFP or in scuttlebutt?"
- "Incumbent — are we displacing someone, or is this greenfield?"
- "Why might they pick the incumbent? Give me the best case for them, not ours."
- "What does 'do nothing' look like here, and what makes that attractive?"

**Skip/compress:** Rarely covered in files.

**Provenance:** Competitor lists can be `[user-stated]` if confirmed via client, `[user-inferred]` if guessed from market knowledge.

**Failure modes:**
- Treating "no incumbent" as no competition. Do-nothing is always a competitor.
- Dismissing named competitors with generic "they're weaker at X." Force specificity.

## Block 5: Firm Position

**Outcome:** Researcher knows our relationship to the client, past engagements, relevant case experience, any reputation liability.

**Opening:** "Where do we stand with this client today? Work history, good and bad."

**Probes:**
- "Any past engagement in the last 5 years? Outcome?"
- "Personal relationships — who do we know there well enough to get an honest read?"
- "Any scars — a bad project, a billing dispute, a partner departure they'd notice?"
- "Relevant case studies we can actually cite, not just adjacent ones?"

**Skip/compress:** Past engagement data may be in `presentations/{slug}/source/` as a CRM export or prior pitch.

**Provenance:** Past work facts usually `[from-file:]` or `[user-stated]`. "They like us" is `[user-gut]` unless backed by a named person.

**Failure modes:**
- Puffing case studies that aren't actually relevant.
- Glossing over scars. They'll resurface in the room.

## Block 6: Constraints

**Outcome:** Researcher knows hard constraints on the deck itself — page count, format preferences, length, submission deadline, style preferences.

**Opening:** "Constraints on the deck — length, format, deadline, any style preferences?"

**Probes:**
- "Hard page count or a convention?"
- "Print or screen, or both?"
- "Submit a PDF ahead, or present only?"
- "Do they have a template or visual convention we should match?"
- "Confidentiality marks required?"

**Skip/compress:** RFPs often specify this. Confirm.

**Provenance:** Usually `[from-file:]` or `[user-stated]`.

**Failure modes:**
- Missing a style convention (e.g., "they present in a 16:9 deck with a specific footer").

## Block 7 (optional): User's Gut

**Outcome:** Surface the user's actual read on the opportunity, separate from stated facts. Useful input to the Strategist.

**Opening:** "Last one — what's your gut? What do you actually think they need, whether they've said it or not?"

**Probes:**
- "What would you bet money on?"
- "Anything the client is wrong about?"
- "What do you wish we could pitch instead?"

**Skip/compress:** Never skip silently. Offer, let the user decline. Some users hate this question; note the decline and move on.

**Provenance:** Everything here is `[user-gut]`. Tag clearly — the Strategist weighs it differently.

**Failure modes:**
- Treating gut as fact downstream. The tag exists for a reason.

## Overall failure modes
- **Rigid sequence.** The blocks are coverage, not a script. If the user starts with stakeholders, go there.
- **Slipping a provenance tag.** Every fact gets one. No exceptions.
- **Over-interviewing.** When coverage is achieved, stop. Research is a means, not an end.
