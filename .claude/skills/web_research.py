"""
web_research — structured data and helpers for the web-research skill.

This module provides the deterministic parts of the web-research skill:
the category data (query patterns, source priorities, budgets, stopping
criteria), tier classification, citation formatting, and the markdown
helpers that append to artifacts/company-research.md.

The non-deterministic parts — actually running web_search/web_fetch and
extracting verbatim passages — are executed by the Researcher agent
using Claude Code's built-in tools, guided by .claude/skills/web-research.md.
This module is the data layer it calls into.

Canonical methodology lives at specs/web-research.md.
Provenance tag format lives at specs/provenance-format.md.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Iterable
from urllib.parse import urlparse

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPANY_RESEARCH_PATH = REPO_ROOT / "artifacts" / "company-research.md"

VALID_TIERS = ("primary", "reputable-secondary", "analyst", "aggregator", "social")
VALID_CATEGORIES = (
    "recent-events",
    "leadership",
    "stakeholders",
    "critical-coverage",
    "industry",
    "custom",
)


# ---------------------------------------------------------------------------
# Category definitions
# ---------------------------------------------------------------------------

# Query patterns use {company} as the substitution token. Stakeholder and
# custom categories also use {stakeholder} and {focus}. {year} resolves to
# the current calendar year at invocation time. Researcher substitutes
# tokens before running web_search.

CATEGORIES: dict[str, dict] = {
    "recent-events": {
        "title": "Recent material events",
        "purpose": (
            "Material things in the last 18 months that change how a "
            "strategist should frame the pitch. Earnings direction, M&A, "
            "leadership change, restructuring, public incidents."
        ),
        "query_patterns": [
            '"{company}" earnings {year}',
            '"{company}" Q3 OR Q4 results',
            '"{company}" announcement OR acquisition OR layoffs',
            '"{company}" news {year}',
            '"{company}" SEC filing 10-K OR 10-Q',
        ],
        "tier_priority": ["primary", "reputable-secondary", "aggregator"],
        "capture_criteria": (
            "Earnings direction with magnitudes; material announcements; "
            "leadership changes; M&A; restructurings; public incidents. "
            "Skip minor product news unless it bears on the mandate."
        ),
        "budget": 6,
        "stop_criterion": (
            "Last 4 quarters and major announcements in the last 18 months "
            "are mapped, or budget exhausted."
        ),
    },
    "leadership": {
        "title": "Leadership and strategic direction",
        "purpose": (
            "Stated strategic priorities in the words of the CEO or board. "
            "Frames what will resonate and what will sound contrarian."
        ),
        "query_patterns": [
            '"{ceo}" "{company}" strategy OR interview',
            '"{company}" investor day {year}',
            '"{company}" letter to shareholders',
            '"{ceo}" keynote OR speech',
            '"{company}" CFO priorities',
        ],
        "tier_priority": ["primary", "reputable-secondary", "social"],
        "capture_criteria": (
            "Named strategic priorities; multi-year plans; named "
            "initiatives; public commitments (targets, dates). "
            "Capture as close to verbatim as practical."
        ),
        "budget": 5,
        "stop_criterion": (
            "Current strategic narrative captured in the CEO's (or CFO's) "
            "own words, with at least one primary source."
        ),
    },
    "stakeholders": {
        "title": "Stakeholder backgrounds",
        "purpose": (
            "Career history, prior affiliations, and public positions of "
            "named stakeholders. Lets the Strategist anticipate what each "
            "person will latch onto."
        ),
        "query_patterns": [
            '"{stakeholder}" "{company}" {role}',
            '"{stakeholder}" interview OR profile',
            '"{stakeholder}" prior OR previously',
            '"{stakeholder}" linkedin',
        ],
        "tier_priority": ["reputable-secondary", "social", "primary"],
        "capture_criteria": (
            "Career arc (last 2-3 roles); named prior employers; public "
            "positions on topics adjacent to the mandate; signals of "
            "values or priorities. Stop short of personal detail."
        ),
        "budget_per_person": 3,
        "max_people": 3,
        "stop_criterion": (
            "Career arc and relevant public positions captured for each "
            "named stakeholder. 'No public record found' is a finding."
        ),
    },
    "critical-coverage": {
        "title": "Problems and critical coverage",
        "purpose": (
            "Things that might embarrass the client or the pitch if "
            "raised naively. Patterns that may reframe the mandate."
        ),
        "query_patterns": [
            '"{company}" lawsuit OR settlement',
            '"{company}" criticism OR controversy',
            '"{company}" glassdoor OR employee reviews',
            '"{company}" regulator OR investigation OR fine',
            '"{company}" short report',
            '"{company}" activist investor',
        ],
        "tier_priority": ["primary", "reputable-secondary", "social"],
        "capture_criteria": (
            "Legal actions; regulatory issues; sustained negative press; "
            "employee or customer sentiment patterns; activist positions. "
            "Patterns and load-bearing events, not every critical article."
        ),
        "budget": 5,
        "stop_criterion": (
            "Material problems identified, OR explicit 'no material "
            "critical coverage found as of {date}' recorded."
        ),
    },
    "industry": {
        "title": "Industry and competitive context",
        "purpose": (
            "Structural frame around the client - competitive set, "
            "headwinds, tailwinds, recent market-structure changes."
        ),
        "query_patterns": [
            '"{industry}" market size {year}',
            '"{company}" competitors',
            '"{industry}" trends {year}',
            '"{industry}" consolidation OR M&A',
            '"{industry}" regulation {year}',
        ],
        "tier_priority": ["analyst", "reputable-secondary", "primary"],
        "capture_criteria": (
            "Named competitive set (not landscape prose); 2-3 structural "
            "trends that materially shape the client's position; recent "
            "regulatory or market-structure shifts."
        ),
        "budget": 5,
        "stop_criterion": (
            "Competitive frame and 2-3 structural trends captured."
        ),
    },
    "custom": {
        "title": "Custom focus",
        "purpose": (
            "User-specified topic. Researcher derives 2-4 queries from "
            "the focus string."
        ),
        "query_patterns": [],  # derived from {focus} at invocation time
        "tier_priority": [
            "primary",
            "reputable-secondary",
            "analyst",
            "aggregator",
            "social",
        ],
        "capture_criteria": "Whatever the user asked for. Resist scope creep within the focus.",
        "budget": 4,
        "stop_criterion": (
            "User-specified topic covered to its warranted depth, or "
            "budget exhausted."
        ),
    },
}


# ---------------------------------------------------------------------------
# Tier classification
# ---------------------------------------------------------------------------

# Domain → tier mapping (heuristic). When a domain isn't matched, the
# tier defaults to "aggregator" for unknown news/aggregation-shaped
# domains and "social" for known social platforms. Override the
# heuristic on evidence — e.g., a Reuters URL republishing an SEC
# filing should be tagged primary for the filing's content.

_PRIMARY_DOMAIN_PATTERNS = [
    r"sec\.gov$",
    r"investor\.[^/]+$",  # investor.acme.com
    r"investors\.[^/]+$",
    r"ir\.[^/]+$",  # ir.acme.com
    r"federalreserve\.gov$",
    r"ftc\.gov$",
    r"justice\.gov$",
    r"courtlistener\.com$",
    r"pacer\.gov$",
    r"europa\.eu$",
    r"gov\.uk$",
]

_REPUTABLE_SECONDARY_DOMAINS = {
    "ft.com",
    "wsj.com",
    "reuters.com",
    "bloomberg.com",
    "economist.com",
    "nytimes.com",
    "washingtonpost.com",
    "axios.com",
    "thetimes.co.uk",
    "telegraph.co.uk",
    "barrons.com",
    "marketwatch.com",  # secondary not aggregator — has staff reporters
    "cnbc.com",
}

_ANALYST_DOMAINS = {
    "gartner.com",
    "forrester.com",
    "mckinsey.com",
    "bcg.com",
    "bain.com",
    "deloitte.com",
    "kpmg.com",
    "ey.com",
    "pwc.com",
    "idc.com",
    "morningstar.com",
}

_AGGREGATOR_DOMAINS = {
    "wikipedia.org",
    "en.wikipedia.org",
    "yahoo.com",
    "finance.yahoo.com",
    "news.google.com",
    "crunchbase.com",
    "pitchbook.com",
    "owler.com",
    "zoominfo.com",
}

_SOCIAL_DOMAINS = {
    "linkedin.com",
    "twitter.com",
    "x.com",
    "reddit.com",
    "glassdoor.com",
    "indeed.com",  # employee sentiment
    "blind.app",
    "facebook.com",
    "instagram.com",
}


def classify_tier(url: str) -> str:
    """Heuristic tier classification by domain.

    Returns one of VALID_TIERS. Defaults to 'reputable-secondary' for
    unmatched domains that look like editorial publications, and
    'aggregator' otherwise. The Researcher should override on evidence —
    a Bloomberg republication of an SEC filing is tagged primary for
    the filing content, not reputable-secondary for the wrapper.
    """
    if not url:
        return "aggregator"
    host = urlparse(url).hostname or ""
    host = host.lower().lstrip("www.")

    for pattern in _PRIMARY_DOMAIN_PATTERNS:
        if re.search(pattern, host):
            return "primary"
    if host in _REPUTABLE_SECONDARY_DOMAINS:
        return "reputable-secondary"
    if host in _ANALYST_DOMAINS:
        return "analyst"
    if host in _AGGREGATOR_DOMAINS:
        return "aggregator"
    if host in _SOCIAL_DOMAINS:
        return "social"
    # Unknown editorial-shaped domains default conservatively.
    return "reputable-secondary" if "." in host else "aggregator"


# ---------------------------------------------------------------------------
# Citation formatting
# ---------------------------------------------------------------------------

def format_provenance(url: str, accessed: str | date, tier: str) -> str:
    """Build a [from-web: url · YYYY-MM-DD · tier] tag.

    Per specs/provenance-format.md. Validators pattern-match this exact
    shape — character-for-character matters.
    """
    if tier not in VALID_TIERS:
        raise ValueError(f"invalid tier: {tier!r}; must be one of {VALID_TIERS}")
    if isinstance(accessed, date):
        accessed_str = accessed.isoformat()
    else:
        accessed_str = accessed
        # Soft validate format; allow 'date-unknown' sentinel per skill rules.
        if accessed_str != "date-unknown" and not re.fullmatch(
            r"\d{4}-\d{2}-\d{2}", accessed_str
        ):
            raise ValueError(
                f"accessed must be ISO date YYYY-MM-DD or 'date-unknown', "
                f"got {accessed_str!r}"
            )
    return f"[from-web: {url} · {accessed_str} · {tier}]"


# ---------------------------------------------------------------------------
# Finding shape
# ---------------------------------------------------------------------------

@dataclass
class Finding:
    """One captured fact with its supporting verbatim passage."""

    category: str
    fact: str  # paraphrased, one short sentence
    verbatim: str  # exact source sentence
    url: str
    accessed: str  # ISO date or 'date-unknown'
    tier: str
    label: str = ""  # short tag for the verbatim subsection (auto if empty)

    def citation(self) -> str:
        return format_provenance(self.url, self.accessed, self.tier)

    def to_dict(self) -> dict:
        return {
            "category": self.category,
            "fact": self.fact,
            "verbatim": self.verbatim,
            "url": self.url,
            "accessed": self.accessed,
            "tier": self.tier,
            "label": self.label,
            "citation": self.citation(),
        }


@dataclass
class CategoryRun:
    """Result of running one category."""

    category: str
    findings: list[Finding] = field(default_factory=list)
    summary: str = ""  # human-written summary paragraph
    queries_run: int = 0
    no_material_findings: bool = False


# ---------------------------------------------------------------------------
# Markdown rendering
# ---------------------------------------------------------------------------

def _category_section(run: CategoryRun, category_meta: dict) -> str:
    """Render one category section in the company-research.md format."""
    lines: list[str] = []
    lines.append(f"## {category_meta['title']}")
    lines.append("")
    if run.no_material_findings or not run.findings:
        summary = run.summary or (
            f"No material findings in this category as of "
            f"{date.today().isoformat()}."
        )
        lines.append(f"**Summary.** {summary}")
        lines.append("")
        lines.append("---")
        lines.append("")
        return "\n".join(lines)

    summary = run.summary or (
        f"{len(run.findings)} findings captured across "
        f"{run.queries_run} queries."
    )
    lines.append(f"**Summary.** {summary}")
    lines.append("")
    lines.append("### Facts")
    lines.append("")
    for finding in run.findings:
        lines.append(f"- {finding.fact} {finding.citation()}")
    lines.append("")
    lines.append("### Verbatim passages")
    lines.append("")
    for i, finding in enumerate(run.findings, start=1):
        label = finding.label or finding.fact[:60].rstrip(".") + "…"
        lines.append(
            f'{i}. {label} — "{finding.verbatim}" — '
            f"source: {finding.url} · accessed {finding.accessed} · {finding.tier}"
        )
    lines.append("")
    lines.append("---")
    lines.append("")
    return "\n".join(lines)


def append_category_section(
    run: CategoryRun,
    company_research_path: Path = COMPANY_RESEARCH_PATH,
    client_name: str | None = None,
) -> None:
    """Append a category section to artifacts/company-research.md.

    Creates the file with a header on first invocation; appends on
    subsequent invocations. The file is cumulative across invocations
    of the skill — never overwritten.
    """
    company_research_path.parent.mkdir(parents=True, exist_ok=True)
    category_meta = CATEGORIES[run.category]
    section = _category_section(run, category_meta)

    if not company_research_path.exists():
        header = _build_header(client_name or "client")
        company_research_path.write_text(header + section, encoding="utf-8")
    else:
        with company_research_path.open("a", encoding="utf-8") as f:
            f.write(section)


def _build_header(client_name: str) -> str:
    """File header written on first invocation."""
    today = date.today().isoformat()
    return (
        f"# Company research — {client_name}\n"
        f"\n"
        f"_First written: {today}. This file is cumulative — appended "
        f"on each web-research invocation._\n"
        f"\n"
        f"---\n"
        f"\n"
    )


# ---------------------------------------------------------------------------
# Research orchestration stub
# ---------------------------------------------------------------------------

def research(
    category: str,
    context: dict,
    budget: int | None = None,
) -> CategoryRun:
    """Skeleton for one-category research.

    The Researcher is the actual driver — it reads CATEGORIES[category]
    to get query patterns, runs web_search/web_fetch via Claude Code's
    built-in tools, extracts findings, and constructs a CategoryRun
    with verified Finding objects. This function returns the empty
    shell with the budget resolved, plus a sanity check on the
    category name.

    The reason this isn't a self-contained Python implementation: the
    web-search and web-fetch tools are Claude Code's, not Python
    libraries. Putting fake search calls here would hide that.

    Args:
        category: one of VALID_CATEGORIES.
        context: dict with at least {"company": str}; may also include
            "ceo", "industry", "stakeholders" (list[dict]), "focus".
        budget: optional override of the category default budget.

    Returns:
        CategoryRun shell with empty findings list. The Researcher
        populates findings during the search loop, then calls
        append_category_section(run).
    """
    if category not in VALID_CATEGORIES:
        raise ValueError(
            f"unknown category {category!r}; must be one of {VALID_CATEGORIES}"
        )
    if "company" not in context or not context["company"]:
        raise ValueError("context must include a 'company' key")

    return CategoryRun(category=category)


def resolved_query_patterns(category: str, context: dict) -> list[str]:
    """Substitute {company}, {ceo}, {industry}, {focus}, {year}, {role},
    {stakeholder} placeholders into the category's query patterns.

    For the 'stakeholders' category, returns query patterns for the
    first stakeholder in context['stakeholders']; the Researcher loops
    over multiple stakeholders.

    For 'custom', context['focus'] supplies query patterns directly if
    given as a list, otherwise a single-query fallback is generated.
    """
    meta = CATEGORIES[category]
    patterns = list(meta["query_patterns"])
    year = context.get("year") or str(date.today().year)
    company = context.get("company", "")
    ceo = context.get("ceo", "")
    industry = context.get("industry", "")

    if category == "stakeholders":
        stakeholders = context.get("stakeholders") or []
        if not stakeholders:
            return []
        first = stakeholders[0]
        patterns = [
            p.replace("{stakeholder}", first.get("name", ""))
             .replace("{role}", first.get("role", ""))
            for p in patterns
        ]
    elif category == "custom":
        focus = context.get("focus") or ""
        if isinstance(focus, list):
            return list(focus)
        if focus:
            patterns = [
                f'"{company}" {focus}',
                f'{focus} {company} {year}',
                f'{focus} industry analysis',
            ]
        else:
            return []

    out = []
    for p in patterns:
        out.append(
            p.replace("{company}", company)
             .replace("{ceo}", ceo)
             .replace("{industry}", industry)
             .replace("{year}", year)
        )
    return out


# ---------------------------------------------------------------------------
# Consolidation for user summary
# ---------------------------------------------------------------------------

# Pitch-relevance ranking, highest first. The Researcher uses these
# tags when building the user summary; ordering here matches the order
# in .claude/skills/web-research.md.

RELEVANCE_BUCKETS = (
    "directly-on-mandate",
    "hidden-or-divergent-mandate",
    "primary-decision-maker-priority",
    "material-recent-event",
    "regulatory-legal-activist",
    "structural-trend",
    "stakeholder-prior-affiliation",
    "industry-benchmark",
)


def consolidate_findings(
    runs: Iterable[CategoryRun],
    target_count: int = 8,
    min_count: int = 5,
) -> list[dict]:
    """Pick the most pitch-relevant findings for the user summary.

    The Researcher applies its own judgment to assign each finding to a
    relevance bucket (the Researcher knows the mandate; this function
    doesn't). To use this helper, attach a 'relevance' key to each
    Finding's __dict__-style record before calling — or pre-rank
    findings yourself and pass them in order.

    This implementation returns the first target_count findings from
    the input order, capped at total findings available, with min_count
    as a floor when there are fewer than target_count overall. The
    Researcher passes already-ranked findings in.
    """
    flat: list[dict] = []
    for run in runs:
        for finding in run.findings:
            flat.append(finding.to_dict())
    if not flat:
        return []
    n = max(min_count, min(target_count, len(flat)))
    return flat[:n]


# ---------------------------------------------------------------------------
# CLI — primarily for sanity checking the data and helpers
# ---------------------------------------------------------------------------

def _cli() -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="Sanity check the web-research skill data and helpers."
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_q = sub.add_parser(
        "queries", help="Print resolved query patterns for a category."
    )
    p_q.add_argument("category", choices=VALID_CATEGORIES)
    p_q.add_argument("--company", required=True)
    p_q.add_argument("--ceo", default="")
    p_q.add_argument("--industry", default="")
    p_q.add_argument("--focus", default="")
    p_q.add_argument("--stakeholder", default="")
    p_q.add_argument("--role", default="")

    p_t = sub.add_parser("tier", help="Classify a URL's source tier.")
    p_t.add_argument("url")

    p_c = sub.add_parser(
        "categories", help="Print the registered categories as JSON."
    )

    args = parser.parse_args()

    if args.cmd == "queries":
        ctx = {
            "company": args.company,
            "ceo": args.ceo,
            "industry": args.industry,
            "focus": args.focus,
        }
        if args.stakeholder:
            ctx["stakeholders"] = [
                {"name": args.stakeholder, "role": args.role}
            ]
        for q in resolved_query_patterns(args.category, ctx):
            print(q)
        return 0

    if args.cmd == "tier":
        print(classify_tier(args.url))
        return 0

    if args.cmd == "categories":
        # Strip non-serializable bits if any.
        print(json.dumps(CATEGORIES, indent=2))
        return 0

    return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(_cli())
