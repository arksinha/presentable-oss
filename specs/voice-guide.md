# Voice Guide

The writing voice the Writer enforces and the Critic checks. This is the enforceable version; the aesthetic version lives in the Writer's judgment.

## Banned hype words (v1 list)

Case-insensitive exact-token or stem match on these words. Presence blocks the pre-render validator.

```
leverage         (verb or noun — "leverage", "leveraging", "leveraged")
synergy          (and "synergies", "synergistic")
cutting-edge     (including "cutting edge")
robust
seamless
world-class
best-in-class
best-of-breed
holistic
turnkey
scalable solution    (the phrase; "scalable" alone is allowed in technical contexts)
value-add
drive value
unlock value
mission-critical
next-generation  (and "next-gen")
bleeding-edge
game-changing    (and "game changer")
transformative   (ironically often true of real consulting work, but the word is dead)
best-practice    (as modifier; "best practices" as a plural noun is allowed in context)
thought leader   (and "thought leadership")
```

**Note on the ban list:** Context-insensitive. "Robust statistical model" will fail and the Writer must rephrase (e.g., "a statistical model that holds under X"). This trades some false positives for discipline. `open-questions.md` flags whether to allow context exceptions.

**Expansion policy:** Additions require a stated reason. Removals likewise. Keep the list short enough to enforce strictly.

## Rhetorical patterns (preferred)

### Contrast over assertion
> "X, not Y" lands harder than "X is good."

Good: "Fixed-fee, not T&M — your finance team gets one number."
Less good: "We offer flexible fee arrangements."

### Specificity over abstraction
> Name the number, the person, the date, the place, or the thing.

Good: "SG&A ran 22% above 2021 levels in Q3."
Less good: "SG&A has grown meaningfully."

### Active voice
> Subject does something. Named subject preferred to pronoun.

Good: "The CFO froze hiring in March 2025."
Less good: "Hiring was frozen."

### Em-dashes as a tool, not a tic
> Em-dashes work when they replace a subordinate clause with a sharper rhythm. They do not work when sprinkled through prose to signal consulting style. Use sparingly. If three em-dashes appear on one page, cut two.

Good: "Three moves, 90 days — freeze, rebuild, cut."
Less good: "Three moves — over 90 days — will — if executed — change the outcome — meaningfully."

(This is a pushback on the original brief's "uses em-dashes" framing. Overuse is its own form of performativity.)

## Sentence-level discipline

### One caveat per paragraph maximum
Hedging words: "often", "typically", "generally", "may", "might", "could", "in many cases", "perhaps", "arguably". Enforced by pre-render-validator C9.

### Paraphrasing preferred to direct quotes
Long verbatim pulls from source documents signal you didn't digest the source. Quote only when the exact phrasing is the point (e.g., CEO's own words on strategy).

### No generic filler
If a sentence could appear in any pitch to any client, cut it. Examples that fail:
- "In today's rapidly changing business environment..."
- "As you know, data is the new oil."
- "We partner with clients to achieve their goals."

### Headlines are claims, not labels
Good: "The SMB segment is losing market share to two specific competitors."
Bad: "SMB Market Analysis"

### Numbers beat adjectives
"A large decline" < "a 34% decline"
"Significant savings" < "$4.2M annualized"
"Growing competition" < "Three new entrants in the last 18 months, two PE-backed."

## Examples — good vs bad

### Example 1 — a workstream headline

Bad:
> "Leveraging Digital to Drive Robust Growth"

Good:
> "Three digital bets, one P&L impact — cart-abandonment recovery pays for the other two by Q3."

Why: the bad headline is four hype words in five syllables and asserts nothing. The good headline names specifics (three bets, one P&L, cart abandonment, Q3) and makes a claim a reader can disagree with.

### Example 2 — engagement close

Bad:
> "We look forward to partnering with you to drive transformative outcomes and deliver world-class results."

Good:
> "We'd like a 60-minute session with you and Sarah Chen (CFO) by Feb 14 to decide scope and start date."

Why: the bad version has three banned words, zero specifics, zero ask. The good version names duration, participants, deadline, and decision.

### Example 3 — a body paragraph

Bad:
> "The company faces significant headwinds in its core business, with margins under pressure from a variety of factors. There are opportunities to leverage best practices and drive operational excellence through a holistic transformation."

Good:
> "Gross margin has compressed 340 bps since 2022 — roughly two-thirds from input cost inflation, one-third from a mix shift toward the lower-margin SMB segment. The input piece is largely out of your control. The mix shift is a pricing-policy question."

Why: specific numbers, named causes, separates what's controllable from what isn't, stops short of the recommendation (that's a later page).

### Example 4 — a mandate restatement

Bad:
> "You have asked us to help reimagine your operating model and unlock value across the enterprise."

Good:
> "You asked for a 12-week diagnostic: where are the $25M of run-rate savings the board flagged, and how fast can you bank them without breaking the 2026 product roadmap."

Why: the bad version is a greeting card. The good version restates the actual ask, names the number, names the constraint.

### Example 5 — a cross-cutting insight

Bad:
> "There are synergies across the business that can be unlocked with the right approach."

Good:
> "The same planning team that's blamed for the stockouts is the one that built the forecast model finance trusts. Cutting it saves cost and breaks what finance relies on — the fix is a split, not a cut."

Why: the bad version could go in any deck. The good version names a real tension the reader probably hasn't articulated, and points at a specific structural answer.

## Enforcement

- **Writer:** runs self-check against banned list + specificity + caveat-count before presenting any page.
- **Pre-render-validator:** runs the same checks on final `content.json`. Cannot be skipped in v1.
- **Critic:** reports voice violations in the critic report, routed to Writer.

Voice is the easiest thing to drift on and the easiest to measure. Measure it.
