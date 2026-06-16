#!/usr/bin/env bash
set -euo pipefail

OUT="${1:-/Volumes/TRANSCEND/bible_brain_nepal}"
TSV="${TSV:-$HOME/Downloads/bible_recordings.tsv}"

mkdir -p "$OUT/_logs"

./scripts/download_bible_brain.py \
  --tsv "$TSV" \
  --all-nepal \
  --out "$OUT" \
  --sleep 0.05 \
  --text-types text_json text_plain \
  > "$OUT/_logs/all-nepal.log" 2>&1
