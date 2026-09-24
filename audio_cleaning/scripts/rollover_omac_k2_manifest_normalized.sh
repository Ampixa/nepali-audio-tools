#!/bin/sh
set -eu

ROOT=${NEPALI_TTS_ROOT:-"$HOME/nepali_tts_10000h"}
CONTROL=${OMAC_CONTROL_ROOT:-"$ROOT/control/audio_cleaning/scripts"}
STAMP=${ROLLOVER_STAMP:-$(date -u +%Y%m%dT%H%M%SZ)}
OLD_CONTROLLER_ID=${OLD_CONTROLLER_ID:-k2_to_omac_controller_receiver_rsync3_20260724T003330Z}
OLD_TRANSFER_ID=${OLD_TRANSFER_ID:-k2_to_omac_v2_resume_r1_20260724T013932Z}
OLD_DEPENDENT_IDS=${OLD_DEPENDENT_IDS:-"omac_post_transfer_audits_receiver_rsync3_20260724T003330Z omac_queryable_reproduction_audit_receiver_rsync3_20260724T003330Z omac_indicvoices_ast_pilot_receiver_rsync3_20260724T003330Z omac_indicvoices_fingerprint_audit_receiver_rsync3_20260724T003330Z omac_indicvoices_ast_full_quality_receiver_rsync3_20260724T003330Z"}
CONTROLLER_SCRIPT=${CONTROLLER_SCRIPT:-"$CONTROL/continue_k2_to_omac_transfers_rsync3_v1.sh"}
TRANSFER_SCRIPT=${TRANSFER_SCRIPT:-"$CONTROL/transfer_k2_to_omac_rsync3_v2.sh"}
LOCAL_RSYNC_BIN=${TRANSFER_RSYNC_BIN:-"$ROOT/tools/rsync-3.4.1/run_rsync.sh"}
EXPECTED_OLD_LOCAL_RSYNC_BIN=${EXPECTED_OLD_LOCAL_RSYNC_BIN:-"$ROOT/tools/rsync-3.4.1/run_rsync.sh"}
REMOTE_RSYNC_BIN=${TRANSFER_REMOTE_RSYNC_BIN:-/opt/homebrew/bin/rsync}
SOURCE_HOST=${K2_SOURCE_HOST:-k2@192.168.10.30}
SOURCE_ROOT=${K2_SOURCE_ROOT:-/Volumes/T9/asr_work}
SSH_KEY=${K2_SSH_KEY:-"$HOME/.ssh/id_ed25519_k2_transfer"}
V1_JOB_PATH=${V1_JOB_PATH:-"$ROOT/jobs/k2_to_omac_v1_resume_20260716T211657Z.json"}
V1_MANIFEST=${V1_MANIFEST:-"$ROOT/manifests/omac_k2_transfer_v1.txt"}
V2_MANIFEST=${V2_MANIFEST:-"$ROOT/manifests/omac_k2_transfer_v2.txt"}
PROBE_SOURCE_REL=${RSYNC_PROBE_SOURCE_REL:-tts_ready_upload_20260615/audio/489/tts_silver_merged_yt_Dd2yPe6HFQA_000450.wav}
BOUNDARY_POLL_SEC=${ROLLOVER_BOUNDARY_POLL_SEC:-5}
MAX_WAIT_SEC=${ROLLOVER_MAX_WAIT_SEC:-10800}
STOP_WAIT_SEC=${ROLLOVER_STOP_WAIT_SEC:-60}
VALIDATE_ONLY=${ROLLOVER_VALIDATE_ONLY:-0}
EXPECTED_SOURCE_MANIFEST_SHA256=${EXPECTED_SOURCE_MANIFEST_SHA256:-212b5d4218abc42fa52d944c0de51941c15a703df52d0d8debf3b357678c2a77}
EXPECTED_EFFECTIVE_MANIFEST_SHA256=${EXPECTED_EFFECTIVE_MANIFEST_SHA256:-6ef01adcc456d7dc27867986d94224560d23d31e97aca8d4242c4d327b4e03d1}
EXPECTED_MANIFEST_COMMENT_LINES_EXCLUDED=${EXPECTED_MANIFEST_COMMENT_LINES_EXCLUDED:-5}
EXPECTED_MANIFEST_DATA_LINES=${EXPECTED_MANIFEST_DATA_LINES:-81}

