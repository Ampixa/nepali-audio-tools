#!/usr/bin/env bash
set -euo pipefail

ROOT="${ROOT:-/home/ubuntu/limbu_piper}"
PY_ENV="${PY_ENV:-/opt/pytorch/bin/activate}"
REPO_ID="${REPO_ID:-ampixa/limbu-piper-lifwbt}"
TRAINING_PID="${TRAINING_PID:-54238}"
STOPPED_WRAPPER_PID="${STOPPED_WRAPPER_PID:-54059}"
INTERVAL_SEC="${INTERVAL_SEC:-300}"
STABLE_SEC="${STABLE_SEC:-120}"
MIN_FINAL_EPOCH="${MIN_FINAL_EPOCH:-250}"
CHECK_SEC="${CHECK_SEC:-300}"
LOG="${LOG:-$ROOT/hf_artifacts/watch_limbu_hf_supervisor.log}"
WATCH_LOG="${WATCH_LOG:-$ROOT/hf_artifacts/watch_limbu_hf_upload.log}"
SESSION_NAME="${SESSION_NAME:-limbu_hf_upload}"

mkdir -p "$(dirname "$LOG")"

is_training_proc_gone() {
  if [[ ! -e "/proc/$TRAINING_PID/stat" ]]; then
    return 0
  fi
  local state
  state="$(awk '{print $3}' "/proc/$TRAINING_PID/stat" 2>/dev/null || true)"
  [[ "$state" == "Z" || "$state" == "X" ]]
}

watcher_running() {
  pgrep -f "python scripts/watch_limbu_hf_upload.py --repo-id $REPO_ID --training-pid $TRAINING_PID" >/dev/null
}

start_watcher() {
  tmux kill-session -t "$SESSION_NAME" 2>/dev/null || true
  tmux new -d -s "$SESSION_NAME" \
    "bash -lc 'cd \"$ROOT\" && source \"$PY_ENV\" && python scripts/watch_limbu_hf_upload.py --repo-id \"$REPO_ID\" --training-pid \"$TRAINING_PID\" --min-final-epoch \"$MIN_FINAL_EPOCH\" --stopped-wrapper-pid \"$STOPPED_WRAPPER_PID\" --shutdown-when-done --interval-sec \"$INTERVAL_SEC\" --stable-sec \"$STABLE_SEC\" 2>&1 | tee \"$WATCH_LOG\"'"
}

while true; do
  if watcher_running; then
    echo "$(date -Is) watcher alive" >>"$LOG"
  else
    echo "$(date -Is) watcher missing; restarting" >>"$LOG"
    start_watcher
  fi

  # Once training is gone, the watcher should finalize and shut down the box.
  # Give it a short window; if this supervisor is still alive after that, keep
  # monitoring so a crashed finalization pass is restarted.
  if is_training_proc_gone; then
    echo "$(date -Is) training process gone; ensuring finalizer watcher remains active" >>"$LOG"
  fi

  sleep "$CHECK_SEC"
done
