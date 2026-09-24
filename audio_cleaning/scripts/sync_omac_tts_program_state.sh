#!/bin/sh
set -eu

REPO_ROOT=${REPO_ROOT:-"$(CDPATH= cd -- "$(dirname "$0")/../.." && pwd)"}
SHARED_ROOT=${SHARED_AUDIO_CLEANING_ROOT:-"$(CDPATH= cd -- "$REPO_ROOT/../audio_cleaning" && pwd)"}
CATALOG="$SHARED_ROOT/catalog"
OMAC_HOST=${OMAC_HOST:-omac}
OMAC_ROOT=${OMAC_NEPALI_TTS_ROOT:-"nepali_tts_10000h"}
CONTROLLER_NAME=${OMAC_CONTROLLER_NAME:-"k2_to_omac_controller_20260715.json"}
POST_TRANSFER_NAME=${OMAC_POST_TRANSFER_NAME:-"omac_post_transfer_audits_20260715.json"}
CONTRACT_AUDIT_NAME=${OMAC_CONTRACT_AUDIT_NAME:-"omac_queryable_reproduction_audit_20260715.json"}
AST_PILOT_NAME=${OMAC_AST_PILOT_NAME:-"omac_indicvoices_ast_pilot_20260715.json"}
FINGERPRINT_AUDIT_NAME=${OMAC_FINGERPRINT_AUDIT_NAME:-"omac_indicvoices_fingerprint_audit_20260715.json"}
CONTROLLER_LOCAL="$CATALOG/$CONTROLLER_NAME"

mkdir -p "$CATALOG"
rsync -a "$OMAC_HOST:$OMAC_ROOT/jobs/$CONTROLLER_NAME" "$CONTROLLER_LOCAL"
rsync -a \
  "$OMAC_HOST:$OMAC_ROOT/jobs/$POST_TRANSFER_NAME" \
  "$OMAC_HOST:$OMAC_ROOT/jobs/$CONTRACT_AUDIT_NAME" \
  "$OMAC_HOST:$OMAC_ROOT/jobs/$AST_PILOT_NAME" \
  "$OMAC_HOST:$OMAC_ROOT/jobs/$FINGERPRINT_AUDIT_NAME" \
  "$CATALOG/"

current_job=$(jq -r '.current_job // ""' "$CONTROLLER_LOCAL")
if [ -z "$current_job" ]; then
  current_job=$(ssh "$OMAC_HOST" \
    "ls -1t \"\$HOME/$OMAC_ROOT/jobs\"/k2_to_omac_v*.json 2>/dev/null | head -n 1")
fi
[ -n "$current_job" ] || {
  echo "no current or historical transfer child is available" >&2
  exit 1
}

current_name=$(basename "$current_job")
current_local="$CATALOG/$current_name"
rsync -a "$OMAC_HOST:$current_job" "$current_local"

TRANSFER_JOB_RECORD="$current_local" \
  "$REPO_ROOT/audio_cleaning/scripts/refresh_tts_program_checkpoint.sh" >/dev/null

printf 'controller=%s\n' "$CONTROLLER_LOCAL"
printf 'transfer_job=%s\n' "$current_local"
printf 'checkpoint=%s\n' "$CATALOG/nepali_tts_10000h_checkpoint_20260715.json"
