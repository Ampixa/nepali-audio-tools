#!/bin/bash
set -uo pipefail

# Chunked parallel enrichment of TTS silver lanes.
# Splits each lane into ~10k-row chunks and runs up to JOBS chunks concurrently.
# This keeps CPU utilization steady even when some lanes are much larger.

PACKAGE_ROOT="/Volumes/T9/asr_work/tts_audio_unique_prefinal_package_20260614"
OUT_ROOT="/Volumes/T9/asr_work/tts_silver_enriched_20260615"
SCRIPT="/Volumes/T9/asr_work/g2p_asr_tools/ASR/scripts/enrich_tts_silver_with_emotion_and_acoustics.py"
PYTHON="/Volumes/T9/asr_work/venvs/tts_clean/bin/python"
MODEL="superb/wav2vec2-base-superb-er"
BATCH_SIZE=16
JOBS=5
CHUNK_ROWS=10000
export PYTHONUNBUFFERED=1

mkdir -p "$OUT_ROOT"

# Build list of chunk files and corresponding output files.
declare -a CHUNK_FILES
declare -a CHUNK_OUTS
declare -a CHUNK_LOGS
declare -a CHUNK_LANES

for lane in broader_review_v1 broader_batch2_after_active90 candidate_deep podcast_extra_20260613 podcast_extra_incremental_dabali_20260613 broader_remaining_after_batch2_20260613; do
  manifest="$PACKAGE_ROOT/$lane/manifests/manifest_audio_unique_prefinal.jsonl"
  [ -f "$manifest" ] || continue

  lane_out_dir="$OUT_ROOT/chunks/$lane"
  mkdir -p "$lane_out_dir"

  total_rows=$(wc -l < "$manifest" | tr -d ' ')
  if [ "$total_rows" -le "$CHUNK_ROWS" ]; then
    # Single chunk for small lanes.
    cp "$manifest" "$lane_out_dir/chunk_000.jsonl"
    CHUNK_FILES+=("$lane_out_dir/chunk_000.jsonl")
    CHUNK_OUTS+=("$lane_out_dir/chunk_000_enriched.jsonl")
    CHUNK_LOGS+=("$lane_out_dir/chunk_000_enrichment.log")
    CHUNK_LANES+=("$lane")
  else
    # Split into chunks.
    prefix="$lane_out_dir/chunk_"
    split -l "$CHUNK_ROWS" -d -a 3 "$manifest" "$prefix"
    # split creates files without extension; add .jsonl for downstream loop.
    for f in "$lane_out_dir"/chunk_[0-9]*; do
      [ -f "$f" ] && [ "${f%.jsonl}" = "$f" ] && mv "$f" "$f.jsonl"
    done
    for chunk in "$lane_out_dir"/chunk_*.jsonl; do
      [ -f "$chunk" ] || continue
      idx=$(basename "$chunk" .jsonl)
      CHUNK_FILES+=("$chunk")
      CHUNK_OUTS+=("$lane_out_dir/${idx}_enriched.jsonl")
      CHUNK_LOGS+=("$lane_out_dir/${idx}_enrichment.log")
      CHUNK_LANES+=("$lane")
    done
  fi
done

echo "total chunks: ${#CHUNK_FILES[@]}"

# Launch up to JOBS chunks concurrently.
pids=()
for i in "${!CHUNK_FILES[@]}"; do
  chunk="${CHUNK_FILES[$i]}"
  out="${CHUNK_OUTS[$i]}"
  log="${CHUNK_LOGS[$i]}"
  lane="${CHUNK_LANES[$i]}"
  (
    echo "$(date -Iseconds) starting $lane chunk -> $out" >> "$log"
    "$PYTHON" "$SCRIPT" \
      --manifest "$chunk" \
      --package-root "$PACKAGE_ROOT" \
      --out-manifest "$out" \
      --model "$MODEL" \
      --batch-size "$BATCH_SIZE" \
      --device cpu \
      >> "$log" 2>&1
    echo "$(date -Iseconds) finished $lane chunk" >> "$log"
  ) &
  pids+=("$!")
  echo "launched $lane chunk (pid $!)"
  if [ ${#pids[@]} -ge "$JOBS" ]; then
    wait "${pids[0]}"
    pids=("${pids[@]:1}")
  fi
done

for pid in "${pids[@]}"; do
  wait "$pid"
done

# Merge chunks per lane into final enriched manifests.
for lane in broader_review_v1 broader_batch2_after_active90 candidate_deep podcast_extra_20260613 podcast_extra_incremental_dabali_20260613 broader_remaining_after_batch2_20260613; do
  lane_out_dir="$OUT_ROOT/chunks/$lane"
  final="$OUT_ROOT/${lane}_enriched.jsonl"
  rm -f "$final"
  if [ -d "$lane_out_dir" ]; then
    for f in "$lane_out_dir"/chunk_*_enriched.jsonl; do
      [ -f "$f" ] || continue
      cat "$f" >> "$final"
    done
    echo "$(date -Iseconds) merged $lane -> $final ($(wc -l < "$final" | tr -d ' ') rows)"
  fi
done

echo "$(date -Iseconds) all lanes complete" | tee -a "$OUT_ROOT/all_done.log"
