#!/usr/bin/env python3
"""
pre-render-validator — deterministic content-level checks on content.json
before HTML generation. Invoked by the Producer agent; halts the pipeline
when any error-severity finding is emitted.

All checks are computable — no AI judgment. Per spec at
specs/pre-render-validator.md.

Usage:
    python3 .claude/skills/pre_render_validator.py \
        --content artifacts/content.json \
        --library consulting-style-bold \
        --out-json artifacts/pre-render-report.json \
        --out-md artifacts/pre-render-report.md

Exit codes:
    0 — passed (no error-severity findings; warnings OK)
    2 — config / IO error (bad paths, malformed JSON, missing manifest)
    3 — one or more error-severity findings
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
TEMPLATES_ROOT = REPO_ROOT / "templates"
VOICE_GUIDE_PATH = REPO_ROOT / "specs" / "voice-guide.md"

# Routing — per specs/pre-render-validator.md. C4 splits: missing required
# field is a Writer issue; an unknown slide_type means the Architect picked
# something that doesn't exist in the manifest.
ROUTE = {
    "C1": "Writer",
    "C2": "Writer",
    "C3": "Writer",
    "C4_missing_field": "Writer",
    "C4_unknown_slide_type": "Architect",
    "C5": "Writer",
    "C6": "Writer",
    "C7": "Writer",
    "C8": "Producer",
    "C9": "Architect",
    "C10": "Architect",  # required-sequence violation per active archetype
    "T1": "Writer",      # table cell type wrong (must be number/string/null)
    "T2": "Writer",      # table row width != header width
    "T3": "Writer",      # table caption missing provenance tag on requires_evidence page
    "I1": "Writer",      # image src missing or unresolvable
    "I2": "Writer",      # image alt text empty or too short
    "I3": "Writer",      # image caption missing provenance tag on requires_evidence page
    "C11": "Writer",     # typed field not natively renderable as PPTX
}

PROVENANCE_TAG_RE = re.compile(
    r"\[(user-stated|user-inferred|user-gut|from-file:[^\]]+|from-web:[^\]]+)\]\s*$"
)

HEDGE_WORDS = {"often", "typically", "generally", "may", "might", "could"}
HEDGE_PHRASES = ["in many cases", "perhaps", "arguably"]


# ---------------------------------------------------------------------------
# Loaders
# ---------------------------------------------------------------------------

def load_banned_words(path: Path) -> list[str]:
    """Parse voice-guide.md's fenced code block under `## Banned hype words`."""
    text = path.read_text(encoding="utf-8")
    m = re.search(r"##\s*Banned hype words.*?```\n(.*?)```", text, re.DOTALL)
    if not m:
        return []
    words: list[str] = []
    for raw in m.group(1).splitlines():
        line = raw.strip()
        # Strip parenthetical commentary like "(verb or noun — …)"
        line = re.sub(r"\s*\(.*$", "", line).strip()
        if not line:
            continue
        words.append(line.lower())
    return words


def walk_text_fields(fields: dict) -> list[tuple[str, str]]:
    """Yield (dotted.field.path, text) for every string leaf inside fields."""
    out: list[tuple[str, str]] = []
    for fname, val in fields.items():
        if isinstance(val, str):
            out.append((fname, val))
        elif isinstance(val, list):
            for i, item in enumerate(val):
                if isinstance(item, str):
                    out.append((f"{fname}[{i}]", item))
                elif isinstance(item, dict):
                    for sk, sv in item.items():
                        if isinstance(sv, str):
                            out.append((f"{fname}[{i}].{sk}", sv))
                        elif isinstance(sv, list):
                            for j, x in enumerate(sv):
                                if isinstance(x, str):
                                    out.append((f"{fname}[{i}].{sk}[{j}]", x))
    return out


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------

def finding(check, severity, page, field, message, route):
    return {
        "check": check, "severity": severity, "page": page,
        "field": field, "message": message, "routes_to": route,
    }


