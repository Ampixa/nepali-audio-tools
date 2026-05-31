#!/usr/bin/env bash
set -euo pipefail
export COPYFILE_DISABLE=1

HOST="${HOST:-13.223.102.114}"
USER_NAME="${USER_NAME:-ubuntu}"
PEM="${PEM:-.aws-state/noiseremover-g6-benchmark-20260528-005400.pem}"
SESSION="${SESSION:-noiseremover_nepal18}"
REMOTE_ROOT="${REMOTE_ROOT:-~/noiseremover_nepal18_timed_pipeline}"
REMOTE_LOG="${REMOTE_LOG:-~/noiseremover_nepal18_timed_pipeline.log}"
DEST="${DEST:-/Volumes/TRANSCEND/noiseremover_nepal18_timed_pipeline}"
POLL_SECONDS="${POLL_SECONDS:-300}"

log() {
  printf '[%s] %s\n' "$(date '+%Y-%m-%dT%H:%M:%S%z')" "$*"
}

ssh_remote() {
  ssh -n -o StrictHostKeyChecking=accept-new -i "$PEM" "$USER_NAME@$HOST" "$@"
}

rsync_remote_root() {
  mkdir -p "$DEST"
  rsync -az --partial --info=stats2,progress2 \
    --exclude='._*' \
    -e "ssh -o StrictHostKeyChecking=accept-new -i $PEM" \
    "$USER_NAME@$HOST:$REMOTE_ROOT/" \
    "$DEST/"
  scp -q -o StrictHostKeyChecking=accept-new -i "$PEM" \
    "$USER_NAME@$HOST:$REMOTE_LOG" \
    "$DEST/noiseremover_nepal18_timed_pipeline.log" || true
  ssh_remote "tail -n 200 $REMOTE_LOG" > "$DEST/remote-final-tail.log" || true
}

if [[ ! -f "$PEM" ]]; then
  printf 'missing ssh key: %s\n' "$PEM" >&2
  exit 1
fi

while [[ ! -d "$(dirname "$DEST")" || ! -w "$(dirname "$DEST")" ]]; do
  log "waiting for writable SSD mount: $(dirname "$DEST")"
  sleep "$POLL_SECONDS"
done

log "watching $USER_NAME@$HOST tmux session $SESSION"
while true; do
  if ! ssh_remote "true" >/dev/null 2>&1; then
    log "ssh not reachable; retrying"
    sleep "$POLL_SECONDS"
    continue
  fi

  if ssh_remote "tmux has-session -t '$SESSION' 2>/dev/null"; then
    counts="$(
      ssh_remote "root=$REMOTE_ROOT; printf 'chunks='; find \"\$root/output\" -path '*/exact_timed_segments/*' -type f -name '*.wav' 2>/dev/null | wc -l; printf 'rows='; [[ -f \"\$root/output/chunk_pairs.tsv\" ]] && tail -n +2 \"\$root/output/chunk_pairs.tsv\" | wc -l || echo 0" \
        2>/dev/null || true
    )"
    log "batch still running; ${counts//$'\n'/ }"
    sleep "$POLL_SECONDS"
    continue
  fi

  log "tmux session stopped; syncing remote root to $DEST"
  rsync_remote_root
  date '+%Y-%m-%dT%H:%M:%S%z' > "$DEST/sync-complete.timestamp"
  log "sync complete: $DEST"
  break
done
