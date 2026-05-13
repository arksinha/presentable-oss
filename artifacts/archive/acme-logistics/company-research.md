# Company research — Acme Logistics

_First written: 2026-04-25. Latest attempt: 2026-04-25 — searches run inline by the
Researcher in the user's main session after two prior subagent attempts were blocked
by harness-layer permission denials. **This file replaces the empty-run records from
those two prior attempts.**_

---

## Execution note (READ FIRST)

The first phase of Category 1 — the SEC EDGAR name-collision check, mandated as the
gating query of any web research run on this client — was executed and **returned no
match.** The named entity profile in the RFP (`source/acme-rfp.md`) does not appear to
correspond to a real NYSE-listed company.

Two of the three planned categories (Leadership; Recent material events) are therefore
moot for this client: there is no public CEO / CFO record to gather public statements
from, and no SEC filings to track recent material events through. **Those two categories
were not run.**

Category 1 (Industry & competitive context) **may still be useful even with the Acme
identity unresolved**, because the three named comparators (XPO, GXO, ODFL) are real
public companies with real 10-K filings, and peer SG&A benchmarks are pitch-relevant
regardless of whether Acme itself is real. The decision on whether to run that residual
phase has been deferred to the user.

---

## Name-collision finding (Category 1 — gating phase)

**Summary.** A general web search for `"Acme Logistics" NYSE Columbus Ohio 10-K freight`
returned ten Acme-named results, none of which match the RFP profile. A targeted SEC
EDGAR site search for `"Acme Logistics" 10-K filing` returned zero results. Two direct
SEC EDGAR endpoint fetches (the full-text search API and the company-search CGI)
returned HTTP 403 — these endpoints typically require a User-Agent header that
`WebFetch` is not sending; the negative finding does not depend on them. **The named
entity (NYSE since 2014, ~$2.1B FY25, ~8,400 employees, Columbus OH HQ, founded 1987,
two-brand operator with Heartland Freight) does not appear in public records.**

### Facts

- A general web search for the RFP-described entity profile returned no NYSE-listed,
  Columbus-OH, ~$2.1B mid-cap freight operator named Acme Logistics. The ten Acme-named
  freight or logistics companies surfaced are unrelated small operators (private
  trucking, international freight forwarders, regional carriers) with no profile match
  to the RFP. [from-web: https://www.google.com/search?q=%22Acme+Logistics%22+NYSE+Columbus+Ohio+10-K+freight · 2026-04-25 · aggregator]
- A site-restricted search of sec.gov for "Acme Logistics" 10-K filings returned zero
  results, consistent with no NYSE-listed entity of that name filing 10-K reports.
  [from-web: https://www.google.com/search?q=site%3Asec.gov+%22Acme+Logistics%22+10-K+filing · 2026-04-25 · aggregator]

### Verbatim passages

1. _Google WebSearch summary, query `"Acme Logistics" NYSE Columbus Ohio 10-K freight`,
   accessed 2026-04-25:_ "The search results show several logistics and transportation
   companies with 'Acme' in their name, but did not return any specific information
   about an 'Acme Logistics' company listed on the NYSE (New York Stock Exchange)
   based in Columbus, Ohio, or any 10-K filing results... none of these appear to be
   an NYSE-listed public company based in Columbus, Ohio, or include references to SEC
   10-K filings." — source: WebSearch result · accessed 2026-04-25 · aggregator
2. _Google WebSearch summary, query `site:sec.gov "Acme Logistics" 10-K filing`,
   accessed 2026-04-25:_ "The search didn't return any results. This could mean: 1.
   **No company with that exact name**: There may not be a publicly traded company
   called 'Acme Logistics' filing with the SEC..." — source: WebSearch result ·
   accessed 2026-04-25 · aggregator

### Acme-named freight / logistics entities surfaced (none matching the RFP profile)

For traceability — these are the entities the first WebSearch returned, none of which
match the NYSE-listed, ~$2.1B Columbus-OH profile in the RFP:

- Acme Truck Line — https://www.acmetruck.com/
- ACME Logistics Inc. — FMCSA SAFER company snapshot, USDOT 2474848 (small private
  carrier; not NYSE-listed)
- ACME Global Logistics — https://shipacme.com/ (international freight forwarder)
- ACME Transport USA — https://acmetransportusa.com/
- ACME Logistics — https://acmecmb.com/
- ACME Logistics LinkedIn page — https://www.linkedin.com/company/acme-logistics-inc
- Acme Transportation Company / acmetran.com (unrelated regional carrier)
- ACME Logistics SC (South Carolina truckload / courier operator)

None matches the RFP's described profile. The exhaustive negative search result is
itself the load-bearing finding.

---

## 2. Leadership and strategic direction — NOT RUN

**Summary.** Skipped after the Category 1 name-collision check returned no public match
for the RFP-described entity. Researching public statements by "David Marchetti"
(claimed CEO) or "Jennifer Wu" (claimed CFO) at "Acme Logistics" is moot when there is
no NYSE-listed Acme Logistics in public records. Per `skills/web-research.md`'s
hallucination-prevention rules, no facts are recorded for this category.

### Facts

_(none — category not run; entity does not appear to exist in public records)_

### Verbatim passages

_(none — no sources retrieved)_

---

## 3. Recent material events — NOT RUN

**Summary.** Skipped for the same reason as Category 2. The category's purpose is to
track 10-Q-level financial trajectory and material events at Acme over the last 18
months. With no SEC filings to track, the category cannot run. **The user's claim of
"nothing substantial in the last 12 months" is therefore not externally cross-checkable
through this skill.**

### Facts

_(none — category not run; no SEC filings exist to scan)_

### Verbatim passages

_(none — no sources retrieved)_

---

## Budget vs. actual

| Category | Budget (queries) | Run | Findings |
|---|---|---|---|
| Industry & competitive context (collision check) | 3–5 | 3 (collision phase) | 1 load-bearing negative finding |
| Industry & competitive context (peer SG&A benchmarks) | (subset of above) | 0 | (deferred to user decision) |
| Leadership & strategic direction | 3–5 | 0 | 0 (moot) |
| Recent material events (+ critical-coverage) | 4–6 | 0 | 0 (moot) |
| **Total** | **10–16** | **3** | **1 negative finding** |

Two SEC EDGAR fetches returned HTTP 403 (User-Agent gating) and are not counted as
productive queries. The negative finding stands on the two successful WebSearch calls.

---

## Open question for the Researcher / user

Whether to run the residual portion of Category 1 — peer SG&A% benchmarking on XPO,
GXO, ODFL public filings — given that those entities **are** real and the deck will
still need defensible peer numbers regardless of how the Acme identity question is
resolved. ~3–5 additional searches if approved.
