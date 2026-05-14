#!/usr/bin/env bash
# End-to-end PPTX smoke — generates a deck for one slide_type from samples/content.json.
#
# Usage: tools/smoke_pptx.sh <library> <slide_type> [out_dir]
#
# Pipeline: pptx_master_builder -> pptx_injector -> pptx_populator. The script
# filters templates/{library}/samples/content.json down to a single page of the
# requested slide_type, then runs the three skills against it.
#
# Exit 0 = deck written to $OUT/deck.pptx. Any non-zero exit propagates from the
# underlying skill (see each skill's CLI exit-code table).

set -euo pipefail

LIB="${1:?library required (e.g. consulting-style-bold)}"
STYPE="${2:?slide_type required (e.g. cover)}"
OUT="${3:-/tmp/smoke-${LIB}-${STYPE}}"

mkdir -p "$OUT"

python3 .claude/skills/pptx_master_builder.py \
    --library "$LIB" \
    --out "$OUT/master.pptx"

python3 .claude/skills/pptx_injector.py \
    --master "$OUT/master.pptx" \
    --library "$LIB" \
    --slide-type "$STYPE"

python3 - "$LIB" "$STYPE" "$OUT/content.json" <<'PY'
import json, sys
lib, stype, out = sys.argv[1], sys.argv[2], sys.argv[3]
with open(f"templates/{lib}/samples/content.json", encoding="utf-8") as f:
    src = json.load(f)
src["pages"] = [p for p in src["pages"] if p["slide_type"] == stype][:1]
if not src["pages"]:
    sys.stderr.write(f"smoke_pptx: no page of slide_type={stype!r} in {lib} samples\n")
    sys.exit(2)
with open(out, "w", encoding="utf-8") as f:
    json.dump(src, f, indent=2)
PY

python3 .claude/skills/pptx_populator.py \
    --master "$OUT/master.pptx" \
    --content "$OUT/content.json" \
    --library "$LIB" \
    --out "$OUT/deck.pptx"

echo "wrote $OUT/deck.pptx"
