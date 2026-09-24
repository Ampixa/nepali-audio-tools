#!/bin/sh
set -eu

ROOT=${NEPALI_TTS_ROOT:-"$HOME/nepali_tts_10000h"}
STAMP=${OBSERVATION_STAMP:-$(date -u +%Y%m%dT%H%M%SZ)}
JOB_ID=${OBSERVATION_JOB_ID:-"omac_manifest_normalized_continuity_$STAMP"}
ROLLOVER_ID=${ROLLOVER_ID:-omac_manifest_normalized_rollover_20260724T020820Z}
EXPECTED_CONTROLLER_ID=${EXPECTED_CONTROLLER_ID:-k2_to_omac_controller_manifest_normalized_20260724T020820Z}
EXPECTED_OLD_CONTROLLER_ID=${EXPECTED_OLD_CONTROLLER_ID:-k2_to_omac_controller_receiver_rsync3_20260724T003330Z}
EXPECTED_OLD_TRANSFER_ID=${EXPECTED_OLD_TRANSFER_ID:-k2_to_omac_v2_resume_r1_20260724T013932Z}
EXPECTED_DEPENDENT_IDS=${EXPECTED_DEPENDENT_IDS:-"omac_post_transfer_audits_manifest_normalized_20260724T020820Z omac_queryable_reproduction_audit_manifest_normalized_20260724T020820Z omac_indicvoices_ast_pilot_manifest_normalized_20260724T020820Z omac_indicvoices_fingerprint_audit_manifest_normalized_20260724T020820Z omac_indicvoices_ast_full_quality_manifest_normalized_20260724T020820Z"}
EXPECTED_SOURCE_MANIFEST_SHA256=${EXPECTED_SOURCE_MANIFEST_SHA256:-212b5d4218abc42fa52d944c0de51941c15a703df52d0d8debf3b357678c2a77}
EXPECTED_EFFECTIVE_MANIFEST_SHA256=${EXPECTED_EFFECTIVE_MANIFEST_SHA256:-6ef01adcc456d7dc27867986d94224560d23d31e97aca8d4242c4d327b4e03d1}
EXPECTED_MANIFEST_TOTAL_LINES=${EXPECTED_MANIFEST_TOTAL_LINES:-86}
EXPECTED_MANIFEST_COMMENT_LINES_EXCLUDED=${EXPECTED_MANIFEST_COMMENT_LINES_EXCLUDED:-5}
EXPECTED_MANIFEST_BLANK_LINES_EXCLUDED=${EXPECTED_MANIFEST_BLANK_LINES_EXCLUDED:-0}
EXPECTED_MANIFEST_DATA_LINES=${EXPECTED_MANIFEST_DATA_LINES:-81}
WAIT_POLL_SEC=${OBSERVATION_WAIT_POLL_SEC:-10}
MAX_WAIT_SEC=${OBSERVATION_MAX_WAIT_SEC:-43200}
OBSERVATION_GAP_SEC=${OBSERVATION_GAP_SEC:-120}
VALIDATE_ONLY=${OBSERVATION_VALIDATE_ONLY:-0}
HOST_ID=${OMAC_HOSTNAME:-$(hostname)}

STATE_PATH="$ROOT/jobs/$JOB_ID.json"
LOG_PATH="$ROOT/logs/$JOB_ID.log"
RECEIPT_PATH="$ROOT/checkpoints/$JOB_ID.json"
ROLLOVER_STATE="$ROOT/jobs/$ROLLOVER_ID.json"
ROLLOVER_RECEIPT="$ROOT/checkpoints/$ROLLOVER_ID.json"
LOCK_DIR="$ROOT/jobs/.$JOB_ID.lock"
SAMPLE_1="$ROOT/checkpoints/$JOB_ID.sample1.json"
SAMPLE_2="$ROOT/checkpoints/$JOB_ID.sample2.json"
CURRENT_PHASE=startup
FINALIZED=0

sha256() {
  shasum -a 256 "$1" | awk '{print $1}'
}

