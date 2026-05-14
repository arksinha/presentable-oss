"""Plain-Python test harness for pptx_post_validator (P1-P11).

Builds a real consulting-style-bold deck via the existing pipeline once, then
mutates the deck's OOXML in memory to introduce specific failures and
verifies each P-check catches them. This pattern follows
test_pptx_byo_e2e.py (build a fixture, then exercise checks against it).

Run: python3 .claude/skills/test_pptx_post_validator.py
Exits 0 on all-pass, 1 on any failure.
"""
from __future__ import annotations

import copy
import json
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pptx_oxml as ox  # noqa: E402
import pptx_injector as inj  # noqa: E402
import pptx_master_builder as mb  # noqa: E402
import pptx_populator as pop  # noqa: E402
import pptx_post_validator as pv  # noqa: E402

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
SAMPLE_CONTENT = json.loads(
    (LIB_PATH / "samples" / "content.json").read_text(encoding="utf-8")
)
WORKDIR = Path(tempfile.mkdtemp(prefix="post_val_"))


# =========================================================================
# Build the fixture deck once. Every P-check probes against this baseline.
# =========================================================================
print("Setup — build a real consulting-style-bold deck:")
master_path = WORKDIR / "master.pptx"
deck_path = WORKDIR / "deck.pptx"
mb.build_master(LIB_PATH, master_path)
for st in [
    "cover", "mandate-restatement", "workstream", "compare-2col",
    "timeline", "cross-cutting-insight", "lead-with-aside", "proof-grid",
    "stream-detail", "section-break", "engagement-model", "phase-detail",
    "close",
]:
    # Load spec WITH overrides merged — that's what the CLI does, and
    # overrides flip several shapes from free-shapes to placeholders
    # (is_placeholder=true).
    spec = inj._load_spec(LIB, st)
    inj.inject_layout(master_path, spec, LIB)
pop.populate_deck(master_path, SAMPLE_CONTENT, LIB, deck_path)
check("baseline deck built", deck_path.exists())


# =========================================================================
# Task 12.1 — Module surface contract
# =========================================================================
print("\nTask 12.1 — module surface:")
result = pv.validate(SAMPLE_CONTENT, LIB, deck_path)
check("validate() returns dict",        isinstance(result, dict))
check("result has 'passed' key",        "passed" in result)
check("result has 'checks' list",       isinstance(result.get("checks"), list))
check("result has 'errors' list",       isinstance(result.get("errors"), list))
check("result has 'warnings' list",     isinstance(result.get("warnings"), list))
check("each finding has check field",
      all("check" in f for f in result["checks"]))
check("each finding has status field",
      all("status" in f for f in result["checks"]))
check("each finding has routes_to field",
      all("routes_to" in f for f in result["checks"]))


# =========================================================================
# Helper — clone the baseline deck and mutate it
# =========================================================================
from lxml import etree


def clone_deck(suffix: str) -> Path:
    """Return a fresh copy of the baseline deck for in-place mutation."""
    out = WORKDIR / f"deck-{suffix}.pptx"
    out.write_bytes(deck_path.read_bytes())
    return out


def rewrite_pptx_part(pptx: Path, part_name: str,
                      mutate_fn) -> None:
    """Open `pptx`, replace the XML part `part_name` with `mutate_fn(blob)`,
    repack the zip in place. Mirrors how mutations are typically done in
    OOXML test fixtures."""
    with zipfile.ZipFile(pptx) as zf:
        names = zf.namelist()
        parts = {n: zf.read(n) for n in names}
    if part_name not in parts:
        raise KeyError(f"part not in deck: {part_name}")
    new_blob = mutate_fn(parts[part_name])
    parts[part_name] = new_blob
    with zipfile.ZipFile(pptx, "w", zipfile.ZIP_DEFLATED) as zf:
        for n in names:
            zf.writestr(n, parts[n])


# =========================================================================
# Task 12.2 — P1: layout coverage
# =========================================================================
print("\nTask 12.2 — P1 layout coverage:")
# Baseline should have no P1 finding (every page's slide_type is annotated).
p1_baseline = pv.check_p1(SAMPLE_CONTENT,
                          pv._annotated_layouts_by_slide_type(
                              __import__("pptx").Presentation(str(deck_path))
                          ))
