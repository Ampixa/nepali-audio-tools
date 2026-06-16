#!/bin/bash
set -euo pipefail

# Watcher: wait for the 20k TTS-silver emotion enrichment to finish, then stop the
# currently-running upload screen and relaunch upload so the runner picks the
# emotion-enriched manifest and README reflects emotion fields.

EMOTION_FILE="/Volumes/T9/asr_work/tts_ready_acoustic_20260615/tts_silver_emotion_enriched.jsonl"
UPLOAD_SCREEN="tts_ready_upload"
RUNNER="/Volumes/T9/asr_work/g2p_asr_tools/ASR/scripts/run_upload_tts_ready.sh"
LOG="/Volumes/T9/asr_work/tts_ready_acoustic_20260615/watch_emotion.log"

mkdir -p "$(dirname "$LOG")"

log() { echo "$(date -Iseconds) $*" | tee -a "$LOG"; }

log "watcher started"

# Poll until emotion enrichment is merged.
while true; do
  if [ -f "$EMOTION_FILE" ]; then
    rows=$(wc -l < "$EMOTION_FILE" | tr -d ' ')
    log "emotion file found with $rows rows"
    if [ "$rows" -ge 19000 ]; then
      break
    fi
  fi
  sleep 60
done

log "emotion enrichment complete; stopping $UPLOAD_SCREEN if active"

# Stop the existing upload screen (upload_large_folder resumes on restart).
if screen -ls "$UPLOAD_SCREEN" >/dev/null 2>&1; then
  screen -S "$UPLOAD_SCREEN" -X quit || true
  # Wait for it to disappear.
  for _ in $(seq 1 60); do
    if ! screen -ls "$UPLOAD_SCREEN" >/dev/null 2>&1; then
      break
    fi
    sleep 5
  done
fi

log "relaunching upload with emotion manifest"
screen -dmS tts_ready_upload bash -c "set -e; $RUNNER >> /Volumes/T9/asr_work/tts_ready_upload_20260615/upload.log 2>&1"

log "relaunch complete"
