"""Plain-Python test harness for pre_render_validator C11 (PPTX field-type gate).

C11 is an additive change: existing C1-C9 must remain byte-equivalent for
PDF callers. These tests focus on:
  - C11 fires only when format includes 'pptx'.
  - Each archetype control (tables_supported, image_fields_supported) is
    enforced.
  - Future field types (chart, embed, ...) halt with a Writer-routed finding.

Run: python3 .claude/skills/test_pre_render_validator_c11.py
Exits 0 on all-pass, 1 on any failure.
"""
from __future__ import annotations

import copy
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pre_render_validator as pv  # noqa: E402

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


REPO_ROOT = Path(__file__).resolve().parents[2]
LIB = "consulting-style-bold"
LIB_PATH = REPO_ROOT / "templates" / LIB
MANIFEST = json.loads((LIB_PATH / "manifest.json").read_text(encoding="utf-8"))
SAMPLE_CONTENT = json.loads(
    (LIB_PATH / "samples" / "content.json").read_text(encoding="utf-8")
)


# Synthetic archetypes — minimal enough to exercise the controls knobs.
ARCHETYPE_NO_CHARTS = {
    "id": "test-no-charts",
    "structure": {},
    "controls": {
        "tables_supported": True,
        "image_fields_supported": True,
        "native_charts_supported": False,
    },
}
ARCHETYPE_NO_TABLES = {
    "id": "test-no-tables",
    "structure": {},
    "controls": {
        "tables_supported": False,
        "image_fields_supported": True,
        "native_charts_supported": False,
    },
}
ARCHETYPE_NO_IMAGES = {
    "id": "test-no-images",
    "structure": {},
    "controls": {
        "tables_supported": True,
        "image_fields_supported": False,
        "native_charts_supported": False,
    },
}


def _content_with_field(field_value: dict) -> dict:
    """Build a minimal content.json with one cover page carrying a typed field."""
    return {
        "library": LIB,
        "meta": {
            "client_name": "Test Client",
            "deck_date": "2026-05-03",
            "confidentiality": "Private",
        },
        "pages": [
            {
                "page_number": 1,
                "slide_type": "cover",
                "fields": {
                    "title": "Test cover headline",
                    "subtitle": "Test subtitle",
                    "extra_field": field_value,
                },
                "evidence": [],
            },
        ],
    }


# =========================================================================
# Task 13.1 Step 4 — C11 firing under format=pptx
# =========================================================================
print("Task 13.1 — C11 fires only under format=pptx:")

# A 'chart' typed field — not in NATIVE_TYPES.
chart_content = _content_with_field({"type": "chart", "spec": "...", "data": []})

# pdf format → C11 silent.
findings_pdf = pv._check_c11_pptx_field_type(
    chart_content, MANIFEST, ARCHETYPE_NO_CHARTS, format="pdf",
)
check("C11 silent under format=pdf",         len(findings_pdf) == 0)

# pptx format → C11 fires once.
findings_pptx = pv._check_c11_pptx_field_type(
    chart_content, MANIFEST, ARCHETYPE_NO_CHARTS, format="pptx",
)
check("C11 fires under format=pptx",         len(findings_pptx) == 1)
check("C11 finding routes to Writer",
      findings_pptx[0]["routes_to"] == pv.ROUTE["C11"])
check("C11 finding mentions field type",
      "chart" in findings_pptx[0]["message"])
check("C11 finding mentions archetype id",
      ARCHETYPE_NO_CHARTS["id"] in findings_pptx[0]["message"])

# both → C11 fires (matches when 'pptx' substring present).
findings_both = pv._check_c11_pptx_field_type(
    chart_content, MANIFEST, ARCHETYPE_NO_CHARTS, format="both",
)
check("C11 fires under format=both",         len(findings_both) == 1)


# =========================================================================
# Native types pass C11
# =========================================================================
print("\nC11 accepts native types:")

table_content = _content_with_field({
    "type": "table",
    "headers": ["A", "B"], "rows": [[1, 2]],
})
image_content = _content_with_field({
    "type": "image", "src": "logo.png", "alt": "test image",
})

f = pv._check_c11_pptx_field_type(table_content, MANIFEST,
                                  ARCHETYPE_NO_CHARTS, format="pptx")
check("C11 silent on native table type",     len(f) == 0)

f = pv._check_c11_pptx_field_type(image_content, MANIFEST,
                                  ARCHETYPE_NO_CHARTS, format="pptx")
check("C11 silent on native image type",     len(f) == 0)


# =========================================================================
# Archetype controls — tables_supported / image_fields_supported
# =========================================================================
print("\nC11 enforces archetype controls:")

f = pv._check_c11_pptx_field_type(table_content, MANIFEST,
                                  ARCHETYPE_NO_TABLES, format="pptx")
check("C11 fires on table when tables_supported=false",
      len(f) == 1 and "tables_supported=false" in f[0]["message"])

f = pv._check_c11_pptx_field_type(image_content, MANIFEST,
                                  ARCHETYPE_NO_IMAGES, format="pptx")
check("C11 fires on image when image_fields_supported=false",
      len(f) == 1 and "image_fields_supported=false" in f[0]["message"])

