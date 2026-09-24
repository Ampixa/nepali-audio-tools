#!/bin/sh
set -eu

ROOT=${NEPALI_TTS_ROOT:-"$HOME/nepali_tts_10000h"}
SOURCE_ID=${SOURCE_ID:?SOURCE_ID is required}
SOURCE_URL=${SOURCE_URL:?SOURCE_URL is required}
SOURCE_EVIDENCE_URL=${SOURCE_EVIDENCE_URL:?SOURCE_EVIDENCE_URL is required}
SOURCE_LICENSE=${SOURCE_LICENSE:?SOURCE_LICENSE is required}
RIGHTS_STATUS=${RIGHTS_STATUS:?RIGHTS_STATUS is required}
DESTINATION=${DESTINATION:?DESTINATION is required}
BW_LIMIT=${DOWNLOAD_BW_LIMIT:-"1024K"}
JOB_ID=${JOB_ID:-"retrieve_${SOURCE_ID}_$(date -u +%Y%m%dT%H%M%SZ)"}
JOB_PATH="$ROOT/jobs/$JOB_ID.json"
LOG_PATH="$ROOT/logs/$JOB_ID.log"
PART_PATH="$DESTINATION.part"
STARTED_AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)

case "$RIGHTS_STATUS" in
  redistributable|research_only) ;;
  *)
    echo "archive retrieval is blocked for rights status: $RIGHTS_STATUS" >&2
    exit 2
    ;;
esac

mkdir -p "$ROOT/jobs" "$ROOT/logs" "$(dirname "$DESTINATION")"

write_state() {
  status=$1
  message=$2
  updated_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  jq -n \
    --arg job_id "$JOB_ID" \
    --arg status "$status" \
    --arg message "$message" \
    --arg host "$(hostname)" \
    --arg source_id "$SOURCE_ID" \
    --arg source_url "$SOURCE_URL" \
    --arg source_evidence_url "$SOURCE_EVIDENCE_URL" \
    --arg license "$SOURCE_LICENSE" \
    --arg rights_status "$RIGHTS_STATUS" \
    --arg destination "$DESTINATION" \
    --arg bandwidth_limit "$BW_LIMIT" \
    --arg started_at "$STARTED_AT" \
    --arg updated_at "$updated_at" \
    --arg log "$LOG_PATH" \
    --argjson pid "$$" \
    '{
      job_id: $job_id,
      kind: "canonical_source_archive_retrieval",
      status: $status,
      message: $message,
      host: $host,
      pid: $pid,
      source_id: $source_id,
      source_url: $source_url,
      source_evidence_url: $source_evidence_url,
      license: $license,
      rights_status: $rights_status,
      destination: $destination,
      bandwidth_limit: $bandwidth_limit,
      started_at: $started_at,
      updated_at: $updated_at,
      log: $log,
      counted_hours: 0.0,
      counting_rule: "Retrieved bytes do not imply corpus acceptance."
    }' >"$JOB_PATH.tmp"
  mv "$JOB_PATH.tmp" "$JOB_PATH"
}

fail() {
  message=$1
  printf '[%s] ERROR: %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$message"
  write_state "failed" "$message"
  exit 1
}

: >"$LOG_PATH"
exec >>"$LOG_PATH" 2>&1
write_state "running" "Downloading a canonical source archive with resume enabled."

if [ ! -f "$DESTINATION" ]; then
  if ! /usr/bin/nice -n 19 /usr/bin/curl \
    --fail \
    --location \
    --continue-at - \
    --limit-rate "$BW_LIMIT" \
    --retry 20 \
    --retry-delay 30 \
    --retry-all-errors \
    --output "$PART_PATH" \
    "$SOURCE_URL"
  then
    fail "source archive download failed"
  fi
  mv "$PART_PATH" "$DESTINATION"
fi

[ -s "$DESTINATION" ] || fail "retrieved archive is empty"
archive_bytes=$(stat -f %z "$DESTINATION")
archive_sha256=$(shasum -a 256 "$DESTINATION" | awk '{print $1}')
finished_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)
write_state "complete" "Canonical archive bytes retrieved and hashed; extraction and acceptance remain pending."
jq \
  --arg finished_at "$finished_at" \
  --arg archive_sha256 "$archive_sha256" \
  --arg upstream_checksum_status "not_provided_by_source_page" \
  --argjson archive_bytes "$archive_bytes" \
  '. + {
    finished_at: $finished_at,
    archive_bytes: $archive_bytes,
    archive_sha256: $archive_sha256,
    upstream_checksum_status: $upstream_checksum_status,
    extraction_status: "not_started",
    acceptance_status: "not_evaluated"
  }' "$JOB_PATH" >"$JOB_PATH.tmp"
mv "$JOB_PATH.tmp" "$JOB_PATH"

printf '[%s] retrieved %s bytes with SHA-256 %s\n' "$finished_at" "$archive_bytes" "$archive_sha256"
