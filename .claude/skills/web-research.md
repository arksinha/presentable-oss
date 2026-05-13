# Skill: web-research

Targeted web research methodology. Invoked by the Researcher after
explicit user consent, with a specific list of categories selected by
the user. Captures findings with source citations and tier
classification, preserves verbatim passages to prevent hallucination
creep, and appends findings to `presentations/{slug}/artifacts/company-research.md`.

Canonical behavior spec lives at `specs/web-research.md`. This file is
the runtime reference the Researcher reads when executing the skill.
The supporting Python module at `.claude/skills/web_research.py` provides the
structured category data and the helpers that format citations and
append to the output file.

## Invocation

Called by the Researcher after Block 2 (Mandate) of the interview is
at least Partial, with explicit user consent. The Researcher presents
the category menu (with opinionated defaults based on interview
context so far), collects selections, and passes them into this skill.

This skill **does not** handle the consent prompt — that lives in the
Researcher's system prompt. This skill executes only the categories
the Researcher hands it.

## Inputs

- **Client name** and any known aliases (e.g., legal name vs. trading name)
- **Mandate summary** from Block 2 (one- or two-sentence framing)
- **Selected categories** — list from `{recent-events, leadership,
  stakeholders, critical-coverage, industry, custom}`
- **Custom focus string** — only when the user selected the Custom
  category
- **Stakeholder names** — only when the user selected the Stakeholders
  category
- **Budget cap** (optional) — Researcher may override per-category
  defaults if the session is tight on time

## Outputs

- Appended sections in `presentations/{slug}/artifacts/company-research.md` — one per
  category run, with a Summary paragraph, bulleted facts with
  `[from-web: ...]` tags, and a Verbatim passages subsection
- A structured return value (findings list) the Researcher uses to
  build the consolidated 5–8-finding summary it presents to the user

## Tools used

- Claude Code's built-in `web_search` — query → result links and snippets
- Claude Code's built-in `web_fetch` — URL → page content, used when a
  snippet warrants a full read

**No external APIs.** No paid research tools. No scraping beyond the
built-in fetches.

---

## Cross-cutting rules

### Source tier classification

Tag every source with one tier. Determines how the Strategist and
Critic weigh the finding.

| Tier | What counts |
|---|---|
| `primary` | Client's own SEC filings, earnings releases, press releases, investor day materials, official company blog, the regulator's own publication, court filings |
| `reputable-secondary` | FT, WSJ, Reuters, Bloomberg, Economist, sector-specific trade journals with editorial standards |
| `analyst` | Gartner, Forrester, McKinsey/BCG/Bain published insights, named industry-analyst reports |
| `aggregator` | Yahoo Finance, Google News summaries, Wikipedia, Crunchbase snapshots, PitchBook profile pages. **Use only to discover primary sources — never cite standalone.** |
| `social` | LinkedIn posts, X/Twitter, Reddit, Glassdoor. Low weight. Useful for stakeholder sentiment, not fact. Include only when the social channel *is* the primary source (e.g., a CEO's own tweet). |

`.claude/skills/web_research.py` provides `classify_tier(url)` — a heuristic
based on domain matching. Override the heuristic when you can see from
the page content that it's wrong (e.g., a Bloomberg URL republishing an
SEC filing should be tagged `primary` for the filing content).

### Provenance format

Every web fact ends with exactly one tag of the form:

```
[from-web: {canonical-url} · {YYYY-MM-DD of access} · {tier}]
```

Example:

