# pptx_master_builder — methodology

Builds a theme-only `.pptx` from a template library's `manifest.json`. The output is the canvas the layout injector decorates with named layouts in a later phase. No LLM calls; deterministic, testable Python.

## Inputs

- `templates/{library}/manifest.json` — supplies `tokens.color`, `tokens.font.heading|body`, `theme_mapping`, and `tokens.size_pt.metadata` for placeholder typography.
- `templates/{library}/assets/fonts/*.{ttf,otf,woff2}` — optional brand font binaries; `.woff2` is decompressed to TTF in memory before embedding.

## Outputs

A standalone `.pptx` containing:

| Part | Source |
|---|---|
| `ppt/presentation.xml` | python-pptx default, with slide size patched to 12,192,000×6,858,000 EMU (13.33×7.5″ 16:9) and a `<p:embeddedFontLst>` block inserted after `<p:notesSz>` |
| `ppt/theme/theme1.xml` | Generated from `build_theme_xml(manifest)` — 12-slot `<a:clrScheme>` from `theme_mapping`, `<a:fontScheme>` driven by `tokens.font.heading|body`, default `<a:fmtScheme>` |
| `ppt/slideMasters/slideMaster1.xml` | python-pptx default, with the bundled 5 placeholders stripped and 4 of ours installed (footer, date, page-number, section-marker) |
| `ppt/slideLayouts/slideLayout7.xml` | The bundled "Blank" layout (renamed by python-pptx index — last surviving rId after pruning) |
| `ppt/fonts/font{1..N}.fntdata` | One part per embeddable font binary (fsType ∈ {0, 4, 8}); `application/x-fontdata` content type |

## Public API

| Symbol | Purpose |
|---|---|
| `build_master(library_path, out_path)` | Full pipeline: load manifest, patch theme, prune layouts, embed fonts, install placeholders, save. |
| `build_theme_xml(manifest)` | Returns the `theme1.xml` text from manifest tokens + theme_mapping. Pure function; testable without I/O. |
| `_load_library_fonts(library_path)` | Inventories `.ttf`/`.otf`/`.woff2` under `assets/fonts/`. Returns dicts with `path`, `family`, `fsType`, `blob` (TTF bytes; woff2 decompressed via fontTools). |
| `_resolve_theme_slot(slot, manifest)` | Returns 6-char uppercase hex for one of the 12 theme slots, applying `theme_mapping` rules and falling back to safe defaults. |
| `_replace_theme_xml(master, theme_xml)` | Overwrites the theme part's blob via the master's relationships. |
| `_prune_layouts_to_blank(master)` | Drops every non-Blank layout (relationship + `<p:sldLayoutId>`) so the master ships exactly one minimal layout for the injector to extend. |
| `_embed_fonts_in_presentation(prs, fonts)` | Writes font parts and the `<p:embeddedFontLst>` markup. Skips fonts with `fsType` outside {0, 4, 8}. |
| `_install_master_placeholders(master, manifest)` | Strips bundled placeholders and installs the four spec-required ones (idx 15–18). |

## CLI

```bash
python3 .claude/skills/pptx_master_builder.py \
    --library consulting-serious \
    --out presentations/{slug}/artifacts/master-default.pptx
```

Exit codes: 0 on success, 2 when the library directory is missing.

## Theme slot resolution

`build_theme_xml` walks `THEME_COLOR_SLOTS` in OOXML's required order. For each slot it consults `manifest.theme_mapping[slot]`:

1. `{ "from_token": "<name>" }` — looks up `manifest.tokens.color[<name>]`.
2. `{ "derive": "mid-grey" }` — returns `808080` (extend this list as new derivations are added).
3. Missing entry — falls back to a safe default (`bg1=FFFFFF`, `tx1=1A1A1A`, etc.).

`bg1` and `tx1` are written as `<a:sysClr val="window|windowText" lastClr="…"/>` so the file uses OS theme colors when opened on a foreign machine, with our literal as the rendering fallback. All other slots use `<a:srgbClr/>` for explicit literals.

## Embedded font policy

