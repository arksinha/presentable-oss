# Archetype Loader

Pure helper that reads validated archetype recipes from `archetypes/{id}.json` and resolves the active archetype for a given pitch via `presentations/{slug}/artifacts/.state.json`. See `specs/archetypes.md` for the archetype layer concept; this module is the read-side implementation.

## What it does

- `load_archetype(id)` — load `archetypes/{id}.json`, validate against `archetypes/_schema.json`, return the dict. Raises `FileNotFoundError` if the file is missing, `ValueError` (with a precise field pointer) on schema violation.
- `load_for_pitch(slug)` — read `presentations/{slug}/artifacts/.state.json`, look up its `archetype` key, return the validated archetype dict. Defaults to `client-proposal` if no `archetype` key is present (back-compat for in-flight pitches predating the archetype layer).
- `list_archetypes()` — return `[{id, name, description, audience, when_to_use}, ...]` for every authored archetype, sorted by id. Skips files starting with `_` (so `_schema.json` is excluded). Files that fail schema validation are skipped with a stderr warning rather than raising — `list` is best-effort and used by the Coordinator's intake menu, which should not crash if one archetype is malformed.

## What it does not do

- No LLM calls. No network. No subprocess.
- No mutation of archetype files or state files.
- No automatic pitch-slug detection — callers must pass the slug. (The Coordinator detects which pitch is active by inspecting `presentations/*/artifacts/.state.json` itself; this module does not duplicate that logic.)
- No caching. Every call re-reads from disk. The validators and agents are short-lived processes; caching adds no value and risks staleness across iterations.

## CLI

For interactive checks and use from agent prompts:

```bash
python3 .claude/skills/archetype_loader.py list
python3 .claude/skills/archetype_loader.py show <archetype-id>
python3 .claude/skills/archetype_loader.py for-pitch <pitch-slug>
```

`list` prints one line per archetype: `<id>  <name>  (<audience>)`. Suitable for surfacing in the Coordinator's archetype menu.

`show` dumps the full validated archetype JSON. Useful when an agent wants to inspect specific override keys.

`for-pitch` dumps `{id, pipeline}` for the active archetype of a named pitch. The agents' `Active archetype` blocks call this to discover which agents are in scope and what overrides apply.

## Failure modes and routing

- `archetypes/_schema.json` missing → loader raises `FileNotFoundError`. Route: setup error, surface to user.
- A specific archetype file is missing → loader raises `FileNotFoundError`. Route: the Coordinator should never have offered an archetype that isn't on disk; surface as a wiring bug.
- An archetype file fails schema validation → `load_archetype` raises `ValueError`; `list_archetypes` skips it with a stderr warning. Route: archetype author error.
- `presentations/{slug}/artifacts/.state.json` missing → `load_for_pitch` raises `FileNotFoundError`. Route: pitch was never set up; the Coordinator should run setup first.
- `.state.json` exists but has no `archetype` key → loader silently defaults to `client-proposal`. Intentional back-compat. The Coordinator's "detect state" logic should notice the absent key and offer to backfill.