def check_meta(content: dict) -> list[dict]:
    """C8 — footer/confidentiality meta required."""
    findings: list[dict] = []
    meta = content.get("meta") or {}
    for req in ("client_name", "deck_date", "confidentiality"):
        if not meta.get(req):
            findings.append(finding(
                "C8", "error", 0, f"meta.{req}",
                f"meta is missing required field '{req}'", ROUTE["C8"],
            ))
    return findings


def check_library(content: dict, manifest: dict) -> list[dict]:
    """C9 — manifest/content.json library consistency."""
    findings: list[dict] = []
    declared = content.get("library")
    manifest_name = manifest.get("name")
    if declared and manifest_name and declared != manifest_name:
        findings.append(finding(
            "C9", "error", 0, "library",
            f"content.json library '{declared}' does not match "
            f"manifest name '{manifest_name}'",
            ROUTE["C9"],
        ))
    if not manifest.get("version"):
        findings.append(finding(
            "C9", "warning", 0, "manifest.version",
            "manifest has no version declared; compatibility unknown",
            ROUTE["C9"],
        ))
    return findings


def check_required_fields(page: dict, slide_types: dict) -> list[dict]:
    """C4 — every required field per manifest contract is present + non-empty."""
    findings: list[dict] = []
    pn = page["page_number"]
    stype = page["slide_type"]
    if stype not in slide_types:
        findings.append(finding(
            "C4", "error", pn, "slide_type",
            f"slide_type '{stype}' not declared in manifest",
            ROUTE["C4_unknown_slide_type"],
        ))
        return findings
    contract = slide_types[stype]["field_contract"]
    fields = page.get("fields") or {}
    for fname, spec in contract.items():
        if not spec.get("required"):
            continue
        val = fields.get(fname)
        missing = (
            val is None
            or (isinstance(val, str) and not val.strip())
            or (isinstance(val, list) and len(val) == 0)
        )
        if missing:
            findings.append(finding(
                "C4", "error", pn, fname,
                f"page {pn} ({stype}): required field '{fname}' missing or empty",
                ROUTE["C4_missing_field"],
            ))
    return findings


def check_headline(page: dict, contract: dict) -> list[dict]:
    """C1 + C2 — headline present + within char_limit."""
    findings: list[dict] = []
    if "headline" not in contract:
        return findings
    pn = page["page_number"]
    stype = page["slide_type"]
    fields = page.get("fields") or {}
    val = (fields.get("headline") or "").strip()
    if not val:
        # C4 already flags missing required; C1 catches declared-but-empty.
        if contract["headline"].get("required"):
            return findings  # C4 handles it
        findings.append(finding(
            "C1", "error", pn, "headline",
            f"page {pn} ({stype}): headline present in contract but empty",
            ROUTE["C1"],
        ))
        return findings
    limit = contract["headline"].get("char_limit", 80)
    if len(val) > limit:
        findings.append(finding(
            "C2", "error", pn, "headline",
            f"page {pn} ({stype}): headline {len(val)} chars exceeds char_limit {limit}",
            ROUTE["C2"],
        ))
    return findings


def check_word_and_char_limits(page: dict, contract: dict) -> list[dict]:
    """C3 — word_limit enforcement on body-ish fields; also char_limit for
    non-headline string fields (sub-fields included)."""
    findings: list[dict] = []
    pn = page["page_number"]
    stype = page["slide_type"]
    fields = page.get("fields") or {}
    for fname, spec in contract.items():
        if fname == "headline":
            continue  # handled separately
        val = fields.get(fname)
        if val is None:
            continue
        _check_field_limits(fname, val, spec, pn, stype, findings)
    return findings


