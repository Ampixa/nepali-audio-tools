#!/bin/bash
set -uo pipefail

# Build upload tree and push to HuggingFace.
# Uses hard links for audio files to avoid copying hundreds of GB.

ACOUSTIC_ROOT="/Volumes/T9/asr_work/tts_ready_acoustic_20260615"
UPLOAD_DIR="/Volumes/T9/asr_work/tts_ready_upload_20260615"
PACKAGE_ROOT="/Volumes/T9/asr_work"
PYTHON="/Volumes/T9/asr_work/venvs/tts_clean/bin/python"
SCRIPT="/Volumes/T9/asr_work/g2p_asr_tools/ASR/scripts/upload_tts_ready_to_hf.py"
README_SCRIPT="/Volumes/T9/asr_work/g2p_asr_tools/ASR/scripts/write_dataset_readme.py"
REPO_ID="voidash/nepali-tts-ready"
MIN_SNR=9.0

export PYTHONUNBUFFERED=1
export HF_HUB_ENABLE_HF_TRANSFER=1

# Load HF token from k2's zshrc if not already set.
if [ -z "${HF_TOKEN:-}" ] && [ -f "$HOME/.zshrc" ]; then
  eval "$(grep "^export HF_TOKEN=" "$HOME/.zshrc" | tail -n 1)"
fi

# Use the merged TTS silver manifest: all 96k rows with emotion labels on the 20k subset.
TTS_SILVER_MANIFEST="$ACOUSTIC_ROOT/tts_silver_merged_enriched.jsonl"

EXTRA_ROOT="/Volumes/T9/asr_work/tts_ready_acoustic_20260615_extra"
MANIFESTS=(
  "$TTS_SILVER_MANIFEST"
  "$ACOUSTIC_ROOT/asr_base_enriched.jsonl"
  "$ACOUSTIC_ROOT/unique_promotion_enriched.jsonl"
  "$ACOUSTIC_ROOT/indicvoices_r_enriched.jsonl"
  "$ACOUSTIC_ROOT/public_Bijay13__nepali-podcast-code-switch-asr-dataset_enriched.jsonl"
  "$ACOUSTIC_ROOT/public_amitpant7__nepali-speech-to-text_enriched.jsonl"
  "$ACOUSTIC_ROOT/public_biplov-thapa__nepali-tts-streamable_enriched.jsonl"
  "$ACOUSTIC_ROOT/public_kshitizzzzzzz__Nepali_ASR_Data_enriched.jsonl"
  "$ACOUSTIC_ROOT/public_pujanpaudel__nepali_speech_to_text_enriched.jsonl"
  "$ACOUSTIC_ROOT/public_shunyalabs__nepali-speech-dataset_enriched.jsonl"
  "$EXTRA_ROOT/tonibirat_enriched.jsonl"
  "$EXTRA_ROOT/jenny_enriched.jsonl"
  "$EXTRA_ROOT/openslr43_enriched.jsonl"
  "$EXTRA_ROOT/stop_go_enriched.jsonl"
)

# Verify all manifests exist.
missing=0
for m in "${MANIFESTS[@]}"; do
  if [ ! -f "$m" ]; then
    echo "WARN: manifest missing, will be skipped: $m"
    missing=$((missing + 1))
  fi
done

if [ "$missing" -eq "${#MANIFESTS[@]}" ]; then
  echo "ERROR: no manifests found"
  exit 1
fi

mkdir -p "$UPLOAD_DIR"

echo "$(date -Iseconds) building upload tree"
"$PYTHON" "$SCRIPT" \
  --repo-id "$REPO_ID" \
  --manifests "${MANIFESTS[@]}" \
  --package-root "$PACKAGE_ROOT" \
  --upload-dir "$UPLOAD_DIR" \
  --min-snr-db "$MIN_SNR" \
  --use-hard-links \
  2>&1 | tee "$UPLOAD_DIR/upload.log"

echo "$(date -Iseconds) writing README"
"$PYTHON" "$README_SCRIPT" \
  --upload-dir "$UPLOAD_DIR" \
  --summary "$UPLOAD_DIR/dataset_info.json"

echo "$(date -Iseconds) upload finished"
