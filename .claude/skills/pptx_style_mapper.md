# pptx_style_mapper — methodology

Proposes a mapping from a library's manifest tokens (`tokens.color`, `tokens.font`) to a host master's theme slots (`bg1..accent6..folHlink`, `+mj-lt`, `+mn-lt`), gets the user to confirm or override, and persists the result so the injector can resolve in BYO mode.

Companion to `pptx_byo_audit.md` (which validates the host master is mappable) and `pptx_injector.md` (which consumes the saved mapping). Lives between them on the BYO branch:

```
audit_master    →    propose_mapping    →    prompt_for_confirmation    →    style-mapping.json
                          ↑                        ↓                            ↓
                  manifest.tokens          user accept/edit/cancel     pptx_injector (BYO mode)
```

Design rationale: `docs/superpowers/specs/2026-05-03-pptx-output-design.md §8.2`.

## Public API

| Symbol | Purpose |
|---|---|
| `_color_to_lab(hex)` | sRGB hex → CIE Lab (D65). Pure-Python: hex → linear sRGB → XYZ → Lab. |
| `_delta_e(lab1, lab2)` | CIE76 Euclidean distance in Lab. |
| `_classify_font_kind(family)` | Heuristic substring match → "serif" / "sans" / "mono" / "display". Default for unknowns is "sans". |
| `propose_mapping(manifest_tokens, host_theme)` | Returns one row per manifest token with `best_match`, `confidence`, `delta_e`, `host_value`, `token_value`. |
| `format_proposal_table(rows)` | Renders the proposal as plain text the CLI can print. |
| `prompt_for_confirmation(rows, input_fn=None, output_fn=None)` | Interactive accept / edit / cancel loop. Tests inject a stubbed `input_fn`. |
| `save_mapping(rows, out_path)` / `load_mapping(in_path)` | JSON persistence. |
| `propose_for_master(library_path, master_path)` | Convenience: audit + propose in one call. Returns `(audit_report, rows)`. |

## Color matching

Each manifest color token is converted to Lab. We pre-compute Lab for every populated host theme slot (12 slots when audit passed). For each token we compute ΔE76 to every host slot, sort ascending, and pick the closest.

**Tie-breaks (within 1.0 ΔE of the literal closest):**

| Token | Role hint | Behavior |
|---|---|---|
| `ink` | `tx1` | Prefer `tx1` over an equally-close accent slot. |
| `ink-muted` | `tx2` | Prefer `tx2`. |
| `bg` | `bg1` | Prefer `bg1`. |
| `accent-tint` | `bg2` | Prefer `bg2`. |
| `accent` | `accent1` | Prefer `accent1`. |
| `accent-dark` | `accent2` | Prefer `accent2`. |
| `warm` | `accent3` | Prefer `accent3`. |
| `rule` | `near-grey` | Prefer the closest **near-grey** accent (within 5 ΔE of `#888`) **only if** it's within 1.0 ΔE of the literal closest. Otherwise the literal closest is correct (e.g. a host with `accent4=#d4d4d4` light grey is a better match than `accent6=#888888` mid-grey for `rule=#d4d4d4`). |

The role hint is a **soft** preference, not a hard rule. If the literal closest is far better than the role-hint slot, the literal wins. This matters when host themes don't align with our defaults (e.g. a brand whose `tx1` is mid-grey rather than near-black).

## Confidence buckets

Computed from ΔE76:

| Bucket | Range | Meaning |
|---|---|---|
| `exact` | `0 ≤ ΔE < 2` | Within JND (just-noticeable-difference). Effectively the same color. |
| `close` | `2 ≤ ΔE < 8` | Visibly different but in the same family. Acceptable for branding. |
| `approximate` | `8 ≤ ΔE < 20` | Different but related. User probably wants to verify. |
| `no-match` | `ΔE ≥ 20` | Bad match. Likely worth a manual override. |

CIE76 is the simplest perceptual delta; CIEDE2000 is more accurate (respects how chroma differences shift perceived distance) but adds complexity for no measurable benefit at our threshold granularity. v2 may upgrade.

## Font matching

For each manifest font token (`heading`, `body`, `metadata`):