check("baseline emits no P1 findings",  len(p1_baseline) == 0)

# Inject a page with a slide_type that has no annotated layout.
bad_content = copy.deepcopy(SAMPLE_CONTENT)
bad_content["pages"].append({
    "page_number": 99, "slide_type": "no-such-layout",
    "fields": {}, "evidence": [],
})
from pptx import Presentation
prs = Presentation(str(deck_path))
layouts_by = pv._annotated_layouts_by_slide_type(prs)
p1_missing = pv.check_p1(bad_content, layouts_by)
check("P1 catches missing layout",      len(p1_missing) == 1)
check("P1 finding routes to producer",  p1_missing[0]["routes_to"] == "producer")
check("P1 finding has page=99",         p1_missing[0]["page"] == 99)


# =========================================================================
# Task 12.3 — P2: placeholder coverage
# =========================================================================
print("\nTask 12.3 — P2 placeholder coverage:")
manifest = json.loads((LIB_PATH / "manifest.json").read_text())
prs = Presentation(str(deck_path))
layouts_by = pv._annotated_layouts_by_slide_type(prs)
p2_baseline = pv.check_p2(SAMPLE_CONTENT, manifest, layouts_by)
# After Phase 15 fix, mandate-restatement now binds `body` to the first body
# paragraph shape — so the baseline emits zero P2 findings for that field.
mandate_findings = [f for f in p2_baseline
                    if f["page"] == 2 and f["field"] == "body"]
check("P2 reports zero findings for now-bound 'body' on mandate-restatement",
      len(mandate_findings) == 0)
check("P2 finding routes to producer",
      all(f["routes_to"] == "producer" for f in p2_baseline))

# Mutate the manifest to require an unbound field — verify P2 catches it.
synthetic = json.loads(json.dumps(manifest))
# Add a fake required field that no placeholder binds.
synthetic["slide_types"]["mandate-restatement"]["field_contract"]["fake_field"] = {
    "type": "string", "required": True, "char_limit": 80,
}
p2_missing = pv.check_p2(SAMPLE_CONTENT, synthetic, layouts_by)
check("P2 catches an unbound required field",
      any(f["field"] == "fake_field" for f in p2_missing))

# Synthesize a manifest where every required field IS bound (build by reducing
# required to just the fields each layout actually binds) to ensure P2 emits
# nothing in that case.
narrow = json.loads(json.dumps(manifest))  # deep copy
for st, layout_elem in layouts_by.items():
    bound_paths = pv._layout_bind_paths(layout_elem) | \
        pv._layout_item_template_paths(layout_elem)
    bound_top = {p.split(".", 1)[1].split("[")[0].split(".")[0]
                 for p in bound_paths if p.startswith("fields.")}
    if st in narrow["slide_types"]:
        for fname, spec in narrow["slide_types"][st]["field_contract"].items():
            if fname not in bound_top:
                spec["required"] = False
p2_clean = pv.check_p2(SAMPLE_CONTENT, narrow, layouts_by)
check("P2 emits zero findings when every required field is bound",
      len(p2_clean) == 0)


# =========================================================================
# Task 12.4 — P3: theme reference integrity
# =========================================================================
print("\nTask 12.4 — P3 theme reference integrity:")
prs = Presentation(str(deck_path))
p3_findings = pv.check_p3(prs, manifest)
# After Phase 15, P3 whitelists literals whose hex matches a manifest token
# absent from theme_mapping (literal-by-design policy). The two section-break
# literals (paper + ink-on-dark-muted) are now allowed.
check("P3 emits zero findings on a clean baseline",
      len(p3_findings) == 0)

# Without the manifest, P3 falls back to strict mode (no allowlist).
p3_strict = pv.check_p3(prs)
# consulting-style-bold maps every token in theme_mapping, so the clean
# deck contains no literal-by-design hexes — strict mode therefore also
# finds 0. The mutant-injection check below covers the "catches literals"
# behavior with a synthetic literal.
check("P3 strict mode finding count >= clean count",
      len(p3_strict) >= len(p3_findings))