require_live_pid() {
  required_pid=$1
  required_label=$2
  if ! {
    [ "$required_pid" -gt 0 ] 2>/dev/null &&
      kill -0 "$required_pid" 2>/dev/null
  }; then
    echo "$required_label PID is not live: $required_pid" >&2
    return 1
  fi
}

case "$HOST_ID" in
  *omac*|*Omac*) ;;
  *) echo "manifest-normalized continuity observation is restricted to OMAC" >&2; exit 2 ;;
esac
case "$VALIDATE_ONLY" in
  0|1) ;;
  *) echo "OBSERVATION_VALIDATE_ONLY must be 0 or 1" >&2; exit 2 ;;
esac
for value in \
  "$EXPECTED_MANIFEST_TOTAL_LINES" \
  "$EXPECTED_MANIFEST_COMMENT_LINES_EXCLUDED" \
  "$EXPECTED_MANIFEST_BLANK_LINES_EXCLUDED" \
  "$EXPECTED_MANIFEST_DATA_LINES" \
  "$WAIT_POLL_SEC" "$MAX_WAIT_SEC" "$OBSERVATION_GAP_SEC"
do
  case "$value" in
    ''|*[!0-9]*) echo "observation counts and time limits must be non-negative integers" >&2; exit 2 ;;
  esac
done
[ "$WAIT_POLL_SEC" -gt 0 ] || {
  echo "OBSERVATION_WAIT_POLL_SEC must be positive" >&2
  exit 2
}
[ "$MAX_WAIT_SEC" -gt 0 ] || {
  echo "OBSERVATION_MAX_WAIT_SEC must be positive" >&2
  exit 2
}

# shellcheck disable=SC2086  # The validated space-delimited ID list becomes positional arguments.
set -- $EXPECTED_DEPENDENT_IDS
[ "$#" -eq 5 ] || {
  echo "exactly five dependent job IDs are required" >&2
  exit 2
}
[ "$(printf '%s\n' "$@" | sort -u | wc -l | tr -d ' ')" -eq 5 ] || {
  echo "dependent job IDs must be unique" >&2
  exit 2
}
EXPECTED_DEPENDENT_IDS_JSON=$(printf '%s\n' "$@" | jq -R . | jq -s .)

mkdir -p "$ROOT/jobs" "$ROOT/logs" "$ROOT/checkpoints"
if ! mkdir "$LOCK_DIR" 2>/dev/null; then
  echo "continuity observer lock already exists: $LOCK_DIR" >&2
  exit 2
fi

write_state() {
  phase=$1
  status=$2
  message=$3
  CURRENT_PHASE=$phase
  updated_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  jq -n \
    --arg job_id "$JOB_ID" \
    --arg status "$status" \
    --arg phase "$phase" \
    --arg message "$message" \
    --arg updated_at "$updated_at" \
    --arg rollover_id "$ROLLOVER_ID" \
    --arg expected_controller_id "$EXPECTED_CONTROLLER_ID" \
    --arg log "$LOG_PATH" \
    --argjson pid "$$" \
    '{
      job_id: $job_id,
      kind: "manifest_normalized_post_rollover_continuity_observer",
      status: $status,
      phase: $phase,
      message: $message,
      pid: $pid,
      updated_at: $updated_at,
      rollover_id: $rollover_id,
      expected_controller_id: $expected_controller_id,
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
    write_state "$CURRENT_PHASE" failed \
      "Continuity observer exited before producing a verified receipt."
  fi
  rmdir "$LOCK_DIR" 2>/dev/null || true
  exit "$cleanup_exit_code"
}
trap cleanup EXIT

on_signal() {
  signal_name=$1
  exit_code=$2
  trap - HUP INT TERM
  write_state interrupted interrupted "Continuity observer received $signal_name."
  FINALIZED=1
  exit "$exit_code"
}
trap 'on_signal HUP 129' HUP
trap 'on_signal INT 130' INT
trap 'on_signal TERM 143' TERM

if [ "$VALIDATE_ONLY" -eq 1 ]; then
  write_state validated_only complete \
    "Continuity observer configuration passed without waiting or changing the transfer chain."
  FINALIZED=1
  trap - EXIT HUP INT TERM
  rmdir "$LOCK_DIR"
  printf '%s\n' "$STATE_PATH"
  exit 0
