#!/bin/sh
set -eu

REPO_ROOT=${REPO_ROOT:-"$(CDPATH= cd -- "$(dirname "$0")/../.." && pwd)"}
SHARED_ROOT=${SHARED_AUDIO_CLEANING_ROOT:-"$(CDPATH= cd -- "$REPO_ROOT/../audio_cleaning" && pwd)"}
CATALOG=${OMAC_LIVENESS_CATALOG:-"$SHARED_ROOT/catalog"}
OMAC_HOST=${OMAC_HOST:-omac}
OMAC_ROOT=${OMAC_NEPALI_TTS_ROOT:-/Users/omac/nepali_tts_10000h}
OMAC_SSH_HOST_NAME=${OMAC_SSH_HOST_NAME:-}
OMAC_SSH_HOST_KEY_ALIAS=${OMAC_SSH_HOST_KEY_ALIAS:-}
SSH_BIN=${SSH_BIN:-ssh}
JQ_BIN=${JQ_BIN:-jq}
CAPTURE_ID=${OMAC_CAPTURE_ID:-$(date -u +%Y%m%dT%H%M%SZ)}
CONTROLLER_NAME=${OMAC_CONTROLLER_NAME:-k2_to_omac_controller_20260715.json}
CAPTURE_SOURCE=${OMAC_CAPTURE_SOURCE:-"$REPO_ROOT/audio_cleaning/scripts/capture_remote_job_liveness.py"}
DEPENDENT_NAMES=${OMAC_DEPENDENT_NAMES:-"omac_post_transfer_audits_20260715.json omac_queryable_reproduction_audit_20260715.json omac_indicvoices_ast_pilot_20260715.json omac_indicvoices_fingerprint_audit_20260715.json"}

case "$CAPTURE_ID" in
  ????????T??????Z) ;;
  *) echo "capture ID must use YYYYMMDDTHHMMSSZ" >&2; exit 2 ;;
esac
capture_digits=$(printf '%s' "$CAPTURE_ID" | tr -d TZ)
case "$capture_digits" in
  *[!0-9]*) echo "capture ID must use YYYYMMDDTHHMMSSZ" >&2; exit 2 ;;
esac
command -v "$SSH_BIN" >/dev/null 2>&1 || {
  echo "SSH executable is unavailable: $SSH_BIN" >&2
  exit 2
}
command -v "$JQ_BIN" >/dev/null 2>&1 || {
  echo "jq executable is unavailable: $JQ_BIN" >&2
  exit 2
}
[ -f "$CAPTURE_SOURCE" ] || {
  echo "capture source is unavailable: $CAPTURE_SOURCE" >&2
  exit 2
}

DEPENDENT_ARGS=""
DEPENDENT_COUNT=0
SEEN_DEPENDENT_NAMES=" "
for dependent_name in $DEPENDENT_NAMES; do
  case "$dependent_name" in
    *.json) ;;
    *) echo "dependent job name must end in .json: $dependent_name" >&2; exit 2 ;;
  esac
  case "$dependent_name" in
    *[!A-Za-z0-9_.-]*)
      echo "dependent job name contains unsafe characters: $dependent_name" >&2
      exit 2
      ;;
  esac
  case "$SEEN_DEPENDENT_NAMES" in
    *" $dependent_name "*)
      echo "dependent job name is duplicated: $dependent_name" >&2
      exit 2
      ;;
  esac
  SEEN_DEPENDENT_NAMES="$SEEN_DEPENDENT_NAMES$dependent_name "
  DEPENDENT_ARGS="$DEPENDENT_ARGS --dependent-name $dependent_name"
  DEPENDENT_COUNT=$((DEPENDENT_COUNT + 1))
done
[ "$DEPENDENT_COUNT" -gt 0 ] || {
  echo "at least one dependent job name is required" >&2
  exit 2
}

mkdir -p "$CATALOG"
FINAL_DIR="$CATALOG/omac_job_liveness_$CAPTURE_ID"
[ ! -e "$FINAL_DIR" ] || {
  echo "capture destination already exists: $FINAL_DIR" >&2
  exit 2
}
STAGING_DIR="$CATALOG/.omac_job_liveness_$CAPTURE_ID.$$"
mkdir "$STAGING_DIR"
SNAPSHOT="$STAGING_DIR/snapshot.json"
SSH_PID=0

cleanup() {
  if [ "$SSH_PID" -gt 0 ] 2>/dev/null; then
    kill -TERM "$SSH_PID" 2>/dev/null || true
    wait "$SSH_PID" 2>/dev/null || true
    SSH_PID=0
  fi
  if [ -n "${STAGING_DIR:-}" ] && [ -d "$STAGING_DIR" ]; then
    rm -f "$STAGING_DIR/snapshot.json"
    rmdir "$STAGING_DIR" 2>/dev/null || true
  fi
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

set -- \
  -o BatchMode=yes \
  -o StrictHostKeyChecking=yes \
  -o ConnectTimeout=12 \
  -o ServerAliveInterval=12 \
  -o ServerAliveCountMax=2
if [ -n "$OMAC_SSH_HOST_NAME" ]; then
  set -- "$@" -o "HostName=$OMAC_SSH_HOST_NAME"
fi
if [ -n "$OMAC_SSH_HOST_KEY_ALIAS" ]; then
  set -- "$@" -o "HostKeyAlias=$OMAC_SSH_HOST_KEY_ALIAS"
fi

REMOTE_COMMAND="/usr/bin/python3 - \
  --jobs-dir $OMAC_ROOT/jobs \
  --controller-name $CONTROLLER_NAME \
  --transfer-glob 'k2_to_omac_v*.json'$DEPENDENT_ARGS \
  --stdout-only"
"$SSH_BIN" "$@" "$OMAC_HOST" "$REMOTE_COMMAND" \
  <"$CAPTURE_SOURCE" >"$SNAPSHOT" &
SSH_PID=$!
if wait "$SSH_PID"; then
  SSH_PID=0
else
  SSH_PID=0
  echo "OMAC read-only liveness capture was unreachable" >&2
  exit 75
fi

"$JQ_BIN" -e --argjson expected_dependent_count "$DEPENDENT_COUNT" '
  .snapshot_version == "remote_job_liveness_snapshot_v1" and
  .status == "captured_read_only_job_liveness" and
  ((.host | type) == "string" and (.host | ascii_downcase | contains("omac"))) and
  (.controller | type) == "object" and
  (.transfer_records | type) == "array" and
  (.transfer_records | length) > 0 and
  (.dependent_records | type) == "array" and
  (.dependent_records | length) == $expected_dependent_count and
  .candidate_audio_hours == 0 and
  .counted_hours == 0 and
  .final_accepted_hours == 0
' "$SNAPSHOT" >/dev/null || {
  echo "OMAC liveness capture failed snapshot validation" >&2
  exit 1
}
for dependent_name in $DEPENDENT_NAMES; do
  dependent_id=${dependent_name%.json}
  "$JQ_BIN" -e --arg dependent_id "$dependent_id" '
    [.dependent_records[] | select(.job.job_id == $dependent_id)] | length == 1
  ' "$SNAPSHOT" >/dev/null || {
    echo "OMAC liveness capture is missing dependent job: $dependent_id" >&2
    exit 1
  }
done

mv "$STAGING_DIR" "$FINAL_DIR"
STAGING_DIR=
trap - EXIT HUP INT TERM
printf 'snapshot=%s/snapshot.json\n' "$FINAL_DIR"
