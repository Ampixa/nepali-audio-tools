#!/usr/bin/env python3
"""Build ranked candidate shortlists from the extra podcast metadata probe."""

from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_METADATA = ROOT / "manifests" / "bronze" / "podcast_extra_20260613_metadata.jsonl"
DEFAULT_CHANNEL_OUT = ROOT / "catalog" / "podcast_extra_candidate_channels_20260613.tsv"
DEFAULT_VIDEO_OUT = ROOT / "catalog" / "podcast_extra_candidate_videos_20260613.tsv"


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def has_native_nepali_caption(row: dict[str, Any]) -> bool:
    if not row.get("has_nepali_caption"):
        return False
    native = {item.strip() for item in str(row.get("native_auto_caption_langs") or "").split(",") if item.strip()}
    manual = {item.strip() for item in str(row.get("manual_caption_langs") or "").split(",") if item.strip()}
    return bool(native & {"ne", "ne-orig"} or manual & {"ne", "ne-orig"})


def write_tsv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, delimiter="\t", fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--metadata", type=Path, default=DEFAULT_METADATA)
    parser.add_argument("--channel-out", type=Path, default=DEFAULT_CHANNEL_OUT)
    parser.add_argument("--video-out", type=Path, default=DEFAULT_VIDEO_OUT)
    args = parser.parse_args()

    rows = read_jsonl(args.metadata)
    candidates = [row for row in rows if has_native_nepali_caption(row) and not row.get("error")]

    by_channel: dict[str, dict[str, Any]] = {}
    titles_by_channel: dict[str, list[str]] = defaultdict(list)
    for row in candidates:
        channel_id = str(row.get("channel_id") or "")
        item = by_channel.setdefault(
            channel_id,
            {
                "channel_id": channel_id,
                "channel": row.get("channel") or "",
                "candidate_priority": row.get("candidate_priority") or "",
                "candidate_type": row.get("candidate_type") or "",
                "caption_candidate_videos": 0,
                "caption_candidate_hours": 0.0,
                "gross_probe_hours": 0.0,
                "native_caption_langs": set(),
                "video_ids": [],
                "counted_tts_silver_hours": 0,
                "next_action": "dedupe against existing YouTube/TTS lanes, then schedule caption/audio gate run; count 0 hours until promotion/audit/proof/dedupe/listening pass",
            },
        )
        item["caption_candidate_videos"] += 1
        item["caption_candidate_hours"] += float(row.get("duration_hours") or 0.0)
        item["gross_probe_hours"] += float(row.get("duration_hours") or 0.0)
        item["video_ids"].append(row.get("video_id") or "")
        for lang in str(row.get("native_auto_caption_langs") or "").split(","):
            if lang.strip():
                item["native_caption_langs"].add(lang.strip())
        for lang in str(row.get("manual_caption_langs") or "").split(","):
            if lang.strip():
                item["native_caption_langs"].add(lang.strip())
        if len(titles_by_channel[channel_id]) < 5:
            titles_by_channel[channel_id].append(str(row.get("title") or ""))

    channel_rows = []
    for item in by_channel.values():
        channel_rows.append(
            {
                **item,
                "caption_candidate_hours": round(item["caption_candidate_hours"], 6),
                "gross_probe_hours": round(item["gross_probe_hours"], 6),
                "native_caption_langs": ",".join(sorted(item["native_caption_langs"])),
                "video_ids": ",".join(item["video_ids"]),
                "sample_titles": " | ".join(titles_by_channel[item["channel_id"]]),
            }
        )
    channel_rows.sort(key=lambda row: (-float(row["caption_candidate_hours"]), row["channel"]))

    video_rows = []
    for row in sorted(candidates, key=lambda item: (str(item.get("channel") or ""), -float(item.get("duration_hours") or 0.0))):
        video_rows.append(
            {
                "channel": row.get("channel") or "",
                "channel_id": row.get("channel_id") or "",
                "video_id": row.get("video_id") or "",
                "duration_hours": round(float(row.get("duration_hours") or 0.0), 6),
                "upload_date": row.get("upload_date") or "",
                "native_auto_caption_langs": row.get("native_auto_caption_langs") or "",
                "manual_caption_langs": row.get("manual_caption_langs") or "",
                "video_language": row.get("video_language") or "",
                "title": row.get("title") or "",
                "source_url": row.get("source_url") or row.get("webpage_url") or "",
                "counted_tts_silver_hours": 0,
            }
        )

    write_tsv(
        args.channel_out,
        channel_rows,
        [
            "channel_id",
            "channel",
            "candidate_priority",
            "candidate_type",
            "caption_candidate_videos",
            "caption_candidate_hours",
            "gross_probe_hours",
            "native_caption_langs",
            "counted_tts_silver_hours",
            "next_action",
            "video_ids",
            "sample_titles",
        ],
    )
    write_tsv(
        args.video_out,
        video_rows,
        [
            "channel",
            "channel_id",
            "video_id",
            "duration_hours",
            "upload_date",
            "native_auto_caption_langs",
            "manual_caption_langs",
            "video_language",
            "title",
            "source_url",
            "counted_tts_silver_hours",
        ],
    )

    print(f"channels\t{len(channel_rows)}")
    print(f"videos\t{len(video_rows)}")
    print(f"caption_candidate_hours\t{round(sum(float(row['caption_candidate_hours']) for row in channel_rows), 6)}")
    print(f"channel_out\t{args.channel_out}")
    print(f"video_out\t{args.video_out}")


if __name__ == "__main__":
    main()
