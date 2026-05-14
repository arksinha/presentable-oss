"""
library_generator — orchestrates Creator → Verifier → retry loop.

End-to-end library generation: invokes the Creator to produce an initial
library, runs the Verifier, and on NEEDS_RETRY hands the structured
findings back to the Creator's remediate() function. Loops up to
max_retries; escalates on:

- Verifier returns ESCALATE_TO_USER directly
- Retry budget exhausted
- Same findings persist across consecutive retries (Creator can't fix)
- Findings increase across retries (remediation made things worse)

Writes templates/{library}/generation-report.md with a phase-by-phase
trace of the journey.

This module is mechanical orchestration — no LLM calls, no judgment.
The Creator's vision-LLM analysis (when needed) is supplied by the
driving agent via the vision_findings argument.

Usage:
    python3 .claude/skills/library_generator.py \\
        --reference path/to/SomeDeck.pdf \\
        --library-name some-style \\
        --max-retries 3 \\
        [--vision-findings /path/to/vision.json]
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from copy import deepcopy
from datetime import date, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(SKILLS_DIR))

import template_creator as tc  # noqa: E402
import template_verifier as tv  # noqa: E402

PASS_VERDICTS = {"PASS", "PASS_WITH_NOTES"}
TEMPLATES_ROOT = REPO_ROOT / "templates"


# ---------------------------------------------------------------------------
# Logging — print so the CLI shows live progress
# ---------------------------------------------------------------------------

def _log(msg: str) -> None:
    print(f"[generator] {msg}", flush=True)


# ---------------------------------------------------------------------------
# Vision-findings staleness handling
# ---------------------------------------------------------------------------

def _filter_stale_vision_findings(
    vision_findings: dict | None, files_modified: list[str]
) -> tuple[dict | None, list[str]]:
    """Drop vision findings whose specific_targets overlap files_modified.

    After remediation modifies files, any pre-supplied vision finding that
    referenced one of those files is now stale (we don't know whether the
    visual issue still applies). Treating it as ground truth across retries
    would lock the loop into NEEDS_RETRY even when remediation may have
    fixed the issue.

    Returns (filtered_findings, list_of_dropped_finding_keys).
    """
    if not vision_findings or not files_modified:
        return vision_findings, []

    modified_set = {Path(f).as_posix() for f in files_modified}
    out: dict = {}
    dropped: list[str] = []

    def _intersects(finding: dict) -> bool:
        targets = finding.get("specific_targets", []) or []
        return bool({Path(t).as_posix() for t in targets} & modified_set)

    for key, finding in vision_findings.items():
        if isinstance(finding, list):
            # F7 can be a list of findings; keep entries that don't intersect
            # any modified file.
            kept = [f for f in finding if isinstance(f, dict) and not _intersects(f)]
            dropped_count = len(finding) - len(kept)
            if dropped_count > 0:
                dropped.append(f"{key} ({dropped_count} of {len(finding)})")
            if kept:
                out[key] = kept
        elif isinstance(finding, dict):
            if _intersects(finding):
                dropped.append(key)
            else:
                out[key] = finding
        else:
            out[key] = finding  # pass through unknown shapes

    return (out if out else None), dropped


# ---------------------------------------------------------------------------
# Convergence detection
# ---------------------------------------------------------------------------

def _is_creator_actionable(f: dict) -> bool:
    """A finding is creator-actionable when it's an ERROR the retry loop
    could feasibly fix. user_action_required findings are by definition
    not creator-actionable (the Creator has nothing to fix without user
    input).
    """
    return f.get("severity") == "ERROR" and not f.get("user_action_required", False)


def _filter_creator_actionable(findings: list[dict]) -> list[dict]:
    """Drop user-action findings before feeding to the Creator's remediation."""
    return [f for f in findings if not f.get("user_action_required", False)]


