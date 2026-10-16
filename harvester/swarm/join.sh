#!/bin/sh
# Join the ampixa YouTube download swarm: one gentle worker on this machine's internet connection.
#
#   curl -fsSL https://swarm.ampixa.com/join.sh | sh                 (any machine; no token needed)
#   sh harvester/swarm/join.sh                                         (from a repo checkout)
#
# Joining is open: without SWARM_TOKEN the machine registers itself (one worker per internet connection) and keeps
# the token it is given; re-running reuses it. Optional: SWARM_NAME (a-z 0-9 _ -, else one is generated) and
# SWARM_CONTACT (an email or phone so we can credit you or reach you if something goes wrong).
#
# Linux or macOS, no sudo. Installs yt-dlp + deno (or uses node >= 20 on 32-bit ARM) into your home folder, fetches
# the worker from the coordinator, keeps the token in ~/ampixa-swarm/swarm.env (readable only by you) and adds two
# cron entries: one (re)starts the worker every 10 minutes if it is not running, one delivers the day's harvest to
# the coordinator once a day (submit.py). Re-running this script is safe (it updates in place).
# Optional: SWARM_DIR (default ~/ampixa-swarm), SWARM_COUNTRY (default NP; "" disables the egress check),
#           SWARM_EXTRA (extra worker flags, e.g. "--download-only --min-free-gb 2").
# One machine per internet connection: a second worker on the same connection only gets both blocked sooner.
set -eu
YTDLP_VERSION=2026.08.19
SWARM_URL="${SWARM_URL:-https://swarm.ampixa.com}"
SWARM_TOKEN="${SWARM_TOKEN:-}"
DIR="${SWARM_DIR:-$HOME/ampixa-swarm}"
BIN="$HOME/.local/bin"
COUNTRY="${SWARM_COUNTRY-NP}"
EXTRA="${SWARM_EXTRA:-}"
say() { printf 'join: %s\n' "$*"; }
die() { printf 'join: ERROR: %s\n' "$*" >&2; exit 1; }
# One install per machine: a second folder would register again, take the worker over and strand whatever the
# first folder has kept but not delivered yet.
OTHER=$(crontab -l 2>/dev/null | grep '# ampixa-swarm$' | sed -n 's/^.* cd \([^ ]*\) && .*$/\1/p' | head -1)
if [ -n "$OTHER" ] && [ "$OTHER" != "$DIR" ]; then
    die "this machine already runs the swarm from $OTHER; re-run with SWARM_DIR=$OTHER (or remove that install first)"
fi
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
    Linux-armv7l) f="" ;;  # no prebuilt 32-bit ARM binary: pinned yt-dlp from PyPI in a venv instead
    Darwin-*) f=yt-dlp_macos ;;
    *) die "unsupported platform $(uname -s)-$(uname -m)" ;;
esac
if [ -n "$f" ]; then
    curl -fsSL --retry 3 -o "$BIN/yt-dlp.new" "https://github.com/yt-dlp/yt-dlp/releases/download/$YTDLP_VERSION/$f"
    chmod +x "$BIN/yt-dlp.new" && mv "$BIN/yt-dlp.new" "$BIN/yt-dlp"
else
    "$PY" -m venv "$DIR/venv" || die "need python venv support (Debian/Armbian: sudo apt install python3-venv)"
    "$DIR/venv/bin/pip" install -q "yt-dlp==$YTDLP_VERSION" || die "pip install of yt-dlp failed"
    ln -sf "$DIR/venv/bin/yt-dlp" "$BIN/yt-dlp"
fi
say "yt-dlp: $("$BIN/yt-dlp" --version)"

# yt-dlp needs a JavaScript runtime for YouTube. deno has no 32-bit ARM build: there, node >= 20 is used instead.
if [ "$(uname -m)" = armv7l ]; then
    v=$(node --version 2>/dev/null | sed "s/^v//; s/\..*//")
    [ -n "$v" ] && [ "$v" -ge 20 ] || die "need node >= 20 on 32-bit ARM (Debian/Armbian: sudo apt install nodejs)"
    say "js runtime: node $(node --version)"