1. Compute the manifest font's **kind** via `_classify_font_kind` (substring-match against family-name hints).
2. Pick the host slot:
   - `heading` → `+mj-lt` (host's major / latin)
   - `body`, `metadata` → `+mn-lt` (host's minor / latin)
3. Compare host font's kind to manifest kind:
   - Same kind → confidence `kind-match`.
   - Different kind → confidence `kind-mismatch` (still proposed; user can override).
   - Host font missing → confidence `no-match`.

Fontkind hints (substring-matched, case-insensitive):

| Kind | Examples |
|---|---|
| serif | "Source Serif", "Georgia", "Times", "Garamond", "Minion", "Didot", "Baskerville", "Playfair", "Merriweather", "Lora", "Fraunces", "Caslon", "Bodoni", "Cambria", or any name containing "serif". |
| sans | "Inter", "Helvetica", "Arial", "Söhne", "Roboto", "IBM Plex Sans", "Open Sans", "Noto Sans", "Calibri", "Segoe", "Verdana", "Tahoma", "Lato", "Nunito", "Work Sans", "Manrope", or any name containing "sans". |
| mono | "Mono", "Courier", "Consolas", "Menlo", "Monaco", "Fira Code", "Source Code", "IBM Plex Mono", "JetBrains". |
| display | "Display" (the literal word), "Decorative", "Script", "Blackletter", "Fraktur". |

Order of evaluation: mono → serif → sans → display → fallback (`sans`). Mono first so e.g. "DejaVu Sans Mono" doesn't classify as sans.

Optional fontTools-based lookup of OS/2 family-class metadata is a v2 enhancement; v1 relies on names because we don't always have the font binary at hand.

## Interactive prompt

`prompt_for_confirmation` accepts:
- `accept` / `a` / `yes` / `y` → return `("accept", rows)`.
- `cancel` / `c` / `no` / `n` / `quit` / `q` / EOF → return `("cancel", rows)`.
- `edit` / `e` → enter the per-row override loop.

In the edit loop the user types `<idx> <new_value>` to override a row's `best_match`; `done` returns to the top-level prompt with the edited rows. Any overridden row gets `confidence = "user-override"` so the persisted JSON shows which rows were touched manually.

For testability the prompt accepts an injected `input_fn` (defaults to built-in `input`). Tests stub a generator that yields canned responses then raises `EOFError` on exhaustion.

## Persistence

Saved JSON shape mirrors the in-memory rows exactly. `style-mapping.json` is human-readable, diff-friendly, and re-loaded verbatim on the next run. Diffing two `style-mapping.json` files shows precisely which brand decision changed between renders.

## CLI

```bash
python3 .claude/skills/pptx_style_mapper.py \
    --library consulting-style-bold \
    --master presentations/{slug}/source/master.pptx \
    [--out presentations/{slug}/artifacts/style-mapping.json] \
    [--remap]
```

| Flag | Behavior |
|---|---|
| (default) | If `--out` exists, load it and exit 0. Otherwise audit + propose + prompt + save. |
| `--remap` | Ignore existing mapping; re-audit, re-propose, re-prompt. |

Exit codes:

| Code | Meaning |
|---|---|
| 0 | Mapping saved (or already existed and no `--remap`). |
| 2 | Config / IO error (missing master, missing library, audit failed). |
| 3 | User cancelled. |

## Tests

`python3 .claude/skills/test_pptx_style_mapper.py`. Coverage:

- `_color_to_lab`: black/white/mid-grey/red landmark values; `#`-prefix tolerance; case insensitivity; invalid input raises.
- `_delta_e`: identity is 0; symmetry; black-white = 100.
- `_classify_font_kind`: every category landmark (Inter→sans, Source Serif 4→serif, Georgia→serif, JetBrains Mono→mono, ...); fallback for unknowns.
- `propose_mapping`:
  - **Identity case** (host theme matches CS exactly): every canonical-role token (`ink`, `ink-muted`, `bg`, `accent`, `accent-dark`, `warm`, `rule`) lands at confidence `exact`. Tokens with no exact host slot (`paper`, `ink-on-dark-muted`) land at `close`/`approximate`.
  - **ClientCo case** (synthetic red/yellow brand): role hints survive, font kind-mismatch surfaces correctly.
- `_bucket_confidence`: every threshold edge.
- `format_proposal_table`: contains "Mapping proposal", lists all rows, includes accept/edit/cancel hint.
- `prompt_for_confirmation`: accept, cancel, EOF, unrecognized-then-accept, edit-then-accept all behave correctly with stubbed input.
- `save_mapping`/`load_mapping`: round-trip; nested directories auto-created.
- `propose_for_master`: end-to-end against a generated CS master (audit passes, mapping produced).
- CLI: missing master/library → 2; existing-no-remap short-circuit → 0; accept → 0 + file; cancel → 3; `--remap` re-prompts.
