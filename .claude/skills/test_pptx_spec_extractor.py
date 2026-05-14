"""Plain-Python test harness for pptx_spec_extractor.

Run: python3 .claude/skills/test_pptx_spec_extractor.py
Exits 0 on all-pass, 1 on any failure.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pptx_spec_extractor as pse  # noqa: E402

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


# ============================================================================
# Task 3.1: _render_sample_html
# ============================================================================
print("_render_sample_html (cover, consulting-style-bold):")
html = pse._render_sample_html("consulting-style-bold", "cover")
check("returns str",                      isinstance(html, str))
check("non-empty",                        len(html) > 100)
check("contains <html>",                  "<html" in html.lower())
check("contains data-slide-type='cover'", 'data-slide-type="cover"' in html)
check("contains cover-title class",       "cover-title" in html)
check("contains <style> with tokens.css", "--color-ink" in html)
check("contains @page rule",              "@page" in html)


# ============================================================================
# Task 3.3: _resolve_color_to_token
# ============================================================================
print("\n_resolve_color_to_token (consulting-style-bold):")
manifest_cs_for_color = json.loads(
    (Path(__file__).resolve().parents[2] / "templates" / "consulting-style-bold" / "manifest.json").read_text()
)
check("rgb(11,26,46) -> accent",   pse._resolve_color_to_token("rgb(11, 26, 46)", manifest_cs_for_color) == "accent")
check("rgb(14,22,38) -> ink",      pse._resolve_color_to_token("rgb(14, 22, 38)", manifest_cs_for_color) == "ink")
check("hex #0b1a2e -> accent",     pse._resolve_color_to_token("#0b1a2e", manifest_cs_for_color) == "accent")
check("rgba alpha ignored",        pse._resolve_color_to_token("rgba(11, 26, 46, 0.5)", manifest_cs_for_color) == "accent")
# Tiny ΔE drift acceptable (one channel off by 1).
check("near-match within tol",     pse._resolve_color_to_token("rgb(14, 22, 39)", manifest_cs_for_color) == "ink")
# Unknown color must raise.
try:
    pse._resolve_color_to_token("rgb(255, 0, 200)", manifest_cs_for_color)
    check("unknown raises",        False, "expected UntokenizedValueError")
except pse.UntokenizedValueError:
    check("unknown raises",        True)


# ============================================================================
# Task 3.9: CLI smoke (subprocess)
# ============================================================================
print("\nCLI smoke:")
import subprocess, os, tempfile as _tf
repo_root = Path(__file__).resolve().parents[2]
script = repo_root / ".claude" / "skills" / "pptx_spec_extractor.py"

with _tf.TemporaryDirectory() as td:
    out_path = Path(td) / "out.json"
    r = subprocess.run(
        ["python3", str(script),
         "--library", "consulting-style-bold",
         "--slide-type", "cover",
         "--out", str(out_path),
         "--no-strict"],
        capture_output=True, text=True, cwd=str(repo_root),
    )
    check("CLI single-slide exit 0",   r.returncode == 0,
          detail=r.stderr[:500])
    check("CLI wrote output JSON",     out_path.exists())
    if out_path.exists():
        spec_out = json.loads(out_path.read_text())
        check("CLI output is well-formed", spec_out.get("slide_type") == "cover")

# Bad library -> exit 2 (config/IO error).
r2 = subprocess.run(
    ["python3", str(script),
     "--library", "no-such-lib",
     "--slide-type", "cover",
     "--out", "/tmp/no.json"],
    capture_output=True, text=True, cwd=str(repo_root),
)
check("missing library exits 2",  r2.returncode == 2)


# ============================================================================
# Task 3.8: deep-merge overrides
# ============================================================================
print("\n_deep_merge_overrides:")
base = {"a": 1, "nested": {"x": 1, "y": 2}, "items": [1, 2, 3]}
over = {"b": 9, "nested": {"y": 99, "z": 7}, "items": [10]}
merged = pse._deep_merge_overrides(base, over)
check("base keys preserved",       merged["a"] == 1)
check("override-only key added",   merged["b"] == 9)
check("nested key preserved",      merged["nested"]["x"] == 1)
check("nested override wins",      merged["nested"]["y"] == 99)
check("nested new key added",      merged["nested"]["z"] == 7)
check("arrays REPLACE not concat", merged["items"] == [10])
# Idempotent: merging an empty override gives back the base.
check("empty override is no-op",   pse._deep_merge_overrides(base, {}) == base)


# ============================================================================
# Task 3.7: object-list detection
# ============================================================================
print("\nobject-list detection:")
# Build a tiny synthetic element list — same shape _walk_dom produces — to
# exercise the detector without rendering a real slide. Three sibling
# children sharing a class inside a grid container is the canonical
# repeating-tile pattern.
def _mk(tag, classes, bbox, *, display="block", grid_cols=""):
    return {
        "tag": tag, "id": "", "classList": list(classes),
        "text": "", "bbox": dict(bbox),
        "computed": {
            "color": "rgb(0,0,0)", "backgroundColor": "rgba(0,0,0,0)",
            "font": {"family": "Inter", "size": "14px", "weight": "400",
                      "style": "normal", "letterSpacing": "normal",
                      "lineHeight": "normal", "textTransform": "none"},
            "border": {"topWidth": "0px", "topColor": "rgb(0,0,0)",
                       "topStyle": "none", "leftWidth": "0px",
                       "leftColor": "rgb(0,0,0)", "leftStyle": "none",
                       "radius": "0px"},
            "opacity": "1", "display": display, "position": "static",
            "zIndex": "auto", "gridTemplateColumns": grid_cols,
        },
    }

container = _mk("div", ["tiles"], {"x": 0, "y": 0, "w": 600, "h": 200},
                display="grid", grid_cols="200px 200px 200px")
child_a = _mk("div", ["tile"], {"x": 0,   "y": 0, "w": 200, "h": 200})
child_b = _mk("div", ["tile"], {"x": 200, "y": 0, "w": 200, "h": 200})
child_c = _mk("div", ["tile"], {"x": 400, "y": 0, "w": 200, "h": 200})
synthetic = [container, child_a, child_b, child_c]

idxs = pse._detect_object_lists(synthetic)
check("detects grid+shared-class container",  0 in idxs)
check("does not flag the children",           1 not in idxs and 2 not in idxs)

# Negative: no shared class -> no detection
container2 = _mk("div", ["mix"], {"x": 0, "y": 0, "w": 600, "h": 200},
                 display="grid", grid_cols="200px 200px 200px")
mixed = [
    container2,
    _mk("div", ["foo"], {"x": 0,   "y": 0, "w": 200, "h": 200}),
    _mk("div", ["bar"], {"x": 200, "y": 0, "w": 200, "h": 200}),
]
check("no shared class -> no list",  pse._detect_object_lists(mixed) == [])

# Negative: only one child of a class -> no detection (need >= 2)
single = [
    _mk("div", ["tiles"], {"x": 0, "y": 0, "w": 200, "h": 200},
        display="grid", grid_cols="200px"),
    _mk("div", ["tile"],  {"x": 0, "y": 0, "w": 200, "h": 200}),
]
check("single child -> no list",  pse._detect_object_lists(single) == [])


# ============================================================================
# Task 3.6: extract_spec end-to-end (cover, consulting-style-bold)
# ============================================================================
print("\nextract_spec (cover, consulting-style-bold):")
# strict=False so this end-to-end plumbing test is independent of any
# unresolved literals in cover.html (Task 3.10 walks those down to either
# a CSS fix or an entry in cover.overrides.json).
spec = pse.extract_spec("consulting-style-bold", "cover", strict=False)
check("dict shape",                    isinstance(spec, dict))
check("slide_type=cover",              spec.get("slide_type") == "cover")
check("library=consulting-style-bold",    spec.get("library") == "consulting-style-bold")
check("page_size_px set",
      spec.get("page_size_px") == {"w": 1920, "h": 1080})
check("shapes is list",                isinstance(spec.get("shapes"), list))
check("shapes non-empty",              len(spec.get("shapes", [])) > 0)
allowed_kinds = {"text-frame", "rect", "image", "object-list", "line"}
check("every shape has known kind",
      all(s.get("kind") in allowed_kinds for s in spec["shapes"]),
      detail=str([s.get("kind") for s in spec["shapes"] if s.get("kind") not in allowed_kinds]))
text_shapes = [s for s in spec["shapes"] if s["kind"] == "text-frame"]
check("at least one text-frame",       len(text_shapes) > 0)
check("text-frames carry rect_px",
      all({"x", "y", "w", "h"} <= set(s["rect_px"].keys()) for s in text_shapes))
check("text-frames carry color_token + font_family_token + size_pt",
      all({"color_token", "font_family_token", "size_pt"} <= set(s["text"].keys()) for s in text_shapes))
# The cover headline must be present and resolve to ink+heading.
title_shapes = [s for s in text_shapes if "From $180M" in (s["text"].get("value") or "")]
check("title shape exists",            len(title_shapes) == 1)
if title_shapes:
    ts = title_shapes[0]
    # style-bold cover is dark navy with white text.
    check("title color=bg",            ts["text"]["color_token"] == "bg")
    # All font tokens point at Inter; resolver defaults to body without a hint.
    check("title font=body",           ts["text"]["font_family_token"] == "body")


# ============================================================================
# Task 3.5: _resolve_size_to_token
# ============================================================================
print("\n_resolve_size_to_token (consulting-style-bold):")
mfsz = manifest_cs_for_color  # reuse same manifest
# 18px / 1.333 = 13.5pt -> body
check("18px -> body (13.5pt)",  pse._resolve_size_to_token("18px", mfsz)[0] == "body")
check("18px returns 13.5pt",    abs(pse._resolve_size_to_token("18px", mfsz)[1] - 13.5) < 0.05)
# 64px / 1.333 = 48pt -> h1
check("64px -> h1 (48pt)",      pse._resolve_size_to_token("64px", mfsz)[0] == "h1")
# 14px / 1.333 = 10.5pt -> section-marker
res = pse._resolve_size_to_token("14px", mfsz)
check("14px -> section-marker", res[0] == "section-marker")
# 12px / 1.333 = 9pt -> section-label or metadata (both 9pt)
check("12px -> section-label/metadata",
      pse._resolve_size_to_token("12px", mfsz)[0] in ("section-label", "metadata"))
# Off-scale literal — 28px = 21pt is not in the size_pt scale.
try:
    pse._resolve_size_to_token("28px", mfsz)
    check("off-scale raises",   False, "expected UntokenizedValueError")
except pse.UntokenizedValueError:
    check("off-scale raises",   True)


# ============================================================================
# Task 3.4: _resolve_font_to_token
# ============================================================================
print("\n_resolve_font_to_token (consulting-style-bold):")
mfs = manifest_cs_for_color  # reuse same manifest
# style-bold uses Inter for all three font tokens (heading/body/metadata).
# Default disambiguation when no hint: prefer body if present.
check("Inter (no hint) -> body",
      pse._resolve_font_to_token('"Inter", -apple-system, sans-serif', mfs) == "body")
# class hint = metadata-y class -> metadata.
check("Inter + .footer-zone -> metadata",
      pse._resolve_font_to_token('"Inter", sans-serif', mfs, class_hints=["footer-zone"]) == "metadata")
check("Inter + .section-marker -> metadata",
      pse._resolve_font_to_token('Inter, sans-serif', mfs, class_hints=["section-marker"]) == "metadata")
check("Inter + .cover-meta-label -> metadata",
      pse._resolve_font_to_token('Inter', mfs, class_hints=["cover-meta-label"]) == "metadata")
# Unknown family raises.
try:
    pse._resolve_font_to_token('Comic Sans MS, sans-serif', mfs)
    check("unknown font raises", False, "expected UntokenizedValueError")
except pse.UntokenizedValueError:
    check("unknown font raises", True)


# ============================================================================
# Task 3.2: _walk_dom
# ============================================================================
print("\n_walk_dom (cover, consulting-style-bold):")
manifest_cs = json.loads(
    (Path(__file__).resolve().parents[2] / "templates" / "consulting-style-bold" / "manifest.json").read_text()
)
viewport = {"w": manifest_cs["page_size"]["width_px"], "h": manifest_cs["page_size"]["height_px"]}
elements = pse._walk_dom(html, viewport)
check("returns list",                  isinstance(elements, list))
check("non-empty",                     len(elements) > 0)
check("each element has tag",          all("tag" in e for e in elements))
check("each element has bbox",         all("bbox" in e for e in elements))
check("each element has computed",     all("computed" in e for e in elements))
check("bbox has x,y,w,h",              all({"x", "y", "w", "h"} <= set(e["bbox"].keys()) for e in elements))
check("computed has color",            all("color" in e["computed"] for e in elements))
check("computed has font.size",        all("size" in e["computed"]["font"] for e in elements))
# At least one of the cover elements must contain the title text we put in
# the sample content. cover-title is leaf-ish so it carries the text run.
title_carriers = [e for e in elements if "From $180M" in (e.get("text") or "")]
check("title text reaches a leaf",     len(title_carriers) > 0,
      "expected cover-title element to carry the headline text")


print(f"\n{PASS} passed, {FAIL} failed")
if FAIL:
    for f in FAILURES:
        print(f"  - {f}")
sys.exit(1 if FAIL else 0)