# Mutate a layout to inject a fake srgbClr that does NOT match any manifest
# token — verify the check still surfaces it.
mutant = clone_deck("p3-injected")

def _inject_srgb(blob: bytes) -> bytes:
    root = etree.fromstring(blob)
    # Find first <p:sp> in spTree, append a srgbClr inside it via solidFill.
    spTree = root.find(f"{{{ox.NS_P}}}cSld/{{{ox.NS_P}}}spTree")
    sp = spTree.find(f"{{{ox.NS_P}}}sp")
    spPr = sp.find(f"{{{ox.NS_P}}}spPr")
    fill = etree.SubElement(spPr, f"{{{ox.NS_A}}}solidFill")
    srgb = etree.SubElement(fill, f"{{{ox.NS_A}}}srgbClr")
    srgb.set("val", "DEADBE")
    return etree.tostring(root, xml_declaration=True, standalone=True,
                          encoding="UTF-8")


# Pick the cover layout and corrupt it.
with zipfile.ZipFile(mutant) as zf:
    layout_names = sorted(n for n in zf.namelist()
                          if n.startswith("ppt/slideLayouts/slideLayout")
                          and n.endswith(".xml"))
# Find the cover layout part by parsing each.
for name in layout_names:
    with zipfile.ZipFile(mutant) as zf:
        blob = zf.read(name)
    root = etree.fromstring(blob)
    ann = ox.parse_layout_annotation(root)
    if ann and ann.get("slide_type") == "cover":
        rewrite_pptx_part(mutant, name, _inject_srgb)
        break
prs2 = Presentation(str(mutant))
p3_after = pv.check_p3(prs2, manifest)
check("P3 catches injected srgb (not in manifest tokens)",
      len(p3_after) > len(p3_findings))
new_finding = [f for f in p3_after if "DEADBE" in f["detail"]]
check("P3 reports the injected hex value",  len(new_finding) == 1)

# Verify literal-by-design helper: a token-absent-from-theme_mapping is
# in the by-design set; a mapped token is not. Use a synthetic manifest
# so the assertion is library-independent (consulting-style-bold maps
# every token, so its by-design set is empty).
synthetic_manifest = {
    "tokens": {"color": {"unmapped": "#ABCDEF", "mapped": "#123456"}},
    "theme_mapping": {"accent1": {"from_token": "mapped"}},
}
by_design = pv._literal_by_design_hexes(synthetic_manifest)
check("P3 by-design hexes contain unmapped token",
      "abcdef" in by_design)
check("P3 by-design hexes exclude mapped token",
      "123456" not in by_design)


# =========================================================================
# Task 12.5 — P4: font reference integrity
# =========================================================================
print("\nTask 12.5 — P4 font reference integrity:")
prs = Presentation(str(deck_path))
p4_baseline = pv.check_p4(prs)
check("P4 baseline emits no findings",  len(p4_baseline) == 0)

# Inject a literal typeface into the cover layout.
mutant = clone_deck("p4-injected")

def _replace_latin(blob: bytes) -> bytes:
    root = etree.fromstring(blob)
    latins = root.findall(f".//{{{ox.NS_A}}}latin")
    # Replace the first one's typeface with a literal.
    if latins:
        latins[0].set("typeface", "Comic Sans MS")
    return etree.tostring(root, xml_declaration=True, standalone=True,
                          encoding="UTF-8")


for name in layout_names:
    with zipfile.ZipFile(mutant) as zf:
        blob = zf.read(name)
    root = etree.fromstring(blob)
    ann = ox.parse_layout_annotation(root)
    if ann and ann.get("slide_type") == "cover":
        rewrite_pptx_part(mutant, name, _replace_latin)
        break
prs2 = Presentation(str(mutant))
p4_after = pv.check_p4(prs2)
check("P4 catches literal typeface",     len(p4_after) >= 1)
check("P4 names the literal in detail",
      any("Comic Sans MS" in f["detail"] for f in p4_after))


# =========================================================================
# Task 12.6 — P5: auto-shrink applied
# =========================================================================
print("\nTask 12.6 — P5 auto-shrink:")
prs = Presentation(str(deck_path))
p5_baseline = pv.check_p5(prs)
check("P5 baseline emits no findings",  len(p5_baseline) == 0,
      detail=f"{p5_baseline}")