else
    if [ ! -x "$HOME/.deno/bin/deno" ] && ! command -v deno >/dev/null 2>&1; then
        curl -fsSL https://deno.land/install.sh | sh -s -- -y >/dev/null 2>&1 || die "deno install failed (https://deno.com)"
    fi
    say "deno: $( ("$HOME/.deno/bin/deno" --version 2>/dev/null || deno --version) | head -1)"
fi

# From a repo checkout (sh harvester/swarm/join.sh) use the files next to this script; when piped through
# curl ($0 is "sh"), fetch them from the coordinator, which serves the same files.
SRC=""
case "$0" in
    *join.sh) SRC=$(cd "$(dirname "$0")" && pwd) ;;
esac
for f in yt_harvest.py keepalive.sh submit.py pack_stage.py; do
    if [ -n "$SRC" ] && [ -f "$SRC/$f" ]; then
        cp "$SRC/$f" "$DIR/$f.new"
    else
        curl -fsSL --retry 3 -o "$DIR/$f.new" "$SWARM_URL/$f" || die "could not fetch $f from $SWARM_URL"
    fi
    mv "$DIR/$f.new" "$DIR/$f"
done
say "worker files from ${SRC:-$SWARM_URL}"
chmod +x "$DIR/keepalive.sh"
for f in yt_harvest.py submit.py pack_stage.py; do
    "$PY" -m py_compile "$DIR/$f" || die "$f does not compile on $PY"
done

# The token is this machine's ID with the coordinator: reuse the one from an earlier join, or register.
if [ -z "$SWARM_TOKEN" ] && [ -f "$DIR/swarm.env" ]; then
    SWARM_TOKEN=$(sed -n "s/^export SWARM_TOKEN=['\"]\{0,1\}\([^'\"]*\)['\"]\{0,1\}\$/\1/p" "$DIR/swarm.env")
fi
if [ -z "$SWARM_TOKEN" ]; then
    say "registering this machine with $SWARM_URL: it will download public YouTube audio that has"
    say "YouTube's Nepali captions, for Ampixa's Nepali speech dataset (see harvester/swarm/README.md)"
    body=$("$PY" -c 'import json, os; print(json.dumps({"name": os.environ.get("SWARM_NAME", ""), "contact": os.environ.get("SWARM_CONTACT", "")}))')
    resp=$(curl -s --retry 3 -X POST -H 'Content-Type: application/json' --data "$body" "$SWARM_URL/register") ||
        die "could not reach $SWARM_URL"
    SWARM_TOKEN=$(printf '%s' "$resp" | "$PY" -c 'import json, sys; print(json.load(sys.stdin).get("token", ""))' 2>/dev/null || true)
    [ -n "$SWARM_TOKEN" ] || die "registration refused: $(printf '%s' "$resp" | "$PY" -c 'import json, sys; print(json.load(sys.stdin).get("error", "?"))' 2>/dev/null || printf '%s' "$resp")"
    say "registered as $(printf '%s' "$resp" | "$PY" -c 'import json, sys; print(json.load(sys.stdin)["name"])')"