ROLLOVER_ID="omac_manifest_normalized_rollover_$STAMP"
NEW_CONTROLLER_ID="k2_to_omac_controller_manifest_normalized_$STAMP"
POST_ID="omac_post_transfer_audits_manifest_normalized_$STAMP"
QUERY_ID="omac_queryable_reproduction_audit_manifest_normalized_$STAMP"
PILOT_ID="omac_indicvoices_ast_pilot_manifest_normalized_$STAMP"
FINGERPRINT_ID="omac_indicvoices_fingerprint_audit_manifest_normalized_$STAMP"
FULL_ID="omac_indicvoices_ast_full_quality_manifest_normalized_$STAMP"
STATE_PATH="$ROOT/jobs/$ROLLOVER_ID.json"
LOG_PATH="$ROOT/logs/$ROLLOVER_ID.log"
RECEIPT="$ROOT/checkpoints/$ROLLOVER_ID.json"
LOCK_DIR="$ROOT/jobs/.omac_manifest_normalized_rollover.lock"
PROBE_DIR="$ROOT/runtime_probes/$ROLLOVER_ID"
BOUNDARY_ATTEMPT=0
CURRENT_PHASE="startup"
FINALIZED=0

case "$(hostname)" in
  *omac*|*Omac*) ;;
  *) echo "receiver rollover is restricted to the OMAC worker" >&2; exit 2 ;;
esac
case "$VALIDATE_ONLY" in
  0|1) ;;
  *) echo "ROLLOVER_VALIDATE_ONLY must be 0 or 1" >&2; exit 2 ;;
