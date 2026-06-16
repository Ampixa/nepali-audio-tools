#!/bin/bash
set -euo pipefail

PACKAGE_ROOT="/Volumes/T9/asr_work/tts_audio_unique_prefinal_package_20260614"
OUT_ROOT="/Volumes/T9/asr_work/tts_silver_enriched_20260615"
SCRIPT="/Volumes/T9/asr_work/g2p_asr_tools/ASR/scripts/enrich_tts_silver_with_emotion_and_acoustics.py"
PYTHON="/Volumes/T9/asr_work/venvs/tts_clean/bin/python"
MODEL="superb/wav2vec2-base-superb-er"

mkdir -p "$OUT_ROOT"

for lane in broader_review_v1 broader_batch2_after_active90 candidate_deep podcast_extra_20260613 podcast_extra_incremental_dabali_20260613 broader_remaining_after_batch2_20260613; do
  manifest="$PACKAGE_ROOT/$lane/manifests/manifest_audio_unique_prefinal.jsonl"
  out_manifest="$OUT_ROOT/${lane}_enriched.jsonl"
  log="$OUT_ROOT/${lane}_enrichment.log"

  if [ -f "$manifest" ]; then
    echo "$(date -Iseconds) starting $lane -> $out_manifest" | tee -a "$log"
    "$PYTHON" "$SCRIPT" \
      --manifest "$manifest" \
      --package-root "$PACKAGE_ROOT" \
      --out-manifest "$out_manifest" \
      --model "$MODEL" \
      --batch-size 16 \
      --device cpu \
      >> "$log" 2>&1
    echo "$(date -Iseconds) finished $lane" | tee -a "$log"
  else
    echo "$(date -Iseconds) manifest missing for $lane: $manifest" | tee -a "$log"
  fi
done

echo "$(date -Iseconds) all lanes complete" | tee -a "$OUT_ROOT/all_done.log"