def _check_field_limits(fname, val, spec, pn, stype, findings):
    """Recursive helper for flat fields and object_list sub-fields."""
    ftype = spec.get("type")
    word_limit = spec.get("word_limit")
    char_limit = spec.get("char_limit")
    if ftype == "object_list" and isinstance(val, list):
        sub_fields = spec.get("sub_fields") or {}
        for i, item in enumerate(val):
            if not isinstance(item, dict):
                continue
            for sk, sv in item.items():
                if sk in sub_fields:
                    _check_field_limits(
                        f"{fname}[{i}].{sk}", sv, sub_fields[sk], pn, stype, findings,
                    )
        return
    if ftype == "string_list" and isinstance(val, list):
        for i, s in enumerate(val):
            if isinstance(s, str) and char_limit and len(s) > char_limit:
                findings.append(finding(
                    "C2", "error", pn, f"{fname}[{i}]",
                    f"page {pn} ({stype}): {fname}[{i}] {len(s)} chars "
                    f"exceeds char_limit {char_limit}",
                    ROUTE["C2"],
                ))
        return
    if isinstance(val, str):
        if word_limit:
            words = len(val.split())
            if words > word_limit:
                findings.append(finding(
                    "C3", "error", pn, fname,
                    f"page {pn} ({stype}): {fname} {words} words "
                    f"exceeds word_limit {word_limit}",
                    ROUTE["C3"],
                ))
        if char_limit and len(val) > char_limit:
            findings.append(finding(
                "C2", "error", pn, fname,
                f"page {pn} ({stype}): {fname} {len(val)} chars "
                f"exceeds char_limit {char_limit}",
                ROUTE["C2"],
            ))


def check_evidence(page: dict, slide_types: dict) -> list[dict]:
    """C5 — pages with requires_evidence have non-empty evidence array
    with provenance-tagged citations."""
    findings: list[dict] = []
    pn = page["page_number"]
    stype = page["slide_type"]
    if stype not in slide_types:
        return findings
    if not slide_types[stype].get("requires_evidence"):
        return findings
    evidence = page.get("evidence") or []
    if not evidence:
        findings.append(finding(
            "C5", "error", pn, "evidence",
            f"page {pn} ({stype}): requires_evidence is true but evidence array is empty",
            ROUTE["C5"],
        ))
        return findings
    # Provenance tag format is defined canonically in specs/provenance-format.md.
    # Any change to the five tag types or their internal shape must update both
    # that spec and this regex in the same commit. Do not add a tag type here
    # without updating the spec.
    tag_re = re.compile(
        r"\[(user-stated|user-inferred|user-gut|from-file:[^\]]+|from-web:[^\]]+)\]",
        re.IGNORECASE,
    )
    for i, ev in enumerate(evidence):
        if not isinstance(ev, dict):
            continue
        citation = ev.get("citation", "")
        if not tag_re.search(citation):
            findings.append(finding(
                "C5", "error", pn, f"evidence[{i}].citation",
                f"page {pn}: evidence[{i}] citation does not match "
                f"provenance-tag format: {citation[:60]!r}",
                ROUTE["C5"],
            ))
        elif "[user-gut]" in citation.lower():
            findings.append(finding(
                "C5", "warning", pn, f"evidence[{i}].citation",
                f"page {pn}: evidence[{i}] uses [user-gut] — soft provenance",
                ROUTE["C5"],
            ))
    return findings


def check_banned_words(page: dict, banned: list[str]) -> list[dict]:
    """C6 — case-insensitive scan against banned list."""
    findings: list[dict] = []
    pn = page["page_number"]
    fields = page.get("fields") or {}
    # Build once per page
    for fname, text in walk_text_fields(fields):
        lower = text.lower()
        for w in banned:
            # Use word-boundary tokens; treat hyphens as part of token
            pattern = r"(?<![\w-])" + re.escape(w) + r"(?![\w-])"
            if re.search(pattern, lower):
                findings.append(finding(
                    "C6", "error", pn, fname,
                    f"page {pn}: banned hype word '{w}' in {fname}",
                    ROUTE["C6"],
                ))
                break  # one hit per field is enough — avoid flooding
    return findings


