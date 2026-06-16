#!/usr/bin/env python3
"""Estimate fresh ceiling for legacy podcast metadata before re-gating."""

from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_INPUTS = [
    ROOT / "manifests" / "bronze" / "youtube_podcast_bronze_metadata_20x_high.jsonl",
    ROOT / "manifests" / "bronze" / "youtube_podcast_bronze_metadata_the_doers_100.jsonl",
]
DEFAULT_OUT_JSON = CATALOG / "legacy_podcast_fresh_ceiling_audit_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "legacy_podcast_fresh_ceiling_audit_20260614.tsv"
PLAN_PATHS = [
    CATALOG / "k2_broader_review_audio_v1_20260612" / "plan.review_sample.jsonl",
    CATALOG / "k2_broader_review_batch2_after_active90_20260612" / "plan.review_sample_broader_batch2_after_active90.jsonl",
    CATALOG / "k2_broader_remaining_after_batch2_20260613" / "plan.broader_remaining_after_batch2.jsonl",
    CATALOG / "k2_candidate_deep_20260612" / "plan.candidate_after_listening_deep.jsonl",
    CATALOG / "k2_candidate_after_listening_combined_20260612" / "plan.candidate_after_listening_bulk_combined.jsonl",
    CATALOG / "k2_podcast_extra_gate_20260613" / "plan.podcast_extra_gate.jsonl",
    CATALOG / "k2_podcast_extra_incremental_dabali_20260613" / "plan.podcast_extra_incremental_dabali.jsonl",
]
STRICT_HANDOFF_SUMMARIES = [
    CATALOG / "k2_handoff_summaries_20260612" / "no_girish_handoff_summary.json",
    CATALOG / "k2_handoff_summaries_20260612" / "clean500_download_v1_handoff_summary.json",
    CATALOG / "k2_handoff_summaries_20260612" / "tierb_handoff_summary.json",
]


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def native_nepali(row: dict[str, Any]) -> bool:
    native = {item.strip() for item in str(row.get("native_auto_caption_langs") or "").split(",") if item.strip()}
    manual = {item.strip() for item in str(row.get("manual_caption_langs") or "").split(",") if item.strip()}
    return bool((native | manual) & {"ne", "ne-NP", "ne-IN", "ne-orig"})


def planned_video_ids() -> set[str]:
    ids: set[str] = set()
    for path in PLAN_PATHS:
        for row in read_jsonl(path):
            video_id = str(row.get("video_id") or "")
            if video_id:
                ids.add(video_id)
    return ids


def strict_channel_hours() -> dict[str, float]:
    out: dict[str, float] = defaultdict(float)
    for path in STRICT_HANDOFF_SUMMARIES:
        if not path.exists():
            continue
        data = read_json(path)
        for channel, item in (data.get("channels") or {}).items():
            out[channel] += float((item.get("pass") or {}).get("hours") or 0.0)
    return {channel: round(hours, 6) for channel, hours in out.items()}


