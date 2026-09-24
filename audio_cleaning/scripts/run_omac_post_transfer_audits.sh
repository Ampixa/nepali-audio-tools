#!/bin/sh
set -eu

ROOT=${NEPALI_TTS_ROOT:-"$HOME/nepali_tts_10000h"}
MIRROR=${K2_MIRROR_ROOT:-"$ROOT/k2_mirror/asr_work"}
TRANSFER_CONTROLLER=${TRANSFER_CONTROLLER:-"$ROOT/jobs/k2_to_omac_controller_20260715.json"}
QUALITY_SCRIPT=${QUALITY_SCRIPT:-"$ROOT/control/audio_cleaning/scripts/audit_audio_manifest_quality.py"}
SCOPE_SCRIPT=${SCOPE_SCRIPT:-"$ROOT/control/audio_cleaning/scripts/audit_k2_transfer_scope.py"}
PYTHON=${PYTHON:-"$ROOT/.venv/bin/python"}
NICE_BIN=${NICE_BIN:-/usr/bin/nice}
CAFFEINATE_BIN=${CAFFEINATE_BIN:-/usr/bin/caffeinate}
SLEEP_GUARD_SETTLE_SEC=${SLEEP_GUARD_SETTLE_SEC:-1}
SYSCTL_BIN=${SYSCTL_BIN:-sysctl}
MEMORY_PRESSURE_BIN=${MEMORY_PRESSURE_BIN:-memory_pressure}
K2_HOST=${K2_HOST:-"k2@192.168.10.30"}
K2_SOURCE_ROOT=${K2_SOURCE_ROOT:-/Volumes/T9/asr_work}
K2_IDENTITY=${K2_IDENTITY:-"$HOME/.ssh/id_ed25519_k2_transfer"}
POLL_SEC=${POST_TRANSFER_POLL_SEC:-300}
HEARTBEAT_SEC=${POST_TRANSFER_HEARTBEAT_SEC:-60}
MIN_FREE_KIB=${POST_TRANSFER_MIN_FREE_KIB:-524288000}
MIN_MEMORY_BYTES=${POST_TRANSFER_MIN_MEMORY_BYTES:-34359738368}
MIN_FREE_MEMORY_PERCENT=${POST_TRANSFER_MIN_FREE_MEMORY_PERCENT:-40}
MAX_OTHER_PYTHON_RSS_KIB=${POST_TRANSFER_MAX_OTHER_PYTHON_RSS_KIB:-16777216}
PILOT_LIMIT=${POST_TRANSFER_PILOT_LIMIT:-25}
FULL_CHECKPOINT_EVERY=${POST_TRANSFER_FULL_CHECKPOINT_EVERY:-100}
EXPECTED_ROWS=${POST_TRANSFER_EXPECTED_ROWS:-41905}
EXPECTED_HOURS=${POST_TRANSFER_EXPECTED_HOURS:-103.999369}
EXPECTED_QUALITY_SCRIPT_SHA256=${POST_TRANSFER_EXPECTED_QUALITY_SCRIPT_SHA256:-"7d6466d96fcfd17f450d5478fca9d62c3907e555c6739bad4c8a2832215e6b24"}
EXPECTED_SCOPE_SCRIPT_SHA256=${POST_TRANSFER_EXPECTED_SCOPE_SCRIPT_SHA256:-"45432df8395adfc19a6351ca894d92b2c6fe74ffaf297d82cddbc9c34778405d"}
EXPECTED_V1_MANIFEST_SHA256=${POST_TRANSFER_EXPECTED_V1_MANIFEST_SHA256:-"728d8656734ed1c5952328d740d786bc4da71babe1d083808722d55091eb7f84"}
EXPECTED_V2_MANIFEST_SHA256=${POST_TRANSFER_EXPECTED_V2_MANIFEST_SHA256:-"212b5d4218abc42fa52d944c0de51941c15a703df52d0d8debf3b357678c2a77"}
EXPECTED_INDIC_MANIFEST_SHA256=${POST_TRANSFER_EXPECTED_INDIC_MANIFEST_SHA256:-"f15fb79bd130391d6a8c5f57319623a357ffd5a5ad131cfbfac247ac5cffe56a"}
EXPECTED_V6_SEGMENTS_SHA256=${POST_TRANSFER_EXPECTED_V6_SEGMENTS_SHA256:-"e6898ee511c77066a840d4d0e48842d89c53083b8a908e1480792fa6757e434c"}
EXPECTED_V6_SPEAKERS_SHA256=${POST_TRANSFER_EXPECTED_V6_SPEAKERS_SHA256:-"9701e7e6cc2e2a465ace338cc58172ba59d1059b4b6ed1b3083078cf3d0a190f"}
EXPECTED_V5_SEGMENTS_SHA256=${POST_TRANSFER_EXPECTED_V5_SEGMENTS_SHA256:-"e49d5c1ffa8588bc6c7dce0251aa56137e552d4957dbb3c19cf9c62a2fa6baba"}
EXPECTED_V5_SPEAKERS_SHA256=${POST_TRANSFER_EXPECTED_V5_SPEAKERS_SHA256:-"a25ca1af515d33e5c857ea2d17beb408aff85511f0a7dbbacab8d88991086996"}
EXPECTED_V3_SEGMENTS_SHA256=${POST_TRANSFER_EXPECTED_V3_SEGMENTS_SHA256:-"41e688c0753ced4a64c4837ed6386c4d56ce9083f2de3597eb373a7c0b31208c"}
EXPECTED_V3_SPEAKERS_SHA256=${POST_TRANSFER_EXPECTED_V3_SPEAKERS_SHA256:-"db61175bc5b0274950563c28d3271fc469a29ed365aa92ba132237a632c572a9"}
JOB_ID=${JOB_ID:-"omac_post_transfer_audits_$(date -u +%Y%m%dT%H%M%SZ)"}
JOB_PATH="$ROOT/jobs/$JOB_ID.json"
LOG_PATH="$ROOT/logs/$JOB_ID.log"
LOCK_DIR="$ROOT/jobs/.omac_post_transfer_audits.lock"
HASH_LEDGER="$ROOT/checkpoints/$JOB_ID.hashes.tsv"
HOST_PREFLIGHT="$ROOT/checkpoints/$JOB_ID.host_preflight.txt"
SCOPE_SUMMARY="$ROOT/checkpoints/$JOB_ID.transfer_scope.json"
V1_MANIFEST="$ROOT/manifests/omac_k2_transfer_v1.txt"
V2_MANIFEST="$ROOT/manifests/omac_k2_transfer_v2.txt"
QUALITY_DIR="$ROOT/quality/indicvoices_strict_basic_signal_v1"
QUALITY_LEDGER="$QUALITY_DIR/ledger.jsonl"
QUALITY_SUMMARY="$QUALITY_DIR/summary.json"
V6_SEGMENTS="$MIRROR/queryable_datasets/unified_queryable_v6.parquet"
V6_SPEAKERS="$MIRROR/queryable_datasets/unified_speaker_index_v6.parquet"
V5_SEGMENTS="$MIRROR/queryable_datasets/unified_queryable_v5.parquet"
V5_SPEAKERS="$MIRROR/queryable_datasets/unified_speaker_index_v5.parquet"
V3_SEGMENTS="$MIRROR/nepali_tts_3000h_20260715/publisher_repro_v3_20260715/unified_queryable_contract_v3.parquet"
V3_SPEAKERS="$MIRROR/nepali_tts_3000h_20260715/publisher_repro_v3_20260715/unified_speaker_index_contract_v3.parquet"
INDIC_PACKAGE="$MIRROR/ai4bharat_indicvoices_r_nepali_20260613/prefinal_package_strict_20260614"
INDIC_MANIFEST="$INDIC_PACKAGE/ai4bharat_indicvoices_r_strict/manifests/manifest_prefinal.jsonl"
STARTED_AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)
HOST_NAME=${HOST_NAME:-$(hostname)}
ACTIVE_CHILD_PID=0
ACTIVE_CHILD_PHASE=""
HEARTBEAT_PID=0
SLEEP_GUARD_PID=0

