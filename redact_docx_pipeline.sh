#!/usr/bin/env bash
# redact_docx_pipeline.sh
# ========================
# End-to-end: unpack a .docx, merge split runs, redact PII in place,
# repack. Preserves all formatting/tables/pagination.
#
# Usage:
#   ./redact_docx_pipeline.sh input.docx output_REDACTED.docx [--no-generic-names]
set -euo pipefail

INPUT="$(realpath "$1")"
OUTPUT="$(mkdir -p "$(dirname "$2")" && cd "$(dirname "$2")" && pwd)/$(basename "$2")"
shift 2
EXTRA_FLAGS="$@"

WORKDIR=$(mktemp -d)
trap 'rm -rf "$WORKDIR"' EXIT

echo "Unpacking $INPUT ..."
unzip -q "$INPUT" -d "$WORKDIR"
find "$WORKDIR" -type l -delete

echo "Merging split runs ..."
python3 "$(dirname "$0")/merge_runs.py" "$WORKDIR"

echo "Detecting and redacting PII ..."
python3 "$(dirname "$0")/redact_docx.py" "$WORKDIR/word/document.xml" \
    --entities-json "$(dirname "$OUTPUT")/entities_found.json" \
    --mapping-json "$(dirname "$OUTPUT")/mapping.json" \
    $EXTRA_FLAGS

echo "Repacking to $OUTPUT ..."
rm -f "$OUTPUT"
(cd "$WORKDIR" && zip -Xrq "$OUTPUT" . -x ".*")

echo "Done -> $OUTPUT"
