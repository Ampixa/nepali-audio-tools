#!/usr/bin/env python3
"""Build a small, section-limited YouTube listening pack from caption segments."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import subprocess
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


PIPELINE_VERSION = "youtube_listening_sample_pack_v1"
SHEET_FIELDS = [
    "review_index",
    "id",
    "video_id",
    "channel",
    "title",
    "segment_start_sec",
    "segment_end_sec",
    "duration_sec",
    "sample_rate",
    "channels",
    "rights_status",
    "source_url",
    "audio_file",
    "text",
    "label_audio_clean",
    "label_text_match",
    "label_single_speaker",
    "notes",
]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def select_evenly(rows: list[dict[str, Any]], per_video: int) -> list[dict[str, Any]]:
    by_video: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        video_id = str(row.get("video_id") or "")
        if video_id:
            by_video[video_id].append(row)

    selected = []
    for video_id in sorted(by_video):
        video_rows = sorted(by_video[video_id], key=lambda row: float(row["segment_start_sec"]))
        count = min(per_video, len(video_rows))
        indices = {
            round((sample_index + 1) * (len(video_rows) - 1) / (count + 1))
            for sample_index in range(count)
        }
        selected.extend(video_rows[index] for index in sorted(indices))
    return selected


def probe_audio(path: Path, ffprobe: str) -> dict[str, Any]:
    raw = subprocess.check_output(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=sample_rate,channels",
            "-of",
            "json",
            str(path),
        ],
        text=True,
    )
    data = json.loads(raw)
    streams = data.get("streams") or [{}]
    return {
        "audio_duration_sec": round(float((data.get("format") or {}).get("duration") or 0.0), 6),
        "sample_rate": int(streams[0].get("sample_rate") or 0),
        "channels": int(streams[0].get("channels") or 0),
    }


def download_segment(
    row: dict[str, Any],
    audio_dir: Path,
    yt_dlp: str,
    ffprobe: str,
    timeout: int,
) -> tuple[Path, dict[str, Any]]:
    row_id = str(row["id"])
    out_path = audio_dir / f"{row_id}.flac"
    if not out_path.exists():
        for partial in audio_dir.glob(f"{row_id}.*.part"):
            partial.unlink(missing_ok=True)
        start = float(row["segment_start_sec"])
        end = float(row["segment_end_sec"])
        if end <= start:
            raise ValueError(f"invalid segment bounds for {row_id}: {start}..{end}")
        cmd = [
            yt_dlp,
            "--no-progress",
            "--no-playlist",
            "-f",
            "bestaudio/best",
            "--download-sections",
            f"*{start:.3f}-{end:.3f}",
            "--force-keyframes-at-cuts",
            "-x",
            "--audio-format",
            "flac",
            "-o",
            str(audio_dir / f"{row_id}.%(ext)s"),
            row.get("source_url") or f"https://www.youtube.com/watch?v={row['video_id']}",
        ]
        proc = subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip()[-2000:])
    if not out_path.exists() or out_path.stat().st_size == 0:
        raise FileNotFoundError(f"yt-dlp did not produce {out_path}")
    return out_path, probe_audio(out_path, ffprobe)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--pack-dir", type=Path, required=True)
    parser.add_argument("--per-video", type=int, default=3)
    parser.add_argument("--max-total", type=int, default=24)
    parser.add_argument("--evaluation-only", action="store_true")
    parser.add_argument("--yt-dlp", default="yt-dlp")
    parser.add_argument("--ffprobe", default="ffprobe")
    parser.add_argument("--download-timeout", type=int, default=300)
    args = parser.parse_args()

    if args.per_video < 1:
        raise ValueError("--per-video must be positive")
    rows = read_jsonl(args.manifest)
    selected = select_evenly(rows, args.per_video)
    if len(selected) > args.max_total:
        raise ValueError(f"selected {len(selected)} clips, exceeding --max-total={args.max_total}")

    rights = Counter(str(row.get("rights_status") or "unknown_do_not_train") for row in selected)
    restricted = set(rights) - {"redistributable", "research_only"}
    if restricted and not args.evaluation_only:
        raise PermissionError(
            f"restricted rights states {sorted(restricted)} require --evaluation-only"
        )

    args.pack_dir.mkdir(parents=True, exist_ok=True)
    audio_dir = args.pack_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    review_manifest = args.pack_dir / "review_manifest.jsonl"
    review_sheet = args.pack_dir / "review_sheet.tsv"
    summary_path = args.pack_dir / "review_pack_summary.json"
    generated_at = datetime.now(timezone.utc).isoformat()

    output_rows = []
    failures = []
    for index, row in enumerate(selected, 1):
        try:
            audio_path, audio = download_segment(
                row, audio_dir, args.yt_dlp, args.ffprobe, args.download_timeout
            )
        except Exception as exc:
            failures.append({"id": str(row.get("id") or ""), "error": f"{type(exc).__name__}: {exc}"})
            continue
        output = dict(row)
        output.update(
            {
                "review_index": index,
                "usage_scope": "evaluation_only" if args.evaluation_only else "rights_permitted",
                "audio_available": True,
                "audio_filepath": str(audio_path.resolve()),
                "review_audio_file": str(Path("audio") / audio_path.name),
                "audio_sha256": sha256_file(audio_path),
                "audio_bytes": audio_path.stat().st_size,
                "audio_duration_sec": audio["audio_duration_sec"],
                "sample_rate": audio["sample_rate"],
                "channels": audio["channels"],
                "listening_pack_generated_at": generated_at,
                "listening_pack_pipeline_version": PIPELINE_VERSION,
            }
        )
        output_rows.append(output)

    with review_manifest.open("w", encoding="utf-8") as mf, review_sheet.open(
        "w", encoding="utf-8", newline=""
    ) as sf:
        writer = csv.DictWriter(sf, fieldnames=SHEET_FIELDS, delimiter="\t")
        writer.writeheader()
        for row in output_rows:
            mf.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
            writer.writerow(
                {
                    "review_index": row["review_index"],
                    "id": row["id"],
                    "video_id": row["video_id"],
                    "channel": row.get("channel") or "",
                    "title": row.get("title") or "",
                    "segment_start_sec": row["segment_start_sec"],
                    "segment_end_sec": row["segment_end_sec"],
                    "duration_sec": row["duration_sec"],
                    "sample_rate": row["sample_rate"],
                    "channels": row["channels"],
                    "rights_status": row["rights_status"],
                    "source_url": row["source_url"],
                    "audio_file": row["review_audio_file"],
                    "text": row["text"],
                    "label_audio_clean": "",
                    "label_text_match": "",
                    "label_single_speaker": "",
                    "notes": "",
                }
            )

    summary = {
        "status": "ready_for_human_review" if output_rows and not failures else "incomplete",
        "pipeline_version": PIPELINE_VERSION,
        "generated_at": generated_at,
        "usage_scope": "evaluation_only" if args.evaluation_only else "rights_permitted",
        "source_manifest": str(args.manifest.resolve()),
        "source_manifest_sha256": sha256_file(args.manifest),
        "per_video": args.per_video,
        "max_total": args.max_total,
        "selected_rows": len(selected),
        "materialized_rows": len(output_rows),
        "failed_rows": len(failures),
        "failures": failures,
        "rights_status_counts": dict(sorted(rights.items())),
        "sample_hours": round(sum(float(row["audio_duration_sec"]) for row in output_rows) / 3600.0, 6),
        "sample_rate_counts": dict(sorted(Counter(str(row["sample_rate"]) for row in output_rows).items())),
        "channel_counts": dict(sorted(Counter(str(row["channels"]) for row in output_rows).items())),
        "review_manifest": str(review_manifest.resolve()),
        "review_manifest_sha256": sha256_file(review_manifest),
        "review_sheet": str(review_sheet.resolve()),
        "audio_dir": str(audio_dir.resolve()),
        "labeled_rows": 0,
        "unlabeled_rows": len(output_rows),
        "counted_clean_hours": 0.0,
        "counting_rule": (
            "Evaluation samples count zero clean hours until rights, machine quality, human labels, "
            "dedupe, and final packaging pass."
        ),
    }
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if summary["status"] == "ready_for_human_review" else 1


if __name__ == "__main__":
    raise SystemExit(main())
