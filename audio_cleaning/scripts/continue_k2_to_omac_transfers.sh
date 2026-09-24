#!/bin/sh
set -eu

ROOT=${NEPALI_TTS_ROOT:-"$HOME/nepali_tts_10000h"}
TRANSFER_SCRIPT=${TRANSFER_SCRIPT:-"$ROOT/control/audio_cleaning/scripts/transfer_k2_to_omac_next.sh"}
V1_JOB_PATH=${V1_JOB_PATH:-"$ROOT/jobs/k2_to_omac_v1_retry2_20260715.json"}
V1_MANIFEST=${V1_MANIFEST:-"$ROOT/manifests/omac_k2_transfer_v1.txt"}
V2_MANIFEST=${V2_MANIFEST:-"$ROOT/manifests/omac_k2_transfer_v2.txt"}
BW_LIMIT_KIB=${TRANSFER_BW_LIMIT_KIB:-5000}
MAX_ATTEMPTS=${TRANSFER_MAX_ATTEMPTS:-64}
MAX_RESUME_ROUNDS=${TRANSFER_MAX_RESUME_ROUNDS:-16}
MAX_RETRY_DELAY_SEC=${TRANSFER_MAX_RETRY_DELAY_SEC:-120}
RSYNC_TIMEOUT_SEC=${TRANSFER_RSYNC_TIMEOUT_SEC:-1800}
REMOTE_RSYNC_BIN=${TRANSFER_REMOTE_RSYNC_BIN:-/usr/bin/rsync}
POLL_SEC=${TRANSFER_POLL_SEC:-300}
CONTROLLER_ID=${CONTROLLER_ID:-"k2_to_omac_controller_$(date -u +%Y%m%dT%H%M%SZ)"}
STATE_PATH="$ROOT/jobs/$CONTROLLER_ID.json"
LOG_PATH="$ROOT/logs/$CONTROLLER_ID.log"
LOCK_DIR="$ROOT/jobs/.k2_to_omac_controller.lock"
STARTED_AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)
HEARTBEAT_PID=0
ACTIVE_TRANSFER_PID=0
CURRENT_RESUME_ROUND=0
CURRENT_PHASE="startup"
CURRENT_JOB=""
TRANSFER_STOP_GRACE_SEC=${TRANSFER_STOP_GRACE_SEC:-5}

mkdir -p "$ROOT/jobs" "$ROOT/logs"
if ! mkdir "$LOCK_DIR" 2>/dev/null; then
  echo "another k2 transfer controller holds $LOCK_DIR" >&2
  exit 2
fi
stop_active_transfer() {
  signal_name=${1:-TERM}
  if [ "$ACTIVE_TRANSFER_PID" -le 0 ] 2>/dev/null; then
    return 0
  fi

  transfer_pid=$ACTIVE_TRANSFER_PID
  child_pids=""
  if command -v pgrep >/dev/null 2>&1; then
    child_pids=$(pgrep -P "$transfer_pid" 2>/dev/null || true)
  fi
  kill -"$signal_name" "$transfer_pid" 2>/dev/null || true
  for child_pid in $child_pids; do
    kill -"$signal_name" "$child_pid" 2>/dev/null || true
  done

  (
    sleep "$TRANSFER_STOP_GRACE_SEC"
    kill -KILL "$transfer_pid" 2>/dev/null || true
    for child_pid in $child_pids; do
      kill -KILL "$child_pid" 2>/dev/null || true
    done
  ) &
  reap_watchdog_pid=$!
  wait "$transfer_pid" 2>/dev/null || true
  kill "$reap_watchdog_pid" 2>/dev/null || true
  wait "$reap_watchdog_pid" 2>/dev/null || true
  ACTIVE_TRANSFER_PID=0
}

cleanup() {
  if [ "$HEARTBEAT_PID" -gt 0 ] 2>/dev/null; then
    kill "$HEARTBEAT_PID" 2>/dev/null || true
    wait "$HEARTBEAT_PID" 2>/dev/null || true
    HEARTBEAT_PID=0
  fi
  stop_active_transfer TERM
  rmdir "$LOCK_DIR" 2>/dev/null || true
}

trap cleanup EXIT
trap 'on_signal HUP 129' HUP
trap 'on_signal INT 130' INT
trap 'on_signal TERM 143' TERM

for required in "$TRANSFER_SCRIPT" "$V1_MANIFEST" "$V2_MANIFEST"; do
  if [ ! -r "$required" ]; then
    echo "required file is not readable: $required" >&2
    exit 2
  fi
done