def row_status(channel: str, planned_overlap: bool, strict_hours: float) -> str:
    if planned_overlap:
        return "already_in_current_plan"
    if channel == "Sushant Pradhan":
        return "exclude_channel_already_accepted_asr"
    if channel == "The Doers":
        return "exclude_channel_old_strict_tts_overlap"
    if strict_hours > 0:
        return "channel_has_old_strict_tts_overlap_needs_video_level_dedupe"
    return "legacy_requeue_candidate"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    plans = planned_video_ids()
    strict_hours = strict_channel_hours()
    by_video: dict[str, dict[str, Any]] = {}
    for path in DEFAULT_INPUTS:
        for row in read_jsonl(path):
            video_id = str(row.get("video_id") or "")
            if not video_id or row.get("error") or not native_nepali(row):
                continue
            current = by_video.get(video_id)
            if current is None or str(path).endswith("the_doers_100.jsonl"):
                item = dict(row)
                item["_source_file"] = str(path)
                by_video[video_id] = item

    rows: list[dict[str, Any]] = []
    for row in by_video.values():
        channel = str(row.get("channel") or "")
        planned_overlap = str(row.get("video_id") or "") in plans
        old_hours = strict_hours.get(channel, 0.0)
        status = row_status(channel, planned_overlap, old_hours)
        rows.append(
            {
                "video_id": row.get("video_id") or "",
                "channel": channel,
                "duration_hours": round(float(row.get("duration_hours") or 0.0), 6),
                "native_auto_caption_langs": row.get("native_auto_caption_langs") or "",
                "manual_caption_langs": row.get("manual_caption_langs") or "",
                "current_plan_video_overlap": planned_overlap,
                "old_strict_channel_hours": old_hours,
                "status": status,
                "source_file": row.get("_source_file") or "",
                "title": row.get("title") or "",
            }
        )

    by_channel: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "videos": 0,
            "hours": 0.0,
            "current_plan_overlap_videos": 0,
            "current_plan_overlap_hours": 0.0,
            "legacy_requeue_candidate_videos": 0,
            "legacy_requeue_candidate_hours": 0.0,
            "channel_has_old_strict_tts_overlap_videos": 0,
            "channel_has_old_strict_tts_overlap_hours": 0.0,
            "excluded_channel_videos": 0,
            "excluded_channel_hours": 0.0,
            "old_strict_channel_hours": 0.0,
        }
    )
    for row in rows:
        item = by_channel[row["channel"]]
        hours = float(row["duration_hours"])
        item["videos"] += 1
        item["hours"] += hours
        item["old_strict_channel_hours"] = max(float(item["old_strict_channel_hours"]), float(row["old_strict_channel_hours"]))
        if row["current_plan_video_overlap"]:
            item["current_plan_overlap_videos"] += 1
            item["current_plan_overlap_hours"] += hours
        if row["status"] == "legacy_requeue_candidate":
            item["legacy_requeue_candidate_videos"] += 1
            item["legacy_requeue_candidate_hours"] += hours
        elif row["status"] == "channel_has_old_strict_tts_overlap_needs_video_level_dedupe":
            item["channel_has_old_strict_tts_overlap_videos"] += 1
            item["channel_has_old_strict_tts_overlap_hours"] += hours
        elif row["status"].startswith("exclude_channel"):
            item["excluded_channel_videos"] += 1
            item["excluded_channel_hours"] += hours

    channel_rows = [
        {
            "channel": channel,
            **{
                key: (round(value, 6) if isinstance(value, float) else value)
                for key, value in values.items()
            },
        }
        for channel, values in sorted(by_channel.items(), key=lambda item: (-item[1]["hours"], item[0]))
    ]
    status_hours: dict[str, float] = defaultdict(float)
    status_videos: dict[str, int] = defaultdict(int)
    for row in rows:
        status_hours[row["status"]] += float(row["duration_hours"])
        status_videos[row["status"]] += 1

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "gross_legacy_native_caption_videos": len(rows),
        "gross_legacy_native_caption_hours": round(sum(float(row["duration_hours"]) for row in rows), 6),
        "current_plan_video_overlap_videos": status_videos["already_in_current_plan"],
        "current_plan_video_overlap_hours": round(status_hours["already_in_current_plan"], 6),
        "excluded_already_accepted_or_old_strict_videos": status_videos["exclude_channel_already_accepted_asr"]
        + status_videos["exclude_channel_old_strict_tts_overlap"],
        "excluded_already_accepted_or_old_strict_hours": round(
            status_hours["exclude_channel_already_accepted_asr"]
            + status_hours["exclude_channel_old_strict_tts_overlap"],
            6,
        ),
        "old_strict_overlap_risk_videos": status_videos["channel_has_old_strict_tts_overlap_needs_video_level_dedupe"],
        "old_strict_overlap_risk_hours": round(status_hours["channel_has_old_strict_tts_overlap_needs_video_level_dedupe"], 6),
        "legacy_requeue_candidate_videos": status_videos["legacy_requeue_candidate"],
        "legacy_requeue_candidate_hours": round(status_hours["legacy_requeue_candidate"], 6),
        "channel_adjusted_fresh_ceiling_hours": round(
            status_hours["legacy_requeue_candidate"]
            + status_hours["channel_has_old_strict_tts_overlap_needs_video_level_dedupe"],
            6,
        ),
        "conservative_fresh_ceiling_hours": round(status_hours["legacy_requeue_candidate"], 6),
        "counted_clean_hours": 0.0,
        "status_counts": {status: status_videos[status] for status in sorted(status_videos)},
        "status_hours": {status: round(status_hours[status], 6) for status in sorted(status_hours)},
        "channel_rows": channel_rows,
        "counting_rule": "Legacy podcast metadata counts 0h until a current k2 gate proves source captions, audio quality, text cleanup, exact dedupe, listening labels, and final handoff.",
        "known_holes": [
            "Old strict TTS overlap for Paradygm is only channel-level in local artifacts; video-level overlap still needs remote/source manifest comparison.",
            "The Doers and Sushant are excluded from the requeue ceiling because they are already represented by old strict TTS or accepted ASR accounting.",
            "The conservative ceiling keeps only channels with no local strict/accepted overlap signal.",
        ],
    }

    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        fieldnames = [
            "channel",
            "videos",
            "hours",
            "current_plan_overlap_videos",
            "current_plan_overlap_hours",
            "legacy_requeue_candidate_videos",
            "legacy_requeue_candidate_hours",
            "channel_has_old_strict_tts_overlap_videos",
            "channel_has_old_strict_tts_overlap_hours",
            "excluded_channel_videos",
            "excluded_channel_hours",
            "old_strict_channel_hours",
        ]
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter="\t")
        writer.writeheader()
        writer.writerows(channel_rows)
    print(args.out_json)
    print(args.out_tsv)


if __name__ == "__main__":
    main()
