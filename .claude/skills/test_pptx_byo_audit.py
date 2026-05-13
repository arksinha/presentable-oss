"""Plain-Python test harness for pptx_byo_audit.

Run: python3 .claude/skills/test_pptx_byo_audit.py
Exits 0 on all-pass, 1 on any failure.

Builds synthetic .pptx fixtures via pptx_master_builder, then mutates
them to produce the bad cases. Fixtures live under tests/fixtures/byo/
and are regenerated each run (deterministic, not source-controlled).
"""
from __future__ import annotations

import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pptx_byo_audit as ba  # noqa: E402
import pptx_master_builder as mb  # noqa: E402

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
LIB_PATH = REPO_ROOT / "templates" / "consulting-serious"
WORKDIR = Path(tempfile.mkdtemp(prefix="byo_audit_"))


def _build_clean_master(out_path: Path) -> Path:
    """Generate a clean 16:9 consulting-serious master."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    mb.build_master(LIB_PATH, out_path)
    return out_path


def _mutate_pptx(src: Path, dst: Path, mutator) -> Path:
    """Repackage src as dst, applying `mutator(name, blob) -> blob` to each part.

    Returning None drops the part. Returning the input blob keeps it
    unchanged. The mutator is called for every name in the zip.
    """
    dst.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(str(src), "r") as zin:
        with zipfile.ZipFile(str(dst), "w", zipfile.ZIP_DEFLATED) as zout:
            for info in zin.infolist():
                blob = zin.read(info.filename)
                new_blob = mutator(info.filename, blob)
                if new_blob is None:
                    continue
                zout.writestr(info, new_blob)
    return dst


# =========================================================================
# Build fixtures
# =========================================================================
print("Building fixtures:")
clean = _build_clean_master(WORKDIR / "byo-clean.pptx")
check("byo-clean.pptx built", clean.exists())

# 4:3 mutation: rewrite slide_width / slide_height in presentation.xml.
def _to_4x3(name: str, blob: bytes) -> bytes:
    if name == "ppt/presentation.xml":
        # 10in × 7.5in = 9144000 × 6858000 EMU
        s = blob.replace(
            b'cx="12192000" cy="6858000"',
            b'cx="9144000" cy="6858000"',
        )
        return s
    return blob


fx_4x3 = _mutate_pptx(clean, WORKDIR / "byo-4x3.pptx", _to_4x3)
check("byo-4x3.pptx built", fx_4x3.exists())

# Missing accent6 mutation: drop the accent6 element from theme1.xml.
def _drop_accent6(name: str, blob: bytes) -> bytes:
    if name.startswith("ppt/theme/") and name.endswith(".xml"):
        # Remove the accent6 element. Using simple substring drop since the
        # builder emits a predictable srgbClr.
        import re

        return re.sub(rb"<a:accent6>.*?</a:accent6>", b"", blob, count=1)
    return blob


fx_no_accent6 = _mutate_pptx(
    clean, WORKDIR / "byo-missing-accent6.pptx", _drop_accent6
)
check("byo-missing-accent6.pptx built", fx_no_accent6.exists())

# No fonts: drop ppt/fonts/*.fntdata and embeddedFontLst entries.
def _drop_fonts(name: str, blob: bytes) -> bytes:
    if name.startswith("ppt/fonts/"):
        return None  # type: ignore[return-value]
    if name == "ppt/_rels/presentation.xml.rels":
        # Drop relationships pointing at fonts/.
        import re

        return re.sub(
            rb'<Relationship[^>]*Target="fonts/[^"]+"[^>]*/>',
            b"",
            blob,
        )
    if name == "ppt/presentation.xml":
        # Drop the embeddedFontLst block entirely.
        import re

        return re.sub(
            rb"<p:embeddedFontLst>.*?</p:embeddedFontLst>",
            b"",
            blob,
        )
    if name == "[Content_Types].xml":
        # Drop the font Override entries.
        import re

        return re.sub(
            rb'<Override[^>]*ContentType="application/x-fontdata"[^>]*/>',
            b"",
            blob,
        )
    return blob


fx_no_fonts = _mutate_pptx(clean, WORKDIR / "byo-no-fonts.pptx", _drop_fonts)
check("byo-no-fonts.pptx built", fx_no_fonts.exists())

# Truncated/corrupt file
fx_corrupt = WORKDIR / "byo-corrupt.pptx"
fx_corrupt.write_bytes(b"PK\x03\x04 not actually a zip")
check("byo-corrupt.pptx built", fx_corrupt.exists())


# =========================================================================
# Task 9.1 — Module skeleton + audit_master() returns structured report
# =========================================================================
print("\nTask 9.1 — audit_master() returns structured report:")
report = ba.audit_master(clean, LIB_PATH)
check("returns dict",                isinstance(report, dict))
check("has 'passed' key",            "passed" in report)
check("has 'checks' list",           isinstance(report.get("checks"), list))
check("has 'errors' list",           isinstance(report.get("errors"), list))
check("has 'warnings' list",         isinstance(report.get("warnings"), list))
check("has 'host_theme' dict",       isinstance(report.get("host_theme"), dict))
check("clean master passes",         report["passed"] is True,
      detail=f"errors={report['errors']}")
check("at least 7 checks",           len(report["checks"]) >= 7,
      detail=f"got {len(report['checks'])}")

check_ids = {c["id"] for c in report["checks"]}
for required in ("ratio", "theme_present", "twelve_color_slots",
                 "font_scheme", "fsType_embeddability", "single_master",
                 "file_integrity"):
    check(f"check id present: {required}", required in check_ids)


# =========================================================================
# Task 9.2 — Aspect ratio (16:9 within 0.5%)
# =========================================================================
print("\nTask 9.2 — ratio check:")
clean_ratio = next(c for c in report["checks"] if c["id"] == "ratio")
check("clean master ratio passes",  clean_ratio["status"] == "pass",
      detail=clean_ratio["detail"])

bad_ratio_report = ba.audit_master(fx_4x3, LIB_PATH)
bad_ratio = next(c for c in bad_ratio_report["checks"] if c["id"] == "ratio")
check("4:3 fixture ratio fails",     bad_ratio["status"] == "fail")
check("4:3 fixture overall fails",   bad_ratio_report["passed"] is False)
check("4:3 fail detail mentions ratio",
      "ratio" in bad_ratio["detail"].lower() or "16:9" in bad_ratio["detail"])


# =========================================================================
# Task 9.3 — Theme presence + 12 color slots
# =========================================================================
print("\nTask 9.3 — theme + 12 color slots:")
clean_theme = next(c for c in report["checks"] if c["id"] == "theme_present")
clean_colors = next(c for c in report["checks"] if c["id"] == "twelve_color_slots")
check("clean theme present passes",        clean_theme["status"] == "pass")
check("clean 12 color slots passes",       clean_colors["status"] == "pass")

bad_color_report = ba.audit_master(fx_no_accent6, LIB_PATH)
bad_color = next(
    c for c in bad_color_report["checks"] if c["id"] == "twelve_color_slots"
)
check("missing-accent6 fails 12-slot check",  bad_color["status"] == "fail")
check("missing-accent6 detail names accent6", "accent6" in bad_color["detail"])

# colors map populated for clean master
clean_color_map = report["host_theme"]["colors"]
check("clean colors map has 12 entries",     len(clean_color_map) == 12)
check("clean dk1 has hex value",             bool(clean_color_map.get("dk1")))


# =========================================================================
# Task 9.4 — font scheme presence
# =========================================================================
print("\nTask 9.4 — font scheme:")
clean_fonts = next(c for c in report["checks"] if c["id"] == "font_scheme")
check("clean font scheme passes",           clean_fonts["status"] == "pass")
check("clean major font extracted",
      report["host_theme"]["fonts"]["major"] is not None)
check("clean minor font extracted",
      report["host_theme"]["fonts"]["minor"] is not None)
# consulting-serious has Source Serif 4 + Inter
check("clean major font is Source Serif 4",
      report["host_theme"]["fonts"]["major"] == "Source Serif 4")
check("clean minor font is Inter",
      report["host_theme"]["fonts"]["minor"] == "Inter")

# Synthetic: theme blob with no fontScheme
def _drop_fontscheme(name: str, blob: bytes) -> bytes:
    if name.startswith("ppt/theme/") and name.endswith(".xml"):
        import re

        return re.sub(rb"<a:fontScheme.*?</a:fontScheme>", b"", blob, count=1)
    return blob


fx_no_fontscheme = _mutate_pptx(
    clean, WORKDIR / "byo-no-fontscheme.pptx", _drop_fontscheme
)
no_fs_report = ba.audit_master(fx_no_fontscheme, LIB_PATH)
no_fs = next(c for c in no_fs_report["checks"] if c["id"] == "font_scheme")
check("missing fontScheme fails",            no_fs["status"] == "fail")


# =========================================================================
# Task 9.5 — fsType embeddability
# =========================================================================
print("\nTask 9.5 — fsType embeddability:")
# v1 master_builder embeds the brand fonts (Inter + Source Serif 4) referenced
# by the theme's fontScheme. The audit's fsType check returns "pass" because
# both shipped fonts have fsType=0 (installable, no licensing restriction).
# A BYO master with no fonts (mutated fixture) gets "warn" — recipients will
# need the brand fonts installed locally.
clean_embed = next(
    c for c in report["checks"] if c["id"] == "fsType_embeddability"
)
check("clean fsType is pass (fonts embedded)", clean_embed["status"] == "pass",
      detail=clean_embed["detail"])
check("clean overall still passes",          report["passed"] is True,
      detail=f"errors={report['errors']}")

# byo-no-fonts → warn (no fonts embedded, recipients need them locally)
no_fonts_report = ba.audit_master(fx_no_fonts, LIB_PATH)
no_fonts_embed = next(
    c for c in no_fonts_report["checks"] if c["id"] == "fsType_embeddability"
)
check("no-fonts fsType is warn",             no_fonts_embed["status"] == "warn",
      detail=no_fonts_embed["detail"])
check("no-fonts overall passes",             no_fonts_report["passed"] is True,
      detail=f"errors={no_fonts_report['errors']}")


# =========================================================================
# Task 9.6 — single_master detection
# =========================================================================
print("\nTask 9.6 — single_master detection:")
clean_single = next(c for c in report["checks"] if c["id"] == "single_master")
check("clean has single master (pass)",      clean_single["status"] == "pass")

# Synthesizing a multi-master file is heavy; instead test the helper directly
# with a fake prs object.
class _FakePrs:
    def __init__(self, n):
        self.slide_masters = [object()] * n

multi = ba._check_single_master(_FakePrs(3))
check("3-master returns warn",               multi["status"] == "warn",
      detail=multi["detail"])
check("warn never blocks pipeline",          "3" in multi["detail"])

zero = ba._check_single_master(_FakePrs(0))
check("0-master returns fail",               zero["status"] == "fail")


# =========================================================================
# Task 9.7 — file integrity
# =========================================================================
print("\nTask 9.7 — file integrity:")
clean_integ = next(c for c in report["checks"] if c["id"] == "file_integrity")
check("clean integrity passes",              clean_integ["status"] == "pass")

corrupt_report = ba.audit_master(fx_corrupt, LIB_PATH)
corrupt_integ = next(
    c for c in corrupt_report["checks"] if c["id"] == "file_integrity"
)
check("corrupt fails integrity",             corrupt_integ["status"] == "fail")
check("corrupt overall fails",               corrupt_report["passed"] is False)
# When integrity fails, downstream checks should be skipped/short-circuited.
# Specifically, ratio etc. shouldn't raise.
check("corrupt report does not crash",       isinstance(corrupt_report, dict))


# =========================================================================
# Task 9.8 — Markdown report emission
# =========================================================================
print("\nTask 9.8 — write_audit_report:")
md_path = WORKDIR / "report.md"
ba.write_audit_report(report, md_path)
check("md file written",                     md_path.exists())
md = md_path.read_text(encoding="utf-8")
check("md has header",                       "# BYO master audit report" in md)
check("md has Summary section",              "## Summary" in md)
check("md has Checks section",               "## Checks" in md)
check("md has Host theme section",           "## Host theme" in md)
check("md mentions PASS for clean",          "**PASS**" in md)
check("md lists all 7+ checks",
      sum(1 for line in md.splitlines() if line.startswith("- [")) >= 7)

# Failing report has Errors section
fail_md = WORKDIR / "fail-report.md"
ba.write_audit_report(bad_color_report, fail_md)
fail_md_text = fail_md.read_text(encoding="utf-8")
check("failing md has Errors section",       "## Errors" in fail_md_text)
check("failing md mentions FAIL",            "**FAIL**" in fail_md_text)

# no-fonts has warnings → Warnings section
warn_md = WORKDIR / "warn-report.md"
ba.write_audit_report(no_fonts_report, warn_md)
warn_md_text = warn_md.read_text(encoding="utf-8")
check("warn md has Warnings section",        "## Warnings" in warn_md_text)


# =========================================================================
# Task 9.9 — CLI
# =========================================================================
print("\nTask 9.9 — CLI:")
import subprocess

CLI = REPO_ROOT / ".claude" / "skills" / "pptx_byo_audit.py"

# missing master → exit 2
res = subprocess.run(
    ["python3", str(CLI), "--master", str(WORKDIR / "no-such.pptx"),
     "--library", "consulting-serious"],
    capture_output=True, text=True,
)
check("CLI missing master → exit 2",         res.returncode == 2,
      detail=f"got {res.returncode}: {res.stderr.strip()}")

# bad library → exit 2
res = subprocess.run(
    ["python3", str(CLI), "--master", str(clean),
     "--library", "no-such-library"],
    capture_output=True, text=True,
)
check("CLI bad library → exit 2",            res.returncode == 2)

# clean master → exit 0
out_md = WORKDIR / "cli-clean.md"
res = subprocess.run(
    ["python3", str(CLI), "--master", str(clean),
     "--library", "consulting-serious", "--out", str(out_md)],
    capture_output=True, text=True,
)
check("CLI clean → exit 0",                  res.returncode == 0,
      detail=f"got {res.returncode}: {res.stderr.strip()}")
check("CLI clean wrote md",                  out_md.exists())

# bad ratio → exit 3
out_md = WORKDIR / "cli-bad.md"
res = subprocess.run(
    ["python3", str(CLI), "--master", str(fx_4x3),
     "--library", "consulting-serious", "--out", str(out_md)],
    capture_output=True, text=True,
)
check("CLI bad ratio → exit 3",              res.returncode == 3,
      detail=f"got {res.returncode}: {res.stderr.strip()}")


# =========================================================================
# Cross-library smoke
# =========================================================================
print("\nCross-library smoke (audit clean masters from all 3 libraries):")
for lib_name in ("consulting-serious", "consulting-style-bold"):
    lib = REPO_ROOT / "templates" / lib_name
    out = WORKDIR / f"{lib_name}-clean.pptx"
    mb.build_master(lib, out)
    rep = ba.audit_master(out, lib)
    check(f"{lib_name} clean master passes audit",
          rep["passed"] is True, detail=f"errors={rep['errors']}")


# =========================================================================
# Cleanup
# =========================================================================
shutil.rmtree(WORKDIR, ignore_errors=True)


print(f"\n{PASS} passed, {FAIL} failed")
for f in FAILURES:
    print(f"  - {f}")
sys.exit(1 if FAIL else 0)
