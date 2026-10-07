"""Phase 0: measure what this box can actually do against YouTube, before building on it.

Everything downstream is sized from these numbers, and they cannot be guessed -- they
depend on the egress IP's reputation, which client ladder still works, and whether a PO
token provider is needed. Run this on the harvest box, not a laptop.

    python -m harvest.cli diagnose --videos 20 --concurrency 1,2,4,8

It answers four questions:

1. Is the toolchain present and current? (yt-dlp moves fast; a stale build fails in ways
   that look like blocking.)
2. Which client in the ladder works, and does anything need a PO token? This decides
   whether a token provider has to run for every video or only the residue.
3. What is the real throughput in audio-hours per wall-clock hour, per concurrency level?
   That number times the number of boxes is the project schedule.
4. Where does throttling start? The concurrency sweep is stopped as soon as blocking
   appears, so the safe ceiling is measured rather than assumed.

Nothing is kept: audio goes to a temp dir and is deleted. Only metadata is reported.
"""

from __future__ import annotations

import json
import logging
import shutil
import statistics
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from .ytdlp import (JS_RUNTIME_HINT, NO_TOKEN_CLIENTS, TOKEN_CLIENTS, BlockedError,
                     PermanentError, YtDlp, find_js_runtime)

LOG = logging.getLogger("harvest.diagnose")

# Long-form Nepali videos from channels the repo already tracks, so the probe exercises
# the real workload rather than a 30-second test clip.
DEFAULT_PROBE_VIDEOS = [
    "QcCFFCsrHJA",  # The Doers -- referenced in audio_cleaning/README.md
]


def check_toolchain() -> dict[str, Any]:
    out: dict[str, Any] = {}
    for tool in ("yt-dlp", "ffmpeg", "ffprobe"):
        path = shutil.which(tool)
        out[tool] = {"present": path is not None, "path": path}
        if path:
            try:
                flag = "--version" if tool == "yt-dlp" else "-version"
                r = subprocess.run([path, flag], capture_output=True, text=True, timeout=20)
                out[tool]["version"] = (r.stdout or r.stderr).strip().splitlines()[0][:120]
            except Exception as exc:
                out[tool]["version_error"] = str(exc)
    try:
        import yt_dlp

        out["yt_dlp_python"] = {"present": True, "version": yt_dlp.version.__version__}
    except ImportError:
        out["yt_dlp_python"] = {"present": False}

    # Checked explicitly because its absence looks exactly like throttling: yt-dlp still
    # extracts, but silently returns fewer formats.
    runtime = find_js_runtime()
    out["js_runtime"] = {"present": runtime is not None, "path": runtime}
    if runtime is None:
        out["js_runtime"]["hint"] = JS_RUNTIME_HINT
    return out


def probe_client_ladder(video_ids: list[str], pot_provider_url: str | None = None,
                        proxy: str | None = None) -> dict[str, Any]:
    """Metadata-only: which clients return usable audio formats, per video."""
    results: dict[str, Any] = {}
    for client in (*NO_TOKEN_CLIENTS, *TOKEN_CLIENTS):
        ok = blocked = permanent = failed = 0
        formats_seen: list[int] = []
        timings: list[float] = []
        errors: list[str] = []
        y = YtDlp({"client_ladder": [client], "sleep_interval_sec": 0.5},
                  pot_provider_url=pot_provider_url, proxy=proxy)
        for vid in video_ids:
            t0 = time.monotonic()
            try:
                info, _ = y.video_info(vid)
                audio = [f for f in (info.get("formats") or [])
                         if f.get("acodec") not in (None, "none")
                         and f.get("vcodec") in (None, "none")]
                if audio:
                    ok += 1
                    formats_seen.append(len(audio))
                else:
                    failed += 1
                    errors.append(f"{vid}: no audio-only formats")
                timings.append(time.monotonic() - t0)
            except PermanentError as exc:
                permanent += 1
                errors.append(f"{vid}: permanent: {str(exc)[:140]}")
            except BlockedError as exc:
                blocked += 1
                errors.append(f"{vid}: BLOCKED: {str(exc)[:140]}")
            except Exception as exc:
                failed += 1
                errors.append(f"{vid}: {type(exc).__name__}: {str(exc)[:140]}")
        results[client] = {
            "needs_po_token": client in TOKEN_CLIENTS,
            "ok": ok, "blocked": blocked, "permanent": permanent, "failed": failed,
            "median_audio_formats": statistics.median(formats_seen) if formats_seen else 0,
            "median_sec": round(statistics.median(timings), 2) if timings else None,
            "errors": errors[:5],
        }
        LOG.info("client %-14s ok=%d blocked=%d failed=%d", client, ok, blocked, failed)
    return results


def _download_one(y: YtDlp, vid: str, tmp: Path) -> dict[str, Any]:
    t0 = time.monotonic()
    try:
        path, info, client = y.download_audio(vid, tmp / vid)
        size = path.stat().st_size
        dur = float(info.get("duration") or 0.0)
        path.unlink(missing_ok=True)
        elapsed = time.monotonic() - t0
        return {"video_id": vid, "ok": True, "client": client, "bytes": size,
                "duration_sec": dur, "elapsed_sec": round(elapsed, 2),
                "realtime_factor": round(dur / elapsed, 1) if elapsed > 0 else None}
    except BlockedError as exc:
        return {"video_id": vid, "ok": False, "blocked": True, "error": str(exc)[:200]}
    except Exception as exc:
        return {"video_id": vid, "ok": False, "blocked": False,
                "error": f"{type(exc).__name__}: {str(exc)[:200]}"}


