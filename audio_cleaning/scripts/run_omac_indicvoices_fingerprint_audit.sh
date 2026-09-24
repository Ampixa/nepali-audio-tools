#!/bin/sh
set -eu

ROOT=${NEPALI_TTS_ROOT:-"$HOME/nepali_tts_10000h"}
UPSTREAM_JOB=${FINGERPRINT_UPSTREAM_JOB:-"$ROOT/jobs/omac_indicvoices_ast_pilot_20260715.json"}
FINGERPRINT_SCRIPT=${FINGERPRINT_SCRIPT:-"$ROOT/control/audio_cleaning/scripts/build_wav_pcm_fingerprint_ledger.py"}
PYTHON=${PYTHON:-"$ROOT/.venv/bin/python"}
NICE_BIN=${NICE_BIN:-/usr/bin/nice}
CAFFEINATE_BIN=${CAFFEINATE_BIN:-/usr/bin/caffeinate}
SLEEP_GUARD_SETTLE_SEC=${SLEEP_GUARD_SETTLE_SEC:-1}
SYSCTL_BIN=${SYSCTL_BIN:-sysctl}
MEMORY_PRESSURE_BIN=${MEMORY_PRESSURE_BIN:-memory_pressure}
POLL_SEC=${FINGERPRINT_POLL_SEC:-300}
HEARTBEAT_SEC=${FINGERPRINT_HEARTBEAT_SEC:-60}
MIN_FREE_KIB=${FINGERPRINT_MIN_FREE_KIB:-524288000}
MIN_MEMORY_BYTES=${FINGERPRINT_MIN_MEMORY_BYTES:-34359738368}
MIN_FREE_MEMORY_PERCENT=${FINGERPRINT_MIN_FREE_MEMORY_PERCENT:-40}
MAX_OTHER_PYTHON_RSS_KIB=${FINGERPRINT_MAX_OTHER_PYTHON_RSS_KIB:-16777216}
PILOT_LIMIT=${FINGERPRINT_PILOT_LIMIT:-25}
EXPECTED_ROWS=${FINGERPRINT_EXPECTED_ROWS:-41905}
EXPECTED_HOURS=${FINGERPRINT_EXPECTED_HOURS:-103.999369}
EXPECTED_MANIFEST_SHA256=${FINGERPRINT_EXPECTED_MANIFEST_SHA256:-"f15fb79bd130391d6a8c5f57319623a357ffd5a5ad131cfbfac247ac5cffe56a"}
EXPECTED_FINGERPRINT_SCRIPT_SHA256=${FINGERPRINT_EXPECTED_SCRIPT_SHA256:-"dec0384d2e025fba5790d95e507975f4eec8cbfe57c75230678d5237d3ac4d16"}
JOB_ID=${JOB_ID:-"omac_indicvoices_fingerprint_audit_$(date -u +%Y%m%dT%H%M%SZ)"}
JOB_PATH="$ROOT/jobs/$JOB_ID.json"
LOG_PATH="$ROOT/logs/$JOB_ID.log"
PREFLIGHT_PATH="$ROOT/checkpoints/$JOB_ID.host_preflight.txt"
MIRROR="$ROOT/k2_mirror/asr_work"
INDIC_PACKAGE="$MIRROR/ai4bharat_indicvoices_r_nepali_20260613/prefinal_package_strict_20260614"
MANIFEST="$INDIC_PACKAGE/ai4bharat_indicvoices_r_strict/manifests/manifest_prefinal.jsonl"
PILOT_DIR="$ROOT/dedupe/indicvoices_strict_pcm_v1/pilot"
PILOT_LEDGER="$PILOT_DIR/ledger.jsonl"
PILOT_SUMMARY="$PILOT_DIR/summary.json"
FULL_DIR="$ROOT/dedupe/indicvoices_strict_pcm_v1/full"
FULL_LEDGER="$FULL_DIR/ledger.jsonl"
FULL_SUMMARY="$FULL_DIR/summary.json"
LOCK_DIR="$ROOT/jobs/.omac_indicvoices_fingerprint_audit.lock"
STARTED_AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)
HOST_NAME=${HOST_NAME:-$(hostname)}
ACTIVE_CHILD_PID=0
ACTIVE_CHILD_PHASE=""
HEARTBEAT_PID=0
SLEEP_GUARD_PID=0

