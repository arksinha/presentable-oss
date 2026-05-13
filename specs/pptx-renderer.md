# PPTX renderer (subsystem spec)

The PPTX subsystem produces native, editable `.pptx` output alongside the existing PDF render, driven from the same `content.json`. Full design rationale and locked decisions: `docs/superpowers/specs/2026-05-03-pptx-output-design.md`. Implementation plan: `docs/superpowers/plans/2026-05-03-pptx-output.md`.

## Modules

| Module | Responsibility |
|---|---|
| `pptx_oxml.py` | Low-level OOXML helpers: namespace constants, EMU conversion, `<a:solidFill>` builders (scheme + srgb), `<p:ph>` placeholder builders, `<p:extLst>` annotation builders, `<p:txBody>` text-frame builders, `<p:sp>` shape builders, layout-annotation reverse-lookup. |
| `pptx_master_builder.py` | Generate a theme-only `.pptx` from a library's manifest: 12-slot theme, font scheme, page geometry, master placeholders (footer/page-number/date/section-marker), embedded brand fonts. |
| `pptx_spec_extractor.py` | Build-time tool. Render each slide type's HTML in Playwright with dummy content, walk the DOM, look up computed values against `manifest.tokens` to recover semantic names, emit `templates/{lib}/pptx-specs/{slide_type}.json`. Halt loudly on untokenized values. |
| `pptx_injector.py` | Inject 12 named layouts into a host master, each annotated `<pres:layout slide_type="..."/>` for idempotency. Replace existing annotated layouts in place; append new ones. Halt on un-annotated friendly-name collisions. |
| `pptx_populator.py` | Fill slides from `content.json`. Match placeholders by name; expand `object-list` exemplars; embed images; build native tables; uppercase text where `transform: uppercase`; set `<a:normAutofit/>` on every text-frame placeholder; emit speaker notes when present. |
| `pptx_byo_audit.py` | Audit a user-supplied master: ratio ≈ 16:9, all 12 theme color slots present, font scheme defined, fsType embeddability, single-master count. Halt on failure with routed report. |
| `pptx_style_mapper.py` | Propose token → theme-slot mapping using CIE Lab ΔE for colors and font-kind classification for fonts. User confirms / edits / cancels. Persist to `presentations/{slug}/artifacts/style-mapping.json`. |
| `pptx_post_validator.py` | 11 post-validator checks (P1–P11) on the generated `.pptx`. Same shape and exit codes as `post_render_validator.py`. |
| `pdf_renderer.py` | Today's `render.py` PDF logic, extracted unchanged. |

## Output paths

```
presentations/{slug}/deck.pdf
presentations/{slug}/deck.pptx
presentations/{slug}/artifacts/master-default.pptx        # default mode, intermediate
presentations/{slug}/artifacts/master-augmented.pptx      # both modes, post-injection
presentations/{slug}/artifacts/byo-audit-report.md        # BYO mode only
presentations/{slug}/artifacts/style-mapping.json         # BYO mode only
presentations/{slug}/artifacts/pptx-render-report.md      # PPTX-specific findings
```

## Token vocabulary

Each library's `manifest.tokens` declares color tokens, font tokens, and size tokens. Every literal in that library's `styles/components.css` must resolve to one of these tokens — enforced at extraction time. The same vocabulary is the contract between intent specs, the default master builder, and the BYO style mapper.

Color tokens (consulting-serious): `ink, ink-muted, rule, bg, accent, warm, accent-tint, accent-dark`.
Font tokens: `heading, body, metadata`.
Size tokens: `h1, h2, h3, body, body-small, section-marker, section-label, label, metadata` (in points; `pt = px × 0.75`).

## Theme-slot mapping

`manifest.theme_mapping` declares which manifest token fills each of the 12 OOXML theme slots:

| Theme slot | Default rule (consulting-serious) |
|---|---|
| `bg1` | `from_token: bg` |
| `tx1` | `from_token: ink` |
| `bg2` | `from_token: accent-tint` |
| `tx2` | `from_token: ink-muted` |
| `accent1` | `from_token: accent` |
| `accent2` | `from_token: accent-dark` |
| `accent3` | `from_token: warm` |
| `accent4` | `from_token: rule` |
| `accent5` | `from_token: accent-tint` |
| `accent6` | `derive: mid-grey` |
| `hlink` | `from_token: accent` |
| `folHlink` | `from_token: accent-dark` |

Per-library overrides allowed by editing `manifest.theme_mapping`.

## Annotation contract

Every layout the injector creates carries:

```xml
<p:cSld>
  <p:extLst>
    <p:ext uri="{presentable-injector-v1}">
      <pres:layout xmlns:pres="https://presentable.dev/ppt/v1"
                   slide_type="..." spec_version="1" lib="..."/>
    </p:ext>
  </p:extLst>
</p:cSld>
```

Idempotency: re-injection finds layouts by `slide_type` annotation and replaces them in place. Layouts in a host master that lack our annotation are never touched.

## Auto-shrink

Every text-frame placeholder we inject sets `<a:bodyPr><a:normAutofit/></a:bodyPr>`. PowerPoint shrinks long text to fit at presentation render time. The populator emits an informational `WARN: text-fit likely shrunk on page N field X` line into `pptx-render-report.md` when a heuristic estimate (font metrics × placeholder rect × point size) predicts shrink will engage. Never halts on overflow. (Locked design choice — see `docs/superpowers/specs/2026-05-03-pptx-output-design.md` §6.5.)

