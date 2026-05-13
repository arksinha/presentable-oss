# ascii_preview skill

Companion methodology to `ascii_preview.py`. The Python module is
mechanical; this document is the contract.

## When to invoke

- **Architect, Move 6.** After writing `outline.json`, walking the
  user through the spine slide-by-slide. Mode: `skeleton`.
- **Coordinator, copy-polish gate.** After Writer completes, walking
  the user through drafted copy slide-by-slide. Mode: `filled`.

Do not invoke from any other agent. The skill is read-only and makes
no decisions.

## Output contract

See `specs/ascii-preview.md` for the canonical contract. Summary:

- 80-col box; `--width` overrides
- Unicode box-drawing by default; `--ascii` falls back to `+ - |`
- Exit code 2 on input/IO failures; exit code 3 on manifest contract
  violation; exit code 0 on success

## Failure modes

- Slide_type not declared in the active library's manifest →
  `ManifestContractError`. Surface to user, route to Architect.
- Required field missing in `content.json` (filled mode) →
  `ManifestContractError`. Surface to user, route to Writer.
- `outline.json` page_number not found → exit 2 with stderr message.

## What this skill does NOT do

- It does not parse `outline.md` directly.
- It does not validate copy length or specificity (pre-render
  validator's job).
- It does not modify any artifact.
