"""Archetype loader.

Pure helper that reads validated archetype recipes from `archetypes/{id}.json`
and resolves the active archetype for a given pitch via `artifacts/{slug}/.state.json`.

No LLM calls. No side effects beyond filesystem reads. Used by:
  - the Coordinator (lists archetypes for the intake menu)
  - the pre-render and post-render validators (look up active archetype to apply
    overlays for a given content.json)
  - any agent that needs to read its `pipeline.overrides` block

CLI:
    python3 .claude/skills/archetype_loader.py list
    python3 .claude/skills/archetype_loader.py show <archetype-id>
    python3 .claude/skills/archetype_loader.py for-pitch <pitch-slug>
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import jsonschema

ARCHETYPES_DIR = "archetypes"
SCHEMA_FILENAME = "_schema.json"
DEFAULT_ARCHETYPE = "client-proposal"


def _archetypes_root(repo_root: str) -> Path:
    return Path(repo_root) / ARCHETYPES_DIR


def _load_schema(repo_root: str) -> dict:
    schema_path = _archetypes_root(repo_root) / SCHEMA_FILENAME
    with schema_path.open() as fh:
        return json.load(fh)


def load_archetype(archetype_id: str, repo_root: str = ".") -> dict:
    """Load and validate `archetypes/{id}.json`.

    Raises FileNotFoundError if the file does not exist.
    Raises ValueError (wrapping jsonschema.ValidationError) if the file fails
    schema validation, with a precise pointer to the offending field.
    """
    path = _archetypes_root(repo_root) / f"{archetype_id}.json"
    if not path.exists():
        raise FileNotFoundError(f"archetype file not found: {path}")
    with path.open() as fh:
        data = json.load(fh)
    schema = _load_schema(repo_root)
    try:
        jsonschema.validate(data, schema)
    except jsonschema.ValidationError as e:
        loc = "/".join(str(p) for p in e.absolute_path) or "<root>"
        raise ValueError(f"archetype {archetype_id} failed schema validation at {loc}: {e.message}") from e
    if data["id"] != archetype_id:
        raise ValueError(
            f"archetype id mismatch: filename={archetype_id} but data.id={data['id']!r}"
        )
    return data


def load_for_pitch(pitch_slug: str, repo_root: str = ".") -> dict:
    """Resolve the active archetype for a pitch.

    Reads `artifacts/{slug}/.state.json`, looks up its `archetype` key, and
    returns the validated archetype dict. If `.state.json` exists but has no
    `archetype` key (legacy in-flight pitch), defaults to `client-proposal`.

    Raises FileNotFoundError if `.state.json` itself is missing.
    """
    state_path = Path(repo_root) / "artifacts" / pitch_slug / ".state.json"
    if not state_path.exists():
        raise FileNotFoundError(f"pitch state not found: {state_path}")
    with state_path.open() as fh:
        state = json.load(fh)
    archetype_id = state.get("archetype", DEFAULT_ARCHETYPE)
    return load_archetype(archetype_id, repo_root)


def list_archetypes(repo_root: str = ".") -> list[dict[str, Any]]:
    """Return a summary of every authored archetype, sorted by id.

    Each entry contains `id`, `name`, `description`, `audience`, and `when_to_use`
    (truncated to first 3). Files starting with `_` are skipped (e.g., `_schema.json`).
    Files that fail schema validation are skipped with a warning to stderr.
    """
    out: list[dict[str, Any]] = []
    root = _archetypes_root(repo_root)
    if not root.exists():
        return out
    for path in sorted(root.glob("*.json")):
        if path.name.startswith("_"):
            continue
        archetype_id = path.stem
        try:
            arc = load_archetype(archetype_id, repo_root)
        except (ValueError, FileNotFoundError) as e:
            print(f"warning: skipping {path.name}: {e}", file=sys.stderr)
            continue
        out.append({
            "id": arc["id"],
            "name": arc["name"],
            "description": arc["description"],
            "audience": arc["audience"],
            "when_to_use": arc.get("when_to_use", [])[:3],
        })
    return out


def _cli(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    cmd = argv[1]
    if cmd == "list":
        for a in list_archetypes("."):
            print(f"  {a['id']:24s} {a['name']:32s} ({a['audience']})")
        return 0
    if cmd == "show":
        if len(argv) < 3:
            print("usage: show <archetype-id>", file=sys.stderr)
            return 2
        print(json.dumps(load_archetype(argv[2], "."), indent=2))
        return 0
    if cmd == "for-pitch":
        if len(argv) < 3:
            print("usage: for-pitch <pitch-slug>", file=sys.stderr)
            return 2
        arc = load_for_pitch(argv[2], ".")
        print(json.dumps({"id": arc["id"], "pipeline": arc["pipeline"]}, indent=2))
        return 0
    print(f"unknown command: {cmd}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(_cli(sys.argv))
