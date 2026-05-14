#!/usr/bin/env python3
"""Sensitivity harness — inject 5 specific errors one at a time and confirm
the right validator catches each with the right routing. Restores page
files after each case.

Run from repo root:  python3 artifacts/sensitivity_harness.py
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
ART = REPO / "artifacts"
COPY = ART / "copy"
SRC_PAGE = COPY / "page-03-where-to-play.md"     # workstream, requires_evidence
SRC_BACKUP = ART / "_sensitivity_backup.md"
CONTENT_JSON = ART / "content.json"


def assemble_content() -> None:
    """Re-run Producer step 3 against the current state of artifacts/copy/*.md."""
    meta = yaml.safe_load((ART / "project.yaml").read_text())
    outline = (ART / "outline.md").read_text()
    page_order = []
    for m in re.finditer(r"\*\*Page (\d+)\*\*\s*·\s*`([^`]+)`\s*·\s*`([^`]+)`", outline):
        page_order.append({
            "page_number": int(m.group(1)),
            "slide_type": m.group(2),
            "slug": m.group(3),
        })
    lib_match = re.search(r"^\s*-\s*Library:\s*(\S+)", outline, re.MULTILINE)
    library = lib_match.group(1) if lib_match else "consulting-style-bold"
    content = {"library": library, "meta": meta, "pages": []}
    for entry in sorted(page_order, key=lambda x: x["page_number"]):
        pn, slug = entry["page_number"], entry["slug"]
        fn = COPY / f"page-{pn:02d}-{slug}.md"
        text = fn.read_text()
        m = re.match(r"^---\n(.*?)\n---\n", text, re.DOTALL)
        fm = yaml.safe_load(m.group(1))
        pe = {
            "page_number": pn, "slide_type": fm["slide_type"], "slug": slug,
            "fields": fm.get("fields", {}), "evidence": fm.get("evidence", []),
        }
        if "section_number" in fm: pe["section_number"] = fm["section_number"]
        if "section_name" in fm: pe["section_name"] = fm["section_name"]
        content["pages"].append(pe)
    CONTENT_JSON.write_text(json.dumps(content, indent=2), encoding="utf-8")


def run_pre() -> dict:
    r = subprocess.run([
        "python3", ".claude/skills/pre_render_validator.py",
        "--content", str(CONTENT_JSON),
        "--library", "consulting-style-bold",
        "--out-json", str(ART / "pre-render-report.json"),
        "--out-md",  str(ART / "pre-render-report.md"),
    ], cwd=REPO, capture_output=True, text=True)
    return json.loads((ART / "pre-render-report.json").read_text())


def run_post() -> dict:
    r = subprocess.run([
        "python3", ".claude/skills/post_render_validator.py",
        "--content", str(CONTENT_JSON),
        "--library", "consulting-style-bold",
        "--out-json", str(ART / "post-render-report.json"),
        "--out-md",  str(ART / "post-render-report.md"),
    ], cwd=REPO, capture_output=True, text=True)
    return json.loads((ART / "post-render-report.json").read_text())


def mutate_page(mutator) -> None:
    text = SRC_PAGE.read_text()
    m = re.match(r"^(---\n)(.*?)(\n---\n.*)$", text, re.DOTALL)
    fm = yaml.safe_load(m.group(2))
    mutator(fm)
    new_fm = yaml.safe_dump(fm, sort_keys=False, allow_unicode=True, width=1000)
    SRC_PAGE.write_text(f"{m.group(1)}{new_fm.rstrip()}{m.group(3)}", encoding="utf-8")


def case(title, mutator, validator, predicate):
    shutil.copyfile(SRC_PAGE, SRC_BACKUP)
    try:
        mutate_page(mutator)
        assemble_content()
        rpt = validator()
        findings = rpt["findings"]
        ok, msg = predicate(findings)
        status = "PASS" if ok else "FAIL"
        print(f"[{status}] {title}")
        print(f"        {msg}")
        if not ok:
            print("        raw findings:")
            for f in findings:
                print(f"          - {f['check']}·{f['severity']} pg{f['page']} {f.get('field','')}: {f['message']}")
        return ok
    finally:
        shutil.copyfile(SRC_BACKUP, SRC_PAGE)
        SRC_BACKUP.unlink(missing_ok=True)


# -- mutators & predicates ----------------------------------------------------

def mut_long_headline(fm):
    fm["fields"]["headline"] = (
        "A very long headline deliberately written to exceed the one-hundred character "
        "limit for workstream slide type"
    )  # ~ 120 chars

def pred_c2(findings):
    hits = [f for f in findings if f["check"] == "C2" and f["page"] == 3 and f["field"] == "headline"]
    if hits and hits[0]["severity"] == "error" and hits[0]["routes_to"] == "Writer":
        return True, f"C2 error caught; routed to {hits[0]['routes_to']}; msg: {hits[0]['message']}"
    return False, "no C2 finding against page 3 headline"


def mut_missing_headline(fm):
    del fm["fields"]["headline"]

def pred_c4_missing(findings):
    hits = [f for f in findings if f["check"] == "C4" and f["page"] == 3 and f["field"] == "headline"]
    if hits and hits[0]["severity"] == "error" and hits[0]["routes_to"] == "Writer":
        return True, f"C4 error caught; routed to {hits[0]['routes_to']}; msg: {hits[0]['message']}"
    return False, "no C4 finding for missing headline on page 3"


def mut_banned_word(fm):
    fm["fields"]["body"] = fm["fields"]["body"] + "\n\nWe leverage every cohort signal."

def pred_c6(findings):
    hits = [f for f in findings if f["check"] == "C6" and f["page"] == 3 and "leverage" in f["message"].lower()]
    if hits and hits[0]["severity"] == "error" and hits[0]["routes_to"] == "Writer":
        return True, f"C6 error caught for 'leverage'; routed to {hits[0]['routes_to']}"
    return False, "no C6 finding for 'leverage' on page 3"


def mut_no_evidence(fm):
    fm["evidence"] = []

def pred_c5(findings):
    hits = [f for f in findings if f["check"] == "C5" and f["page"] == 3 and f["field"] == "evidence"]
    if hits and hits[0]["severity"] == "error" and hits[0]["routes_to"] == "Writer":
        return True, f"C5 error caught; routed to {hits[0]['routes_to']}; msg: {hits[0]['message']}"
    return False, "no C5 finding for empty evidence on requires_evidence page 3"


def mut_overflow_headline(fm):
    # 98 chars of a single unbreakable token — passes C2 (char_limit 100) but
    # renders past the headline container width, producing L1 horizontal
    # overflow. Hyphens inserted but most browsers won't break at them by
    # default without word-break: break-word. A single contiguous string is
    # the reliable trigger.
    fm["fields"]["headline"] = (
        "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
    )

def pred_l1(findings):
    hits = [f for f in findings
            if f["check"] == "L1" and f["page"] == 3 and ".ws-headline" in f["element"]]
    if hits and hits[0]["routes_to"] == "Writer":
        return True, f"L1 {hits[0]['severity']} caught on .ws-headline; routed to Writer"
    return False, "no L1 finding on .ws-headline"


# -- run ---------------------------------------------------------------------

def main():
    shutil.copyfile(SRC_PAGE, SRC_BACKUP)
    SRC_BACKUP.unlink()  # just sanity that path is writable

    results = []
    results.append(case("C2 headline over char_limit",
                        mut_long_headline, run_pre, pred_c2))
    results.append(case("C4 missing required field (headline)",
                        mut_missing_headline, run_pre, pred_c4_missing))
    results.append(case("C6 banned hype word ('leverage')",
                        mut_banned_word, run_pre, pred_c6))
    results.append(case("C5 missing evidence on requires_evidence page",
                        mut_no_evidence, run_pre, pred_c5))
    results.append(case("L1 headline horizontal overflow (long unbroken word)",
                        mut_overflow_headline, run_post, pred_l1))

    # Restore final assembly from intact artifacts
    assemble_content()

    passed = sum(1 for r in results if r)
    print()
    print(f"sensitivity: {passed}/{len(results)} cases passed")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
