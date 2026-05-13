# Skill: post-render-validator

Deterministic layout checks via Playwright DOM introspection on rendered
HTML, **after** Jinja binding but **before** PDF export. Catches overflow,
boundary violations, font-load failures, and contrast issues that
content-level validation (pre-render) cannot see. Invoked by the Producer
on the same HTML it will hand to Chromium for PDF export — pipeline is
halted if an error-severity finding is emitted.

Canonical behavior spec lives at `specs/post-render-validator.md`. This
file is the invocation / CLI contract.

## Invocation

```bash
python3 .claude/skills/post_render_validator.py \
    --content presentations/{slug}/artifacts/content.json \
    --library consulting-serious \
    --out-json presentations/{slug}/artifacts/post-render-report.json \
    --out-md  presentations/{slug}/artifacts/post-render-report.md
```

The script imports `render` (the module at repo root) and re-uses
`render_page_sections` + `build_shell` to produce exactly the same HTML
that `render.py` would feed to Chromium for PDF output. It then loads
that HTML into a headless Chromium via Playwright at the manifest's
declared viewport, runs the checks, and returns.

Exit codes mirror pre-render-validator:

| code | meaning |
|---|---|
| 0 | passed |
| 2 | config / IO error |
| 3 | at least one error-severity finding |

## Checks

| id | check | severity rules | route |
|---|---|---|---|
| L1 | Container overflow (scrollH/W vs clientH/W) | ≤8px ignored (font-metric noise) · 9–23px = warning · ≥24px = error | Writer (copy too long) |
| L2 | Any element extends past `.page` bounds by >2px | error | Producer (template bug) |
| L3 | Multi-column grids (`compare-grid`, `sd-columns`, `pd-columns`) have equal column widths within ±2px | error | Producer |
| L4 | Image padding | *skipped in v1* (no images in any template yet) | — |
| L5 | Workstream body line count within manifest `line_range [6,14]` | over = error · under = warning | Writer / Architect |
| L6 | First-family in computed `font-family` is a declared web font (`Inter` or `Source Serif 4`), not a fallback | error | Producer (asset pipeline) |
| L7 | WCAG contrast ratio ≥ 4.5 (normal text) or ≥ 3.0 (large text: ≥24px or ≥600 weight ≥18.66px) | <3.0 = error · 3.0–min = warning | Producer (or user if a supplied logo forces the combination) |

### Overflow severity rationale

`scrollHeight > clientHeight` is noisy. Serif fonts with tall ascenders
and descenders often report scroll heights 4–10px greater than
line-height × line-count, with no visible clipping. So:

- **≤8px overflow**: silently ignored.
- **9–23px**: warning. Usually a one-line-too-many situation or a heading
  whose grid-row didn't give the font full ascender room. Visible but
  not broken.
- **≥24px**: error. Copy has genuinely busted its container.

### Contrast: alpha compositing

`rgba(r,g,b,α)` backgrounds are composited against the ancestor chain
before the WCAG ratio is computed. Without this, `rgba(26,40,71,0.04)`
(a 4%-tint of navy used as a metadata band fill) would appear to the
raw `backgroundColor` as nearly-opaque navy, giving a false 1.2:1 ratio
with body-black text. The walk-up algorithm collects every semi-transparent
background and composites from the deepest opaque bg (or the page
background `#fdfdfc`) back up through each layer.

## Findings shape

```json
{
  "passed": true,
  "checks_run": 7,
  "library": "consulting-serious",
  "version": "0.3.0",
  "pages": 12,
  "summary": {"errors": 0, "warnings": 2},
  "findings": [
    {
      "check": "L1",
      "severity": "warning",
      "page": 1,
      "element": ".cover-title",
      "measured": {"scrollH": 166, "clientH": 156, "overflow_px": 10},
      "allowed": {"noise_ceiling_px": 8, "error_floor_px": 24},
      "message": "page 1: .cover-title overflows by 10px …",
      "routes_to": "Writer"
    }
  ]
}
```

## Routing

- L1 almost always routes to **Writer** — the default cause is "copy too
  long". Template bugs that constrain a container too tightly would also
  surface here, but that's the minority case.
- L2/L3/L4/L6 route to **Producer** — these are template/asset issues,
  not content.
- L5 splits: **Writer** when body overflows the line range;
  **Architect** when body is under the line range (the page may not
  warrant the real estate and the outline might be the problem).
- L7 routes to **Producer** by default. If a future slide type uses
  user-supplied logos whose contrast is poor against the background,
  that's a user decision and should surface as a user-routed warning —
  not implemented yet (no logo surfaces in v1 templates).

## Why this runs on HTML, not the PDF

PDF DOM introspection is harder and lossier. Running on the HTML the
Producer is about to send to Chromium for PDF output lets us catch
issues against the same layout Chromium will rasterise. If Chromium
produces something different from what our Playwright session rendered,
that's a bug at the render.py → page.pdf() boundary, not a layout
problem the template could fix.

## Known limitations (v1)

- **L3** is a column-width-parity check, not grid-line alignment. Real
  grid-alignment checking requires the template to declare its grid
  columns; v1 doesn't carry that metadata.
- **L4** is a no-op — no image surfaces exist yet.
- **L5** is only wired for workstream body (the one slide type that
  declares `line_range` in the shipped manifest). Extending to other
  types is straightforward once they declare ranges.
- **L7** uses a single-pass alpha composite against the ancestor chain.
  CSS `filter`, `mix-blend-mode`, and text over images are not handled —
  none of which appear in v1 templates.
