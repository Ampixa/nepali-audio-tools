#!/bin/sh
set -eu

ROOT=${NEPALI_TTS_ROOT:-"$HOME/nepali_tts_10000h"}
CONTROL=${OMAC_CONTROL_ROOT:-"$ROOT/control/audio_cleaning/scripts"}
SOURCE_HOST=${K2_SOURCE_HOST:-"k2@192.168.10.30"}
SSH_KEY=${K2_SSH_KEY:-"$HOME/.ssh/id_ed25519_k2_transfer"}
BUNDLE_VERSION=${BUNDLED_RSYNC_VERSION:-3.4.1}
BUNDLE_ROOT=${BUNDLED_RSYNC_DESTINATION:-"$ROOT/tools/rsync-$BUNDLE_VERSION"}
LAUNCHER_SOURCE=${BUNDLED_RSYNC_LAUNCHER_SOURCE:-"$CONTROL/run_bundled_rsync.sh"}
RECEIPT=${BUNDLED_RSYNC_RECEIPT:-"$ROOT/checkpoints/omac_bundled_rsync_$BUNDLE_VERSION.json"}
SCP_BIN=${SCP_BIN:-/usr/bin/scp}

case "$(hostname)" in
  *omac*|*Omac*) ;;
  *) echo "bundled rsync staging is restricted to the OMAC worker" >&2; exit 2 ;;
esac

[ "$BUNDLE_VERSION" = "3.4.1" ] || {
  echo "unsupported bundled rsync version: $BUNDLE_VERSION" >&2
  exit 2
}
[ -r "$SSH_KEY" ] || {
  echo "transfer SSH key is not readable: $SSH_KEY" >&2
  exit 2
}
[ -r "$LAUNCHER_SOURCE" ] || {
  echo "bundled rsync launcher is not readable: $LAUNCHER_SOURCE" >&2
  exit 2
}
[ -x "$SCP_BIN" ] || {
  echo "scp executable is unavailable: $SCP_BIN" >&2
  exit 2
}
[ ! -e "$BUNDLE_ROOT" ] || {
  echo "bundled rsync destination already exists: $BUNDLE_ROOT" >&2
  exit 2
}

PARENT=$(dirname "$BUNDLE_ROOT")
STAGING="$PARENT/.rsync-$BUNDLE_VERSION.$$"
mkdir -p "$STAGING/bin" "$STAGING/lib" "$(dirname "$RECEIPT")"

cleanup() {
  if [ -n "${STAGING:-}" ] && [ -d "$STAGING" ]; then
    rm -rf "$STAGING"
  fi
}
trap cleanup EXIT HUP INT TERM

copy_and_verify() {
  remote_path=$1
  local_path=$2
  expected_sha256=$3
  "$SCP_BIN" \
    -q \
    -i "$SSH_KEY" \
    -o IdentitiesOnly=yes \
    -o BatchMode=yes \
    -o StrictHostKeyChecking=yes \
    -o ConnectTimeout=15 \
    "$SOURCE_HOST:$remote_path" \
    "$local_path"
  actual_sha256=$(shasum -a 256 "$local_path" | awk '{print $1}')
  [ "$actual_sha256" = "$expected_sha256" ] || {
    echo "hash mismatch for staged runtime object: $remote_path" >&2
    exit 2
  }
}

copy_and_verify \
  /opt/homebrew/bin/rsync \
  "$STAGING/bin/rsync" \
  081f2a871f6b49e0ff91860c9721b795748044d13b5c6bfb05669c079ff3599e
copy_and_verify \
  /opt/homebrew/opt/popt/lib/libpopt.0.dylib \
  "$STAGING/lib/libpopt.0.dylib" \
  4ee882a72276204ba41b97167c7fc71e1de0f8d2879d4493813ca0c8f705388b
copy_and_verify \
  /opt/homebrew/opt/lz4/lib/liblz4.1.dylib \
  "$STAGING/lib/liblz4.1.dylib" \
  db6063b0815362b2152012e549797ca86e7bbd00c080f3e6dd642334f838bb01
