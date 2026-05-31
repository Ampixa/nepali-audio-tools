#!/usr/bin/env bash
set -euo pipefail

ROOT="${ROOT:-/home/ubuntu/limbu_piper}"
PY_ENV="${PY_ENV:-/opt/pytorch/bin/activate}"
RUN_DIR="${RUN_DIR:-$ROOT/training/lifwbt_single/run_warmstart_001}"
DATASET_DIR="${DATASET_DIR:-$ROOT/training/lifwbt_single/dataset}"
RESUME_CKPT="${RESUME_CKPT:-$RUN_DIR/checkpoints/epoch=49-step=48900.ckpt}"
LOG_DIR="${LOG_DIR:-$ROOT/training/lifwbt_single/logs}"
TRAIN_LOG="${TRAIN_LOG:-$LOG_DIR/train_resume_ckpt5.log}"
PID_FILE="${PID_FILE:-$RUN_DIR/piper_train.pid}"
MAX_EPOCHS="${MAX_EPOCHS:-250}"
CHECKPOINT_EPOCHS="${CHECKPOINT_EPOCHS:-5}"
BATCH_SIZE="${BATCH_SIZE:-12}"
NUM_WORKERS="${NUM_WORKERS:-2}"
TRAIN_SESSION="${TRAIN_SESSION:-limbu_piper_train}"
WATCH_SESSION="${WATCH_SESSION:-limbu_hf_upload}"
SUPERVISOR_SESSION="${SUPERVISOR_SESSION:-limbu_hf_supervisor}"
REPO_ID="${REPO_ID:-ampixa/limbu-piper-lifwbt}"

mkdir -p "$LOG_DIR"

if [[ ! -f "$RESUME_CKPT" ]]; then
  echo "missing resume checkpoint: $RESUME_CKPT" >&2
  exit 1
fi

tmux kill-session -t "$SUPERVISOR_SESSION" 2>/dev/null || true
tmux kill-session -t "$WATCH_SESSION" 2>/dev/null || true

while read -r pid; do
  [[ -n "$pid" ]] || continue
  kill -TERM "$pid" 2>/dev/null || true
done < <(pgrep -f "python -m piper_train.*$RUN_DIR" || true)
sleep 5
while read -r pid; do
  [[ -n "$pid" ]] || continue
  kill -KILL "$pid" 2>/dev/null || true
done < <(pgrep -f "python -m piper_train.*$RUN_DIR" || true)
tmux kill-session -t "$TRAIN_SESSION" 2>/dev/null || true

rm -f "$PID_FILE"
tmux new -d -s "$TRAIN_SESSION" \
  "bash -lc 'cd \"$ROOT\"; source \"$PY_ENV\"; WANDB_MODE=offline WANDB_SILENT=true python -u -m piper_train --dataset-dir \"$DATASET_DIR\" --default_root_dir \"$RUN_DIR\" --resume_from_checkpoint \"$RESUME_CKPT\" --accelerator gpu --devices 1 --precision 16-mixed --batch-size \"$BATCH_SIZE\" --num-workers \"$NUM_WORKERS\" --max_epochs \"$MAX_EPOCHS\" --validation-split 0.02 --limit-val-batches 20 --val-every-n-epochs 5 --checkpoint-epochs \"$CHECKPOINT_EPOCHS\" --save-top-k -1 --no-wavlm --audio-log-epochs 0 >> \"$TRAIN_LOG\" 2>&1 & echo \$! > \"$PID_FILE\"; wait \$(cat \"$PID_FILE\")'"

for _ in {1..60}; do
  if [[ -s "$PID_FILE" ]] && [[ -e "/proc/$(cat "$PID_FILE")" ]]; then
    break
  fi
  sleep 1
done

if [[ ! -s "$PID_FILE" ]] || [[ ! -e "/proc/$(cat "$PID_FILE")" ]]; then
  echo "trainer did not start; recent log:" >&2
  tail -n 120 "$TRAIN_LOG" >&2 || true
  exit 1
fi

TRAINING_PID="$(cat "$PID_FILE")"
tmux new -d -s "$WATCH_SESSION" \
  "bash -lc 'cd \"$ROOT\" && source \"$PY_ENV\" && python scripts/watch_limbu_hf_upload.py --repo-id \"$REPO_ID\" --training-pid \"$TRAINING_PID\" --min-final-epoch \"$MAX_EPOCHS\" --stopped-wrapper-pid 0 --shutdown-when-done --interval-sec 300 --stable-sec 120 2>&1 | tee \"$ROOT/hf_artifacts/watch_limbu_hf_upload.log\"'"

tmux new -d -s "$SUPERVISOR_SESSION" \
  "bash -lc 'cd \"$ROOT\" && TRAINING_PID=\"$TRAINING_PID\" STOPPED_WRAPPER_PID=0 MIN_FINAL_EPOCH=\"$MAX_EPOCHS\" CHECK_SEC=300 ./scripts/supervise_limbu_hf_upload.sh'"

echo "trainer_pid=$TRAINING_PID"
tmux ls
ps -eo pid,ppid,stat,etime,cmd | grep -E "piper_train|watch_limbu|supervise_limbu" | grep -v grep || true
