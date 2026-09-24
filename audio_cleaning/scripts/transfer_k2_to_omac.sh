#!/bin/sh
set -eu

ROOT=${NEPALI_TTS_ROOT:-"$HOME/nepali_tts_10000h"}
SOURCE_HOST=${K2_SOURCE_HOST:-"k2@192.168.10.30"}
SOURCE_ROOT=${K2_SOURCE_ROOT:-"/Volumes/T9/asr_work"}
SSH_KEY=${K2_SSH_KEY:-"$HOME/.ssh/id_ed25519_k2_transfer"}
TRANSFER_MANIFEST=${TRANSFER_MANIFEST:-"$ROOT/manifests/omac_k2_transfer_v1.txt"}
DESTINATION=${TRANSFER_DESTINATION:-"$ROOT/k2_mirror/asr_work"}
BW_LIMIT_KIB=${TRANSFER_BW_LIMIT_KIB:-5000}
MAX_ATTEMPTS=${TRANSFER_MAX_ATTEMPTS:-64}
RETRY_DELAY_SEC=${TRANSFER_RETRY_DELAY_SEC:-30}
MAX_RETRY_DELAY_SEC=${TRANSFER_MAX_RETRY_DELAY_SEC:-120}
RSYNC_TIMEOUT_SEC=${TRANSFER_RSYNC_TIMEOUT_SEC:-1800}
RSYNC_BIN=${TRANSFER_RSYNC_BIN:-/usr/bin/rsync}
REMOTE_RSYNC_BIN=${TRANSFER_REMOTE_RSYNC_BIN:-/usr/bin/rsync}
NICE_BIN=${TRANSFER_NICE_BIN:-/usr/bin/nice}
JOB_ID=${JOB_ID:-"k2_to_omac_$(date -u +%Y%m%dT%H%M%SZ)"}
JOB_PATH="$ROOT/jobs/$JOB_ID.json"
LOG_PATH="$ROOT/logs/$JOB_ID.log"
VERIFY_LOG_PATH="$ROOT/logs/$JOB_ID.verify.log"
EFFECTIVE_MANIFEST="$ROOT/jobs/$JOB_ID.files-from"
ACTIVE_RSYNC_PID=0
ACTIVE_RSYNC_PHASE=""

for directory in \
  inputs manifests jobs logs checkpoints quality transcripts speakers dedupe \
  review publisher_candidates failed_or_quarantined k2_mirror/asr_work
do
  mkdir -p "$ROOT/$directory"
done

if [ ! -r "$TRANSFER_MANIFEST" ]; then
  echo "transfer manifest is not readable: $TRANSFER_MANIFEST" >&2
  exit 2
fi
if [ ! -r "$SSH_KEY" ]; then
  echo "transfer SSH key is not readable: $SSH_KEY" >&2
  exit 2
fi
if [ ! -x "$RSYNC_BIN" ]; then
  echo "rsync executable is not available: $RSYNC_BIN" >&2
  exit 2
fi
if [ ! -x "$NICE_BIN" ]; then
  echo "nice executable is not available: $NICE_BIN" >&2
  exit 2
