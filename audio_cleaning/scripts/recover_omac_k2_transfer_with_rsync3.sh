#!/bin/sh
set -eu

ROOT=${NEPALI_TTS_ROOT:-"$HOME/nepali_tts_10000h"}
CONTROL=${OMAC_CONTROL_ROOT:-"$ROOT/control/audio_cleaning/scripts"}
STAMP=${RECOVERY_STAMP:-$(date -u +%Y%m%dT%H%M%SZ)}
OLD_CONTROLLER_ID=${OLD_CONTROLLER_ID:-k2_to_omac_controller_resume_20260722T190919Z}
OLD_TRANSFER_ID=${OLD_TRANSFER_ID:-k2_to_omac_v2_resume_r1_20260722T190919Z}
OLD_DEPENDENT_IDS=${OLD_DEPENDENT_IDS:-"omac_post_transfer_audits_resume_20260722T193226Z omac_queryable_reproduction_audit_resume_20260722T193226Z omac_indicvoices_ast_pilot_resume_20260722T193226Z omac_indicvoices_fingerprint_audit_resume_20260722T193226Z omac_indicvoices_ast_full_quality_resume_20260722T193226Z"}
CONTROLLER_SCRIPT=${CONTROLLER_SCRIPT:-"$CONTROL/continue_k2_to_omac_transfers_rsync3_v1.sh"}
TRANSFER_SCRIPT=${TRANSFER_SCRIPT:-"$CONTROL/transfer_k2_to_omac_rsync3_v1.sh"}
REMOTE_RSYNC_BIN=${TRANSFER_REMOTE_RSYNC_BIN:-/opt/homebrew/bin/rsync}
SOURCE_HOST=${K2_SOURCE_HOST:-k2@192.168.10.30}
SSH_KEY=${K2_SSH_KEY:-"$HOME/.ssh/id_ed25519_k2_transfer"}
V1_JOB_PATH=${V1_JOB_PATH:-"$ROOT/jobs/k2_to_omac_v1_resume_20260716T211657Z.json"}
V1_MANIFEST=${V1_MANIFEST:-"$ROOT/manifests/omac_k2_transfer_v1.txt"}
V2_MANIFEST=${V2_MANIFEST:-"$ROOT/manifests/omac_k2_transfer_v2.txt"}
WAIT_SEC=${RECOVERY_WAIT_SEC:-60}

CONTROLLER_ID="k2_to_omac_controller_rsync3_recovery_$STAMP"
POST_ID="omac_post_transfer_audits_rsync3_recovery_$STAMP"
QUERY_ID="omac_queryable_reproduction_audit_rsync3_recovery_$STAMP"
PILOT_ID="omac_indicvoices_ast_pilot_rsync3_recovery_$STAMP"
FINGERPRINT_ID="omac_indicvoices_fingerprint_audit_rsync3_recovery_$STAMP"
FULL_ID="omac_indicvoices_ast_full_quality_rsync3_recovery_$STAMP"
RECEIPT="$ROOT/checkpoints/omac_rsync3_recovery_$STAMP.json"

case "$(hostname)" in
  *omac*|*Omac*) ;;
  *) echo "recovery is restricted to the OMAC worker" >&2; exit 2 ;;
esac

for required in \
  "$CONTROLLER_SCRIPT" "$TRANSFER_SCRIPT" \
  "$V1_JOB_PATH" "$V1_MANIFEST" "$V2_MANIFEST" "$SSH_KEY"
do
  [ -r "$required" ] || {
    echo "required recovery input is not readable: $required" >&2
    exit 2
  }
done

