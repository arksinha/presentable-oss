#!/usr/bin/env python3
"""pdf_renderer — Jinja → HTML → Playwright → PDF.

Public API
----------
- `render_pdf(content, library, out_path, *, keep_html=False)` — top-level
  helper that runs the full pipeline: schema validate, manifest contract
  check, render page sections, build HTML shell, print to PDF.
- `RenderError` — raised on schema / manifest / library / IO failure.
- `CONTENT_SCHEMA` — the top-level JSON schema for `content.json`.

Internal helpers (kept module-level so the orchestrator and tests can reuse
them without rerunning the whole pipeline):
- `load_json`, `load_manifest`, `validate_schema`,
  `validate_against_manifest`, `render_field`, `format_date`,
  `render_page_sections`, `build_shell`, `html_to_pdf`.

Behavior is preserved verbatim from the original monolithic `render.py`
(Phase 0..14). The orchestrator (`render.py`) calls into this module and
optionally chains the PPTX pipeline.
"""
from __future__ import annotations

import json
import tempfile
from datetime import datetime
from pathlib import Path

from jinja2 import (
    Environment,
    FileSystemLoader,
    StrictUndefined,
    pass_context,
    select_autoescape,
)
from jsonschema import Draft202012Validator
from markupsafe import Markup
from playwright.sync_api import sync_playwright


REPO_ROOT = Path(__file__).resolve().parents[2]
TEMPLATES_ROOT = REPO_ROOT / "templates"


# Minimal top-level schema for content.json. Mirrors specs/artifact-flow.md.
# Deeper per-slide field checks happen against the manifest's field_contract.
CONTENT_SCHEMA: dict = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "required": ["library", "meta", "pages"],
    "properties": {
        "library": {"type": "string"},
        "meta": {
            "type": "object",
            "required": ["client_name", "deck_date", "confidentiality"],
            "properties": {
                "client_name": {"type": "string"},
                "deck_date": {"type": "string"},
                "confidentiality": {"type": "string"},
                "prepared_by": {"type": "string"},
                "firm_name": {"type": "string"},
            },
        },
        "pages": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "required": ["page_number", "slide_type", "fields"],
                "properties": {
                    "page_number": {"type": "integer", "minimum": 1},
                    "slide_type": {"type": "string"},
                    "slug": {"type": "string"},
                    "section_number": {"type": "integer", "minimum": 1},
                    "section_name": {"type": "string"},
                    "fields": {"type": "object"},
                    "evidence": {"type": "array"},
                },
            },
        },
    },
}


class RenderError(Exception):
    pass


def format_date(value: str | None, fmt: str = "%B %-d, %Y") -> str:
    """Jinja filter: ISO date ('2026-04-30') → 'April 30, 2026'.
    Passthrough on parse failure."""
    if not value:
        return ""
    try:
        return datetime.strptime(value, "%Y-%m-%d").strftime(fmt)
    except (ValueError, TypeError):
        return str(value)


def load_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def load_manifest(library: str) -> dict:
    manifest_path = TEMPLATES_ROOT / library / "manifest.json"
    if not manifest_path.exists():
        raise RenderError(
            f"library '{library}' not found — expected {manifest_path}"
        )
    return load_json(manifest_path)


def validate_schema(content: dict) -> None:
    validator = Draft202012Validator(CONTENT_SCHEMA)
    errors = sorted(validator.iter_errors(content), key=lambda e: e.path)
    if errors:
        msgs = []
        for e in errors:
            loc = "/".join(str(p) for p in e.path) or "<root>"
            msgs.append(f"  at {loc}: {e.message}")
        raise RenderError(
            "content.json failed top-level schema validation:\n" + "\n".join(msgs)
        )


def validate_against_manifest(content: dict, manifest: dict) -> None:
    """Sanity check — full field enforcement lives in pre-render-validator.
    This pass catches structural problems that would blow up Jinja."""
    slide_types = manifest["slide_types"]
    errors: list[str] = []
    for page in content["pages"]:
        pn = page["page_number"]
        stype = page["slide_type"]
        if stype not in slide_types:
            errors.append(
                f"page {pn}: slide_type '{stype}' not declared in manifest"
            )
            continue
        contract = slide_types[stype]["field_contract"]
        fields = page.get("fields") or {}
        for fname, spec in contract.items():
            if spec.get("required") and fname not in fields:
                errors.append(
                    f"page {pn} ({stype}): missing required field '{fname}'"
                )
    if errors:
        raise RenderError(
            "content.json failed manifest contract check:\n  - "
            + "\n  - ".join(errors)
        )


@pass_context
def render_field(ctx, field):
    """Render a typed field value via the matching `_<type>.html` partial.

    Accepts:
      - dict with `type` in {"table", "image"} — rendered via `_table.html`
        or `_image.html` partials in the active library's templates dir.
      - string or any non-dict scalar — passed through unchanged.
      - dict without a recognized `type` — passed through as repr (defensive;
        validator should have caught it before render).

    Templates use this filter when a field may be either a string or a typed
    dict, e.g. {{ page.fields.foo | render_field | safe }}. See
    specs/archetypes.md "Tables and images".
    """
    if not isinstance(field, dict):
        return field
    ftype = field.get("type")
    if ftype not in ("table", "image"):
        return str(field)
    env = ctx.environment
    partial = env.get_template(f"_{ftype}.html")
    return Markup(partial.render(field=field))


