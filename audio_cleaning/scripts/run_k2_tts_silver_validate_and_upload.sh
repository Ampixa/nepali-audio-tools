#!/bin/bash
set -euo pipefail

# Run after enrich_tts_silver_with_emotion_and_acoustics.py finishes.
# Validates all enriched manifests and uploads the filtered TTS-ready dataset to HF.

OUT_ROOT="/Volumes/T9/asr_work/tts_silver_enriched_20260615"
PACKAGE_ROOT="/Volumes/T9/asr_work/tts_audio_unique_prefinal_package_20260614"
UPLOAD_DIR="/Volumes/T9/asr_work/tts_ready_upload_20260615"
PYTHON="/Volumes/T9/asr_work/venvs/tts_clean/bin/python"
VALIDATE_SCRIPT="/Volumes/T9/asr_work/g2p_asr_tools/ASR/scripts/validate_tts_silver_enrichment.py"
UPLOAD_SCRIPT="/Volumes/T9/asr_work/g2p_asr_tools/ASR/scripts/upload_tts_ready_to_hf.py"
REPO_ID="${HF_REPO_ID:-voidash/nepali-tts-ready}"
MIN_SNR_DB="${MIN_SNR_DB:-15.0}"

manifests=()
expected_rows=0
for lane in broader_review_v1 broader_batch2_after_active90 candidate_deep podcast_extra_20260613 podcast_extra_incremental_dabali_20260613 broader_remaining_after_batch2_20260613; do
  manifest="$OUT_ROOT/${lane}_enriched.jsonl"
  if [ -f "$manifest" ]; then
    manifests+=("$manifest")
    lane_rows=$(wc -l < "$PACKAGE_ROOT/$lane/manifests/manifest_audio_unique_prefinal.jsonl")
    expected_rows=$((expected_rows + lane_rows))
  fi
done

if [ ${#manifests[@]} -eq 0 ]; then
  echo "no enriched manifests found in $OUT_ROOT"
  exit 1
fi

echo "validating ${#manifests[@]} enriched manifests (expected_rows=$expected_rows)"
"$PYTHON" "$VALIDATE_SCRIPT" \
  --manifests "${manifests[@]}" \
  --expected-rows "$expected_rows" \
  --min-snr-db "$MIN_SNR_DB" \
  --out-json "$OUT_ROOT/validation_summary.json"

echo "building upload package and uploading to $REPO_ID"
"$PYTHON" "$UPLOAD_SCRIPT" \
  --repo-id "$REPO_ID" \
  --manifests "${manifests[@]}" \
  --package-root "$PACKAGE_ROOT" \
  --upload-dir "$UPLOAD_DIR" \
  --min-snr-db "$MIN_SNR_DB"

echo "done"