write_state() {
  phase=$1
  status=$2
  current_job=${3:-}
  message=${4:-}
  CURRENT_PHASE=$phase
  CURRENT_JOB=$current_job
  if [ "$ACTIVE_TRANSFER_PID" -gt 0 ] 2>/dev/null; then
    active_transfer_json=$ACTIVE_TRANSFER_PID
  else
    active_transfer_json=null
  fi
  updated_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  jq -n \
    --arg controller_id "$CONTROLLER_ID" \
    --arg status "$status" \
    --arg phase "$phase" \
    --arg current_job "$current_job" \
    --arg message "$message" \
    --arg started_at "$STARTED_AT" \
    --arg updated_at "$updated_at" \
    --arg log "$LOG_PATH" \
    --arg transfer_remote_rsync_binary "$REMOTE_RSYNC_BIN" \
    --argjson pid "$$" \
    --argjson resume_round "$CURRENT_RESUME_ROUND" \
    --argjson max_resume_rounds "$MAX_RESUME_ROUNDS" \
    --argjson active_transfer_pid "$active_transfer_json" \
    '{
      controller_id: $controller_id,
      kind: "sequential_transfer_controller",
      status: $status,
      phase: $phase,
      current_job: $current_job,
      message: $message,
      pid: $pid,
      resume_round: $resume_round,
      max_resume_rounds: $max_resume_rounds,
      active_transfer_pid: $active_transfer_pid,
      started_at: $started_at,
      updated_at: $updated_at,
      log: $log,
      transfer_remote_rsync_binary: $transfer_remote_rsync_binary
    }' >"$STATE_PATH.tmp"
  mv "$STATE_PATH.tmp" "$STATE_PATH"
}

on_signal() {
  signal_name=$1
  exit_code=$2
  trap - HUP INT TERM
  if [ "$HEARTBEAT_PID" -gt 0 ] 2>/dev/null; then
    kill "$HEARTBEAT_PID" 2>/dev/null || true
    wait "$HEARTBEAT_PID" 2>/dev/null || true
    HEARTBEAT_PID=0
  fi
  stop_active_transfer "$signal_name"
  write_state "$CURRENT_PHASE" "interrupted" "$CURRENT_JOB" \
    "Controller received $signal_name; active transfer child was reaped."
  finished_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  jq \
    --arg interrupted_signal "$signal_name" \
    --arg finished_at "$finished_at" \
    --arg terminal_state_source "controller_signal_trap" \
    --argjson exit_code "$exit_code" \
    '. + {
      interrupted_signal: $interrupted_signal,
      finished_at: $finished_at,
      terminal_state_source: $terminal_state_source,
      exit_code: $exit_code
    }' \
    "$STATE_PATH" >"$STATE_PATH.signal.tmp"
  mv "$STATE_PATH.signal.tmp" "$STATE_PATH"
  rmdir "$LOCK_DIR" 2>/dev/null || true
  trap - EXIT
  exit "$exit_code"
}

job_verified() {
  job_path=$1
  [ -r "$job_path" ] &&
    jq -e '.status == "complete" and .exit_code == 0 and .verification_differences == 0' \
      "$job_path" >/dev/null 2>&1
}

job_running() {
  job_path=$1
  [ -r "$job_path" ] || return 1
  [ "$(jq -r '.status // ""' "$job_path")" = "running" ] || return 1
  job_pid=$(jq -r '.pid // 0' "$job_path")
  [ "$job_pid" -gt 0 ] 2>/dev/null && kill -0 "$job_pid" 2>/dev/null
}

reconcile_dead_running_job() {
  job_path=$1
  [ -r "$job_path" ] || return 0
  [ "$(jq -r '.status // ""' "$job_path")" = "running" ] || return 0
  if job_running "$job_path"; then
    return 1
  fi

  reconciled_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  jq \
    --arg reconciled_at "$reconciled_at" \
    --arg controller_id "$CONTROLLER_ID" \
    '. + {
      status: "interrupted",
      finished_at: $reconciled_at,
      terminal_state_source: "controller_dead_pid_reconciliation",
      reconciliation: {
        reconciled_at: $reconciled_at,
        reconciled_by_controller: $controller_id,
        reason: "recorded_running_pid_is_not_live"
      }
    }' \
    "$job_path" >"$job_path.reconcile.tmp"
  mv "$job_path.reconcile.tmp" "$job_path"
  return 0
}

reconcile_startup_records() {
  for job_path in "$ROOT"/jobs/k2_to_omac_v*.json; do
    [ -e "$job_path" ] || continue
    [ "$(jq -r '.status // ""' "$job_path")" = "running" ] || continue
    if job_running "$job_path"; then
      if [ "$job_path" != "$V1_JOB_PATH" ]; then
        echo "live superseded transfer blocks controller startup: $job_path" >&2
        return 1
      fi
      continue
    fi
    reconcile_dead_running_job "$job_path"
    printf '[%s] reconciled dead running record: %s\n' \
      "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$job_path"
  done
}