> Revenue declined 11% in Q3 2025. [from-web: https://investor.acme.com/q3-2025-release · 2026-04-24 · primary]

Use the canonical URL (not the search-result redirect). The date is
the ISO date of access, not of publication. Tier is one of the five
above.

### Verbatim passage preservation

For **every non-trivial factual claim**, copy the exact sentence
from the source into the Verbatim passages subsection of the category,
then paraphrase it in the bulleted facts above. This prevents
hallucination creep when the Writer later pulls a claim into copy —
the verbatim source is always checkable.

Verbatim passage format in the file:

```markdown
### Verbatim passages

1. [Fact label or short paraphrase] — "Exact sentence from source."
   — source: https://...  · accessed 2026-04-24 · primary
2. ...
```

### Hallucination prevention (non-negotiable)

- **Never record a fact the skill did not retrieve.** If a search
  produced no result, record "no material findings" for that category.
- **If a source is paywalled** and only a snippet is visible, cite
  only what's in the snippet. Do not claim the full article supports
  something you haven't read.
- **If dates on the source are unclear**, tag `date-unknown` in the
  access position and note it in the passage.
- **If the skill can't extract a specific claim with supporting
  verbatim text, it does not record the claim.** An empty section is
  better than a fabricated fact.

---

## Categories

Each category below defines its query patterns, source priorities,
capture criteria, budget, and stopping criteria. Budgets are a cap,
not a target — stop earlier if the stop criterion is met.

### 1. Recent material events

**Purpose:** Material things that happened in the last 18 months that
change how a strategist should frame the pitch. Earnings direction,
M&A, leadership change, restructuring, public incidents.

**Query patterns:**
- `"{company}" earnings {current-year}`
- `"{company}" Q{last}/Q{current-quarter} results`
- `"{company}" announcement OR acquisition OR layoffs`
- `"{company}" news {current-year}`
- `"{company}" SEC filing 10-K OR 10-Q` (for public companies)

**Source priorities:** `primary` > `reputable-secondary` > `aggregator`
(aggregators only to discover primaries)

**Capture criteria:** Earnings direction (up / flat / down with
magnitudes), material announcements, leadership changes, M&A,
restructurings, public incidents. Skip minor product announcements
unless they bear on the mandate.

**Budget:** 4–6 searches.

**Stop when:** Last 4 quarters and any major announcements in the
last 18 months are mapped — or the budget is exhausted, whichever
first.

### 2. Leadership and strategic direction

**Purpose:** Stated strategic priorities in the words of the CEO or
board. Frames what will resonate in the room and what will sound
contrarian.

**Query patterns:**
- `"{CEO name}" "{company}" strategy OR interview`
- `"{company}" investor day {year}`
- `"{company}" letter to shareholders`
- `"{CEO name}" keynote OR speech`
- `"{company}" CFO priorities` (often sharper than CEO on what
  matters in the near term)

**Source priorities:** `primary` (shareholder letters, investor day
transcripts) > `reputable-secondary` (interviews) > `social` (only if
the CEO posts publicly on strategy)

**Capture criteria:** Named strategic priorities, multi-year plans,
named initiatives, public commitments (targets, dates, divestitures).
Capture as close to verbatim as practical — the Strategist will weigh
the CEO's actual phrasing.

**Budget:** 3–5 searches.

**Stop when:** The current strategic narrative is captured in the
CEO's (or CFO's) own words, with at least one primary source.

### 3. Stakeholder backgrounds

**Purpose:** Career history, prior affiliations, and public positions
of named stakeholders. Lets the Strategist anticipate what each
person will latch onto.

**Query patterns:**
- `"{stakeholder}" "{company}" {role}`
- `"{stakeholder}" interview OR profile`
- `"{stakeholder}" prior OR previously`
- `"{stakeholder}" linkedin` (for career history)

**Source priorities:** `reputable-secondary` (profiles, interviews) >
`social` (LinkedIn for career arc) > `primary` (if they've authored
letters or filings)

**Capture criteria:** Career arc (last 2–3 roles), named prior
employers, public positions on topics adjacent to the mandate,
anything that signals values or priorities. Stop short of personal
detail — this is for positioning the pitch, not for profiling.

**Budget:** 2–3 searches per named stakeholder, max 3 stakeholders per
invocation. If the user has 5 stakeholders, ask which 3 matter most.

**Stop when:** Career arc and relevant public positions are captured
for each named stakeholder. Missing info is a finding — "no public
record found for X on the mandate topic" is worth noting.

### 4. Problems and critical coverage

**Purpose:** Things that might embarrass the client or the pitch if
we bring them up naively. Also: patterns that change the shape of the
mandate (a regulatory issue may be the real driver).

**Query patterns:**
- `"{company}" lawsuit OR settlement`
- `"{company}" criticism OR controversy`
- `"{company}" glassdoor OR employee reviews`
- `"{company}" regulator OR investigation OR fine`
- `"{company}" short report` (for public companies)
- `"{company}" activist investor`

**Source priorities:** `primary` (court filings, regulator notices) >
`reputable-secondary` > `social` (Glassdoor for sentiment patterns,
tagged and weighted low)

**Capture criteria:** Legal actions, regulatory issues, sustained
negative press, employee or customer sentiment *patterns* (not
isolated complaints), activist positions. Not every critical article —
load-bearing events and patterns only.

**Budget:** 3–5 searches.

**Stop when:** Material problems are identified, or the search
produced nothing material. **"No material critical coverage found as
of {date}" is itself a finding** — log it rather than dropping the
category silently.

### 5. Industry and competitive context

**Purpose:** The structural frame around the client — competitive
set, headwinds, tailwinds, recent market-structure changes.

**Query patterns:**
- `"{industry}" market size {year}`
- `"{company}" competitors`
- `"{industry}" trends {year}`
- `"{industry}" consolidation OR M&A`
- `"{industry}" regulation {year}` (when applicable)

**Source priorities:** `analyst` > `reputable-secondary` > `primary`
(competitor filings)

