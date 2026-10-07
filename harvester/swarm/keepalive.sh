#!/bin/sh
# Run from cron every 10 min: start the harvester unless it is already running.
#   keepalive.sh <log file> <yt_harvest.py args...>      (paths relative to this script's folder)
# - Already running: the live harvester holds .harvest.lock, so `flock -n` exits at once. No pgrep.
# - Reboot / power cut / crash: the next cron tick starts it; it resumes from its state file.
# - Stopped itself on bot checks (ABORT): leave it alone for 6 h instead of restarting into the block.
cd "$(dirname "$0")" || exit 1
LOG=$1
shift
if tail -n 30 "$LOG" 2>/dev/null | grep -q ABORT && [ -n "$(find "$LOG" -mmin -360 2>/dev/null)" ]; then
    exit 0
fi
PY=${PY:-python3}
if command -v flock >/dev/null 2>&1; then
    exec flock -n .harvest.lock "$PY" -u yt_harvest.py "$@" >> "$LOG" 2>&1 < /dev/null
fi
# macOS has no flock(1): take the same lock with fcntl, keep the fd open across exec, become the harvester.
exec "$PY" -c 'import fcntl, os, sys
f = open(".harvest.lock", "w")
try:
    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    sys.exit(0)  # already running
os.set_inheritable(f.fileno(), True)
os.execvp(sys.argv[1], sys.argv[1:])' "$PY" -u yt_harvest.py "$@" >> "$LOG" 2>&1 < /dev/null
