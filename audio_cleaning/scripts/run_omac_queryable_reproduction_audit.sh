#!/bin/sh
set -eu

ROOT=${NEPALI_TTS_ROOT:-"$HOME/nepali_tts_10000h"}
MIRROR=${K2_MIRROR_ROOT:-"$ROOT/k2_mirror/asr_work"}
UPSTREAM_JOB=${UPSTREAM_JOB:-"$ROOT/jobs/omac_post_transfer_audits_20260715.json"}
PYTHON=${PYTHON:-"$ROOT/.venv/bin/python"}
AUDITOR=${AUDITOR:-"$ROOT/control/audio_cleaning/scripts/audit_queryable_corpus_contract.py"}
PUBLISHER_SCRIPT=${QUERYABLE_PUBLISHER_SCRIPT:-"$ROOT/control/audio_cleaning/scripts/publish_queryable_corpus.py"}
SOURCE_POLICY=${SOURCE_POLICY:-"$ROOT/control/audio_cleaning/sources/queryable_source_policy_v1.json"}
NICE_BIN=${NICE_BIN:-/usr/bin/nice}
CAFFEINATE_BIN=${CAFFEINATE_BIN:-/usr/bin/caffeinate}
SLEEP_GUARD_SETTLE_SEC=${SLEEP_GUARD_SETTLE_SEC:-1}
SYSCTL_BIN=${SYSCTL_BIN:-sysctl}
MEMORY_PRESSURE_BIN=${MEMORY_PRESSURE_BIN:-memory_pressure}
POLL_SEC=${QUERYABLE_AUDIT_POLL_SEC:-300}
HEARTBEAT_SEC=${QUERYABLE_AUDIT_HEARTBEAT_SEC:-60}
MIN_FREE_KIB=${QUERYABLE_AUDIT_MIN_FREE_KIB:-524288000}
MIN_MEMORY_BYTES=${QUERYABLE_AUDIT_MIN_MEMORY_BYTES:-34359738368}
MIN_FREE_MEMORY_PERCENT=${QUERYABLE_AUDIT_MIN_FREE_MEMORY_PERCENT:-40}
MAX_OTHER_PYTHON_RSS_KIB=${QUERYABLE_AUDIT_MAX_OTHER_PYTHON_RSS_KIB:-16777216}
EXPECTED_ROWS=${QUERYABLE_EXPECTED_ROWS:-791762}
EXPECTED_HOURS=${QUERYABLE_EXPECTED_HOURS:-1773.804584}
EXPECTED_SEGMENTS_SHA256=${QUERYABLE_EXPECTED_SEGMENTS_SHA256:-"41e688c0753ced4a64c4837ed6386c4d56ce9083f2de3597eb373a7c0b31208c"}
EXPECTED_SPEAKERS_SHA256=${QUERYABLE_EXPECTED_SPEAKERS_SHA256:-"db61175bc5b0274950563c28d3271fc469a29ed365aa92ba132237a632c572a9"}
EXPECTED_AUDITOR_SHA256=${QUERYABLE_EXPECTED_AUDITOR_SHA256:-"ce729a48babbf63de098a9d9279f17109198a8d17a77f196afeec99f16cd182b"}
EXPECTED_PUBLISHER_SHA256=${QUERYABLE_EXPECTED_PUBLISHER_SHA256:-"d14355ed3a29a9222151d3437040f99c0633367b6d98741c20d35e5e3fdac3fd"}
EXPECTED_SOURCE_POLICY_SHA256=${QUERYABLE_EXPECTED_SOURCE_POLICY_SHA256:-"7dd51a5db45068718fae014625ce61f84baee66fb21b9d2620971204a559bd41"}
JOB_ID=${JOB_ID:-"omac_queryable_reproduction_audit_$(date -u +%Y%m%dT%H%M%SZ)"}
JOB_PATH="$ROOT/jobs/$JOB_ID.json"
LOG_PATH="$ROOT/logs/$JOB_ID.log"
OUTPUT="$ROOT/checkpoints/$JOB_ID.json"
PREFLIGHT="$ROOT/checkpoints/$JOB_ID.host_preflight.txt"
LOCK_DIR="$ROOT/jobs/.omac_queryable_reproduction_audit.lock"
SEGMENTS="$MIRROR/nepali_tts_3000h_20260715/publisher_repro_v3_20260715/unified_queryable_contract_v3.parquet"
SPEAKERS="$MIRROR/nepali_tts_3000h_20260715/publisher_repro_v3_20260715/unified_speaker_index_contract_v3.parquet"
STARTED_AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)
HOST_NAME=${HOST_NAME:-$(hostname)}
ACTIVE_CHILD_PID=0
ACTIVE_CHILD_PHASE=""
HEARTBEAT_PID=0
SLEEP_GUARD_PID=0

