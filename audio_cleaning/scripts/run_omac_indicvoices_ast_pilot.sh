#!/bin/sh
set -eu

ROOT=${NEPALI_TTS_ROOT:-"$HOME/nepali_tts_10000h"}
UPSTREAM_JOB=${AST_UPSTREAM_JOB:-"$ROOT/jobs/omac_queryable_reproduction_audit_20260715.json"}
AST_SCRIPT=${AST_SCRIPT:-"$ROOT/control/audio_cleaning/scripts/audit_audio_manifest_ast.py"}
UV=${UV:-"$HOME/.local/bin/uv"}
PYTHON=${PYTHON:-"$ROOT/.venv/bin/python"}
NICE_BIN=${NICE_BIN:-/usr/bin/nice}
CAFFEINATE_BIN=${CAFFEINATE_BIN:-/usr/bin/caffeinate}
SLEEP_GUARD_SETTLE_SEC=${SLEEP_GUARD_SETTLE_SEC:-1}
SYSCTL_BIN=${SYSCTL_BIN:-sysctl}
MEMORY_PRESSURE_BIN=${MEMORY_PRESSURE_BIN:-memory_pressure}
POLL_SEC=${AST_POLL_SEC:-300}
HEARTBEAT_SEC=${AST_HEARTBEAT_SEC:-60}
MIN_FREE_KIB=${AST_MIN_FREE_KIB:-524288000}
MIN_MEMORY_BYTES=${AST_MIN_MEMORY_BYTES:-34359738368}
MIN_FREE_MEMORY_PERCENT=${AST_MIN_FREE_MEMORY_PERCENT:-40}
MAX_OTHER_PYTHON_RSS_KIB=${AST_MAX_OTHER_PYTHON_RSS_KIB:-16777216}
MODEL_ID=${AST_MODEL_ID:-"MIT/ast-finetuned-audioset-10-10-0.4593"}
MODEL_REVISION=${AST_MODEL_REVISION:-"f826b80d28226b62986cc218e5cec390b1096902"}
TORCH_VERSION=${AST_TORCH_VERSION:-"2.7.1"}
TRANSFORMERS_VERSION=${AST_TRANSFORMERS_VERSION:-"4.53.2"}
SCIPY_VERSION=${AST_SCIPY_VERSION:-"1.16.0"}
SOUNDFILE_VERSION=${AST_SOUNDFILE_VERSION:-"0.13.1"}
NUMPY_VERSION=${AST_NUMPY_VERSION:-"2.3.1"}
LIMIT=${AST_PILOT_LIMIT:-25}
EXPECTED_MANIFEST_SHA256=${AST_EXPECTED_MANIFEST_SHA256:-"f15fb79bd130391d6a8c5f57319623a357ffd5a5ad131cfbfac247ac5cffe56a"}
EXPECTED_AST_SCRIPT_SHA256=${AST_EXPECTED_SCRIPT_SHA256:-"60fb9d561e01d1ffda4bc8202e1106918fe951bf888a570499f5fc9bbb30e4a3"}
JOB_ID=${JOB_ID:-"omac_indicvoices_ast_pilot_$(date -u +%Y%m%dT%H%M%SZ)"}
JOB_PATH="$ROOT/jobs/$JOB_ID.json"
LOG_PATH="$ROOT/logs/$JOB_ID.log"
PREFLIGHT_PATH="$ROOT/checkpoints/$JOB_ID.host_preflight.txt"
QUALITY_DIR="$ROOT/quality/indicvoices_strict_ast_v1"
LEDGER="$QUALITY_DIR/ledger.jsonl"
SUMMARY="$QUALITY_DIR/summary.json"
MIRROR="$ROOT/k2_mirror/asr_work"
INDIC_PACKAGE="$MIRROR/ai4bharat_indicvoices_r_nepali_20260613/prefinal_package_strict_20260614"
MANIFEST="$INDIC_PACKAGE/ai4bharat_indicvoices_r_strict/manifests/manifest_prefinal.jsonl"
LOCK_DIR="$ROOT/jobs/.omac_indicvoices_ast_pilot.lock"
STARTED_AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)
HOST_NAME=${HOST_NAME:-$(hostname)}
ACTIVE_CHILD_PID=0
ACTIVE_CHILD_PHASE=""
HEARTBEAT_PID=0
SLEEP_GUARD_PID=0

