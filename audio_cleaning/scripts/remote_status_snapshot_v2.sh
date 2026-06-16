#!/bin/bash
set -euo pipefail

echo "=== $(date -Iseconds) ==="

# Emotion status
sum=0
for f in /Volumes/T9/asr_work/tts_ready_acoustic_20260615/emotion_chunks/chunk_*_enriched.jsonl; do
  if [ -f "$f" ]; then
    n=$(wc -l < "$f" | tr -d ' ')
    sum=$((sum + n))
  fi
done
echo "emotion_rows: $sum"

if [ -f /Volumes/T9/asr_work/tts_ready_acoustic_20260615/tts_silver_emotion_enriched.jsonl ]; then
  echo "emotion_merged: $(wc -l < /Volumes/T9/asr_work/tts_ready_acoustic_20260615/tts_silver_emotion_enriched.jsonl | tr -d ' ')"
else
  echo "emotion_merged: no"
fi

# Upload log progress (last non-empty lines)
UPLOAD_LOG="/Volumes/T9/asr_work/tts_ready_upload_20260615/upload.log"
if [ -f "$UPLOAD_LOG" ]; then
  echo "upload_last_log:"
  tail -n 10 "$UPLOAD_LOG" 2>/dev/null | tail -n 5 || true
else
  echo "upload_last_log: no log"
fi

echo "screens:"
screen -ls || true
