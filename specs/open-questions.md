# Open Questions

Design decisions I'm uncertain about or that surfaced problems in your brief. Each has options, tradeoffs, and my recommendation. Do not read these as complaints — read them as the pushback you asked for.

Ordered roughly by importance.

---

## Q1. The Critic's "must find problems" rule

**Question:** Your brief says "a pass on first review is a failure mode" for the Critic. I pushed back on this in `critic.md` and am flagging it here because it's a load-bearing design choice.

**Options:**
- **(a) Keep the rule as stated.** Critic must surface problems. Benefit: prevents the Critic from becoming a rubber stamp. Cost: encourages fabricated concerns to perform rigor. Risk: downstream agents chase phantom findings, real problems get weighted equally with invented ones.
- **(b) Replace with "must show work."** Critic runs every check, reports what each produced (including "no finding here, and this is what I reviewed"). A genuine pass with visible work is acceptable. Invented concerns AND silent passes are both failures.
- **(c) Hybrid.** Critic is required to find at least one finding OR to explicitly mark each check area as "ran, no finding, here's what I reviewed." If the draft is genuinely good, the critic surfaces the nearest-to-flagged item and explains why it isn't quite a finding.

**My recommendation:** **(b)**. It preserves rigor (every check runs, every outcome is recorded) without incentivizing fabrication. The failure mode you're protecting against — the Critic that says "looks great!" and moves on — is fixed by requiring visible work, not by requiring a negative verdict. I've written `critic.md` this way but will flip if you disagree.

---

## Q2. No override path for pre-render validator in v1

**Question:** Your brief says "No override flows in v1" for the pre-render validator. I agree in principle but this will frustrate users in specific cases.

**Options:**
- **(a) Hard rule, no override.** Cleanest. Trains users that the validator means it.
- **(b) Explicit `--accept-warnings` flag per run.** User can override Warn-severity failures with an explicit flag. Block-severity still hard.
- **(c) Logged override.** User can override any failure by adding a reason string. The override is logged to the render report and visible in the deck metadata.

**My recommendation:** **(a) for v1, (c) for v2.** Start strict to build the discipline. Add logged override once you hit a case where the validator is wrong often enough to need it. Don't add (b) — it becomes a habit.

---

## Q3. Em-dash as a stylistic requirement

**Question:** Your brief says the Writer "uses em-dashes" as a voice rule. I pushed back on this in `voice-guide.md` and `writer.md`. Em-dash overuse is itself a consulting-prose tic.

**Options:**
- **(a) Require em-dashes.** As you wrote it.
- **(b) Allow but don't require.** Em-dashes are a tool. Writer uses them when they sharpen rhythm; doesn't sprinkle them.
- **(c) Cap per page.** Maximum N em-dashes per page enforced by validator.

**My recommendation:** **(b)**. I've written the voice guide this way. The underlying instinct — preferring rhythmic contrast over flabby subordinate clauses — is right. Codifying the punctuation mark rather than the instinct gets you decks full of — distracting — em-dashes.

---

## Q4. Template-creator as skill vs. agent

**Question:** You designated template-creator as a skill (deterministic/task-specific). The actual work involves substantial judgment — color clustering choices, which layouts matter, logo variant classification.

**Options:**
- **(a) Keep as skill.** Tight spec + Template Verifier catches bad outputs. Trust the loop.
- **(b) Promote to agent.** Conversational, can ask clarifying questions ("the reference uses two blues — which is primary?"), can report judgment calls to the user.
- **(c) Skill with an "escalate to user" gate.** Skill executes; if confidence on any major decision (palette primary, logo variant mapping, grid column count) is low, it pauses and asks.

**My recommendation:** **(c)**. Cheapest path to not-wrong. Full-agent promotion is overkill for a process that runs maybe once per engagement. Pure-skill loses the cases where the right answer is "ask the human."

---

## Q5. Rework loops across agents

**Question:** The flow is linear on paper, but real use will loop. Critic findings route back to Writer / Architect / Strategist / Researcher. What does that mean mechanically?

**Options:**
- **(a) Manual.** User reads the critic report and decides what to rerun. Agent system does not track staleness.
- **(b) Staleness tracking via a state file.** `presentations/{slug}/artifacts/.state.json` records which artifact is newer than which dependency. When Writer reruns on a page, that page's `copy-full.md` entry and any downstream critic finding referencing that page are marked stale. Producer refuses to run over stale state.
- **(c) Full dependency graph with auto-rerun.** Change in `thesis.md` auto-queues Architect → Writer → Critic regeneration.

**My recommendation:** **(a) for v1, (b) for v2.** Automation here is premature. Users will want to make small touch-ups without triggering cascades. Once usage reveals where the pain is, (b) is the natural next step. Skip (c) — it's too much mechanism for the velocity of real pitch-deck work.

I wrote `artifact-flow.md` mentioning `.state.json` as a future direction; didn't make it authoritative in v1.

---

## Q6. What happens when the Architect wants a slide type that doesn't exist