def check_specificity(page: dict, slide_types: dict) -> list[dict]:
    """C7 — requires_specificity pages contain a number or proper noun.
    Heuristic; warning-severity to avoid blocking on false positives."""
    findings: list[dict] = []
    pn = page["page_number"]
    stype = page["slide_type"]
    if stype not in slide_types:
        return findings
    if not slide_types[stype].get("requires_specificity"):
        return findings
    fields = page.get("fields") or {}
    body_text = " ".join(t for _, t in walk_text_fields(fields))
    has_digit = bool(re.search(r"\d", body_text))
    has_currency_or_pct = bool(re.search(r"[\$£€]|%", body_text))
    # Very loose proper-noun heuristic: capitalised token past first word of a
    # sentence, not a month/quarter/article.
    has_proper = False
    sentences = re.split(r"(?<=[.!?])\s+", body_text)
    noise = {"The", "A", "An", "And", "Or", "But", "If", "Q1", "Q2", "Q3", "Q4"}
    for s in sentences:
        toks = s.split()
        for tok in toks[1:]:
            clean = re.sub(r"[^\w]", "", tok)
            if (
                clean
                and clean[0].isupper()
                and not clean.isupper()  # skip all-caps abbreviations
                and clean not in noise
            ):
                has_proper = True
                break
        if has_proper:
            break
    if not (has_digit or has_currency_or_pct or has_proper):
        findings.append(finding(
            "C7", "warning", pn, "body",
            f"page {pn} ({stype}): requires_specificity is true but no number "
            f"or proper noun detected",
            ROUTE["C7"],
        ))
    return findings


def check_caveat_density(page: dict) -> list[dict]:
    """C6 companion — no paragraph holds more than one hedging word/phrase
    (separate check ID kept under C6 per spec; severity warning for v1)."""
    findings: list[dict] = []
    pn = page["page_number"]
    fields = page.get("fields") or {}
    for fname, text in walk_text_fields(fields):
        # Split on blank-line paragraph boundary; also treat full-stops as
        # sub-paragraph for single-run fields.
        paras = re.split(r"\n\s*\n", text) or [text]
        for p_idx, para in enumerate(paras):
            low = para.lower()
            count = 0
            for word in HEDGE_WORDS:
                count += len(re.findall(rf"\b{re.escape(word)}\b", low))
            for phrase in HEDGE_PHRASES:
                count += low.count(phrase)
            if count >= 2:
                findings.append(finding(
                    "C6", "warning", pn, fname,
                    f"page {pn}: {fname} paragraph has {count} hedging words "
                    f"(max 1 per paragraph)",
                    ROUTE["C6"],
                ))
    return findings


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------

def _iter_typed_fields(page: dict, ftype: str):
    """Yield (field_name, field_value) for every page.fields entry that is a
    dict with type==ftype. Does not recurse into list/dict children — typed
    fields are top-level values per the contract."""
    for fname, val in (page.get("fields") or {}).items():
        if isinstance(val, dict) and val.get("type") == ftype:
            yield fname, val


def check_table_fields(page: dict, slide_types: dict) -> list[dict]:
    """T1-T3 — table typed fields are well-formed.

    T1: every cell is number, string, or null. No nested dicts/lists.
    T2: every row has exactly len(headers) cells (when headers are declared).
    T3: caption (if present) ends in a provenance tag — required when the
        page's slide_type has requires_evidence=true; otherwise optional.
    """
    findings: list[dict] = []
    pn = page["page_number"]
    stype = page["slide_type"]
    requires_evidence = (slide_types.get(stype) or {}).get("requires_evidence", False)
    for fname, field in _iter_typed_fields(page, "table"):
        rows = field.get("rows") or []
        headers = field.get("headers") or []

        # T1: cell type check.
        for r_idx, row in enumerate(rows):
            if not isinstance(row, list):
                findings.append(finding(
                    "T1", "error", pn, f"{fname}.rows[{r_idx}]",
                    f"page {pn}: table row must be a list, got {type(row).__name__}",
                    ROUTE["T1"],
                ))
                continue
            for c_idx, cell in enumerate(row):
                if not (cell is None or isinstance(cell, (int, float, str, bool))):
                    findings.append(finding(
                        "T1", "error", pn, f"{fname}.rows[{r_idx}][{c_idx}]",
                        f"page {pn}: table cell must be number/string/bool/null, got {type(cell).__name__}",
                        ROUTE["T1"],
                    ))

        # T2: row width vs header width.
        if headers:
            hcount = len(headers)
            for r_idx, row in enumerate(rows):
                if isinstance(row, list) and len(row) != hcount:
                    findings.append(finding(
                        "T2", "error", pn, f"{fname}.rows[{r_idx}]",
                        f"page {pn}: table row[{r_idx}] has {len(row)} cells but headers declare {hcount}",
                        ROUTE["T2"],
                    ))

        # T3: caption provenance — required when page requires_evidence.
        caption = (field.get("caption") or "").strip()
        if caption:
            if not PROVENANCE_TAG_RE.search(caption):
                # Always flag if caption present without tag, but severity
                # follows requires_evidence: error if required, warning if not.
                findings.append(finding(
                    "T3", "error" if requires_evidence else "warning",
                    pn, f"{fname}.caption",
                    f"page {pn}: table caption does not end in a provenance tag",
                    ROUTE["T3"],
                ))
        elif requires_evidence:
            findings.append(finding(
                "T3", "error", pn, f"{fname}.caption",
                f"page {pn}: table on requires_evidence slide must have a caption with provenance tag",
                ROUTE["T3"],
            ))
    return findings


