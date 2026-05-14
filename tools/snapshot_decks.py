#!/usr/bin/env python3
"""snapshot_decks — rasterize a PDF and a PPTX into per-page PNGs and
produce side-by-side composites so layout drift between the two
renderings is visible at a glance.

Usage:
    # Snapshot everything, side-by-side per page:
    python3 tools/snapshot_decks.py \\
        --pdf  templates/consulting-style-bold/samples/sample.pdf \\
        --pptx templates/consulting-style-bold/samples/sample.pptx \\
        --out  /tmp/snap

    # Single-page iteration mode (faster when iterating on one fix):
    python3 tools/snapshot_decks.py --pdf X --pptx Y --out /tmp/snap --page 7

Outputs (under --out):
    pdf/page-NN.png          one PNG per PDF page
    pptx/slide-NN.png        one PNG per PPTX slide
    sidebyside/page-NN.png   PDF (left) | PPTX (right), with a small label strip

Requires `pdftoppm` and `soffice` (LibreOffice headless) on PATH. PIL is
already a project dependency (Pillow).
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _require(tool: str) -> str:
    """Resolve a CLI tool or exit with a helpful message."""
    path = shutil.which(tool)
    if path:
        return path
    # Soffice ships inside LibreOffice.app on macOS and isn't always on PATH.
    if tool == "soffice":
        mac_default = Path("/Applications/LibreOffice.app/Contents/MacOS/soffice")
        if mac_default.exists():
            return str(mac_default)
    print(
        f"error: required tool '{tool}' not found on PATH. "
        f"Install it (e.g. `brew install --cask libreoffice` for soffice, "
        f"`brew install poppler` for pdftoppm) and re-run.",
        file=sys.stderr,
    )
    sys.exit(2)


def _run(cmd: list[str], *, cwd: Path | None = None) -> None:
    res = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if res.returncode != 0:
        print(f"error: command failed: {' '.join(cmd)}", file=sys.stderr)
        if res.stdout.strip():
            print("--- stdout ---", file=sys.stderr)
            print(res.stdout, file=sys.stderr)
        if res.stderr.strip():
            print("--- stderr ---", file=sys.stderr)
            print(res.stderr, file=sys.stderr)
        sys.exit(3)


# ---------------------------------------------------------------------------
# Rasterizers
# ---------------------------------------------------------------------------


def rasterize_pdf(pdf: Path, out_dir: Path, *, dpi: int) -> list[Path]:
    """Rasterize a PDF into per-page PNGs via pdftoppm.

    Returns the list of PNG paths in page order. pdftoppm names files
    `page-1.png`, `page-2.png`, ... — we rename to zero-padded so
    composite output sorts correctly when there are 10+ pages.
    """
    pdftoppm = _require("pdftoppm")
    out_dir.mkdir(parents=True, exist_ok=True)
    # pdftoppm uses the prefix + a 1-based page number with NO padding.
    # We post-rename to zero-pad.
    _run([pdftoppm, "-png", "-r", str(dpi), str(pdf), str(out_dir / "page")])
    raw = sorted(out_dir.glob("page-*.png"))
    paths: list[Path] = []
    for p in raw:
        # pdftoppm writes `page-N.png` (no padding) or `page-NN.png` when
        # there are 10–99 pages. Normalize everything to zero-padded.
        stem_n = p.stem.split("-", 1)[1]
        new = p.with_name(f"page-{int(stem_n):02d}.png")
        if new != p:
            p.rename(new)
        paths.append(new)
    return sorted(paths)


def rasterize_pptx(pptx: Path, out_dir: Path, *, dpi: int) -> list[Path]:
    """Convert PPTX -> PDF via LibreOffice headless, then PDF -> PNGs.

    LibreOffice's `--convert-to pdf` is the most reliable headless route
    on macOS without granting PowerPoint TCC permissions; pptx-to-png
    directly is supported via `--convert-to png` but only exports the
    first slide, so we route via PDF.
    """
    soffice = _require("soffice")
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        # `--outdir <dir>` writes <stem>.pdf under that dir.
        _run([
            soffice,
            "--headless",
            "--convert-to", "pdf",
            "--outdir", str(tmp_path),
            str(pptx),
        ])
        produced = list(tmp_path.glob("*.pdf"))
        if not produced:
            print(
                f"error: soffice did not produce a PDF for {pptx}",
                file=sys.stderr,
            )
            sys.exit(3)
        pdf_path = produced[0]
        # Now rasterize the intermediate PDF. Reuse rasterize_pdf which
        # writes page-NN.png; rename to slide-NN.png for clarity.
        tmp_png_dir = tmp_path / "pngs"
        rasterize_pdf(pdf_path, tmp_png_dir, dpi=dpi)
        paths: list[Path] = []
        for p in sorted(tmp_png_dir.glob("page-*.png")):
            n = int(p.stem.split("-", 1)[1])
            target = out_dir / f"slide-{n:02d}.png"
            shutil.move(str(p), str(target))
            paths.append(target)
        return sorted(paths)


# ---------------------------------------------------------------------------
# Side-by-side composite
# ---------------------------------------------------------------------------


def _load_label_font(size: int = 28) -> ImageFont.ImageFont:
    """Pick a readable system font, falling back to PIL default."""
    candidates = [
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


def make_sidebyside(
    pdf_png: Path,
    pptx_png: Path,
    out: Path,
    *,
    max_width: int = 2400,
    label: str | None = None,
) -> None:
    """Compose PDF (left) and PPTX (right) into one PNG with a label strip.

    Both source images are resized to the same height (a deck rendered at
    16:9 has consistent height per page). The composite width is capped
    at `max_width` to keep the output small enough for quick inspection.
    """
    pdf_img = Image.open(pdf_png).convert("RGB")
    pptx_img = Image.open(pptx_png).convert("RGB")

    # Match heights — scale PPTX to PDF's height (PDF is the reference).
    if pptx_img.height != pdf_img.height:
        new_w = int(pptx_img.width * pdf_img.height / pptx_img.height)
        pptx_img = pptx_img.resize((new_w, pdf_img.height), Image.LANCZOS)

    divider_w = 4
    raw_w = pdf_img.width + divider_w + pptx_img.width
    raw_h = pdf_img.height

    scale = min(1.0, max_width / raw_w)
    canvas_w = int(raw_w * scale)
    canvas_h = int(raw_h * scale)
    pdf_resized = pdf_img.resize(
        (int(pdf_img.width * scale), canvas_h), Image.LANCZOS
    )
    pptx_resized = pptx_img.resize(
        (int(pptx_img.width * scale), canvas_h), Image.LANCZOS
    )

    label_h = 36
    composite = Image.new(
        "RGB",
        (canvas_w, canvas_h + label_h),
        color=(240, 240, 240),
    )
    composite.paste(pdf_resized, (0, label_h))
    composite.paste(
        pptx_resized,
        (pdf_resized.width + int(divider_w * scale), label_h),
    )

    draw = ImageDraw.Draw(composite)
    font = _load_label_font(20)
    left_label = "PDF (reference)"
    right_label = "PPTX"
    if label:
        left_label = f"{label} · PDF"
        right_label = f"{label} · PPTX"
    draw.text((12, 8), left_label, fill=(40, 40, 40), font=font)
    draw.text(
        (pdf_resized.width + int(divider_w * scale) + 12, 8),
        right_label,
        fill=(40, 40, 40),
        font=font,
    )
    # Thin divider between the two
    draw.rectangle(
        [
            pdf_resized.width,
            label_h,
            pdf_resized.width + int(divider_w * scale),
            label_h + canvas_h,
        ],
        fill=(180, 180, 180),
    )

    out.parent.mkdir(parents=True, exist_ok=True)
    composite.save(out, format="PNG")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pdf", required=True, type=Path, help="Source PDF")
    ap.add_argument("--pptx", required=True, type=Path, help="Source PPTX")
    ap.add_argument(
        "--out",
        required=True,
        type=Path,
        help="Output directory (will be created if missing)",
    )
    ap.add_argument(
        "--page",
        type=int,
        default=None,
        help="If set, only emit the side-by-side composite for this 1-based "
        "page number (still rasterizes all pages once, then keeps only the "
        "requested composite).",
    )
    ap.add_argument(
        "--dpi",
        type=int,
        default=150,
        help="Rasterization DPI for both PDF and intermediate PPTX→PDF "
        "(default 150; 200+ is sharper but slower).",
    )
    ap.add_argument(
        "--max-width",
        type=int,
        default=2400,
        help="Maximum side-by-side composite width in pixels (default 2400).",
    )
    args = ap.parse_args()

    if not args.pdf.exists():
        print(f"error: --pdf not found: {args.pdf}", file=sys.stderr)
        return 2
    if not args.pptx.exists():
        print(f"error: --pptx not found: {args.pptx}", file=sys.stderr)
        return 2

    out = args.out
    pdf_dir = out / "pdf"
    pptx_dir = out / "pptx"
    side_dir = out / "sidebyside"
    out.mkdir(parents=True, exist_ok=True)
    # Wipe stale rasterizations so old page numbering doesn't linger.
    for d in (pdf_dir, pptx_dir, side_dir):
        if d.exists():
            shutil.rmtree(d)

    pdf_pngs = rasterize_pdf(args.pdf, pdf_dir, dpi=args.dpi)
    pptx_pngs = rasterize_pptx(args.pptx, pptx_dir, dpi=args.dpi)

    pdf_by_n = {int(p.stem.split("-", 1)[1]): p for p in pdf_pngs}
    pptx_by_n = {int(p.stem.split("-", 1)[1]): p for p in pptx_pngs}
    common = sorted(set(pdf_by_n) & set(pptx_by_n))
    only_pdf = sorted(set(pdf_by_n) - set(pptx_by_n))
    only_pptx = sorted(set(pptx_by_n) - set(pdf_by_n))

    pages_to_do = [args.page] if args.page is not None else common
    if args.page is not None and args.page not in common:
        print(
            f"error: --page {args.page} not present in both decks "
            f"(pdf has {sorted(pdf_by_n)}, pptx has {sorted(pptx_by_n)})",
            file=sys.stderr,
        )
        return 2

    for n in pages_to_do:
        make_sidebyside(
            pdf_by_n[n],
            pptx_by_n[n],
            side_dir / f"page-{n:02d}.png",
            max_width=args.max_width,
            label=f"Page {n}",
        )

    print(f"rasterized {len(pdf_pngs)} PDF pages and {len(pptx_pngs)} PPTX slides")
    if args.page is not None:
        print(f"side-by-side: {side_dir / f'page-{args.page:02d}.png'}")
    else:
        print(f"side-by-side composites in: {side_dir}")
    if only_pdf:
        print(f"note: PDF has extra pages: {only_pdf}", file=sys.stderr)
    if only_pptx:
        print(f"note: PPTX has extra slides: {only_pptx}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    sys.exit(main())