def _error_signature(findings: list[dict]) -> tuple[tuple[str, str], ...]:
    """Build a hashable signature of the creator-actionable ERRORs on a
    verifier pass. Used to detect "same findings persist across retries"
    loops. User-action findings are excluded — they don't change between
    retries and shouldn't drive escalation.
    """
    sig = tuple(sorted(
        (f["layer"], f["description"][:120])
        for f in findings
        if _is_creator_actionable(f)
    ))
    return sig


def _detect_non_convergence(
    history: list[dict],
) -> tuple[bool, str | None]:
    """Inspect the verification history; decide whether to escalate early.

    Counts only creator-actionable errors; user-action findings are
    expected to persist across retries (the Creator can't fix them) and
    aren't a convergence problem.

    Returns (should_escalate, reason).
    """
    if len(history) < 2:
        return False, None
    last = history[-1]
    prev = history[-2]
    last_sig = _error_signature(last["findings"])
    prev_sig = _error_signature(prev["findings"])
    last_errors = sum(1 for f in last["findings"] if _is_creator_actionable(f))
    prev_errors = sum(1 for f in prev["findings"] if _is_creator_actionable(f))

    if last_sig == prev_sig and last_errors > 0:
        return True, (
            f"Same {last_errors} creator-actionable ERROR finding(s) persist "
            f"across two consecutive retry passes — remediation isn't reducing "
            f"the error set. Escalating."
        )
    if last_errors > prev_errors:
        return True, (
            f"Creator-actionable error count increased ({prev_errors} → "
            f"{last_errors}) after remediation — the fix made things worse. "
            f"Escalating."
        )
    return False, None


# ---------------------------------------------------------------------------
# Initial library generation (delegates to the Creator)
# ---------------------------------------------------------------------------

def _initial_generate(
    reference_pdf: Path | None,
    library_name: str,
    spec: dict,
    logos: list[str] | None = None,
) -> dict:
    """Invoke the Creator to produce the initial library.

    The visual spec is a required input — the orchestrator does not author
    it (that requires vision-LLM judgment). For the test invocation we use
    an existing spec file; in real use the driving agent would author it
    from the rasterized reference and pass it in.

    If `logos` are supplied, they are copied into the library's assets and
    a corresponding `logo` block is injected into the manifest. Templates
    that conditionally render `manifest.logo` (the shared `_base.html`
    inherits this conditional) will then emit logo img tags on every page.

    Returns a summary dict with paths and status.
    """
    library_dir = TEMPLATES_ROOT / library_name

    # Copy templates + base.css + components.css + assets/
    tc.copy_templates(library_name, src_library=spec.get("src_library", "consulting-style-bold"))

    # Logo integration: copy logo files into the new library's assets and
    # build a logo block. Inject into the spec so it lands in the manifest.
    spec_for_manifest = spec
    if logos:
        logo_block = tc.integrate_logos(library_name, logos)
        if logo_block:
            spec_for_manifest = deepcopy(spec)
            # User-supplied spec.logo (if any) takes precedence over the
            # auto-built block — caller can override variant names, etc.
            existing = spec_for_manifest.get("logo") or {}
            merged_variants = {**logo_block.get("variants", {}),
                               **(existing.get("variants") or {})}
            spec_for_manifest["logo"] = {**logo_block, **existing,
                                          "variants": merged_variants}

    # Generate manifest and tokens.css from the spec
    tc.generate_manifest(spec_for_manifest, library_dir / "manifest.json")
    tc.generate_tokens_css(spec, library_dir / "styles" / "tokens.css")

    # Copy sample content (Halcyon dummy content with library field swapped)
    tc.copy_sample_content(library_name)

    return {
        "status": "generated",
        "library_path": str(library_dir),
        "spec_used": spec.get("name", library_name),
        "logos_integrated": len(logos) if logos else 0,
    }


# ---------------------------------------------------------------------------
# generation-report.md writer
# ---------------------------------------------------------------------------