def check_image_fields(page: dict, slide_types: dict, repo_root: Path) -> list[dict]:
    """I1-I3 — image typed fields are well-formed.

    I1: src resolves — local file exists OR URL is a well-formed http(s) URL.
    I2: alt text is non-empty and at least 10 characters.
    I3: caption (if present) ends in a provenance tag — required when the
        page's slide_type has requires_evidence=true.
    """
    findings: list[dict] = []
    pn = page["page_number"]
    stype = page["slide_type"]
    requires_evidence = (slide_types.get(stype) or {}).get("requires_evidence", False)
    for fname, field in _iter_typed_fields(page, "image"):
        src = (field.get("src") or "").strip()
        # I1: src presence + resolvability.
        if not src:
            findings.append(finding(
                "I1", "error", pn, f"{fname}.src",
                f"page {pn}: image field has empty src",
                ROUTE["I1"],
            ))
        elif src.startswith(("http://", "https://")):
            # Accept any well-formed URL; we don't fetch at validation time.
            pass
        else:
            # Local path — relative to repo root.
            local = (repo_root / src).resolve()
            if not local.exists():
                findings.append(finding(
                    "I1", "error", pn, f"{fname}.src",
                    f"page {pn}: image src does not exist: {src}",
                    ROUTE["I1"],
                ))

        # I2: alt text.
        alt = (field.get("alt") or "").strip()
        if not alt:
            findings.append(finding(
                "I2", "error", pn, f"{fname}.alt",
                f"page {pn}: image field has empty alt text (required for accessibility + print fallback)",
                ROUTE["I2"],
            ))
        elif len(alt) < 10:
            findings.append(finding(
                "I2", "warning", pn, f"{fname}.alt",
                f"page {pn}: image alt text is only {len(alt)} chars (recommended: ≥10 for meaningful description)",
                ROUTE["I2"],
            ))

        # I3: caption provenance.
        caption = (field.get("caption") or "").strip()
        if caption:
            if not PROVENANCE_TAG_RE.search(caption):
                findings.append(finding(
                    "I3", "error" if requires_evidence else "warning",
                    pn, f"{fname}.caption",
                    f"page {pn}: image caption does not end in a provenance tag",
                    ROUTE["I3"],
                ))
        elif requires_evidence:
            findings.append(finding(
                "I3", "error", pn, f"{fname}.caption",
                f"page {pn}: image on requires_evidence slide must have a caption with provenance tag",
                ROUTE["I3"],
            ))
    return findings


