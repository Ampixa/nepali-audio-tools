#!/usr/bin/env bash
# Wait for the tts_ready_upload screen to finish, then finalize and verify.
set -euo pipefail

LOG="/Volumes/T9/asr_work/tts_ready_upload_3w.log"
VENV="/Volumes/T9/asr_work/venvs/tts_clean/bin/python"
SCRIPTS="/Volumes/T9/asr_work/g2p_asr_tools/ASR/scripts"

# Poll until the upload screen is gone.
while screen -ls | grep -q tts_ready_upload; do
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) upload still running, sleeping 60s"
    sleep 60
done

echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) upload screen finished; finalizing..."
${VENV} "${SCRIPTS}/finalize_hf_repo.py" > /Volumes/T9/asr_work/tts_ready_finalize.log 2>&1

echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) verifying..."
${VENV} "${SCRIPTS}/verify_hf_dataset.py" > /Volumes/T9/asr_work/tts_ready_verify.log 2>&1

echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) done"
