"""Stage 3: normalize downloaded audio to one analysis format.

Downloads arrive as whatever YouTube served -- usually 48 kHz stereo Opus in a WebM
container, sometimes m4a. Every GPU stage downstream wants the same thing: 16 kHz mono.
Doing that conversion once here, rather than inside each stage, is the difference
between decoding a two-hour podcast once and decoding it four times.

**Storage is a real constraint at this scale**, so the defaults matter. Measured on real
podcasts: source Opus is ~51 MB per audio-hour, 16 kHz mono FLAC is ~58 MB per
audio-hour. Keeping both for 29,000 gross hours would be ~3.2 TB. So by default the
source is deleted once standardization succeeds and verifies, and the standardized file
is itself transient -- segmentation is what produces the lasting artifacts.

Loudness is measured but **not applied** to the stored file. Normalizing in place would
destroy the level information the gating stage uses to judge recording quality, and
would make the SNR proxy meaningless. The measurement is recorded so later stages can
normalize on the fly if they want to.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from . import db
from .common import Layout
from .config import Config

LOG = logging.getLogger("harvest.standardize")

STAGE = "standardize"


class FfmpegError(RuntimeError):
    pass


def _run(cmd: list[str], timeout: float = 3600.0) -> subprocess.CompletedProcess:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        tail = (proc.stderr or "").strip().splitlines()[-4:]
        raise FfmpegError(" | ".join(tail) or f"exit {proc.returncode}")
    return proc


def probe_audio(path: Path) -> dict[str, Any]:
    """ffprobe the stream. Raises FfmpegError on an unreadable or audio-less file."""
    proc = _run(["ffprobe", "-v", "error", "-select_streams", "a:0",
                 "-show_entries", "stream=codec_name,sample_rate,channels:format=duration,size",
                 "-of", "json", str(path)], timeout=120)
    data = json.loads(proc.stdout or "{}")
    streams = data.get("streams") or []
    if not streams:
        raise FfmpegError(f"no audio stream in {path.name}")
    s, f = streams[0], data.get("format") or {}
    return {
        "codec": s.get("codec_name"),
        "sample_rate": int(s.get("sample_rate") or 0),
        "channels": int(s.get("channels") or 0),
        "duration_sec": float(f.get("duration") or 0.0),
        "bytes": int(f.get("size") or 0),
    }


def measure_loudness(path: Path, timeout: float = 1800.0) -> dict[str, float] | None:
    """EBU R128 integrated loudness and true peak, measured but not applied.

    Recorded rather than baked in: normalizing the stored file would erase exactly the
    level information the gating stage needs to judge recording quality.
    """
    try:
        proc = subprocess.run(
            ["ffmpeg", "-nostdin", "-hide_banner", "-i", str(path),
             "-af", "ebur128=framelog=quiet", "-f", "null", "-"],
            capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None
    out: dict[str, float] = {}
    for line in (proc.stderr or "").splitlines():
        line = line.strip()
        for key, field in (("I:", "lufs_integrated"), ("LRA:", "loudness_range"),
                           ("Peak:", "true_peak_dbfs")):
            if line.startswith(key):
                try:
                    out[field] = float(line.split()[1])
                except (IndexError, ValueError):
                    pass
    return out or None


def standardize_one(src: Path, dst: Path, cfg: Config) -> dict[str, Any]:
    """Convert to 16 kHz mono FLAC and verify the result against the source."""
    st = cfg["standardize"]
    src_info = probe_audio(src)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(dst.suffix + ".tmp.flac")
    tmp.unlink(missing_ok=True)

    _run([
        "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(src),
        "-vn", "-map", "a:0",
        "-ac", str(st["channels"]),
        "-ar", str(st["sample_rate"]),
        # Keep it lossless at 16 kHz: every quality decision downstream is made on this
        # file, so re-compressing here would bias the gating metrics.
        "-c:a", "flac", "-compression_level", "5",
        str(tmp),
    ])

    dst_info = probe_audio(tmp)
    # A truncated convert is the classic silent failure: the file exists, is playable,
    # and is missing half the podcast. Compare durations before trusting it.
    drift = abs(dst_info["duration_sec"] - src_info["duration_sec"])
    tolerance = max(1.0, src_info["duration_sec"] * 0.01)
    if drift > tolerance:
        tmp.unlink(missing_ok=True)
        raise FfmpegError(
            f"duration drift {drift:.1f}s exceeds {tolerance:.1f}s "
            f"(src {src_info['duration_sec']:.1f}s -> dst {dst_info['duration_sec']:.1f}s)")

    tmp.replace(dst)
    return {"source": src_info, "standardized": dst_info,
            "loudness": measure_loudness(dst) if st.get("measure_loudness", True) else None}


def run(conn, layout: Layout, cfg: Config, worker: str, limit: int = 20,
        keep_source: bool | None = None) -> dict[str, Any]:
    db.reclaim_stale(conn, STAGE, cfg.get("runtime.stale_claim_sec", 3600))
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        raise RuntimeError("ffmpeg/ffprobe not on PATH; standardize cannot run")

    rows = db.claim(conn, STAGE, worker, limit)
    if not rows:
        return {"claimed": 0}
    if keep_source is None:
        keep_source = bool(cfg.get("standardize.keep_source", False))

    stats: dict[str, Any] = {"claimed": len(rows), "ok": 0, "failed": 0}
    audio_sec = out_bytes = 0.0
    t0 = time.monotonic()

    for row in rows:
        vid = row["video_id"]
        src = Path(row["audio_path"] or "")
        if not src.exists():
            db.fail(conn, vid, STAGE, f"source audio missing: {src}", 1)
            stats["failed"] += 1
            continue
        dst = layout.video_audio(vid).with_suffix(".16k.flac")
        try:
            info = standardize_one(src, dst, cfg)
        except Exception as exc:
            db.fail(conn, vid, STAGE, f"{type(exc).__name__}: {exc}"[:400],
                    cfg.get("download.max_attempts", 3))
            stats["failed"] += 1
            LOG.warning("%s: %s", vid, exc)
            continue

        if not keep_source:
            src.unlink(missing_ok=True)
        db.complete(conn, vid, STAGE,
                    audio_path=str(dst),
                    audio_codec="flac",
                    audio_bytes=info["standardized"]["bytes"],
                    duration_sec=info["standardized"]["duration_sec"])
        audio_sec += info["standardized"]["duration_sec"]
        out_bytes += info["standardized"]["bytes"]
        stats["ok"] += 1

    wall = time.monotonic() - t0
    audio_h = audio_sec / 3600.0
    stats.update(
        wall_sec=round(wall, 1),
        audio_hours=round(audio_h, 3),
        realtime_factor=round(audio_sec / wall, 1) if wall else None,
        mb_per_audio_hour=round(out_bytes / 1e6 / audio_h, 1) if audio_h else None,
        source_deleted=not keep_source,
    )
    LOG.info("standardize: %d ok, %.2f audio-h at %sx realtime",
             stats["ok"], audio_h, stats["realtime_factor"])
    return stats
