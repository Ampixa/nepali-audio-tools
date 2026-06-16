#!/bin/bash
set -uo pipefail

# Enrich ai4bharat IndicVoices-R Nepali subset for TTS readiness.
# Audio is 48kHz stereo; the enrichment script downsamples internally.

PACKAGE_ROOT="/Volumes/T9/asr_work/ai4bharat_indicvoices_r_nepali_20260613/prefinal_package_strict_20260614"
MANIFEST="$PACKAGE_ROOT/ai4bharat_indicvoices_r_strict/manifests/manifest_prefinal.jsonl"
OUT_ROOT="/Volumes/T9/asr_work/indicvoices_r_enriched_20260615"
SCRIPT="/Volumes/T9/asr_work/g2p_asr_tools/ASR/scripts/enrich_tts_silver_acoustic_only.py"
PYTHON="/Volumes/T9/asr_work/venvs/tts_clean/bin/python"
JOBS=6
CHUNK_ROWS=10000
export PYTHONUNBUFFERED=1

mkdir -p "$OUT_ROOT"

# Count rows and split into chunks.
total_rows=$(wc -l < "$MANIFEST" | tr -d ' ')
echo "splitting $total_rows rows into ~$(( (total_rows + CHUNK_ROWS - 1) / CHUNK_ROWS )) chunks, $JOBS concurrent"

prefix="$OUT_ROOT/chunk_"
split -l "$CHUNK_ROWS" -d -a 3 "$MANIFEST" "$prefix"
# split creates files without extension; add .jsonl.
for f in "$OUT_ROOT"/chunk_[0-9]*; do
  [ -f "$f" ] && [ "${f%.jsonl}" = "$f" ] && mv "$f" "$f.jsonl"
done

pids=()
for chunk in "$OUT_ROOT"/chunk_*.jsonl; do
  [ -f "$chunk" ] || continue
  idx=$(basename "$chunk" .jsonl | sed 's/chunk_//')
  out_manifest="$OUT_ROOT/indicvoices_chunk_${idx}_enriched.jsonl"
  log="$OUT_ROOT/indicvoices_chunk_${idx}_enrichment.log"
  (
    echo "$(date -Iseconds) starting chunk $idx -> $out_manifest" >> "$log"
    "$PYTHON" "$SCRIPT" \
      --manifest "$chunk" \
      --package-root "$PACKAGE_ROOT" \
      --out-manifest "$out_manifest" \
      >> "$log" 2>&1
    echo "$(date -Iseconds) finished chunk $idx" >> "$log"
  ) &
  pids+=("$!")
  echo "launched chunk $idx (pid $!)"
  if [ ${#pids[@]} -ge "$JOBS" ]; then
    wait "${pids[0]}"
    pids=("${pids[@]:1}")
  fi
done

for pid in "${pids[@]}"; do
  wait "$pid"
done

# Merge chunks preserving order.
merged="$OUT_ROOT/indicvoices_r_enriched.jsonl"
rm -f "$merged"
for chunk in "$OUT_ROOT"/indicvoices_chunk_*_enriched.jsonl; do
  [ -f "$chunk" ] || continue
  cat "$chunk" >> "$merged"
done
echo "$(date -Iseconds) merged enriched manifest -> $merged ($(wc -l < "$merged" | tr -d ' ') rows)"
echo "$(date -Iseconds) all chunks complete" | tee -a "$OUT_ROOT/all_done.log"