## Slide size

PowerPoint-standard 16:9 — 13.33″ × 7.5″ (12,192,000 × 6,858,000 EMU). Intent specs are authored in 1920×1080 px coordinates from the HTML reference; the populator scales by `EMU_PER_PX = 6350` when emitting OOXML. Aspect ratio identical to the PDF; sizing PowerPoint-native.

## Font-size scaling (PPT_SIZE_SCALE)

Specs author every text size in CSS-derived `size_pt` — the same value the PDF pipeline renders. The injector applies a fixed scale of `1.0 / 1.5` at OOXML emit time (`pptx_injector.PPT_SIZE_SCALE`) to compensate for two engine differences:

1. OOXML default paragraph leading is ~1.2; HTML/CSS defaults to ~1.0.
2. macOS-installed Inter / Source Serif 4 render wider than Chromium's hinted web variants at the same px size.

Without compensation, a 54pt cover headline that fits two lines in PDF wraps to three in PPTX/Keynote and overflows the rect; with compensation it lays out at ~36pt visual parity to the PDF.

The scale is system-wide and applies uniformly to every `<a:rPr sz>` emission: cover-titles, headers, body copy, metadata labels, object-list children, and sub-shapes. It is **not** a per-spec or per-library concern — new template libraries inherit the rule automatically. Specs and `*.overrides.json` files must never pre-scale a `size_pt`. The `pres:bind` annotation written into each layout records the *emitted* (post-scale) value, so the populator sees what's actually on the layout.

If a future engine fix moves OOXML's defaults closer to CSS (or a different brand-font stack changes width metrics enough to matter), revisit the constant in one place — `pptx_injector.PPT_SIZE_SCALE` — never per-spec.

## Known platform quirks

(Populated as discovered during implementation. Each entry: which platform, what behavior, mitigation.)

- **PowerPoint text-fit auto-shrink fires on `display`-tier headlines.** When populated headlines push past the placeholder rect (close, mandate, cross-cutting-insight in particular), python-pptx logs `WARN: text-fit likely shrunk on page X field fields.headline`. This is the renderer's auto-shrink working as designed (`<a:normAutofit/>` is on every text-frame placeholder per spec); the rendered slide is correct but the text shrinks 1–2 sizes from the spec's nominal pt. Mitigation: keep `display` and `h1`-tier headlines under their declared `char_limit` so the warning doesn't fire. The warning is informational, not an error — exit code stays 0.
- **consulting-style-bold headlines are 30–42pt vs consulting-serious's 24pt.** Bigger declared sizes make the auto-shrink warning fire more often on long headlines, even when consulting-serious doesn't. Same mitigation — char_limit discipline.

### Open follow-ups

- **Phase 2 manual smoke (deferred).** `pptx_master_builder.py` ships verified end-to-end via the Python test harness (slide size, layout count, theme presence, embedded font parts, master placeholder count) on all three libraries. The full plan-prescribed smoke (open in PowerPoint and Google Slides; visually verify Theme Colors, Theme Fonts, slide size, and "New Slide" menu) requires a desktop environment and is queued as a manual sign-off step. Findings land here.
- **Phase 4 manual smoke (deferred).** `pptx_injector.py` ships verified end-to-end via the Python test harness (post-inject layout count, friendly name, `pres:layout` annotation round-trip, placeholder count matching spec, rId stability across re-inject, `LayoutNameCollision` halt on un-annotated name reuse, CLI exit codes) against a real master built by `pptx_master_builder`. The full plan-prescribed smoke (open in PowerPoint, "New Slide → Cover" creates an editable slide; long headline triggers auto-shrink) is desktop-only. Same deferral pattern as Phase 2.
- **Master placeholder geometry is hard-coded** in `pptx_master_builder._PLACEHOLDER_GEOM_PX` (px in 1920×1080 reference space), not yet driven from a manifest block. If a future library needs different footer/section-marker positions, extend `manifest.json` with a `pptx_master.placeholders` overrides map and resolve in `_install_master_placeholders`.
- **Phase 6 cover end-to-end smoke (deferred desktop check).** `tools/smoke_pptx.sh consulting-serious cover` is automated via `pptx_master_builder → pptx_injector → pptx_populator` and verified via python-pptx (slide present on the Cover layout with `pres:layout` annotation; footer / page number / formatted date baked in). Opening the resulting `deck.pptx` in PowerPoint and Google Slides — confirming fonts embed, theme colors render correctly, and the cover headline placeholder is editable — is queued as a manual sign-off step. Same deferral pattern as Phase 2 / Phase 4.

## OOXML spec citations

The implementation cites these ECMA-376 sections at every XML manipulation site:

- `<a:clrScheme>`: ECMA-376 part 1 §20.1.6
- `<a:schemeClr>`: §20.1.2.3.29
- `<a:srgbClr>`: §20.1.2.3.32
- `<a:latin>` typeface: §20.1.4.2.16
- `<p:ph>` placeholder: §19.3.1.36
- `<p:extLst>`: §19.2.1.12 (presentation-level), §19.3.1.20 (slide-level)
- `<p:embeddedFontLst>`: §19.2.1.10
- `<p:embeddedFont>`: §19.2.1.11