case "$REMOTE_RSYNC_BIN" in
  /*) ;;
  *) echo "source rsync executable must be an absolute path" >&2; exit 2 ;;
esac
case "$REMOTE_RSYNC_BIN" in
  *[!A-Za-z0-9_./+-]*) echo "source rsync executable contains unsafe characters" >&2; exit 2 ;;
esac
/usr/bin/ssh \
  -i "$SSH_KEY" \
  -o IdentitiesOnly=yes \
  -o BatchMode=yes \
  -o StrictHostKeyChecking=yes \
  -o ConnectTimeout=15 \
  "$SOURCE_HOST" \
  "test -x '$REMOTE_RSYNC_BIN'" || {
    echo "source rsync executable is not available on k2: $REMOTE_RSYNC_BIN" >&2
    exit 2
  }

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
  wait_remaining=$WAIT_SEC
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
  wait_remaining=$WAIT_SEC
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
  tree_pid=$1
  tree_children=$(pgrep -P "$tree_pid" 2>/dev/null || true)
  for tree_child in $tree_children; do
    kill -TERM "$tree_child" 2>/dev/null || true
  done
  kill -TERM "$tree_pid" 2>/dev/null || true
}

reconcile_dead_waiting_job() {
  reconcile_path=$1
  reconcile_label=$2
  reconcile_pid=$(jq -r '.pid // 0' "$reconcile_path")
  if [ "$reconcile_pid" -gt 0 ] 2>/dev/null && kill -0 "$reconcile_pid" 2>/dev/null; then
    echo "cannot reconcile a live job: $reconcile_label PID $reconcile_pid" >&2
    exit 2
  fi
  if [ "$(jq -r '.status // ""' "$reconcile_path")" = "waiting" ]; then
    reconciled_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)
    jq \
      --arg reconciled_at "$reconciled_at" \
      --arg recovery_controller_id "$CONTROLLER_ID" '
      . + {
        status: "interrupted",
        phase: "interrupted",
        finished_at: $reconciled_at,
        terminal_state_source: "rsync3_recovery_dead_pid_reconciliation",
        recovery_reconciliation: {
          reconciled_at: $reconciled_at,
          recovery_controller_id: $recovery_controller_id,
          reason: "recorded_waiting_pid_is_not_live"
        },
        active_child_pid: null,
        active_child_phase: null
      }
    ' "$reconcile_path" >"$reconcile_path.recovery.tmp"
    mv "$reconcile_path.recovery.tmp" "$reconcile_path"
  fi
}

OLD_CONTROLLER_PATH=$(job_path "$OLD_CONTROLLER_ID")
OLD_TRANSFER_PATH=$(job_path "$OLD_TRANSFER_ID")
jq -e --arg controller_id "$OLD_CONTROLLER_ID" '
  .controller_id == $controller_id and (.status == "waiting" or .status == "interrupted")
' "$OLD_CONTROLLER_PATH" >/dev/null
jq -e '.status == "running" or .status == "interrupted"' "$OLD_TRANSFER_PATH" >/dev/null
OLD_CONTROLLER_PID=$(jq -r '.pid' "$OLD_CONTROLLER_PATH")
OLD_TRANSFER_PID=$(jq -r '.pid' "$OLD_TRANSFER_PATH")
if [ "$(jq -r '.status' "$OLD_CONTROLLER_PATH")" = "waiting" ]; then
  jq -e --arg transfer_path "$OLD_TRANSFER_PATH" '
    .phase == "v2" and
    .current_job == $transfer_path and
    (.active_transfer_pid | type) == "number"
  ' "$OLD_CONTROLLER_PATH" >/dev/null
  require_live_pid "$OLD_CONTROLLER_PID" old_controller
  require_live_pid "$OLD_TRANSFER_PID" old_transfer
else
  ! kill -0 "$OLD_CONTROLLER_PID" 2>/dev/null || {
    echo "terminal old controller PID is still live" >&2
    exit 2
  }
  ! kill -0 "$OLD_TRANSFER_PID" 2>/dev/null || {
    echo "terminal old transfer PID is still live" >&2
    exit 2
  }
fi

OLD_DEPENDENT_PIDS=""
OLD_DEPENDENT_PATHS=""
for job_id in $OLD_DEPENDENT_IDS; do
  path=$(job_path "$job_id")
  jq -e '(.status == "waiting" or .status == "interrupted" or .status == "failed") and
    (.pid | type) == "number"
  ' "$path" >/dev/null
  runner_pid=$(jq -r '.pid' "$path")
  guard_pid=$(jq -r '.sleep_guard.pid' "$path")
  if kill -0 "$runner_pid" 2>/dev/null; then
    jq -e '.status == "waiting" and .active_child_pid == null' "$path" >/dev/null
    if [ "$guard_pid" -gt 0 ] 2>/dev/null && kill -0 "$guard_pid" 2>/dev/null; then
      :
    fi
    OLD_DEPENDENT_PIDS="$OLD_DEPENDENT_PIDS $runner_pid"
  fi
  OLD_DEPENDENT_PATHS="$OLD_DEPENDENT_PATHS $path"
done

for pid in $OLD_DEPENDENT_PIDS; do
  terminate_process_tree "$pid"
done
for pid in $OLD_DEPENDENT_PIDS; do
  wait_for_pid_exit "$pid" old_dependent
done

if kill -0 "$OLD_CONTROLLER_PID" 2>/dev/null; then
  kill -TERM "$OLD_CONTROLLER_PID"
  wait_for_pid_exit "$OLD_CONTROLLER_PID" old_controller
  wait_for_pid_exit "$OLD_TRANSFER_PID" old_transfer
fi
wait_for_job "$OLD_CONTROLLER_PATH" '.status == "interrupted"' old_controller_terminal
wait_for_job "$OLD_TRANSFER_PATH" '.status == "interrupted"' old_transfer_terminal
for path in $OLD_DEPENDENT_PATHS; do
  reconcile_dead_waiting_job "$path" "$(basename "$path")"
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
    echo "recovery lock remained after serialized stop: $lock" >&2
    exit 2
  }
done

nohup env \
  NEPALI_TTS_ROOT="$ROOT" \
  CONTROLLER_ID="$CONTROLLER_ID" \
  TRANSFER_SCRIPT="$TRANSFER_SCRIPT" \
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
  >"$ROOT/logs/$CONTROLLER_ID.launch.log" 2>&1 &
NEW_CONTROLLER_PID=$!
NEW_CONTROLLER_PATH=$(job_path "$CONTROLLER_ID")
wait_for_job "$NEW_CONTROLLER_PATH" '
  .status == "waiting" and
  .phase == "v2" and
  .transfer_remote_rsync_binary == "/opt/homebrew/bin/rsync" and
  (.active_transfer_pid | type) == "number"
' new_controller
require_live_pid "$NEW_CONTROLLER_PID" new_controller
NEW_TRANSFER_PATH=$(jq -r '.current_job' "$NEW_CONTROLLER_PATH")
wait_for_job "$NEW_TRANSFER_PATH" '
  .status == "running" and
  .remote_rsync_binary == "/opt/homebrew/bin/rsync" and
  .active_rsync_phase == "transfer" and
  (.active_rsync_pid | type) == "number"
' new_transfer
NEW_TRANSFER_PID=$(jq -r '.pid' "$NEW_TRANSFER_PATH")
NEW_RSYNC_PID=$(jq -r '.active_rsync_pid' "$NEW_TRANSFER_PATH")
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
jq -n \
  --arg captured_at "$CAPTURED_AT" \
  --arg old_controller_id "$OLD_CONTROLLER_ID" \
  --arg old_transfer_id "$OLD_TRANSFER_ID" \
  --arg controller_id "$CONTROLLER_ID" \
  --arg controller_path "$NEW_CONTROLLER_PATH" \
  --arg transfer_path "$NEW_TRANSFER_PATH" \
  --arg remote_rsync_binary "$REMOTE_RSYNC_BIN" \
  --arg post_id "$POST_ID" \
  --arg query_id "$QUERY_ID" \
  --arg pilot_id "$PILOT_ID" \
  --arg fingerprint_id "$FINGERPRINT_ID" \
  --arg full_id "$FULL_ID" \
  --argjson controller_pid "$NEW_CONTROLLER_PID" \
  --argjson transfer_pid "$NEW_TRANSFER_PID" \
  --argjson rsync_pid "$NEW_RSYNC_PID" '
  {
    recovery_version: "omac_k2_rsync3_serialized_recovery_v1",
    status: "launched_single_rsync3_transfer_with_guarded_downstream_chain",
    captured_at: $captured_at,
    old_controller_id: $old_controller_id,
    old_transfer_id: $old_transfer_id,
    old_chain_terminal: true,
    controller_id: $controller_id,
    controller_path: $controller_path,
    controller_pid: $controller_pid,
    transfer_path: $transfer_path,
    transfer_pid: $transfer_pid,
    rsync_pid: $rsync_pid,
    remote_rsync_binary: $remote_rsync_binary,
    dependent_job_ids: [$post_id, $query_id, $pilot_id, $fingerprint_id, $full_id],
    downstream_compute_started: false,
    candidate_audio_hours: 0.0,
    counted_hours: 0.0,
    final_accepted_hours: 0.0,
    counting_rule: "Recovery orchestration does not count corpus hours."
  }
' >"$RECEIPT.tmp"
mv "$RECEIPT.tmp" "$RECEIPT"
printf '%s\n' "$RECEIPT"