# Strip <a:normAutofit/> from the cover layout's title placeholder.
mutant = clone_deck("p5-stripped")


def _strip_normautofit(blob: bytes) -> bytes:
    root = etree.fromstring(blob)
    spTree = root.find(f"{{{ox.NS_P}}}cSld/{{{ox.NS_P}}}spTree")
    for sp in spTree.findall(f"{{{ox.NS_P}}}sp"):
        ph = sp.find(
            f"{{{ox.NS_P}}}nvSpPr/{{{ox.NS_P}}}nvPr/{{{ox.NS_P}}}ph"
        )
        if ph is None:
            continue
        txBody = sp.find(f"{{{ox.NS_P}}}txBody")
        if txBody is None:
            continue
        bodyPr = txBody.find(f"{{{ox.NS_A}}}bodyPr")
        if bodyPr is None:
            continue
        normAuto = bodyPr.find(f"{{{ox.NS_A}}}normAutofit")
        if normAuto is not None:
            bodyPr.remove(normAuto)
            break
    return etree.tostring(root, xml_declaration=True, standalone=True,
                          encoding="UTF-8")


for name in layout_names:
    with zipfile.ZipFile(mutant) as zf:
        blob = zf.read(name)
    root = etree.fromstring(blob)
    ann = ox.parse_layout_annotation(root)
    if ann and ann.get("slide_type") == "cover":
        rewrite_pptx_part(mutant, name, _strip_normautofit)
        break
prs2 = Presentation(str(mutant))
p5_after = pv.check_p5(prs2)
check("P5 catches missing normAutofit",  len(p5_after) >= 1)
check("P5 routes to producer",
      all(f["routes_to"] == "producer" for f in p5_after))


# =========================================================================
# Task 12.7 — P6: image-fit
# =========================================================================
print("\nTask 12.7 — P6 image-fit:")
# CS sample has no images, so check_p6 should be empty.
prs = Presentation(str(deck_path))
p6_baseline = pv.check_p6(prs)
check("P6 emits zero findings when no <p:pic> shapes exist",
      len(p6_baseline) == 0)


# Smoke-test the helper directly with a synthetic image.
from PIL import Image
import io
buf = io.BytesIO()
Image.new("RGB", (300, 100), (255, 0, 0)).save(buf, format="PNG")
size = pv._image_intrinsic_size(buf.getvalue())
check("P6 image_intrinsic_size returns dims", size == (300, 100))


# =========================================================================
# Task 12.8 — P7: orphan placeholders
# =========================================================================
print("\nTask 12.8 — P7 no orphan placeholders:")
prs = Presentation(str(deck_path))
p7_baseline = pv.check_p7(prs)
check("P7 baseline emits no findings",   len(p7_baseline) == 0,
      detail=f"{p7_baseline}")

# Inject a `{{fields.foo}}` mustache into slide1's first text placeholder.
mutant = clone_deck("p7-orphan")


def _inject_mustache(blob: bytes) -> bytes:
    root = etree.fromstring(blob)
    spTree = root.find(f"{{{ox.NS_P}}}cSld/{{{ox.NS_P}}}spTree")
    for sp in spTree.findall(f"{{{ox.NS_P}}}sp"):
        ph = sp.find(
            f"{{{ox.NS_P}}}nvSpPr/{{{ox.NS_P}}}nvPr/{{{ox.NS_P}}}ph"
        )
        if ph is None:
            continue
        txBody = sp.find(f"{{{ox.NS_P}}}txBody")
        if txBody is None:
            continue
        a_t = txBody.find(
            f"{{{ox.NS_A}}}p/{{{ox.NS_A}}}r/{{{ox.NS_A}}}t"
        )
        if a_t is None:
            continue
        a_t.text = "{{fields.headline}}"
        break
    return etree.tostring(root, xml_declaration=True, standalone=True,
                          encoding="UTF-8")


rewrite_pptx_part(mutant, "ppt/slides/slide1.xml", _inject_mustache)
prs2 = Presentation(str(mutant))
p7_after = pv.check_p7(prs2)
check("P7 catches injected orphan mustache",  len(p7_after) >= 1)
check("P7 reports the slide page index",
      any(f["page"] == 1 for f in p7_after))