def _write_generation_report(
    library_dir: Path,
    summary: dict,
) -> Path:
    """Write the final phase-by-phase report."""
    dst = library_dir / "generation-report.md"
    lines: list[str] = []
    lines.append(f"# Generation Report — {library_dir.name}")
    lines.append("")
    lines.append(f"**Date:** {summary['started_at']}")
    lines.append(f"**Reference:** {summary.get('reference', '(none)')}")
    lines.append(f"**Final verdict:** **{summary['final_verdict']}**")
    lines.append(f"**Retries used:** {summary['retries_used']}")
    if summary.get("escalation_reason"):
        lines.append(f"**Escalation reason:** {summary['escalation_reason']}")
    lines.append("")

    lines.append("## Phases")
    lines.append("")
    for phase in summary["phases"]:
        kind = phase["kind"]
        if kind == "initial_generate":
            lines.append("### Phase: initial library generation")
            lines.append("")
            lines.append(f"- Library produced at `{phase['library_path']}`.")
            lines.append(f"- Spec used: `{phase['spec_used']}`.")
            lines.append("")
        elif kind == "verify":
            lines.append(f"### Phase: verification (retry pass {phase['retry_count']})")
            lines.append("")
            lines.append(f"- Verdict: **{phase['verdict']}**")
            counts = phase.get("severity_counts", {})
            lines.append(f"- Severity counts: ERROR={counts.get('ERROR', 0)} · WARNING={counts.get('WARNING', 0)} · NOTE={counts.get('NOTE', 0)} · SKIPPED={counts.get('SKIPPED', 0)}")
            # Partition errors by who can act
            creator_errs = [f for f in phase["findings"] if _is_creator_actionable(f)]
            user_action = [f for f in phase["findings"] if f.get("user_action_required")]
            if creator_errs:
                lines.append("- Creator-actionable errors:")
                for f in creator_errs:
                    lines.append(f"  - **{f['layer']}**: {f['description'][:200]}")
            if user_action:
                lines.append("- User-action findings (cannot be auto-fixed by retry):")
                for f in user_action:
                    lines.append(f"  - **{f['layer']}** ({f['severity']}): {f['description'][:200]}")
            if phase.get("dropped_stale_vision"):
                lines.append(f"- Stale vision findings dropped this pass: {phase['dropped_stale_vision']}")
            lines.append("")
        elif kind == "implied_inputs_check":
            lines.append("### Phase: implied-inputs preflight")
            lines.append("")
            action = phase.get("action", "?")
            missing = phase.get("missing") or []
            lines.append(f"- Action: **{action}**")
            if missing:
                lines.append(f"- Missing implied inputs: {len(missing)}")
                for m in missing:
                    lines.append(f"  - **{m.get('type', '?')}**: {m.get('description', '(no description)')}")
            else:
                lines.append("- No missing implied inputs.")
            if phase.get("reason"):
                lines.append(f"- Reason: {phase['reason']}")
            lines.append("")
        elif kind == "remediate":
            lines.append(f"### Phase: remediation (retry pass {phase['retry_count']})")
            lines.append("")
            attempts = phase["remediation_attempts"]
            applied = [a for a in attempts if a.get("status") == "applied"]
            not_impl = [a for a in attempts if a.get("status") == "remediation_not_implemented"]
            skipped = [a for a in attempts if a.get("status") == "skipped"]
            lines.append(f"- Applied: {len(applied)} · Not implemented: {len(not_impl)} · Skipped (informational): {len(skipped)}")
            for a in attempts:
                summary_text = a.get("summary") or a.get("reason") or ""
                lines.append(f"  - **{a['finding_layer']}** ({a['finding_severity']}): {a['status']} — {summary_text[:200]}")
            if phase.get("files_modified"):
                lines.append(f"- Files modified: {phase['files_modified']}")
            lines.append("")
        elif kind == "escalate":
            lines.append("### Phase: escalation")
            lines.append("")
            lines.append(f"- Reason: {phase['reason']}")
            lines.append("")

    lines.append("## Summary")
    lines.append("")
    if summary["final_verdict"] in PASS_VERDICTS:
        lines.append(f"Library at `{library_dir}` cleared verification with verdict **{summary['final_verdict']}**.")
    else:
        lines.append(
            f"Library at `{library_dir}` did not clear verification. "
            f"Final verdict: **{summary['final_verdict']}**. "
            f"User input is required to resolve outstanding findings."
        )
    lines.append("")
    if summary.get("verification_history"):
        lines.append(f"_Full verification reports: see `templates/{library_dir.name}/verification-report.md` "
                     f"(latest pass) and the `phases` section above for prior passes._")
    lines.append("")

    dst.write_text("\n".join(lines))
    return dst