copy_and_verify \
  /opt/homebrew/opt/zstd/lib/libzstd.1.dylib \
  "$STAGING/lib/libzstd.1.dylib" \
  a4cd4e3c8453bb4fdcc2f85ce6f6e0574af97ec8b8c020f5e4f962cf90ad0c3e
copy_and_verify \
  /opt/homebrew/opt/xxhash/lib/libxxhash.0.dylib \
  "$STAGING/lib/libxxhash.0.dylib" \
  1a513e2dbbfdfbd5db521b7e03f3f9723468cb8bbb9a351fa5e7a56a549387e7
copy_and_verify \
  /opt/homebrew/opt/openssl@3/lib/libcrypto.3.dylib \
  "$STAGING/lib/libcrypto.3.dylib" \
  8b439b7eec5b772b2978bf8210808069d9a8ff88b2c113741815b19bc633a2ff

cp "$LAUNCHER_SOURCE" "$STAGING/run_rsync.sh"
chmod 0755 "$STAGING/bin/rsync" "$STAGING/run_rsync.sh"

VERSION_OUTPUT=$("$STAGING/run_rsync.sh" --version)
printf '%s\n' "$VERSION_OUTPUT" | grep -F 'rsync  version 3.4.1  protocol version 32' >/dev/null || {
  echo "staged rsync runtime did not report the expected version" >&2
  exit 2
}

mv "$STAGING" "$BUNDLE_ROOT"
STAGING=

INSTALLED_AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)
LAUNCHER_SHA256=$(shasum -a 256 "$BUNDLE_ROOT/run_rsync.sh" | awk '{print $1}')
jq -n \
  --arg installed_at "$INSTALLED_AT" \
  --arg source_host "$SOURCE_HOST" \
  --arg bundle_root "$BUNDLE_ROOT" \
  --arg launcher "$BUNDLE_ROOT/run_rsync.sh" \
  --arg launcher_sha256 "$LAUNCHER_SHA256" \
  '{
    receipt_version: "omac_bundled_rsync_runtime_v1",
    status: "verified_ready",
    installed_at: $installed_at,
    source_host: $source_host,
    bundle_root: $bundle_root,
    launcher: $launcher,
    launcher_sha256: $launcher_sha256,
    rsync_version: "3.4.1",
    protocol_version: 32,
    architecture: "arm64",
    files: [
      {path: "bin/rsync", sha256: "081f2a871f6b49e0ff91860c9721b795748044d13b5c6bfb05669c079ff3599e"},
      {path: "lib/libpopt.0.dylib", sha256: "4ee882a72276204ba41b97167c7fc71e1de0f8d2879d4493813ca0c8f705388b"},
      {path: "lib/liblz4.1.dylib", sha256: "db6063b0815362b2152012e549797ca86e7bbd00c080f3e6dd642334f838bb01"},
      {path: "lib/libzstd.1.dylib", sha256: "a4cd4e3c8453bb4fdcc2f85ce6f6e0574af97ec8b8c020f5e4f962cf90ad0c3e"},
      {path: "lib/libxxhash.0.dylib", sha256: "1a513e2dbbfdfbd5db521b7e03f3f9723468cb8bbb9a351fa5e7a56a549387e7"},
      {path: "lib/libcrypto.3.dylib", sha256: "8b439b7eec5b772b2978bf8210808069d9a8ff88b2c113741815b19bc633a2ff"}
    ],
    smoke_check: {
      command: "run_rsync.sh --version",
      passed: true
    },
    candidate_audio_hours: 0.0,
    counted_hours: 0.0,
    final_accepted_hours: 0.0,
    counting_rule: "Runtime staging does not count corpus hours."
  }' >"$RECEIPT.tmp"
mv "$RECEIPT.tmp" "$RECEIPT"

trap - EXIT HUP INT TERM
printf '%s\n' "$RECEIPT"
