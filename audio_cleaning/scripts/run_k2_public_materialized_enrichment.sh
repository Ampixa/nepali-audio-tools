#!/bin/bash
set -uo pipefail

# Enrich public HF datasets materialized on k2 for TTS readiness.
# Sources are in /Volumes/T9/asr_work/hf_parquet_audio_materialized_20260614

OUT_ROOT="/Volumes/T9/asr_work/public_materialized_enriched_20260615"
SCRIPT="/Volumes/T9/asr_work/g2p_asr_tools/ASR/scripts/enrich_tts_silver_acoustic_only.py"
PYTHON="/Volumes/T9/asr_work/venvs/tts_clean/bin/python"
JOBS=6
export PYTHONUNBUFFERED=1

SRC_ROOT="/Volumes/T9/asr_work/hf_parquet_audio_materialized_20260614"
mkdir -p "$OUT_ROOT"

# Build list of manifests and their package roots.
declare -a MANIFESTS
declare -a PACKAGE_ROOTS
declare -a NAMES

for d in "$SRC_ROOT"/*; do
  [ -d "$d" ] || continue
  manifest="$d/manifest.jsonl"
  if [ -f "$manifest" ]; then
    name=$(basename "$d")
    MANIFESTS+=("$manifest")
    PACKAGE_ROOTS+=("$d")
    NAMES+=("$name")
  fi
done

echo "found ${#MANIFESTS[@]} public materialized datasets"

# Launch one job per dataset in parallel, up to JOBS concurrently.
pids=()
for i in "${!MANIFESTS[@]}"; do
  manifest="${MANIFESTS[$i]}"
  pkg_root="${PACKAGE_ROOTS[$i]}"
  name="${NAMES[$i]}"
  out_manifest="$OUT_ROOT/${name}_enriched.jsonl"
  log="$OUT_ROOT/${name}_enrichment.log"
  (
    echo "$(date -Iseconds) starting $name -> $out_manifest" >> "$log"
    "$PYTHON" "$SCRIPT" \
      --manifest "$manifest" \
      --package-root "$pkg_root" \
      --out-manifest "$out_manifest" \
      >> "$log" 2>&1
    echo "$(date -Iseconds) finished $name" >> "$log"
  ) &
  pids+=("$!")
  echo "launched $name (pid $!)"
  # If we hit JOBS concurrent processes, wait for one to finish before launching more.
  if [ ${#pids[@]} -ge "$JOBS" ]; then
    wait "${pids[0]}"
    pids=("${pids[@]:1}")
  fi
done

for pid in "${pids[@]}"; do
  wait "$pid"
done

echo "$(date -Iseconds) all public materialized datasets enriched" | tee -a "$OUT_ROOT/all_done.log"