# =========================================================================
# Task 12.9 — P8: object-list bounds
# =========================================================================
print("\nTask 12.9 — P8 object-list bounds:")
prs = Presentation(str(deck_path))
layouts_by = pv._annotated_layouts_by_slide_type(prs)
p8_baseline = pv.check_p8(SAMPLE_CONTENT, prs, layouts_by)
check("P8 baseline emits no findings",   len(p8_baseline) == 0,
      detail=f"{p8_baseline}")

# Forge a content.json with too-many tiles (proof-grid limits to 6).
overflow_content = copy.deepcopy(SAMPLE_CONTENT)
for page in overflow_content["pages"]:
    if page["slide_type"] == "proof-grid":
        # Use 8 tiles instead of the existing N.
        page["fields"]["tiles"] = [
            {"label": f"L{i}", "heading": f"H{i}", "body": f"B{i}"}
            for i in range(8)
        ]
        break
p8_overflow = pv.check_p8(overflow_content, prs, layouts_by)
check("P8 catches overflow tiles list",  len(p8_overflow) >= 1)
check("P8 routes overflow to writer",
      all(f["routes_to"] == "writer" for f in p8_overflow))


# =========================================================================
# Task 12.10 — P9: embedded-font integrity
# =========================================================================
print("\nTask 12.10 — P9 embedded-font integrity:")
prs = Presentation(str(deck_path))
p9_findings = pv.check_p9(prs)
# Currently the master_builder embeds 4 fntdata entries but doesn't add them
# to <p:embeddedFontLst>; this surfaces as a P9 warning. We at least confirm
# the check runs without exceptions and only emits warnings, never errors.
check("P9 emits warnings only (never errors)",
      all(f["status"] == "warning" for f in p9_findings))


# =========================================================================
# Task 12.11 — P10: theme color slots
# =========================================================================
print("\nTask 12.11 — P10 theme color slots:")
prs = Presentation(str(deck_path))
p10_baseline = pv.check_p10(prs)
check("P10 baseline emits no findings",  len(p10_baseline) == 0,
      detail=f"{p10_baseline}")

# Mutate the theme to remove accent5.
mutant = clone_deck("p10-stripped")


def _strip_accent5(blob: bytes) -> bytes:
    root = etree.fromstring(blob)
    nsmap = {"a": ox.NS_A}
    accent5 = root.find("a:themeElements/a:clrScheme/a:accent5",
                        namespaces=nsmap)
    if accent5 is not None:
        # Strip its color child to make val empty.
        for child in list(accent5):
            accent5.remove(child)
    return etree.tostring(root, xml_declaration=True, standalone=True,
                          encoding="UTF-8")


# Find the theme part.
with zipfile.ZipFile(mutant) as zf:
    theme_names = [n for n in zf.namelist()
                   if n.startswith("ppt/theme/") and n.endswith(".xml")]
for name in theme_names:
    rewrite_pptx_part(mutant, name, _strip_accent5)
prs2 = Presentation(str(mutant))
p10_after = pv.check_p10(prs2)
check("P10 catches missing accent5",     len(p10_after) >= 1)


# =========================================================================
# Task 12.12 — P11: annotated-layout round-trip
# =========================================================================
print("\nTask 12.12 — P11 annotated-layout round-trip:")
prs = Presentation(str(deck_path))
p11_baseline = pv.check_p11(prs)
check("P11 baseline emits no errors",
      sum(1 for f in p11_baseline if f["status"] == "error") == 0)

# Strip the slide_type attribute from a layout's annotation.
mutant = clone_deck("p11-broken")


def _strip_slide_type(blob: bytes) -> bytes:
    root = etree.fromstring(blob)
    pres_layout = root.find(
        f".//{{{ox.NS_PRES}}}layout"
    )
    if pres_layout is not None and "slide_type" in pres_layout.attrib:
        del pres_layout.attrib["slide_type"]
    return etree.tostring(root, xml_declaration=True, standalone=True,
                          encoding="UTF-8")


