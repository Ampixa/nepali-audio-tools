#!/bin/bash
set -uo pipefail

# Acoustic-only enrichment for all TTS-ready source manifests.
# Chunks each source into ~5000-row pieces and runs up to JOBS chunks concurrently.
# Output: per-source enriched manifests under OUT_ROOT.

PYTHON="/Volumes/T9/asr_work/venvs/tts_clean/bin/python"
SCRIPT="/Volumes/T9/asr_work/g2p_asr_tools/ASR/scripts/enrich_tts_silver_acoustic_only.py"
OUT_ROOT="/Volumes/T9/asr_work/tts_ready_acoustic_20260615"
JOBS=12
CHUNK_ROWS=5000
export PYTHONUNBUFFERED=1

mkdir -p "$OUT_ROOT"

# Each entry: "name|manifest_path|package_root"
# package_root may be empty string if not needed (absolute audio paths).
declare -a SOURCES=(
  "tts_silver|/Volumes/T9/asr_work/tts_audio_unique_prefinal_package_20260614/combined_tts_silver_manifest.jsonl|/Volumes/T9/asr_work/tts_audio_unique_prefinal_package_20260614"
  "asr_base|/Volumes/T9/asr_work/asr_clean_1000h_promote_audited_k2_20260612/manifests/k2_audited_clean_audio_asr_source_promoted.jsonl|"
  "unique_promotion|/Volumes/T9/asr_work/unique_promotion_20260615/manifest_unique_promotion.jsonl|"
  "indicvoices_r|/Volumes/T9/asr_work/ai4bharat_indicvoices_r_nepali_20260613/prefinal_package_strict_20260614/ai4bharat_indicvoices_r_strict/manifests/manifest_prefinal.jsonl|/Volumes/T9/asr_work/ai4bharat_indicvoices_r_nepali_20260613/prefinal_package_strict_20260614"
)

# Add public materialized datasets.
for m in /Volumes/T9/asr_work/hf_parquet_audio_materialized_20260614/*/manifest.jsonl; do
  [ -f "$m" ] || continue
  name=$(basename "$(dirname "$m")")
  SOURCES+=("public_${name}|${m}|")
done

declare -a CHUNK_FILES
declare -a CHUNK_OUTS
declare -a CHUNK_LOGS
declare -a CHUNK_NAMES

for entry in "${SOURCES[@]}"; do
  IFS='|' read -r name manifest pkg_root <<< "$entry"
  [ -f "$manifest" ] || { echo "WARN: missing manifest $manifest"; continue; }

  src_dir="$OUT_ROOT/chunks/$name"
  mkdir -p "$src_dir"

  total_rows=$(wc -l < "$manifest" | tr -d ' ')
  if [ "$total_rows" -le "$CHUNK_ROWS" ]; then
    cp "$manifest" "$src_dir/chunk_000.jsonl"
    CHUNK_FILES+=("$src_dir/chunk_000.jsonl")
    CHUNK_OUTS+=("$src_dir/chunk_000_enriched.jsonl")
    CHUNK_LOGS+=("$src_dir/chunk_000_enrichment.log")
    CHUNK_NAMES+=("$name")
  else
    prefix="$src_dir/chunk_"
    split -l "$CHUNK_ROWS" -d -a 4 "$manifest" "$prefix"
    for f in "$src_dir"/chunk_[0-9]*; do
      [ -f "$f" ] && [ "${f%.jsonl}" = "$f" ] && mv "$f" "$f.jsonl"
    done
    for chunk in "$src_dir"/chunk_*.jsonl; do
      [ -f "$chunk" ] || continue
      idx=$(basename "$chunk" .jsonl)
      CHUNK_FILES+=("$chunk")
      CHUNK_OUTS+=("$src_dir/${idx}_enriched.jsonl")
      CHUNK_LOGS+=("$src_dir/${idx}_enrichment.log")
      CHUNK_NAMES+=("$name")
    done
  fi
  echo "prepared $name: $total_rows rows -> $(ls "$src_dir"/chunk_*.jsonl 2>/dev/null | wc -l | tr -d ' ') chunks"
done

echo "total chunks: ${#CHUNK_FILES[@]}"

pids=()
for i in "${!CHUNK_FILES[@]}"; do
  chunk="${CHUNK_FILES[$i]}"
  out="${CHUNK_OUTS[$i]}"
  log="${CHUNK_LOGS[$i]}"
  name="${CHUNK_NAMES[$i]}"
  pkg_root=""
  for entry in "${SOURCES[@]}"; do
    IFS='|' read -r n m p <<< "$entry"
    if [ "$n" = "$name" ]; then
      pkg_root="$p"
      break
    fi
  done
  (
    echo "$(date -Iseconds) starting $name chunk -> $out" >> "$log"
    if [ -n "$pkg_root" ]; then
      "$PYTHON" "$SCRIPT" \
        --manifest "$chunk" \
        --package-root "$pkg_root" \
        --out-manifest "$out" \
        >> "$log" 2>&1
    else
      "$PYTHON" "$SCRIPT" \
        --manifest "$chunk" \
        --out-manifest "$out" \
        >> "$log" 2>&1
    fi
    echo "$(date -Iseconds) finished $name chunk" >> "$log"
  ) &
  pids+=("$!")
  echo "launched $name chunk (pid $!)"
  if [ ${#pids[@]} -ge "$JOBS" ]; then
    wait "${pids[0]}"
    pids=("${pids[@]:1}")
  fi
done

for pid in "${pids[@]}"; do
  wait "$pid"
done

# Merge per source.
for entry in "${SOURCES[@]}"; do
  IFS='|' read -r name manifest pkg_root <<< "$entry"
  src_dir="$OUT_ROOT/chunks/$name"
  final="$OUT_ROOT/${name}_enriched.jsonl"
  rm -f "$final"
  if [ -d "$src_dir" ]; then
    for f in "$src_dir"/chunk_*_enriched.jsonl; do
      [ -f "$f" ] || continue
      cat "$f" >> "$final"
    done
    echo "$(date -Iseconds) merged $name -> $final ($(wc -l < "$final" | tr -d ' ') rows)"
  fi
done

echo "$(date -Iseconds) all acoustic enrichment complete" | tee -a "$OUT_ROOT/all_done.log"