def _check_c11_pptx_field_type(content: dict, manifest: dict,
                                archetype: dict | None, *,
                                format: str) -> list[dict]:
    """C11 — PPTX field-type gate.

    When the pipeline is going to emit PPTX, every typed field on every
    page must be one of the natively-renderable kinds (`table`, `image`).
    Future archetypes may add `chart` / `embed` / etc.; those halt with a
    Writer-routed finding pointing at the archetype's `controls` block.

    No-op when `format` does not include 'pptx'. The PDF pipeline is
    format-agnostic for typed fields — it falls through to the typed-field
    partials (`_table.html`, `_image.html`).

    Also enforces the archetype's `controls.tables_supported` and
    `controls.image_fields_supported` knobs. Chart fields halt regardless
    of `controls.native_charts_supported` because we don't have a chart
    renderer in v1 — even if the archetype said true, we couldn't honor it.
    """
    findings: list[dict] = []
    # Accept "pptx", "both", or any future variant whose name implies pptx.
    if format not in ("pptx", "both"):
        return findings

    NATIVE_TYPES = {"table", "image"}
    controls = (archetype or {}).get("controls") or {}
    tables_ok = controls.get("tables_supported", True)
    images_ok = controls.get("image_fields_supported", True)
    arc_id = (archetype or {}).get("id", "<no-archetype>")

    for page in content.get("pages", []):
        pn = page.get("page_number")
        for fname, fval in (page.get("fields") or {}).items():
            if not isinstance(fval, dict):
                continue
            ftype = fval.get("type")
            if ftype is None:
                continue
            if ftype not in NATIVE_TYPES:
                findings.append(finding(
                    "C11", "error", pn, fname,
                    f"page {pn}: field '{fname}' has type {ftype!r} which is "
                    f"not natively renderable as PPTX in archetype '{arc_id}'; "
                    f"flatten to a 'table' or 'image' typed field",
                    ROUTE["C11"],
                ))
                continue
            if ftype == "table" and not tables_ok:
                findings.append(finding(
                    "C11", "error", pn, fname,
                    f"page {pn}: field '{fname}' is a table but archetype "
                    f"'{arc_id}' has controls.tables_supported=false",
                    ROUTE["C11"],
                ))
            elif ftype == "image" and not images_ok:
                findings.append(finding(
                    "C11", "error", pn, fname,
                    f"page {pn}: field '{fname}' is an image but archetype "
                    f"'{arc_id}' has controls.image_fields_supported=false",
                    ROUTE["C11"],
                ))
    return findings


def check_required_sequence(content: dict, archetype: dict) -> list[dict]:
    """C10 — page sequence conforms to the active archetype.

    Three sub-checks, each emitted as a separate finding:
      1. Banned slide types must not appear at all.
      2. Every page's slide_type must be in allowed_slide_types (when set).
      3. Each entry in required_sequence must be satisfied:
         - count is satisfied (exact int or [min, max] range).
         - position pin ('first' / 'last') is satisfied.
    """
    findings: list[dict] = []
    structure = archetype.get("structure") or {}
    seq = structure.get("required_sequence", [])
    allowed = set(structure.get("allowed_slide_types", []) or [])
    banned = set(structure.get("banned_slide_types", []) or [])
    pages = content.get("pages", [])
    page_types = [p.get("slide_type", "") for p in pages]
    arc_id = archetype.get("id", "<unknown>")

    # 1. Banned types.
    for i, t in enumerate(page_types):
        if t in banned:
            findings.append(finding(
                "C10", "error", i + 1, "slide_type",
                f"slide_type '{t}' is banned by archetype '{arc_id}'",
                ROUTE["C10"],
            ))

    # 2. Allowed types (only if list is non-empty).
    if allowed:
        for i, t in enumerate(page_types):
            if t and t not in allowed:
                findings.append(finding(
                    "C10", "error", i + 1, "slide_type",
                    f"slide_type '{t}' not in archetype '{arc_id}' allowed_slide_types",
                    ROUTE["C10"],
                ))

    # 3. Required sequence — count + position.
    for slot in seq:
        st = slot.get("slide_type")
        cnt = slot.get("count")
        if st is None or cnt is None:
            continue
        actual = sum(1 for t in page_types if t == st)
        if isinstance(cnt, int):
            if actual != cnt:
                findings.append(finding(
                    "C10", "error", 0, "structure.required_sequence",
                    f"archetype '{arc_id}' requires exactly {cnt} '{st}' page(s); found {actual}",
                    ROUTE["C10"],
                ))
        elif isinstance(cnt, list) and len(cnt) == 2:
            mn, mx = cnt
            if actual < mn or actual > mx:
                findings.append(finding(
                    "C10", "error", 0, "structure.required_sequence",
                    f"archetype '{arc_id}' requires {mn}-{mx} '{st}' page(s); found {actual}",
                    ROUTE["C10"],
                ))

        pos = slot.get("position")
        if pos == "first" and (not page_types or page_types[0] != st):
            findings.append(finding(
                "C10", "error", 1, "slide_type",
                f"archetype '{arc_id}' requires '{st}' as the first page",
                ROUTE["C10"],
            ))
        if pos == "last" and (not page_types or page_types[-1] != st):
            findings.append(finding(
                "C10", "error", len(page_types), "slide_type",
                f"archetype '{arc_id}' requires '{st}' as the last page",
                ROUTE["C10"],
            ))

    return findings


