#!/usr/bin/env python3
"""Re-rank the coordinator queue by each channel's ne-orig track record. Run hourly from cron.

usage: reprioritize.py swarm.db [--dry-run]
priority = category*10 + tier (proven 0, untried 1, weak 2); channels whose smoothed keep rate is below POOR go to
800+category, after every category's untried channels (those keep ~28%); channels with no kept video out of >= 8
tried go to 900+category at the very end. "kept" = status ok; "tried" = ok + wrong_lang (wrong_lang includes no-ne-orig).
Category order stays (Hindu devotional first, Christian last); within it, channels that keep delivering go first.
The keep rate is taken over each channel's last WINDOW tried videos in queue order, not its lifetime: many channels
caption only their newer uploads, so a good start says nothing about the older half still queued (2026-10-17).
Without this the queue drifts into untried channels as proven ones run out and yield drops by half (2026-10-10).
"""
import collections
import sqlite3
import sys

from coordinator import MIN_UPLOAD

WINDOW = 20  # recent tries per channel that decide its tier
POOR = 0.2  # 2026-10-16: weak Hindu channels at 2-5% ate a whole morning ahead of untried Buddhist/other channels

# "pinned" = channels asked for by name (e.g. CR7 Horaa streams for turn-taking, 2026-10-10): ahead of everything.
CATEGORY_PRIORITY = {"pinned": 0, "religious_hindu": 10, "religious_buddhist": 20, "news": 30, "talk_vlog": 30, "kids": 30,
                     "education": 30, "other": 30, "film_entertainment": 40, "music": 40, "religious_christian": 50}
LANG_BASE = 5  # multilingual round "lang:<code>" categories (make_queue.LANG_PRIORITY): ahead of all Nepali work


def main() -> int:
    db, dry = sys.argv[1], "--dry-run" in sys.argv
    c = sqlite3.connect(db, timeout=60, isolation_level=None)
    good, bad = collections.Counter(), collections.Counter()  # lifetime: only "dead" (never kept one) uses these
    recent = collections.defaultdict(list)                       # newest-in-queue-order first
    # tries on pre-MIN_UPLOAD uploads say nothing about the channel (those never had ne-orig) and are never leased
    # again, so they would only drag a channel whose new uploads are captioned into poor/dead
    for ch, st in c.execute("SELECT channel_id, status FROM videos WHERE channel_id IS NOT NULL "
                            "AND status IN ('ok','wrong_lang') AND "
                            "(lang IS NOT NULL OR upload_date IS NULL OR upload_date >= ?) "
                            "ORDER BY channel_id, seq DESC", (MIN_UPLOAD,)):
        (good if st == "ok" else bad)[ch] += 1
        if len(recent[ch]) < WINDOW:
            recent[ch].append(st == "ok")
    changes, tiers = [], collections.Counter()
    for vid, ch, cat, old in c.execute("SELECT id, channel_id, category, priority FROM videos WHERE status='queued'").fetchall():
        base = LANG_BASE if (cat or "").startswith("lang:") else CATEGORY_PRIORITY.get(cat or "other", 35)
        g, b = good[ch], bad[ch]
        rate = (sum(recent[ch]) + 1) / (len(recent[ch]) + 3)
        if g + b == 0:
            tier, p = "untried", base * 10 + 1
        elif g == 0 and g + b >= 8:
            tier, p = "dead", 900 + base
        elif rate >= 0.5:
            tier, p = "proven", base * 10
        elif rate < POOR:
            tier, p = "poor", 800 + base
        else:
            tier, p = "weak", base * 10 + 2
        tiers[tier] += 1
        if p != old:
            changes.append((p, vid))
    if not dry and changes:
        c.execute("BEGIN IMMEDIATE")
        c.executemany("UPDATE videos SET priority=? WHERE id=? AND status='queued'", changes)
        c.execute("COMMIT")
    print(f"queued by tier: {dict(tiers)} | priority changes: {len(changes)}{' (dry run)' if dry else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
