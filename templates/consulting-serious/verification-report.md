# Verification Report — consulting-serious

**Date:** 2026-04-25
**Reference:** /Users/anuragsinha/presentation/templates/consulting-serious/samples/sample.pdf
**Verdict:** **PASS_WITH_NOTES**
**Retry pass:** 0 (budget remaining: 3)

**Findings:** 0 error · 6 warning · 4 note · 7 skipped

## Layer 1 — Fidelity

### F1 — WARNING

Palette token --color-accent (#1a2847) has no near-match in the reference's dominant colors. Nearest: #001020 (distance=52.7, threshold=50).

**Remediation:** Either pick a hex closer to #001020 from the reference's palette, or confirm the divergence is intentional.

**Targets:**
- `/Users/anuragsinha/presentation/templates/consulting-serious/manifest.json`
- `/Users/anuragsinha/presentation/templates/consulting-serious/styles/tokens.css`

### F1 — WARNING

Palette token --color-warm (#c97b4a) has no near-match in the reference's dominant colors. Nearest: #808080 (distance=90.9, threshold=50).

**Remediation:** Either pick a hex closer to #808080 from the reference's palette, or confirm the divergence is intentional.

**Targets:**
- `/Users/anuragsinha/presentation/templates/consulting-serious/manifest.json`
- `/Users/anuragsinha/presentation/templates/consulting-serious/styles/tokens.css`

### F2 — SKIPPED

F2: vision assessment not provided. Driver-side judgment required.

### F3 — SKIPPED

F3: vision assessment not provided. Driver-side judgment required.

### F4 — SKIPPED

F4: vision assessment not provided. Driver-side judgment required.

### F5 — SKIPPED

F5: vision assessment not provided. Driver-side judgment required.

### F6 — SKIPPED

F6: vision assessment not provided. Driver-side judgment required.

## Layer 2 — Internal consistency

### C1 — WARNING

styles/components.css: hex color(s) ['#a8b0be', '#f3f0ea'] not in manifest palette and not in universal exemption list.

**Remediation:** Move the color into the manifest palette as a named token, or replace the literal with the closest existing token.

**Targets:**
- `/Users/anuragsinha/presentation/templates/consulting-serious/styles/components.css`

### C2 — WARNING

styles/components.css: literal font-size value(s) ['72px', '24px', '13px', '17px', '20px', '12px', '22px', '18px', '13px', '13px', '11px', '16px', '18px', '16px', '20px', '52px', '30px', '20px', '48px', '18px', '22px', '17px', '22px', '18px', '18px', '16px', '15px', '17px', '13px', '72px', '24px', '12px', '16px'] — should reference --text-* tokens.

**Remediation:** Replace literal pixel sizes with var(--text-*) tokens declared in tokens.css.

**Targets:**
- `/Users/anuragsinha/presentation/templates/consulting-serious/styles/components.css`

### C3 — NOTE

Footer treatment: 2 expected overrides (['cover.html', 'section-break.html']); rest inherit from _base.html.

### C4 — NOTE

Section-marker treatment: 4 overrides; rest inherit.

### C5 — NOTE

Manifest does not declare a logo block — logo placement check N/A.

## Layer 3 — Render quality

### R1 — NOTE

Sample rendered successfully: /Users/anuragsinha/presentation/templates/consulting-serious/samples/sample.pdf

### R3 — WARNING

post-render L1 on page 1: page 1: .cover-title overflows by 10px (scrollH=166/clientH=156, 'From $180M to $500M — the second act for Halcyon without bre')

**Remediation:** Routed by post_render_validator to Writer.

**Targets:**
- `/Users/anuragsinha/presentation/templates/consulting-serious/samples/post-render-report.md`

### R3 — WARNING

post-render L1 on page 9: page 9: .sb-title overflows by 11px (scrollH=86/clientH=75, 'The Approach')

**Remediation:** Routed by post_render_validator to Writer.

**Targets:**
- `/Users/anuragsinha/presentation/templates/consulting-serious/samples/post-render-report.md`

## Layer 4 — Aesthetic match

### A1 — SKIPPED

A1: vision assessment not provided. Driver-side judgment required.

### A2 — SKIPPED

A2: vision assessment not provided. Driver-side judgment required.
