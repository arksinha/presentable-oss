# Shared source files

This directory holds input material that applies to **every** pitch — firm bio, house style notes, default logos, boilerplate transcripts, capability decks.

Pitch-specific input goes in `presentations/{slug}/source/` instead.

When the Researcher ingests files for a pitch it reads both folders. Files from this folder are tagged `[from-file: common/<name>]` in the research brief; per-slug files are tagged `[from-file: <name>]`. If the same filename appears in both, the per-slug file wins and the Researcher notes the shadow in the brief preamble.
