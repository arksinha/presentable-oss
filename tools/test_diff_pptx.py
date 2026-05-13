"""Plain-Python test harness for tools/diff_pptx.py.

Run: python3 tools/test_diff_pptx.py
Exits 0 on all-pass, 1 on any failure.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / ".claude" / "skills"))

import pptx_master_builder as mb  # noqa: E402
import pptx_injector as inj  # noqa: E402
import pptx_populator as pop  # noqa: E402

import importlib.util
spec = importlib.util.spec_from_file_location(
    "diff_pptx", REPO_ROOT / "tools" / "diff_pptx.py"
)
diff_pptx_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(diff_pptx_mod)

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


WORKDIR = Path(tempfile.mkdtemp(prefix="diff_pptx_"))
LIB = "consulting-serious"
LIB_PATH = REPO_ROOT / "templates" / LIB
SAMPLE_CONTENT = json.loads(
    (LIB_PATH / "samples" / "content.json").read_text(encoding="utf-8")
)


# =========================================================================
# Build a deck from scratch and verify it matches the checked-in sample.
# =========================================================================
print("Task 14.4 — diff_pptx structural identity:")

master_path = WORKDIR / "master.pptx"
deck_path = WORKDIR / "deck.pptx"
mb.build_master(LIB_PATH, master_path)
for st in [
    "cover", "mandate-restatement", "workstream", "compare-2col",
    "timeline", "cross-cutting-insight", "proof-grid", "stream-detail",
    "section-break", "engagement-model", "phase-detail", "close",
]:
    spec_dict = inj._load_spec(LIB, st)
    inj.inject_layout(master_path, spec_dict, LIB)
pop.populate_deck(master_path, SAMPLE_CONTENT, LIB, deck_path)

# Self-diff: same file vs itself.
diffs = diff_pptx_mod.diff_pptx(deck_path, deck_path)
check("self-diff returns empty list",        diffs == [])

# Diff vs the checked-in sample.
checked_in = LIB_PATH / "samples" / "sample.pptx"
diffs = diff_pptx_mod.diff_pptx(deck_path, checked_in)
check("regenerated == checked-in sample.pptx",  diffs == [],
      detail=f"first 3: {diffs[:3]}")


# =========================================================================
# Cross-library diff produces non-empty output.
# =========================================================================
print("\nCross-library diffs are detected:")
ws_sample = REPO_ROOT / "templates" / "consulting-style-bold" / "samples" / "sample.pptx"
diffs = diff_pptx_mod.diff_pptx(deck_path, ws_sample)
check("cross-library diff is non-empty",     len(diffs) > 0)
check("cross-library diff mentions theme",
      any("theme color" in d for d in diffs))


# =========================================================================
# Mutated deck produces a targeted diff.
# =========================================================================
print("\nTargeted mutations show up in diff:")
import zipfile
from lxml import etree
import pptx_oxml as ox

mutant = WORKDIR / "mutant.pptx"
shutil.copyfile(deck_path, mutant)


def _mutate_part(pptx: Path, part_name: str, fn) -> None:
    with zipfile.ZipFile(pptx) as zf:
        names = zf.namelist()
        parts = {n: zf.read(n) for n in names}
    parts[part_name] = fn(parts[part_name])
    with zipfile.ZipFile(pptx, "w", zipfile.ZIP_DEFLATED) as zf:
        for n in names:
            zf.writestr(n, parts[n])


def _twiddle_theme_accent1(blob: bytes) -> bytes:
    root = etree.fromstring(blob)
    nsmap = {"a": ox.NS_A}
    accent1 = root.find(
        "a:themeElements/a:clrScheme/a:accent1/a:srgbClr",
        namespaces=nsmap,
    )
    if accent1 is not None:
        accent1.set("val", "FF00FF")
    return etree.tostring(root, xml_declaration=True, standalone=True,
                          encoding="UTF-8")


# Find the theme part.
with zipfile.ZipFile(mutant) as zf:
    theme_names = [n for n in zf.namelist()
                   if n.startswith("ppt/theme/") and n.endswith(".xml")]
for name in theme_names:
    _mutate_part(mutant, name, _twiddle_theme_accent1)
diffs = diff_pptx_mod.diff_pptx(deck_path, mutant)
check("theme-color mutation shows up",
      any("accent1" in d and "FF00FF" in d for d in diffs))


# =========================================================================
# CLI exit codes
# =========================================================================
print("\nCLI exit codes:")
script = REPO_ROOT / "tools" / "diff_pptx.py"

# identical -> 0
proc = subprocess.run(
    [sys.executable, str(script), str(deck_path), str(deck_path)],
    capture_output=True, text=True,
)
check("CLI exits 0 on identical decks",      proc.returncode == 0)

# different -> 1
proc = subprocess.run(
    [sys.executable, str(script), str(deck_path), str(mutant)],
    capture_output=True, text=True,
)
check("CLI exits 1 when diffs present",      proc.returncode == 1)

# missing input -> 2
proc = subprocess.run(
    [sys.executable, str(script), str(deck_path), "/nope.pptx"],
    capture_output=True, text=True,
)
check("CLI exits 2 on missing input",        proc.returncode == 2)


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