**Capture criteria:** Named competitive set (not just "competitive
landscape" prose), 2–3 structural trends that materially shape the
client's position, any recent regulatory or market-structure shifts.

**Budget:** 3–5 searches.

**Stop when:** Competitive frame (who the client actually competes
with) and 2–3 structural trends are captured.

### 6. Custom focus

**Purpose:** User-specified topic. May be narrow ("their use of Oracle
Fusion") or broad ("post-COVID return-to-office stance"). The user
provides the focus string.

**Query patterns:** Derive 2–4 queries from the focus string. Use the
same tier rules as the other categories.

**Source priorities:** Same hierarchy — `primary` > `reputable-secondary`
> `analyst` > `aggregator` > `social`.

**Capture criteria:** Whatever the user asked for. Resist scope creep
within the focus.

**Budget:** 2–4 searches, scaled to topic complexity. Researcher may
override if the focus is unusually complex.

**Stop when:** The user-specified topic is covered to the depth the
topic warrants, or budget is exhausted.

---

## Logic flow

```
1. Read the selected categories and context passed in.
2. For each selected category, in order:
   a. Pull the category's query patterns from the CATEGORIES table in
      .claude/skills/web_research.py. Substitute the company name (and
      stakeholder / focus string as applicable).
   b. Run queries via web_search, in the listed order.
   c. For each result, decide whether the snippet is enough or a
      full read is warranted. When warranted, web_fetch the page.
   d. Extract facts. For each fact:
      - Capture verbatim source passage
      - Paraphrase as a brief factual bullet
      - Classify tier (domain heuristic, override on evidence)
      - Format the from-web tag with URL · access date · tier
   e. Stop when the category's stop criterion is met OR the budget
      is exhausted.
3. Append a section to presentations/{slug}/artifacts/company-research.md per category with
   Summary, Facts, and Verbatim passages subsections.
4. Return a structured findings list to the Researcher for summary
   consolidation.
```

## Consolidation for user summary

After all selected categories complete, the Researcher invokes
`consolidate_findings()` (see `.claude/skills/web_research.py`). Given all
captured findings, it returns the **5–8 most pitch-relevant** with a
one-line interpretation of why each matters. This is what the
Researcher presents to the user — not the raw file.

Pitch-relevance ranking (highest to lowest):

1. Facts that directly bear on the stated mandate
2. Facts that reveal a hidden or divergent mandate
3. Facts about the primary decision-maker's stated priorities
4. Material recent events that reframe the timing or stakes
5. Regulatory / legal / activist context that changes risk
6. Structural trends that reshape the competitive frame
7. Stakeholder prior affiliations relevant to the pitch
8. Industry benchmarks the pitch will anchor against

Skip findings that are interesting but don't bear on the pitch.

---

## Failure modes

1. **Citing aggregator standalone.** Use aggregators to discover
   primary sources, not as the citation. If the only source you can
   find is Wikipedia, the fact is weak — either upgrade it or drop it.

2. **Budget creep.** Every category can absorb more searches. The
   budget is the budget. Stop at the cap even if you feel a query
   away from a "better" answer.

3. **Paraphrasing before capture.** Always capture the verbatim
   source sentence first. Paraphrase into the fact bullet second. The
   verbatim passage must exist in the file for the paraphrase to be
   cited.

4. **Stale sources.** If the best available source is 5 years old,
   say so in the passage note. Do not imply currency.

5. **Social as fact.** Glassdoor patterns are signals, not facts. Tag
   and weight accordingly. A single LinkedIn post is not a fact.

6. **Missing "nothing found" as a finding.** If Category 4 (Critical
   coverage) returns nothing material, the brief records "no material
   critical coverage found as of {date}." The absence is the finding.

7. **Wandering outside the selected category list.** The user
   consented to specific categories. Do not run others because
   "something relevant came up." If you find a strong lead in another
   category, flag it to the user and let them decide to run that
   category.

8. **Inventing citations.** The canonical LLM failure mode. If you
   didn't retrieve it, you don't report it. Empty beats fabricated.

---

## Output file shape (`presentations/{slug}/artifacts/company-research.md`)

```markdown
# Company research — {client-name}

_Generated: {ISO-8601 datetime}. Categories run: {list}._

---

## 1. Recent material events

**Summary.** {one- or two-paragraph summary of what was found, or
"no material findings in this category as of {date}"}

### Facts

- {Paraphrased fact}. [from-web: {url} · {date} · {tier}]
- {Paraphrased fact}. [from-web: {url} · {date} · {tier}]

### Verbatim passages

1. {Short label} — "{exact source sentence}." — source: {url} ·
   accessed {date} · {tier}
2. ...

---

## 2. Leadership and strategic direction

... (same structure)

---

## {etc., one section per category that was run}
```

When the skill is invoked again (e.g., the Researcher is called back
later for targeted stakeholder research), **append** to the file —
don't overwrite. Add a new dated subheading or extend the relevant
existing category section.