**Question:** The Architect validates against the active manifest. If the needed slide type isn't there, what's the right default behavior?

**Options:**
- **(a) Halt, surface to user.** (What I wrote.) User picks: pick a different structure, add the template, switch libraries.
- **(b) Silently degrade.** Architect maps the need to the closest existing slide type. Risk of bad fit.
- **(c) Auto-invoke template-creator** to add the missing slide type.

**My recommendation:** **(a)**. (c) sounds nice but burns minutes for a single slide type and usually the right answer is to pick a different page structure. Make (c) available as an explicit user choice within the (a) prompt.

---

## Q7. Single active template library — ever mix?

**Question:** Producer uses one active library per deck. Some pitches may want to mix — e.g., use the client's brand cover from Library A with our firm's body pages from Library B.

**Options:**
- **(a) One library per deck.** Simple. What I wrote.
- **(b) Per-page library override.** Deck uses Library A by default; the outline or `content.json` can declare a library per page.
- **(c) Library inheritance / layering.** Libraries can extend each other. Too much mechanism.

**My recommendation:** **(a) for v1.** (b) solves a real case — co-branded engagements, client-templated covers — but the co-branding case is uncommon and can be handled by a one-off library. Revisit if users hit it.

---

## Q8. Block 7 (User's Gut) — optional or mandatory?

**Question:** You marked it optional. I kept it optional in the interview skill but recommend mandatory-ask.

**Options:**
- **(a) Optional, skip if user doesn't bring it up.**
- **(b) Mandatory ask, optional answer.** Researcher always offers it; user can decline. Decline is tagged.
- **(c) Mandatory answer.**

**My recommendation:** **(b)**. The gut read is high-signal for the Strategist and users often won't volunteer it. Making the question mandatory and the answer optional is the right compromise. I wrote the interview skill this way ("Never skip silently. Offer, let the user decline.").

---

## Q9. Hype word list — context exceptions?

**Question:** The banned list is case-insensitive exact-token. "Robust" appears in legitimate contexts (statistical robustness, robust cryptographic key).

**Options:**
- **(a) Strict ban.** Writer rephrases even in technical contexts. Forces discipline, rare enough in consulting decks that the false-positive rate is tolerable.
- **(b) Context whitelist.** Allow specific phrases (`robust statistical`, `robust to noise`). Slippery slope — the list grows.
- **(c) AI review on hits.** When a banned word is flagged, a small LLM call decides if it's in a technical context. Adds a non-deterministic step to a deterministic skill.

**My recommendation:** **(a)**. Deterministic validators must stay deterministic. Writer rephrases. If usage reveals a truly intractable collision (say, "robust" appears in an industry term the client uses), whitelist that specific phrase explicitly.

---

## Q10. Only six slide types in v1

**Question:** Six is tight. Most consulting decks use a 2-column compare and a timeline page. Your brief made `engagement-model` the timeline proxy, but that's a specific use.

**Options:**
- **(a) Ship six, add as needed.** What I wrote.
- **(b) Ship eight — add `compare-2col` and `timeline`.** More complete, costs more template work in Prompt 2.
- **(c) Ship six + "generic" page type that takes freeform content.** Dangerous — undermines the whole "disciplined structure" premise.

**My recommendation:** **(b) if Prompt 2 has the capacity, (a) otherwise.** I'd strongly resist (c). If we can only afford six, ship six and accept that the first two pitches using this tool will reveal the exact shapes we missed.

---

## Architectural concerns (not questions, flags)

These aren't decisions to make — they're risks to watch.

1. **The pipeline assumes the user will patiently go block by block, then strategize, then outline, then write, then render.** In practice, senior consultants sketch a thesis and an outline in 20 minutes, then backfill research to support it. The tool's value prop — thinking before generation — only holds if users don't short-circuit. Watch for users who try to skip to the Writer.

2. **Six agents is a lot of conversational surface area.** Each agent has its own persona, moves, and handoff. If the pipeline is run in a single Claude Code session, context budget matters. If it's run as separate sessions with artifacts as the shared state, state management and "where am I in the flow" becomes its own UX problem. Neither is free. Pick consciously.

3. **The Critic is the hardest agent to get right.** It has to be skeptical without fabricating, specific without nitpicking, and route its findings correctly. Expect it to need the most iteration. Plan to run it against real draft decks and adjust the prompt.

4. **Template-creator + template-verifier is an AI-loop inside an AI-loop.** Three retries with structured feedback can still converge on a local minimum that passes layer tests but looks wrong. Keep a human-in-the-loop review of any generated library before it's used for a real pitch.

5. **`content.json` as the contract between many components is correct.** Watch for schema drift between the Writer's output, the manifest's contract, and the Jinja template's bindings. Validate at every boundary, not just at the pre-render validator.

6. **No versioning strategy for manifests.** If you revise a manifest while a deck is mid-flight, old `content.json` may no longer validate. Bump `manifest.version` on breaking changes; have the Producer check compatibility.