case "$HOST_NAME" in
  *omac*|*Omac*) ;;
  *) echo "queryable reproduction audit is restricted to the omac worker" >&2; exit 2 ;;
esac

for value in "$POLL_SEC" "$HEARTBEAT_SEC" "$EXPECTED_ROWS"; do
  [ "$value" -gt 0 ] 2>/dev/null || {
    echo "poll, heartbeat, and expected-row values must be positive integers" >&2
    exit 2
  }
done
jq -en --argjson expected_hours "$EXPECTED_HOURS" '$expected_hours > 0' >/dev/null || {
  echo "expected hours must be a positive number" >&2
  exit 2
}

mkdir -p "$ROOT/jobs" "$ROOT/logs" "$ROOT/checkpoints"
if ! mkdir "$LOCK_DIR" 2>/dev/null; then
  echo "another queryable reproduction audit holds $LOCK_DIR" >&2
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
    --arg output "$OUTPUT" \
    --arg preflight "$PREFLIGHT" \
    --arg upstream_job "$UPSTREAM_JOB" \
    --arg segments "$SEGMENTS" \
    --arg segments_sha256 "$EXPECTED_SEGMENTS_SHA256" \
    --arg speakers "$SPEAKERS" \
    --arg speakers_sha256 "$EXPECTED_SPEAKERS_SHA256" \
    --arg source_policy "$SOURCE_POLICY" \
    --arg source_policy_sha256 "$EXPECTED_SOURCE_POLICY_SHA256" \
    --arg auditor "$AUDITOR" \
    --arg auditor_sha256 "$EXPECTED_AUDITOR_SHA256" \
    --arg publisher_script "$PUBLISHER_SCRIPT" \
    --arg publisher_sha256 "$EXPECTED_PUBLISHER_SHA256" \
    --arg active_child_phase "$ACTIVE_CHILD_PHASE" \
    --argjson active_child_pid "$active_child_json" \
    --arg caffeinate_bin "$CAFFEINATE_BIN" \
    --argjson sleep_guard_pid "$sleep_guard_json" \
    --argjson expected_rows "$EXPECTED_ROWS" \
    --argjson expected_hours "$EXPECTED_HOURS" \
    --argjson pid "$$" \
    '{
      job_id: $job_id,
      kind: "queryable_reproduction_contract_audit",
      status: $status,
      phase: $phase,
      message: $message,
      host: $host,
      command: $command,
      pid: $pid,
      started_at: $started_at,
      updated_at: $updated_at,
      log: $log,
      output: $output,
      host_preflight: $preflight,
      upstream_job: $upstream_job,
      auditor: $auditor,
      auditor_sha256: $auditor_sha256,
      publisher_script: $publisher_script,
      publisher_script_sha256: $publisher_sha256,
      inputs: {
        segments: $segments,
        segments_sha256: $segments_sha256,
        speakers: $speakers,
        speakers_sha256: $speakers_sha256,
        source_policy: $source_policy,
        source_policy_sha256: $source_policy_sha256,
        expected_rows: $expected_rows,
        expected_hours: $expected_hours
      },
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
  (
    while sleep "$HEARTBEAT_SEC"; do
      [ -r "$JOB_PATH" ] || continue
      heartbeat_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)
      temporary="$JOB_PATH.heartbeat.$$"
      if jq \
        --arg heartbeat_at "$heartbeat_at" \
        --arg child_phase "$child_phase" \
        --argjson child_pid "$child_pid" '
          if .status == "running" and .active_child_pid == $child_pid then
            .updated_at = $heartbeat_at |
            .message = ($child_phase + " child remains active; heartbeat is current.")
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
  write_state "interrupted" "interrupted" "Queryable audit received $signal_name; child was reaped."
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
  [ -r "$path" ] || fail "$label is not readable: $path"
  actual=$(shasum -a 256 "$path" | awk '{print $1}')
  [ "$actual" = "$expected" ] || fail "$label SHA-256 is not pinned"
}

