# pptx_byo_audit — methodology

Pre-flight audit for a user-supplied (BYO) `.pptx` master. Inspects the file without modifying it and emits a structured report. Halts on any halt-class issue routed to the user.

Companion to `pptx_master_builder.md` (which covers the default-mode generated master) and `pptx_style_mapper.md` (which runs after a passing audit). Lives at the head of the BYO branch of the PPTX subsystem.

```
presentations/{slug}/source/master.pptx  →  pptx_byo_audit.py  →  presentations/{slug}/artifacts/byo-audit-report.md
                                       ↓ (on pass)
                              pptx_style_mapper.py
```

Design rationale: `docs/superpowers/specs/2026-05-03-pptx-output-design.md §8.1`.

## Why audit, and why route to user not producer

The injector and populator assume a 16:9 master with a complete 12-slot theme and a major+minor font scheme. If those assumptions hold, the rest of the pipeline is straightforward; if they don't, no amount of producer cleverness can rescue the run. So the audit is a hard gate at the producer's input, not a soft warning the producer tries to fix. Failures route to the user because:

1. **Aspect ratio** — converting a 4:3 master to 16:9 is a layout decision the user owns. We refuse to silently letterbox.
2. **Missing theme / missing slots** — the master is structurally damaged; the user must repair it (or pick a different master).
3. **fsType=12 across the board** — license-restricted fonts cannot ship in the deck. The user either gets license clearance or removes the embed.

## Public API

| Symbol | Purpose |
|---|---|
| `audit_master(master_path, library_path)` | Runs every check and returns the structured report dict. The library path is captured in the report header but doesn't gate any current check. |
| `write_audit_report(report, out_path)` | Renders the report dict as markdown and writes it to disk. |

The report dict has shape:

```python
{
  "passed": bool,
  "checks": [{"id": ..., "status": "pass"|"fail"|"warn", "detail": ...}, ...],
  "errors": [...],     # subset where status == "fail"
  "warnings": [...],   # subset where status == "warn"
  "host_theme": {"colors": {slot: hex|None}, "fonts": {"major": str|None, "minor": str|None}},
  "master_path": str,
  "library_path": str,
}
```

`host_theme` is what the style mapper reads next.

## Checks

| id | What it enforces | Halt class | OOXML reference |
|---|---|---|---|
| `file_integrity` | python-pptx opens the file without raising. Run first; if this fails, the rest of the audit short-circuits without crashing. | yes | ECMA-376 part 1 §15 (package conformance) |
| `ratio` | `slide_width / slide_height` within ±0.5% of `16/9`. EMU values come straight off `<p:sldSz>`. | yes | ECMA-376 part 1 §19.2.1.39 (`sldSz`) |
| `theme_present` | The first slide master has a relationship of type `…/theme` and the target part has a non-trivially-sized blob containing the substring `theme`. | yes | ECMA-376 part 1 §20.1.6.9 (`<a:theme>`) |
| `twelve_color_slots` | `<a:clrScheme>` has all 12 children: `bg1, tx1, bg2, tx2, accent1..6, hlink, folHlink`. Each child is non-empty (carries an `<a:srgbClr val="...">` or `<a:sysClr val="..." lastClr="...">`). | yes | ECMA-376 part 1 §20.1.6 (`<a:clrScheme>`) |
| `font_scheme` | `<a:fontScheme>` contains both `<a:majorFont><a:latin typeface="X"/>` and `<a:minorFont><a:latin typeface="Y"/>` with non-empty typefaces. | yes | ECMA-376 part 1 §20.1.4.1.18 (`<a:fontScheme>`) |
| `fsType_embeddability` | Walk every `<p:embeddedFont>` in `presentation.xml`, follow the `<p:regular>` / `<p:bold>` / `<p:italic>` / `<p:boldItalic>` relationships to the underlying TTF, parse OS/2.fsType. Halts only if the master has at least one embedded font and **all** determinable fsType values equal 12 (no-embed). Pass with no embedded fonts is allowed but warned (recipient must have brand fonts installed). | conditional | ECMA-376 part 1 §19.2.1.10/11 (`embeddedFontLst`/`embeddedFont`); OFF (OpenFont Format) §6.5 (OS/2 table) |
| `single_master` | `len(prs.slide_masters)`. Warn-only if >1 — we always pick `slide_masters[0]`. | no | ECMA-376 part 1 §19.2.1.34 (`<p:sldMasterIdLst>`) |