esac
case "$EXPECTED_OLD_LOCAL_RSYNC_BIN" in
  /*) ;;
  *) echo "expected old local rsync executable must be an absolute path" >&2; exit 2 ;;
esac
case "$EXPECTED_MANIFEST_COMMENT_LINES_EXCLUDED:$EXPECTED_MANIFEST_DATA_LINES" in
  *[!0-9:]*|:*|*:) echo "expected manifest line counts must be non-negative integers" >&2; exit 2 ;;
esac

for required in \
  "$CONTROLLER_SCRIPT" "$TRANSFER_SCRIPT" "$LOCAL_RSYNC_BIN" \
  "$V1_JOB_PATH" "$V1_MANIFEST" "$V2_MANIFEST" "$SSH_KEY"
do
  [ -r "$required" ] || {
    echo "required rollover input is not readable: $required" >&2
    exit 2
  }
done
[ -x "$LOCAL_RSYNC_BIN" ] || {
  echo "local rsync launcher is not executable: $LOCAL_RSYNC_BIN" >&2
  exit 2
}
"$LOCAL_RSYNC_BIN" --version | grep -F 'rsync  version 3.4.1  protocol version 32' >/dev/null || {
  echo "local rsync launcher is not the pinned 3.4.1 runtime" >&2
  exit 2
}
case "$REMOTE_RSYNC_BIN" in
  /*) ;;
  *) echo "remote rsync executable must be an absolute path" >&2; exit 2 ;;
esac
case "$REMOTE_RSYNC_BIN" in
  *[!A-Za-z0-9_./+-]*) echo "remote rsync executable contains unsafe characters" >&2; exit 2 ;;
esac

mkdir -p "$ROOT/jobs" "$ROOT/logs" "$ROOT/checkpoints" "$ROOT/runtime_probes"
if ! mkdir "$LOCK_DIR" 2>/dev/null; then
  echo "another receiver rollover holds $LOCK_DIR" >&2
  exit 2
fi

write_state() {
  phase=$1
  status=$2
  message=$3
  CURRENT_PHASE=$phase
  updated_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  jq -n \
    --arg job_id "$ROLLOVER_ID" \
    --arg phase "$phase" \
    --arg status "$status" \
    --arg message "$message" \
    --arg updated_at "$updated_at" \
    --arg old_controller_id "$OLD_CONTROLLER_ID" \
    --arg old_transfer_id "$OLD_TRANSFER_ID" \
    --arg new_controller_id "$NEW_CONTROLLER_ID" \
    --arg local_rsync_binary "$LOCAL_RSYNC_BIN" \
    --arg expected_old_local_rsync_binary "$EXPECTED_OLD_LOCAL_RSYNC_BIN" \
    --arg transfer_script "$TRANSFER_SCRIPT" \
    --arg expected_source_manifest_sha256 "$EXPECTED_SOURCE_MANIFEST_SHA256" \
    --arg expected_effective_manifest_sha256 "$EXPECTED_EFFECTIVE_MANIFEST_SHA256" \
    --arg log "$LOG_PATH" \
    --argjson pid "$$" \
    --argjson boundary_attempt "$BOUNDARY_ATTEMPT" \
    '{
      job_id: $job_id,
      kind: "serialized_manifest_normalized_rollover",
      status: $status,
      phase: $phase,
      message: $message,
      pid: $pid,
      updated_at: $updated_at,
      old_controller_id: $old_controller_id,
      old_transfer_id: $old_transfer_id,
      boundary_attempt: $boundary_attempt,
      new_controller_id: $new_controller_id,
      local_rsync_binary: $local_rsync_binary,
      expected_old_local_rsync_binary: $expected_old_local_rsync_binary,
      transfer_script: $transfer_script,
      expected_source_manifest_sha256: $expected_source_manifest_sha256,
      expected_effective_manifest_sha256: $expected_effective_manifest_sha256,
      log: $log,
      candidate_audio_hours: 0.0,
      counted_hours: 0.0,
      final_accepted_hours: 0.0
    }' >"$STATE_PATH.tmp"
  mv "$STATE_PATH.tmp" "$STATE_PATH"
}

cleanup() {
  cleanup_exit_code=$?
  trap - EXIT
  if [ "$cleanup_exit_code" -ne 0 ] && [ "$FINALIZED" -eq 0 ]; then
    set +e
    write_state "$CURRENT_PHASE" "failed" \
      "Rollover exited before completion; inspect the pinned log and process state."
  fi
  rmdir "$LOCK_DIR" 2>/dev/null || true
  exit "$cleanup_exit_code"
}
trap cleanup EXIT

on_signal() {
  signal_name=$1
  exit_code=$2
  trap - HUP INT TERM
  write_state "interrupted" "interrupted" "Observer received $signal_name."
  FINALIZED=1
  exit "$exit_code"
}
trap 'on_signal HUP 129' HUP
trap 'on_signal INT 130' INT
trap 'on_signal TERM 143' TERM

job_path() {
  printf '%s/jobs/%s.json\n' "$ROOT" "$1"
}

require_live_pid() {
  required_pid=$1
  required_label=$2
  if ! {
    [ "$required_pid" -gt 0 ] 2>/dev/null && kill -0 "$required_pid" 2>/dev/null
  }; then
    echo "$required_label PID is not live: $required_pid" >&2
    exit 2
  fi
}

wait_for_pid_exit() {
  wait_pid=$1
  wait_label=$2
  wait_remaining=$STOP_WAIT_SEC
  while kill -0 "$wait_pid" 2>/dev/null; do
    [ "$wait_remaining" -gt 0 ] || {
      echo "$wait_label PID did not exit after TERM: $wait_pid" >&2
      exit 2
    }
    sleep 1
    wait_remaining=$((wait_remaining - 1))
  done
}

wait_for_job() {
  wait_path=$1
  wait_expression=$2
  wait_label=$3
  wait_remaining=$STOP_WAIT_SEC
  while :; do
    if [ -r "$wait_path" ] && jq -e "$wait_expression" "$wait_path" >/dev/null 2>&1; then
      return 0
    fi
    [ "$wait_remaining" -gt 0 ] || {
      echo "$wait_label did not reach the required state: $wait_path" >&2
      exit 2
    }
    sleep 1
    wait_remaining=$((wait_remaining - 1))
  done
}

terminate_process_tree() {
  terminate_parent_pid=$1
  terminate_child_pids=$(pgrep -P "$terminate_parent_pid" 2>/dev/null || true)
  for terminate_child_pid in $terminate_child_pids; do
    terminate_grandchild_pids=$(pgrep -P "$terminate_child_pid" 2>/dev/null || true)
    for terminate_grandchild_pid in $terminate_grandchild_pids; do
      kill -TERM "$terminate_grandchild_pid" 2>/dev/null || true
    done
    kill -TERM "$terminate_child_pid" 2>/dev/null || true
  done
  kill -TERM "$terminate_parent_pid" 2>/dev/null || true
}

OLD_CONTROLLER_PATH=$(job_path "$OLD_CONTROLLER_ID")
OLD_TRANSFER_PATH=$(job_path "$OLD_TRANSFER_ID")
jq -e --arg controller_id "$OLD_CONTROLLER_ID" '
  .controller_id == $controller_id and
  .status == "waiting" and
  .phase == "v2"
' "$OLD_CONTROLLER_PATH" >/dev/null
jq -e \
  --arg expected_old_local_rsync_binary "$EXPECTED_OLD_LOCAL_RSYNC_BIN" \
  --arg expected_source_manifest_sha256 "$EXPECTED_SOURCE_MANIFEST_SHA256" '
  .status == "running" and
  .rsync_binary == $expected_old_local_rsync_binary and
  .remote_rsync_binary == "/opt/homebrew/bin/rsync" and
  .transfer_manifest_sha256 == $expected_source_manifest_sha256 and
  (.attempt_in_progress | type) == "number" and
  (.active_rsync_pid | type) == "number"
' "$OLD_TRANSFER_PATH" >/dev/null
OLD_CONTROLLER_PID=$(jq -r '.pid' "$OLD_CONTROLLER_PATH")
OLD_TRANSFER_PID=$(jq -r '.pid' "$OLD_TRANSFER_PATH")
BOUNDARY_ATTEMPT=$(jq -r '.attempt_in_progress' "$OLD_TRANSFER_PATH")
require_live_pid "$OLD_CONTROLLER_PID" old_controller
require_live_pid "$OLD_TRANSFER_PID" old_transfer

OLD_DEPENDENT_PIDS=""
OLD_DEPENDENT_PATHS=""
for job_id in $OLD_DEPENDENT_IDS; do
  path=$(job_path "$job_id")
  jq -e '
    .status == "waiting" and
    .active_child_pid == null and
    (.pid | type) == "number" and
    (.sleep_guard.pid | type) == "number"
  ' "$path" >/dev/null
  runner_pid=$(jq -r '.pid' "$path")
  guard_pid=$(jq -r '.sleep_guard.pid' "$path")
  require_live_pid "$runner_pid" "dependent_runner:$job_id"
  require_live_pid "$guard_pid" "dependent_guard:$job_id"
  OLD_DEPENDENT_PIDS="$OLD_DEPENDENT_PIDS $runner_pid"
  OLD_DEPENDENT_PATHS="$OLD_DEPENDENT_PATHS $path"
done

: >"$LOG_PATH"
if [ "$VALIDATE_ONLY" -eq 1 ]; then
  write_state "validated_only" "complete" \
    "All receiver rollover preconditions passed; no process was changed."
  FINALIZED=1
  printf '%s\n' "$STATE_PATH"
  exit 0
fi

exec >>"$LOG_PATH" 2>&1
write_state "waiting_attempt_boundary" "waiting" \
  "Waiting for the active rsync attempt to exit naturally."
printf '[%s] waiting for natural boundary after attempt %s\n' \
  "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$BOUNDARY_ATTEMPT"

WAITED_SEC=0
while :; do
  transfer_status=$(jq -r '.status // ""' "$OLD_TRANSFER_PATH")
  if [ "$transfer_status" = "complete" ] &&
    jq -e '.exit_code == 0 and .verification_differences == 0' \
      "$OLD_TRANSFER_PATH" >/dev/null 2>&1
  then
    write_state "not_needed" "complete" \
      "The old transfer completed and verified before receiver rollover."
    FINALIZED=1
    exit 0
  fi

  attempts_completed=$(jq -r '.attempts_completed // 0' "$OLD_TRANSFER_PATH")
  attempt_in_progress=$(jq -r '.attempt_in_progress // 0' "$OLD_TRANSFER_PATH")
  active_rsync_pid=$(jq -r '.active_rsync_pid // 0' "$OLD_TRANSFER_PATH")
  if [ "$attempts_completed" -ge "$BOUNDARY_ATTEMPT" ] &&
    [ "$attempt_in_progress" -eq 0 ] &&
    [ "$active_rsync_pid" -eq 0 ]
  then
    break
  fi
  if [ "$attempt_in_progress" -gt "$BOUNDARY_ATTEMPT" ]; then
    write_state "missed_attempt_boundary" "failed" \
      "The old worker started another attempt before serialized rollover."
    FINALIZED=1
    exit 3
  fi
  [ "$WAITED_SEC" -lt "$MAX_WAIT_SEC" ] || {
    write_state "wait_timeout" "failed" \
      "The active attempt did not reach a natural boundary within the ceiling."
    FINALIZED=1
    exit 4
  }
  sleep "$BOUNDARY_POLL_SEC"
  WAITED_SEC=$((WAITED_SEC + BOUNDARY_POLL_SEC))
  if [ $((WAITED_SEC % 30)) -eq 0 ]; then
    write_state "waiting_attempt_boundary" "waiting" \
      "Waiting for the active rsync attempt to exit naturally."
  fi
done

# The serialized replacement section is bounded by explicit command and wait
# ceilings. Defer external signals here so a partial rollover cannot strand the
# transfer after the old controller has stopped.
trap '' HUP INT TERM
write_state "stopping_old_chain" "running" \
  "Natural attempt boundary observed; stopping the old guarded chain."
printf '[%s] natural attempt boundary observed\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"

for pid in $OLD_DEPENDENT_PIDS; do
  terminate_process_tree "$pid"
done
for pid in $OLD_DEPENDENT_PIDS; do
  wait_for_pid_exit "$pid" old_dependent
done

kill -TERM "$OLD_CONTROLLER_PID"
wait_for_pid_exit "$OLD_CONTROLLER_PID" old_controller
wait_for_pid_exit "$OLD_TRANSFER_PID" old_transfer
wait_for_job "$OLD_CONTROLLER_PATH" '.status == "interrupted"' old_controller_terminal
wait_for_job "$OLD_TRANSFER_PATH" '.status == "interrupted"' old_transfer_terminal
for path in $OLD_DEPENDENT_PATHS; do
  wait_for_job "$path" '.status == "interrupted"' old_dependent_terminal
done

for lock in \
  .k2_to_omac_controller.lock \
  .omac_post_transfer_audits.lock \
  .omac_queryable_reproduction_audit.lock \
  .omac_indicvoices_ast_pilot.lock \
  .omac_indicvoices_fingerprint_audit.lock \
  .omac_indicvoices_ast_full_quality.lock
do
  [ ! -d "$ROOT/jobs/$lock" ] || {
    echo "serialized rollover lock remained after stop: $lock" >&2
    exit 2
  }
done

write_state "receiver_probe" "running" \
  "Testing the pinned receiver against the k2 rsync 3.4.1 sender."
mkdir "$PROBE_DIR"
PROBE_DEST="$PROBE_DIR/$(basename "$PROBE_SOURCE_REL")"
SELECTED_LOCAL_RSYNC_BIN="$LOCAL_RSYNC_BIN"
RECEIVER_PROBE_STATUS="passed_same_version_receiver_probe"
RECEIVER_PROBE_VERIFIED=true
SOURCE_PROBE_SHA256=""
DESTINATION_PROBE_SHA256=""
set +e
"$LOCAL_RSYNC_BIN" \
  -a \
  --timeout=120 \
  --rsync-path="/usr/bin/nice -n 19 $REMOTE_RSYNC_BIN" \
  -e "ssh -i $SSH_KEY -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=15 -o ServerAliveInterval=30 -o ServerAliveCountMax=3" \
  "$SOURCE_HOST:$SOURCE_ROOT/$PROBE_SOURCE_REL" \
  "$PROBE_DEST"
PROBE_EXIT_CODE=$?
if [ "$PROBE_EXIT_CODE" -eq 0 ]; then
  SOURCE_PROBE_SHA256=$(
    /usr/bin/ssh \
      -i "$SSH_KEY" \
      -o IdentitiesOnly=yes \
      -o BatchMode=yes \
      -o StrictHostKeyChecking=yes \
      -o ConnectTimeout=15 \
      "$SOURCE_HOST" \
      "shasum -a 256 '$SOURCE_ROOT/$PROBE_SOURCE_REL'" |
      awk '{print $1}'
  )
  SOURCE_HASH_EXIT_CODE=$?
  DESTINATION_PROBE_SHA256=$(shasum -a 256 "$PROBE_DEST" | awk '{print $1}')
  DESTINATION_HASH_EXIT_CODE=$?
else
  SOURCE_HASH_EXIT_CODE=1
  DESTINATION_HASH_EXIT_CODE=1
fi
set -e
if [ "$PROBE_EXIT_CODE" -ne 0 ] ||
  [ "$SOURCE_HASH_EXIT_CODE" -ne 0 ] ||
  [ "$DESTINATION_HASH_EXIT_CODE" -ne 0 ] ||
  [ -z "$SOURCE_PROBE_SHA256" ] ||
  [ "$SOURCE_PROBE_SHA256" != "$DESTINATION_PROBE_SHA256" ]
then
  SELECTED_LOCAL_RSYNC_BIN=/usr/bin/rsync
  RECEIVER_PROBE_STATUS="failed_same_version_probe_fallback_openrsync"
  RECEIVER_PROBE_VERIFIED=false
  printf '[%s] same-version receiver probe failed; using serialized openrsync fallback\n' \
    "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
fi

write_state "launching_new_chain" "running" \
  "Receiver probe resolved; launching one replacement controller and guarded chain."
nohup env \
  NEPALI_TTS_ROOT="$ROOT" \
  CONTROLLER_ID="$NEW_CONTROLLER_ID" \
  TRANSFER_SCRIPT="$TRANSFER_SCRIPT" \
  TRANSFER_RSYNC_BIN="$SELECTED_LOCAL_RSYNC_BIN" \
  TRANSFER_REMOTE_RSYNC_BIN="$REMOTE_RSYNC_BIN" \
  V1_JOB_PATH="$V1_JOB_PATH" \
  V1_MANIFEST="$V1_MANIFEST" \
  V2_MANIFEST="$V2_MANIFEST" \
  TRANSFER_POLL_SEC=60 \
  TRANSFER_BW_LIMIT_KIB=5000 \
  TRANSFER_MAX_ATTEMPTS=64 \
  TRANSFER_MAX_RESUME_ROUNDS=16 \
  TRANSFER_MAX_RETRY_DELAY_SEC=120 \
  TRANSFER_RSYNC_TIMEOUT_SEC=1800 \
  "$CONTROLLER_SCRIPT" \
  >"$ROOT/logs/$NEW_CONTROLLER_ID.launch.log" 2>&1 &
NEW_CONTROLLER_PID=$!
NEW_CONTROLLER_PATH=$(job_path "$NEW_CONTROLLER_ID")
wait_for_job "$NEW_CONTROLLER_PATH" '
  .status == "waiting" and
  .phase == "v2" and
  .transfer_remote_rsync_binary == "/opt/homebrew/bin/rsync" and
  (.active_transfer_pid | type) == "number"
' new_controller
require_live_pid "$NEW_CONTROLLER_PID" new_controller
NEW_TRANSFER_PATH=$(jq -r '.current_job' "$NEW_CONTROLLER_PATH")
wait_remaining=$STOP_WAIT_SEC
while :; do
  if [ -r "$NEW_TRANSFER_PATH" ] &&
    jq -e \
      --arg local_rsync_binary "$SELECTED_LOCAL_RSYNC_BIN" \
      --arg source_manifest_sha256 "$EXPECTED_SOURCE_MANIFEST_SHA256" \
      --arg effective_manifest_sha256 "$EXPECTED_EFFECTIVE_MANIFEST_SHA256" \
      --argjson comment_lines_excluded "$EXPECTED_MANIFEST_COMMENT_LINES_EXCLUDED" \
      --argjson data_lines "$EXPECTED_MANIFEST_DATA_LINES" '
      .status == "running" and
      .rsync_binary == $local_rsync_binary and
      .remote_rsync_binary == "/opt/homebrew/bin/rsync" and
      .transfer_manifest_sha256 == $source_manifest_sha256 and
      .effective_transfer_manifest_sha256 == $effective_manifest_sha256 and
      .transfer_manifest_comment_lines_excluded == $comment_lines_excluded and
      .transfer_manifest_data_lines == $data_lines and
      (.effective_transfer_manifest | type) == "string" and
      .active_rsync_phase == "transfer" and
      (.active_rsync_pid | type) == "number"
    ' "$NEW_TRANSFER_PATH" >/dev/null 2>&1
  then
    break
  fi
  [ "$wait_remaining" -gt 0 ] || {
    echo "new transfer did not reach the required state: $NEW_TRANSFER_PATH" >&2
    exit 2
  }
  sleep 1
  wait_remaining=$((wait_remaining - 1))
done
NEW_TRANSFER_PID=$(jq -r '.pid' "$NEW_TRANSFER_PATH")
NEW_RSYNC_PID=$(jq -r '.active_rsync_pid' "$NEW_TRANSFER_PATH")
NEW_EFFECTIVE_MANIFEST=$(jq -r '.effective_transfer_manifest' "$NEW_TRANSFER_PATH")
NEW_EFFECTIVE_MANIFEST_SHA256=$(jq -r '.effective_transfer_manifest_sha256' "$NEW_TRANSFER_PATH")
require_live_pid "$NEW_TRANSFER_PID" new_transfer
require_live_pid "$NEW_RSYNC_PID" new_rsync

launch_guarded_job() {
  job_id=$1
  script=$2
  shift 2
  path=$(job_path "$job_id")
  nohup env NEPALI_TTS_ROOT="$ROOT" JOB_ID="$job_id" "$@" "$script" \
    >"$ROOT/logs/$job_id.launch.log" 2>&1 &
  pid=$!
  wait_for_job "$path" '
    .status == "waiting" and
    .active_child_pid == null and
    (.sleep_guard.pid | type) == "number"
  ' "guarded_job:$job_id"
  require_live_pid "$pid" "guarded_job:$job_id"
  guard_pid=$(jq -r '.sleep_guard.pid' "$path")
  require_live_pid "$guard_pid" "guarded_sleep_guard:$job_id"
}

launch_guarded_job "$POST_ID" "$CONTROL/run_omac_post_transfer_audits.sh" \
  TRANSFER_CONTROLLER="$NEW_CONTROLLER_PATH"
launch_guarded_job "$QUERY_ID" "$CONTROL/run_omac_queryable_reproduction_audit.sh" \
  UPSTREAM_JOB="$(job_path "$POST_ID")"
launch_guarded_job "$PILOT_ID" "$CONTROL/run_omac_indicvoices_ast_pilot.sh" \
  AST_UPSTREAM_JOB="$(job_path "$QUERY_ID")"
launch_guarded_job "$FINGERPRINT_ID" "$CONTROL/run_omac_indicvoices_fingerprint_audit.sh" \
  FINGERPRINT_UPSTREAM_JOB="$(job_path "$PILOT_ID")"
launch_guarded_job "$FULL_ID" "$CONTROL/run_omac_indicvoices_ast_full_quality.sh" \
  AST_FULL_UPSTREAM_JOB="$(job_path "$FINGERPRINT_ID")" \
  AST_PILOT_JOB="$(job_path "$PILOT_ID")" \
  BASIC_QUALITY_JOB="$(job_path "$POST_ID")"

CAPTURED_AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)
LAUNCHER_SHA256=$(shasum -a 256 "$LOCAL_RSYNC_BIN" | awk '{print $1}')
SELECTED_LOCAL_RSYNC_SHA256=$(shasum -a 256 "$SELECTED_LOCAL_RSYNC_BIN" | awk '{print $1}')
jq -n \
  --arg captured_at "$CAPTURED_AT" \
  --arg old_controller_id "$OLD_CONTROLLER_ID" \
  --arg old_transfer_id "$OLD_TRANSFER_ID" \
  --argjson boundary_attempt "$BOUNDARY_ATTEMPT" \
  --arg local_rsync_binary "$LOCAL_RSYNC_BIN" \
  --arg expected_old_local_rsync_binary "$EXPECTED_OLD_LOCAL_RSYNC_BIN" \
  --arg selected_local_rsync_binary "$SELECTED_LOCAL_RSYNC_BIN" \
  --arg selected_local_rsync_sha256 "$SELECTED_LOCAL_RSYNC_SHA256" \
  --arg launcher_sha256 "$LAUNCHER_SHA256" \
  --arg remote_rsync_binary "$REMOTE_RSYNC_BIN" \
  --arg transfer_script "$TRANSFER_SCRIPT" \
  --arg transfer_script_sha256 "$(shasum -a 256 "$TRANSFER_SCRIPT" | awk '{print $1}')" \
  --arg source_manifest_sha256 "$EXPECTED_SOURCE_MANIFEST_SHA256" \
  --arg effective_manifest "$NEW_EFFECTIVE_MANIFEST" \
  --arg effective_manifest_sha256 "$NEW_EFFECTIVE_MANIFEST_SHA256" \
  --arg receiver_probe_status "$RECEIVER_PROBE_STATUS" \
  --arg probe_source_relative_path "$PROBE_SOURCE_REL" \
  --arg probe_destination "$PROBE_DEST" \
  --arg probe_sha256 "$DESTINATION_PROBE_SHA256" \
  --arg controller_id "$NEW_CONTROLLER_ID" \
  --arg controller_path "$NEW_CONTROLLER_PATH" \
  --arg transfer_path "$NEW_TRANSFER_PATH" \
  --arg post_id "$POST_ID" \
  --arg query_id "$QUERY_ID" \
  --arg pilot_id "$PILOT_ID" \
  --arg fingerprint_id "$FINGERPRINT_ID" \
  --arg full_id "$FULL_ID" \
  --argjson controller_pid "$NEW_CONTROLLER_PID" \
  --argjson transfer_pid "$NEW_TRANSFER_PID" \
  --argjson rsync_pid "$NEW_RSYNC_PID" \
  --argjson comment_lines_excluded "$EXPECTED_MANIFEST_COMMENT_LINES_EXCLUDED" \
  --argjson data_lines "$EXPECTED_MANIFEST_DATA_LINES" \
  --argjson receiver_probe_verified "$RECEIVER_PROBE_VERIFIED" '
  {
    receipt_version: "omac_manifest_normalized_serialized_rollover_v1",
    status: (if $receiver_probe_verified
      then "launched_normalized_manifest_same_version_receiver_with_guarded_downstream_chain"
      else "launched_normalized_manifest_openrsync_fallback_with_guarded_downstream_chain"
    end),
    captured_at: $captured_at,
    old_controller_id: $old_controller_id,
    old_transfer_id: $old_transfer_id,
    natural_boundary_attempt: $boundary_attempt,
    local_rsync_binary: $local_rsync_binary,
    expected_old_local_rsync_binary: $expected_old_local_rsync_binary,
    selected_local_rsync_binary: $selected_local_rsync_binary,
    selected_local_rsync_sha256: $selected_local_rsync_sha256,
    local_rsync_launcher_sha256: $launcher_sha256,
    remote_rsync_binary: $remote_rsync_binary,
    transfer_script: $transfer_script,
    transfer_script_sha256: $transfer_script_sha256,
    manifest_normalization: {
      source_manifest_sha256: $source_manifest_sha256,
      effective_manifest: $effective_manifest,
      effective_manifest_sha256: $effective_manifest_sha256,
      comment_lines_excluded: $comment_lines_excluded,
      data_lines: $data_lines
    },
    receiver_probe: {
      status: $receiver_probe_status,
      source_relative_path: $probe_source_relative_path,
      destination: $probe_destination,
      source_and_destination_sha256: $probe_sha256,
      verified_equal: $receiver_probe_verified
    },
    controller_id: $controller_id,
    controller_path: $controller_path,
    controller_pid: $controller_pid,
    transfer_path: $transfer_path,
    transfer_pid: $transfer_pid,
    rsync_pid: $rsync_pid,
    dependent_job_ids: [$post_id, $query_id, $pilot_id, $fingerprint_id, $full_id],
    downstream_compute_started: false,
    candidate_audio_hours: 0.0,
    counted_hours: 0.0,
    final_accepted_hours: 0.0,
    counting_rule: "Serialized receiver recovery does not count corpus hours."
  }
' >"$RECEIPT.tmp"
mv "$RECEIPT.tmp" "$RECEIPT"

write_state "complete" "complete" \
  "Normalized-manifest receiver controller and guarded downstream chain are live."
FINALIZED=1
trap - EXIT HUP INT TERM
rmdir "$LOCK_DIR"
printf '%s\n' "$RECEIPT"
