#!/usr/bin/env python3
"""Build a gated k2 plan from metadata-only podcast extra candidates."""

from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_IN = ROOT / "catalog" / "podcast_extra_candidate_videos_20260613.tsv"
DEFAULT_OUT_JSONL = ROOT / "catalog" / "k2_podcast_extra_gate_20260613" / "plan.podcast_extra_gate.jsonl"
DEFAULT_OUT_TSV = ROOT / "catalog" / "k2_podcast_extra_gate_20260613" / "plan.podcast_extra_gate.tsv"
DEFAULT_SUMMARY = ROOT / "catalog" / "k2_podcast_extra_gate_20260613" / "plan.podcast_extra_gate.summary.tsv"


def split_langs(value: str) -> list[str]:
    langs = [item.strip() for item in value.split(",") if item.strip()]
    out: list[str] = []
    for lang in langs:
        if lang not in out:
            out.append(lang)
    return out


def plan_row(row: dict[str, str], index: int, cumulative_hours: float) -> dict[str, Any]:
    duration_hours = float(row["duration_hours"])
    duration_sec = int(round(duration_hours * 3600))
    native_langs = split_langs(row.get("native_auto_caption_langs", ""))
    auto_langs = list(native_langs)
    if "ne" in native_langs and "ne-orig" not in auto_langs:
        auto_langs.append("ne-orig")
    caption_pick = "ne-orig" if "ne" in native_langs or "ne-orig" in native_langs else "ne"
    return {
        "video_id": row["video_id"],
        "url": row["source_url"],
        "channel": row["channel"],
        "channel_id": row["channel_id"],
        "title": row["title"],
        "duration_sec": duration_sec,
        "manual_subtitle_langs": split_langs(row.get("manual_caption_langs", "")),
        "auto_caption_langs": auto_langs,
        "caption_class": "auto_caption",
        "asr_use": "bronze_at_ingestion_promote_to_silver_after_alignment_and_committee_agreement",
        "selected": True,
        "duration_hours": duration_hours,
        "caption_pick": caption_pick,
        "caption_prefixes": ["ne"],
        "duration_ok": True,
        "tts_source_policy_version": "2026-06-13",
        "tts_source_policy_decision": "review",
        "tts_source_policy_reasons": ["podcast_extra_native_nepali_caption_metadata_probe"],
        "tts_source_tier": "C",
        "tts_source_type": "podcast/extra_metadata_probe",
        "drop_intro_sec": 90.0,
        "drop_outro_sec": 90.0,
        "caption_pick_kind": "auto",
        "selected_index": index,
        "cumulative_selected_hours": round(cumulative_hours, 6),
        "metadata_probe_native_auto_caption_langs": native_langs,
        "metadata_probe_video_language": row.get("video_language", ""),
        "metadata_probe_upload_date": row.get("upload_date", ""),
        "metadata_probe_counted_tts_silver_hours": float(row.get("counted_tts_silver_hours") or 0.0),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--in-tsv", type=Path, default=DEFAULT_IN)
    parser.add_argument("--out-jsonl", type=Path, default=DEFAULT_OUT_JSONL)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    parser.add_argument("--summary-tsv", type=Path, default=DEFAULT_SUMMARY)
    args = parser.parse_args()

    with args.in_tsv.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    rows = [row for row in rows if float(row.get("counted_tts_silver_hours") or 0.0) == 0.0]
    rows.sort(key=lambda row: (-float(row["duration_hours"]), row["channel"], row["video_id"]))

    out_rows: list[dict[str, Any]] = []
    cumulative = 0.0
    for index, row in enumerate(rows, start=1):
        cumulative += float(row["duration_hours"])
        out_rows.append(plan_row(row, index, cumulative))

    args.out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    with args.out_jsonl.open("w", encoding="utf-8") as f:
        for row in out_rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    tsv_fields = [
        "selected_index",
        "video_id",
        "channel",
        "channel_id",
        "duration_sec",
        "duration_hours",
        "caption_pick",
        "tts_source_tier",
        "cumulative_selected_hours",
        "title",
        "url",
    ]
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, delimiter="\t", fieldnames=tsv_fields)
        writer.writeheader()
        for row in out_rows:
            writer.writerow({field: row.get(field, "") for field in tsv_fields})

    by_channel: dict[str, dict[str, Any]] = defaultdict(lambda: {"videos": 0, "hours": 0.0})
    for row in out_rows:
        item = by_channel[str(row["channel"])]
        item["videos"] += 1
        item["hours"] += float(row["duration_hours"])
    with args.summary_tsv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, delimiter="\t", fieldnames=["channel", "videos", "hours"])
        writer.writeheader()
        for channel, item in sorted(by_channel.items(), key=lambda kv: (-kv[1]["hours"], kv[0])):
            writer.writerow({"channel": channel, "videos": item["videos"], "hours": round(float(item["hours"]), 6)})
        writer.writerow({"channel": "__total__", "videos": len(out_rows), "hours": round(sum(float(row["duration_hours"]) for row in out_rows), 6)})

    print(f"wrote {len(out_rows)} rows / {round(sum(float(row['duration_hours']) for row in out_rows), 6)}h")
    print(args.out_jsonl)


if __name__ == "__main__":
    main()