fi
case "$REMOTE_RSYNC_BIN" in
  /*) ;;
  *) echo "remote rsync executable must be an absolute path: $REMOTE_RSYNC_BIN" >&2; exit 2 ;;
esac
case "$REMOTE_RSYNC_BIN" in
  *[!A-Za-z0-9_./+-]*)
    echo "remote rsync executable contains unsafe characters: $REMOTE_RSYNC_BIN" >&2
    exit 2
    ;;
esac
REMOTE_RSYNC_PATH="/usr/bin/nice -n 19 $REMOTE_RSYNC_BIN"

MANIFEST_SHA256=$(shasum -a 256 "$TRANSFER_MANIFEST" | awk '{print $1}')
MANIFEST_TOTAL_LINES=$(awk 'END {print NR + 0}' "$TRANSFER_MANIFEST")
MANIFEST_COMMENT_LINES_EXCLUDED=$(
  awk '/^#( |$)/ {count += 1} END {print count + 0}' "$TRANSFER_MANIFEST"
)
MANIFEST_BLANK_LINES_EXCLUDED=$(
  awk '/^[[:space:]]*$/ {count += 1} END {print count + 0}' "$TRANSFER_MANIFEST"
)
awk '
  /^[[:space:]]*$/ { next }
  /^#( |$)/ { next }
  { print }
' "$TRANSFER_MANIFEST" >"$EFFECTIVE_MANIFEST.tmp"
mv "$EFFECTIVE_MANIFEST.tmp" "$EFFECTIVE_MANIFEST"
MANIFEST_DATA_LINES=$(awk 'END {print NR + 0}' "$EFFECTIVE_MANIFEST")
[ "$MANIFEST_DATA_LINES" -gt 0 ] || {
  echo "transfer manifest has no data paths after comment normalization: $TRANSFER_MANIFEST" >&2
  exit 2
}
EFFECTIVE_MANIFEST_SHA256=$(shasum -a 256 "$EFFECTIVE_MANIFEST" | awk '{print $1}')
STARTED_AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)

jq -n \
  --arg job_id "$JOB_ID" \
  --arg host "$(hostname)" \
  --arg source_host "$SOURCE_HOST" \
  --arg source_root "$SOURCE_ROOT" \
  --arg destination "$DESTINATION" \
  --arg manifest "$TRANSFER_MANIFEST" \
  --arg manifest_sha256 "$MANIFEST_SHA256" \
  --arg effective_manifest "$EFFECTIVE_MANIFEST" \
  --arg effective_manifest_sha256 "$EFFECTIVE_MANIFEST_SHA256" \
  --arg started_at "$STARTED_AT" \
  --arg log "$LOG_PATH" \
  --arg rsync_binary "$RSYNC_BIN" \
  --arg remote_rsync_binary "$REMOTE_RSYNC_BIN" \
  --arg remote_rsync_path "$REMOTE_RSYNC_PATH" \
  --arg nice_binary "$NICE_BIN" \
  --argjson pid "$$" \
  --argjson bandwidth_limit_kib "$BW_LIMIT_KIB" \
  --argjson max_attempts "$MAX_ATTEMPTS" \
  --argjson manifest_total_lines "$MANIFEST_TOTAL_LINES" \
  --argjson manifest_comment_lines_excluded "$MANIFEST_COMMENT_LINES_EXCLUDED" \
  --argjson manifest_blank_lines_excluded "$MANIFEST_BLANK_LINES_EXCLUDED" \
  --argjson manifest_data_lines "$MANIFEST_DATA_LINES" \
  --argjson initial_retry_delay_sec "$RETRY_DELAY_SEC" \
  --argjson max_retry_delay_sec "$MAX_RETRY_DELAY_SEC" \
  --argjson rsync_timeout_sec "$RSYNC_TIMEOUT_SEC" \
  '{
    job_id: $job_id,
    kind: "rsync_transfer",
    status: "running",
    host: $host,
    pid: $pid,
    source_host: $source_host,
    source_root: $source_root,
    destination: $destination,
    transfer_manifest: $manifest,
    transfer_manifest_sha256: $manifest_sha256,
    effective_transfer_manifest: $effective_manifest,
    effective_transfer_manifest_sha256: $effective_manifest_sha256,
    transfer_manifest_total_lines: $manifest_total_lines,
    transfer_manifest_comment_lines_excluded: $manifest_comment_lines_excluded,
    transfer_manifest_blank_lines_excluded: $manifest_blank_lines_excluded,
    transfer_manifest_data_lines: $manifest_data_lines,
    bandwidth_limit_kib: $bandwidth_limit_kib,
    max_attempts: $max_attempts,
    initial_retry_delay_sec: $initial_retry_delay_sec,
    max_retry_delay_sec: $max_retry_delay_sec,
    rsync_timeout_sec: $rsync_timeout_sec,
    attempts_completed: 0,
    started_at: $started_at,
    log: $log,
    rsync_binary: $rsync_binary,
    remote_rsync_binary: $remote_rsync_binary,
    remote_rsync_path: $remote_rsync_path,
    nice_binary: $nice_binary,
    active_rsync_pid: null,
    active_rsync_phase: null
  }' >"$JOB_PATH.tmp"
mv "$JOB_PATH.tmp" "$JOB_PATH"

# shellcheck disable=SC2329  # Invoked by signal traps below.
interrupt_worker() {
  signal_name=$1
  exit_code=$2
  trap - HUP INT TERM
  if [ "$ACTIVE_RSYNC_PID" -gt 0 ] 2>/dev/null; then
    kill -TERM "$ACTIVE_RSYNC_PID" 2>/dev/null || true
    wait "$ACTIVE_RSYNC_PID" 2>/dev/null || true
  fi
  ACTIVE_RSYNC_PID=0
  finished_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  jq \
    --arg status "interrupted" \
    --arg finished_at "$finished_at" \
    --arg interrupted_signal "$signal_name" \
    --arg terminal_state_source "worker_signal_trap" \
    --argjson exit_code "$exit_code" \
    '. + {
      status: $status,
      finished_at: $finished_at,
      exit_code: $exit_code,
      interrupted_signal: $interrupted_signal,
      terminal_state_source: $terminal_state_source,
      active_rsync_pid: null,
      active_rsync_phase: null
    }' \
    "$JOB_PATH" >"$JOB_PATH.interrupt.tmp"
  mv "$JOB_PATH.interrupt.tmp" "$JOB_PATH"
  exit "$exit_code"
}

trap 'interrupt_worker HUP 129' HUP
trap 'interrupt_worker INT 130' INT
trap 'interrupt_worker TERM 143' TERM

ATTEMPT=1
EXIT_CODE=1
CURRENT_RETRY_DELAY_SEC=$RETRY_DELAY_SEC
: >"$LOG_PATH"
while [ "$ATTEMPT" -le "$MAX_ATTEMPTS" ]; do
  printf '\n[%s] attempt %s of %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$ATTEMPT" "$MAX_ATTEMPTS" \
    >>"$LOG_PATH"
  set +e
  "$NICE_BIN" -n 19 "$RSYNC_BIN" \
    -a \
    --recursive \
    --partial \
    --partial-dir=.rsync-partial \
    --bwlimit="$BW_LIMIT_KIB" \
    --timeout="$RSYNC_TIMEOUT_SEC" \
    --stats \
    --files-from="$EFFECTIVE_MANIFEST" \
    --rsync-path="$REMOTE_RSYNC_PATH" \
    -e "ssh -i $SSH_KEY -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=15 -o ServerAliveInterval=30 -o ServerAliveCountMax=6" \
    "$SOURCE_HOST:$SOURCE_ROOT/" \
    "$DESTINATION/" \
    >>"$LOG_PATH" 2>&1 &
  ACTIVE_RSYNC_PID=$!
  ACTIVE_RSYNC_PHASE="transfer"
  ATTEMPT_STARTED_AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  jq \
    --argjson attempt_in_progress "$ATTEMPT" \
    --arg attempt_started_at "$ATTEMPT_STARTED_AT" \
    --argjson active_rsync_pid "$ACTIVE_RSYNC_PID" \
    --arg active_rsync_phase "$ACTIVE_RSYNC_PHASE" \
    '. + {
      attempt_in_progress: $attempt_in_progress,
      attempt_started_at: $attempt_started_at,
      active_rsync_pid: $active_rsync_pid,
      active_rsync_phase: $active_rsync_phase
    }' \
    "$JOB_PATH" >"$JOB_PATH.tmp"
  mv "$JOB_PATH.tmp" "$JOB_PATH"
  wait "$ACTIVE_RSYNC_PID"
  EXIT_CODE=$?
  ACTIVE_RSYNC_PID=0
  ACTIVE_RSYNC_PHASE=""
  set -e

  ATTEMPT_FINISHED_AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  jq \
    --argjson attempts_completed "$ATTEMPT" \
    --argjson last_exit_code "$EXIT_CODE" \
    --arg attempt_finished_at "$ATTEMPT_FINISHED_AT" \
    '. + {
      attempts_completed: $attempts_completed,
      last_exit_code: $last_exit_code,
      attempt_finished_at: $attempt_finished_at,
      attempt_in_progress: null,
      active_rsync_pid: null,
      active_rsync_phase: null
    }' \
    "$JOB_PATH" >"$JOB_PATH.tmp"
  mv "$JOB_PATH.tmp" "$JOB_PATH"

  if [ "$EXIT_CODE" -eq 0 ]; then
    break
  fi
  if [ "$ATTEMPT" -lt "$MAX_ATTEMPTS" ]; then
    jq \
      --argjson next_retry_delay_sec "$CURRENT_RETRY_DELAY_SEC" \
      '. + {next_retry_delay_sec: $next_retry_delay_sec}' \
      "$JOB_PATH" >"$JOB_PATH.tmp"
    mv "$JOB_PATH.tmp" "$JOB_PATH"
    sleep "$CURRENT_RETRY_DELAY_SEC"
    CURRENT_RETRY_DELAY_SEC=$((CURRENT_RETRY_DELAY_SEC * 2))
    if [ "$CURRENT_RETRY_DELAY_SEC" -gt "$MAX_RETRY_DELAY_SEC" ]; then
      CURRENT_RETRY_DELAY_SEC=$MAX_RETRY_DELAY_SEC
    fi
  fi
  ATTEMPT=$((ATTEMPT + 1))
done

VERIFY_DIFFERENCES=-1
if [ "$EXIT_CODE" -eq 0 ]; then
  set +e
  "$NICE_BIN" -n 19 "$RSYNC_BIN" \
    -a \
    --recursive \
    --dry-run \
    --itemize-changes \
    --files-from="$EFFECTIVE_MANIFEST" \
    --rsync-path="$REMOTE_RSYNC_PATH" \
    -e "ssh -i $SSH_KEY -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=15 -o ServerAliveInterval=30 -o ServerAliveCountMax=6" \
    "$SOURCE_HOST:$SOURCE_ROOT/" \
    "$DESTINATION/" \
    >"$VERIFY_LOG_PATH" 2>&1 &
  ACTIVE_RSYNC_PID=$!
  ACTIVE_RSYNC_PHASE="verification"
  VERIFY_STARTED_AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  jq \
    --arg verification_started_at "$VERIFY_STARTED_AT" \
    --argjson active_rsync_pid "$ACTIVE_RSYNC_PID" \
    --arg active_rsync_phase "$ACTIVE_RSYNC_PHASE" \
    '. + {
      verification_started_at: $verification_started_at,
      active_rsync_pid: $active_rsync_pid,
      active_rsync_phase: $active_rsync_phase
    }' \
    "$JOB_PATH" >"$JOB_PATH.tmp"
  mv "$JOB_PATH.tmp" "$JOB_PATH"
  wait "$ACTIVE_RSYNC_PID"
  VERIFY_EXIT_CODE=$?
  ACTIVE_RSYNC_PID=0
  ACTIVE_RSYNC_PHASE=""
  set -e
  if [ "$VERIFY_EXIT_CODE" -eq 0 ]; then
    VERIFY_DIFFERENCES=$(wc -l <"$VERIFY_LOG_PATH" | tr -d ' ')
    if [ "$VERIFY_DIFFERENCES" -ne 0 ]; then
      EXIT_CODE=3
    fi
  else
    EXIT_CODE=$VERIFY_EXIT_CODE
  fi
fi

FINISHED_AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)
if [ "$EXIT_CODE" -eq 0 ]; then
  STATUS=complete
else
  STATUS=failed
fi

jq \
  --arg status "$STATUS" \
  --arg finished_at "$FINISHED_AT" \
  --argjson exit_code "$EXIT_CODE" \
  --arg verification_log "$VERIFY_LOG_PATH" \
  --argjson verification_differences "$VERIFY_DIFFERENCES" \
  '. + {
    status: $status,
    finished_at: $finished_at,
    exit_code: $exit_code,
    verification_log: $verification_log,
    verification_differences: $verification_differences,
    active_rsync_pid: null,
    active_rsync_phase: null
  }' \
  "$JOB_PATH" >"$JOB_PATH.tmp"
mv "$JOB_PATH.tmp" "$JOB_PATH"

exit "$EXIT_CODE"