# ---------------------------------------------------------------------------
# Top-level orchestration
# ---------------------------------------------------------------------------

def generate_library(
    reference_pdf: str | Path | None,
    library_name: str,
    logos: list[str] | None = None,
    max_retries: int = 3,
    spec: dict | None = None,
    vision_findings: dict | None = None,
    fresh: bool = True,
    implied_inputs: list[dict] | None = None,
    accept_omissions: bool = False,
) -> dict:
    """End-to-end library generation with retry loop.

    Args:
        reference_pdf: path to the reference deck (Verifier Layer 1 input).
        library_name: slug for templates/{name}/.
        logos: optional list of logo file paths.
        max_retries: max remediation passes (default 3).
        spec: visual spec dict for the Creator. If None, raises — the orchestrator
              does not author specs; the driving agent does.
        vision_findings: driver-supplied vision findings for Verifier F2-F6 / A1-A2.
        fresh: if True (default), delete an existing templates/{name}/ before
               generation. Set False to remediate an existing library.

    Returns:
        {
            "verdict": "PASS" | "PASS_WITH_NOTES" | "ESCALATE_TO_USER",
            "library_path": str,
            "retries_used": int,
            "verification_history": [...],
            "escalation_reason": str | None,
            "report_path": str,
        }
    """
    started_at = datetime.utcnow().isoformat() + "Z"
    library_dir = TEMPLATES_ROOT / library_name

    if spec is None:
        raise ValueError(
            "spec is required — the orchestrator does not author visual specs. "
            "The driving agent must supply a spec dict (palette, typography, "
            "geometry, etc.) based on visual analysis of the reference deck."
        )

    # Pre-flight: implied-inputs check. If the driver supplied an implied-
    # inputs assessment and inputs are missing without --accept-omissions,
    # escalate before any generation work happens. This prevents wasting
    # compute on a library that's known-incomplete.
    phases: list[dict] = []
    if implied_inputs:
        _log(f"Pre-flight: checking implied inputs ({len(implied_inputs)} declared)")
        check = tc.check_implied_inputs(
            implied_inputs,
            supplied_logos=logos,
            accept_omissions=accept_omissions,
        )
        phases.append({"kind": "implied_inputs_check", **check})
        if check["action"] == "escalate":
            _log(f"  Escalating before generation: {check['reason'][:120]}")
            summary = {
                "started_at": started_at,
                "reference": str(reference_pdf) if reference_pdf else None,
                "final_verdict": "ESCALATE_TO_USER",
                "retries_used": 0,
                "phases": phases + [{"kind": "escalate", "reason": check["reason"]}],
                "verification_history": [],
                "escalation_reason": check["reason"],
            }
            # Library directory may not yet exist; create it so we can write
            # the generation report somewhere even pre-generation.
            library_dir.mkdir(parents=True, exist_ok=True)
            report_path = _write_generation_report(library_dir, summary)
            return {
                "verdict": "ESCALATE_TO_USER",
                "library_path": str(library_dir),
                "retries_used": 0,
                "verification_history": [],
                "escalation_reason": check["reason"],
                "report_path": str(report_path),
            }
        elif check["action"] == "proceed_with_omission":
            _log(f"  Proceeding with {len(check['missing'])} omitted implied input(s) — recorded in spec metadata")
            spec = deepcopy(spec)
            spec["intentionally_omitted_implied_inputs"] = check["missing"]

    # Fresh start: clear the library directory if asked
    if fresh and library_dir.exists():
        _log(f"Clearing existing library at {library_dir}")
        shutil.rmtree(library_dir)

    verification_history: list[dict] = []

    # Phase 1: initial generation
    _log(f"Phase 1: generating initial library at templates/{library_name}/")
    initial = _initial_generate(
        reference_pdf=Path(reference_pdf) if reference_pdf else None,
        library_name=library_name,
        spec=spec,
        logos=logos,
    )
    phases.append({"kind": "initial_generate", **initial})
    _log(f"Initial generation complete: {initial['library_path']} "
         f"({initial.get('logos_integrated', 0)} logo(s) integrated)")

    # Track the running vision_findings dict (mutated as files change)
    current_vision_findings = deepcopy(vision_findings) if vision_findings else None

    retry_count = 0
    final_verdict = None
    escalation_reason: str | None = None

    while True:
        # Verify
        _log(f"Phase {len(phases) + 1}: verification (retry pass {retry_count})")
        verify_result = tv.verify(
            library=library_dir,
            reference=reference_pdf,
            vision_findings=current_vision_findings,
            retry_count=retry_count,
        )
        verification_history.append(verify_result)
        from collections import Counter
        sev_counts = dict(Counter(f.get("severity") for f in verify_result["findings"]))
        verdict = verify_result["verdict"]
        _log(f"  Verdict: {verdict} · severity counts: {sev_counts}")

        phase_entry = {
            "kind": "verify",
            "retry_count": retry_count,
            "verdict": verdict,
            "severity_counts": sev_counts,
            "findings": verify_result["findings"],
        }
        phases.append(phase_entry)

        # Done conditions
        if verdict in PASS_VERDICTS:
            final_verdict = verdict
            break
        if verdict == "ESCALATE_TO_USER":
            final_verdict = verdict
            escalation_reason = (
                "Verifier returned ESCALATE_TO_USER directly (retry budget exhausted, "
                "or a Layer 1 failure the Creator structurally cannot fix)."
            )
            phases.append({"kind": "escalate", "reason": escalation_reason})
            break

        # NEEDS_RETRY → check non-convergence
        should_escalate, ne_reason = _detect_non_convergence(verification_history)
        if should_escalate:
            final_verdict = "ESCALATE_TO_USER"
            escalation_reason = ne_reason
            phases.append({"kind": "escalate", "reason": ne_reason or "non-convergence"})
            _log(f"  Escalating: {ne_reason}")
            break

        # Retry budget?
        if retry_count >= max_retries:
            final_verdict = "ESCALATE_TO_USER"
            escalation_reason = f"Retry budget exhausted ({max_retries} retries attempted, still NEEDS_RETRY)."
            phases.append({"kind": "escalate", "reason": escalation_reason})
            _log(f"  Escalating: retry budget exhausted")
            break

        # Remediate — feed only creator-actionable findings; user-action
        # findings are surfaced separately in the report.
        retry_count += 1
        _log(f"Phase {len(phases) + 1}: remediation (retry pass {retry_count})")
        creator_actionable = _filter_creator_actionable(verify_result["findings"])
        remediation_result = tc.remediate(library_dir, creator_actionable)
        applied = sum(1 for a in remediation_result["remediation_attempts"] if a.get("status") == "applied")
        not_impl = sum(1 for a in remediation_result["remediation_attempts"] if a.get("status") == "remediation_not_implemented")
        files_modified = remediation_result.get("files_modified", [])
        _log(f"  Remediation: {applied} applied, {not_impl} not_implemented, {len(files_modified)} file(s) changed")

        rem_phase = {
            "kind": "remediate",
            "retry_count": retry_count,
            "remediation_attempts": remediation_result["remediation_attempts"],
            "files_modified": files_modified,
        }
        phases.append(rem_phase)

        # If remediation didn't change any files, no point continuing
        if not files_modified:
            final_verdict = "ESCALATE_TO_USER"
            escalation_reason = (
                "Remediation pass produced no file changes — the Creator has no "
                "implemented fix for the outstanding findings. Escalating."
            )
            phases.append({"kind": "escalate", "reason": escalation_reason})
            _log(f"  Escalating: no files changed by remediation")
            break

        # Stale-vision-findings handling: drop any vision findings that
        # referenced the modified files. Verifier will treat them as SKIPPED
        # rather than re-applying possibly-stale ERROR severity.
        current_vision_findings, dropped = _filter_stale_vision_findings(
            current_vision_findings, files_modified
        )
        if dropped:
            _log(f"  Stale vision findings dropped: {dropped}")
            phases[-1]["dropped_stale_vision_keys"] = dropped
            # Mark the next verify entry with the dropped keys too
        # Loop back to verify
        # (set on the upcoming verify phase entry)
        if dropped:
            # We'll add the dropped flag to the next verify phase via a
            # closure-style stash — easier: append to last verify entry.
            phases[-2 if phases[-2]["kind"] == "verify" else -1]
        # The next verify entry will record dropped_stale_vision via a
        # property we attach below before appending.
        # (simpler: pass dropped through a captured variable on this iteration)
        if dropped:
            phases[-1]["dropped_stale_vision"] = dropped

    # Finalize
    summary = {
        "started_at": started_at,
        "reference": str(reference_pdf) if reference_pdf else None,
        "final_verdict": final_verdict,
        "retries_used": retry_count,
        "phases": phases,
        "verification_history": verification_history,
        "escalation_reason": escalation_reason,
    }
    report_path = _write_generation_report(library_dir, summary)
    _log(f"Wrote {report_path}")

    return {
        "verdict": final_verdict,
        "library_path": str(library_dir),
        "retries_used": retry_count,
        "verification_history": verification_history,
        "escalation_reason": escalation_reason,
        "report_path": str(report_path),
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _cli() -> int:
    p = argparse.ArgumentParser(
        description="Library generator — Creator → Verifier → retry loop."
    )
    p.add_argument("--reference", required=True, help="Reference deck PDF path.")
    p.add_argument("--library-name", required=True, help="Slug for templates/{name}/.")
    p.add_argument("--max-retries", type=int, default=3)
    p.add_argument("--spec", required=True, help="Path to a JSON file with the visual spec the Creator generates from.")
    p.add_argument("--vision-findings", default=None, help="Path to a JSON file with driver-supplied vision findings (Verifier F2-F7 / A1-A2). May also contain an 'implied_inputs' key consumed by the pre-flight check.")
    p.add_argument("--logos", nargs="*", default=None, help="Paths to logo files supplied to the Creator (covers logo-type implied inputs).")
    p.add_argument("--accept-omissions", action="store_true", help="Proceed even if implied inputs (e.g., wordmark) are not supplied. The omitted inputs are recorded in the manifest and the Verifier will fire user-action WARNINGs about them.")
    p.add_argument("--no-fresh", action="store_true", help="Skip clearing the existing library directory.")
    args = p.parse_args()

    spec = json.loads(Path(args.spec).read_text())
    vf = None
    implied_inputs = None
    if args.vision_findings:
        raw = json.loads(Path(args.vision_findings).read_text())
        # Pull out implied_inputs (consumed by preflight) before passing the
        # rest to the Verifier as vision_findings.
        implied_inputs = raw.pop("implied_inputs", None)
        vf = raw or None

    result = generate_library(
        reference_pdf=args.reference,
        library_name=args.library_name,
        logos=args.logos,
        spec=spec,
        vision_findings=vf,
        max_retries=args.max_retries,
        fresh=not args.no_fresh,
        implied_inputs=implied_inputs,
        accept_omissions=args.accept_omissions,
    )

    print()
    print("=" * 70)
    print(f"FINAL VERDICT: {result['verdict']}")
    print(f"Library:       {result['library_path']}")
    print(f"Retries used:  {result['retries_used']}")
    if result["escalation_reason"]:
        print(f"Escalation:    {result['escalation_reason']}")
    print(f"Report:        {result['report_path']}")
    print("=" * 70)

    return 0 if result["verdict"] in PASS_VERDICTS else 3


if __name__ == "__main__":
    raise SystemExit(_cli())
