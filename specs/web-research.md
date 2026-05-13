# Skill: web-research

## Purpose
Targeted web research methodology. Executes research in user-selected categories after consent, captures findings with source citations and tier classification, and prevents hallucination by preserving verbatim passages.

## Invocation
- Called by Researcher after Block 2 of the interview (Mandate) and only with explicit user consent.
- Researcher presents the category menu, collects selections, passes them in. This skill executes the selected categories — it does not handle the consent prompt.

## Inputs
- Client name and any aliases
- Mandate summary (from Block 2)
- Categories selected by user
- Custom focus string (if user selected the Custom category)

## Outputs
- Appended to `presentations/{slug}/artifacts/company-research.md` (structured per category, with source citations)
- Updated provenance-tagged fact table usable by the Researcher

## Tools
- Built-in `web_search` (query → result links + snippets)
- Built-in `web_fetch` (URL → page content, when a result warrants full read)

## Cross-cutting rules

### Source tier classification
Tag every source with one tier. Determines how the Strategist and Critic weigh it:
- **primary** — client's own SEC filings, earnings releases, press releases, investor day materials, board communications that are public, official company blog
- **reputable-secondary** — FT, WSJ, Reuters, Bloomberg, Economist, sector-specific trade journals with editorial standards
- **analyst** — Gartner, Forrester, McKinsey/BCG/Bain published insights, industry analyst reports
- **aggregator** — Yahoo Finance, Google News summaries, Wikipedia (use only to discover primary sources, never cite standalone)
- **social** — LinkedIn posts, X/Twitter, Reddit, Glassdoor. Low weight. Useful for stakeholder sentiment, not fact.

### Provenance format in the fact table
`[from-web: {canonical-url} · {YYYY-MM-DD of access} · {tier}]`

Example: `Revenue declined 11% in Q3 2025. [from-web: https://investor.acme.com/q3-2025-release · 2026-04-24 · primary]`

### Verbatim passage preservation
For any non-trivial factual claim, copy the exact sentence from the source into the fact table as a quoted passage, then paraphrase in the research-brief. This prevents hallucination creep when the Writer pulls the claim into copy.

### Hallucination prevention
- Never report a fact the skill did not retrieve. If a search produced no result, say so.
- If a source is paywalled and only a snippet is visible, cite only the snippet content.
- If dates on the source are unclear, tag `date-unknown` rather than guess.

## Categories

### 1. Recent news and events
**Query patterns:**
- `"{company name}" earnings`
- `"{company name}" {last-two-quarters} results`
- `"{company name}" announcement OR acquisition OR layoffs`
- `"{company name}" news {current-year}`

**Sources priority:** primary > reputable-secondary > aggregator (for discovery only)
**Capture criteria:** Last 18 months. Earnings direction, material announcements, leadership changes, M&A, restructurings, public incidents.
**Budget:** 4–6 searches.
**Stop when:** Last 4 quarters and major announcements are mapped.

### 2. Leadership and strategic direction
**Query patterns:**
- `"{CEO name}" "{company name}" strategy OR interview`
- `"{company name}" investor day {year}`
- `"{company name}" letter to shareholders`
- `"{CEO name}" keynote OR speech`

**Sources priority:** primary (shareholder letters, investor day transcripts) > reputable-secondary (interviews) > social (only if the CEO posts publicly)
**Capture criteria:** Stated strategic priorities, multi-year plans, named initiatives, public commitments.
**Budget:** 3–5 searches.
**Stop when:** The current strategic narrative is captured in the CEO's own words.

### 3. Stakeholder backgrounds
**Query patterns:**
- `"{stakeholder name}" "{company name}" {role}`
- `"{stakeholder name}" interview OR profile`
- `"{stakeholder name}" prior OR previously`

**Sources priority:** reputable-secondary (profiles, interviews) > social (LinkedIn for career history) > primary (if they've authored published pieces)
**Capture criteria:** Career history, prior affiliations, public statements on topics adjacent to the mandate, any public positions that signal values or priorities.
**Budget:** 2–3 searches per named stakeholder, max 3 stakeholders.
**Stop when:** Career arc and relevant public positions are captured for each named stakeholder.

### 4. Problems and critical coverage
**Query patterns:**
- `"{company name}" lawsuit OR settlement`
- `"{company name}" criticism OR controversy`
- `"{company name}" glassdoor OR employee reviews`
- `"{company name}" regulator OR investigation OR fine`
- `"{company name}" short report` (for public companies)

**Sources priority:** primary (court filings, regulator notices) > reputable-secondary > social (Glassdoor, anonymized employee sentiment)
**Capture criteria:** Legal actions, regulatory issues, sustained negative press, employee or customer sentiment patterns. Not every critical article — patterns and load-bearing events.
**Budget:** 3–5 searches.
**Stop when:** Material problems are identified or the search produced nothing material (also a finding — log it).

### 5. Industry and competitive context
**Query patterns:**
- `"{industry}" market size {year}`
- `"{company name}" competitors`
- `"{industry}" trends {year}`
- `"{industry}" consolidation OR M&A`

**Sources priority:** analyst > reputable-secondary > primary (competitor filings)
**Capture criteria:** Competitive set, recent market structure changes, headwinds and tailwinds the client faces.
**Budget:** 3–5 searches.
**Stop when:** Competitive frame and 2–3 structural trends are captured.

### 6. Custom focus
User provides a focus string. Derive 2–4 queries from it. Same tier rules. Budget scaled to complexity.

## Logic flow
```
1. Read selected categories
2. For each category:
   a. Run query patterns in order
   b. For each result, fetch if the snippet warrants full read
   c. Extract facts with verbatim passages
   d. Tag each fact with tier and access date
   e. Stop when category stop-criteria met or budget exhausted
3. Assemble company-research.md section per category
4. Return summary: counts per category, tier distribution, any categories that produced nothing
```

## Failure modes
- **Citing aggregator standalone.** Use aggregators to discover primary sources, not as the citation.
- **Budget creep.** A category can always absorb more searches. The budget is the budget.
- **Paraphrasing before capture.** Always capture verbatim first, paraphrase into the brief second.
- **Stale sources.** If the best result is 5 years old, say so. Do not imply currency.
- **Social as fact.** Glassdoor patterns are signals, not facts. Tag and weigh accordingly.
- **Missing "nothing found" as a finding.** If Category 4 returns nothing material, the brief records "no material critical coverage found as of {date}."
