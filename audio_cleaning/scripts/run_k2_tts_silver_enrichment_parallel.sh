#!/bin/bash
set -uo pipefail

PACKAGE_ROOT="/Volumes/T9/asr_work/tts_audio_unique_prefinal_package_20260614"
OUT_ROOT="/Volumes/T9/asr_work/tts_silver_enriched_20260615"
SCRIPT="/Volumes/T9/asr_work/g2p_asr_tools/ASR/scripts/enrich_tts_silver_with_emotion_and_acoustics.py"
PYTHON="/Volumes/T9/asr_work/venvs/tts_clean/bin/python"
MODEL="superb/wav2vec2-base-superb-er"
BATCH_SIZE=16
JOBS=4
export PYTHONUNBUFFERED=1

mkdir -p "$OUT_ROOT"

# Launch each lane as a separate background job with a concurrency cap.
# 4 jobs keeps memory pressure below the compression threshold on k2 (64 GB).
pids=()
for lane in broader_review_v1 broader_batch2_after_active90 candidate_deep podcast_extra_20260613 podcast_extra_incremental_dabali_20260613 broader_remaining_after_batch2_20260613; do
  manifest="$PACKAGE_ROOT/$lane/manifests/manifest_audio_unique_prefinal.jsonl"
  out_manifest="$OUT_ROOT/${lane}_enriched.jsonl"
  log="$OUT_ROOT/${lane}_enrichment.log"

  if [ -f "$manifest" ]; then
    (
      echo "$(date -Iseconds) starting $lane -> $out_manifest" >> "$log"
      "$PYTHON" "$SCRIPT" \
        --manifest "$manifest" \
        --package-root "$PACKAGE_ROOT" \
        --out-manifest "$out_manifest" \
        --model "$MODEL" \
        --batch-size "$BATCH_SIZE" \
        --device cpu \
        >> "$log" 2>&1
      echo "$(date -Iseconds) finished $lane" >> "$log"
    ) &
    pids+=("$!")
    echo "launched $lane (pid $!)"
    # Throttle concurrency.
    if [ ${#pids[@]} -ge "$JOBS" ]; then
      wait "${pids[0]}"
      pids=("${pids[@]:1}")
    fi
  else
    echo "manifest missing for $lane: $manifest"
  fi
done

# Wait for all background jobs.
for pid in "${pids[@]}"; do
  wait "$pid"
done

echo "$(date -Iseconds) all lanes complete" | tee -a "$OUT_ROOT/all_done.log"