- Source fonts can be `.ttf`, `.otf`, or `.woff2`. WOFF2 binaries are decompressed to plain TTF in memory using `fontTools.ttLib.TTFont(...).save(buf)` after clearing `tt.flavor`. PowerPoint's `<p:embeddedFont>` only accepts uncompressed TTF/OTF.
- Font is embedded only when `OS/2.fsType` permits: 0 (installable), 4 (preview/print), or 8 (editable). `fsType = 12` (no-embed) and unknown / read-error cases are skipped silently. Inter (fsType=0) and Source Serif 4 (fsType=0) both qualify.
- Each binary is added as a single `<p:embeddedFont>` with the family name in `<p:font typeface=…/>` and the binary referenced from `<p:regular>`. Italic / bold variants are still embedded — Office reads them by family name regardless of which slot they occupy in the markup.
- The `<p:embeddedFontLst>` is inserted after `<p:notesSz>` to satisfy the ECMA-376 schema element ordering.

## Master placeholder geometry

The four installed placeholders use `1920×1080` reference px, converted to EMU via `pptx_oxml.px_to_emu`:

| Name | `ph_type` | `idx` | x | y | w | h |
|---|---|---:|---:|---:|---:|---:|
| Footer | `ftr` | 15 | 120 | 1040 | 900 | 30 |
| Date | `dt` | 17 | 900 | 1040 | 120 | 30 |
| Page number | `sldNum` | 16 | 1740 | 1040 | 120 | 30 |
| Section marker | `body` | 18 | 120 | 64 | 600 | 24 |

Section-marker uses `body` because OOXML has no first-class "header" placeholder — it's distinguished from any future content placeholder by its idx and the `Section Marker Placeholder` name.

All four use the body font (`+mn-lt`) and the `tx2` scheme color (which our theme maps to `ink-muted`), matching the rendered PDF footer color discipline.

## OOXML spec citations

- `<a:theme>`: ECMA-376 part 1 §20.1.6.9
- `<a:clrScheme>`: ECMA-376 part 1 §20.1.6
- `<a:fontScheme>`: ECMA-376 part 1 §20.1.4.1.18
- `<p:embeddedFontLst>`: ECMA-376 part 1 §19.2.1.10
- `<p:embeddedFont>`: ECMA-376 part 1 §19.2.1.11
- `<p:sldLayoutIdLst>`: ECMA-376 part 1 §19.3.1.41
- `<p:ph>` placeholder: ECMA-376 part 1 §19.3.1.36
- Font part content type `application/x-fontdata`: ECMA-376 part 1 §13.3.5

## Tests

`python3 .claude/skills/test_pptx_master_builder.py` — exits 0 on all-pass, 1 on any failure.

The test harness covers:

- `build_theme_xml` against the real `consulting-serious` manifest (theme name, 12 slots, accent1 hex, font scheme typefaces).
- `_load_library_fonts` returns the expected dict shape and a non-empty inventory.
- `build_master` writes a file that python-pptx can re-open with the right slide size, embedded font parts, exactly one Blank layout, and four named master placeholders.

The cross-library smoke (consulting-serious, consulting-style-bold, consulting-style-bold) is currently a manual CLI invocation — see the bottom of this doc.

## Manual smoke (Phase 2 sign-off)

```bash
python3 .claude/skills/pptx_master_builder.py --library consulting-serious --out /tmp/cs-master.pptx
python3 .claude/skills/pptx_master_builder.py --library consulting-style-bold       --out /tmp/wissen-master.pptx
python3 .claude/skills/pptx_master_builder.py --library consulting-style-bold  --out /tmp/wissen-bold-master.pptx
```

Open each in PowerPoint and Google Slides to confirm:

- Format → Theme Colors lists the manifest-derived palette.
- Format → Theme Fonts lists the manifest-derived heading and body families.
- Slide size is 13.33×7.5″ (16:9).
- New Slide menu shows only "Blank".

Document any platform-specific quirks (e.g. Google Slides re-mapping accent slots, or PowerPoint's font-substitution dialog firing for fsType-restricted fonts) in `specs/pptx-renderer.md` under "Known platform quirks".
