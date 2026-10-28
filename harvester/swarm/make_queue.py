#!/usr/bin/env python3
"""Decide which discovered videos the swarm should download, in what order. Output feeds `coordinator.py seed`.

usage:  make_queue.py OUT.jsonl --labels channel_labels.csv --candidates FILE [FILE ...]
                      [--exclude IDS.txt ...] [--drop-lang HI] [--min-duration 60] [--max-duration 14400]

* --candidates: discover.py candidates.jsonl (or a CSV with video_id, channel_id, channel, duration_sec).
* --labels: label_channels.py output. A channel's category sets the priority; its title language can drop it.
* --exclude: files with one YouTube id per line that must never be queued again (the HF corpus ids, lists of
  ids already downloaded or rejected elsewhere). Ids the coordinator already knows are skipped by `seed` itself.
* --drop-lang: title languages to leave out (default HI: Hindi-titled channels; repeat to add "mixed" or "?").

Priority (lower downloads first) is PRIORITY below; nothing is dropped for its category, only ordered.
Within a priority, channels with more hours come first and each channel keeps its discovery order.
Every queued video is still checked for a genuine `ne-orig` caption at download time; this only decides order.
"""
import argparse
import collections
import csv
import json
import sys
from pathlib import Path

PRIORITY = {"religious_hindu": 10, "religious_buddhist": 20, "news": 30, "talk_vlog": 30, "kids": 30,
            "education": 30, "other": 30, "film_entertainment": 40, "music": 40, "religious_christian": 50}
DEFAULT_PRIORITY = 35
LANG_PRIORITY = 5  # multilingual round (2026-10-26): ahead of every Nepali category, behind pinned channels


def read_candidates(path: Path):
    if path.suffix == ".jsonl":
        for line in path.open(encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                yield {"id": r.get("video_id") or r.get("id"), "channel_id": r.get("channel_id"),
                       "channel": r.get("channel"), "duration": r.get("duration_sec") or r.get("duration"),
                       "upload_date": r.get("upload_date")}
    else:
        for r in csv.DictReader(path.open(encoding="utf-8")):
            yield {"id": r.get("video_id"), "channel_id": r.get("channel_id"), "channel": r.get("channel"),
                   "duration": r.get("duration_sec"), "upload_date": r.get("upload_date")}


def build(candidates, labels: dict, exclude: set, drop_lang: set, min_dur: float, max_dur: float,
          lang: str | None = None):
    """Return (queue rows sorted by priority, counts of why things were left out). With `lang` (multilingual round)
    every row is that language, category lang:<code>, ahead of all Nepali work; channel labels do not apply."""
    why = collections.Counter()
    by_channel = collections.defaultdict(list)
    seen = set()
    for r in candidates:
        vid = r["id"]
        if not vid or len(vid) != 11 or vid in seen:
            why["duplicate or bad id"] += 1
            continue
        seen.add(vid)
        if vid in exclude:
            why["excluded (HF / already handled)"] += 1
            continue
        lab = None if lang else labels.get(r["channel_id"] or "")
        if lab and lab["title_lang"] in drop_lang:
            why[f"channel titles {lab['title_lang']}"] += 1
            continue
        try:
            dur = float(r["duration"] or 0)
        except ValueError:
            dur = 0.0
        if dur and not (min_dur <= dur <= max_dur):
            why["duration out of range"] += 1
            continue
        cat = f"lang:{lang}" if lang else lab["category"] if lab else "other"
        by_channel[r["channel_id"]].append({"id": vid, "duration": int(dur), "channel_id": r["channel_id"],
                                             "channel": r["channel"], "category": cat, "upload_date": r.get("upload_date"),
                                             "priority": LANG_PRIORITY if lang else PRIORITY.get(cat, DEFAULT_PRIORITY),
                                             **({"lang": lang} if lang else {})})
    channels = sorted(by_channel.values(), key=lambda rows: (rows[0]["priority"], -sum(x["duration"] for x in rows)))
    return [row for rows in channels for row in rows], why


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", type=Path)
    ap.add_argument("--labels", type=Path, help="label_channels.py CSV (required unless --lang)")
    ap.add_argument("--lang", help="multilingual round: queue every candidate as this YouTube language code")
    ap.add_argument("--candidates", type=Path, nargs="+", required=True)
    ap.add_argument("--exclude", type=Path, action="append", default=[])
    ap.add_argument("--drop-lang", action="append", default=None)
    ap.add_argument("--min-duration", type=float, default=60)
    ap.add_argument("--max-duration", type=float, default=4 * 3600)
    a = ap.parse_args()
    if not a.labels and not a.lang:
        ap.error("--labels is required unless --lang is given")
    labels = {r["channel_id"]: r for r in csv.DictReader(a.labels.open(encoding="utf-8"))} if a.labels else {}
    exclude = set()
    for f in a.exclude:
        exclude |= {line.strip() for line in f.open(encoding="utf-8") if line.strip()}
    drop = set(a.drop_lang) if a.drop_lang is not None else {"HI"}
    cands = (r for f in a.candidates for r in read_candidates(f))
    queue, why = build(cands, labels, exclude, drop, a.min_duration, a.max_duration, a.lang)
    with a.out.open("w", encoding="utf-8") as fh:
        for row in queue:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    hours = collections.Counter()
    for row in queue:
        hours[(row["priority"], row["category"])] += row["duration"] / 3600
    print(f"{len(queue)} videos, {sum(hours.values()):.0f} h -> {a.out}   (left out: {dict(why)})")
    for (p, cat), h in sorted(hours.items()):
        print(f"  p{p:<3d} {cat:20s} {h:8.0f} h")
    print(f"next: python3 coordinator.py --db swarm.db seed {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
