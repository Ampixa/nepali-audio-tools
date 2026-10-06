"""Thin YouTube Data API v3 client with quota accounting.

Plain urllib rather than google-api-python-client: three endpoints are needed and the
dependency is not worth it.

Quota is the real constraint, so every call is costed. Default allowance is 10,000
units/day:

  channels.list        1 unit   -> uploads playlist id for up to 50 channels
  playlistItems.list   1 unit   -> 50 video ids
  videos.list          1 unit   -> full metadata for 50 videos
  search.list        100 units  -> ~50 results

That pricing is why enumeration goes through the uploads playlist and not search: a
2,000-video channel costs 40 units to enumerate fully (~250 channels/day), while the
same work via search.list would exhaust the daily quota in 100 calls.
"""

from __future__ import annotations

import json
import logging
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Iterator

LOG = logging.getLogger("harvest.ytapi")

API_ROOT = "https://www.googleapis.com/youtube/v3"
COSTS = {"channels": 1, "playlistItems": 1, "videos": 1, "search": 100,
         "playlists": 1, "captions": 50}

_ISO8601_RE = re.compile(
    r"^P(?:(?P<days>\d+)D)?T?(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+)S)?$"
)


class QuotaExhausted(RuntimeError):
    """Raised when the configured daily unit budget is spent."""


def parse_iso8601_duration(value: str | None) -> float:
    """PT1H2M3S -> 3723.0 seconds. Returns 0.0 for livestreams (P0D) and junk."""
    if not value:
        return 0.0
    m = _ISO8601_RE.match(value.strip())
    if not m:
        return 0.0
    g = {k: int(v) if v else 0 for k, v in m.groupdict().items()}
    return float(g["days"] * 86400 + g["hours"] * 3600 + g["minutes"] * 60 + g["seconds"])


def uploads_playlist_id(channel_id: str) -> str:
    """A channel's uploads playlist is its id with the UC prefix swapped for UU.

    Saves a channels.list call per channel; the mapping has been stable for years but
    `YouTubeAPI.channels` is still the authority when the cheap form 404s.
    """
    if not channel_id.startswith("UC"):
        raise ValueError(f"not a channel id: {channel_id!r}")
    return "UU" + channel_id[2:]


class YouTubeAPI:
    def __init__(self, api_key: str, daily_quota: int = 10000,
                 timeout: float = 30.0, max_retries: int = 3) -> None:
        self.api_key = api_key
        self.daily_quota = daily_quota
        self.used = 0
        self.timeout = timeout
        self.max_retries = max_retries
        self.calls = 0

    # -- plumbing --------------------------------------------------------------

    def _spend(self, endpoint: str) -> None:
        cost = COSTS.get(endpoint, 1)
        if self.used + cost > self.daily_quota:
            raise QuotaExhausted(
                f"{endpoint} needs {cost} units, {self.daily_quota - self.used} left "
                f"of {self.daily_quota}"
            )
        self.used += cost
        self.calls += 1

    def _get(self, endpoint: str, **params: Any) -> dict[str, Any]:
        self._spend(endpoint)
        params = {k: v for k, v in params.items() if v is not None}
        params["key"] = self.api_key
        url = f"{API_ROOT}/{endpoint}?" + urllib.parse.urlencode(params)
        last: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                req = urllib.request.Request(url, headers={"Accept": "application/json"})
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                body = exc.read().decode("utf-8", "replace")[:500]
                # 403 quotaExceeded is terminal; everything else is worth a retry.
                if exc.code == 403 and "quota" in body.lower():
                    raise QuotaExhausted(f"API reports quota exceeded: {body}") from exc
                if exc.code in (400, 404):
                    raise RuntimeError(f"{endpoint} {exc.code}: {body}") from exc
                last = exc
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
                last = exc
            sleep = 2 ** attempt
            LOG.warning("%s attempt %d failed (%s); retrying in %ds",
                        endpoint, attempt + 1, last, sleep)
            time.sleep(sleep)
        raise RuntimeError(f"{endpoint} failed after {self.max_retries} attempts: {last}")

    def _paged(self, endpoint: str, max_items: int, **params: Any) -> Iterator[dict]:
        token, seen = None, 0
        while True:
            page = self._get(endpoint, pageToken=token, maxResults=50, **params)
            for item in page.get("items", []):
                yield item
                seen += 1
                if seen >= max_items:
                    return
            token = page.get("nextPageToken")
            if not token:
                return

    # -- endpoints -------------------------------------------------------------

    def channels(self, channel_ids: list[str]) -> list[dict]:
        """Up to 50 channels per unit. Returns snippet + contentDetails + statistics."""
        out: list[dict] = []
        for i in range(0, len(channel_ids), 50):
            chunk = channel_ids[i:i + 50]
            out.extend(self._get("channels", part="snippet,contentDetails,statistics",
                                 id=",".join(chunk)).get("items", []))
        return out

    def channel_by_handle(self, handle: str) -> dict | None:
        """Resolve @handle -> channel resource."""
        items = self._get("channels", part="snippet,contentDetails,statistics",
                          forHandle=handle.lstrip("@")).get("items", [])
        return items[0] if items else None

    def playlist_video_ids(self, playlist_id: str, max_items: int = 5000) -> Iterator[str]:
        """Enumerate a playlist at 1 unit per 50 videos -- the cheap catalog walk."""
        for item in self._paged("playlistItems", max_items, part="contentDetails",
                                playlistId=playlist_id):
            vid = (item.get("contentDetails") or {}).get("videoId")
            if vid:
                yield vid

    def videos(self, video_ids: list[str]) -> list[dict]:
        """Full metadata for up to 50 videos per unit."""
        out: list[dict] = []
        for i in range(0, len(video_ids), 50):
            chunk = video_ids[i:i + 50]
            out.extend(self._get(
                "videos", part="snippet,contentDetails,status,statistics,liveStreamingDetails",
                id=",".join(chunk)).get("items", []))
        return out

    def search(self, query: str, kind: str = "video", max_items: int = 50,
               region: str = "NP", relevance_language: str = "ne",
               order: str = "relevance") -> list[dict]:
        """100 units a call -- use for seeding only, never for enumeration."""
        return list(self._paged("search", max_items, part="snippet", q=query,
                                type=kind, regionCode=region,
                                relevanceLanguage=relevance_language, order=order))

    def quota_report(self) -> dict[str, Any]:
        return {"used": self.used, "remaining": self.daily_quota - self.used,
                "daily_quota": self.daily_quota, "calls": self.calls}
