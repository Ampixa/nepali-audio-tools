#!/bin/sh
set -eu

ROOT=${NEPALI_TTS_ROOT:-"$HOME/nepali_tts_10000h"}
CONTROL_ROOT=${CONTROL_ROOT:-"$ROOT/control"}
UV=${UV:-"$HOME/.local/bin/uv"}
INVENTORY=${RASA_INVENTORY:-"$ROOT/provenance/rasa_nepali_inventory_20260715.json"}
RETRIEVER=${HF_RETRIEVER:-"$CONTROL_ROOT/audio_cleaning/scripts/retrieve_hf_inventory_files.py"}
TRANSFER_CONTROLLER=${TRANSFER_CONTROLLER:-"$ROOT/jobs/k2_to_omac_controller_20260715.json"}
SOURCE_PATH=${RASA_SOURCE_PATH:-"Nepali/test-00000-of-00007.parquet"}
MAX_TOTAL_BYTES=${RASA_MAX_TOTAL_BYTES:-250000000}
OUTPUT_ROOT=${RASA_OUTPUT_ROOT:-"$ROOT/inputs/rasa_nepali_632f55c7"}
EVIDENCE_ROOT=${RASA_EVIDENCE_ROOT:-"$ROOT/provenance/rasa_nepali_632f55c7"}
JOB_ID=${JOB_ID:-"rasa_nepali_one_shard_pilot_$(date -u +%Y%m%dT%H%M%SZ)"}
MANIFEST="$EVIDENCE_ROOT/$JOB_ID.files.jsonl"
SUMMARY="$EVIDENCE_ROOT/$JOB_ID.summary.json"
JOB="$ROOT/jobs/$JOB_ID.json"
LOG="$ROOT/logs/$JOB_ID.log"
MIN_FREE_KIB=${RASA_MIN_FREE_KIB:-104857600}

fail() {
  printf '%s\n' "$1" >&2
  exit 1
}

case "$(hostname)" in
  *omac*|*Omac*) ;;
  *) fail "Rasa pilot is restricted to the omac worker" ;;
esac

[ -x "$UV" ] || fail "uv is not executable: $UV"
[ -r "$INVENTORY" ] || fail "Rasa inventory is not readable: $INVENTORY"
[ -r "$RETRIEVER" ] || fail "Hugging Face retriever is not readable: $RETRIEVER"
[ -r "$TRANSFER_CONTROLLER" ] || fail "transfer controller state is missing"
[ "$(jq -r '.status // ""' "$TRANSFER_CONTROLLER")" = "complete" ] || \
  fail "k2-to-omac transfer is not verified complete"

if [ -z "${HF_TOKEN:-}" ] && [ ! -s "${HF_HOME:-$HOME/.cache/huggingface}/token" ]; then
  fail "omac has no Hugging Face authorization; authorize this host directly"
fi

free_kib=$(df -Pk "$ROOT" | awk 'NR == 2 {print $4}')
[ "$free_kib" -ge "$MIN_FREE_KIB" ] || fail "less than 100 GiB is free on omac"

selected_size=$(jq -r \
  --arg path "$SOURCE_PATH" \
  '[.parquet_files[] | select(.path == $path) | .size] | if length == 1 then .[0] else empty end' \
  "$INVENTORY")
[ -n "$selected_size" ] || fail "pilot shard is absent or duplicated in inventory"
[ "$selected_size" -le "$MAX_TOTAL_BYTES" ] || fail "pilot shard exceeds byte ceiling"

mkdir -p "$OUTPUT_ROOT" "$EVIDENCE_ROOT" "$ROOT/jobs" "$ROOT/logs"
exec >>"$LOG" 2>&1
printf '[%s] starting revision-pinned Rasa one-shard retrieval\n' \
  "$(date -u +%Y-%m-%dT%H:%M:%SZ)"

exec /usr/bin/nice -n 15 "$UV" run --with huggingface-hub \
  "$RETRIEVER" \
  --inventory "$INVENTORY" \
  --collection parquet_files \
  --source-path "$SOURCE_PATH" \
  --max-total-bytes "$MAX_TOTAL_BYTES" \
  --output-root "$OUTPUT_ROOT" \
  --manifest "$MANIFEST" \
  --summary "$SUMMARY" \
  --job "$JOB" \
  --use-cached-token
