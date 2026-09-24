#!/bin/sh
set -eu

SCRIPT_DIR=$(CDPATH='' cd -- "$(dirname "$0")" && pwd)
BUNDLE_ROOT=${BUNDLED_RSYNC_ROOT:-"$SCRIPT_DIR"}
RSYNC_BIN="$BUNDLE_ROOT/bin/rsync"
LIB_DIR="$BUNDLE_ROOT/lib"

[ -x "$RSYNC_BIN" ] || {
  echo "bundled rsync executable is unavailable: $RSYNC_BIN" >&2
  exit 2
}
[ -d "$LIB_DIR" ] || {
  echo "bundled rsync library directory is unavailable: $LIB_DIR" >&2
  exit 2
}

if [ -n "${DYLD_LIBRARY_PATH:-}" ]; then
  DYLD_LIBRARY_PATH="$LIB_DIR:$DYLD_LIBRARY_PATH"
else
  DYLD_LIBRARY_PATH="$LIB_DIR"
fi
export DYLD_LIBRARY_PATH

exec "$RSYNC_BIN" "$@"
