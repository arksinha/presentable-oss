"""Phase 11 — BYO end-to-end smoke test.

Builds a synthetic `byo-clientco.pptx` master with a different palette than
consulting-style-bold, audits it, style-maps it, injects all 13 layouts using
the BYO resolver, populates the sample content, and verifies the resulting
deck has all 13 slides and references the host theme's scheme colors.

Run: python3 .claude/skills/test_pptx_byo_e2e.py
Exits 0 on all-pass, 1 on any failure.
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pptx_byo_audit as ba  # noqa: E402
import pptx_injector as inj  # noqa: E402
import pptx_master_builder as mb  # noqa: E402
import pptx_populator as pop  # noqa: E402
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
WORKDIR = Path(tempfile.mkdtemp(prefix="byo_e2e_"))


# =========================================================================
# Task 11.1 — Synthesize byo-clientco.pptx with a *different* palette
# =========================================================================
print("Task 11.1 — synthesize byo-clientco master:")

# Make a synthetic library directory with a ClientCo manifest. Reuses CS
# library files (templates/css/etc) but mutates the manifest's tokens.
clientco_dir = WORKDIR / "clientco-lib"
shutil.copytree(LIB_PATH, clientco_dir)
clientco_manifest_path = clientco_dir / "manifest.json"
clientco_manifest = json.loads(clientco_manifest_path.read_text())

# ClientCo: red brand. Keep token names/structure same as CS.
clientco_manifest["tokens"]["color"] = {
    "ink":           "#0A0A0A",
    "ink-muted":     "#555555",
    "rule":          "#B0B0B0",
    "bg":            "#FFFFFF",
    "accent":        "#C8102E",  # brand red
    "warm":          "#FFCD00",  # gold
    "accent-tint":   "#FAEEEE",  # rosé
    "accent-dark":   "#4D0010",  # deep red
    "paper":         "#F8F8F8",
    "ink-on-dark-muted": "#A0A0A0",
}
# theme_mapping unchanged — the slot semantics are stable.
clientco_manifest_path.write_text(json.dumps(clientco_manifest, indent=2))

byo_clientco = WORKDIR / "byo-clientco.pptx"
mb.build_master(clientco_dir, byo_clientco)
check("byo-clientco.pptx built",          byo_clientco.exists())

# Verify the master has the ClientCo red, not CS deep blue.
import zipfile
with zipfile.ZipFile(str(byo_clientco)) as zf:
    theme_blob = b""
    for name in zf.namelist():
        if name.startswith("ppt/theme/") and name.endswith(".xml"):
            theme_blob = zf.read(name)
            break

check("ClientCo theme has C8102E (red)",  b"C8102E" in theme_blob.upper())
check("ClientCo theme lacks 0B1A2E (style-bold blue)", b"0B1A2E" not in theme_blob.upper())


# =========================================================================
# Task 11.2 — Audit byo-clientco.pptx
# =========================================================================
print("\nTask 11.2 — audit byo-clientco against CS:")
audit = ba.audit_master(byo_clientco, LIB_PATH)
check("audit passes",                     audit["passed"] is True,
      detail=f"errors={audit['errors']}")
check("audit reports 12 host colors",     len(audit["host_theme"]["colors"]) == 12)
# Host theme should contain the brand red on accent1
check("host_theme accent1 is brand red",
      audit["host_theme"]["colors"]["accent1"] == "C8102E")


# =========================================================================
# Task 11.3 — Style-map ClientCo against CS, save mapping
# =========================================================================
print("\nTask 11.3 — style-map ClientCo against CS:")
audit_again, rows = sm.propose_for_master(LIB_PATH, byo_clientco)
check("propose_for_master passed",         audit_again["passed"])
check("rows produced",                     len(rows) > 0)

mapping_path = WORKDIR / "style-mapping.json"
sm.save_mapping(rows, mapping_path)
check("mapping saved",                     mapping_path.exists())

loaded = sm.load_mapping(mapping_path)
check("mapping round-trip same length",    len(loaded) == len(rows))
# style-bold `accent` (#0B1A2E deep navy) has no near-color in the ClientCo
# theme (which is red+gold). Lab puts deep-navy closer to near-black tx1
# than to any red accent. We just check a best_match was produced; the
# user is expected to override this in the edit loop in real-world flows.
mapping_by = {r["token"]: r for r in loaded}
check("accent token has a best_match",
      mapping_by["accent"]["best_match"] is not None,
      detail=f"got {mapping_by['accent']['best_match']}")
check("ink token maps to dk1/tx1",
      mapping_by["ink"]["best_match"] in ("dk1", "tx1"))
check("warm token has a best_match",
      mapping_by["warm"]["best_match"] is not None)


# =========================================================================
# Task 11.4 — Inject all 12 layouts via BYO resolver
# =========================================================================
print("\nTask 11.4 — inject all 12 layouts with BYO resolver:")
byo_resolver = inj._resolve_token_byo_mode(
    json.loads((LIB_PATH / "manifest.json").read_text()),
    loaded,
)

# Inject every spec
specs_dir = LIB_PATH / "pptx-specs"
slide_types = sorted(
    p.name[:-5] for p in specs_dir.glob("*.json")
    if not p.name.endswith(".overrides.json")
)
check("13 slide types in specs",           len(slide_types) == 13,
      detail=f"got {len(slide_types)}: {slide_types}")

for st in slide_types:
    spec = inj._load_spec("consulting-style-bold", st)
    inj.inject_layout(byo_clientco, spec, "consulting-style-bold",
                      resolver=byo_resolver)

from pptx import Presentation
prs = Presentation(str(byo_clientco))
master = prs.slide_masters[0]
layouts = master.slide_layouts
# 1 (Blank) + 13 (injected) = 14
check("master has 14 layouts (Blank + 13 injected)",
      len(layouts) == 14, detail=f"got {len(layouts)}: {[l.name for l in layouts]}")

# Each injected layout has the pres:layout annotation
import pptx_oxml as ox
annotated_count = sum(
    1 for l in layouts
    if ox.parse_layout_annotation(l.element) is not None
)
check("13 layouts annotated",              annotated_count == 13,
      detail=f"got {annotated_count}")


# =========================================================================
# Theme integrity: layouts must reference scheme not literals (mostly)
# =========================================================================
print("\nLayouts use scheme references (not literal style-bold hexes):")
import re
all_layouts_blob = b""
for l in layouts:
    if ox.parse_layout_annotation(l.element) is not None:
        from lxml import etree
        all_layouts_blob += etree.tostring(l.element)

# style-bold blue literal must NOT appear in injected layouts (we mapped to a slot).
check("layouts lack style-bold blue (0B1A2E)",
      b"0B1A2E" not in all_layouts_blob.upper(),
      detail="found style-bold literal blue in BYO-injected layouts")
# Scheme refs to accent slots SHOULD appear
scheme_refs = re.findall(rb'<a:schemeClr val="([a-zA-Z0-9]+)"', all_layouts_blob)
unique_schemes = set(scheme_refs)
check("layouts reference scheme slots",     len(unique_schemes) > 0,
      detail=f"schemes: {unique_schemes}")
# accent1 should be referenced (accent token mapped to it)
check("layouts reference accent1",          b"accent1" in unique_schemes)
check("layouts reference tx1 (ink slot)",   b"tx1" in unique_schemes)


# =========================================================================
# Task 11.5 — Populate sample content
# =========================================================================
print("\nTask 11.5 — populate samples/content.json against BYO master:")
content = json.loads(
    (LIB_PATH / "samples" / "content.json").read_text(encoding="utf-8")
)
check("content has 13 pages",              len(content["pages"]) == 13)

deck_path = WORKDIR / "deck.pptx"
report = pop.populate_deck(byo_clientco, content, "consulting-style-bold", deck_path)
check("populator returned dict",           isinstance(report, dict))
check("deck.pptx written",                 deck_path.exists())

# Re-open and verify
deck = Presentation(str(deck_path))
check("deck has 13 slides",                len(deck.slides) == 13,
      detail=f"got {len(deck.slides)}")
# Each slide references a layout that's in the master
for i, slide in enumerate(deck.slides):
    layout_name = slide.slide_layout.name
    check(f"slide {i+1} layout '{layout_name}' is in master",
          any(l.name == layout_name for l in master.slide_layouts))


# =========================================================================
# Theme color flow-through: deck slides should reference host theme
# =========================================================================
print("\nDeck slides flow host theme colors via scheme refs:")
# Re-read the deck's theme to confirm it's still ClientCo's, not CS's.
with zipfile.ZipFile(str(deck_path)) as zf:
    deck_theme = b""
    for name in zf.namelist():
        if name.startswith("ppt/theme/") and name.endswith(".xml"):
            deck_theme = zf.read(name)
            break

check("deck theme has ClientCo red (C8102E)",
      b"C8102E" in deck_theme.upper())
check("deck theme lacks style-bold blue (0B1A2E)",
      b"0B1A2E" not in deck_theme.upper())

# Deck slide blobs reference scheme colors (they'll resolve through the host theme)
slide_blobs = b""
with zipfile.ZipFile(str(deck_path)) as zf:
    for name in zf.namelist():
        if name.startswith("ppt/slides/") and name.endswith(".xml"):
            slide_blobs += zf.read(name)
slide_schemes = set(re.findall(rb'<a:schemeClr val="([a-zA-Z0-9]+)"', slide_blobs))
check("deck slides reference scheme refs (host theme flow-through)",
      len(slide_schemes) > 0, detail=f"schemes: {slide_schemes}")

# Sanity: no style-bold literal blue anywhere in the slide bodies
check("deck slides lack style-bold literal blue",
      b"0B1A2E" not in slide_blobs.upper(),
      detail="found style-bold literal blue in deck slides — BYO mapping leaked")


# =========================================================================
# Cleanup
# =========================================================================
shutil.rmtree(WORKDIR, ignore_errors=True)


print(f"\n{PASS} passed, {FAIL} failed")
for f in FAILURES:
    print(f"  - {f}")
sys.exit(1 if FAIL else 0)
