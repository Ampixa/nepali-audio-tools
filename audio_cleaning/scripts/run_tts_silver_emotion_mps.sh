#!/bin/bash
set -uo pipefail

# Add emotion predictions to the TTS silver acoustic-only manifest using MPS.
# Assumes run_all_acoustic_enrichment.sh has produced tts_silver_enriched.jsonl.

ACOUSTIC_ROOT="/Volumes/T9/asr_work/tts_ready_acoustic_20260615"
ACOUSTIC_MANIFEST="$ACOUSTIC_ROOT/tts_silver_enriched.jsonl"
OUT_MANIFEST="$ACOUSTIC_ROOT/tts_silver_emotion_enriched.jsonl"

PYTHON="/Volumes/T9/asr_work/venvs/tts_clean/bin/python"
SCRIPT="/Volumes/T9/asr_work/g2p_asr_tools/ASR/scripts/add_emotion_to_enriched_manifest.py"

export PYTHONUNBUFFERED=1

if [ ! -f "$ACOUSTIC_MANIFEST" ]; then
  echo "ERROR: acoustic manifest not found: $ACOUSTIC_MANIFEST"
  exit 1
fi

echo "$(date -Iseconds) starting emotion enrichment on TTS silver"
"$PYTHON" "$SCRIPT" \
  --manifest "$ACOUSTIC_MANIFEST" \
  --out-manifest "$OUT_MANIFEST" \
  --batch-size 256 \
  --device mps \
  2>&1 | tee "$ACOUSTIC_ROOT/tts_silver_emotion_enrichment.log"

echo "$(date -Iseconds) emotion enrichment complete: $(wc -l < "$OUT_MANIFEST" | tr -d ' ') rows"
