#!/usr/bin/env python3
"""
post-render-validator — Playwright DOM introspection on rendered HTML.
Called by the Producer after Jinja renders per-page HTML (we build HTML
the same way render.py does), before the PDF is produced. If a check
fails the Producer halts; the render pipeline is not invoked.

Per spec at specs/post-render-validator.md.

Usage:
    python3 .claude/skills/post_render_validator.py \
        --content artifacts/content.json \
        --library consulting-style-bold \
        --out-json artifacts/post-render-report.json \
        --out-md  artifacts/post-render-report.md

Exit codes: 0 = passed, 2 = config/IO error, 3 = error findings.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / ".claude" / "skills"))

import pdf_renderer as render  # reuse load_json, load_manifest, render_page_sections, build_shell  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

# Routing per specs/post-render-validator.md.
ROUTE = {
    "L1": "Writer",    # overflow = copy too long (most common failure)
    "L2": "Producer",  # page boundary = template bug
    "L3": "Producer",  # grid alignment = template bug
    "L4": "Producer",  # image padding = template bug
    "L5_over": "Writer",
    "L5_under": "Writer",  # may also be Architect — noted in message
    "L6": "Producer",  # font fallback = asset pipeline
    "L7": "Producer",  # contrast = template issue (or user decision for logo)
    "L8": "User",      # image natural-vs-rendered scale mismatch — chart legibility
}

# L8 image-fit threshold: an image rendered at <30% or >130% of its natural width
# is likely to print poorly. >130% indicates aggressive upscaling (blurry); <30%
# indicates a chart authored for a much larger surface (illegible after shrink).
L8_DOWNSCALE_RATIO = 0.30
L8_UPSCALE_RATIO = 1.30

# Overflow tolerance:
#   ≤ 8px  — noise (font metrics: descender/ascender vs line-height, subpixel
#            rounding, grid-row quirks). Ignored.
#   9–23px — warning (probably real but not catastrophic; often a
#            1-line-too-many situation).
#   ≥ 24px — error (genuine container bust; render must not proceed).
OVERFLOW_NOISE_PX = 8
OVERFLOW_ERROR_PX = 24
GRID_ALIGNMENT_TOLERANCE_PX = 2

# WCAG thresholds
WCAG_NORMAL_RATIO = 4.5
WCAG_LARGE_RATIO = 3.0
LARGE_TEXT_PX = 18.0  # normal weight; 14.0 threshold would apply for bold ≥700


def finding(check, severity, page, selector, measured, allowed, message, route):
    return {
        "check": check, "severity": severity, "page": page,
        "element": selector, "measured": measured, "allowed": allowed,
        "message": message, "routes_to": route,
    }


# ---------------------------------------------------------------------------
# Playwright check body (runs inside the page)
# ---------------------------------------------------------------------------

INSPECT_JS = r"""
() => {
  const result = {
    pages: [],
    pageDims: {w: window.innerWidth, h: window.innerHeight},
  };
  const pageEls = [...document.querySelectorAll('.page')];
  pageEls.forEach((p, idx) => {
    const pr = p.getBoundingClientRect();
    const slide = p.dataset.slideType || '';

    // L1 — overflow on text-bearing elements
    const overflow = [];
    const textSelectors = [
      'h1','h2','h3','p','li','blockquote',
      '.evidence-list li','.evidence-claim','.evidence-citation',
      '.cover-title','.cover-subtitle',
      '.pg-tile-body','.pg-tile-heading','.pg-closing-body',
      '.sd-subhead','.sd-right-body p','.sd-points li',
      '.pd-name','.pd-points li','.pd-meta-value',
      '.mandate-body p','.mandate-pullquote blockquote',
      '.ws-body p','.compare-body p',
      '.milestone-description','.milestone-label',
      '.insight-body','.insight-support-item',
      '.phase-list li','.team-summary',
      '.close-body','.close-next-step','.close-contact',
      '.sb-title','.sb-framing','.sb-preview li',
      // typed-field partials — included here so L1 catches table/image
      // figures that bust their containing slot
      '.table-figure','.image-figure',
    ];
    // Only flag overflow beyond a noise floor — sub-10px mismatches are
    // almost always font-metric quirks (scrollHeight captures ascender/
    // descender natural height, clientHeight follows line-height). Real
    // "copy busts its box" overflows are >> 10px.
    const NOISE = 8;
    p.querySelectorAll(textSelectors.join(',')).forEach(el => {
      const sh = el.scrollHeight, ch = el.clientHeight;
      const sw = el.scrollWidth, cw = el.clientWidth;
      const rh = sh - ch, rw = sw - cw;
      if (rh > NOISE || rw > NOISE) {
        overflow.push({
          selector: el.className ? '.' + el.className.split(' ').join('.') : el.tagName.toLowerCase(),
          scrollH: sh, clientH: ch, scrollW: sw, clientW: cw,
          overflowV: rh, overflowH: rw,
          sample: (el.textContent || '').slice(0, 60),
          fontSize: getComputedStyle(el).fontSize,
        });
      }
    });

    // L2 — anything past page bounds
    const boundary = [];
    p.querySelectorAll('*').forEach(el => {
      if (!el.getBoundingClientRect) return;
      const r = el.getBoundingClientRect();
      // Skip zero-size
      if (r.width === 0 && r.height === 0) return;
      const dLeft  = pr.left - r.left;
      const dRight = r.right - pr.right;
      const dTop   = pr.top - r.top;
      const dBot   = r.bottom - pr.bottom;
      const worst = Math.max(dLeft, dRight, dTop, dBot);
      if (worst > 2) {
        boundary.push({
          selector: el.className ? '.' + el.className.split(' ').join('.') : el.tagName.toLowerCase(),
          overflowPx: Math.round(worst),
          side: dLeft === worst ? 'left' : dRight === worst ? 'right' : dTop === worst ? 'top' : 'bottom',
        });
      }
    });

    // L3 — multi-column alignment: find named grids and check equal widths
    const grids = [];
    const gridSelectors = ['.compare-grid', '.sd-columns', '.pd-columns'];
    gridSelectors.forEach(sel => {
      const g = p.querySelector(sel);
      if (!g) return;
      const cols = [...g.children].filter(c => !c.classList.contains('compare-divider'));
      const widths = cols.map(c => c.getBoundingClientRect().width);
      if (widths.length >= 2) {
        const diff = Math.max(...widths) - Math.min(...widths);
        grids.push({selector: sel, widths: widths.map(Math.round), maxDiff: Math.round(diff)});
      }
    });

    // L5 — count rendered lines for elements with known line_range expectations.
    // We only surface this for .ws-body p (workstream 6-14 range per manifest).
    const lineCounts = [];
    const wsBody = p.querySelector('.ws-body');
    if (wsBody) {
      let total = 0;
      wsBody.querySelectorAll('p').forEach(pp => {
        const lh = parseFloat(getComputedStyle(pp).lineHeight);
        const h = pp.getBoundingClientRect().height;
        total += Math.max(1, Math.round(h / lh));
      });
      lineCounts.push({selector: '.ws-body', lines: total});
    }

    // L6 — font load verification: check each text element's computed family
    // starts with an expected webfont.
    const expected = ['Inter', 'Source Serif 4'];
    const fallbacks = [];
    p.querySelectorAll(textSelectors.join(',')).forEach(el => {
      const family = getComputedStyle(el).fontFamily;
      const firstFamily = family.split(',')[0].trim().replace(/^['\"]|['\"]$/g, '');
      if (!expected.includes(firstFamily)) {
        fallbacks.push({
          selector: el.className ? '.' + el.className.split(' ').join('.') : el.tagName.toLowerCase(),
          rendered: firstFamily,
          declared: family,
        });
      }
    });

    // L7 — contrast. Properly composite rgba backgrounds against the
    // ancestor chain so light tints over white don't get treated as opaque
    // navy. Composite from underlying opaque bg back up to the element.
    const parseColor = (s) => {
      if (!s) return null;
      const m = s.match(/rgba?\(([^)]+)\)/);
      if (!m) return null;
      const parts = m[1].split(',').map(p => parseFloat(p.trim()));
      return {r: parts[0], g: parts[1], b: parts[2], a: parts.length > 3 ? parts[3] : 1};
    };
    const compositeOver = (fg, bg) => ({
      r: fg.r * fg.a + bg.r * (1 - fg.a),
      g: fg.g * fg.a + bg.g * (1 - fg.a),
      b: fg.b * fg.a + bg.b * (1 - fg.a),
      a: 1,
    });
    const effectiveBg = (el) => {
      const stack = [];
      let node = el;
      while (node && node !== document.documentElement) {
        const parsed = parseColor(getComputedStyle(node).backgroundColor);
        if (parsed && parsed.a > 0) {
          stack.push(parsed);
          if (parsed.a >= 0.999) break;
        }
        node = node.parentElement;
      }
      // Deepest opaque bg, or the page bg (--color-bg #fdfdfc) as fallback.
      let result = {r: 253, g: 253, b: 252, a: 1};
      for (let i = stack.length - 1; i >= 0; i--) {
        result = compositeOver(stack[i], result);
      }
      return result;
    };
    const toLin = c => (c = c/255, c <= 0.03928 ? c/12.92 : Math.pow((c+0.055)/1.055, 2.4));
    const relLum = (c) => 0.2126*toLin(c.r) + 0.7152*toLin(c.g) + 0.0722*toLin(c.b);
    const contrastIssues = [];
    p.querySelectorAll(textSelectors.join(',')).forEach(el => {
      const txt = (el.textContent || '').trim();
      if (!txt) return;
      const cs = getComputedStyle(el);
      const fgColor = parseColor(cs.color);
      if (!fgColor) return;
      // Composite fg with alpha over effective bg too (rare but possible)
      const bgRgb = effectiveBg(el);
      const fgRgb = fgColor.a >= 0.999 ? fgColor : compositeOver(fgColor, bgRgb);
      const fg = relLum(fgRgb), bg = relLum(bgRgb);
      const hi = Math.max(fg, bg), lo = Math.min(fg, bg);
      const ratio = (hi + 0.05) / (lo + 0.05);
      const size = parseFloat(cs.fontSize);
      const weight = parseInt(cs.fontWeight);
      const isLarge = size >= 24 || (weight >= 600 && size >= 18.66);
      const min = isLarge ? 3.0 : 4.5;
      if (ratio < min) {
        contrastIssues.push({
          selector: el.className ? '.' + el.className.split(' ').join('.') : el.tagName.toLowerCase(),
          ratio: Math.round(ratio * 100) / 100,
          min, isLarge, size, weight,
          sample: txt.slice(0, 40),
          color: cs.color,
          bg: `rgb(${Math.round(bgRgb.r)},${Math.round(bgRgb.g)},${Math.round(bgRgb.b)})`,
        });
      }
    });

    // L8 — image scale (natural vs rendered). For each <img> inside an
    // .image-figure, capture naturalWidth and rendered width so the Python
    // side can flag aggressive up- or downscaling that will print poorly.
    const imageScales = [];
    p.querySelectorAll('.image-figure img').forEach(img => {
      const natural = img.naturalWidth || 0;
      const rendered = Math.round(img.getBoundingClientRect().width);
      // Skip images that haven't loaded (natural==0) — the validator already
      // flags those via I1 in the pre-render pass; surfacing again here would
      // double-route.
      if (natural > 0 && rendered > 0) {
        imageScales.push({
          selector: '.image-figure img',
          natural, rendered,
          ratio: Math.round((rendered / natural) * 100) / 100,
          alt: (img.getAttribute('alt') || '').slice(0, 60),
        });
      }
    });

    result.pages.push({
      idx: idx + 1, slide, overflow, boundary, grids, lineCounts,
      fallbacks, contrastIssues, imageScales,
    });
  });
  return result;
};
"""


# ---------------------------------------------------------------------------
# Python-side analysis of the Playwright extraction
# ---------------------------------------------------------------------------

def analyse(extraction: dict, manifest: dict) -> list[dict]:
    findings: list[dict] = []
    slide_types = manifest.get("slide_types") or {}
    for page in extraction["pages"]:
        pn = page["idx"]

        # L1 — severity bucketed by overflow magnitude (see module header)
        for o in page["overflow"]:
            worst = max(o["overflowV"], o["overflowH"])
            severity = "error" if worst >= OVERFLOW_ERROR_PX else "warning"
            findings.append(finding(
                "L1", severity, pn, o["selector"],
                {"scrollH": o["scrollH"], "clientH": o["clientH"],
                 "scrollW": o["scrollW"], "clientW": o["clientW"],
                 "overflow_px": worst},
                {"noise_ceiling_px": OVERFLOW_NOISE_PX,
                 "error_floor_px": OVERFLOW_ERROR_PX},
                f"page {pn}: {o['selector']} overflows by {worst}px "
                f"(scrollH={o['scrollH']}/clientH={o['clientH']}, "
                f"{o['sample']!r})",
                ROUTE["L1"],
            ))

        # L2
        for b in page["boundary"]:
            findings.append(finding(
                "L2", "error", pn, b["selector"],
                {"overflow_px": b["overflowPx"], "side": b["side"]},
                {"overflow_px_max": 0},
                f"page {pn}: {b['selector']} extends {b['overflowPx']}px past "
                f"{b['side']} page boundary",
                ROUTE["L2"],
            ))

        # L3 — column width parity within multi-col grids
        for g in page["grids"]:
            if g["maxDiff"] > GRID_ALIGNMENT_TOLERANCE_PX:
                findings.append(finding(
                    "L3", "error", pn, g["selector"],
                    {"widths": g["widths"], "max_diff_px": g["maxDiff"]},
                    {"max_diff_px": GRID_ALIGNMENT_TOLERANCE_PX},
                    f"page {pn}: columns in {g['selector']} differ by "
                    f"{g['maxDiff']}px (widths {g['widths']})",
                    ROUTE["L3"],
                ))

        # L5 — line-range for workstream body, from manifest
        ws_contract = (slide_types.get("workstream", {}) or {}).get("field_contract", {})
        body_range = (ws_contract.get("body") or {}).get("line_range")
        if body_range and page["slide"] == "workstream":
            for lc in page["lineCounts"]:
                lo, hi = body_range[0], body_range[1]
                if lc["lines"] > hi:
                    findings.append(finding(
                        "L5", "error", pn, lc["selector"],
                        {"lines": lc["lines"]},
                        {"max": hi, "min": lo},
                        f"page {pn}: workstream body {lc['lines']} lines, "
                        f"manifest line_range [{lo},{hi}]",
                        ROUTE["L5_over"],
                    ))
                elif lc["lines"] < lo:
                    findings.append(finding(
                        "L5", "warning", pn, lc["selector"],
                        {"lines": lc["lines"]},
                        {"max": hi, "min": lo},
                        f"page {pn}: workstream body {lc['lines']} lines, "
                        f"below manifest minimum {lo}",
                        ROUTE["L5_under"],
                    ))

        # L6
        for f in page["fallbacks"]:
            findings.append(finding(
                "L6", "error", pn, f["selector"],
                {"rendered": f["rendered"]},
                {"expected": ["Inter", "Source Serif 4"]},
                f"page {pn}: {f['selector']} first family is '{f['rendered']}' "
                f"— fallback in play",
                ROUTE["L6"],
            ))

        # L8 — image natural-vs-rendered scale mismatch (chart legibility)
        for s in page.get("imageScales", []):
            ratio = s["ratio"]
            if ratio < L8_DOWNSCALE_RATIO or ratio > L8_UPSCALE_RATIO:
                direction = "downscaled" if ratio < 1 else "upscaled"
                findings.append(finding(
                    "L8", "warning", pn, s["selector"],
                    {"natural_w": s["natural"], "rendered_w": s["rendered"],
                     "ratio": ratio},
                    {"min_ratio": L8_DOWNSCALE_RATIO,
                     "max_ratio": L8_UPSCALE_RATIO},
                    f"page {pn}: image {direction} to {ratio}x of natural "
                    f"({s['natural']}px → {s['rendered']}px); chart may print poorly "
                    f"(alt={s['alt']!r})",
                    ROUTE["L8"],
                ))

        # L7
        for c in page["contrastIssues"]:
            severity = "warning" if c["ratio"] >= 3.0 else "error"
            findings.append(finding(
                "L7", severity, pn, c["selector"],
                {"ratio": c["ratio"], "size_px": c["size"], "weight": c["weight"]},
                {"min_ratio": c["min"]},
                f"page {pn}: {c['selector']} contrast {c['ratio']}:1 < "
                f"WCAG {c['min']}:1 "
                f"(fg={c['color']} on composited bg {c['bg']}, {c['sample']!r})",
                ROUTE["L7"],
            ))

    return findings


# ---------------------------------------------------------------------------
# Entry
# ---------------------------------------------------------------------------

def render_html(content: dict, library: str, manifest: dict) -> str:
    sections = render.render_page_sections(content, library, manifest)
    return render.build_shell(sections, library, manifest)


def run_playwright(html: str, page_w: int, page_h: int) -> dict:
    with tempfile.NamedTemporaryFile(mode="w", suffix=".html", delete=False, encoding="utf-8") as tmp:
        tmp.write(html); tmp_path = Path(tmp.name)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            try:
                ctx = browser.new_context(viewport={"width": page_w, "height": page_h})
                page = ctx.new_page()
                page.goto(tmp_path.resolve().as_uri(), wait_until="networkidle")
                page.evaluate("() => document.fonts.ready")
                # Stability tick — in case of reflow after fonts.ready
                page.wait_for_timeout(120)
                return page.evaluate(INSPECT_JS)
            finally:
                browser.close()
    finally:
        tmp_path.unlink(missing_ok=True)


def render_markdown_report(findings: list[dict], n_pages: int, library: str, version: str) -> str:
    n_err = sum(1 for f in findings if f["severity"] == "error")
    n_warn = sum(1 for f in findings if f["severity"] == "warning")
    lines = ["# Post-render report", ""]
    lines.append(f"- Library: `{library}` (v{version})")
    lines.append(f"- Pages inspected: {n_pages}")
    lines.append(f"- Status: **{'PASS' if n_err == 0 else 'FAIL'}** — {n_err} errors, {n_warn} warnings")
    lines.append("")
    if not findings:
        lines.append("No findings.")
        return "\n".join(lines) + "\n"
    by_route: dict[str, list[dict]] = {}
    for f in findings:
        by_route.setdefault(f["routes_to"], []).append(f)
    for route in sorted(by_route):
        lines.append(f"## Routed to {route}")
        for f in sorted(by_route[route], key=lambda x: (x["page"], x["check"])):
            lines.append(
                f"- [{f['check']} · {f['severity']}] page {f['page']} "
                f"`{f['element']}`: {f['message']}"
            )
        lines.append("")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--content", required=True)
    ap.add_argument("--library", default="consulting-style-bold")
    ap.add_argument("--out-json", required=True)
    ap.add_argument("--out-md", required=True)
    args = ap.parse_args()

    content_path = Path(args.content)
    if not content_path.exists():
        print(f"error: content file not found: {content_path}", file=sys.stderr)
        return 2
    try:
        content = render.load_json(content_path)
        manifest = render.load_manifest(args.library)
    except (render.RenderError, json.JSONDecodeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    # Build HTML via the same path render.py uses
    html = render_html(content, args.library, manifest)

    page_w = manifest["page_size"]["width_px"]
    page_h = manifest["page_size"]["height_px"]
    extraction = run_playwright(html, page_w, page_h)

    findings = analyse(extraction, manifest)
    n_err = sum(1 for f in findings if f["severity"] == "error")
    n_warn = sum(1 for f in findings if f["severity"] == "warning")
    passed = n_err == 0

    result = {
        "passed": passed,
        "checks_run": 7,  # L1–L7 per spec; L4 skipped (no images)
        "library": args.library,
        "version": manifest.get("version"),
        "pages": len(extraction["pages"]),
        "summary": {"errors": n_err, "warnings": n_warn},
        "findings": findings,
    }

    out_json = Path(args.out_json); out_md = Path(args.out_md)
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(result, indent=2), encoding="utf-8")
    out_md.write_text(
        render_markdown_report(findings, len(extraction["pages"]), args.library, manifest.get("version", "?")),
        encoding="utf-8",
    )

    print(json.dumps({
        "passed": passed, "errors": n_err, "warnings": n_warn,
        "report_md": str(out_md), "report_json": str(out_json),
    }))
    return 0 if passed else 3


if __name__ == "__main__":
    sys.exit(main())
