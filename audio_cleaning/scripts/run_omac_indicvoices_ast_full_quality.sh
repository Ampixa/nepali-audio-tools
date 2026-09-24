#!/bin/sh
set -eu

ROOT=${NEPALI_TTS_ROOT:-"$HOME/nepali_tts_10000h"}
UPSTREAM_JOB=${AST_FULL_UPSTREAM_JOB:-"$ROOT/jobs/omac_indicvoices_fingerprint_audit_20260715.json"}
AST_PILOT_JOB=${AST_PILOT_JOB:-"$ROOT/jobs/omac_indicvoices_ast_pilot_20260715.json"}
BASIC_QUALITY_JOB=${BASIC_QUALITY_JOB:-"$ROOT/jobs/omac_post_transfer_audits_20260715.json"}
AST_SCRIPT=${AST_SCRIPT:-"$ROOT/control/audio_cleaning/scripts/audit_audio_manifest_ast.py"}
QUALITY_BRIDGE_SCRIPT=${QUALITY_BRIDGE_SCRIPT:-"$ROOT/control/audio_cleaning/scripts/build_audio_quality_contract_ledger.py"}
UV=${UV:-"$HOME/.local/bin/uv"}
PYTHON=${PYTHON:-"$ROOT/.venv/bin/python"}
NICE_BIN=${NICE_BIN:-/usr/bin/nice}
CAFFEINATE_BIN=${CAFFEINATE_BIN:-/usr/bin/caffeinate}
SLEEP_GUARD_SETTLE_SEC=${SLEEP_GUARD_SETTLE_SEC:-1}
SYSCTL_BIN=${SYSCTL_BIN:-sysctl}
MEMORY_PRESSURE_BIN=${MEMORY_PRESSURE_BIN:-memory_pressure}
POLL_SEC=${AST_FULL_POLL_SEC:-300}
HEARTBEAT_SEC=${AST_FULL_HEARTBEAT_SEC:-60}
MIN_FREE_KIB=${AST_FULL_MIN_FREE_KIB:-524288000}
MIN_MEMORY_BYTES=${AST_FULL_MIN_MEMORY_BYTES:-34359738368}
MIN_FREE_MEMORY_PERCENT=${AST_FULL_MIN_FREE_MEMORY_PERCENT:-40}
MAX_OTHER_PYTHON_RSS_KIB=${AST_FULL_MAX_OTHER_PYTHON_RSS_KIB:-16777216}
EXPECTED_ROWS=${AST_FULL_EXPECTED_ROWS:-41905}
EXPECTED_HOURS=${AST_FULL_EXPECTED_HOURS:-103.999369}
EXPECTED_MANIFEST_SHA256=${AST_FULL_EXPECTED_MANIFEST_SHA256:-"f15fb79bd130391d6a8c5f57319623a357ffd5a5ad131cfbfac247ac5cffe56a"}
EXPECTED_AST_SCRIPT_SHA256=${AST_FULL_EXPECTED_AST_SCRIPT_SHA256:-"60fb9d561e01d1ffda4bc8202e1106918fe951bf888a570499f5fc9bbb30e4a3"}
EXPECTED_BRIDGE_SCRIPT_SHA256=${AST_FULL_EXPECTED_BRIDGE_SCRIPT_SHA256:-"36aeb8e030691517998c1dc9766b2eabe44fb42804c53f35033024f74ec39bd0"}
MODEL_ID=${AST_MODEL_ID:-"MIT/ast-finetuned-audioset-10-10-0.4593"}
MODEL_REVISION=${AST_MODEL_REVISION:-"f826b80d28226b62986cc218e5cec390b1096902"}
TORCH_VERSION=${AST_TORCH_VERSION:-"2.7.1"}
TRANSFORMERS_VERSION=${AST_TRANSFORMERS_VERSION:-"4.53.2"}
SCIPY_VERSION=${AST_SCIPY_VERSION:-"1.16.0"}
SOUNDFILE_VERSION=${AST_SOUNDFILE_VERSION:-"0.13.1"}
NUMPY_VERSION=${AST_NUMPY_VERSION:-"2.3.1"}
JOB_ID=${JOB_ID:-"omac_indicvoices_ast_full_quality_$(date -u +%Y%m%dT%H%M%SZ)"}
JOB_PATH="$ROOT/jobs/$JOB_ID.json"
LOG_PATH="$ROOT/logs/$JOB_ID.log"
PREFLIGHT_PATH="$ROOT/checkpoints/$JOB_ID.host_preflight.txt"
MIRROR="$ROOT/k2_mirror/asr_work"
INDIC_PACKAGE="$MIRROR/ai4bharat_indicvoices_r_nepali_20260613/prefinal_package_strict_20260614"
MANIFEST="$INDIC_PACKAGE/ai4bharat_indicvoices_r_strict/manifests/manifest_prefinal.jsonl"
BASIC_LEDGER="$ROOT/quality/indicvoices_strict_basic_signal_v1/ledger.jsonl"
AST_DIR="$ROOT/quality/indicvoices_strict_ast_full_v1"
AST_LEDGER="$AST_DIR/ledger.jsonl"
AST_SUMMARY="$AST_DIR/summary.json"
CONTRACT_DIR="$ROOT/quality/indicvoices_strict_quality_contract_v1"
CONTRACT_LEDGER="$CONTRACT_DIR/ledger.jsonl"
CONTRACT_SUMMARY="$CONTRACT_DIR/summary.json"
LOCK_DIR="$ROOT/jobs/.omac_indicvoices_ast_full_quality.lock"
STARTED_AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)
HOST_NAME=${HOST_NAME:-$(hostname)}
ACTIVE_CHILD_PID=0
ACTIVE_CHILD_PHASE=""
HEARTBEAT_PID=0
SLEEP_GUARD_PID=0

