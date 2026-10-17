#!/usr/bin/env python3
"""Discover NEW Nepali YouTube videos (flat listings only: cheap on YouTube's rate limits).

usage: discover.py OUT_DIR EXCLUDE_IDS_FILE [--channels CHANNELS.jsonl] [--child-searches N] [--per-channel N]
Lanes
  channel  : uploads of channels we already know yield ne-orig captions (CHANNELS.jsonl rows: channel_id, channel, neorig_rate, our_hours)
  child    : searches aimed at CHILDREN SPEAKING (contests, school programmes, kids talent/interviews/vlogs)
  child_ch : uploads of channels that the child searches surfaced repeatedly
Every candidate row carries its channel (id + name), title, duration, the lane and the query that found it.
Videos in EXCLUDE_IDS_FILE (everything we already have or used) are never emitted; each id is emitted once.
Caption availability is NOT checked here (that needs a full per-video request); volunteers check ne-orig at download time.
Outputs (appends, resumable): OUT_DIR/candidates.jsonl, OUT_DIR/discover_state.json, OUT_DIR/discover.log
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import random
import re
import sys
import time
from pathlib import Path

import yt_dlp

CHILD_QUERIES = [
    # contests / school
    "वक्तृत्वकला प्रतियोगिता विद्यालय", "वक्तृत्वकला प्रतियोगिता कक्षा", "हाजिरीजवाफ प्रतियोगिता विद्यालय",
    "बाल वक्तृत्वकला", "कविता वाचन प्रतियोगिता बालबालिका", "school speech competition nepali",
    "nepali quiz contest school students", "विद्यार्थी अन्तर्वार्ता", "school assembly nepali students speech",
    "बाल दिवस कार्यक्रम विद्यार्थी", "बाल क्लब कार्यक्रम", "बाल संसद नेपाल",
    # kids talking / interviews / vlogs
    "nepali kids interview", "नानीहरूसँग अन्तर्वार्ता", "सानो बच्चाको कुरा", "बच्चाले भनेको कुरा", "nepali kid vlog",
    "nepali small kids talking", "nepali child talent interview", "cute nepali kid talking", "बालबालिकासँग कुराकानी",
    "kids reaction nepali", "nepali child comedy", "nepali kids funny video talking",
    # shows with child contestants / actors
    "nepal idol junior", "voice of nepal kids interview", "nepal got talent kids", "kids talent show nepal",
    "बाल कार्यक्रम टेलिभिजन", "बाल टेलिफिल्म", "nepali kids short film", "nepali kids serial episode",
    "बाल नाटक", "nepali children drama school", "बालबालिकाको नाटक",
    # regional / language variety
    "maithili bal karyakram", "bhojpuri nepali bal karyakram", "tharu bal karyakram", "newari kids",
    # user-requested creators / formats (2026-09-28)
    "sachin pariyar", "sachin pariyar vlog", "nani babu stories", "नानी बाबु", "नानी बाबु कथा",
    "बाल कथा नेपाली", "nepali kids story", "nepali bedtime story children", "नानीबाबुको कथा",
]
CHILD_TITLE_RE = re.compile(r"(बाल|बालबालिका|नानी|बच्चा|विद्यार्थी|विद्यालय|वक्तृत्व|हाजिरीजवाफ|kid|kids|child|children|junior|school|student|baby|chhora|chhori)", re.I)
RELIGIOUS_QUERIES = [
    # user-requested creator (2026-10-02) and the long-form monologue formats like hers
    "radhika dasi", "radhika dasi pravachan", "radhika dasi bhagwat katha", "राधिका दासी", "राधिका दासी प्रवचन",
    # Hindu discourse: katha / pravachan / satsang
    "श्रीमद्भागवत कथा नेपाली", "भागवत कथा", "भागवत महापुराण कथा", "bhagwat katha nepali", "राम कथा नेपाली",
    "शिव पुराण कथा", "देवी भागवत कथा", "गीता प्रवचन", "गीता ज्ञान नेपाली", "धार्मिक प्रवचन", "आध्यात्मिक प्रवचन",
    "nepali pravachan", "सत्सङ्ग प्रवचन", "स्वामी प्रवचन", "कृष्ण कथा प्रवचन", "हरे कृष्ण प्रवचन नेपाली",
    "iskcon nepal lecture", "krishna pranami nepal pravachan", "जीवन दर्शन प्रवचन", "ओशो प्रवचन नेपाली",
    # Buddhist dharma talks and Christian sermons in Nepali
    "बुद्ध धर्म प्रवचन", "धर्म देशना नेपाली", "nepali dharma talk", "nepali christian sermon", "नेपाली प्रवचन चर्च",
]
BLOCK_HINTS = ("sign in to confirm", "not a bot", "http error 429", "too many requests", "unusual traffic")


def upload_date(e: dict) -> str | None:
    """YYYYMMDD from a flat entry. With approximate_date, flat entries carry only `timestamp` ("2 years ago");
    upload_date is filled in by yt-dlp's later processing, which extract_flat skips."""
    if e.get("upload_date"):
        return e["upload_date"]
    ts = e.get("timestamp")
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y%m%d") if ts else None


