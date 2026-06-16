#!/bin/bash
set -uo pipefail

# Master pipeline to build and upload a maximally-large TTS-ready Nepali dataset.
# Runs sequentially: TTS silver -> ASR base -> public materialized -> validate -> upload.
# Designed to run unattended in a screen session on k2.

PYTHON="/Volumes/T9/asr_work/venvs/tts_clean/bin/python"
SCRIPTS="/Volumes/T9/asr_work/g2p_asr_tools/ASR/scripts"
LOG_ROOT="/Volumes/T9/asr_work/tts_ready_pipeline_20260615"
mkdir -p "$LOG_ROOT"

PIPELINE_LOG="$LOG_ROOT/pipeline.log"
exec > >(tee -a "$PIPELINE_LOG")
exec 2>&1

log() { echo "$(date -Iseconds) $*"; }

log "starting full TTS-ready pipeline"

# -----------------------------------------------------------------------------
# 1. TTS silver enrichment (parallel lanes)
# -----------------------------------------------------------------------------
log "=== phase 1: TTS silver enrichment ==="
if [ ! -f /Volumes/T9/asr_work/tts_silver_enriched_20260615/all_done.log ]; then
  "$SCRIPTS/run_k2_tts_silver_enrichment_parallel.sh" >> "$LOG_ROOT/tts_silver_enrichment.log" 2>&1
else
  log "TTS silver enrichment already complete"
fi

# -----------------------------------------------------------------------------
# 2. ASR base enrichment
# -----------------------------------------------------------------------------
log "=== phase 2: ASR base enrichment ==="
if [ ! -f /Volumes/T9/asr_work/asr_base_enriched_20260615/all_done.log ]; then
  "$SCRIPTS/run_k2_asr_base_enrichment.sh" >> "$LOG_ROOT/asr_base_enrichment.log" 2>&1
else
  log "ASR base enrichment already complete"
fi

# -----------------------------------------------------------------------------
# 3. Public materialized datasets enrichment
# -----------------------------------------------------------------------------
log "=== phase 3: public materialized enrichment ==="
if [ ! -f /Volumes/T9/asr_work/public_materialized_enriched_20260615/all_done.log ]; then
  "$SCRIPTS/run_k2_public_materialized_enrichment.sh" >> "$LOG_ROOT/public_materialized_enrichment.log" 2>&1
else
  log "public materialized enrichment already complete"
fi

# -----------------------------------------------------------------------------
# 4. Validate and upload
# -----------------------------------------------------------------------------
log "=== phase 4: validate and upload ==="

# Build manifest list
manifests=()
expected_rows=0

# TTS silver
TTS_ROOT="/Volumes/T9/asr_work/tts_audio_unique_prefinal_package_20260614"
for lane in broader_review_v1 broader_batch2_after_active90 candidate_deep podcast_extra_20260613 podcast_extra_incremental_dabali_20260613 broader_remaining_after_batch2_20260613; do
  manifest="/Volumes/T9/asr_work/tts_silver_enriched_20260615/${lane}_enriched.jsonl"
  src_manifest="$TTS_ROOT/$lane/manifests/manifest_audio_unique_prefinal.jsonl"
  if [ -f "$manifest" ]; then
    manifests+=("$manifest")
    lane_rows=$(wc -l < "$src_manifest" | tr -d ' ')
    expected_rows=$((expected_rows + lane_rows))
    log "including TTS silver lane $lane: $lane_rows expected rows"
  fi
done

# ASR base
ASR_BASE_ROOT="/Volumes/T9/asr_work/asr_clean_1000h_promote_audited_k2_20260612"
asr_manifest="/Volumes/T9/asr_work/asr_base_enriched_20260615/k2_audited_clean_audio_asr_source_enriched.jsonl"
if [ -f "$asr_manifest" ]; then
  manifests+=("$asr_manifest")
  asr_rows=$(wc -l < "$ASR_BASE_ROOT/manifests/k2_audited_clean_audio_asr_source_promoted.jsonl" | tr -d ' ')
  expected_rows=$((expected_rows + asr_rows))
  log "including ASR base: $asr_rows expected rows"
fi

# Public materialized datasets
for f in /Volumes/T9/asr_work/public_materialized_enriched_20260615/*_enriched.jsonl; do
  [ -f "$f" ] || continue
  manifests+=("$f")
  name=$(basename "$f" _enriched.jsonl)
  src_manifest="/Volumes/T9/asr_work/hf_parquet_audio_materialized_20260614/$name/manifest.jsonl"
  if [ -f "$src_manifest" ]; then
    ds_rows=$(wc -l < "$src_manifest" | tr -d ' ')
    expected_rows=$((expected_rows + ds_rows))
    log "including public dataset $name: $ds_rows expected rows"
  fi
done

if [ ${#manifests[@]} -eq 0 ]; then
  log "ERROR: no enriched manifests found"
  exit 1
fi

UPLOAD_DIR="/Volumes/T9/asr_work/tts_ready_upload_20260615"
mkdir -p "$UPLOAD_DIR"

log "validating ${#manifests[@]} manifests (expected_rows=$expected_rows)"
"$PYTHON" "$SCRIPTS/validate_tts_silver_enrichment.py" \
  --manifests "${manifests[@]}" \
  --expected-rows "$expected_rows" \
  --min-snr-db 10.0 \
  --out-json "$UPLOAD_DIR/validation_summary.json" \
  >> "$LOG_ROOT/validate.log" 2>&1

log "uploading to voidash/nepali-tts-ready"
"$PYTHON" "$SCRIPTS/upload_tts_ready_to_hf.py" \
  --repo-id voidash/nepali-tts-ready \
  --manifests "${manifests[@]}" \
  --package-root "$TTS_ROOT" \
  --upload-dir "$UPLOAD_DIR" \
  --min-snr-db 10.0 \
  >> "$LOG_ROOT/upload.log" 2>&1

log "pipeline complete"