# When tables_supported=true and image_fields_supported=true (default),
# native types pass even without an archetype.
f = pv._check_c11_pptx_field_type(table_content, MANIFEST, None, format="pptx")
check("C11 silent on native table without archetype",  len(f) == 0)

f = pv._check_c11_pptx_field_type(image_content, MANIFEST, None, format="pptx")
check("C11 silent on native image without archetype",  len(f) == 0)


# =========================================================================
# Untyped fields are not affected
# =========================================================================
print("\nC11 ignores plain string / list fields:")

plain_content = {
    "library": LIB,
    "meta": {
        "client_name": "Test", "deck_date": "2026-05-03",
        "confidentiality": "Private",
    },
    "pages": [
        {
            "page_number": 1, "slide_type": "cover",
            "fields": {
                "title": "headline", "subtitle": "subtitle",
                "list_field": ["a", "b", "c"],
                "untyped_dict": {"shape": "blob", "no_type_key": True},
            },
            "evidence": [],
        },
    ],
}
# An untyped dict (no `type` key) should not trip C11 at all.
f = pv._check_c11_pptx_field_type(plain_content, MANIFEST,
                                  ARCHETYPE_NO_CHARTS, format="pptx")
check("C11 silent on untyped dict / list fields", len(f) == 0)


# =========================================================================
# Multiple typed fields across pages — count fires
# =========================================================================
print("\nC11 emits one finding per offending field:")

multi_content = {
    "library": LIB,
    "meta": {
        "client_name": "Test", "deck_date": "2026-05-03",
        "confidentiality": "Private",
    },
    "pages": [
        {
            "page_number": 1, "slide_type": "cover",
            "fields": {
                "title": "h", "subtitle": "s",
                "f1": {"type": "chart"},
                "f2": {"type": "embed"},
            },
            "evidence": [],
        },
        {
            "page_number": 2, "slide_type": "workstream",
            "fields": {
                "headline": "h",
                "body": "b",
                "f3": {"type": "chart"},
            },
            "evidence": [],
        },
    ],
}
f = pv._check_c11_pptx_field_type(multi_content, MANIFEST,
                                  ARCHETYPE_NO_CHARTS, format="pptx")
check("C11 emits 3 findings for 3 non-native fields", len(f) == 3)
check("C11 findings cover both pages",
      {x["page"] for x in f} == {1, 2})


# =========================================================================
# Existing C1-C9 byte-equivalence under format=pdf (default)
# =========================================================================
print("\nByte-equivalence: C1-C9 unchanged under format=pdf:")

# Run the validator on the real CS sample with both formats and compare
# findings. Since the sample has no typed fields at all, PDF and PPTX
# results should be identical (modulo the implicit checks_run delta,
# which is metadata, not a finding).
banned = []
findings_pdf = pv.run_all_checks(SAMPLE_CONTENT, MANIFEST, banned,
                                 archetype=None, format="pdf")
findings_pptx = pv.run_all_checks(SAMPLE_CONTENT, MANIFEST, banned,
                                  archetype=None, format="pptx")
check("PDF and PPTX findings match on no-typed-field content",
      findings_pdf == findings_pptx)


# =========================================================================
# CLI integration
# =========================================================================
print("\nCLI: --format flag:")
import subprocess

WORKDIR = Path(tempfile.mkdtemp(prefix="c11_cli_"))

# Write a content.json with a chart field.
chart_path = WORKDIR / "chart.json"
chart_path.write_text(json.dumps(chart_content), encoding="utf-8")

script = REPO_ROOT / ".claude" / "skills" / "pre_render_validator.py"

# Default (pdf) → C11 silent → only baseline findings (if any).
proc_pdf = subprocess.run(
    [sys.executable, str(script),
     "--content", str(chart_path),
     "--library", LIB,
     "--out-json", str(WORKDIR / "pdf.json"),
     "--out-md", str(WORKDIR / "pdf.md")],
    capture_output=True, text=True,
)
pdf_report = json.loads((WORKDIR / "pdf.json").read_text())
pdf_c11 = [f for f in pdf_report["findings"] if f["check"] == "C11"]
check("CLI --format=pdf (default) emits no C11", len(pdf_c11) == 0)

# Pptx → C11 fires.
proc_pptx = subprocess.run(
    [sys.executable, str(script),
     "--content", str(chart_path),
     "--library", LIB,
     "--out-json", str(WORKDIR / "pptx.json"),
     "--out-md", str(WORKDIR / "pptx.md"),
     "--format", "pptx"],
    capture_output=True, text=True,
)
pptx_report = json.loads((WORKDIR / "pptx.json").read_text())
pptx_c11 = [f for f in pptx_report["findings"] if f["check"] == "C11"]
check("CLI --format=pptx emits a C11 finding", len(pptx_c11) >= 1)
check("CLI exits 3 when C11 errors present",   proc_pptx.returncode == 3)
check("CLI report records format=pptx",        pptx_report.get("format") == "pptx")


# =========================================================================
# Final tally
# =========================================================================
print("")
print(f"{PASS} passed, {FAIL} failed")
if FAIL:
    print("FAILURES:")
    for f in FAILURES:
        print(f"  - {f}")
sys.exit(1 if FAIL else 0)