fi

: >"$LOG_PATH"
exec >>"$LOG_PATH" 2>&1
write_state waiting_rollover waiting \
  "Waiting for the serialized manifest-normalized rollover receipt."

WAITED_SEC=0
while [ ! -r "$ROLLOVER_RECEIPT" ]; do
  if [ -r "$ROLLOVER_STATE" ]; then
    rollover_status=$(jq -r '.status // ""' "$ROLLOVER_STATE")
    rollover_phase=$(jq -r '.phase // ""' "$ROLLOVER_STATE")
    case "$rollover_status" in
      failed|interrupted)
        echo "rollover entered terminal non-success state: $rollover_status/$rollover_phase" >&2
        exit 3
        ;;
    esac
    if [ "$rollover_status" = complete ] && [ "$rollover_phase" = not_needed ]; then
      write_state not_needed complete \
        "The predecessor transfer verified complete before normalized rollover."
      FINALIZED=1
      trap - EXIT HUP INT TERM
      rmdir "$LOCK_DIR"
      exit 0
    fi
  fi
  [ "$WAITED_SEC" -lt "$MAX_WAIT_SEC" ] || {
    echo "rollover receipt did not appear within the observation ceiling" >&2
    exit 4
  }
  sleep "$WAIT_POLL_SEC"
  WAITED_SEC=$((WAITED_SEC + WAIT_POLL_SEC))
  if [ $((WAITED_SEC % 30)) -eq 0 ]; then
    write_state waiting_rollover waiting \
      "Waiting for the serialized manifest-normalized rollover receipt."
  fi
done