case "$HOST_NAME" in
  *omac*|*Omac*) ;;
  *) echo "post-transfer audits are restricted to the omac worker" >&2; exit 2 ;;
esac

for value in "$POLL_SEC" "$HEARTBEAT_SEC" "$PILOT_LIMIT" "$FULL_CHECKPOINT_EVERY" "$EXPECTED_ROWS"; do
  [ "$value" -gt 0 ] 2>/dev/null || {
    echo "poll, heartbeat, pilot, checkpoint, and expected-row values must be positive integers" >&2
    exit 2
  }
done

mkdir -p "$ROOT/jobs" "$ROOT/logs" "$ROOT/checkpoints" "$QUALITY_DIR"
if ! mkdir "$LOCK_DIR" 2>/dev/null; then
  echo "another post-transfer audit job holds $LOCK_DIR" >&2
  exit 2
fi

write_state() {
  status=$1
  phase=$2
  message=${3:-}
  updated_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  active_child_json=null
  if [ "$ACTIVE_CHILD_PID" -gt 0 ] 2>/dev/null; then
    active_child_json=$ACTIVE_CHILD_PID
  fi
  sleep_guard_json=null
  if [ "$SLEEP_GUARD_PID" -gt 0 ] 2>/dev/null; then
    sleep_guard_json=$SLEEP_GUARD_PID
  fi
  temporary="$JOB_PATH.state.$$"
  jq -n \
    --arg job_id "$JOB_ID" \
    --arg status "$status" \
    --arg phase "$phase" \
    --arg message "$message" \
    --arg host "$HOST_NAME" \
    --arg command "$0" \
    --arg started_at "$STARTED_AT" \
    --arg updated_at "$updated_at" \
    --arg log "$LOG_PATH" \
    --arg hash_ledger "$HASH_LEDGER" \
    --arg host_preflight "$HOST_PREFLIGHT" \
    --arg scope_summary "$SCOPE_SUMMARY" \
    --arg transfer_controller "$TRANSFER_CONTROLLER" \
    --arg quality_script "$QUALITY_SCRIPT" \
    --arg quality_script_sha256 "$EXPECTED_QUALITY_SCRIPT_SHA256" \
    --arg scope_script "$SCOPE_SCRIPT" \
    --arg scope_script_sha256 "$EXPECTED_SCOPE_SCRIPT_SHA256" \
    --arg quality_ledger "$QUALITY_LEDGER" \
    --arg quality_summary "$QUALITY_SUMMARY" \
    --arg expected_manifest_sha256 "$EXPECTED_INDIC_MANIFEST_SHA256" \
    --arg active_child_phase "$ACTIVE_CHILD_PHASE" \
    --argjson active_child_pid "$active_child_json" \
    --arg caffeinate_bin "$CAFFEINATE_BIN" \
    --argjson sleep_guard_pid "$sleep_guard_json" \
    --argjson pilot_limit "$PILOT_LIMIT" \
    --argjson expected_rows "$EXPECTED_ROWS" \
    --argjson expected_hours "$EXPECTED_HOURS" \
    --argjson pid "$$" \
    '{
      job_id: $job_id,
      kind: "post_transfer_integrity_and_basic_signal_quality",
      status: $status,
      phase: $phase,
      message: $message,
      host: $host,
      command: $command,
      pid: $pid,
      started_at: $started_at,
      updated_at: $updated_at,
      log: $log,
      hash_ledger: $hash_ledger,
      host_preflight: $host_preflight,
      scope_summary: $scope_summary,
      transfer_controller: $transfer_controller,
      quality_script: $quality_script,
      quality_script_sha256: $quality_script_sha256,
      scope_script: $scope_script,
      scope_script_sha256: $scope_script_sha256,
      quality_ledger: $quality_ledger,
      quality_summary: $quality_summary,
      expected_manifest_sha256: $expected_manifest_sha256,
      pilot_limit: $pilot_limit,
      expected_rows: $expected_rows,
      expected_hours: $expected_hours,
      active_child_pid: $active_child_pid,
      active_child_phase: (if $active_child_phase == "" then null else $active_child_phase end),
      sleep_guard: {
        pid: $sleep_guard_pid,
        bound_pid: $pid,
        command: ($caffeinate_bin + " -s -w " + ($pid | tostring)),
        binding: "process_bound_caffeinate"
      },
      candidate_hours: 0.0,
      counted_hours: 0.0,
      final_accepted_hours: 0.0
    }' >"$temporary"
  mv "$temporary" "$JOB_PATH"
}

