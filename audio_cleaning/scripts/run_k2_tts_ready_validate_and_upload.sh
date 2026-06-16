#!/bin/bash
set -euo pipefail

# Validate and upload all TTS-ready sources to HF.
# Expected sources:
#   - TTS silver enriched manifests
#   - ASR base enriched manifest
#
# This script can be run after all enrichment jobs finish.

PYTHON="/Volumes/T9/asr_work/venvs/tts_clean/bin/python"
VALIDATE_SCRIPT="/Volumes/T9/asr_work/g2p_asr_tools/ASR/scripts/validate_tts_silver_enrichment.py"
UPLOAD_SCRIPT="/Volumes/T9/asr_work/g2p_asr_tools/ASR/scripts/upload_tts_ready_to_hf.py"

REPO_ID="${HF_REPO_ID:-voidash/nepali-tts-ready}"
MIN_SNR_DB="${MIN_SNR_DB:-10.0}"

OUT_ROOT="/Volumes/T9/asr_work/tts_silver_enriched_20260615"
ASR_BASE_ROOT="/Volumes/T9/asr_work/asr_base_enriched_20260615"
PACKAGE_ROOT_TTS="/Volumes/T9/asr_work/tts_audio_unique_prefinal_package_20260614"
PACKAGE_ROOT_ASR="/Volumes/T9/asr_work/asr_clean_1000h_promote_audited_k2_20260612"
UPLOAD_DIR="/Volumes/T9/asr_work/tts_ready_upload_20260615"

manifests=()
expected_rows=0

# TTS silver lanes
for lane in broader_review_v1 broader_batch2_after_active90 candidate_deep podcast_extra_20260613 podcast_extra_incremental_dabali_20260613 broader_remaining_after_batch2_20260613; do
  manifest="$OUT_ROOT/${lane}_enriched.jsonl"
  src_manifest="$PACKAGE_ROOT_TTS/$lane/manifests/manifest_audio_unique_prefinal.jsonl"
  if [ -f "$manifest" ]; then
    manifests+=("$manifest")
    lane_rows=$(wc -l < "$src_manifest" | tr -d ' ')
    expected_rows=$((expected_rows + lane_rows))
    echo "including $lane: $lane_rows expected rows"
  else
    echo "warning: missing enriched manifest for $lane"
  fi
done

# ASR base (single manifest, source rows from itself)
asr_manifest="$ASR_BASE_ROOT/k2_audited_clean_audio_asr_source_enriched.jsonl"
if [ -f "$asr_manifest" ]; then
  manifests+=("$asr_manifest")
  asr_rows=$(wc -l < "$PACKAGE_ROOT_ASR/manifests/k2_audited_clean_audio_asr_source_promoted.jsonl" | tr -d ' ')
  expected_rows=$((expected_rows + asr_rows))
  echo "including asr_base: $asr_rows expected rows"
else
  echo "asr base enriched manifest not found; will be excluded"
fi

if [ ${#manifests[@]} -eq 0 ]; then
  echo "no enriched manifests found"
  exit 1
fi

echo "validating ${#manifests[@]} manifests (expected_rows=$expected_rows, min_snr_db=$MIN_SNR_DB)"
"$PYTHON" "$VALIDATE_SCRIPT" \
  --manifests "${manifests[@]}" \
  --expected-rows "$expected_rows" \
  --min-snr-db "$MIN_SNR_DB" \
  --out-json "$UPLOAD_DIR/validation_summary.json"

echo "building upload package and uploading to $REPO_ID"
"$PYTHON" "$UPLOAD_SCRIPT" \
  --repo-id "$REPO_ID" \
  --manifests "${manifests[@]}" \
  --package-root "$PACKAGE_ROOT_TTS" \
  --upload-dir "$UPLOAD_DIR" \
  --min-snr-db "$MIN_SNR_DB"

echo "done"
