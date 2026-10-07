"""Stage 0: find channels and videos worth downloading.

This is the gap that capped the existing corpus. Discovery today is 16 hand-typed rows
across two TSVs sourced from a blog post, which is why `audio_cleaning/README.md:160`
records that the podcast pool is "exhausted". 13,000 new hours cannot come out of 16
channels, and it cannot come out of podcasts alone -- it needs news, talk shows,
religious discourse, education and vlogs as well.

Four sources, cheapest-per-video first:

1. **Seed TSVs** -- the existing `audio_cleaning/sources/*.tsv` format, read as-is.
2. **Uploads-playlist enumeration** -- 1 API unit per 50 videos, so a full channel
   catalog is ~40 units. This is the workhorse.
3. **Search seeding** -- 100 units a call, used only to find *channels*, never to
   enumerate them.
4. **Related expansion** -- BFS from known-good channels through the channels they
   feature and link, language-gated at every hop.

Everything lands in the `channels` and `videos` tables. Nothing is downloaded here.
"""

from __future__ import annotations

import csv
import json
import logging
import re
import time
from pathlib import Path
from typing import Any, Iterable

from . import db
from .common import CHANNEL_ID_RE, VIDEO_ID_RE, hours
from .config import Config
from .langid import blend_with_channel_prior, score_channel, score_text
from .youtube_api import QuotaExhausted, YouTubeAPI, parse_iso8601_duration, uploads_playlist_id

LOG = logging.getLogger("harvest.discover")

_CHANNEL_URL_RE = re.compile(r"(?:youtube\.com/)(?:channel/(UC[\w-]{22})|@([\w.-]+))")
_DESC_CHANNEL_RE = re.compile(r"youtube\.com/(?:channel/(UC[\w-]{22})|@([\w.-]+))")


# --- seeds --------------------------------------------------------------------

def load_seed_tsv(path: Path) -> list[dict[str, Any]]:
    """Read the existing sources/*.tsv shape: name, channel_id, url, type, priority, notes."""
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            cid = (row.get("channel_id") or "").strip()
            if not cid:
                m = _CHANNEL_URL_RE.search(row.get("url") or "")
                cid = (m.group(1) or "") if m else ""
            if not CHANNEL_ID_RE.match(cid):
                LOG.warning("%s: skipping row with no usable channel id: %r",
                            path.name, row.get("name") or row.get("url"))
                continue
            rows.append({
                "channel_id": cid,
                "name": (row.get("name") or "").strip() or None,
                "url": (row.get("url") or f"https://www.youtube.com/channel/{cid}").strip(),
                "priority": (row.get("priority") or "medium").strip(),
                "discovered_via": f"seed:{path.name}",
            })
    return rows


def default_seed_files(repo_root: Path) -> list[Path]:
    """The channel lists already in the repo, so discovery starts warm."""
    src = repo_root / "audio_cleaning" / "sources"
    return sorted(src.glob("podcast_channel_candidates*.tsv")) if src.exists() else []


# --- scoring ------------------------------------------------------------------

def priority_score(duration_sec: float, p_nepali: float, has_native_caption: bool,
                   channel_seen: bool, cfg: Config) -> float:
    """Rank the download queue. Download is the bottleneck, so ordering is what decides
    which 29,000 gross hours we actually spend bandwidth on.

    Long-form is favoured because per-video overhead (metadata, token, connection setup)
    is fixed: one 2-hour podcast costs the same handshake as one 3-minute clip but
    yields 40x the audio.
    """
    p = cfg["priority"]
    if duration_sec <= 0:
        return 0.0
    score = hours(duration_sec)
    score *= max(p_nepali, 0.01)
    score *= p["caption_bonus_native"] if has_native_caption else p["caption_bonus_none"]
    if duration_sec >= p["long_form_min_sec"]:
        score *= p["long_form_bonus"]
    if not channel_seen:
        score *= p["unseen_channel_bonus"]
    return round(score, 4)


def video_reject_reason(duration_sec: float, live_status: str | None,
                        p_nepali: float, cfg: Config) -> str | None:
    """Cheap metadata-only rejections, before a single byte is downloaded."""
    d = cfg["discovery"]
    if live_status in ("is_live", "is_upcoming", "live") and d["skip_live"]:
        return "live_stream"
    if duration_sec < d["min_duration_sec"]:
        return "too_short"
    if duration_sec > d["max_duration_sec"]:
        return "too_long"
    if p_nepali < d["min_video_p_nepali"]:
        return "not_nepali_metadata"
    return None


# --- discoverer ---------------------------------------------------------------

