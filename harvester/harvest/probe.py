"""Stage 1: per-video metadata, caption tracks, and the authoritative language check.

Cheap relative to downloading (~1-2 s per video, no audio bytes), and it is the last
chance to reject something before bandwidth is spent. Three things happen here:

1. **Caption classification** -- native Nepali vs auto-translated. This decides whether
   the video goes down the gold transcript lane (force-aligned real captions) or the
   silver lane (ASR pseudo-labels), and it is the single most consequential bit of
   metadata the pipeline collects.
2. **Audio language** -- YouTube reports the uploader's audio track language directly
   (`info["language"]`). That is far stronger evidence than guessing from the title, and
   it is free. A video whose *audio* is tagged `hi` is rejected here no matter how
   Nepali its title looked.
3. **Priority rescoring** -- now that caption availability is known, the download queue
   can be ordered properly.

Runs in a thread pool: the work is entirely network-bound, so one video at a time would
make this stage take longer than the downloads it feeds.
"""

from __future__ import annotations

import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from . import db
from .config import Config
from .discover import priority_score
from .langid import blend_with_channel_prior, score_text
from .ytdlp import (BlockedError, PermanentError, YtDlp, audio_language,
                    classify_caption_tracks)

LOG = logging.getLogger("harvest.probe")

STAGE = "probe"

# Languages whose audio tag means "definitely not Nepali speech". Everything else is
# allowed through to the audio-level check later; this only catches the clear cases.
REJECT_AUDIO_LANGS = {"hi", "en", "ur", "bn", "ta", "te", "mr", "gu", "pa", "zh", "ar",
                      "es", "fr", "de", "ru", "ja", "ko", "id", "th", "vi"}


def probe_one(y: YtDlp, row: Any, cfg: Config) -> dict[str, Any]:
    """Fetch and interpret one video's metadata. Never raises; returns a verdict dict."""
    vid = row["video_id"]
    try:
        info, client = y.video_info(vid)
    except PermanentError as exc:
        return {"video_id": vid, "action": "reject", "reason": "unavailable",
                "detail": str(exc)[:300]}
    except BlockedError as exc:
        return {"video_id": vid, "action": "blocked", "detail": str(exc)[:300]}
    except Exception as exc:
        return {"video_id": vid, "action": "fail",
                "detail": f"{type(exc).__name__}: {exc}"[:300]}

    captions = classify_caption_tracks(info)
    aud_lang = audio_language(info)
    duration = float(info.get("duration") or row["duration_sec"] or 0.0)

    # YouTube's own audio-language tag outranks any guess from the title.
    #
    # Measured on 20 real podcast episodes: the tag and the caption tracks agree in both
    # directions. Every `ne`-tagged video also had native Nepali auto-captions; every
    # `en`-tagged one had only auto-TRANSLATED Nepali captions, because YouTube generates
    # native auto-captions solely in the language actually spoken. Two independent
    # signals, so a disagreement is genuinely informative -- most likely a code-switched
    # episode with a mis-set uploader tag. Those are kept and left for the audio-level
    # LID check rather than discarded on one signal.
    if aud_lang:
        base = aud_lang.split("-")[0].lower()
        if base == "ne":
            p_nepali, lang_source = 0.99, "youtube_audio_tag"
        elif base in REJECT_AUDIO_LANGS and not captions["has_native_nepali"]:
            return {"video_id": vid, "action": "reject",
                    "reason": f"audio_language_{base}",
                    "detail": f"YouTube reports audio language {aud_lang!r} and the video "
                              f"has no native Nepali caption track"}
        elif base in REJECT_AUDIO_LANGS:
            # Contradiction: non-Nepali audio tag but a genuine Nepali caption track.
            p_nepali, lang_source = 0.55, f"conflict_audio_{base}_vs_native_caption"
        else:
            p_nepali, lang_source = row["p_nepali"] or 0.5, "metadata"
    else:
        # No tag: fall back to title + description against the channel prior.
        p_text, ev = score_text(f"{info.get('title') or ''}\n{(info.get('description') or '')[:600]}")
        chan = row["channel_id"]
        chan_p = 0.5
        p_nepali = blend_with_channel_prior(p_text, ev.get("n_markers", 0), chan_p)
        lang_source = "metadata"

    if p_nepali < cfg["discovery"]["min_video_p_nepali"]:
        return {"video_id": vid, "action": "reject", "reason": "not_nepali_probe",
                "detail": f"p_nepali={p_nepali:.2f} source={lang_source}"}
    if duration < cfg["discovery"]["min_duration_sec"]:
        return {"video_id": vid, "action": "reject", "reason": "too_short"}

    return {
        "video_id": vid,
        "action": "accept",
        "fields": {
            "title": info.get("title"),
            "description": (info.get("description") or "")[:2000],
            "duration_sec": duration,
            "upload_date": info.get("upload_date"),
            "channel_name": info.get("channel") or info.get("uploader"),
            "channel_id": info.get("channel_id") or row["channel_id"],
            "license": info.get("license") or row["license"],
            "availability": info.get("availability"),
            "live_status": info.get("live_status"),
            "view_count": int(info.get("view_count") or 0),
            "caption_tracks": json.dumps(captions, ensure_ascii=False),
            "has_native_ne_caption": int(captions["has_native_nepali"]),
            "p_nepali": p_nepali,
            "lang_source": lang_source,
            "priority_score": priority_score(
                duration, p_nepali, captions["has_native_nepali"],
                channel_seen=True, cfg=cfg),
        },
    }


def run(conn, cfg: Config, worker: str, limit: int = 100, threads: int = 8) -> dict[str, Any]:
    """Probe up to `limit` videos. Returns a stats dict."""
    db.reclaim_stale(conn, STAGE, cfg.get("runtime.stale_claim_sec", 3600))
    rows = db.claim(conn, STAGE, worker, limit)
    if not rows:
        return {"claimed": 0}

    y = YtDlp(cfg["download"])
    stats: dict[str, int] = {"claimed": len(rows)}
    t0 = time.monotonic()

    with ThreadPoolExecutor(max_workers=threads) as pool:
        futs = {pool.submit(probe_one, y, r, cfg): r for r in rows}
        for fut in as_completed(futs):
            v = fut.result()
            vid, action = v["video_id"], v["action"]
            stats[action] = stats.get(action, 0) + 1
            if action == "accept":
                db.complete(conn, vid, STAGE, **v["fields"])
            elif action == "reject":
                db.reject(conn, vid, STAGE, v["reason"])
                stats[f"reject_{v['reason']}"] = stats.get(f"reject_{v['reason']}", 0) + 1
            else:
                db.fail(conn, vid, STAGE, v.get("detail", action),
                        cfg.get("download.max_attempts", 3))

    elapsed = time.monotonic() - t0
    stats["elapsed_sec"] = round(elapsed, 1)
    stats["videos_per_sec"] = round(len(rows) / elapsed, 2) if elapsed else None
    captioned = conn.execute(
        "SELECT COUNT(*) AS n FROM videos WHERE has_native_ne_caption=1").fetchone()["n"]
    stats["native_caption_videos_total"] = captioned
    LOG.info("probe: %s", {k: v for k, v in stats.items() if not k.startswith("reject_")})
    return stats
