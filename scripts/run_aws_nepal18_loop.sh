#!/usr/bin/env bash
set -euo pipefail

# Disk-safe overnight runner for the 18 Nepal Bible ids selected for this job.
# It runs one Bible id at a time so processing starts as soon as the first
# download finishes and aggregate manifests keep growing throughout the run.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="${ROOT:-$HOME/noiseremover_nepal18_timed_pipeline}"
IDS="${IDS:-LBRWBT APHWBT KYVDPI THRIEM GVRWBT DHIDPI RJSMTS SUZWBT THLWYI NEWNCL RAVFUL TAJWBT KLENLI LIFWBT XSRXSR NPIBIB NPIDPI THLDPI}"
RESET_MANIFESTS_FIRST="${RESET_MANIFESTS_FIRST:-1}"

first=1
for bible_id in $IDS; do
  if [[ "$first" == "1" ]]; then
    reset="$RESET_MANIFESTS_FIRST"
    first=0
  else
    reset=0
  fi

  BIBLE_IDS="$bible_id" \
  PROCESS_BIBLE_IDS="$bible_id" \
  ROOT="$ROOT" \
  RESET_MANIFESTS="$reset" \
  KEEP_INTERMEDIATES="${KEEP_INTERMEDIATES:-0}" \
  KEEP_CLEANED="${KEEP_CLEANED:-0}" \
  DIARIZE_TIMED_CHAPTERS="${DIARIZE_TIMED_CHAPTERS:-0}" \
  KEEP_DIARIZED_SEGMENTS="${KEEP_DIARIZED_SEGMENTS:-0}" \
  MAX_AUDIO_FILESETS="${MAX_AUDIO_FILESETS:-1}" \
  "$SCRIPT_DIR/run_aws_nepal_language_pipeline.sh"
done