start_heartbeat() {
  phase=$1
  job_path=$2
  (
    while :; do
      write_state "$phase" "waiting" "$job_path" \
        "Transfer child is active; controller heartbeat is current."
      sleep "$POLL_SEC"
    done
  ) &
  HEARTBEAT_PID=$!
}

stop_heartbeat() {
  if [ "$HEARTBEAT_PID" -gt 0 ] 2>/dev/null; then
    kill "$HEARTBEAT_PID" 2>/dev/null || true
    wait "$HEARTBEAT_PID" 2>/dev/null || true
    HEARTBEAT_PID=0
  fi
}

wait_for_job() {
  phase=$1
  job_path=$2
  while :; do
    if job_verified "$job_path"; then
      return 0
    fi
    if ! job_running "$job_path"; then
      return 1
    fi
    write_state "$phase" "waiting" "$job_path" "Waiting for verified transfer completion."
    sleep "$POLL_SEC"
  done
}

run_phase() {
  phase=$1
  manifest=$2
  current_job=${3:-}
  resume_round=0
  CURRENT_RESUME_ROUND=0

  while :; do
    if [ -n "$current_job" ]; then
      if wait_for_job "$phase" "$current_job"; then
        write_state "$phase" "verified" "$current_job" "Transfer verified with zero differences."
        printf '[%s] %s verified: %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$phase" "$current_job"
        return 0
      fi
      reconcile_dead_running_job "$current_job" || {
        write_state "$phase" "blocked" "$current_job" \
          "A transfer marked running still has a live PID."
        return 1
      }
      printf '[%s] %s needs a resume after: %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$phase" "$current_job"
    fi

    next_resume_round=$((resume_round + 1))
    if [ "$next_resume_round" -gt "$MAX_RESUME_ROUNDS" ]; then
      CURRENT_RESUME_ROUND=$resume_round
      write_state "$phase" "failed" "$current_job" "Maximum resume rounds exhausted."
      return 1
    fi
    resume_round=$next_resume_round
    CURRENT_RESUME_ROUND=$resume_round

    job_id="k2_to_omac_${phase}_resume_r${resume_round}_$(date -u +%Y%m%dT%H%M%SZ)"
    current_job="$ROOT/jobs/$job_id.json"
    write_state "$phase" "launching" "$current_job" "Launching a low-priority resumable transfer."
    env \
      NEPALI_TTS_ROOT="$ROOT" \
      TRANSFER_MANIFEST="$manifest" \
      TRANSFER_BW_LIMIT_KIB="$BW_LIMIT_KIB" \
      TRANSFER_MAX_ATTEMPTS="$MAX_ATTEMPTS" \
      TRANSFER_MAX_RETRY_DELAY_SEC="$MAX_RETRY_DELAY_SEC" \
      TRANSFER_RSYNC_TIMEOUT_SEC="$RSYNC_TIMEOUT_SEC" \
      TRANSFER_REMOTE_RSYNC_BIN="$REMOTE_RSYNC_BIN" \
      JOB_ID="$job_id" \
      "$TRANSFER_SCRIPT" &
    ACTIVE_TRANSFER_PID=$!
    write_state "$phase" "waiting" "$current_job" \
      "Transfer child is active; controller heartbeat is current."
    start_heartbeat "$phase" "$current_job"
    if wait "$ACTIVE_TRANSFER_PID"
    then
      :
    else
      :
    fi
    ACTIVE_TRANSFER_PID=0
    stop_heartbeat
  done
}

: >"$LOG_PATH"
exec >>"$LOG_PATH" 2>&1
write_state "v1" "starting" "$V1_JOB_PATH" "Sequential transfer controller started."
if ! reconcile_startup_records; then
  write_state "v1" "blocked" "$V1_JOB_PATH" \
    "A superseded transfer still has a live PID; no new transfer was launched."
  exit 2
fi
write_state "v1" "running" "$V1_JOB_PATH" "Startup reconciliation passed."

if ! run_phase "v1" "$V1_MANIFEST" "$V1_JOB_PATH"; then
  exit 1
fi
if ! run_phase "v2" "$V2_MANIFEST" ""; then
  exit 1
fi

CURRENT_RESUME_ROUND=0
write_state "complete" "complete" "" "Both transfer tranches verified with zero differences."
printf '[%s] all transfer tranches verified\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