def _overlay_key_for(f: dict) -> str | None:
    """Map a finding to the archetype.validators.* knob that controls it.

    Returns None if the finding is not overlay-able (semantics are not
    overridable per archetype, e.g. C1/C2 char limits, C4 required fields,
    C8 meta, C10 sequence, banned-words C6).

    NOTE on C6: the validator emits two flavors of "C6" findings — banned
    hype words (not overlay-able; lifted via voice_guide_overrides.lifted_bans
    instead) and caveat-density warnings ("hedging words" message). We
    discriminate on message text since the existing code does not carry a
    sub-code field. If the validator is later refactored to give
    caveat-density its own check id, swap this for a check-id lookup.
    """
    code = f.get("check")
    if code == "C5":
        return "evidence_required_pages"
    if code == "C7":
        return "specificity_required_pages"
    if code == "C6" and "hedging words" in f.get("message", ""):
        return "caveat_density"
    return None


def apply_validator_overlay(findings: list[dict], archetype: dict | None) -> list[dict]:
    """Apply archetype.validators.* overlay to C5/C7/caveat-density findings.

    Mapping: 'off' → drop matching findings; 'relaxed' → demote error→warning;
    'default' → unchanged; 'strict' → promote warning→error.
    """
    if archetype is None:
        return findings
    validators = archetype.get("validators", {})
    out: list[dict] = []
    for f in findings:
        key = _overlay_key_for(f)
        if key is None:
            out.append(f)
            continue
        mode = validators.get(key, "default")
        if mode == "default":
            out.append(f)
        elif mode == "off":
            continue  # drop entirely
        elif mode == "relaxed":
            if f["severity"] == "error":
                out.append({**f, "severity": "warning"})
            else:
                out.append(f)
        elif mode == "strict":
            if f["severity"] == "warning":
                out.append({**f, "severity": "error"})
            else:
                out.append(f)
        else:
            out.append(f)  # unknown mode — pass through
    return out


def run_all_checks(content: dict, manifest: dict, banned: list[str],
                   archetype: dict | None = None,
                   repo_root: Path | None = None,
                   *,
                   format: str = "pdf") -> list[dict]:
    """Run every check and return the merged findings list.

    `format` controls format-conditional checks. C1-C10 are format-agnostic;
    C11 (PPTX field-type gate) only fires when format includes 'pptx'. The
    parameter is keyword-only so existing call sites (which omit it) keep
    behaving as PDF-only — preserving byte-equivalence for C1-C9 callers.
    """
    findings: list[dict] = []
    findings += check_meta(content)
    findings += check_library(content, manifest)
    if archetype is not None:
        findings += check_required_sequence(content, archetype)
    findings += _check_c11_pptx_field_type(content, manifest, archetype,
                                           format=format)
    slide_types = manifest.get("slide_types") or {}
    rr = repo_root or REPO_ROOT
    for page in content.get("pages", []):
        findings += check_required_fields(page, slide_types)
        stype = page["slide_type"]
        if stype not in slide_types:
            continue  # C4 already flagged
        contract = slide_types[stype]["field_contract"]
        findings += check_headline(page, contract)
        findings += check_word_and_char_limits(page, contract)
        findings += check_evidence(page, slide_types)
        findings += check_banned_words(page, banned)
        findings += check_specificity(page, slide_types)
        findings += check_caveat_density(page)
        findings += check_table_fields(page, slide_types)
        findings += check_image_fields(page, slide_types, rr)
    return apply_validator_overlay(findings, archetype)


