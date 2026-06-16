#!/usr/bin/env bash
# Wait for the tts_ready_upload screen to finish, then verify the dataset.
set -euo pipefail

VENV="/Volumes/T9/asr_work/venvs/tts_clean/bin/python"
SCRIPTS="/Volumes/T9/asr_work/g2p_asr_tools/ASR/scripts"

# Poll until the upload screen is gone.
while screen -ls | grep -q tts_ready_upload; do
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) upload still running, sleeping 60s"
    sleep 60
done

echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) upload screen finished; verifying..."
# Verify only repo state (no datasets load) to avoid missing datasets package.
${VENV} "${SCRIPTS}/verify_hf_dataset.py" > /Volumes/T9/asr_work/tts_ready_verify.log 2>&1 || true

echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) done"
