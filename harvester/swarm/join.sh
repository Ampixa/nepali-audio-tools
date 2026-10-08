#!/bin/sh
# Join the ampixa YouTube download swarm: one gentle worker on this machine's internet connection.
#
#   curl -fsSL "$SWARM_URL/join.sh" | SWARM_URL=https://... SWARM_TOKEN=... sh     (any machine)
#   SWARM_URL=https://... SWARM_TOKEN=... sh harvester/swarm/join.sh            (from a repo checkout)
#
# Linux or macOS, no sudo. Installs yt-dlp + deno into your home folder, fetches the worker from the coordinator,
# keeps the token in ~/ampixa-swarm/swarm.env (readable only by you), and adds a cron entry that (re)starts the
# worker every 10 minutes if it is not running. Re-running this script is safe (it updates in place).
# Optional: SWARM_DIR (default ~/ampixa-swarm), SWARM_COUNTRY (default NP; "" disables the egress check),
#           SWARM_EXTRA (extra worker flags, e.g. "--download-only --min-free-gb 2").
# One machine per internet connection: a second worker on the same connection only gets both blocked sooner.
set -eu
YTDLP_VERSION=2026.08.19
: "${SWARM_URL:?set SWARM_URL}"
: "${SWARM_TOKEN:?set SWARM_TOKEN}"
DIR="${SWARM_DIR:-$HOME/ampixa-swarm}"
BIN="$HOME/.local/bin"
COUNTRY="${SWARM_COUNTRY-NP}"
EXTRA="${SWARM_EXTRA:-}"
say() { printf 'join: %s\n' "$*"; }
die() { printf 'join: ERROR: %s\n' "$*" >&2; exit 1; }
mkdir -p "$DIR" "$BIN"

PY=""
for c in python3.14 python3.13 python3.12 python3.11 python3.10 python3.9 python3; do
    p=$(command -v "$c" 2>/dev/null || true)
    [ -z "$p" ] && [ -x "/opt/homebrew/bin/$c" ] && p="/opt/homebrew/bin/$c"
    if [ -n "$p" ] && "$p" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' 2>/dev/null; then
        PY="$p"; break
    fi
done
[ -n "$PY" ] || die "need Python 3.9 or newer (https://www.python.org/downloads/)"
say "python: $PY ($("$PY" --version 2>&1))"

case "$EXTRA" in
    *--download-only*) say "download-only worker: ffmpeg not needed here" ;;
    *) command -v ffmpeg >/dev/null 2>&1 && command -v ffprobe >/dev/null 2>&1 || [ -x /opt/homebrew/bin/ffmpeg ] ||
           die "need ffmpeg + ffprobe (Debian/Ubuntu: sudo apt install ffmpeg; macOS: brew install ffmpeg)" ;;
esac

case "$(uname -s)-$(uname -m)" in
    Linux-x86_64) f=yt-dlp_linux ;;
    Linux-aarch64|Linux-arm64) f=yt-dlp_linux_aarch64 ;;
    Darwin-*) f=yt-dlp_macos ;;
    *) die "unsupported platform $(uname -s)-$(uname -m)" ;;
esac
curl -fsSL --retry 3 -o "$BIN/yt-dlp.new" "https://github.com/yt-dlp/yt-dlp/releases/download/$YTDLP_VERSION/$f"
chmod +x "$BIN/yt-dlp.new" && mv "$BIN/yt-dlp.new" "$BIN/yt-dlp"
say "yt-dlp: $("$BIN/yt-dlp" --version)"

if [ ! -x "$HOME/.deno/bin/deno" ] && ! command -v deno >/dev/null 2>&1; then
    curl -fsSL https://deno.land/install.sh | sh -s -- -y >/dev/null 2>&1 || die "deno install failed (https://deno.com)"
fi
say "deno: $( ("$HOME/.deno/bin/deno" --version 2>/dev/null || deno --version) | head -1)"

# From a repo checkout (sh harvester/swarm/join.sh) use the files next to this script; when piped through
# curl ($0 is "sh"), fetch them from the coordinator, which serves the same files.
SRC=""
case "$0" in
    *join.sh) SRC=$(cd "$(dirname "$0")" && pwd) ;;
esac
for f in yt_harvest.py keepalive.sh; do
    if [ -n "$SRC" ] && [ -f "$SRC/$f" ]; then
        cp "$SRC/$f" "$DIR/$f.new"
    else
        curl -fsSL --retry 3 -o "$DIR/$f.new" "$SWARM_URL/$f" || die "could not fetch $f from $SWARM_URL"
    fi
    mv "$DIR/$f.new" "$DIR/$f"
done
say "worker files from ${SRC:-$SWARM_URL}"
chmod +x "$DIR/keepalive.sh"
"$PY" -m py_compile "$DIR/yt_harvest.py" || die "worker code does not compile on $PY"

code=$(curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $SWARM_TOKEN" "$SWARM_URL/status")
[ "$code" = 200 ] || die "coordinator rejected this token (HTTP $code); ask for a new one"

umask 077
cat > "$DIR/swarm.env" <<EOF
export SWARM_URL='$SWARM_URL'
export SWARM_TOKEN='$SWARM_TOKEN'
export PY='$PY'
EOF
umask 022

LINE="*/10 * * * * cd $DIR && . ./swarm.env && PATH=$BIN:\$HOME/.deno/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin ./keepalive.sh run.log --root . --target-hours 100000 --daily-cap-hours 150 --workers 1 --base-delay 150 --max-delay 900 --skip-delay 60 --egress-country '$COUNTRY' $EXTRA # ampixa-swarm"
(crontab -l 2>/dev/null | grep -v '# ampixa-swarm$' || true; echo "$LINE") | crontab -
say "cron installed; the worker starts within 10 minutes. Log: $DIR/run.log"
say "audio lands in $DIR/audio16k (about 10 MB per hour of speech)"
