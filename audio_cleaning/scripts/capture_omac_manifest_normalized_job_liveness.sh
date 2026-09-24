#!/bin/sh
set -eu

SCRIPT_DIR=$(CDPATH='' cd -- "$(dirname "$0")" && pwd)
CAPTURE_WRAPPER="$SCRIPT_DIR/capture_omac_job_liveness.sh"
CAPTURE_SOURCE="$SCRIPT_DIR/capture_remote_job_liveness.py"
EXPECTED_WRAPPER_SHA256=47dacd70b90d5764817518167a94ec5853ca574cbc29522ed4e219ff5653fa94
EXPECTED_SOURCE_SHA256=77fe46a2c5989c02f011f4ffe4a38f8ddab9a6e3fa126a2a4fbb9ac1ed0e5c60

sha256() {
  shasum -a 256 "$1" | awk '{print $1}'
}

[ "$(sha256 "$CAPTURE_WRAPPER")" = "$EXPECTED_WRAPPER_SHA256" ] || {
  echo "OMAC capture wrapper hash mismatch" >&2
  exit 2
}
[ "$(sha256 "$CAPTURE_SOURCE")" = "$EXPECTED_SOURCE_SHA256" ] || {
  echo "OMAC capture source hash mismatch" >&2
  exit 2
}

export OMAC_CONTROLLER_NAME=k2_to_omac_controller_manifest_normalized_20260724T020820Z.json
export OMAC_DEPENDENT_NAMES="omac_post_transfer_audits_manifest_normalized_20260724T020820Z.json omac_queryable_reproduction_audit_manifest_normalized_20260724T020820Z.json omac_indicvoices_ast_pilot_manifest_normalized_20260724T020820Z.json omac_indicvoices_fingerprint_audit_manifest_normalized_20260724T020820Z.json omac_indicvoices_ast_full_quality_manifest_normalized_20260724T020820Z.json"
exec "$CAPTURE_WRAPPER"
