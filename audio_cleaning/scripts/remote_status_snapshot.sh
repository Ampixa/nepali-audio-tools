#!/bin/bash
set -euo pipefail

echo "=== $(date -Iseconds) ==="

# Dataset summary from the sharded upload tree
INFO="/Volumes/T9/asr_work/tts_ready_sharded_upload_20260615/dataset_info.json"
if [ -f "$INFO" ]; then
  echo "dataset_info:"
  cat "$INFO"
else
  echo "dataset_info: not ready"
fi

# Upload log progress (last few non-empty lines)
UPLOAD_LOG="/Volumes/T9/asr_work/tts_ready_sharded_upload_20260615/upload.log"
if [ -f "$UPLOAD_LOG" ]; then
  echo "upload_last_log:"
  tail -n 20 "$UPLOAD_LOG" 2>/dev/null | grep -E '\[.*%.*\]|Processing Files|New Data Upload|files uploaded|upload complete' | tail -n 5 || true
else
  echo "upload_last_log: no log"
fi

echo "screens:"
screen -ls || true
