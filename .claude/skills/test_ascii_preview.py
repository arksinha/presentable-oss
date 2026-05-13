"""Plain-Python test harness for ascii_preview.

Run: python3 .claude/skills/test_ascii_preview.py
Exits 0 on all-pass, 1 on any failure.
"""
from __future__ import annotations

import sys
from pathlib import Path

# Add this dir to sys.path so we can import the sibling module.
sys.path.insert(0, str(Path(__file__).resolve().parent))

import ascii_preview as ap  # noqa: E402

PASS = 0
FAIL = 0
FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        FAILURES.append(f"{name}{(': ' + detail) if detail else ''}")
        print(f"  FAIL {name}{(' — ' + detail) if detail else ''}")


# ---- Fixtures --------------------------------------------------------------

MANIFEST = {
    "name": "consulting-style-bold",
    "slide_types": {
        "proof-grid": {
            "field_contract": {
                "headline":     {"type": "string",      "required": True,  "char_limit": 120},
                "intro":        {"type": "paragraph",   "required": False, "word_limit": 60},
                "tiles":        {"type": "object_list", "required": True},
                "closing_strip":{"type": "paragraph",   "required": False, "word_limit": 60},
            }
        },
        "cover": {
            "field_contract": {
                "title":    {"type": "string", "required": True,  "char_limit": 80},
                "subtitle": {"type": "string", "required": False, "char_limit": 80},
            }
        },
    },
}

OUTLINE_PAGE = {
    "page_number": 13,
    "slide_type": "proof-grid",
    "claim": "Three productized capabilities our practice runs today.",
    "section_number": 2,
    "section_name": "AI CoE",
    "fields_planned": ["headline", "intro", "tiles", "closing_strip"],
    "evidence_plan": [
        {"claim": "Document extractor — packaged accelerator.", "tag": "[user-stated]"},
        {"claim": "Agentic platform builds in production.",     "tag": "[user-stated]"},
    ],
}

CONTENT_PAGE = {
    "page_number": 13,
    "slide_type": "proof-grid",
    "section_number": 2,
    "section_name": "AI CoE",
    "fields": {
        "headline": "Three productized capabilities our practice runs today.",
        "intro": "Our practice has heavily adopted AI internally.",
        "tiles": [
            {"label": "Document extraction", "heading": "Packaged accelerator", "body": "Open-source stack."},
            {"label": "Agentic platforms",   "heading": "Build expertise",      "body": "Multi-agent."},
        ],
        "closing_strip": "We deploy what we run.",
    },
    "evidence": [
        {"claim": "Document extractor.",  "citation": "[user-stated]"},
    ],
}

# ---- Skeleton-mode tests ---------------------------------------------------

print("\n[skeleton mode]")

s = ap.render_skeleton(OUTLINE_PAGE, MANIFEST, width=80)

check("skeleton: returns a string", isinstance(s, str))
check("skeleton: every line is at most 80 cols",
      all(len(line) <= 80 for line in s.splitlines()),
      detail=f"longest line={max(len(line) for line in s.splitlines()) if s else 0}")
check("skeleton: contains page header", "Page 13" in s)
check("skeleton: contains slide_type", "proof-grid" in s)
check("skeleton: contains section label", "02" in s and "AI COE" in s)
check("skeleton: contains the claim", "Three productized capabilities" in s)
check("skeleton: lists every planned field",
      all(f in s for f in ["headline", "intro", "tiles", "closing_strip"]))
check("skeleton: marks required vs optional",
      "required" in s.lower() and "optional" in s.lower())
check("skeleton: shows evidence plan", "[user-stated]" in s and "Document extractor" in s)
check("skeleton: shows char_limit annotation", "120" in s)
check("skeleton: shows word_limit annotation", "60" in s)

# Unknown slide_type → ManifestContractError
try:
    ap.render_skeleton({**OUTLINE_PAGE, "slide_type": "no-such-type"}, MANIFEST)
    check("skeleton: unknown slide_type raises", False, "no exception")
except ap.ManifestContractError:
    check("skeleton: unknown slide_type raises", True)
except Exception as e:
    check("skeleton: unknown slide_type raises", False, f"wrong exception: {type(e).__name__}")

# ---- Filled-mode tests -----------------------------------------------------

print("\n[filled mode]")

f = ap.render_filled(CONTENT_PAGE, MANIFEST, width=80)

check("filled: returns a string", isinstance(f, str))
check("filled: every line is at most 80 cols",
      all(len(line) <= 80 for line in f.splitlines()),
      detail=f"longest line={max(len(line) for line in f.splitlines()) if f else 0}")
check("filled: contains page header", "Page 13" in f)
check("filled: shows headline", "Three productized capabilities" in f)
check("filled: shows intro", "heavily adopted AI" in f)
check("filled: shows each tile label", "Document extraction" in f and "Agentic platforms" in f)
check("filled: shows tile headings", "Packaged accelerator" in f)
check("filled: shows closing strip", "deploy what we run" in f)
check("filled: shows evidence", "[user-stated]" in f)

# Missing required field → ManifestContractError
broken = {**CONTENT_PAGE, "fields": {"intro": "x"}}  # no headline
try:
    ap.render_filled(broken, MANIFEST)
    check("filled: missing required field raises", False, "no exception")
except ap.ManifestContractError:
    check("filled: missing required field raises", True)
except Exception as e:
    check("filled: missing required field raises", False, f"wrong exception: {type(e).__name__}")

# ---- Regression: string section_number should not raise -------------------

print("\n[regression]")

try:
    s2 = ap.render_filled({**CONTENT_PAGE, "section_number": "02"}, MANIFEST, width=80)
    check("regression: string section_number renders cleanly", isinstance(s2, str) and "02" in s2)
except Exception as e:
    check("regression: string section_number renders cleanly", False, f"raised: {type(e).__name__}")

try:
    s3 = ap.render_skeleton({**OUTLINE_PAGE, "section_number": "bogus"}, MANIFEST, width=80)
    # Should fall back to "01" rather than raise
    check("regression: garbage section_number falls back without raising", isinstance(s3, str))
except Exception as e:
    check("regression: garbage section_number falls back without raising", False, f"raised: {type(e).__name__}")

# ---- Regression: long evidence claims must not be truncated ---------------

# 73-char claim with natural word breaks; previously the wrap math fed _row
# content wider than its inner width (78 > 76), triggering silent "…" truncation.
long_claim = "Agentic platform builds multi-agent workflows running in production today"
assert len(long_claim) == 73

long_outline = {**OUTLINE_PAGE, "evidence_plan": [{"claim": long_claim, "tag": "[user-stated]"}]}
s4 = ap.render_skeleton(long_outline, MANIFEST, width=80)
check("regression: 73-char evidence claim is not truncated in skeleton",
      "…" not in s4 and "Agentic platform builds" in s4,
      detail="evidence wrap math should not feed _row content wider than its inner")

long_content = {**CONTENT_PAGE, "evidence": [{"claim": long_claim, "citation": "[user-stated]"}]}
s5 = ap.render_filled(long_content, MANIFEST, width=80)
check("regression: 73-char evidence claim is not truncated in filled",
      "…" not in s5 and "Agentic platform builds" in s5)

# ---- Summary ---------------------------------------------------------------

print(f"\nPASS: {PASS}   FAIL: {FAIL}")
if FAILURES:
    print("Failures:")
    for f in FAILURES:
        print(f"  - {f}")
sys.exit(0 if FAIL == 0 else 1)