validate_and_capture() {
  sample_path=$1

  jq -e \
    --arg old_controller_id "$EXPECTED_OLD_CONTROLLER_ID" \
    --arg old_transfer_id "$EXPECTED_OLD_TRANSFER_ID" \
    --arg controller_id "$EXPECTED_CONTROLLER_ID" \
    --arg source_manifest_sha256 "$EXPECTED_SOURCE_MANIFEST_SHA256" \
    --arg effective_manifest_sha256 "$EXPECTED_EFFECTIVE_MANIFEST_SHA256" \
    --argjson comment_lines "$EXPECTED_MANIFEST_COMMENT_LINES_EXCLUDED" \
    --argjson data_lines "$EXPECTED_MANIFEST_DATA_LINES" \
    --argjson dependent_ids "$EXPECTED_DEPENDENT_IDS_JSON" '
      (.status == "launched_normalized_manifest_same_version_receiver_with_guarded_downstream_chain" or
       .status == "launched_normalized_manifest_openrsync_fallback_with_guarded_downstream_chain") and
      .old_controller_id == $old_controller_id and
      .old_transfer_id == $old_transfer_id and
      .controller_id == $controller_id and
      .manifest_normalization.source_manifest_sha256 == $source_manifest_sha256 and
      .manifest_normalization.effective_manifest_sha256 == $effective_manifest_sha256 and
      .manifest_normalization.comment_lines_excluded == $comment_lines and
      .manifest_normalization.data_lines == $data_lines and
      .dependent_job_ids == $dependent_ids and
      .downstream_compute_started == false and
      .final_accepted_hours == 0
    ' "$ROLLOVER_RECEIPT" >/dev/null

  controller_path=$(jq -r '.controller_path' "$ROLLOVER_RECEIPT")
  transfer_path=$(jq -r '.transfer_path' "$ROLLOVER_RECEIPT")
  selected_rsync=$(jq -r '.selected_local_rsync_binary' "$ROLLOVER_RECEIPT")
  case "$controller_path:$transfer_path" in
    "$ROOT/jobs/"*.json:"$ROOT/jobs/"*.json) ;;
    *) echo "rollover receipt job paths are outside the OMAC job root" >&2; return 1 ;;
  esac

  jq -e \
    --arg controller_id "$EXPECTED_CONTROLLER_ID" \
    --arg transfer_path "$transfer_path" '
      .controller_id == $controller_id and
      .status == "waiting" and
      .phase == "v2" and
      .current_job == $transfer_path and
      (.pid | type) == "number" and
      (.active_transfer_pid | type) == "number"
    ' "$controller_path" >/dev/null
  jq -e \
    --arg source_manifest_sha256 "$EXPECTED_SOURCE_MANIFEST_SHA256" \
    --arg effective_manifest_sha256 "$EXPECTED_EFFECTIVE_MANIFEST_SHA256" \
    --arg selected_rsync "$selected_rsync" \
    --argjson total_lines "$EXPECTED_MANIFEST_TOTAL_LINES" \
    --argjson comment_lines "$EXPECTED_MANIFEST_COMMENT_LINES_EXCLUDED" \
    --argjson blank_lines "$EXPECTED_MANIFEST_BLANK_LINES_EXCLUDED" \
    --argjson data_lines "$EXPECTED_MANIFEST_DATA_LINES" '
      .status == "running" and
      .rsync_binary == $selected_rsync and
      .remote_rsync_binary == "/opt/homebrew/bin/rsync" and
      .transfer_manifest_sha256 == $source_manifest_sha256 and
      .effective_transfer_manifest_sha256 == $effective_manifest_sha256 and
      .transfer_manifest_total_lines == $total_lines and
      .transfer_manifest_comment_lines_excluded == $comment_lines and
      .transfer_manifest_blank_lines_excluded == $blank_lines and
      .transfer_manifest_data_lines == $data_lines and
      .active_rsync_phase == "transfer" and
      (.pid | type) == "number" and
      (.active_rsync_pid | type) == "number"
    ' "$transfer_path" >/dev/null

  controller_pid=$(jq -r '.pid' "$controller_path")
  transfer_pid=$(jq -r '.pid' "$transfer_path")
  active_rsync_pid=$(jq -r '.active_rsync_pid' "$transfer_path")
  effective_manifest=$(jq -r '.effective_transfer_manifest' "$transfer_path")
  require_live_pid "$controller_pid" controller
  require_live_pid "$transfer_pid" transfer
  require_live_pid "$active_rsync_pid" active_rsync
  ps -p "$active_rsync_pid" -o command= |
    grep -F -- "--files-from=$effective_manifest" >/dev/null || {
      echo "active rsync command does not use the effective manifest" >&2
      return 1
    }

  old_controller_path="$ROOT/jobs/$EXPECTED_OLD_CONTROLLER_ID.json"
  old_transfer_path="$ROOT/jobs/$EXPECTED_OLD_TRANSFER_ID.json"
  jq -e '.status == "interrupted"' "$old_controller_path" >/dev/null
  jq -e '.status == "interrupted" and .terminal_state_source == "worker_signal_trap"' \
    "$old_transfer_path" >/dev/null
  old_controller_pid=$(jq -r '.pid' "$old_controller_path")
  old_transfer_pid=$(jq -r '.pid' "$old_transfer_path")
  if kill -0 "$old_controller_pid" 2>/dev/null || kill -0 "$old_transfer_pid" 2>/dev/null; then
    echo "predecessor controller or transfer PID is still live" >&2
    return 1
  fi

  dependent_records=$(
    for dependent_id in $EXPECTED_DEPENDENT_IDS; do
      dependent_path="$ROOT/jobs/$dependent_id.json"
      jq -e '
        .status == "waiting" and
        .active_child_pid == null and
        (.pid | type) == "number" and
        (.sleep_guard.pid | type) == "number"
      ' "$dependent_path" >/dev/null
      dependent_pid=$(jq -r '.pid' "$dependent_path")
      guard_pid=$(jq -r '.sleep_guard.pid' "$dependent_path")
      require_live_pid "$dependent_pid" "dependent:$dependent_id"
      require_live_pid "$guard_pid" "sleep_guard:$dependent_id"
      jq -n \
        --arg job_id "$dependent_id" \
        --argjson pid "$dependent_pid" \
        --argjson guard_pid "$guard_pid" \
        '{job_id: $job_id, pid: $pid, sleep_guard_pid: $guard_pid}'
    done | jq -s .
  )

  controller_process_count=$(
    ps -axo ppid=,command= |
      awk -v script="$ROOT/control/audio_cleaning/scripts/continue_k2_to_omac_transfers_rsync3_v1.sh" '
        $1 == 1 && index($0, script) {count += 1}
        END {print count + 0}
      '
  )
  transfer_process_count=$(
    pgrep -f '/transfer_k2_to_omac_rsync3_v[12][.]sh' 2>/dev/null |
      wc -l | tr -d ' '
  )
  [ "$controller_process_count" -eq 1 ] || {
    echo "expected one live transfer controller, found $controller_process_count" >&2
    return 1
  }
  [ "$transfer_process_count" -eq 1 ] || {
    echo "expected one live transfer worker, found $transfer_process_count" >&2
    return 1
  }

  captured_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  jq -n \
    --arg captured_at "$captured_at" \
    --arg controller_id "$EXPECTED_CONTROLLER_ID" \
    --arg controller_path "$controller_path" \
    --arg transfer_path "$transfer_path" \
    --arg effective_manifest "$effective_manifest" \
    --arg effective_manifest_sha256 "$EXPECTED_EFFECTIVE_MANIFEST_SHA256" \
    --argjson controller_pid "$controller_pid" \
    --argjson transfer_pid "$transfer_pid" \
    --argjson active_rsync_pid "$active_rsync_pid" \
    --argjson attempt_in_progress "$(jq -r '.attempt_in_progress' "$transfer_path")" \
    --argjson attempts_completed "$(jq -r '.attempts_completed' "$transfer_path")" \
    --argjson controller_process_count "$controller_process_count" \
    --argjson transfer_process_count "$transfer_process_count" \
    --argjson dependent_records "$dependent_records" '
      {
        captured_at: $captured_at,
        controller_id: $controller_id,
        controller_path: $controller_path,
        controller_pid: $controller_pid,
        transfer_path: $transfer_path,
        transfer_pid: $transfer_pid,
        active_rsync_pid: $active_rsync_pid,
        attempt_in_progress: $attempt_in_progress,
        attempts_completed: $attempts_completed,
        effective_manifest: $effective_manifest,
        effective_manifest_sha256: $effective_manifest_sha256,
        live_controller_process_count: $controller_process_count,
        live_transfer_worker_process_count: $transfer_process_count,
        dependent_jobs: $dependent_records,
        downstream_compute_started: false,
        candidate_audio_hours: 0.0,
        counted_hours: 0.0,
        final_accepted_hours: 0.0
      }
    ' >"$sample_path.tmp"
  mv "$sample_path.tmp" "$sample_path"
}

