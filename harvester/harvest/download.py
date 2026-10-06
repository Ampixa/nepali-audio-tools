"""Stage 2: fetch audio.

Measured on a clean residential IP with yt-dlp 2026.09: ~196x realtime per stream, about
640 audio-hours per wall-hour at concurrency 4, 52 MB per audio-hour, no throttling.
Those numbers come from `harvest.cli diagnose` and should be re-measured per box -- they
depend entirely on the egress IP's standing.

Three things keep this honest at scale:

**Per-host accounting.** Concurrency is capped per egress IP and a host that returns 403
or 429 is cooled down in the `hosts` table rather than hammered. With one host this is
nearly a no-op; it is what lets the stage scale across proxies without a rewrite.

**Permanent vs transient failure.** A private or deleted video is rejected outright --
retrying it wastes a slot forever and, worse, inflates the apparent block rate. Only
genuine throttling cools a host down.

**Content dedupe after the fact.** Re-uploads of identical files are common, so the SHA
of the downloaded bytes is claimed atomically; a loser is rejected as `duplicate_audio`
before it reaches a GPU.
"""

from __future__ import annotations

import logging
import os
import random
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from . import db
from .common import Layout, audio_codec_from_path, sha256_file
from .config import Config
from .ytdlp import BlockedError, PermanentError, YtDlp

LOG = logging.getLogger("harvest.download")

STAGE = "download"


def _cleanup(stem: Path) -> None:
    for p in stem.parent.glob(stem.name + "*"):
        p.unlink(missing_ok=True)


def download_one(y: YtDlp, row: Any, layout: Layout, cfg: Config) -> dict[str, Any]:
    """Fetch one video's audio. Never raises; returns a verdict dict."""
    vid = row["video_id"]
    stem = layout.video_audio(vid)
    t0 = time.monotonic()
    try:
        path, info, client = y.download_audio(vid, stem)
    except PermanentError as exc:
        _cleanup(stem)
        return {"video_id": vid, "action": "reject", "reason": "unavailable",
                "detail": str(exc)[:300]}
    except BlockedError as exc:
        _cleanup(stem)
        return {"video_id": vid, "action": "blocked", "detail": str(exc)[:300]}
    except Exception as exc:
        _cleanup(stem)
        return {"video_id": vid, "action": "fail",
                "detail": f"{type(exc).__name__}: {exc}"[:300]}

    elapsed = time.monotonic() - t0
    size = path.stat().st_size
    if size < 1024:
        _cleanup(stem)
        return {"video_id": vid, "action": "fail", "detail": f"suspiciously small ({size} B)"}

    duration = float(info.get("duration") or row["duration_sec"] or 0.0)
    return {
        "video_id": vid, "action": "accept", "path": path,
        "elapsed_sec": elapsed, "bytes": size, "duration_sec": duration,
        "client": client,
        "fields": {
            "audio_path": str(path),
            "audio_bytes": size,
            "audio_codec": audio_codec_from_path(path.name),
            "duration_sec": duration,
        },
    }