def measure_throughput(video_ids: list[str], concurrency_levels: list[int],
                       pot_provider_url: str | None = None,
                       proxy: str | None = None) -> dict[str, Any]:
    """Download real audio at each concurrency level and report audio-hours per hour.

    Stops climbing as soon as a level produces blocking: the point is to find the safe
    ceiling, not to get the IP flagged proving it exists.
    """
    out: dict[str, Any] = {}
    y = YtDlp({"sleep_interval_sec": 0.5}, pot_provider_url=pot_provider_url, proxy=proxy)
    for level in sorted(concurrency_levels):
        with tempfile.TemporaryDirectory(prefix=f"probe_c{level}_") as td:
            tmp = Path(td)
            t0 = time.monotonic()
            with ThreadPoolExecutor(max_workers=level) as pool:
                futs = [pool.submit(_download_one, y, v, tmp) for v in video_ids]
                rows = [f.result() for f in as_completed(futs)]
            wall = time.monotonic() - t0
        ok = [r for r in rows if r.get("ok")]
        blocked = [r for r in rows if r.get("blocked")]
        audio_h = sum(r["duration_sec"] for r in ok) / 3600.0
        mb = sum(r["bytes"] for r in ok) / 1e6
        out[str(level)] = {
            "videos": len(rows), "ok": len(ok), "blocked": len(blocked),
            "wall_sec": round(wall, 1),
            "audio_hours": round(audio_h, 3),
            "audio_hours_per_wall_hour": round(audio_h / (wall / 3600.0), 1) if wall else None,
            "mb_downloaded": round(mb, 1),
            "mb_per_audio_hour": round(mb / audio_h, 1) if audio_h else None,
            "median_realtime_factor": round(statistics.median(
                [r["realtime_factor"] for r in ok if r.get("realtime_factor")]), 1) if ok else None,
            "errors": [r.get("error") for r in rows if not r.get("ok")][:5],
        }
        LOG.info("concurrency %d: %d/%d ok, %.2f audio-h in %.0fs -> %s h/h",
                 level, len(ok), len(rows), audio_h, wall,
                 out[str(level)]["audio_hours_per_wall_hour"])
        if blocked:
            out[str(level)]["note"] = "blocking observed; stopping the sweep here"
            LOG.warning("blocking at concurrency %d -- not testing higher levels", level)
            break
    return out


def project_schedule(best_hours_per_hour: float | None, target_net_hours: float = 13000.0,
                     net_yield: float = 0.45) -> dict[str, Any]:
    """Turn measured throughput into a calendar, which is the number that matters."""
    if not best_hours_per_hour:
        return {"error": "no successful downloads; cannot project"}
    gross = target_net_hours / net_yield
    box_days = gross / (best_hours_per_hour * 24)
    return {
        "target_net_hours": target_net_hours,
        "assumed_net_yield": net_yield,
        "required_gross_hours": round(gross),
        "measured_audio_hours_per_wall_hour": best_hours_per_hour,
        "single_box_days": round(box_days, 1),
        "boxes_for_30_days": max(1, round(box_days / 30, 1)),
        "boxes_for_60_days": max(1, round(box_days / 60, 1)),
        "boxes_for_90_days": max(1, round(box_days / 90, 1)),
    }


def run(video_ids: list[str] | None = None, concurrency: list[int] | None = None,
        pot_provider_url: str | None = None, proxy: str | None = None,
        skip_download: bool = False) -> dict[str, Any]:
    video_ids = video_ids or DEFAULT_PROBE_VIDEOS
    concurrency = concurrency or [1, 2, 4]
    report: dict[str, Any] = {
        "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "toolchain": check_toolchain(),
        "probe_videos": video_ids,
    }
    if not report["toolchain"]["yt_dlp_python"]["present"]:
        report["fatal"] = ("yt-dlp Python package not installed. "
                           "Run setup.sh, or: pip install -U yt-dlp")
        return report
    if not report["toolchain"]["js_runtime"]["present"]:
        LOG.warning(JS_RUNTIME_HINT)

    report["client_ladder"] = probe_client_ladder(video_ids, pot_provider_url, proxy)
    working = [c for c, r in report["client_ladder"].items() if r["ok"] > 0]
    no_token_working = [c for c in working if c in NO_TOKEN_CLIENTS]
    blocking = any(r["blocked"] > 0 for r in report["client_ladder"].values())
    report["verdict"] = {
        "working_clients": working,
        "no_token_clients_working": no_token_working,
        "po_token_provider_required": not no_token_working,
        "any_blocking_observed": blocking,
        "js_runtime_present": report["toolchain"]["js_runtime"]["present"],
    }
    if not working and not blocking:
        # An important distinction: nothing worked, but YouTube never pushed back. That
        # is a local toolchain or client-list problem, not a reputation problem, and the
        # fix is upgrading yt-dlp or installing a JS runtime -- not proxies.
        report["verdict"]["diagnosis"] = (
            "no client returned audio but no blocking was seen: this is a toolchain or "
            "client-list issue, not IP reputation. Upgrade yt-dlp and install a JS runtime."
        )

    if not skip_download and working:
        report["throughput"] = measure_throughput(video_ids, concurrency,
                                                  pot_provider_url, proxy)
        best = max((v.get("audio_hours_per_wall_hour") or 0
                    for v in report["throughput"].values()), default=0)
        report["schedule_projection"] = project_schedule(best or None)
    return report
