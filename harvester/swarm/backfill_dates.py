#!/usr/bin/env python3
"""Fill videos.upload_date for queued videos by re-listing their channels (flat listing, one paced request per page).

usage: backfill_dates.py swarm.db [--state backfill_dates.state] [--limit N] [--pause 15]
Run on the coordinator (EC2), not on a harvesting machine: listings are cheap but still count against an IP.
Channels are taken most-important first (lowest queued priority). A channel is listed once (its id goes into the
state file even when nothing matched, e.g. videos that came from search and are not on its /videos tab); undated
videos stay NULL, and the coordinator still leases those. Stops at the first YouTube block signal.
"""
import argparse
import json
import random
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

from coordinator import MIN_UPLOAD

LINE = re.compile(r"^([A-Za-z0-9_-]{11}) (\d{8})$")
BLOCK_HINTS = ("sign in to confirm", "confirm you're not a bot", "http error 429", "too many requests")


def parse(out: str) -> dict[str, str]:
    """yt-dlp --print '%(id)s %(upload_date)s' output -> {id: YYYYMMDD}; undated ('NA') and warning lines dropped."""
    return {m[1]: m[2] for m in (LINE.match(line.strip()) for line in out.splitlines()) if m}


def list_channel(ytdlp: str, channel_id: str) -> tuple[dict[str, str], str]:
    p = subprocess.run([ytdlp, "--ignore-config", "--flat-playlist", "--extractor-args", "youtubetab:approximate_date",
                        "--print", "%(id)s %(upload_date)s", f"https://www.youtube.com/channel/{channel_id}/videos"],
                       capture_output=True, text=True, timeout=600)
    return parse(p.stdout), (p.stderr or "")[-400:]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("db")
    ap.add_argument("--state", default="backfill_dates.state")
    ap.add_argument("--limit", type=int, default=0, help="stop after N channels (0 = all)")
    ap.add_argument("--pause", type=float, default=15.0, help="mean seconds between channels")
    a = ap.parse_args()
    ytdlp = shutil.which("yt-dlp") or str(Path.home() / ".local/bin/yt-dlp")
    state = Path(a.state)
    done = set(json.loads(state.read_text())) if state.exists() else set()
    c = sqlite3.connect(a.db, timeout=60, isolation_level=None)
    if "upload_date" not in {r[1] for r in c.execute("PRAGMA table_info(videos)")}:
        print("videos.upload_date is missing: restart the coordinator (it adds the column) first", file=sys.stderr)
        return 2
    todo = [ch for ch, in c.execute("SELECT channel_id FROM videos WHERE status='queued' AND upload_date IS NULL "
                                    "AND channel_id IS NOT NULL GROUP BY channel_id ORDER BY MIN(priority), MIN(seq)")
            if ch not in done]
    print(f"{len(todo)} channels to list ({len(done)} done earlier)", flush=True)
    for i, ch in enumerate(todo[:a.limit or None]):
        try:
            dates, err = list_channel(ytdlp, ch)
        except subprocess.TimeoutExpired:
            print(f"[{i + 1}] {ch}: listing timed out, skipped for now", flush=True)
            continue
        if not dates and any(h in err.lower() for h in BLOCK_HINTS):
            print(f"[{i + 1}] {ch}: YouTube block signal, stopping: {err.strip()[-200:]}", flush=True)
            return 3
        c.execute("BEGIN IMMEDIATE")
        n = sum(c.execute("UPDATE videos SET upload_date=? WHERE id=? AND upload_date IS NULL", (d, v)).rowcount
                for v, d in dates.items())
        c.execute("COMMIT")
        old = c.execute("SELECT COUNT(*) FROM videos WHERE channel_id=? AND status='queued' AND upload_date < ?",
                        (ch, MIN_UPLOAD)).fetchone()[0]
        print(f"[{i + 1}/{len(todo)}] {ch}: listed {len(dates)}, dated {n}, queued pre-2025 {old}", flush=True)
        done.add(ch)
        tmp = state.with_suffix(".tmp")
        tmp.write_text(json.dumps(sorted(done)))
        tmp.replace(state)
        time.sleep(random.uniform(0.5, 1.5) * a.pause)
    return 0


if __name__ == "__main__":
    sys.exit(main())
