#!/usr/bin/env python3
"""Summarize older podcast metadata probes with native Nepali captions."""

from __future__ import annotations

import csv
import json
from collections import defaultdict
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
INPUTS = [
    ROOT / "manifests" / "bronze" / "youtube_podcast_bronze_metadata_20x_high.jsonl",
    ROOT / "manifests" / "bronze" / "youtube_podcast_bronze_metadata_the_doers_100.jsonl",
]
ACTIVE_PLAN = ROOT / "catalog" / "k2_podcast_extra_gate_20260613" / "plan.podcast_extra_gate.jsonl"
OUT = ROOT / "catalog" / "legacy_podcast_native_caption_inventory_20260613.tsv"


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def native_nepali(row: dict[str, Any]) -> bool:
    native = {item.strip() for item in str(row.get("native_auto_caption_langs") or "").split(",") if item.strip()}
    manual = {item.strip() for item in str(row.get("manual_caption_langs") or "").split(",") if item.strip()}
    return bool((native | manual) & {"ne", "ne-NP", "ne-IN", "ne-orig"})


def active_plan_video_ids() -> set[str]:
    ids = set()
    for row in read_jsonl(ACTIVE_PLAN):
        video_id = str(row.get("video_id") or "")
        if video_id:
            ids.add(video_id)
    return ids


def lane_note(channel: str) -> str:
    if channel == "Sushant Pradhan":
        return "already_uploaded_in_asr_base; do_not_count_without_explicit_tts_dedupe_backfill"
    if channel == "The Doers":
        return "overlaps_existing_the_doers_strict_tts_work; use_only_after_dedupe_against_strict_handoffs"
    return "legacy_native_caption_metadata; needs current k2 gate_and_dedupe_before_counting"


def main() -> None:
    active_ids = active_plan_video_ids()
    by_video: dict[str, dict[str, Any]] = {}
    for path in INPUTS:
        for row in read_jsonl(path):
            video_id = str(row.get("video_id") or "")
            if not video_id or row.get("error") or not native_nepali(row):
                continue
            current = by_video.get(video_id)
            if current is None or str(path).endswith("the_doers_100.jsonl"):
                item = dict(row)
                item["_source_file"] = str(path)
                by_video[video_id] = item

    grouped: dict[str, dict[str, Any]] = defaultdict(lambda: {"videos": 0, "hours": 0.0, "active_overlap_videos": 0, "source_files": set()})
    for row in by_video.values():
        channel = str(row.get("channel") or "")
        item = grouped[channel]
        item["videos"] += 1
        item["hours"] += float(row.get("duration_hours") or 0.0)
        item["source_files"].add(row.get("_source_file") or "")
        if str(row.get("video_id") or "") in active_ids:
            item["active_overlap_videos"] += 1

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8", newline="") as f:
        fields = [
            "channel",
            "native_caption_videos",
            "native_caption_hours",
            "active_podcast_extra_overlap_videos",
            "counted_tts_silver_hours",
            "status",
            "source_files",
            "next_action",
        ]
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        for channel, item in sorted(grouped.items(), key=lambda kv: -kv[1]["hours"]):
            writer.writerow(
                {
                    "channel": channel,
                    "native_caption_videos": item["videos"],
                    "native_caption_hours": round(item["hours"], 6),
                    "active_podcast_extra_overlap_videos": item["active_overlap_videos"],
                    "counted_tts_silver_hours": 0,
                    "status": lane_note(channel),
                    "source_files": ";".join(sorted(item["source_files"])),
                    "next_action": "Use as source inventory only; run current native-caption audio gate, source proof, text cleanup, dedupe, listening labels, and handoff before counting.",
                }
            )
    print(OUT)


if __name__ == "__main__":
    main()