write_state first_observation running \
  "Rollover receipt appeared; validating the normalized chain."
validate_and_capture "$SAMPLE_1"

write_state continuity_gap waiting \
  "First normalized-chain observation passed; waiting for continuity interval."
GAP_REMAINING=$OBSERVATION_GAP_SEC
while [ "$GAP_REMAINING" -gt 0 ]; do
  sleep_for=$WAIT_POLL_SEC
  [ "$sleep_for" -le "$GAP_REMAINING" ] || sleep_for=$GAP_REMAINING
  sleep "$sleep_for"
  GAP_REMAINING=$((GAP_REMAINING - sleep_for))
  write_state continuity_gap waiting \
    "First normalized-chain observation passed; waiting for continuity interval."
done

write_state second_observation running \
  "Validating serialized normalized-chain continuity."
validate_and_capture "$SAMPLE_2"

SAMPLE_1_CONTROLLER_PID=$(jq -r '.controller_pid' "$SAMPLE_1")
SAMPLE_2_CONTROLLER_PID=$(jq -r '.controller_pid' "$SAMPLE_2")
SAMPLE_1_TRANSFER_PID=$(jq -r '.transfer_pid' "$SAMPLE_1")
SAMPLE_2_TRANSFER_PID=$(jq -r '.transfer_pid' "$SAMPLE_2")
SAMPLE_1_RSYNC_PID=$(jq -r '.active_rsync_pid' "$SAMPLE_1")
SAMPLE_2_RSYNC_PID=$(jq -r '.active_rsync_pid' "$SAMPLE_2")
[ "$SAMPLE_1_CONTROLLER_PID" -eq "$SAMPLE_2_CONTROLLER_PID" ] || {
  echo "controller PID changed across the continuity interval" >&2
  exit 5
}
[ "$SAMPLE_1_TRANSFER_PID" -eq "$SAMPLE_2_TRANSFER_PID" ] || {
  echo "transfer worker PID changed across the continuity interval" >&2
  exit 5
}