def run(conn, layout: Layout, cfg: Config, worker: str, limit: int = 50,
        concurrency: int | None = None) -> dict[str, Any]:
    """Download up to `limit` videos. Returns a stats dict."""
    dl = cfg["download"]
    concurrency = concurrency or dl["concurrency_per_host"]

    db.reclaim_stale(conn, STAGE, cfg.get("runtime.stale_claim_sec", 3600))

    host = db.pick_host(conn)
    if host is None:
        db.upsert_host(conn, "direct", "direct")
        host = db.pick_host(conn)
    if host is None:
        LOG.warning("every egress host is cooling down; nothing to do this round")
        return {"claimed": 0, "all_hosts_cooling": True}

    # Respect the rolling hourly budget for this IP. Bursting past it is precisely what
    # produced the measured bot wall at ~11 unpaced videos.
    per_hour = int(dl.get("max_requests_per_host_per_hour", 40))
    budget = db.host_budget_left(conn, host["host_id"], per_hour)
    if budget <= 0:
        LOG.info("host %s has spent its hourly budget (%d); idling",
                 host["host_id"], per_hour)
        return {"claimed": 0, "host": host["host_id"], "hourly_budget_exhausted": True}
    limit = min(limit, budget)

    rows = db.claim(conn, STAGE, worker, limit)
    if not rows:
        return {"claimed": 0}
    db.record_host_use(conn, host["host_id"], len(rows))

    y = YtDlp(dl, proxy=host["proxy_url"], cookiefile=dl.get("cookiefile"),
              workdir=layout.work)
    layout.audio.mkdir(parents=True, exist_ok=True)

    stats: dict[str, Any] = {"claimed": len(rows), "host": host["host_id"],
                             "concurrency": concurrency,
                             "hourly_budget_left_before": budget}
    audio_sec = total_bytes = 0.0
    t0 = time.monotonic()

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futs = [pool.submit(download_one, y, r, layout, cfg) for r in rows]
        for fut in as_completed(futs):
            v = fut.result()
            vid, action = v["video_id"], v["action"]

            if action == "accept":
                # Identical re-uploads are common; catch them before a GPU sees them.
                sha = sha256_file(v["path"])
                if not db.claim_hash(conn, "seen_audio", "sha256", sha, vid, kind="file"):
                    Path(v["path"]).unlink(missing_ok=True)
                    db.reject(conn, vid, STAGE, "duplicate_audio")
                    stats["duplicate_audio"] = stats.get("duplicate_audio", 0) + 1
                    continue
                db.complete(conn, vid, STAGE, audio_sha256=sha, **v["fields"])
                db.record_host_result(conn, host["host_id"], ok=True)
                audio_sec += v["duration_sec"]
                total_bytes += v["bytes"]
                stats["ok"] = stats.get("ok", 0) + 1

            elif action == "reject":
                db.reject(conn, vid, STAGE, v["reason"])
                stats["rejected"] = stats.get("rejected", 0) + 1

            elif action == "blocked":
                # Only real throttling cools the host; a dead video must not.
                #
                # Measured: the wall is IP-wide, not video-specific -- once it appears,
                # every other video fails too. So the failed video is returned to the
                # queue WITHOUT counting an attempt against it (it did nothing wrong),
                # and the host is cooled down.
                db.record_host_result(conn, host["host_id"], ok=False,
                                      cooldown_sec=dl["cooldown_sec"])
                conn.execute(
                    "UPDATE videos SET status=?, worker=NULL, attempts=MAX(0,attempts-1), "
                    "last_error=? WHERE video_id=?",
                    (f"pending:{STAGE}", v["detail"][:2000], vid))
                stats["blocked"] = stats.get("blocked", 0) + 1

            else:
                db.fail(conn, vid, STAGE, v["detail"], dl["max_attempts"])
                stats["failed"] = stats.get("failed", 0) + 1

    wall = time.monotonic() - t0
    audio_h = audio_sec / 3600.0
    stats.update(
        wall_sec=round(wall, 1),
        audio_hours=round(audio_h, 3),
        gb_downloaded=round(total_bytes / 1e9, 3),
        audio_hours_per_wall_hour=round(audio_h / (wall / 3600.0), 1) if wall else None,
        mb_per_audio_hour=round(total_bytes / 1e6 / audio_h, 1) if audio_h else None,
    )
    LOG.info("download: %d ok, %.2f audio-h in %.0fs (%.0f h/h), %.2f GB",
             stats.get("ok", 0), audio_h, wall,
             stats["audio_hours_per_wall_hour"] or 0, stats["gb_downloaded"])
    return stats


def run_forever(conn, layout: Layout, cfg: Config, worker: str, batch: int = 50,
                idle_sleep: float = 30.0, max_batches: int | None = None) -> dict[str, Any]:
    """Drain the download queue, sleeping when it is empty.

    This is the long-running form. It also surfaces the only number that matters for the
    schedule: sustained audio-hours per wall-hour over many batches, which is always
    lower than a short burst suggests because throttling is cumulative.
    """
    totals = {"batches": 0, "ok": 0, "audio_hours": 0.0, "gb": 0.0,
              "blocked": 0, "rejected": 0, "failed": 0}
    t0 = time.monotonic()
    while max_batches is None or totals["batches"] < max_batches:
        s = run(conn, layout, cfg, worker, limit=batch)
        if not s.get("claimed"):
            if max_batches is not None:
                break
            time.sleep(idle_sleep)
            continue
        totals["batches"] += 1
        for k_src, k_dst in (("ok", "ok"), ("blocked", "blocked"),
                             ("rejected", "rejected"), ("failed", "failed")):
            totals[k_dst] += s.get(k_src, 0) or 0
        totals["audio_hours"] += s.get("audio_hours", 0.0) or 0.0
        totals["gb"] += s.get("gb_downloaded", 0.0) or 0.0
    wall = time.monotonic() - t0
    totals["wall_sec"] = round(wall, 1)
    totals["sustained_audio_hours_per_wall_hour"] = (
        round(totals["audio_hours"] / (wall / 3600.0), 1) if wall else None)
    totals["audio_hours"] = round(totals["audio_hours"], 3)
    totals["gb"] = round(totals["gb"], 3)
    return totals