case "$HOST_NAME" in
  *omac*|*Omac*) ;;
  *) echo "fingerprint audit is restricted to the omac worker" >&2; exit 2 ;;
esac

for value in "$POLL_SEC" "$HEARTBEAT_SEC" "$PILOT_LIMIT" "$EXPECTED_ROWS"; do
  [ "$value" -gt 0 ] 2>/dev/null || {
    echo "poll, heartbeat, pilot, and expected-row values must be positive integers" >&2
    exit 2
  }
done

mkdir -p "$ROOT/jobs" "$ROOT/logs" "$ROOT/checkpoints" "$PILOT_DIR" "$FULL_DIR"
if ! mkdir "$LOCK_DIR" 2>/dev/null; then
  echo "another omac IndicVoices fingerprint audit holds $LOCK_DIR" >&2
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
    --arg upstream_job "$UPSTREAM_JOB" \
    --arg preflight "$PREFLIGHT_PATH" \
    --arg manifest "$MANIFEST" \
    --arg expected_manifest_sha256 "$EXPECTED_MANIFEST_SHA256" \
    --arg fingerprint_script "$FINGERPRINT_SCRIPT" \
    --arg fingerprint_script_sha256 "$EXPECTED_FINGERPRINT_SCRIPT_SHA256" \
    --arg pilot_ledger "$PILOT_LEDGER" \
    --arg pilot_summary "$PILOT_SUMMARY" \
    --arg full_ledger "$FULL_LEDGER" \
    --arg full_summary "$FULL_SUMMARY" \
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
      kind: "indicvoices_exact_pcm_fingerprint_audit",
      status: $status,
      phase: $phase,
      message: $message,
      host: $host,
      command: $command,
      pid: $pid,
      started_at: $started_at,
      updated_at: $updated_at,
      log: $log,
      upstream_job: $upstream_job,
      host_preflight: $preflight,
      manifest: $manifest,
      expected_manifest_sha256: $expected_manifest_sha256,
      fingerprint_script: $fingerprint_script,
      fingerprint_script_sha256: $fingerprint_script_sha256,
      pilot_ledger: $pilot_ledger,
      pilot_summary: $pilot_summary,
      full_ledger: $full_ledger,
      full_summary: $full_summary,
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
  manifest_checkpoint_path=$(cd "$(dirname "$MANIFEST")" && pwd -P)/$(basename "$MANIFEST")
  ledger_checkpoint_path=$(cd "$(dirname "$FULL_LEDGER")" && pwd -P)/$(basename "$FULL_LEDGER")
  (
    while sleep "$HEARTBEAT_SEC"; do
      [ -r "$JOB_PATH" ] || continue
      heartbeat_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)
      temporary="$JOB_PATH.heartbeat.$$"
      if [ "$child_phase" = "fingerprint_full" ] && [ -r "$FULL_SUMMARY" ] && [ -r "$FULL_LEDGER" ]; then
        summary_sha256=$(shasum -a 256 "$FULL_SUMMARY" 2>/dev/null | awk '{print $1}')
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
                if (
                  .progress_validation_status == "valid_checkpoint" and
                  .progress.summary_sha256 == $summary_sha256
                ) then
                  .message = (
                    "fingerprint_full child remains active; validated checkpoint covers " +
                    (.progress.rows | tostring) + "/" +
                    (.progress.expected_rows | tostring) + " rows."
                  )
                else
                  .message = "fingerprint_full child remains active; an invalid checkpoint was ignored."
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
        ledger_bytes=$(wc -c <"$FULL_LEDGER" | tr -d ' ')
        ledger_sha256=$(shasum -a 256 "$FULL_LEDGER" 2>/dev/null | awk '{print $1}')
        if jq \
          --rawfile checkpoint_text "$FULL_SUMMARY" \
          --arg heartbeat_at "$heartbeat_at" \
          --arg manifest "$manifest_checkpoint_path" \
          --arg manifest_sha256 "$EXPECTED_MANIFEST_SHA256" \
          --arg ledger "$ledger_checkpoint_path" \
          --arg ledger_sha256 "$ledger_sha256" \
          --arg summary_sha256 "$summary_sha256" \
          --argjson child_pid "$child_pid" \
          --argjson ledger_bytes "$ledger_bytes" \
          --argjson expected_rows "$EXPECTED_ROWS" \
          --argjson expected_hours "$EXPECTED_HOURS" '
            def integer: type == "number" and floor == .;
            def valid_checkpoint:
              .ledger_version == "wav_pcm_fingerprint_ledger_v1" and
              .manifest == $manifest and
              .manifest_sha256 == $manifest_sha256 and
              .manifest_limit == 0 and
              .manifest_rows == $expected_rows and
              .unique_manifest_ids == $expected_rows and
              .ledger == $ledger and
              .ledger_bytes == $ledger_bytes and
              .ledger_sha256 == $ledger_sha256 and
              (.rows | integer) and
              .rows >= 0 and .rows <= $expected_rows and
              .unique_ledger_ids == .rows and
              .missing_manifest_ids == ($expected_rows - .rows) and
              .unexpected_ledger_ids == 0 and
              .duplicate_manifest_ids == 0 and
              .duplicate_ledger_ids == 0 and
              (.status_counts | type == "object") and
              ((.status_counts.ok // 0) == .rows) and
              .fingerprinted_rows == .rows and
              .unique_audio_fingerprints == .rows and
              .exact_pcm_duplicate_groups == 0 and
              .exact_pcm_duplicate_rows == 0 and
              .exact_pcm_duplicate_surplus_rows == 0 and
              .format_counts == {"2ch_48000hz_2bytes": .rows} and
              (.fingerprinted_hours | type == "number") and
              .fingerprinted_hours >= 0 and .fingerprinted_hours <= $expected_hours and
              .candidate_hours == 0 and
              .counted_hours == 0 and
              .final_accepted_hours == 0 and
              (.rows_fingerprinted_this_run | integer) and
              .rows_fingerprinted_this_run >= 0 and
              .rows_fingerprinted_this_run <= .rows and
              (
                (
                  .run_state == "running_checkpoint" and
                  .status == "partial" and
                  .coverage_complete == false and
                  .rows < $expected_rows
                ) or
                (
                  .run_state == "finished" and
                  .status == "complete" and
                  .coverage_complete == true and
                  .rows == $expected_rows and
                  .fingerprinted_hours == $expected_hours
                )
              );
            (try ($checkpoint_text | fromjson) catch null) as $checkpoint |
            if .status == "running" and .active_child_pid == $child_pid then
              .updated_at = $heartbeat_at |
              if ($checkpoint | type) == "object" and ($checkpoint | valid_checkpoint) then
                ($checkpoint) as $progress |
                .message = (
                  "fingerprint_full child remains active; validated checkpoint covers " +
                  ($progress.rows | tostring) + "/" + ($expected_rows | tostring) + " rows."
                ) |
                .progress_validation_status = "valid_checkpoint" |
                del(.ignored_checkpoint_sha256) |
                .progress = {
                  kind: "pcm_fingerprint_checkpoint",
                  status: $progress.status,
                  run_state: $progress.run_state,
                  rows: $progress.rows,
                  expected_rows: $expected_rows,
                  percent: (($progress.rows * 10000 / $expected_rows | floor) / 100),
                  fingerprinted_hours: $progress.fingerprinted_hours,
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
                .message = "fingerprint_full child remains active; an invalid checkpoint was ignored." |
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
            if $child_phase == "fingerprint_full" then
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
  if [ "$ACTIVE_CHILD_PID" -gt 0 ] 2>/dev/null && kill -0 "$ACTIVE_CHILD_PID" 2>/dev/null; then
    kill -TERM "$ACTIVE_CHILD_PID" 2>/dev/null || true
    wait "$ACTIVE_CHILD_PID" 2>/dev/null || true
  fi
  stop_sleep_guard
  rmdir "$LOCK_DIR" 2>/dev/null || true
}

interrupted() {
  signal_name=$1
  exit_code=$2
  stop_heartbeat
  if [ "$ACTIVE_CHILD_PID" -gt 0 ] 2>/dev/null && kill -0 "$ACTIVE_CHILD_PID" 2>/dev/null; then
    kill -TERM "$ACTIVE_CHILD_PID" 2>/dev/null || true
    wait "$ACTIVE_CHILD_PID" 2>/dev/null || true
  fi
  ACTIVE_CHILD_PID=0
  ACTIVE_CHILD_PHASE=""
  write_state "interrupted" "interrupted" "Fingerprint audit received $signal_name; child was reaped."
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

trap cleanup EXIT
trap 'interrupted HUP 129' HUP
trap 'interrupted INT 130' INT
trap 'interrupted TERM 143' TERM

start_sleep_guard
: >"$LOG_PATH"
exec >>"$LOG_PATH" 2>&1
write_state "waiting" "upstream" "Waiting for the IndicVoices AST pilot."

while :; do
  [ -r "$UPSTREAM_JOB" ] || fail "upstream AST job state is missing"
  upstream_status=$(jq -r '.status // ""' "$UPSTREAM_JOB")
  if [ "$upstream_status" = "complete" ]; then
    break
  fi
  if [ "$upstream_status" = "failed" ]; then
    fail "upstream IndicVoices AST pilot failed"
  fi
  upstream_pid=$(jq -r '.pid // 0' "$UPSTREAM_JOB")
  if ! { [ "$upstream_pid" -gt 0 ] 2>/dev/null && kill -0 "$upstream_pid" 2>/dev/null; }; then
    fail "upstream AST pilot is not complete and its process is not live"
  fi
  write_state "waiting" "upstream" "Waiting for the IndicVoices AST pilot."
  sleep "$POLL_SEC"
done

write_state "running" "preflight" "Checking omac capacity before PCM fingerprinting."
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
} >"$PREFLIGHT_PATH"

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
[ -r "$FINGERPRINT_SCRIPT" ] || fail "fingerprint script is not readable: $FINGERPRINT_SCRIPT"
[ -r "$MANIFEST" ] || fail "IndicVoices manifest is not readable: $MANIFEST"

manifest_sha256=$(shasum -a 256 "$MANIFEST" | awk '{print $1}')
fingerprint_script_sha256=$(shasum -a 256 "$FINGERPRINT_SCRIPT" | awk '{print $1}')
[ "$manifest_sha256" = "$EXPECTED_MANIFEST_SHA256" ] || fail "manifest SHA-256 is not pinned"
[ "$fingerprint_script_sha256" = "$EXPECTED_FINGERPRINT_SCRIPT_SHA256" ] || fail "fingerprint script SHA-256 is not pinned"

if run_child \
  "fingerprint_pilot" \
  "Fingerprinting a retry-stable pilot." \
  "$NICE_BIN" -n 19 "$PYTHON" "$FINGERPRINT_SCRIPT" \
    --manifest "$MANIFEST" \
    --audio-root "$INDIC_PACKAGE" \
    --ledger "$PILOT_LEDGER" \
    --summary "$PILOT_SUMMARY" \
    --manifest-limit "$PILOT_LIMIT" \
    --checkpoint-every "$PILOT_LIMIT"
then
  :
else
  child_exit=$?
  fail "IndicVoices fingerprint pilot exited with code $child_exit"
fi

pilot_ledger_bytes=$(wc -c <"$PILOT_LEDGER" | tr -d ' ')
pilot_ledger_sha256=$(shasum -a 256 "$PILOT_LEDGER" | awk '{print $1}')
jq -e \
  --arg manifest_sha256 "$manifest_sha256" \
  --arg ledger_sha256 "$pilot_ledger_sha256" \
  --argjson ledger_bytes "$pilot_ledger_bytes" \
  --argjson limit "$PILOT_LIMIT" '
    .status == "complete" and
    .run_state == "finished" and
    .ledger_version == "wav_pcm_fingerprint_ledger_v1" and
    .manifest_sha256 == $manifest_sha256 and
    .manifest_limit == $limit and
    .manifest_rows == $limit and
    .unique_manifest_ids == $limit and
    .rows == $limit and
    .unique_ledger_ids == $limit and
    .missing_manifest_ids == 0 and
    .unexpected_ledger_ids == 0 and
    .duplicate_manifest_ids == 0 and
    .duplicate_ledger_ids == 0 and
    .coverage_complete == true and
    .ledger_bytes == $ledger_bytes and
    .ledger_sha256 == $ledger_sha256 and
    .fingerprinted_rows == $limit and
    .unique_audio_fingerprints == $limit and
    .exact_pcm_duplicate_groups == 0 and
    .format_counts == {"2ch_48000hz_2bytes": $limit} and
    .candidate_hours == 0 and
    .counted_hours == 0 and
    .final_accepted_hours == 0
  ' "$PILOT_SUMMARY" >/dev/null || fail "IndicVoices fingerprint pilot failed validation"

if run_child \
  "fingerprint_full" \
  "Building the resumable all-row PCM ledger." \
  "$NICE_BIN" -n 19 "$PYTHON" "$FINGERPRINT_SCRIPT" \
    --manifest "$MANIFEST" \
    --audio-root "$INDIC_PACKAGE" \
    --ledger "$FULL_LEDGER" \
    --summary "$FULL_SUMMARY" \
    --checkpoint-every 1000
then
  :
else
  child_exit=$?
  fail "IndicVoices all-row fingerprint command exited with code $child_exit"
fi

full_ledger_bytes=$(wc -c <"$FULL_LEDGER" | tr -d ' ')
full_ledger_sha256=$(shasum -a 256 "$FULL_LEDGER" | awk '{print $1}')
jq -e \
  --arg manifest_sha256 "$manifest_sha256" \
  --arg ledger_sha256 "$full_ledger_sha256" \
  --argjson ledger_bytes "$full_ledger_bytes" \
  --argjson expected_rows "$EXPECTED_ROWS" \
  --argjson expected_hours "$EXPECTED_HOURS" '
    .status == "complete" and
    .run_state == "finished" and
    .ledger_version == "wav_pcm_fingerprint_ledger_v1" and
    .manifest_sha256 == $manifest_sha256 and
    .manifest_limit == 0 and
    .manifest_rows == $expected_rows and
    .unique_manifest_ids == $expected_rows and
    .rows == $expected_rows and
    .unique_ledger_ids == $expected_rows and
    .missing_manifest_ids == 0 and
    .unexpected_ledger_ids == 0 and
    .duplicate_manifest_ids == 0 and
    .duplicate_ledger_ids == 0 and
    .coverage_complete == true and
    .ledger_bytes == $ledger_bytes and
    .ledger_sha256 == $ledger_sha256 and
    .fingerprinted_rows == $expected_rows and
    .unique_audio_fingerprints == $expected_rows and
    .exact_pcm_duplicate_groups == 0 and
    .format_counts == {"2ch_48000hz_2bytes": $expected_rows} and
    .fingerprinted_hours == $expected_hours and
    .candidate_hours == 0 and
    .counted_hours == 0 and
    .final_accepted_hours == 0
  ' "$FULL_SUMMARY" >/dev/null || fail "IndicVoices all-row fingerprint output failed validation"

finished_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)
pilot_summary_sha256=$(shasum -a 256 "$PILOT_SUMMARY" | awk '{print $1}')
full_summary_sha256=$(shasum -a 256 "$FULL_SUMMARY" | awk '{print $1}')
preflight_sha256=$(shasum -a 256 "$PREFLIGHT_PATH" | awk '{print $1}')
write_state "complete" "complete" "All strict IndicVoices PCM fingerprints persisted with zero duplicates."
jq \
  --arg finished_at "$finished_at" \
  --arg pilot_ledger_sha256 "$pilot_ledger_sha256" \
  --arg pilot_summary_sha256 "$pilot_summary_sha256" \
  --arg full_ledger_sha256 "$full_ledger_sha256" \
  --arg full_summary_sha256 "$full_summary_sha256" \
  --arg preflight_sha256 "$preflight_sha256" \
  --argjson rows "$EXPECTED_ROWS" \
  --argjson hours "$EXPECTED_HOURS" \
  '. + {
    finished_at: $finished_at,
    outputs: {
      rows: $rows,
      fingerprinted_hours: $hours,
      pilot_ledger_sha256: $pilot_ledger_sha256,
      pilot_summary_sha256: $pilot_summary_sha256,
      full_ledger_sha256: $full_ledger_sha256,
      full_summary_sha256: $full_summary_sha256,
      preflight_sha256: $preflight_sha256,
      exact_pcm_duplicate_groups: 0,
      final_accepted_hours: 0.0
    }
  }' "$JOB_PATH" >"$JOB_PATH.tmp"
mv "$JOB_PATH.tmp" "$JOB_PATH"
printf '[%s] IndicVoices fingerprint audit complete\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