CAPTURED_AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)
jq -n \
  --arg captured_at "$CAPTURED_AT" \
  --arg observer_job_id "$JOB_ID" \
  --arg rollover_id "$ROLLOVER_ID" \
  --arg rollover_receipt "$ROLLOVER_RECEIPT" \
  --arg rollover_receipt_sha256 "$(sha256 "$ROLLOVER_RECEIPT")" \
  --arg sample_1 "$SAMPLE_1" \
  --arg sample_1_sha256 "$(sha256 "$SAMPLE_1")" \
  --arg sample_2 "$SAMPLE_2" \
  --arg sample_2_sha256 "$(sha256 "$SAMPLE_2")" \
  --arg controller_id "$EXPECTED_CONTROLLER_ID" \
  --arg source_manifest_sha256 "$EXPECTED_SOURCE_MANIFEST_SHA256" \
  --arg effective_manifest_sha256 "$EXPECTED_EFFECTIVE_MANIFEST_SHA256" \
  --argjson observation_gap_sec "$OBSERVATION_GAP_SEC" \
  --argjson controller_pid "$SAMPLE_2_CONTROLLER_PID" \
  --argjson transfer_pid "$SAMPLE_2_TRANSFER_PID" \
  --argjson first_rsync_pid "$SAMPLE_1_RSYNC_PID" \
  --argjson second_rsync_pid "$SAMPLE_2_RSYNC_PID" \
  --argjson total_lines "$EXPECTED_MANIFEST_TOTAL_LINES" \
  --argjson comment_lines "$EXPECTED_MANIFEST_COMMENT_LINES_EXCLUDED" \
  --argjson blank_lines "$EXPECTED_MANIFEST_BLANK_LINES_EXCLUDED" \
  --argjson data_lines "$EXPECTED_MANIFEST_DATA_LINES" '
    {
      receipt_version: "omac_manifest_normalized_continuity_v1",
      status: "verified_serialized_manifest_normalized_chain_continuity",
      captured_at: $captured_at,
      observer_job_id: $observer_job_id,
      rollover_id: $rollover_id,
      rollover_receipt: {
        path: $rollover_receipt,
        sha256: $rollover_receipt_sha256
      },
      observations: [
        {path: $sample_1, sha256: $sample_1_sha256},
        {path: $sample_2, sha256: $sample_2_sha256}
      ],
      observation_gap_sec: $observation_gap_sec,
      controller_id: $controller_id,
      controller_pid: $controller_pid,
      transfer_pid: $transfer_pid,
      direct_rsync_pid_continuous: ($first_rsync_pid == $second_rsync_pid),
      manifest_normalization: {
        source_manifest_sha256: $source_manifest_sha256,
        effective_manifest_sha256: $effective_manifest_sha256,
        total_lines: $total_lines,
        comment_lines_excluded: $comment_lines,
        blank_lines_excluded: $blank_lines,
        data_lines: $data_lines,
        missing_data_paths_remain_fatal: true
      },
      exactly_one_controller_and_transfer_worker: true,
      guarded_dependent_count: 5,
      downstream_compute_started: false,
      parallel_transfer_observed: false,
      candidate_audio_hours: 0.0,
      counted_hours: 0.0,
      final_accepted_hours: 0.0,
      counting_rule: "Post-rollover process continuity and manifest normalization prove transport integrity only and count no corpus hours."
    }
  ' >"$RECEIPT_PATH.tmp"
mv "$RECEIPT_PATH.tmp" "$RECEIPT_PATH"

write_state complete complete \
  "Two observations verified the serialized manifest-normalized chain."
FINALIZED=1
trap - EXIT HUP INT TERM
rmdir "$LOCK_DIR"
printf '%s\n' "$RECEIPT_PATH"