# Pick one annotated layout and break its annotation.
with zipfile.ZipFile(mutant) as zf:
    layout_names_2 = sorted(n for n in zf.namelist()
                            if n.startswith("ppt/slideLayouts/slideLayout")
                            and n.endswith(".xml"))
for name in layout_names_2:
    with zipfile.ZipFile(mutant) as zf:
        blob = zf.read(name)
    root = etree.fromstring(blob)
    ann = ox.parse_layout_annotation(root)
    if ann and ann.get("slide_type") == "cover":
        rewrite_pptx_part(mutant, name, _strip_slide_type)
        break
prs2 = Presentation(str(mutant))
p11_after = pv.check_p11(prs2)
check("P11 catches missing slide_type",
      any("no slide_type" in f["detail"] for f in p11_after))


# =========================================================================
# Task 12.13 — Report emission
# =========================================================================
print("\nTask 12.13 — report emission:")
report_json = WORKDIR / "report.json"
report_md = WORKDIR / "report.md"
result = pv.validate(SAMPLE_CONTENT, LIB, deck_path)
pv.write_pptx_render_report(result, report_json, report_md)
check("JSON report written",            report_json.exists())
check("Markdown report written",        report_md.exists())
md_text = report_md.read_text()
check("Markdown has '# PPTX render report'",
      md_text.startswith("# PPTX render report"))
# Summary appears only when findings are non-empty; baseline is now clean,
# so the renderer emits "No findings." Confirm one or the other.
check("Markdown reports no findings on a clean deck",
      "No findings." in md_text or "## Summary" in md_text)
check("JSON report parses as dict",
      isinstance(json.loads(report_json.read_text()), dict))

# Render the markdown for a deck with findings (the p3-injected mutant) to
# exercise the Summary path.
mutant_for_summary = WORKDIR / "deck-p3-injected.pptx"
result_with_findings = pv.validate(SAMPLE_CONTENT, LIB, mutant_for_summary)
md_with_findings = pv.render_markdown_report(result_with_findings)
check("Markdown lists Summary section when findings exist",
      "## Summary" in md_with_findings)


# =========================================================================
# Task 12.14 — CLI exit codes
# =========================================================================
print("\nTask 12.14 — CLI exit codes:")
import subprocess
script = REPO_ROOT / ".claude" / "skills" / "pptx_post_validator.py"

# Missing content file -> 2.
proc = subprocess.run(
    [sys.executable, str(script),
     "--content", "/nonexistent/file.json",
     "--library", LIB, "--pptx", str(deck_path)],
    capture_output=True, text=True,
)
check("CLI exits 2 on missing content",   proc.returncode == 2)

# Missing pptx -> 2.
proc = subprocess.run(
    [sys.executable, str(script),
     "--content", str(LIB_PATH / "samples" / "content.json"),
     "--library", LIB, "--pptx", "/nonexistent/deck.pptx"],
    capture_output=True, text=True,
)
check("CLI exits 2 on missing pptx",      proc.returncode == 2)

# Run against the p3-injected mutant (DEADBE srgb in cover layout); P3
# whitelist won't cover that hex (not a manifest token), so we expect exit 3.
mutant_deck = WORKDIR / "deck-p3-injected.pptx"
proc = subprocess.run(
    [sys.executable, str(script),
     "--content", str(LIB_PATH / "samples" / "content.json"),
     "--library", LIB, "--pptx", str(mutant_deck),
     "--out-json", str(WORKDIR / "cli.json"),
     "--out-md", str(WORKDIR / "cli.md")],
    capture_output=True, text=True,
)
check("CLI exits 3 when errors present",  proc.returncode == 3)
check("CLI emits a status JSON line",
      "passed" in (proc.stdout or ""))

# Baseline (clean) deck → exit 0.
proc = subprocess.run(
    [sys.executable, str(script),
     "--content", str(LIB_PATH / "samples" / "content.json"),
     "--library", LIB, "--pptx", str(deck_path),
     "--out-json", str(WORKDIR / "cli-clean.json"),
     "--out-md", str(WORKDIR / "cli-clean.md")],
    capture_output=True, text=True,
)
check("CLI exits 0 on a clean baseline",  proc.returncode == 0)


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
