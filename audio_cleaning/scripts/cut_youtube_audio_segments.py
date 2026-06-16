#!/usr/bin/env python3
"""Download YouTube audio and cut caption-aligned segments for review."""

from __future__ import annotations

import argparse
import json
import subprocess
from collections import defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def iter_jsonl(path: Path):
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                yield json.loads(line)


def run(cmd: list[str], timeout: int | None = None) -> None:
    subprocess.run(cmd, check=True, timeout=timeout)


def download_audio(video_id: str, source_url: str, raw_dir: Path, timeout: int) -> Path:
    raw_dir.mkdir(parents=True, exist_ok=True)
    for partial in raw_dir.glob(f"{video_id}.*.part"):
        partial.unlink(missing_ok=True)
    existing = sorted(path for path in raw_dir.glob(f"{video_id}.*") if not path.name.endswith(".part"))
    if existing:
        return existing[0]
    template = str(raw_dir / f"{video_id}.%(ext)s")
    run(["yt-dlp", "--no-progress", "-f", "bestaudio/best", "--no-playlist", "-o", template, source_url], timeout=timeout)
    existing = sorted(path for path in raw_dir.glob(f"{video_id}.*") if not path.name.endswith(".part"))
    if not existing:
        raise FileNotFoundError(f"yt-dlp produced no audio for {video_id}")
    return existing[0]


def cut_segment(src: Path, row: dict, out_dir: Path, sample_rate: int) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    start = float(row["segment_start_sec"])
    duration = float(row["duration_sec"])
    out_path = out_dir / f"{row['id']}.flac"
    if not out_path.exists():
        run(
            [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-ss",
                f"{start:.3f}",
                "-t",
                f"{duration:.3f}",
                "-i",
                str(src),
                "-ac",
                "1",
                "-ar",
                str(sample_rate),
                "-c:a",
                "flac",
                str(out_path),
            ]
        )
    out = dict(row)
    out["audio_filepath"] = str(out_path)
    out["sample_rate"] = sample_rate
    out["tier"] = "bronze_caption_audio_segment"
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("segments")
    parser.add_argument("--raw-dir", default=str(ROOT / "raw" / "youtube_audio"))
    parser.add_argument("--out-dir", default=str(ROOT / "audio" / "bronze_segments"))
    parser.add_argument("--out-manifest", default=str(ROOT / "manifests" / "bronze" / "audio_segment_smoke.jsonl"))
    parser.add_argument("--video-id", default="")
    parser.add_argument("--max-videos", type=int, default=1, help="0 means no limit")
    parser.add_argument("--max-segments-per-video", type=int, default=10, help="0 means no limit")
    parser.add_argument("--sample-rate", type=int, default=16000)
    parser.add_argument("--download-timeout", type=int, default=180)
    args = parser.parse_args()

    rows_by_video: dict[str, list[dict]] = defaultdict(list)
    for row in iter_jsonl(Path(args.segments)):
        if args.video_id and row.get("video_id") != args.video_id:
            continue
        rows_by_video[row["video_id"]].append(row)

    selected_videos = sorted(rows_by_video)
    if args.max_videos:
        selected_videos = selected_videos[: args.max_videos]
    raw_dir = Path(args.raw_dir)
    out_dir = Path(args.out_dir)
    manifest_rows = []
    failed_rows = []

    for video_id in selected_videos:
        rows = sorted(rows_by_video[video_id], key=lambda row: row["segment_start_sec"])
        if args.max_segments_per_video:
            rows = rows[: args.max_segments_per_video]
        if not rows:
            continue
        try:
            src = download_audio(video_id, rows[0]["source_url"], raw_dir, args.download_timeout)
        except Exception as exc:
            for row in rows:
                failed = dict(row)
                failed["download_error"] = f"{type(exc).__name__}: {exc}"
                failed_rows.append(failed)
            print(f"failed download video_id={video_id}: {type(exc).__name__}: {exc}")
            continue
        for row in rows:
            try:
                manifest_rows.append(cut_segment(src, row, out_dir / video_id, args.sample_rate))
            except Exception as exc:
                failed = dict(row)
                failed["cut_error"] = f"{type(exc).__name__}: {exc}"
                failed_rows.append(failed)
                print(f"failed cut id={row.get('id')}: {type(exc).__name__}: {exc}")

    out_manifest = Path(args.out_manifest)
    out_manifest.parent.mkdir(parents=True, exist_ok=True)
    with out_manifest.open("w", encoding="utf-8") as f:
        for row in manifest_rows:
            f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    if failed_rows:
        failed_manifest = out_manifest.with_suffix(out_manifest.suffix + ".failed")
        with failed_manifest.open("w", encoding="utf-8") as f:
            for row in failed_rows:
                f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")

    hours = sum(float(row["duration_sec"]) for row in manifest_rows) / 3600.0
    print(f"wrote rows={len(manifest_rows)} failed={len(failed_rows)} hours={hours:.4f} manifest={out_manifest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