case "$HOST_NAME" in
  *omac*|*Omac*) ;;
  *) echo "AST pilot is restricted to the omac worker" >&2; exit 2 ;;
esac

for value in "$POLL_SEC" "$HEARTBEAT_SEC" "$LIMIT"; do
  [ "$value" -gt 0 ] 2>/dev/null || {
    echo "poll, heartbeat, and pilot-limit values must be positive integers" >&2
    exit 2
  }
done

mkdir -p "$ROOT/jobs" "$ROOT/logs" "$ROOT/checkpoints" "$QUALITY_DIR"
if ! mkdir "$LOCK_DIR" 2>/dev/null; then
  echo "another omac IndicVoices AST pilot holds $LOCK_DIR" >&2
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
    --arg ast_script "$AST_SCRIPT" \
    --arg ast_script_sha256 "$EXPECTED_AST_SCRIPT_SHA256" \
    --arg ledger "$LEDGER" \
    --arg summary "$SUMMARY" \
    --arg model_id "$MODEL_ID" \
    --arg model_revision "$MODEL_REVISION" \
    --arg torch_version "$TORCH_VERSION" \
    --arg transformers_version "$TRANSFORMERS_VERSION" \
    --arg scipy_version "$SCIPY_VERSION" \
    --arg soundfile_version "$SOUNDFILE_VERSION" \
    --arg numpy_version "$NUMPY_VERSION" \
    --arg active_child_phase "$ACTIVE_CHILD_PHASE" \
    --argjson active_child_pid "$active_child_json" \
    --arg caffeinate_bin "$CAFFEINATE_BIN" \
    --argjson sleep_guard_pid "$sleep_guard_json" \
    --argjson limit "$LIMIT" \
    --argjson pid "$$" \
    '{
      job_id: $job_id,
      kind: "indicvoices_pinned_ast_pilot",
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
      ast_script: $ast_script,
      ast_script_sha256: $ast_script_sha256,
      ledger: $ledger,
      summary: $summary,
      device: "cpu",
      batch_size: 1,
      pilot_limit: $limit,
      model_id: $model_id,
      model_revision: $model_revision,
      active_child_pid: $active_child_pid,
      active_child_phase: (if $active_child_phase == "" then null else $active_child_phase end),
      sleep_guard: {
        pid: $sleep_guard_pid,
        bound_pid: $pid,
        command: ($caffeinate_bin + " -s -w " + ($pid | tostring)),
        binding: "process_bound_caffeinate"
      },
      runtime: {
        torch: $torch_version,
        transformers: $transformers_version,
        scipy: $scipy_version,
        soundfile: $soundfile_version,
        numpy: $numpy_version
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
  write_state "interrupted" "interrupted" "AST pilot received $signal_name; child was reaped."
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
write_state "waiting" "upstream" "Waiting for the queryable reproduction audit."

while :; do
  [ -r "$UPSTREAM_JOB" ] || fail "upstream job state is missing"
  upstream_status=$(jq -r '.status // ""' "$UPSTREAM_JOB")
  if [ "$upstream_status" = "complete" ]; then
    break
  fi
  if [ "$upstream_status" = "failed" ]; then
    fail "upstream queryable reproduction audit failed"
  fi
  upstream_pid=$(jq -r '.pid // 0' "$UPSTREAM_JOB")
  if ! { [ "$upstream_pid" -gt 0 ] 2>/dev/null && kill -0 "$upstream_pid" 2>/dev/null; }; then
    fail "upstream audit is not complete and its process is not live"
  fi
  write_state "waiting" "upstream" "Waiting for the queryable reproduction audit."
  sleep "$POLL_SEC"
done

write_state "running" "preflight" "Checking omac capacity before the AST pilot."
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
  printf 'python_torch_processes\n'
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
[ -x "$UV" ] || fail "uv is not executable: $UV"
[ -x "$PYTHON" ] || fail "Python runtime is not executable: $PYTHON"
[ -x "$NICE_BIN" ] || fail "nice is not executable: $NICE_BIN"
[ -r "$AST_SCRIPT" ] || fail "AST scorer is not readable: $AST_SCRIPT"
[ -r "$MANIFEST" ] || fail "IndicVoices manifest is not readable: $MANIFEST"

manifest_sha256=$(shasum -a 256 "$MANIFEST" | awk '{print $1}')
ast_script_sha256=$(shasum -a 256 "$AST_SCRIPT" | awk '{print $1}')
[ "$manifest_sha256" = "$EXPECTED_MANIFEST_SHA256" ] || fail "manifest SHA-256 is not pinned"
[ "$ast_script_sha256" = "$EXPECTED_AST_SCRIPT_SHA256" ] || fail "AST scorer SHA-256 is not pinned"

if run_child \
  "ast_pilot" \
  "Running the pinned AST pilot on CPU." \
  env HF_HUB_DISABLE_TELEMETRY=1 TOKENIZERS_PARALLELISM=false \
  "$NICE_BIN" -n 19 "$UV" run \
    --python "$PYTHON" \
    --with "torch==$TORCH_VERSION" \
    --with "transformers==$TRANSFORMERS_VERSION" \
    --with "scipy==$SCIPY_VERSION" \
    --with "soundfile==$SOUNDFILE_VERSION" \
    --with "numpy==$NUMPY_VERSION" \
    "$AST_SCRIPT" \
    --manifest "$MANIFEST" \
    --audio-root "$INDIC_PACKAGE" \
    --ledger "$LEDGER" \
    --summary "$SUMMARY" \
    --model-id "$MODEL_ID" \
    --model-revision "$MODEL_REVISION" \
    --device cpu \
    --batch-size 1 \
    --window-sec 10 \
    --hop-sec 5 \
    --music-threshold 0.5 \
    --noise-threshold 0.5 \
    --manifest-limit "$LIMIT" \
    --checkpoint-every "$LIMIT" \
    --fail-on-row-error
then
  :
else
  child_exit=$?
  fail "IndicVoices AST pilot exited with code $child_exit"
fi

ledger_bytes=$(wc -c <"$LEDGER" | tr -d ' ')
ledger_sha256=$(shasum -a 256 "$LEDGER" | awk '{print $1}')
jq -e \
  --arg model_id "$MODEL_ID" \
  --arg model_revision "$MODEL_REVISION" \
  --arg manifest_sha256 "$manifest_sha256" \
  --arg ledger_sha256 "$ledger_sha256" \
  --argjson ledger_bytes "$ledger_bytes" \
  --argjson limit "$LIMIT" '
    .status == "complete" and
    .run_state == "finished" and
    .scorer_version == "audio_manifest_ast_v1" and
    .model_id == $model_id and
    .model_revision == $model_revision and
    .score_activation == "sigmoid_multilabel" and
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
    .window_sec == 10 and
    .hop_sec == 5 and
    .music_threshold == 0.5 and
    .noise_threshold == 0.5 and
    ((.status_counts.ok // 0) == $limit) and
    ((.status_counts.missing_audio // 0) == 0) and
    ((.status_counts.inference_error // 0) == 0) and
    .counted_hours == 0
  ' "$SUMMARY" >/dev/null || fail "IndicVoices AST pilot output failed validation"

finished_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)
summary_sha256=$(shasum -a 256 "$SUMMARY" | awk '{print $1}')
preflight_sha256=$(shasum -a 256 "$PREFLIGHT_PATH" | awk '{print $1}')
rows=$(jq -r '.rows' "$SUMMARY")
scored_hours=$(jq -r '.scored_hours' "$SUMMARY")
write_state "complete" "complete" "Pinned AST pilot completed; scores are routing evidence only."
jq \
  --arg finished_at "$finished_at" \
  --arg ledger_sha256 "$ledger_sha256" \
  --arg summary_sha256 "$summary_sha256" \
  --arg preflight_sha256 "$preflight_sha256" \
  --argjson rows "$rows" \
  --argjson scored_hours "$scored_hours" \
  '. + {
    finished_at: $finished_at,
    outputs: {
      rows: $rows,
      scored_hours: $scored_hours,
      ledger_sha256: $ledger_sha256,
      summary_sha256: $summary_sha256,
      preflight_sha256: $preflight_sha256,
      final_accepted_hours: 0.0
    }
  }' "$JOB_PATH" >"$JOB_PATH.tmp"
mv "$JOB_PATH.tmp" "$JOB_PATH"
printf '[%s] IndicVoices AST pilot complete\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
