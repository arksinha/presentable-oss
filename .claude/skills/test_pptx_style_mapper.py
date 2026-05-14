"""Plain-Python test harness for pptx_style_mapper.

Run: python3 .claude/skills/test_pptx_style_mapper.py
Exits 0 on all-pass, 1 on any failure.
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pptx_master_builder as mb  # noqa: E402
import pptx_style_mapper as sm  # noqa: E402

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
LIB_PATH = REPO_ROOT / "templates" / "consulting-style-bold"
WORKDIR = Path(tempfile.mkdtemp(prefix="style_mapper_"))


# =========================================================================
# Task 10.1 — _color_to_lab
# =========================================================================
print("Task 10.1 — _color_to_lab:")
black = sm._color_to_lab("000000")
check("black L = 0",                    abs(black[0]) < 0.001, detail=f"got {black[0]}")
check("black a = 0",                    abs(black[1]) < 0.001)
check("black b = 0",                    abs(black[2]) < 0.001)

white = sm._color_to_lab("FFFFFF")
check("white L = 100",                  abs(white[0] - 100.0) < 0.01, detail=f"got {white[0]}")

# Mid-grey -> L ~ 53
mid = sm._color_to_lab("808080")
check("mid-grey L ~ 53",                50 < mid[0] < 55, detail=f"got {mid[0]}")

# Pure red sRGB -> Lab approx (53.24, 80.09, 67.20)
red = sm._color_to_lab("FF0000")
check("red L ~ 53.24",                  abs(red[0] - 53.24) < 0.5, detail=f"got {red[0]}")
check("red a ~ 80",                     red[1] > 70)
check("red b > 0",                      red[2] > 0)

# Hash-prefix and uppercase tolerance
check("#-prefix tolerated",             sm._color_to_lab("#FFFFFF") == sm._color_to_lab("FFFFFF"))
check("lowercase tolerated",            sm._color_to_lab("ffffff") == sm._color_to_lab("FFFFFF"))

try:
    sm._color_to_lab("ZZ")
    check("invalid hex raises", False)
except ValueError:
    check("invalid hex raises", True)


# =========================================================================
# Task 10.2 — _delta_e
# =========================================================================
print("\nTask 10.2 — _delta_e:")
check("identical -> 0",                 sm._delta_e(black, black) == 0.0)
check("black-white > 0",                sm._delta_e(black, white) > 50)
# CIE76 black->white delta_e is exactly the L difference (a=b=0 for both): 100.
check("black-white delta_e ~= 100",     abs(sm._delta_e(black, white) - 100.0) < 0.01)
# Symmetric
check("symmetric",                      sm._delta_e(red, white) == sm._delta_e(white, red))


# =========================================================================
# Task 10.3 — _classify_font_kind
# =========================================================================
print("\nTask 10.3 — _classify_font_kind:")
check("Inter -> sans",                  sm._classify_font_kind("Inter") == "sans")
check("Source Serif 4 -> serif",        sm._classify_font_kind("Source Serif 4") == "serif")
check("Georgia -> serif",               sm._classify_font_kind("Georgia") == "serif")
check("Helvetica -> sans",              sm._classify_font_kind("Helvetica") == "sans")
check("Söhne -> sans",                  sm._classify_font_kind("Söhne") == "sans")
check("JetBrains Mono -> mono",         sm._classify_font_kind("JetBrains Mono") == "mono")
check("Courier -> mono",                sm._classify_font_kind("Courier New") == "mono")
check("Fraunces -> serif",              sm._classify_font_kind("Fraunces") == "serif")
check("unknown -> sans (fallback)",     sm._classify_font_kind("ZZZ Brand Face") == "sans")
check("empty -> sans",                  sm._classify_font_kind("") == "sans")


# =========================================================================
# Task 10.4/10.5 — propose_mapping + confidence buckets
# =========================================================================
print("\nTask 10.4 — propose_mapping (identity case):")
# Build a synthetic host_theme that matches consulting-style-bold exactly.
# (style-bold uses Inter for every font token, so all font rows are sans-kind matches.)
manifest = json.loads((LIB_PATH / "manifest.json").read_text())
tokens = manifest["tokens"]
identity_theme = {
    "colors": {
        "bg1":      tokens["color"]["bg"].lstrip("#").upper(),
        "tx1":      tokens["color"]["ink"].lstrip("#").upper(),
        "bg2":      tokens["color"]["accent-tint"].lstrip("#").upper(),
        "tx2":      tokens["color"]["ink-muted"].lstrip("#").upper(),
        "accent1":  tokens["color"]["accent"].lstrip("#").upper(),
        "accent2":  tokens["color"]["accent-dark"].lstrip("#").upper(),
        "accent3":  tokens["color"]["warm"].lstrip("#").upper(),
        "accent4":  tokens["color"]["rule"].lstrip("#").upper(),
        "accent5":  tokens["color"]["accent-tint"].lstrip("#").upper(),
        "accent6":  "808080",
        "hlink":    tokens["color"]["accent"].lstrip("#").upper(),
        "folHlink": tokens["color"]["accent-dark"].lstrip("#").upper(),
    },
    "fonts": {
        "major": tokens["font"]["heading"],
        "minor": tokens["font"]["body"],
    },
}
rows = sm.propose_mapping(tokens, identity_theme)
check("returns list",                   isinstance(rows, list))
check("at least 10 rows",               len(rows) >= 10, detail=f"got {len(rows)}")

color_rows = [r for r in rows if r["kind"] == "color"]
font_rows = [r for r in rows if r["kind"] == "font"]
check("font rows == 3 (heading/body/metadata)", len(font_rows) == 3,
      detail=f"got {len(font_rows)}")

# Identity case: tokens with a slot in identity_theme should be 'exact'.
# Tokens like 'paper' and 'ink-on-dark-muted' have no exact host slot
# (CS has 10 color tokens but only 7 unique slots in our identity_theme),
# so they fall back to the closest. We require >=7 exact.
exact_count = sum(1 for r in color_rows if r["confidence"] == "exact")
check("identity: >=7 color rows 'exact'", exact_count >= 7,
      detail=f"{exact_count}/{len(color_rows)} exact")
# All canonical-role tokens should be exact in the identity case.
for canon in ("ink", "ink-muted", "bg", "accent", "accent-dark", "warm", "rule"):
    row = next((r for r in color_rows if r["token"] == canon), None)
    if row:
        check(f"identity: {canon} 'exact'",
              row["confidence"] == "exact",
              detail=f"got {row['confidence']} delta_e={row.get('delta_e')}")

# Semantic role mapping: ink -> tx1, accent -> accent1, etc.
by_token = {r["token"]: r for r in rows}
check("ink -> tx1",                     by_token["ink"]["best_match"] == "tx1")
check("accent -> accent1",              by_token["accent"]["best_match"] == "accent1")
check("ink-muted -> tx2",               by_token["ink-muted"]["best_match"] == "tx2")
check("bg -> bg1",                      by_token["bg"]["best_match"] == "bg1")
check("warm -> accent3",                by_token["warm"]["best_match"] == "accent3")

# Font rows
by_font_token = {r["token"]: r for r in font_rows}
check("heading -> +mj-lt",              by_font_token["heading"]["best_match"] == "+mj-lt")
check("body -> +mn-lt",                 by_font_token["body"]["best_match"] == "+mn-lt")
check("metadata -> +mn-lt",             by_font_token["metadata"]["best_match"] == "+mn-lt")
# style-bold heading is Inter (sans) and identity major is Inter -> kind-match
check("heading kind-match",             by_font_token["heading"]["confidence"] == "kind-match")


# Different-palette case
print("\nTask 10.4 — propose_mapping (synthetic ClientCo theme):")
clientco = {
    "colors": {
        "bg1":      "FFFFFF",   # white -> bg
        "tx1":      "0A0A0A",   # near-black -> ink
        "bg2":      "F8F8F8",   # near-white -> accent-tint
        "tx2":      "555555",   # mid -> ink-muted
        "accent1":  "C8102E",   # brand red -> accent (close enough)
        "accent2":  "4D0010",   # dark red -> accent-dark
        "accent3":  "FFCD00",   # gold -> warm
        "accent4":  "B0B0B0",   # grey -> rule
        "accent5":  "F8F8F8",
        "accent6":  "888888",
        "hlink":    "C8102E",
        "folHlink": "4D0010",
    },
    "fonts": {"major": "Helvetica Neue", "minor": "Helvetica Neue"},
}
client_rows = sm.propose_mapping(tokens, clientco)
client_by = {r["token"]: r for r in client_rows}

check("ink -> tx1 (clientco)",          client_by["ink"]["best_match"] == "tx1")
check("ink-muted -> tx2 (clientco)",    client_by["ink-muted"]["best_match"] == "tx2")
check("bg -> bg1 (clientco)",           client_by["bg"]["best_match"] == "bg1")
# accent: style-bold accent #0B1A2E (deep navy) vs clientco accent1 #C8102E (red).
# All the navy tokens should match a slot. Confidence is presumably 'no-match' or
# 'approximate'; just ensure the mapping is produced.
check("accent has best_match (clientco)",
      client_by["accent"]["best_match"] is not None)
# rule (#d4d4d4 light grey) maps to whichever slot is closest by ΔE.
# In clientco that's bg2 (#F8F8F8) since it's the closest light-grey-ish slot.
# We accept any reasonable light/grey slot.
check("rule has a best_match (clientco)",
      client_by["rule"]["best_match"] in
      ("accent4", "accent6", "tx2", "bg2", "bg1", "accent5"))

# Font kind-match: style-bold heading is Inter (sans), clientco major is Helvetica Neue (sans).
check("heading kind-match in clientco",
      client_by["heading"]["confidence"] == "kind-match")


# Confidence bucketing edge cases
print("\nTask 10.5 — confidence buckets:")
check("delta_e 0 -> exact",             sm._bucket_confidence(0.0) == "exact")
check("delta_e 1.99 -> exact",          sm._bucket_confidence(1.99) == "exact")
check("delta_e 2.0 -> close",           sm._bucket_confidence(2.0) == "close")
check("delta_e 7.99 -> close",          sm._bucket_confidence(7.99) == "close")
check("delta_e 8.0 -> approximate",     sm._bucket_confidence(8.0) == "approximate")
check("delta_e 19.99 -> approximate",   sm._bucket_confidence(19.99) == "approximate")
check("delta_e 20 -> no-match",         sm._bucket_confidence(20.0) == "no-match")


# =========================================================================
# Task 10.6 — format_proposal_table
# =========================================================================
print("\nTask 10.6 — format_proposal_table:")
table = sm.format_proposal_table(rows)
check("table is string",                isinstance(table, str))
check("table has Mapping proposal:",    "Mapping proposal:" in table)
check("table mentions accept/edit/cancel",
      "accept" in table and "edit" in table and "cancel" in table)
check("table mentions ink",             "ink " in table or "ink\n" in table)
check("table mentions tx1",             "tx1" in table)
check("table multiline",                table.count("\n") > 5)

# Empty rows
empty_table = sm.format_proposal_table([])
check("empty table message",            "no rows" in empty_table)


# =========================================================================
# Task 10.7 — prompt_for_confirmation
# =========================================================================
print("\nTask 10.7 — prompt_for_confirmation:")

def _make_input_fn(responses):
    """Return an input_fn that yields responses then raises EOFError."""
    it = iter(responses)
    def f(_=None):
        try:
            return next(it)
        except StopIteration:
            raise EOFError
    return f


def _silent(*args, **kwargs):  # noqa: ANN001
    return None


# accept path
decision, _rows = sm.prompt_for_confirmation(
    rows, input_fn=_make_input_fn(["accept"]), output_fn=_silent
)
check("accept -> 'accept'",             decision == "accept")

# cancel path
decision, _rows = sm.prompt_for_confirmation(
    rows, input_fn=_make_input_fn(["cancel"]), output_fn=_silent
)
check("cancel -> 'cancel'",             decision == "cancel")

# yes/no shortcuts
decision, _ = sm.prompt_for_confirmation(
    rows, input_fn=_make_input_fn(["y"]), output_fn=_silent
)
check("'y' -> accept",                  decision == "accept")
decision, _ = sm.prompt_for_confirmation(
    rows, input_fn=_make_input_fn(["n"]), output_fn=_silent
)
check("'n' -> cancel",                  decision == "cancel")

# Unknown then accept
decision, _ = sm.prompt_for_confirmation(
    rows, input_fn=_make_input_fn(["wat", "accept"]), output_fn=_silent
)
check("unrecognized then accept",       decision == "accept")

# EOFError -> cancel
decision, _ = sm.prompt_for_confirmation(
    rows, input_fn=_make_input_fn([]), output_fn=_silent
)
check("EOFError -> cancel",             decision == "cancel")

# Edit then accept: override row 0's best_match to a new value
edit_rows = [dict(r) for r in rows]
decision, edited = sm.prompt_for_confirmation(
    edit_rows,
    input_fn=_make_input_fn(["edit", "0 NEWSLOT", "done", "accept"]),
    output_fn=_silent,
)
check("edit -> accept",                 decision == "accept")
check("edited row 0 changed",           edited[0]["best_match"] == "NEWSLOT")
check("edited row 0 confidence",        edited[0]["confidence"] == "user-override")


# =========================================================================
# Task 10.8 — save_mapping / load_mapping
# =========================================================================
print("\nTask 10.8 — save_mapping/load_mapping:")
out = WORKDIR / "style-mapping.json"
sm.save_mapping(rows, out)
check("file written",                   out.exists())
loaded = sm.load_mapping(out)
check("loaded list",                    isinstance(loaded, list))
check("round-trip same length",         len(loaded) == len(rows))
check("round-trip ink row",
      loaded[0]["token"] == rows[0]["token"]
      and loaded[0]["best_match"] == rows[0]["best_match"])

# Nested directory created
nested = WORKDIR / "a" / "b" / "c" / "mapping.json"
sm.save_mapping(rows, nested)
check("nested dirs auto-created",       nested.exists())


# =========================================================================
# propose_for_master integration
# =========================================================================
print("\npropose_for_master integration:")
clean = WORKDIR / "byo-clean.pptx"
mb.build_master(LIB_PATH, clean)
audit_report, master_rows = sm.propose_for_master(LIB_PATH, clean)
check("audit passed",                   audit_report["passed"] is True)
check("rows produced",                  len(master_rows) > 0)
# A clean CS master ought to map every color token at delta_e ~ 0 (or close).
# Guard: ink should map to dk1 (theme uses dk*/lt* element names; the master's
# clrMap routes dk1→tx1 at runtime, but the slot itself is dk1).
master_by = {r["token"]: r for r in master_rows}
check("master ink -> dk1",              master_by["ink"]["best_match"] == "dk1")
check("master accent -> accent1",       master_by["accent"]["best_match"] == "accent1")


# =========================================================================
# Task 10.9 — CLI
# =========================================================================
print("\nTask 10.9 — CLI:")
import subprocess

CLI = REPO_ROOT / ".claude" / "skills" / "pptx_style_mapper.py"

# missing master -> exit 2
res = subprocess.run(
    ["python3", str(CLI), "--master", str(WORKDIR / "no.pptx"),
     "--library", "consulting-style-bold"],
    capture_output=True, text=True,
)
check("CLI missing master -> exit 2",   res.returncode == 2,
      detail=f"got {res.returncode}: {res.stderr.strip()}")

# bad library -> exit 2
res = subprocess.run(
    ["python3", str(CLI), "--master", str(clean),
     "--library", "no-such-library"],
    capture_output=True, text=True,
)
check("CLI bad library -> exit 2",      res.returncode == 2)

# Existing mapping (without --remap) -> short-circuit, exit 0
out_path = WORKDIR / "existing.json"
sm.save_mapping(rows, out_path)
res = subprocess.run(
    ["python3", str(CLI), "--master", str(clean),
     "--library", "consulting-style-bold", "--out", str(out_path)],
    capture_output=True, text=True,
)
check("CLI existing -> exit 0",         res.returncode == 0,
      detail=f"got {res.returncode}: {res.stderr.strip()}")

# accept via stdin -> writes new mapping
out_path2 = WORKDIR / "from-cli.json"
res = subprocess.run(
    ["python3", str(CLI), "--master", str(clean),
     "--library", "consulting-style-bold", "--out", str(out_path2)],
    input="accept\n", capture_output=True, text=True,
)
check("CLI accept -> exit 0",           res.returncode == 0,
      detail=f"got {res.returncode}: {res.stderr.strip()}")
check("CLI wrote mapping",              out_path2.exists())

# cancel via stdin -> exit 3
out_path3 = WORKDIR / "cancelled.json"
res = subprocess.run(
    ["python3", str(CLI), "--master", str(clean),
     "--library", "consulting-style-bold", "--out", str(out_path3)],
    input="cancel\n", capture_output=True, text=True,
)
check("CLI cancel -> exit 3",           res.returncode == 3,
      detail=f"got {res.returncode}: {res.stderr.strip()}")

# --remap forces re-prompt even when mapping exists
res = subprocess.run(
    ["python3", str(CLI), "--master", str(clean),
     "--library", "consulting-style-bold", "--out", str(out_path), "--remap"],
    input="accept\n", capture_output=True, text=True,
)
check("CLI --remap accept -> exit 0",   res.returncode == 0,
      detail=f"got {res.returncode}: {res.stderr.strip()}")


# =========================================================================
# Cleanup
# =========================================================================
shutil.rmtree(WORKDIR, ignore_errors=True)


print(f"\n{PASS} passed, {FAIL} failed")
for f in FAILURES:
    print(f"  - {f}")
sys.exit(1 if FAIL else 0)