fi
# saved at once: if a later step fails, re-running reuses this token instead of registering again
umask 077
cat > "$DIR/swarm.env" <<EOF
export SWARM_URL='$SWARM_URL'
export SWARM_TOKEN='$SWARM_TOKEN'
export PY='$PY'
EOF
umask 022
code=$(curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $SWARM_TOKEN" "$SWARM_URL/whoami")
[ "$code" = 200 ] || die "coordinator rejected this machine's token (HTTP $code); delete $DIR/swarm.env and run again"


RUNPATH="$BIN:\$HOME/.deno/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
ARGS="--root . --target-hours 100000 --daily-cap-hours 150 --workers 1 --base-delay 150 --max-delay 900 --skip-delay 60 --egress-country '$COUNTRY' $EXTRA"
LINE="*/10 * * * * cd $DIR && . ./swarm.env && PATH=$RUNPATH ./keepalive.sh run.log $ARGS # ampixa-swarm"
# Daily delivery at a random minute between 01:00 and 04:59, so volunteers do not all upload at once.
MIN=$(awk 'BEGIN{srand(); print int(rand()*60)}'); HOUR=$(awk 'BEGIN{srand(); print 1+int(rand()*4)}')
SUBMIT="$MIN $HOUR * * * cd $DIR && . ./swarm.env && \$PY submit.py --root . >> submit.log 2>&1 # ampixa-swarm-submit"
command -v crontab >/dev/null 2>&1 ||
    die "crontab is missing (Debian/Ubuntu: sudo apt install cron; Fedora: sudo dnf install cronie; Arch: sudo pacman -S cronie)"
(crontab -l 2>/dev/null | grep -v -e '# ampixa-swarm$' -e '# ampixa-swarm-submit$' || true; echo "$LINE"; echo "$SUBMIT") | crontab -
crontab -l 2>/dev/null | grep -q '# ampixa-swarm$' || die "could not install the cron entries"
say "cron entries installed (restart every 10 minutes; daily delivery at $(printf %02d:%02d "$HOUR" "$MIN"))"

# cron only runs the entries if its service is running: many desktops (Arch, Fedora, Manjaro), WSL and containers
# install crontab without starting the service, and then nothing ever runs. macOS runs cron on demand.
CRON_OK=yes
if [ "$(uname -s)" = Linux ]; then
    if ! pgrep -x cron >/dev/null 2>&1 && ! pgrep -x crond >/dev/null 2>&1 && ! pgrep -f '(^|/)cronie' >/dev/null 2>&1; then
        CRON_OK=no
    fi
fi

# Start the downloader now instead of waiting for cron's next tick; its lock makes the cron start a no-op later.
NOWPATH="$BIN:$HOME/.deno/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"  # RUNPATH, expanded for this shell
# The redirect is on the whole subshell: sh keeps an intermediate shell around for the background job, and if it
# held our stdout, `ssh host 'curl ... | sh'` or `join.sh | tee` would never return.
(cd "$DIR" && . ./swarm.env && PATH="$NOWPATH" nohup sh -c "./keepalive.sh run.log $ARGS" &) >/dev/null 2>&1 </dev/null
say "starting the downloader now..."
i=0; state=""
while [ $i -lt 90 ]; do
    if [ -f "$DIR/run.log" ]; then
        if grep -q "leasing one video at a time" "$DIR/run.log" 2>/dev/null; then state=running; break; fi
        if grep -q "ABORT" "$DIR/run.log" 2>/dev/null; then state=aborted; break; fi
    fi
    sleep 3; i=$((i + 3))
done
case "$state" in
    running) say "the downloader is running and connected to $SWARM_URL. Follow it: tail -f $DIR/run.log" ;;
    aborted) say "WARNING: the downloader stopped at once:"; tail -n 5 "$DIR/run.log" | sed 's/^/    /'
             say "it retries by itself in 6 hours; if the reason above is a VPN, turn it off" ;;
    *)       say "WARNING: the downloader has not connected yet (90 s). Last lines of $DIR/run.log:"
             tail -n 8 "$DIR/run.log" 2>/dev/null | sed 's/^/    /' ;;
esac
if [ "$CRON_OK" = no ]; then
    say "WARNING: no cron service is running on this machine, so the downloader will NOT restart after a reboot"
    say "and the daily delivery will NOT run. Start cron once and it stays on:"
    say "    sudo systemctl enable --now cron      (Debian/Ubuntu)"
    say "    sudo systemctl enable --now cronie    (Fedora, Arch, Manjaro)"
    say "    on WSL: sudo service cron start   (and add it to your WSL startup)"
fi
say "audio lands in $DIR/audio16k (about 11 MB per hour of speech); delivered audio is removed once the"
say "coordinator confirms it. Pause: comment out the two '# ampixa-swarm' lines in crontab -e."
