"""Plain-Python test harness for the orchestrator render.py CLI.

Run: python3 tests/test_render_cli.py
Exits 0 on all-pass, 1 on any failure.

Smokes the orchestrator's flag wiring against the consulting-style-bold
sample content. Each call invokes render.py via subprocess so the
arg-parsing path is exercised end-to-end.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SAMPLE_CONTENT = (
    REPO_ROOT / "templates" / "consulting-style-bold" / "samples" / "content.json"
)
RENDER = REPO_ROOT / "render.py"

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


def run(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(RENDER), *args],
        capture_output=True, text=True,
    )


WORKDIR = Path(tempfile.mkdtemp(prefix="render_cli_"))


# =========================================================================
# 16.1 — back-compat: `--output` alone behaves like the old PDF CLI.
# =========================================================================
print("16.1 — PDF-only back-compat:")
pdf_path = WORKDIR / "back_compat.pdf"
proc = run(["--content", str(SAMPLE_CONTENT), "--output", str(pdf_path)])
check("PDF-only run exits 0", proc.returncode == 0,
      detail=f"stdout={proc.stdout!r}\nstderr={proc.stderr!r}")
check("PDF file exists", pdf_path.exists())
check("PDF stdout reports rendered pages",
      "rendered" in proc.stdout and "pages" in proc.stdout)


# =========================================================================
# 16.2 — `--pptx` alone produces a PPTX (no PDF).
# =========================================================================
print("\n16.2 — PPTX-only flow:")
pptx_path = WORKDIR / "pptx_only.pptx"
proc = run(["--content", str(SAMPLE_CONTENT), "--pptx", str(pptx_path)])
check("PPTX-only run exits 0", proc.returncode == 0,
      detail=f"stdout={proc.stdout!r}\nstderr={proc.stderr!r}")
check("PPTX file exists", pptx_path.exists())


# =========================================================================
# 16.3 — `--output` + `--pptx` produces both.
# =========================================================================
print("\n16.3 — combined PDF + PPTX:")
pdf2 = WORKDIR / "both.pdf"
pptx2 = WORKDIR / "both.pptx"
proc = run([
    "--content", str(SAMPLE_CONTENT),
    "--output", str(pdf2),
    "--pptx", str(pptx2),
])
check("combined run exits 0", proc.returncode == 0,
      detail=f"stderr={proc.stderr!r}")
check("PDF file exists",  pdf2.exists())
check("PPTX file exists", pptx2.exists())


# =========================================================================
# 16.4 — per-slug output dirs are auto-created.
# =========================================================================
print("\n16.4 — per-slug output dirs:")
slug_pdf = WORKDIR / "newslug" / "deck.pdf"
slug_pptx = WORKDIR / "newslug" / "deck.pptx"
proc = run([
    "--content", str(SAMPLE_CONTENT),
    "--output", str(slug_pdf),
    "--pptx", str(slug_pptx),
])
check("per-slug run exits 0", proc.returncode == 0,
      detail=f"stderr={proc.stderr!r}")
check("per-slug dir auto-created", (WORKDIR / "newslug").is_dir())
check("per-slug PDF exists", slug_pdf.exists())
check("per-slug PPTX exists", slug_pptx.exists())


# =========================================================================
# 16.5 — flag validation: bare invocation fails 2.
# =========================================================================
print("\n16.5 — flag validation:")
proc = run(["--content", str(SAMPLE_CONTENT)])
check("no --output and no --pptx exits 2", proc.returncode == 2,
      detail=f"stderr={proc.stderr!r}")
check("error message names both flags",
      "--output" in proc.stderr and "--pptx" in proc.stderr)

# Missing content file -> 2.
proc = run(["--content", "/nonexistent.json", "--output", str(WORKDIR / "x.pdf")])
check("missing content exits 2", proc.returncode == 2)

# --master without --pptx prints a warn but doesn't halt.
pdf_warn = WORKDIR / "warn.pdf"
proc = run([
    "--content", str(SAMPLE_CONTENT),
    "--output", str(pdf_warn),
    "--master", "/some/master.pptx",  # ignored without --pptx
])
check("--master without --pptx exits 0", proc.returncode == 0,
      detail=f"stderr={proc.stderr!r}")
check("--master without --pptx prints warn",
      "warn:" in proc.stderr.lower() or "warning" in proc.stderr.lower())

# --remap without --master prints a warn but doesn't halt.
pdf_warn2 = WORKDIR / "warn2.pdf"
proc = run([
    "--content", str(SAMPLE_CONTENT),
    "--output", str(pdf_warn2),
    "--remap",
])
check("--remap without --master exits 0", proc.returncode == 0,
      detail=f"stderr={proc.stderr!r}")
check("--remap without --master prints warn",
      "warn:" in proc.stderr.lower() or "warning" in proc.stderr.lower())


# =========================================================================
# 16.6 — bad library name routes to exit 3.
# =========================================================================
print("\n16.6 — bad library name:")
bad = WORKDIR / "bad.pdf"
proc = run([
    "--content", str(SAMPLE_CONTENT),
    "--library", "no-such-library",
    "--output", str(bad),
])
check("bad library exits 3", proc.returncode == 3,
      detail=f"stderr={proc.stderr!r}")


# =========================================================================
# 16.7 — combined render-report.md is emitted.
# =========================================================================
print("\n16.7 — combined render report:")
report = REPO_ROOT / "artifacts" / "render-report.md"
report_pdf = WORKDIR / "report-flow.pdf"
report_pptx = WORKDIR / "report-flow.pptx"
proc = run([
    "--content", str(SAMPLE_CONTENT),
    "--output", str(report_pdf),
    "--pptx", str(report_pptx),
])
check("combined report exits 0", proc.returncode == 0)
check("artifacts/render-report.md exists", report.exists())
report_text = report.read_text(encoding="utf-8")
check("report has PDF section", "## PDF" in report_text)
check("report has PPTX section", "## PPTX" in report_text)
check("report names PDF output path",
      str(report_pdf) in report_text)
check("report names PPTX output path",
      str(report_pptx) in report_text)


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