trap cleanup EXIT
trap 'interrupted HUP 129' HUP
trap 'interrupted INT 130' INT
trap 'interrupted TERM 143' TERM

start_sleep_guard
: >"$LOG_PATH"
exec >>"$LOG_PATH" 2>&1
write_state "waiting" "upstream" "Waiting for post-transfer integrity and quality audit."

while :; do
  [ -r "$UPSTREAM_JOB" ] || fail "upstream job record is missing"
  upstream_status=$(jq -r '.status // ""' "$UPSTREAM_JOB")
  if [ "$upstream_status" = "complete" ]; then
    break
  fi
  if [ "$upstream_status" = "failed" ] || [ "$upstream_status" = "interrupted" ]; then
    fail "upstream post-transfer audit did not complete"
  fi
  upstream_pid=$(jq -r '.pid // 0' "$UPSTREAM_JOB")
  if ! { [ "$upstream_pid" -gt 0 ] 2>/dev/null && kill -0 "$upstream_pid" 2>/dev/null; }; then
    fail "upstream job is not complete and its process is not live"
  fi
  write_state "waiting" "upstream" "Waiting for post-transfer integrity and quality audit."
  sleep "$POLL_SEC"
done

write_state "running" "preflight" "Checking OMAC capacity and pinned inputs."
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
  printf 'python_processes\n'
  ps -axo pid=,%cpu=,rss=,command= | grep -E '[Pp]ython|[Pp]yarrow' | grep -v grep || true
} >"$PREFLIGHT"

free_kib=$(df -Pk "$ROOT" | awk 'NR == 2 {print $4}')
memory_bytes=$("$SYSCTL_BIN" -n hw.memsize)
free_memory_percent=$("$MEMORY_PRESSURE_BIN" -Q 2>&1 | awk '/free percentage/ {gsub("%", "", $5); print $5}')
large_python_processes=$(ps -axo rss=,command= | awk \
  -v ceiling="$MAX_OTHER_PYTHON_RSS_KIB" \
  'tolower($0) ~ /python|pyarrow/ && $1 > ceiling {count++} END {print count + 0}')
[ "$free_kib" -ge "$MIN_FREE_KIB" ] || fail "less than the required 500 GiB is free"
[ "$memory_bytes" -ge "$MIN_MEMORY_BYTES" ] || fail "host memory is below 32 GiB"
[ -n "$free_memory_percent" ] || fail "could not read free-memory percentage"
[ "$free_memory_percent" -ge "$MIN_FREE_MEMORY_PERCENT" ] || fail "free memory is below 40 percent"
[ "$large_python_processes" -eq 0 ] || fail "another Python process exceeds 16 GiB RSS"
[ -x "$PYTHON" ] || fail "Python runtime is not executable: $PYTHON"
[ -x "$NICE_BIN" ] || fail "nice is not executable: $NICE_BIN"

verify_hash "contract auditor" "$EXPECTED_AUDITOR_SHA256" "$AUDITOR"
verify_hash "contract publisher" "$EXPECTED_PUBLISHER_SHA256" "$PUBLISHER_SCRIPT"
verify_hash "source policy" "$EXPECTED_SOURCE_POLICY_SHA256" "$SOURCE_POLICY"
verify_hash "publisher reproduction segments" "$EXPECTED_SEGMENTS_SHA256" "$SEGMENTS"
verify_hash "publisher reproduction speakers" "$EXPECTED_SPEAKERS_SHA256" "$SPEAKERS"

