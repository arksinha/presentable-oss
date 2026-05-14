#!/usr/bin/env python3
"""render.py — orchestrator: render content.json to PDF and/or PPTX.

Backwards-compatible CLI:
    python3 render.py --content X --output deck.pdf            # PDF only (existing behavior)
    python3 render.py --content X --output deck.pdf --pptx Y.pptx
    python3 render.py --content X --output deck.pdf --pptx Y.pptx --master client.pptx [--remap]
    python3 render.py --content X --pptx Y.pptx                # PPTX only

Flow:
    1. Parse args. The PDF flow is the existing behavior; new flags
       (`--pptx`, `--master`, `--remap`) opt into the PPTX flow.
    2. Load + validate content via `pdf_renderer` helpers.
    3. If `--pptx`:
        a. With `--master`: run `pptx_byo_audit`. Halt on audit fail.
           Run `pptx_style_mapper` (load existing or prompt).
        b. Else: build a default master via `pptx_master_builder`.
        c. Inject all 13 layouts via `pptx_injector` (passing the BYO
           resolver if applicable).
        d. Populate via `pptx_populator.populate_deck`.
    4. If `--output` (PDF) requested: `pdf_renderer.render_pdf(...)`.
       Run AFTER PPTX so a PPTX failure halts before burning render time.
    5. Emit combined `render-report.md` to `<artifacts-dir>/render-report.md`
       (default `<repo>/artifacts`; pass `--artifacts-dir` to scope per pitch),
       listing PDF status, PPTX status, validator findings.

Exit codes:
    0  — every requested format rendered.
    2  — IO / config error (missing content, bad library, missing master).
    3  — schema / contract failure, audit halt, or fatal-class finding.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO_ROOT / ".claude" / "skills"))

import pdf_renderer as pdfr  # noqa: E402


# ---------------------------------------------------------------------------
# Combined report emission
# ---------------------------------------------------------------------------


def _write_combined_report(
    out_path: Path,
    *,
    pdf_status: str | None,
    pdf_path: Path | None,
    pdf_error: str | None,
    pptx_status: str | None,
    pptx_path: Path | None,
    pptx_error: str | None,
    pptx_warnings: list[str] | None,
) -> None:
    """Write a Markdown render-report combining PDF + PPTX outcomes.

    The producer's combined render-report is a one-stop status dashboard
    listing everything the orchestrator produced, every halt, and every
    auto-shrink / mapping warning surfaced by the PPTX stack.
    """
    out_path.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = ["# Render report", ""]

    # PDF section
    if pdf_status is None:
        lines.append("## PDF — skipped (no `--output` flag)")
    else:
        lines.append(f"## PDF — **{pdf_status}**")
        if pdf_path:
            lines.append(f"- Output: `{pdf_path}`")
        if pdf_error:
            lines.append(f"- Error: {pdf_error}")
    lines.append("")

    # PPTX section
    if pptx_status is None:
        lines.append("## PPTX — skipped (no `--pptx` flag)")
    else:
        lines.append(f"## PPTX — **{pptx_status}**")
        if pptx_path:
            lines.append(f"- Output: `{pptx_path}`")
        if pptx_error:
            lines.append(f"- Error: {pptx_error}")
        if pptx_warnings:
            lines.append("- Warnings:")
            for w in pptx_warnings:
                lines.append(f"    - {w}")
    lines.append("")

    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# PPTX flow
# ---------------------------------------------------------------------------


def _run_pptx(
    *,
    content: dict,
    library: str,
    manifest: dict,
    pptx_path: Path,
    master_path: Path | None,
    remap: bool,
    artifacts_dir: Path,
) -> tuple[Path | None, list[str]]:
    """Run the PPTX pipeline. Returns (output_path, warnings).

    Raises RuntimeError on halt (audit fail, fatal populator finding,
    user cancel of style mapper). The orchestrator catches and surfaces.
    """
    import pptx_master_builder as mb
    import pptx_injector as inj
    import pptx_populator as pop

    library_path = REPO_ROOT / "templates" / library
    pptx_path.parent.mkdir(parents=True, exist_ok=True)

    # 13 slide types we inject for every deck. Matches the smoke pipeline
    # and the test_diff_pptx fixture; missing one breaks slides whose
    # slide_type isn't represented in the master.
    ALL_SLIDE_TYPES = [
        "cover", "mandate-restatement", "workstream", "compare-2col",
        "timeline", "cross-cutting-insight", "lead-with-aside",
        "proof-grid", "stream-detail", "section-break", "engagement-model",
        "phase-detail", "close",
    ]

    artifacts_dir.mkdir(parents=True, exist_ok=True)

    warnings: list[str] = []
    augmented_master = artifacts_dir / "master-augmented.pptx"
    resolver = None

    if master_path is not None:
        # ------------------------------------------------------------------
        # BYO mode — audit + style mapping.
        # ------------------------------------------------------------------
        import pptx_byo_audit as audit
        import pptx_style_mapper as smap
        from pptx_injector import _resolve_token_byo_mode  # noqa: WPS437

        if not master_path.exists():
            raise RuntimeError(
                f"--master file not found: {master_path}"
            )
        audit_result = audit.audit_master(master_path, library_path)
        if not audit_result.get("passed", False):
            audit.write_audit_report(
                audit_result, artifacts_dir / "byo-audit-report.md"
            )
            raise RuntimeError(
                f"BYO master audit failed; see "
                f"{artifacts_dir / 'byo-audit-report.md'} "
                f"({len(audit_result.get('errors') or [])} errors)"
            )

        # Style mapping. Persist at artifacts/style-mapping.json. With
        # --remap, force re-prompting; otherwise reuse the saved mapping
        # if present.
        mapping_path = artifacts_dir / "style-mapping.json"
        if remap or not mapping_path.exists():
            _audit_for_mapping, mapping_rows = smap.propose_for_master(
                library_path, master_path
            )
            smap.save_mapping(mapping_rows, mapping_path)
            warnings.append(
                f"style mapping written to {mapping_path}; review and edit "
                f"if needed"
            )
        else:
            mapping_rows = smap.load_mapping(mapping_path)

        # The augmented master starts as a copy of the user's master.
        augmented_master.write_bytes(master_path.read_bytes())
        resolver = _resolve_token_byo_mode(manifest=manifest, mapping=mapping_rows)
    else:
        # ------------------------------------------------------------------
        # Default mode — synthesize a master from the library manifest.
        # ------------------------------------------------------------------
        mb.build_master(library_path, augmented_master)

    # Inject all 13 layouts.
    for st in ALL_SLIDE_TYPES:
        spec = inj._load_spec(library, st)
        if resolver is not None:
            inj.inject_layout(augmented_master, spec, library, resolver=resolver)
        else:
            inj.inject_layout(augmented_master, spec, library)

    # Populate.
    pop_result = pop.populate_deck(
        augmented_master, content, library, pptx_path
    )
    for w in pop_result.get("warnings", []) or []:
        warnings.append(w)

    return pptx_path, warnings


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Render content.json to PDF and/or PPTX. The PDF flow is "
            "the existing behavior; the PPTX flow opts in via --pptx."
        )
    )
    parser.add_argument("--content", required=True, help="Path to content.json")
    parser.add_argument(
        "--library",
        default="consulting-style-bold",
        help="Template library name under templates/ (default: consulting-style-bold)",
    )
    parser.add_argument("--output", help="Output PDF path (omit for PPTX-only)")
    parser.add_argument(
        "--keep-html",
        action="store_true",
        help="Also write the assembled HTML next to the PDF (debugging)",
    )
    parser.add_argument(
        "--pptx",
        help="Output PPTX path (omit for PDF-only)",
    )
    parser.add_argument(
        "--master",
        help="BYO master .pptx — meaningful only with --pptx",
    )
    parser.add_argument(
        "--remap",
        action="store_true",
        help=(
            "Force re-prompting the style mapper, ignoring any cached "
            "style-mapping.json. Meaningful only with --master."
        ),
    )
    parser.add_argument(
        "--artifacts-dir",
        default=None,
        help=(
            "Directory for intermediate render artifacts (master-augmented.pptx, "
            "style-mapping.json, byo-audit-report.md, render-report.md). "
            "Default: <repo>/artifacts. Pipeline agents should pass "
            "presentations/{slug}/artifacts."
        ),
    )
    args = parser.parse_args()

    content_path = Path(args.content)
    if not content_path.exists():
        print(f"error: content file not found: {content_path}", file=sys.stderr)
        return 2

    # Validate flag combos.
    if not args.output and not args.pptx:
        print(
            "error: nothing to render — pass --output for PDF "
            "and/or --pptx for PPTX",
            file=sys.stderr,
        )
        return 2
    if args.master and not args.pptx:
        print(
            "warn: --master ignored without --pptx",
            file=sys.stderr,
        )
    if args.remap and not args.master:
        print(
            "warn: --remap ignored without --master",
            file=sys.stderr,
        )

    # Load + validate.
    try:
        content = pdfr.load_json(content_path)
    except json.JSONDecodeError as e:
        print(f"error: content.json is not valid JSON: {e}", file=sys.stderr)
        return 2

    try:
        manifest = pdfr.load_manifest(args.library)
        pdfr.validate_schema(content)
        pdfr.validate_against_manifest(content, manifest)
    except pdfr.RenderError as e:
        print(f"error: {e}", file=sys.stderr)
        return 3

    artifacts_dir = (
        Path(args.artifacts_dir) if args.artifacts_dir
        else REPO_ROOT / "artifacts"
    )

    pdf_status: str | None = None
    pdf_path: Path | None = None
    pdf_error: str | None = None
    pptx_status: str | None = None
    pptx_path: Path | None = None
    pptx_error: str | None = None
    pptx_warnings: list[str] = []

    # PPTX runs first so a PPTX failure halts before the PDF burn.
    if args.pptx:
        pptx_path = Path(args.pptx)
        master_path = Path(args.master) if args.master else None
        try:
            pptx_path, pptx_warnings = _run_pptx(
                content=content,
                library=args.library,
                manifest=manifest,
                pptx_path=pptx_path,
                master_path=master_path,
                remap=args.remap,
                artifacts_dir=artifacts_dir,
            )
            pptx_status = "rendered"
            print(
                f"rendered PPTX · library={args.library} · {pptx_path}",
                file=sys.stderr,
            )
        except RuntimeError as e:
            pptx_status = "failed"
            pptx_error = str(e)
            print(f"error: PPTX render failed: {e}", file=sys.stderr)
            _write_combined_report(
                artifacts_dir / "render-report.md",
                pdf_status=None,
                pdf_path=None,
                pdf_error=None,
                pptx_status=pptx_status,
                pptx_path=pptx_path,
                pptx_error=pptx_error,
                pptx_warnings=pptx_warnings,
            )
            return 3

    if args.output:
        pdf_path = Path(args.output)
        try:
            pdfr.render_pdf(
                content,
                args.library,
                pdf_path,
                keep_html=args.keep_html,
            )
            pdf_status = "rendered"
            print(
                f"rendered {len(content['pages'])} pages · "
                f"library={args.library} · {pdf_path}"
            )
        except pdfr.RenderError as e:
            pdf_status = "failed"
            pdf_error = str(e)
            print(f"error: {e}", file=sys.stderr)
            _write_combined_report(
                artifacts_dir / "render-report.md",
                pdf_status=pdf_status,
                pdf_path=pdf_path,
                pdf_error=pdf_error,
                pptx_status=pptx_status,
                pptx_path=pptx_path,
                pptx_error=pptx_error,
                pptx_warnings=pptx_warnings,
            )
            return 3

    _write_combined_report(
        artifacts_dir / "render-report.md",
        pdf_status=pdf_status,
        pdf_path=pdf_path,
        pdf_error=pdf_error,
        pptx_status=pptx_status,
        pptx_path=pptx_path,
        pptx_error=pptx_error,
        pptx_warnings=pptx_warnings,
    )

    return 0


if __name__ == "__main__":
    sys.exit(main())