class Discoverer:
    def __init__(self, conn, cfg: Config, api: YouTubeAPI | None = None,
                 ytdlp: Any | None = None) -> None:
        self.conn = conn
        self.cfg = cfg
        self.api = api
        self.ytdlp = ytdlp
        self.stats: dict[str, int] = {}

    def _bump(self, key: str, n: int = 1) -> None:
        self.stats[key] = self.stats.get(key, 0) + n

    # -- channels ---------------------------------------------------------------

    def add_seeds(self, paths: Iterable[Path]) -> int:
        added = 0
        for path in paths:
            for row in load_seed_tsv(Path(path)):
                cid = row.pop("channel_id")
                if db.upsert_channel(self.conn, cid, **row):
                    added += 1
        LOG.info("seeded %d new channels", added)
        self._bump("channels_seeded", added)
        return added

    def gate_channel(self, channel_id: str, title: str | None, description: str | None,
                     video_titles: list[str] | None = None) -> tuple[float, bool]:
        """Score a channel's language and record the evidence. Returns (p, accepted)."""
        p, evidence = score_channel(title, description, video_titles)
        threshold = self.cfg["discovery"]["min_channel_p_nepali"]
        accepted = p >= threshold
        db.upsert_channel(
            self.conn, channel_id, name=title, p_nepali=p,
            lang_evidence=json.dumps(evidence, ensure_ascii=False),
            status="new" if accepted else "rejected",
            reject_reason=None if accepted else f"p_nepali={p:.2f}<{threshold}",
        )
        if not accepted:
            self._bump("channels_rejected_language")
        return p, accepted

    def enumerate_channel(self, channel_id: str, max_videos: int | None = None) -> int:
        """Walk a channel's uploads playlist and insert its videos. Returns inserted count.

        API path costs 1 unit per 50 ids plus 1 unit per 50 videos of metadata, so a
        2,000-video channel is ~80 units. Falls back to yt-dlp when there is no API key
        or the quota is spent.
        """
        max_videos = max_videos or self.cfg["discovery"]["max_videos_per_channel"]
        chan = self.conn.execute("SELECT * FROM channels WHERE channel_id=?",
                                 (channel_id,)).fetchone()
        chan_name = chan["name"] if chan else None
        chan_p = (chan["p_nepali"] if chan else None) or 0.5

        try:
            if self.api is None:
                raise QuotaExhausted("no API key configured")
            video_ids = list(self.api.playlist_video_ids(
                uploads_playlist_id(channel_id), max_items=max_videos))
            items = self.api.videos(video_ids)
            rows = [self._row_from_api(it, channel_id, chan_name, chan_p) for it in items]
            via = "api:uploads_playlist"
        except QuotaExhausted as exc:
            LOG.info("%s: falling back to yt-dlp (%s)", channel_id, exc)
            rows = self._rows_from_ytdlp(channel_id, chan_name, chan_p, max_videos)
            via = "ytdlp:flat_playlist"

        inserted = self._insert_rows(rows, via)
        total_h = round(sum(r["duration_sec"] or 0 for r in rows) / 3600.0, 2)
        db.upsert_channel(self.conn, channel_id, status="enumerated",
                          last_enumerated_at=time.time(),
                          n_videos_seen=len(rows), total_hours_seen=total_h)
        LOG.info("%s (%s): %d videos / %.1f h seen, %d new", channel_id,
                 chan_name or "?", len(rows), total_h, inserted)
        return inserted

    def _row_from_api(self, item: dict, channel_id: str, chan_name: str | None,
                      chan_p: float) -> dict[str, Any]:
        sn = item.get("snippet") or {}
        cd = item.get("contentDetails") or {}
        st = item.get("status") or {}
        stats = item.get("statistics") or {}
        title, desc = sn.get("title") or "", sn.get("description") or ""
        p_text, ev = score_text(f"{title}\n{desc[:600]}")
        # An English title should inherit the channel's score; a clearly-Hindi one must
        # be able to override it. See blend_with_channel_prior.
        p_nepali = blend_with_channel_prior(p_text, ev.get("n_markers", 0), chan_p)
        return {
            "video_id": item["id"],
            "channel_id": sn.get("channelId") or channel_id,
            "channel_name": sn.get("channelTitle") or chan_name,
            "title": title,
            "description": desc[:2000],
            "duration_sec": parse_iso8601_duration(cd.get("duration")),
            "upload_date": (sn.get("publishedAt") or "")[:10].replace("-", "") or None,
            "license": st.get("license"),
            "live_status": sn.get("liveBroadcastContent"),
            "view_count": int(stats.get("viewCount") or 0),
            "p_nepali": p_nepali,
            "lang_source": "metadata",
        }

    def _rows_from_ytdlp(self, channel_id: str, chan_name: str | None, chan_p: float,
                         max_videos: int) -> list[dict[str, Any]]:
        if self.ytdlp is None:
            LOG.warning("%s: no yt-dlp available and no API quota; skipping", channel_id)
            return []
        rows: list[dict[str, Any]] = []
        for tab in ("videos", "streams"):
            url = f"https://www.youtube.com/channel/{channel_id}/{tab}"
            try:
                entries = self.ytdlp.flat_playlist(url, limit=max_videos)
            except Exception as exc:
                LOG.warning("%s/%s flat_playlist failed: %s", channel_id, tab, exc)
                continue
            for e in entries:
                vid = e.get("id") or ""
                if not VIDEO_ID_RE.match(vid):
                    continue
                title = e.get("title") or ""
                p_text, ev = score_text(title)
                rows.append({
                    "video_id": vid,
                    "channel_id": channel_id,
                    "channel_name": e.get("channel") or chan_name,
                    "title": title,
                    "description": None,
                    "duration_sec": float(e.get("duration") or 0.0),
                    "upload_date": e.get("upload_date"),
                    "license": None,
                    "live_status": e.get("live_status"),
                    "view_count": int(e.get("view_count") or 0),
                    "p_nepali": blend_with_channel_prior(
                        p_text, ev.get("n_markers", 0), chan_p),
                    "lang_source": "metadata",
                })
        return rows

    def _insert_rows(self, rows: list[dict[str, Any]], via: str) -> int:
        """Apply metadata rejections, score priority, insert what survives."""
        inserted = 0
        seen_channels = {r["channel_id"] for r in self.conn.execute(
            "SELECT DISTINCT channel_id FROM videos").fetchall()} if rows else set()
        with self.conn:
            for row in rows:
                vid = row["video_id"]
                reason = video_reject_reason(row["duration_sec"] or 0.0,
                                             row.get("live_status"),
                                             row.get("p_nepali") or 0.0, self.cfg)
                if reason:
                    self._bump(f"rejected_{reason}")
                    continue
                if db.is_seen_video(self.conn, vid):
                    self._bump("skipped_already_in_corpus")
                    continue
                row = dict(row)
                row["discovered_via"] = via
                row["priority_score"] = priority_score(
                    row["duration_sec"], row["p_nepali"] or 0.0,
                    has_native_caption=False,          # unknown until the probe stage
                    channel_seen=row["channel_id"] in seen_channels, cfg=self.cfg,
                )
                if db.add_video(self.conn, row.pop("video_id"), **row):
                    inserted += 1
                else:
                    self._bump("skipped_duplicate_row")
        self._bump("videos_inserted", inserted)
        return inserted

    # -- expansion --------------------------------------------------------------

    def search_channels(self, queries: Iterable[str], per_query: int = 25) -> int:
        """Seed new channels from search. 100 units a call -- budget deliberately."""
        if self.api is None:
            LOG.warning("search_channels needs an API key; skipping")
            return 0
        found = 0
        for q in queries:
            try:
                items = self.api.search(q, kind="channel", max_items=per_query)
            except QuotaExhausted as exc:
                LOG.warning("search quota exhausted at query %r: %s", q, exc)
                break
            except Exception as exc:
                LOG.warning("search %r failed: %s", q, exc)
                continue
            for it in items:
                sn = it.get("snippet") or {}
                cid = (it.get("id") or {}).get("channelId") or sn.get("channelId")
                if not cid or not CHANNEL_ID_RE.match(cid):
                    continue
                if self.conn.execute("SELECT 1 FROM channels WHERE channel_id=?",
                                     (cid,)).fetchone():
                    continue
                db.upsert_channel(self.conn, cid, name=sn.get("title"),
                                  url=f"https://www.youtube.com/channel/{cid}",
                                  discovered_via=f"search:{q}", priority="medium")
                self.gate_channel(cid, sn.get("title"), sn.get("description"))
                found += 1
        LOG.info("search seeded %d new channels across %d queries", found, len(list(queries)))
        self._bump("channels_from_search", found)
        return found

    def expand_from_descriptions(self, limit: int = 500) -> int:
        """Harvest channel links out of the descriptions of videos we already like.

        Nepali podcast and news channels cross-promote heavily, so this is a high-yield,
        zero-API-cost way to grow the graph.
        """
        rows = self.conn.execute(
            "SELECT description FROM videos WHERE description IS NOT NULL "
            "AND p_nepali >= ? ORDER BY priority_score DESC LIMIT ?",
            (self.cfg["discovery"]["min_video_p_nepali"], limit),
        ).fetchall()
        found = 0
        for r in rows:
            for cid, _handle in _DESC_CHANNEL_RE.findall(r["description"] or ""):
                if not cid or not CHANNEL_ID_RE.match(cid):
                    continue
                if self.conn.execute("SELECT 1 FROM channels WHERE channel_id=?",
                                     (cid,)).fetchone():
                    continue
                db.upsert_channel(self.conn, cid,
                                  url=f"https://www.youtube.com/channel/{cid}",
                                  discovered_via="description_link", priority="low")
                found += 1
        LOG.info("description expansion added %d channels", found)
        self._bump("channels_from_descriptions", found)
        return found

    def report(self) -> dict[str, Any]:
        out = dict(sorted(self.stats.items()))
        if self.api is not None:
            out["api_quota"] = self.api.quota_report()
        return out