def render_page_sections(content: dict, library: str, manifest: dict) -> list[str]:
    tpl_dir = TEMPLATES_ROOT / library / "templates"
    env = Environment(
        loader=FileSystemLoader(str(tpl_dir)),
        autoescape=select_autoescape(enabled_extensions=("html",)),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["format_date"] = format_date
    env.filters["render_field"] = render_field
    meta = content["meta"]
    pages = content["pages"]
    page_total = len(pages)
    # Absolute file:// URL to the library's assets directory. Templates can
    # reference it for img src on logos and any other asset URLs that need
    # to resolve correctly under Playwright's file:// navigation. CSS uses
    # the same value via the build_shell rewrite of url("../assets/...").
    assets_url = (TEMPLATES_ROOT / library / "assets").resolve().as_uri()
    sections: list[str] = []
    for page in pages:
        stype = page["slide_type"]
        template_file = manifest["slide_types"][stype]["template_file"]
        tpl = env.get_template(template_file)
        sections.append(
            tpl.render(
                page=page,
                meta=meta,
                page_total=page_total,
                manifest=manifest,
                assets_url=assets_url,
            )
        )
    return sections


def build_shell(sections: list[str], library: str, manifest: dict) -> str:
    lib_dir = TEMPLATES_ROOT / library
    tokens_css = (lib_dir / "styles" / "tokens.css").read_text(encoding="utf-8")
    base_css = (lib_dir / "styles" / "base.css").read_text(encoding="utf-8")
    components_css = (lib_dir / "styles" / "components.css").read_text(encoding="utf-8")

    # base.css uses relative paths like url("../assets/fonts/Foo.woff2") so the
    # file is readable on its own. Once it's inlined into the HTML, relative
    # paths would resolve against the HTML document URL — which may be a temp
    # file anywhere on disk. Rewrite to absolute file:// so the fonts resolve
    # regardless of how Playwright loads the document.
    assets_url = (lib_dir / "assets").resolve().as_uri()  # file:///.../library/assets
    base_css = base_css.replace('url("../assets/', f'url("{assets_url}/')
    base_css = base_css.replace("url('../assets/", f"url('{assets_url}/")

    page_w = manifest["page_size"]["width_px"]
    page_h = manifest["page_size"]["height_px"]
    body = "\n".join(sections)
    return (
        "<!DOCTYPE html>\n"
        "<html lang=\"en\">\n"
        "<head>\n"
        "<meta charset=\"utf-8\">\n"
        "<title>Deck</title>\n"
        "<style>\n"
        f"@page {{ size: {page_w}px {page_h}px; margin: 0; }}\n"
        f"{tokens_css}\n{base_css}\n{components_css}\n"
        "</style>\n"
        "</head>\n"
        f"<body>\n{body}\n</body>\n"
        "</html>\n"
    )


def html_to_pdf(html: str, output_path: Path, manifest: dict) -> None:
    page_w = manifest["page_size"]["width_px"]
    page_h = manifest["page_size"]["height_px"]
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Write HTML to a temp file and navigate via file:// so the document
    # origin matches the absolute file:// URLs in @font-face. Chromium blocks
    # cross-origin font loads — with set_content() the document is about:blank
    # and the file:// fonts silently fail, yielding fallback glyphs.
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".html", delete=False, encoding="utf-8"
    ) as tmp:
        tmp.write(html)
        tmp_path = Path(tmp.name)

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            try:
                ctx = browser.new_context(viewport={"width": page_w, "height": page_h})
                page = ctx.new_page()
                page.goto(tmp_path.resolve().as_uri(), wait_until="networkidle")
                # Wait for web fonts to load before printing — otherwise we get fallbacks.
                page.evaluate("() => document.fonts.ready")
                page.pdf(
                    path=str(output_path),
                    width=f"{page_w}px",
                    height=f"{page_h}px",
                    print_background=True,
                    prefer_css_page_size=True,
                    margin={"top": "0", "right": "0", "bottom": "0", "left": "0"},
                )
            finally:
                browser.close()
    finally:
        tmp_path.unlink(missing_ok=True)


def render_pdf(
    content: dict,
    library: str,
    out_path: Path,
    *,
    keep_html: bool = False,
) -> None:
    """Render content.json + a template library to a multi-page PDF.

    Validates content against `CONTENT_SCHEMA`, then against the library
    manifest's `field_contract` (declared-required fields only — the
    pre-render-validator enforces voice and limits separately). Renders
    each page's Jinja template, inlines the library's three CSS files +
    @page rule, and prints via Playwright/chromium with
    `prefer_css_page_size` and zero margins. Page size and viewport
    come from the manifest.

    Raises `RenderError` on schema, contract, or library failures. IO
    errors propagate.
    """
    out_path = Path(out_path)
    manifest = load_manifest(library)
    validate_schema(content)
    validate_against_manifest(content, manifest)

    sections = render_page_sections(content, library, manifest)
    html = build_shell(sections, library, manifest)

    if keep_html:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        (out_path.with_suffix(".html")).write_text(html, encoding="utf-8")

    html_to_pdf(html, out_path, manifest)