case "$HOST_NAME" in
  *omac*|*Omac*) ;;
  *) echo "full AST quality job is restricted to the omac worker" >&2; exit 2 ;;
esac

for value in "$POLL_SEC" "$HEARTBEAT_SEC" "$EXPECTED_ROWS"; do
  [ "$value" -gt 0 ] 2>/dev/null || {
    echo "poll, heartbeat, and expected-row values must be positive integers" >&2
    exit 2
  }
done

mkdir -p "$ROOT/jobs" "$ROOT/logs" "$ROOT/checkpoints" "$AST_DIR" "$CONTRACT_DIR"
if ! mkdir "$LOCK_DIR" 2>/dev/null; then
  echo "another omac full AST quality job holds $LOCK_DIR" >&2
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
    --arg ast_pilot_job "$AST_PILOT_JOB" \
    --arg basic_quality_job "$BASIC_QUALITY_JOB" \
    --arg preflight "$PREFLIGHT_PATH" \
    --arg manifest "$MANIFEST" \
    --arg basic_ledger "$BASIC_LEDGER" \
    --arg ast_script "$AST_SCRIPT" \
    --arg ast_script_sha256 "$EXPECTED_AST_SCRIPT_SHA256" \
    --arg ast_ledger "$AST_LEDGER" \
    --arg ast_summary "$AST_SUMMARY" \
    --arg quality_bridge_script "$QUALITY_BRIDGE_SCRIPT" \
    --arg quality_bridge_script_sha256 "$EXPECTED_BRIDGE_SCRIPT_SHA256" \
    --arg contract_ledger "$CONTRACT_LEDGER" \
    --arg contract_summary "$CONTRACT_SUMMARY" \
    --arg model_id "$MODEL_ID" \
    --arg model_revision "$MODEL_REVISION" \
    --arg torch_version "$TORCH_VERSION" \
    --arg transformers_version "$TRANSFORMERS_VERSION" \
    --arg scipy_version "$SCIPY_VERSION" \
    --arg soundfile_version "$SOUNDFILE_VERSION" \
    --arg numpy_version "$NUMPY_VERSION" \
    --arg expected_manifest_sha256 "$EXPECTED_MANIFEST_SHA256" \
    --arg active_child_phase "$ACTIVE_CHILD_PHASE" \
    --argjson active_child_pid "$active_child_json" \
    --arg caffeinate_bin "$CAFFEINATE_BIN" \
    --argjson sleep_guard_pid "$sleep_guard_json" \
    --argjson expected_rows "$EXPECTED_ROWS" \
    --argjson expected_hours "$EXPECTED_HOURS" \
    --argjson pid "$$" \
    '{
      job_id: $job_id,
      kind: "indicvoices_full_pinned_ast_and_quality_contract",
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
      ast_pilot_job: $ast_pilot_job,
      basic_quality_job: $basic_quality_job,
      host_preflight: $preflight,
      manifest: $manifest,
      expected_manifest_sha256: $expected_manifest_sha256,
      expected_rows: $expected_rows,
      expected_hours: $expected_hours,
      basic_ledger: $basic_ledger,
      ast_script: $ast_script,
      ast_script_sha256: $ast_script_sha256,
      ast_ledger: $ast_ledger,
      ast_summary: $ast_summary,
      quality_bridge_script: $quality_bridge_script,
      quality_bridge_script_sha256: $quality_bridge_script_sha256,
      contract_ledger: $contract_ledger,
      contract_summary: $contract_summary,
      active_child_pid: $active_child_pid,
      active_child_phase: (if $active_child_phase == "" then null else $active_child_phase end),
      sleep_guard: {
        pid: $sleep_guard_pid,
        bound_pid: $pid,
        command: ($caffeinate_bin + " -s -w " + ($pid | tostring)),
        binding: "process_bound_caffeinate"
      },
      device: "cpu",
      batch_size: 1,
      model_id: $model_id,
      model_revision: $model_revision,
      runtime: {
        torch: $torch_version,
        transformers: $transformers_version,
        scipy: $scipy_version,
        soundfile: $soundfile_version,
        numpy: $numpy_version
      },
      candidate_audio_hours: 0.0,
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
  ledger_checkpoint_path=$(cd "$(dirname "$AST_LEDGER")" && pwd -P)/$(basename "$AST_LEDGER")
  (
    while sleep "$HEARTBEAT_SEC"; do
      [ -r "$JOB_PATH" ] || continue
      heartbeat_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)
      temporary="$JOB_PATH.heartbeat.$$"
      if [ "$child_phase" = "ast_full" ] && [ -r "$AST_SUMMARY" ] && [ -r "$AST_LEDGER" ]; then
        summary_sha256=$(shasum -a 256 "$AST_SUMMARY" 2>/dev/null | awk '{print $1}')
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
                    "ast_full child remains active; validated checkpoint covers " +
                    (.progress.rows | tostring) + "/" +
                    (.progress.expected_rows | tostring) + " rows."
                  )
                else
                  .message = "ast_full child remains active; an invalid AST checkpoint was ignored."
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
          if
            (.ledger_bytes | type) == "number" and
            (.ledger_bytes | floor) == .ledger_bytes and
            .ledger_bytes >= 0
          then .ledger_bytes else -1 end
        ' "$AST_SUMMARY" 2>/dev/null || printf '%s\n' -1)
        current_ledger_bytes=$(wc -c <"$AST_LEDGER" | tr -d ' ')
        ledger_checkpoint_sha256=""
        case "$checkpoint_ledger_bytes" in
          ''|*[!0-9]*) ;;
          *)
            if [ "$current_ledger_bytes" -ge "$checkpoint_ledger_bytes" ] 2>/dev/null; then
              ledger_checkpoint_sha256=$(
                head -c "$checkpoint_ledger_bytes" "$AST_LEDGER" |
                  shasum -a 256 | awk '{print $1}'
              )
            fi
            ;;
        esac
        if jq \
          --rawfile checkpoint_text "$AST_SUMMARY" \
          --arg heartbeat_at "$heartbeat_at" \
          --arg child_phase "$child_phase" \
          --arg manifest "$manifest_checkpoint_path" \
          --arg manifest_sha256 "$EXPECTED_MANIFEST_SHA256" \
          --arg ledger "$ledger_checkpoint_path" \
          --arg ledger_sha256 "$ledger_checkpoint_sha256" \
          --arg summary_sha256 "$summary_sha256" \
          --arg model_id "$MODEL_ID" \
          --arg model_revision "$MODEL_REVISION" \
          --argjson child_pid "$child_pid" \
          --argjson ledger_bytes "$checkpoint_ledger_bytes" \
          --argjson expected_rows "$EXPECTED_ROWS" '
            def integer: type == "number" and floor == .;
            def valid_checkpoint:
              .scorer_version == "audio_manifest_ast_v1" and
              .manifest == $manifest and
              .manifest_sha256 == $manifest_sha256 and
              .ledger == $ledger and
              .ledger_bytes == $ledger_bytes and
              $ledger_bytes >= 0 and
              .ledger_sha256 == $ledger_sha256 and
              .model_id == $model_id and
              .model_revision == $model_revision and
              .score_activation == "sigmoid_multilabel" and
              .manifest_limit == 0 and
              .manifest_rows == $expected_rows and
              .unique_manifest_ids == $expected_rows and
              (.rows | integer) and
              .rows >= 0 and .rows <= $expected_rows and
              .unique_ledger_ids == .rows and
              .missing_manifest_ids == ($expected_rows - .rows) and
              .unexpected_ledger_ids == 0 and
              .duplicate_manifest_ids == 0 and
              .duplicate_ledger_ids == 0 and
              .window_sec == 10 and
              .hop_sec == 5 and
              .music_threshold == 0.5 and
              .noise_threshold == 0.5 and
              (.status_counts | type == "object") and
              ((.status_counts.ok // 0) == .rows) and
              ((.status_counts.missing_audio // 0) == 0) and
              ((.status_counts.inference_error // 0) == 0) and
              (.scored_hours | type == "number") and .scored_hours >= 0 and
              .counted_hours == 0 and
              (.rows_added_this_run | integer) and
              .rows_added_this_run >= 0 and .rows_added_this_run <= .rows and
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
                  .rows == $expected_rows
                )
              );
            (try ($checkpoint_text | fromjson) catch null) as $checkpoint |
            if .status == "running" and .active_child_pid == $child_pid then
              .updated_at = $heartbeat_at |
              if ($checkpoint | type) == "object" and ($checkpoint | valid_checkpoint) then
                ($checkpoint) as $progress |
                .message = (
                  "ast_full child remains active; validated checkpoint covers " +
                  ($progress.rows | tostring) + "/" + ($expected_rows | tostring) + " rows."
                ) |
                .progress_validation_status = "valid_checkpoint" |
                del(.ignored_checkpoint_sha256) |
                .progress = {
                  kind: "ast_checkpoint",
                  status: $progress.status,
                  run_state: $progress.run_state,
                  rows: $progress.rows,
                  expected_rows: $expected_rows,
                  percent: (($progress.rows * 10000 / $expected_rows | floor) / 100),
                  scored_hours: $progress.scored_hours,
                  summary_generated_at: $progress.generated_at,
                  summary_sha256: $summary_sha256,
                  ledger_bytes: $ledger_bytes,
                  ledger_sha256: $ledger_sha256,
                  counted_hours: 0.0,
                  final_accepted_hours: 0.0,
                  observed_at: $heartbeat_at
                }
              else
                .message = "ast_full child remains active; an invalid AST checkpoint was ignored." |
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
            if $child_phase == "ast_full" then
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
  write_state "interrupted" "interrupted" "Full AST quality job received $signal_name; child was reaped."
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
write_state "waiting" "upstream" "Waiting for the serialized PCM fingerprint audit."

while :; do
  [ -r "$UPSTREAM_JOB" ] || fail "upstream fingerprint job state is missing"
  upstream_status=$(jq -r '.status // ""' "$UPSTREAM_JOB")
  if [ "$upstream_status" = "complete" ]; then
    break
  fi
  if [ "$upstream_status" = "failed" ] || [ "$upstream_status" = "interrupted" ]; then
    fail "upstream fingerprint audit did not complete"
  fi
  upstream_pid=$(jq -r '.pid // 0' "$UPSTREAM_JOB")
  if ! { [ "$upstream_pid" -gt 0 ] 2>/dev/null && kill -0 "$upstream_pid" 2>/dev/null; }; then
    fail "upstream fingerprint audit is not complete and its process is not live"
  fi
  write_state "waiting" "upstream" "Waiting for the serialized PCM fingerprint audit."
  sleep "$POLL_SEC"
done

jq -e '
  .status == "complete" and
  .kind == "indicvoices_exact_pcm_fingerprint_audit" and
  .counted_hours == 0
' "$UPSTREAM_JOB" >/dev/null || fail "upstream fingerprint completion contract is invalid"
jq -e \
  --arg model_id "$MODEL_ID" \
  --arg model_revision "$MODEL_REVISION" \
  --argjson expected_rows "$EXPECTED_ROWS" '
    .status == "complete" and
    .kind == "indicvoices_pinned_ast_pilot" and
    .model_id == $model_id and
    .model_revision == $model_revision and
    (.outputs.rows > 0) and
    (.outputs.rows < $expected_rows) and
    .counted_hours == 0 and
    .outputs.final_accepted_hours == 0
  ' "$AST_PILOT_JOB" >/dev/null || fail "AST pilot completion contract is invalid"
jq -e \
  --argjson expected_rows "$EXPECTED_ROWS" '
    .status == "complete" and
    .kind == "post_transfer_integrity_and_quality" and
    .outputs.quality_rows == $expected_rows and
    .outputs.music_noise_status == "not_computed"
  ' "$BASIC_QUALITY_JOB" >/dev/null || fail "basic quality completion contract is invalid"

write_state "running" "preflight" "Checking OMAC capacity and pinned inputs before full AST."
memory_pressure_output=$($MEMORY_PRESSURE_BIN -Q 2>&1 || true)
{
  printf 'captured_at_utc\t%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  printf 'host\t%s\n' "$HOST_NAME"
  printf 'uptime\t'
  uptime
  printf 'memory_bytes\t%s\n' "$($SYSCTL_BIN -n hw.memsize)"
  printf 'swap\t%s\n' "$($SYSCTL_BIN -n vm.swapusage 2>&1 || true)"
  printf 'disk\n'
  df -h "$ROOT"
  printf 'memory_pressure\n%s\n' "$memory_pressure_output"
  printf 'top_processes_by_rss\n'
  ps -axo pid=,ppid=,%cpu=,rss=,etime=,command= | sort -k4 -nr | head -n 25
  printf 'python_model_processes\n'
  ps -axo pid=,%cpu=,rss=,command= | grep -E '[Pp]ython|[Tt]orch|[Mm][Pp][Ss]|[Mm]etal' | grep -v grep || true
} >"$PREFLIGHT_PATH"

free_kib=$(df -Pk "$ROOT" | awk 'NR == 2 {print $4}')
memory_bytes=$($SYSCTL_BIN -n hw.memsize)
free_memory_percent=$(printf '%s\n' "$memory_pressure_output" | awk '/free percentage/ {gsub("%", "", $5); print $5}')
large_python_processes=$(ps -axo rss=,command= | awk \
  -v ceiling="$MAX_OTHER_PYTHON_RSS_KIB" \
  'tolower($0) ~ /python|torch|mps|metal/ && $1 > ceiling {count++} END {print count + 0}')
[ "$free_kib" -ge "$MIN_FREE_KIB" ] || fail "free disk is below the configured floor"
[ "$memory_bytes" -ge "$MIN_MEMORY_BYTES" ] || fail "host memory is below the configured floor"
[ -n "$free_memory_percent" ] || fail "could not read free-memory percentage"
[ "$free_memory_percent" -ge "$MIN_FREE_MEMORY_PERCENT" ] || fail "free memory is below the configured floor"
[ "$large_python_processes" -eq 0 ] || fail "another Python or model process exceeds the RSS ceiling"
[ -x "$UV" ] || fail "uv is not executable: $UV"
[ -x "$PYTHON" ] || fail "Python runtime is not executable: $PYTHON"
[ -x "$NICE_BIN" ] || fail "nice is not executable: $NICE_BIN"
[ -r "$AST_SCRIPT" ] || fail "AST scorer is not readable: $AST_SCRIPT"
[ -r "$QUALITY_BRIDGE_SCRIPT" ] || fail "quality bridge is not readable: $QUALITY_BRIDGE_SCRIPT"
[ -r "$MANIFEST" ] || fail "IndicVoices manifest is not readable: $MANIFEST"
[ -r "$BASIC_LEDGER" ] || fail "basic signal ledger is not readable: $BASIC_LEDGER"

manifest_sha256=$(shasum -a 256 "$MANIFEST" | awk '{print $1}')
basic_ledger_sha256=$(shasum -a 256 "$BASIC_LEDGER" | awk '{print $1}')
ast_script_sha256=$(shasum -a 256 "$AST_SCRIPT" | awk '{print $1}')
bridge_script_sha256=$(shasum -a 256 "$QUALITY_BRIDGE_SCRIPT" | awk '{print $1}')
[ "$manifest_sha256" = "$EXPECTED_MANIFEST_SHA256" ] || fail "manifest SHA-256 is not pinned"
[ "$ast_script_sha256" = "$EXPECTED_AST_SCRIPT_SHA256" ] || fail "AST scorer SHA-256 is not pinned"
[ "$bridge_script_sha256" = "$EXPECTED_BRIDGE_SCRIPT_SHA256" ] || fail "quality bridge SHA-256 is not pinned"
expected_basic_sha256=$(jq -r '.outputs.quality_ledger_sha256 // ""' "$BASIC_QUALITY_JOB")
[ -n "$expected_basic_sha256" ] || fail "basic quality job has no ledger SHA-256"
[ "$basic_ledger_sha256" = "$expected_basic_sha256" ] || fail "basic signal ledger SHA-256 does not match its job record"

if run_child \
  "ast_full" \
  "Running resumable all-row pinned AST scoring on CPU." \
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
    --ledger "$AST_LEDGER" \
    --summary "$AST_SUMMARY" \
    --model-id "$MODEL_ID" \
    --model-revision "$MODEL_REVISION" \
    --device cpu \
    --batch-size 1 \
    --window-sec 10 \
    --hop-sec 5 \
    --music-threshold 0.5 \
    --noise-threshold 0.5 \
    --checkpoint-every 100 \
    --fail-on-row-error
then
  :
else
  child_exit=$?
  fail "full AST scorer exited with code $child_exit"
fi

ast_ledger_bytes=$(wc -c <"$AST_LEDGER" | tr -d ' ')
ast_ledger_sha256=$(shasum -a 256 "$AST_LEDGER" | awk '{print $1}')
jq -e \
  --arg model_id "$MODEL_ID" \
  --arg model_revision "$MODEL_REVISION" \
  --arg ast_ledger_sha256 "$ast_ledger_sha256" \
  --argjson ast_ledger_bytes "$ast_ledger_bytes" \
  --argjson expected_rows "$EXPECTED_ROWS" '
    .status == "complete" and
    .run_state == "finished" and
    .coverage_complete == true and
    .manifest_limit == 0 and
    .manifest_rows == $expected_rows and
    .rows == $expected_rows and
    .unique_manifest_ids == $expected_rows and
    .unique_ledger_ids == $expected_rows and
    .ledger_bytes == $ast_ledger_bytes and
    .ledger_sha256 == $ast_ledger_sha256 and
    .model_id == $model_id and
    .model_revision == $model_revision and
    .score_activation == "sigmoid_multilabel" and
    .window_sec == 10 and
    .hop_sec == 5 and
    .music_threshold == 0.5 and
    .noise_threshold == 0.5 and
    ((.status_counts.ok // 0) == $expected_rows) and
    ((.status_counts.missing_audio // 0) == 0) and
    ((.status_counts.inference_error // 0) == 0) and
    .counted_hours == 0
  ' "$AST_SUMMARY" >/dev/null || fail "full AST summary failed its completion contract"

ast_summary_sha256=$(shasum -a 256 "$AST_SUMMARY" | awk '{print $1}')
if run_child \
  "quality_contract" \
  "Joining complete basic and AST evidence into strict quality fields." \
  "$NICE_BIN" -n 19 "$PYTHON" "$QUALITY_BRIDGE_SCRIPT" \
    --manifest "$MANIFEST" \
    --basic-ledger "$BASIC_LEDGER" \
    --ast-ledger "$AST_LEDGER" \
    --output-ledger "$CONTRACT_LEDGER" \
    --summary "$CONTRACT_SUMMARY" \
    --expected-manifest-sha256 "$manifest_sha256" \
    --expected-basic-ledger-sha256 "$basic_ledger_sha256" \
    --expected-ast-ledger-sha256 "$ast_ledger_sha256"
then
  :
else
  child_exit=$?
  fail "quality contract bridge exited with code $child_exit"
fi

contract_ledger_path=$(cd "$(dirname "$CONTRACT_LEDGER")" && pwd -P)/$(basename "$CONTRACT_LEDGER")
contract_ledger_bytes=$(wc -c <"$CONTRACT_LEDGER" | tr -d ' ')
contract_ledger_sha256=$(shasum -a 256 "$CONTRACT_LEDGER" | awk '{print $1}')
jq -e \
  --arg manifest_sha256 "$manifest_sha256" \
  --arg basic_ledger_sha256 "$basic_ledger_sha256" \
  --arg ast_ledger_sha256 "$ast_ledger_sha256" \
  --arg output_ledger "$contract_ledger_path" \
  --arg output_ledger_sha256 "$contract_ledger_sha256" \
  --argjson output_ledger_bytes "$contract_ledger_bytes" \
  --argjson expected_rows "$EXPECTED_ROWS" \
  --argjson expected_hours "$EXPECTED_HOURS" '
    .status == "complete" and
    .bridge_version == "audio_quality_contract_bridge_v2" and
    .manifest_limit == 0 and
    .manifest_rows_total == $expected_rows and
    .manifest_rows_selected == $expected_rows and
    .rows == $expected_rows and
    .coverage_complete_for_selection == true and
    .full_quality_evidence_ready == true and
    .quality_policy_version == "tts_final_quality_v1" and
    .manifest_sha256 == $manifest_sha256 and
    .basic_ledger_sha256 == $basic_ledger_sha256 and
    .ast_ledger_sha256 == $ast_ledger_sha256 and
    .output_ledger == $output_ledger and
    .output_ledger_bytes == $output_ledger_bytes and
    .output_ledger_sha256 == $output_ledger_sha256 and
    .basic_ledger_rows == $expected_rows and
    .basic_selected_rows == $expected_rows and
    .ast_ledger_rows == $expected_rows and
    .ast_selected_rows == $expected_rows and
    (.quality_pass_rows + .quality_failure_rows) == $expected_rows and
    .evaluated_hours == $expected_hours and
    .quality_pass_evaluated_hours >= 0 and
    .quality_pass_evaluated_hours <= $expected_hours and
    .audio_identity_binding == {
      manifest_sha256_and_bytes: true,
      basic_file_sha256_and_bytes: true,
      basic_ast_manifest_line: true,
      basic_ast_resolved_path: true,
      basic_ast_duration_and_format: true
    } and
    .candidate_audio_hours == 0 and
    .counted_hours == 0 and
    .final_accepted_hours == 0
  ' "$CONTRACT_SUMMARY" >/dev/null || fail "quality contract summary failed its completion contract"

finished_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)
preflight_sha256=$(shasum -a 256 "$PREFLIGHT_PATH" | awk '{print $1}')
contract_summary_sha256=$(shasum -a 256 "$CONTRACT_SUMMARY" | awk '{print $1}')
quality_pass_rows=$(jq -r '.quality_pass_rows' "$CONTRACT_SUMMARY")
quality_failure_rows=$(jq -r '.quality_failure_rows' "$CONTRACT_SUMMARY")
write_state "complete" "complete" "Full quality evidence is complete; review and acceptance remain separate."
jq \
  --arg finished_at "$finished_at" \
  --arg manifest_sha256 "$manifest_sha256" \
  --arg basic_ledger_sha256 "$basic_ledger_sha256" \
  --arg ast_ledger_sha256 "$ast_ledger_sha256" \
  --arg ast_summary_sha256 "$ast_summary_sha256" \
  --arg preflight_sha256 "$preflight_sha256" \
  --arg contract_ledger_sha256 "$contract_ledger_sha256" \
  --arg contract_summary_sha256 "$contract_summary_sha256" \
  --argjson quality_pass_rows "$quality_pass_rows" \
  --argjson quality_failure_rows "$quality_failure_rows" '
    . + {
      finished_at: $finished_at,
      outputs: {
        rows: .expected_rows,
        manifest_sha256: $manifest_sha256,
        basic_ledger_sha256: $basic_ledger_sha256,
        ast_ledger_sha256: $ast_ledger_sha256,
        ast_summary_sha256: $ast_summary_sha256,
        host_preflight_sha256: $preflight_sha256,
        contract_ledger_sha256: $contract_ledger_sha256,
        contract_summary_sha256: $contract_summary_sha256,
        quality_pass_rows: $quality_pass_rows,
        quality_failure_rows: $quality_failure_rows,
        candidate_audio_hours: 0.0,
        counted_hours: 0.0,
        final_accepted_hours: 0.0
      }
    }
  ' "$JOB_PATH" >"$JOB_PATH.final.$$"
mv "$JOB_PATH.final.$$" "$JOB_PATH"
printf '[%s] Full IndicVoices AST and quality-contract evidence complete\n' "$finished_at"
