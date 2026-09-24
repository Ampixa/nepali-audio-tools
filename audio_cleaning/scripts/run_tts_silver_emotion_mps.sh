#!/bin/bash
set -euo pipefail

# Add emotion predictions on a preflighted remote Apple worker using MPS.
# Assumes run_all_acoustic_enrichment.sh has produced tts_silver_enriched.jsonl.

MIN_MEMORY_BYTES=${MIN_HEAVY_WORKER_MEMORY_BYTES:-34359738368}

ACOUSTIC_ROOT="/Volumes/T9/asr_work/tts_ready_acoustic_20260615"
ACOUSTIC_MANIFEST="$ACOUSTIC_ROOT/tts_silver_enriched.jsonl"
OUT_MANIFEST="$ACOUSTIC_ROOT/tts_silver_emotion_enriched.jsonl"

PYTHON="/Volumes/T9/asr_work/venvs/tts_clean/bin/python"
SCRIPT="/Volumes/T9/asr_work/g2p_asr_tools/ASR/scripts/add_emotion_to_enriched_manifest.py"

export PYTHONUNBUFFERED=1

if [ "$(uname -s)" != "Darwin" ]; then
  echo "ERROR: MPS emotion enrichment requires a remote Apple worker"
  exit 2
fi

MEMORY_BYTES=$(sysctl -n hw.memsize 2>/dev/null || true)
if [ -z "$MEMORY_BYTES" ] || [ "$MEMORY_BYTES" -lt "$MIN_MEMORY_BYTES" ]; then
  echo "ERROR: refusing heavy MPS work on a host below 32 GiB RAM"
  exit 2
fi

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