def render_markdown_report(findings, content, manifest) -> str:
    n_err = sum(1 for f in findings if f["severity"] == "error")
    n_warn = sum(1 for f in findings if f["severity"] == "warning")
    status = "PASS" if n_err == 0 else "FAIL"
    lines = ["# Pre-render report", ""]
    lines.append(f"- Library: `{manifest.get('name')}` (v{manifest.get('version')})")
    lines.append(f"- Pages: {len(content.get('pages', []))}")
    lines.append(f"- Status: **{status}** — {n_err} error{'s' if n_err!=1 else ''}, {n_warn} warning{'s' if n_warn!=1 else ''}")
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
            page_ref = f"page {f['page']}" if f["page"] else "deck-level"
            field = f["field"] or "-"
            lines.append(
                f"- [{f['check']} · {f['severity']}] {page_ref} `{field}`: {f['message']}"
            )
        lines.append("")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--content", required=True, help="Path to content.json")
    ap.add_argument("--library", default="consulting-style-bold",
                    help="Template library name under templates/ (default: consulting-style-bold)")
    ap.add_argument("--out-json", required=True)
    ap.add_argument("--out-md", required=True)
    ap.add_argument("--format", default="pdf",
                    choices=["pdf", "pptx", "both"],
                    help=("Output format(s) the pipeline will emit. Controls "
                          "C11 (PPTX field-type gate); C1-C10 are "
                          "format-agnostic. Default: pdf."))
    args = ap.parse_args()

    content_path = Path(args.content)
    if not content_path.exists():
        print(f"error: content file not found: {content_path}", file=sys.stderr)
        return 2
    try:
        content = json.loads(content_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        print(f"error: content.json is not valid JSON: {e}", file=sys.stderr)
        return 2

    manifest_path = TEMPLATES_ROOT / args.library / "manifest.json"
    if not manifest_path.exists():
        print(f"error: manifest not found: {manifest_path}", file=sys.stderr)
        return 2
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    banned = load_banned_words(VOICE_GUIDE_PATH) if VOICE_GUIDE_PATH.exists() else []

    # Load the active archetype for C10 + future overlay checks. Source of truth:
    # content.json may declare {"archetype": "<id>"}; absent that, default to
    # client-proposal (back-compat for in-flight pitches predating this layer).
    archetype = None
    arc_id = content.get("archetype", "client-proposal")
    try:
        from importlib.machinery import SourceFileLoader
        _al = SourceFileLoader(
            "_archetype_loader",
            str(REPO_ROOT / ".claude" / "skills" / "archetype_loader.py"),
        ).load_module()
        archetype = _al.load_archetype(arc_id, str(REPO_ROOT))
    except FileNotFoundError as e:
        print(f"warning: archetype '{arc_id}' not found ({e}); skipping C10",
              file=sys.stderr)
    except Exception as e:  # noqa: BLE001 - surface any loader error w/o crashing
        print(f"warning: archetype loader failed ({e}); skipping C10",
              file=sys.stderr)

    findings = run_all_checks(content, manifest, banned, archetype=archetype,
                              format=args.format)
    n_err = sum(1 for f in findings if f["severity"] == "error")
    n_warn = sum(1 for f in findings if f["severity"] == "warning")
    passed = n_err == 0

    # checks_run reflects the conditional set: C1-C9 are always run; C10
    # depends on archetype; C11 depends on format.
    checks_run = 9
    if archetype:
        checks_run += 1
    if args.format in ("pptx", "both"):
        checks_run += 1

    result = {
        "passed": passed,
        "checks_run": checks_run,
        "library": args.library,
        "archetype": arc_id if archetype else None,
        "format": args.format,
        "pages": len(content.get("pages", [])),
        "summary": {"errors": n_err, "warnings": n_warn},
        "findings": findings,
    }

    out_json = Path(args.out_json)
    out_md = Path(args.out_md)
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(result, indent=2), encoding="utf-8")
    out_md.write_text(render_markdown_report(findings, content, manifest), encoding="utf-8")

    # Concise status line on stdout for agent parsing
    print(json.dumps({
        "passed": passed, "errors": n_err, "warnings": n_warn,
        "report_md": str(out_md), "report_json": str(out_json),
    }))
    return 0 if passed else 3


if __name__ == "__main__":
    sys.exit(main())
