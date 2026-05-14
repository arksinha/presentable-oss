# pdf_renderer — methodology

Companion spec for `.claude/skills/pdf_renderer.py`. The PDF half of the
two-format renderer; the PPTX half lives in `pptx_master_builder` →
`pptx_injector` → `pptx_populator`. The orchestrator at the repo root
(`render.py`) drives both.

## Public API

```python
def render_pdf(content: dict, library: str, out_path: Path,
               *, keep_html: bool = False) -> None
```

Validates `content` against `CONTENT_SCHEMA` (top-level shape) and the
library manifest's per-slide-type `field_contract` (declared-required
fields only — voice, char/word limits, evidence, specificity, footer
tokens, and caveat density are the pre-render-validator's job). Renders
each page's Jinja template, inlines the library's three CSS files +
`@page` rule, and prints via Playwright/chromium with
`prefer_css_page_size` and zero margins.

Raises `RenderError` on schema / contract / library failures. IO errors
propagate.

`keep_html=True` writes the assembled HTML next to the PDF, useful for
debugging template / CSS issues.

## Internal helpers

Each is exposed at module level so the orchestrator can run partial
pipelines (e.g. validate without printing) without duplicating logic:

- `load_json(path)` — read + decode a JSON file. Raises on invalid JSON.
- `load_manifest(library)` — read `templates/{library}/manifest.json`.
  Raises `RenderError` if the library directory is missing.
- `validate_schema(content)` — top-level JSON Schema check.
- `validate_against_manifest(content, manifest)` — per-page declared-
  required field check. Catches structural problems that would blow up
  inside Jinja under `StrictUndefined`.
- `render_page_sections(content, library, manifest)` — builds a Jinja
  `Environment`, resolves each page's template, returns a list of
  rendered HTML strings (one per page).
- `build_shell(sections, library, manifest)` — wraps the per-page
  sections into a complete HTML document. Inlines `tokens.css`,
  `base.css`, `components.css` and rewrites relative `url("../assets/...")`
  references in `base.css` to absolute `file://` URLs (so fonts resolve
  under Playwright's temp-file navigation).
- `html_to_pdf(html, out_path, manifest)` — writes the HTML to a temp
  file, opens it in chromium, waits for `networkidle` and
  `document.fonts.ready` (critical — omitting the fonts wait produces
  fallback-font PDFs), prints with the manifest's page size.
- `render_field` — Jinja filter dispatching dict-typed fields to
  `_table.html` / `_image.html` partials. Strings / non-dict scalars
  pass through.
- `format_date` — Jinja filter for ISO-date → human format.

## Why the helpers are public

Tests, the orchestrator, and (eventually) external skills may need to
load + validate without printing — separating the steps lets them do
that without re-running the entire pipeline. The CLI in `render.py`
calls them in sequence; library users can stop at validation if they
just want to know whether `content.json` is acceptable.

## Behavior preservation

This module is the verbatim Phase 0..14 PDF pipeline, just relocated.
Output is byte-equivalent to the pre-refactor `render.py` modulo the
PDF's embedded `/CreationDate`. Structure (page count, dimensions,
embedded fonts, outline) is identical. If the byte-equivalence test
fails, that is the regression — debug `render_page_sections` /
`build_shell` first.

## Exit codes

This module raises rather than exits. The orchestrator (`render.py`)
maps:

- `RenderError` → exit code 3 (schema / contract / library bad).
- `FileNotFoundError` / IO → exit code 2.
- Anything else → propagates as a Python traceback.

## Test pattern

The renderer is exercised end-to-end by:

- `tools/test_diff_pptx.py` (indirect; PPTX side compares against the
  same content.json the PDF reads).
- The CLI smoke test: `python3 render.py --content
  templates/consulting-style-bold/samples/content.json --output
  /tmp/regression.pdf`. Should match `samples/sample.pdf` modulo the
  CreationDate.

There is no dedicated `test_pdf_renderer.py` — Playwright is too heavy
to spin up per assertion. Validation logic is exercised indirectly via
`pre_render_validator` and the byte-equivalence smoke test.