if run_child \
  "contract_audit" \
  "Auditing the pinned no-change publisher reproduction." \
  "$NICE_BIN" -n 19 "$PYTHON" "$AUDITOR" \
    --segments "$SEGMENTS" \
    --segments-sha256 "$EXPECTED_SEGMENTS_SHA256" \
    --speakers "$SPEAKERS" \
    --speakers-sha256 "$EXPECTED_SPEAKERS_SHA256" \
    --source-policy "$SOURCE_POLICY" \
    --output "$OUTPUT"
then
  :
else
  child_exit=$?
  fail "queryable reproduction contract audit exited with code $child_exit"
fi

segments_path=$(cd "$(dirname "$SEGMENTS")" && pwd -P)/$(basename "$SEGMENTS")
speakers_path=$(cd "$(dirname "$SPEAKERS")" && pwd -P)/$(basename "$SPEAKERS")
source_policy_path=$(cd "$(dirname "$SOURCE_POLICY")" && pwd -P)/$(basename "$SOURCE_POLICY")
jq -e \
  --arg segments "$segments_path" \
  --arg segments_sha256 "$EXPECTED_SEGMENTS_SHA256" \
  --arg speakers "$speakers_path" \
  --arg speakers_sha256 "$EXPECTED_SPEAKERS_SHA256" \
  --arg source_policy "$source_policy_path" \
  --arg source_policy_sha256 "$EXPECTED_SOURCE_POLICY_SHA256" \
  --argjson expected_rows "$EXPECTED_ROWS" \
  --argjson expected_hours "$EXPECTED_HOURS" '
    .auditor_version == "queryable_corpus_contract_auditor_v1" and
    .publisher_contract_version == "queryable_v2" and
    .final_quality_policy_version == "tts_final_quality_v1" and
    .final_quality_policy == {
      "required_cleanliness": "clean",
      "minimum_snr_proxy_db": 10.0,
      "maximum_music_score_exclusive": 0.5,
      "maximum_noise_score_exclusive": 0.5,
      "maximum_clipping_fraction_inclusive": 0.001,
      "maximum_silence_fraction_inclusive": 0.60
    } and
    .segments == $segments and .segments_sha256 == $segments_sha256 and
    .speakers == $speakers and .speakers_sha256 == $speakers_sha256 and
    .source_policy == $source_policy and
    .source_policy_version == "queryable_source_policy_v1" and
    .source_policy_sha256 == $source_policy_sha256 and
    .status == "passed" and .ready_for_counting == true and
    .rows == $expected_rows and .unique_segment_ids == $expected_rows and
    .hours == $expected_hours and
    .contract_complete_rows == 0 and
    .final_accepted_rows == 0 and .final_accepted_hours == 0 and
    .unique_final_audio_fingerprints == 0 and
    .issue_count == 0 and .issue_counts == {} and .issue_samples == {} and
    ([.scorecard[]] | all(. == 0))
  ' "$OUTPUT" >/dev/null || fail "queryable reproduction output failed validation"

output_sha256=$(shasum -a 256 "$OUTPUT" | awk '{print $1}')
output_bytes=$(wc -c <"$OUTPUT" | tr -d ' ')
preflight_sha256=$(shasum -a 256 "$PREFLIGHT" | awk '{print $1}')
finished_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)
write_state "complete" "complete" "Pinned reproduction passed with zero final-accepted hours."
jq \
  --arg finished_at "$finished_at" \
  --arg output_sha256 "$output_sha256" \
  --arg preflight_sha256 "$preflight_sha256" \
  --argjson output_bytes "$output_bytes" \
  --argjson rows "$EXPECTED_ROWS" \
  --argjson hours "$EXPECTED_HOURS" '
    . + {
      finished_at: $finished_at,
      outputs: {
        audit_bytes: $output_bytes,
        audit_sha256: $output_sha256,
        host_preflight_sha256: $preflight_sha256,
        rows: $rows,
        hours: $hours,
        contract_complete_rows: 0,
        final_accepted_rows: 0,
        candidate_hours: 0.0,
        counted_hours: 0.0,
        final_accepted_hours: 0.0
      }
    }
  ' "$JOB_PATH" >"$JOB_PATH.complete.$$"
mv "$JOB_PATH.complete.$$" "$JOB_PATH"
printf '[%s] queryable reproduction audit complete\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