stop_heartbeat() {
  if [ "$HEARTBEAT_PID" -gt 0 ] 2>/dev/null; then
    kill "$HEARTBEAT_PID" 2>/dev/null || true
    wait "$HEARTBEAT_PID" 2>/dev/null || true
    HEARTBEAT_PID=0
  fi
}

start_heartbeat() {
  child_pid=$ACTIVE_CHILD_PID
  child_phase=$ACTIVE_CHILD_PHASE
  manifest_checkpoint_path=$(cd "$(dirname "$INDIC_MANIFEST")" && pwd -P)/$(basename "$INDIC_MANIFEST")
  ledger_checkpoint_path=$(cd "$(dirname "$QUALITY_LEDGER")" && pwd -P)/$(basename "$QUALITY_LEDGER")
  (
    while sleep "$HEARTBEAT_SEC"; do
      [ -r "$JOB_PATH" ] || continue
      heartbeat_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)
      temporary="$JOB_PATH.heartbeat.$$"
      if [ "$child_phase" = "quality_full" ] && [ -r "$QUALITY_SUMMARY" ] && [ -r "$QUALITY_LEDGER" ]; then
        summary_sha256=$(shasum -a 256 "$QUALITY_SUMMARY" 2>/dev/null | awk '{print $1}')
      else
        summary_sha256=""
      fi
      if [ -n "$summary_sha256" ]; then
        known_summary_sha256=$(jq -r '
          if .progress_validation_status == "valid_checkpoint" then
            .progress.summary_sha256 // ""
          elif .progress_validation_status == "invalid_checkpoint_ignored" then
            .ignored_checkpoint_sha256 // ""
          else "" end
        ' "$JOB_PATH" 2>/dev/null || true)
        if [ "$summary_sha256" = "$known_summary_sha256" ]; then
          if jq \
            --arg heartbeat_at "$heartbeat_at" \
            --arg summary_sha256 "$summary_sha256" \
            --argjson child_pid "$child_pid" '
              if .status == "running" and .active_child_pid == $child_pid then
                .updated_at = $heartbeat_at |
                if .progress_validation_status == "valid_checkpoint" and
                   .progress.summary_sha256 == $summary_sha256 then
                  .message = ("quality_full child remains active; validated checkpoint covers " +
                    (.progress.rows | tostring) + "/" + (.progress.expected_rows | tostring) + " rows.")
                else
                  .message = "quality_full child remains active; an invalid checkpoint was ignored."
                end
              else . end
            ' "$JOB_PATH" >"$temporary"
          then
            mv "$temporary" "$JOB_PATH"
            continue
          else
            rm -f "$temporary"
          fi
        fi
        checkpoint_ledger_bytes=$(jq -r '
          if (.ledger_bytes | type) == "number" and (.ledger_bytes | floor) == .ledger_bytes and
             .ledger_bytes >= 0 then .ledger_bytes else -1 end
        ' "$QUALITY_SUMMARY" 2>/dev/null || printf '%s\n' -1)
        current_ledger_bytes=$(wc -c <"$QUALITY_LEDGER" | tr -d ' ')
        ledger_checkpoint_sha256=""
        case "$checkpoint_ledger_bytes" in
          ''|*[!0-9]*) ;;
          *)
            if [ "$current_ledger_bytes" -ge "$checkpoint_ledger_bytes" ] 2>/dev/null; then
              ledger_checkpoint_sha256=$(head -c "$checkpoint_ledger_bytes" "$QUALITY_LEDGER" | shasum -a 256 | awk '{print $1}')
            fi
            ;;
        esac
        if jq \
          --rawfile checkpoint_text "$QUALITY_SUMMARY" \
          --arg heartbeat_at "$heartbeat_at" \
          --arg manifest "$manifest_checkpoint_path" \
          --arg manifest_sha256 "$EXPECTED_INDIC_MANIFEST_SHA256" \
          --arg ledger "$ledger_checkpoint_path" \
          --arg ledger_sha256 "$ledger_checkpoint_sha256" \
          --arg summary_sha256 "$summary_sha256" \
          --argjson child_pid "$child_pid" \
          --argjson ledger_bytes "$checkpoint_ledger_bytes" \
          --argjson expected_rows "$EXPECTED_ROWS" \
          --argjson expected_hours "$EXPECTED_HOURS" '
            def integer: type == "number" and floor == .;
            def all_zero_values: type == "object" and ([.[]] | all(. == 0));
            def valid_checkpoint:
              .ledger_version == "audio_manifest_quality_v1" and
              .manifest == $manifest and .manifest_sha256 == $manifest_sha256 and
              .manifest_limit == 0 and .manifest_rows == $expected_rows and
              .full_manifest_rows == $expected_rows and .unique_manifest_ids == $expected_rows and
              .ledger == $ledger and .ledger_bytes == $ledger_bytes and $ledger_bytes >= 0 and
              .ledger_sha256 == $ledger_sha256 and
              (.rows | integer) and .rows >= 0 and .rows <= $expected_rows and
              .unique_ledger_ids == .rows and
              .missing_manifest_ids == ($expected_rows - .rows) and
              .unexpected_ledger_ids == 0 and .duplicate_manifest_ids == 0 and
              .duplicate_ledger_ids == 0 and
              (.status_counts | type == "object") and ((.status_counts.ok // 0) == .rows) and
              ((.status_counts | keys - ["ok"]) | length) == 0 and
              .risk_rows == 0 and (.risk_counts | all_zero_values) and
              (.hours | type) == "number" and .hours >= 0 and .hours <= $expected_hours and
              .music_noise_status == "not_computed_by_basic_signal_audit" and
              .expected_sample_rate == 48000 and .expected_channels == 2 and
              .compute_file_sha256 == true and .fail_on_row_error == true and
              .candidate_hours == 0 and .counted_hours == 0 and .final_accepted_hours == 0 and
              (.rows_audited_this_run | integer) and .rows_audited_this_run >= 0 and
              .rows_audited_this_run <= .rows and
              ((.run_state == "running_checkpoint" and .status == "partial" and
                .coverage_complete == false and .rows < $expected_rows) or
               (.run_state == "finished" and .status == "complete" and
                .coverage_complete == true and .rows == $expected_rows and .hours == $expected_hours));
            (try ($checkpoint_text | fromjson) catch null) as $checkpoint |
            if .status == "running" and .active_child_pid == $child_pid then
              .updated_at = $heartbeat_at |
              if ($checkpoint | type) == "object" and ($checkpoint | valid_checkpoint) then
                ($checkpoint) as $progress |
                .message = ("quality_full child remains active; validated checkpoint covers " +
                  ($progress.rows | tostring) + "/" + ($expected_rows | tostring) + " rows.") |
                .progress_validation_status = "valid_checkpoint" |
                del(.ignored_checkpoint_sha256) |
                .progress = {
                  kind: "basic_signal_quality_checkpoint",
                  status: $progress.status,
                  run_state: $progress.run_state,
                  rows: $progress.rows,
                  expected_rows: $expected_rows,
                  percent: (($progress.rows * 10000 / $expected_rows | floor) / 100),
                  audited_hours: $progress.hours,
                  summary_generated_at: $progress.generated_at,
                  summary_sha256: $summary_sha256,
                  ledger_bytes: $ledger_bytes,
                  ledger_sha256: $ledger_sha256,
                  candidate_hours: 0.0,
                  counted_hours: 0.0,
                  final_accepted_hours: 0.0,
                  observed_at: $heartbeat_at
                }
              else
                .message = "quality_full child remains active; an invalid checkpoint was ignored." |
                .progress_validation_status = "invalid_checkpoint_ignored" |
                .ignored_checkpoint_sha256 = $summary_sha256
              end
            else . end
          ' "$JOB_PATH" >"$temporary"
        then
          mv "$temporary" "$JOB_PATH"
        else
          rm -f "$temporary"
        fi
      elif jq \
        --arg heartbeat_at "$heartbeat_at" \
        --arg child_phase "$child_phase" \
        --argjson child_pid "$child_pid" '
          if .status == "running" and .active_child_pid == $child_pid then
            .updated_at = $heartbeat_at |
            .message = ($child_phase + " child remains active; heartbeat is current.") |
            if $child_phase == "quality_full" then
              .progress_validation_status = "awaiting_checkpoint"
            else . end
          else . end
        ' "$JOB_PATH" >"$temporary"
      then
        mv "$temporary" "$JOB_PATH"
      else
        rm -f "$temporary"
      fi
    done
  ) &
  HEARTBEAT_PID=$!
}

stop_child() {
  if [ "$ACTIVE_CHILD_PID" -gt 0 ] 2>/dev/null && kill -0 "$ACTIVE_CHILD_PID" 2>/dev/null; then
    kill -TERM "$ACTIVE_CHILD_PID" 2>/dev/null || true
    wait "$ACTIVE_CHILD_PID" 2>/dev/null || true
  fi
}

stop_sleep_guard() {
  if [ "$SLEEP_GUARD_PID" -gt 0 ] 2>/dev/null; then
    kill -TERM "$SLEEP_GUARD_PID" 2>/dev/null || true
    wait "$SLEEP_GUARD_PID" 2>/dev/null || true
    SLEEP_GUARD_PID=0
  fi
}

start_sleep_guard() {
  [ -x "$CAFFEINATE_BIN" ] || fail "caffeinate is required for the downstream sleep guard"
  "$CAFFEINATE_BIN" -s -w "$$" &
  SLEEP_GUARD_PID=$!
  sleep "$SLEEP_GUARD_SETTLE_SEC"
  kill -0 "$SLEEP_GUARD_PID" 2>/dev/null || {
    wait "$SLEEP_GUARD_PID" 2>/dev/null || true
    SLEEP_GUARD_PID=0
    fail "downstream sleep guard exited during startup"
  }
}

cleanup() {
  stop_heartbeat
  stop_child
  stop_sleep_guard
  rmdir "$LOCK_DIR" 2>/dev/null || true
}

interrupted() {
  signal_name=$1
  exit_code=$2
  stop_heartbeat
  stop_child
  ACTIVE_CHILD_PID=0
  ACTIVE_CHILD_PHASE=""
  write_state "interrupted" "interrupted" "Post-transfer audit job received $signal_name; child was reaped."
  exit "$exit_code"
}

fail() {
  message=$1
  stop_heartbeat
  ACTIVE_CHILD_PID=0
  ACTIVE_CHILD_PHASE=""
  printf '[%s] ERROR: %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$message"
  write_state "failed" "failed" "$message"
  exit 1
}

run_child() {
  child_phase=$1
  child_message=$2
  shift 2
  "$@" &
  ACTIVE_CHILD_PID=$!
  ACTIVE_CHILD_PHASE=$child_phase
  write_state "running" "$child_phase" "$child_message"
  start_heartbeat
  if wait "$ACTIVE_CHILD_PID"; then
    child_exit=0
  else
    child_exit=$?
  fi
  stop_heartbeat
  ACTIVE_CHILD_PID=0
  ACTIVE_CHILD_PHASE=""
  return "$child_exit"
}

verify_hash() {
  label=$1
  expected=$2
  path=$3
  [ -r "$path" ] || fail "required artifact is missing: $path"
  actual=$(shasum -a 256 "$path" | awk '{print $1}')
  printf '%s\t%s\t%s\t%s\n' "$label" "$actual" "$expected" "$path" >>"$HASH_LEDGER"
  [ "$actual" = "$expected" ] || fail "SHA-256 mismatch for $label"
}

trap cleanup EXIT
trap 'interrupted HUP 129' HUP
trap 'interrupted INT 130' INT
trap 'interrupted TERM 143' TERM

start_sleep_guard
: >"$LOG_PATH"
exec >>"$LOG_PATH" 2>&1
write_state "waiting" "transfer" "Waiting for both mirror tranches to verify."

while :; do
  [ -r "$TRANSFER_CONTROLLER" ] || fail "transfer controller state is missing"
  transfer_status=$(jq -r '.status // ""' "$TRANSFER_CONTROLLER")
  if [ "$transfer_status" = "complete" ]; then
    break
  fi
  if [ "$transfer_status" = "failed" ] || [ "$transfer_status" = "interrupted" ]; then
    fail "transfer controller failed"
  fi
  transfer_pid=$(jq -r '.pid // 0' "$TRANSFER_CONTROLLER")
  if ! { [ "$transfer_pid" -gt 0 ] 2>/dev/null && kill -0 "$transfer_pid" 2>/dev/null; }; then
    fail "transfer controller is not complete and its process is not live"
  fi
  write_state "waiting" "transfer" "Waiting for both mirror tranches to verify."
  sleep "$POLL_SEC"
done

write_state "running" "preflight" "Checking omac capacity and pinned inputs."
{
  printf 'captured_at_utc\t%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  printf 'host\t%s\n' "$HOST_NAME"
  printf 'uptime\t'
  uptime
  printf 'memory_bytes\t%s\n' "$("$SYSCTL_BIN" -n hw.memsize)"
  printf 'swap\t%s\n' "$("$SYSCTL_BIN" -n vm.swapusage)"
  printf 'disk\n'
  df -h "$ROOT"
  printf 'memory_pressure\n'
  "$MEMORY_PRESSURE_BIN" -Q 2>&1 || true
  printf 'top_processes_by_rss\n'
  ps -axo pid=,ppid=,%cpu=,rss=,etime=,command= | sort -k4 -nr | head -n 25
  printf 'python_model_processes\n'
  ps -axo pid=,%cpu=,rss=,command= | grep -E '[Pp]ython|[Tt]orch|[Mm][Pp][Ss]|[Mm]etal' | grep -v grep || true
} >"$HOST_PREFLIGHT"

free_kib=$(df -Pk "$ROOT" | awk 'NR == 2 {print $4}')
memory_bytes=$("$SYSCTL_BIN" -n hw.memsize)
free_memory_percent=$("$MEMORY_PRESSURE_BIN" -Q 2>&1 | awk '/free percentage/ {gsub("%", "", $5); print $5}')
large_python_processes=$(ps -axo rss=,command= | awk \
  -v ceiling="$MAX_OTHER_PYTHON_RSS_KIB" \
  'tolower($0) ~ /python|torch|mps|metal/ && $1 > ceiling {count++} END {print count + 0}')
[ "$free_kib" -ge "$MIN_FREE_KIB" ] || fail "less than the required 500 GiB is free"
[ "$memory_bytes" -ge "$MIN_MEMORY_BYTES" ] || fail "host memory is below 32 GiB"
[ -n "$free_memory_percent" ] || fail "could not read free-memory percentage"
[ "$free_memory_percent" -ge "$MIN_FREE_MEMORY_PERCENT" ] || fail "free memory is below 40 percent"
[ "$large_python_processes" -eq 0 ] || fail "another Python or model process exceeds 16 GiB RSS"
[ -x "$PYTHON" ] || fail "Python runtime is not executable: $PYTHON"
[ -x "$NICE_BIN" ] || fail "nice is not executable: $NICE_BIN"
[ -r "$K2_IDENTITY" ] || fail "k2 transfer identity is not readable: $K2_IDENTITY"

write_state "running" "hash_verification" "Verifying pinned auditors, manifests, and frozen artifacts."
printf 'label\tactual_sha256\texpected_sha256\tpath\n' >"$HASH_LEDGER"
verify_hash "quality_script" "$EXPECTED_QUALITY_SCRIPT_SHA256" "$QUALITY_SCRIPT"
verify_hash "scope_script" "$EXPECTED_SCOPE_SCRIPT_SHA256" "$SCOPE_SCRIPT"
verify_hash "v1_transfer_manifest" "$EXPECTED_V1_MANIFEST_SHA256" "$V1_MANIFEST"
verify_hash "v2_transfer_manifest" "$EXPECTED_V2_MANIFEST_SHA256" "$V2_MANIFEST"
verify_hash "v6_segments" "$EXPECTED_V6_SEGMENTS_SHA256" "$V6_SEGMENTS"
verify_hash "v6_speakers" "$EXPECTED_V6_SPEAKERS_SHA256" "$V6_SPEAKERS"
verify_hash "v5_segments" "$EXPECTED_V5_SEGMENTS_SHA256" "$V5_SEGMENTS"
verify_hash "v5_speakers" "$EXPECTED_V5_SPEAKERS_SHA256" "$V5_SPEAKERS"
verify_hash "publisher_v3_segments" "$EXPECTED_V3_SEGMENTS_SHA256" "$V3_SEGMENTS"
verify_hash "publisher_v3_speakers" "$EXPECTED_V3_SPEAKERS_SHA256" "$V3_SPEAKERS"
verify_hash "indicvoices_strict_manifest" "$EXPECTED_INDIC_MANIFEST_SHA256" "$INDIC_MANIFEST"

if run_child \
  "scope_verification" \
  "Checking final k2 top-level transfer coverage." \
  "$NICE_BIN" -n 19 "$PYTHON" "$SCOPE_SCRIPT" \
    --ssh-host "$K2_HOST" \
    --ssh-identity "$K2_IDENTITY" \
    --source-root "$K2_SOURCE_ROOT" \
    --manifest "$V1_MANIFEST" \
    --manifest "$V2_MANIFEST" \
    --exclude-dir conda \
    --exclude-dir deno \
    --exclude-dir venvs \
    --output "$SCOPE_SUMMARY"
then
  :
else
  child_exit=$?
  fail "final k2 transfer scope verification exited with code $child_exit"
fi

v1_path=$(cd "$(dirname "$V1_MANIFEST")" && pwd -P)/$(basename "$V1_MANIFEST")
v2_path=$(cd "$(dirname "$V2_MANIFEST")" && pwd -P)/$(basename "$V2_MANIFEST")
jq -e \
  --arg source_host "$K2_HOST" \
  --arg source_root "$K2_SOURCE_ROOT" \
  --arg v1_path "$v1_path" \
  --arg v1_sha256 "$EXPECTED_V1_MANIFEST_SHA256" \
  --arg v2_path "$v2_path" \
  --arg v2_sha256 "$EXPECTED_V2_MANIFEST_SHA256" '
    .audit_version == "k2_transfer_scope_v2" and .status == "verified" and
    .source_host == $source_host and .source_root == $source_root and
    (.manifests | length) == 2 and
    .manifests[0].path == $v1_path and .manifests[0].sha256 == $v1_sha256 and
    .manifests[1].path == $v2_path and .manifests[1].sha256 == $v2_sha256 and
    .differences == {
      duplicate_manifest_entries: [], missing_directories: [], missing_files: [],
      special_top_level_entries: [], stale_excluded_directories: [], type_conflicts: [],
      unexpected_directories: [], unexpected_files: []
    } and .candidate_hours == 0 and .counted_hours == 0 and
    .final_accepted_hours == 0
  ' "$SCOPE_SUMMARY" >/dev/null || fail "final k2 transfer scope output failed validation"

if run_child \
  "quality_pilot" \
  "Running a pinned 25-row IndicVoices basic signal pilot." \
  "$NICE_BIN" -n 19 "$PYTHON" "$QUALITY_SCRIPT" \
    --manifest "$INDIC_MANIFEST" \
    --audio-root "$INDIC_PACKAGE" \
    --ledger "$QUALITY_LEDGER" \
    --summary "$QUALITY_SUMMARY" \
    --expected-sample-rate 48000 \
    --expected-channels 2 \
    --compute-file-sha256 \
    --manifest-limit "$PILOT_LIMIT" \
    --checkpoint-every "$PILOT_LIMIT" \
    --fail-on-row-error
then
  :
else
  child_exit=$?
  fail "IndicVoices quality pilot exited with code $child_exit"
fi

quality_manifest_path=$(cd "$(dirname "$INDIC_MANIFEST")" && pwd -P)/$(basename "$INDIC_MANIFEST")
quality_ledger_path=$(cd "$(dirname "$QUALITY_LEDGER")" && pwd -P)/$(basename "$QUALITY_LEDGER")
pilot_ledger_bytes=$(wc -c <"$QUALITY_LEDGER" | tr -d ' ')
pilot_ledger_sha256=$(shasum -a 256 "$QUALITY_LEDGER" | awk '{print $1}')
jq -e \
  --arg manifest "$quality_manifest_path" \
  --arg manifest_sha256 "$EXPECTED_INDIC_MANIFEST_SHA256" \
  --arg ledger "$quality_ledger_path" \
  --arg ledger_sha256 "$pilot_ledger_sha256" \
  --argjson ledger_bytes "$pilot_ledger_bytes" \
  --argjson limit "$PILOT_LIMIT" \
  --argjson expected_rows "$EXPECTED_ROWS" '
    .status == "complete" and .run_state == "finished" and
    .ledger_version == "audio_manifest_quality_v1" and
    .manifest == $manifest and .manifest_sha256 == $manifest_sha256 and
    .manifest_limit == $limit and .manifest_rows == $limit and
    .full_manifest_rows == $expected_rows and .unique_manifest_ids == $limit and
    .ledger == $ledger and .ledger_bytes == $ledger_bytes and .ledger_sha256 == $ledger_sha256 and
    .rows == $limit and .unique_ledger_ids >= $limit and
    .unique_ledger_ids <= $expected_rows and
    .missing_manifest_ids == 0 and .unexpected_ledger_ids == 0 and
    .duplicate_manifest_ids == 0 and .duplicate_ledger_ids == 0 and
    .coverage_complete == true and .status_counts == {ok: $limit} and
    .risk_rows == 0 and .risk_counts == {} and
    .music_noise_status == "not_computed_by_basic_signal_audit" and
    .expected_sample_rate == 48000 and .expected_channels == 2 and
    .compute_file_sha256 == true and .fail_on_row_error == true and
    .candidate_hours == 0 and .counted_hours == 0 and .final_accepted_hours == 0
  ' "$QUALITY_SUMMARY" >/dev/null || fail "IndicVoices quality pilot output failed validation"

if run_child \
  "quality_full" \
  "Running the resumable all-row IndicVoices basic signal audit." \
  "$NICE_BIN" -n 19 "$PYTHON" "$QUALITY_SCRIPT" \
    --manifest "$INDIC_MANIFEST" \
    --audio-root "$INDIC_PACKAGE" \
    --ledger "$QUALITY_LEDGER" \
    --summary "$QUALITY_SUMMARY" \
    --expected-sample-rate 48000 \
    --expected-channels 2 \
    --compute-file-sha256 \
    --checkpoint-every "$FULL_CHECKPOINT_EVERY" \
    --fail-on-row-error
then
  :
else
  child_exit=$?
  fail "IndicVoices all-row quality command exited with code $child_exit"
fi

full_ledger_bytes=$(wc -c <"$QUALITY_LEDGER" | tr -d ' ')
full_ledger_sha256=$(shasum -a 256 "$QUALITY_LEDGER" | awk '{print $1}')
jq -e \
  --arg manifest "$quality_manifest_path" \
  --arg manifest_sha256 "$EXPECTED_INDIC_MANIFEST_SHA256" \
  --arg ledger "$quality_ledger_path" \
  --arg ledger_sha256 "$full_ledger_sha256" \
  --argjson ledger_bytes "$full_ledger_bytes" \
  --argjson expected_rows "$EXPECTED_ROWS" \
  --argjson expected_hours "$EXPECTED_HOURS" '
    .status == "complete" and .run_state == "finished" and
    .ledger_version == "audio_manifest_quality_v1" and
    .manifest == $manifest and .manifest_sha256 == $manifest_sha256 and
    .manifest_limit == 0 and .manifest_rows == $expected_rows and
    .full_manifest_rows == $expected_rows and .unique_manifest_ids == $expected_rows and
    .ledger == $ledger and .ledger_bytes == $ledger_bytes and .ledger_sha256 == $ledger_sha256 and
    .rows == $expected_rows and .unique_ledger_ids == $expected_rows and
    .missing_manifest_ids == 0 and .unexpected_ledger_ids == 0 and
    .duplicate_manifest_ids == 0 and .duplicate_ledger_ids == 0 and
    .coverage_complete == true and .status_counts == {ok: $expected_rows} and
    .risk_rows == 0 and .risk_counts == {} and .hours == $expected_hours and
    .music_noise_status == "not_computed_by_basic_signal_audit" and
    .expected_sample_rate == 48000 and .expected_channels == 2 and
    .compute_file_sha256 == true and .fail_on_row_error == true and
    .candidate_hours == 0 and .counted_hours == 0 and .final_accepted_hours == 0
  ' "$QUALITY_SUMMARY" >/dev/null || fail "IndicVoices all-row quality output failed validation"

finished_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)
quality_summary_sha256=$(shasum -a 256 "$QUALITY_SUMMARY" | awk '{print $1}')
hash_ledger_sha256=$(shasum -a 256 "$HASH_LEDGER" | awk '{print $1}')
host_preflight_sha256=$(shasum -a 256 "$HOST_PREFLIGHT" | awk '{print $1}')
scope_summary_sha256=$(shasum -a 256 "$SCOPE_SUMMARY" | awk '{print $1}')
write_state "complete" "complete" "Transfer scope, hashes, and basic signal audit completed; acceptance remains zero."
jq \
  --arg finished_at "$finished_at" \
  --arg quality_ledger_sha256 "$full_ledger_sha256" \
  --arg quality_summary_sha256 "$quality_summary_sha256" \
  --arg hash_ledger_sha256 "$hash_ledger_sha256" \
  --arg host_preflight_sha256 "$host_preflight_sha256" \
  --arg scope_summary_sha256 "$scope_summary_sha256" \
  --argjson quality_rows "$EXPECTED_ROWS" \
  --argjson quality_hours "$EXPECTED_HOURS" '
    . + {
      finished_at: $finished_at,
      outputs: {
        quality_rows: $quality_rows,
        audited_basic_signal_hours: $quality_hours,
        quality_ledger_sha256: $quality_ledger_sha256,
        quality_summary_sha256: $quality_summary_sha256,
        hash_ledger_sha256: $hash_ledger_sha256,
        host_preflight_sha256: $host_preflight_sha256,
        scope_summary_sha256: $scope_summary_sha256,
        candidate_hours: 0.0,
        counted_hours: 0.0,
        final_accepted_hours: 0.0,
        music_noise_status: "not_computed",
        human_review_status: "open"
      }
    }
  ' "$JOB_PATH" >"$JOB_PATH.tmp"
mv "$JOB_PATH.tmp" "$JOB_PATH"
printf '[%s] post-transfer audits complete\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