class Discover:
    def __init__(self, out: Path, exclude: set[str]):
        self.out = out
        self.exclude = exclude
        self.cand_path = out / "candidates.jsonl"
        self.state_path = out / "discover_state.json"
        self.log_fh = (out / "discover.log").open("a", encoding="utf-8", buffering=1)
        self.seen = set()
        if self.cand_path.exists():
            for l in self.cand_path.open(encoding="utf-8"):
                try:
                    self.seen.add(json.loads(l)["video_id"])
                except (json.JSONDecodeError, KeyError):
                    continue
        self.state = json.loads(self.state_path.read_text()) if self.state_path.exists() else {"done": []}
        self.requests = 0

    def log(self, *a):
        line = time.strftime("%Y-%m-%d %H:%M:%S ") + " ".join(str(x) for x in a)
        print(line, file=self.log_fh)
        print(line, flush=True)

    def mark_done(self, key: str):
        self.state["done"].append(key)
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state))
        tmp.replace(self.state_path)

    def flat(self, url: str) -> list[dict]:
        """One flat listing request, paced. Raises RuntimeError on a YouTube block signal."""
        time.sleep(random.uniform(4, 9))
        self.requests += 1
        opts = {"quiet": True, "no_warnings": True, "extract_flat": "in_playlist", "skip_download": True,
                "socket_timeout": 30, "playlistend": self.playlistend,
                # "2 years ago" -> upload_date: the coordinator skips pre-2025 uploads (no ne-orig captions)
                "extractor_args": {"youtubetab": {"approximate_date": [""]}}}
        try:
            with yt_dlp.YoutubeDL(opts) as y:
                info = y.extract_info(url, download=False)
        except yt_dlp.utils.DownloadError as exc:
            msg = str(exc).lower()
            if any(h in msg for h in BLOCK_HINTS):
                raise RuntimeError(f"YouTube block signal on {url}: {exc}") from exc
            self.log("WARN listing failed", url, str(exc)[:200])
            return []
        return [e for e in (info or {}).get("entries") or [] if isinstance(e, dict)]

    def emit(self, entries: list[dict], lane: str, source: str, child: bool, extra: dict | None = None) -> int:
        n = 0
        with self.cand_path.open("a", encoding="utf-8") as fh:
            for e in entries:
                vid = e.get("id")
                if not vid or len(vid) != 11 or vid in self.exclude or vid in self.seen:
                    continue
                dur = e.get("duration")
                if dur is not None and not (60 <= dur <= 4 * 3600):
                    continue
                title = e.get("title") or ""
                row = {"video_id": vid, "url": f"https://www.youtube.com/watch?v={vid}", "title": title,
                       "channel": e.get("channel") or e.get("uploader") or "", "channel_id": e.get("channel_id") or "",
                       "duration_sec": dur, "upload_date": upload_date(e), "lane": lane, "found_by": source,
                       "child_speech_candidate": bool(child or CHILD_TITLE_RE.search(title)),
                       "child_title_match": bool(CHILD_TITLE_RE.search(title)), **(extra or {})}
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
                self.seen.add(vid)
                n += 1
        return n

    def channel_lane(self, channels: list[dict], lane: str, child: bool):
        for c in channels:
            key = f"{lane}:{c['channel_id']}"
            if key in self.state["done"]:
                continue
            entries = self.flat(f"https://www.youtube.com/channel/{c['channel_id']}/videos")
            for e in entries:  # channel listings often omit channel fields
                e.setdefault("channel", c.get("channel"))
                e.setdefault("channel_id", c["channel_id"])
            n = self.emit(entries, lane, f"channel:{c['channel_id']}", child,
                          {"channel_neorig_rate": c.get("neorig_rate"), "channel_our_hours": c.get("our_hours")})
            self.log(f"{lane} {c.get('channel')!r} listed={len(entries)} new={n}")
            self.mark_done(key)

    def search_lane(self, queries: list[str], lane: str, per_query: int, child: bool) -> dict:
        # channel hit tally survives restarts (kept in the state file with the done-list).
        # State keys are f"{lane}_search:<q>" / f"{lane}_hits", which for lane "child" are the original names.
        hits: dict[str, dict] = self.state.setdefault(f"{lane}_hits", {})
        for q in queries:
            key = f"{lane}_search:{q}"
            if key in self.state["done"]:
                continue
            entries = self.flat(f"ytsearch{per_query}:{q}")
            for e in entries:
                cid = e.get("channel_id")
                if cid:
                    h = hits.setdefault(cid, {"channel_id": cid, "channel": e.get("channel") or e.get("uploader"), "n": 0})
                    h["n"] += 1
            n = self.emit(entries, lane, f"search:{q}", child)
            self.log(f"{lane} search {q!r} results={len(entries)} new={n}")
            self.mark_done(key)  # also persists the hit tally
        return hits


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("exclude", type=Path)
    ap.add_argument("--channels", type=Path)
    ap.add_argument("--child-searches", type=int, default=40, help="results per child query")
    ap.add_argument("--child-channel-min-hits", type=int, default=2)
    ap.add_argument("--religious-searches", type=int, default=0,
                    help="results per religious/devotional query (0 = lane off); channels hit >= "
                         "--religious-channel-min-hits times get their uploads listed (lane religious_ch)")
    ap.add_argument("--religious-channel-min-hits", type=int, default=2)
    ap.add_argument("--religious-queries", type=Path,
                    help="file with one search query per line, replacing the built-in RELIGIOUS_QUERIES")
    ap.add_argument("--per-channel", type=int, default=300, help="max uploads listed per channel")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    exclude = {l.strip() for l in args.exclude.open(encoding="utf-8") if l.strip()}
    d = Discover(args.out, exclude)
    d.playlistend = args.per_channel
    d.log(f"start: exclude={len(exclude)} already_found={len(d.seen)}")
    try:
        if args.child_searches > 0:
            hits = d.search_lane(CHILD_QUERIES, "child", args.child_searches, True)
            d.playlistend = args.per_channel
            child_ch = sorted((h for h in hits.values() if h["n"] >= args.child_channel_min_hits), key=lambda h: -h["n"])
            d.log(f"child lane: {len(child_ch)} channels with >= {args.child_channel_min_hits} hits -> expanding")
            d.channel_lane(child_ch, "child_ch", True)
        if args.religious_searches > 0:
            queries = ([q.strip() for q in args.religious_queries.open(encoding="utf-8") if q.strip()]
                       if args.religious_queries else RELIGIOUS_QUERIES)
            hits = d.search_lane(queries, "religious", args.religious_searches, False)
            d.playlistend = args.per_channel
            rel_ch = sorted((h for h in hits.values() if h["n"] >= args.religious_channel_min_hits), key=lambda h: -h["n"])
            d.log(f"religious lane: {len(rel_ch)} channels with >= {args.religious_channel_min_hits} hits -> expanding")
            d.channel_lane(rel_ch, "religious_ch", False)
        if args.channels:
            chans = [json.loads(l) for l in args.channels.open(encoding="utf-8") if l.strip()]
            d.channel_lane(chans, "channel", False)
    except RuntimeError as exc:
        d.log("STOP (blocked, resume later with the same command):", exc)
        return 3
    d.log(f"done: requests={d.requests} candidates={len(d.seen)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