## Color slot extraction

`_read_clr_scheme` walks `<a:themeElements>/<a:clrScheme>/<a:{slot}>` for each slot. Two encodings to handle:

- `<a:srgbClr val="HHHHHH"/>` — literal hex.
- `<a:sysClr val="windowText" lastClr="HHHHHH"/>` — system color with literal fallback (the standard `bg1`/`tx1` pattern). We prefer `lastClr`; if absent we fall back to `val`. (This is informational — the slot is still considered "populated" either way.)

Returns `{slot: hex_or_None}` for all 12 slots.

## fsType reading

`_read_fstype_from_ttf` parses the embedded TTF blob via `fontTools.ttLib.TTFont(BytesIO(blob))` and reads `tt["OS/2"].fsType`. The values per OFF §6.5:

| Bit | Meaning |
|---|---|
| 0 (val=0) | Installable embedding allowed |
| 4 | Preview/print embedding |
| 8 | Editable embedding |
| 12 (4+8 set) | No subsetting/embedding allowed (license-restricted) |

Builder's embed policy mirrors this: `pptx_master_builder._embed_fonts_in_presentation` skips `fsType=12`. The audit's `fsType_embeddability` check is the symmetric BYO-side gate.

## Markdown report layout

```
# BYO master audit report
- master: `presentations/{slug}/source/master.pptx`
- library: `templates/{lib}`
- result: **PASS** / **FAIL**

## Summary
- N/M passing, K warnings, J errors

## Checks
- [PASS] file_integrity: opened cleanly via python-pptx (master.pptx)
- [PASS] ratio: slide ratio 1.7778 within 0.50% of 16:9 (1.7778)
- ...

## Errors  (only when status == "fail")
- **id** — detail

## Warnings  (only when status == "warn")
- **id** — detail

## Host theme
Colors:
- `bg1` → `#FDFDFC`
- `tx1` → `#1A1A1A`
- ...

Fonts:
- major (`+mj-lt`) → `Source Serif 4`
- minor (`+mn-lt`) → `Inter`
```

The format mirrors `pre-render-report.md` and `post-render-report.md` so producers can chain the reports in one render-report.

## CLI

```bash
python3 .claude/skills/pptx_byo_audit.py \
    --master presentations/{slug}/source/master.pptx \
    --library consulting-serious \
    [--out presentations/{slug}/artifacts/byo-audit-report.md]
```

Exit codes:

| Code | Meaning |
|---|---|
| 0 | Audit passed (warnings allowed) |
| 2 | Config / IO error (master missing, library missing) |
| 3 | One or more halt-class checks failed |

## Tests

`python3 .claude/skills/test_pptx_byo_audit.py` builds synthetic fixtures via `pptx_master_builder.build_master`, then mutates each to produce the bad cases:

- `byo-clean.pptx` — generated CS master, full theme, full fonts, 16:9. Passes everything.
- `byo-4x3.pptx` — slide size mutated to 9144000×6858000 EMU. Fails `ratio`.
- `byo-missing-accent6.pptx` — theme XML mutated to drop `<a:accent6>...</a:accent6>`. Fails `twelve_color_slots`.
- `byo-no-fontscheme.pptx` — theme XML mutated to drop `<a:fontScheme>...`. Fails `font_scheme`.
- `byo-no-fonts.pptx` — `ppt/fonts/` parts dropped, embeddedFontLst stripped. Passes with `fsType_embeddability` warning.
- `byo-fsType12.pptx` — embedded TTFs rewritten with `OS/2.fsType=12`. Fails `fsType_embeddability`.
- `byo-corrupt.pptx` — truncated zip header. Fails `file_integrity`; downstream checks short-circuit cleanly.

Plus the cross-library smoke (clean masters from all three libraries pass audit) and CLI exit-code tests (missing master, bad library, clean, bad ratio).
