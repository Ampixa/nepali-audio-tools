#!/usr/bin/env python3
"""Summarize residual native-caption source pools after completed TTS gates."""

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
DEFAULT_BROAD_POLICY = CATALOG / "k2_broader_discovery_20260612" / "plan.tts_policy.jsonl"
DEFAULT_PODCAST_TOP50 = CATALOG / "podcast_extra_candidate_videos_top50_20260613.tsv"
DEFAULT_OUT_JSON = CATALOG / "tts_residual_source_pools_20260613.json"
DEFAULT_OUT_TSV = CATALOG / "tts_residual_source_pools_20260613.tsv"

DEFAULT_PLAN_PATHS = [
    CATALOG / "k2_broader_review_audio_v1_20260612" / "plan.review_sample.jsonl",
    CATALOG / "k2_broader_review_batch2_after_active90_20260612" / "plan.review_sample_broader_batch2_after_active90.jsonl",
    CATALOG / "k2_broader_remaining_after_batch2_20260613" / "plan.broader_remaining_after_batch2.jsonl",
    CATALOG / "k2_candidate_deep_20260612" / "plan.candidate_after_listening_deep.jsonl",
    CATALOG / "k2_candidate_after_listening_combined_20260612" / "plan.candidate_after_listening_bulk_combined.jsonl",
    CATALOG / "k2_podcast_extra_gate_20260613" / "plan.podcast_extra_gate.jsonl",
    CATALOG / "k2_podcast_extra_incremental_dabali_20260613" / "plan.podcast_extra_incremental_dabali.jsonl",
]

PODCAST_COMPLETED_PLAN_PATHS = [
    CATALOG / "k2_podcast_extra_gate_20260613" / "plan.podcast_extra_gate.jsonl",
    CATALOG / "k2_podcast_extra_incremental_dabali_20260613" / "plan.podcast_extra_incremental_dabali.jsonl",
]


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not path.exists():
        return rows
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def read_tsv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def duration_hours(row: dict[str, Any]) -> float:
    if row.get("duration_hours") is not None:
        return float(row.get("duration_hours") or 0.0)
    if row.get("duration_sec") is not None:
        return float(row.get("duration_sec") or 0.0) / 3600.0
    return 0.0


def planned_video_ids(paths: list[Path]) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for path in paths:
        for row in read_jsonl(path):
            video_id = str(row.get("video_id") or "")
            if video_id:
                out.setdefault(video_id, set()).add(path.name)
    return out


def summarize_by_channel(rows: list[dict[str, Any]], limit: int = 25) -> list[dict[str, Any]]:
    by_channel: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    for row in rows:
        channel = str(row.get("channel") or "")
        by_channel[channel][0] += 1
        by_channel[channel][1] += duration_hours(row)
    return [
        {"channel": channel, "videos": int(values[0]), "hours": round(values[1], 6)}
        for channel, values in sorted(by_channel.items(), key=lambda item: (-item[1][1], item[0]))[:limit]
    ]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--broad-policy", type=Path, default=DEFAULT_BROAD_POLICY)
    parser.add_argument("--podcast-top50", type=Path, default=DEFAULT_PODCAST_TOP50)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    all_planned = planned_video_ids(DEFAULT_PLAN_PATHS)
    podcast_planned = planned_video_ids(PODCAST_COMPLETED_PLAN_PATHS)

    broad_rows = read_jsonl(args.broad_policy)
    broad_review = [row for row in broad_rows if row.get("tts_source_policy_decision") == "review"]
    broad_review_neorig = [
        row
        for row in broad_review
        if "ne-orig" in set(row.get("auto_caption_langs") or []) and bool(row.get("duration_ok"))
    ]
    broad_residual = [row for row in broad_review_neorig if str(row.get("video_id") or "") not in all_planned]

    podcast_rows = read_tsv(args.podcast_top50)
    podcast_native = [
        row
        for row in podcast_rows
        if row.get("video_id") and "ne" in {item.strip() for item in (row.get("native_auto_caption_langs") or "").split(",") if item.strip()}
    ]
    podcast_residual = [row for row in podcast_native if str(row.get("video_id") or "") not in podcast_planned]

    rows = [
        {
            "pool": "broader_policy_review_neorig_residual",
            "source_rows": len(broad_review_neorig),
            "source_hours": round(sum(duration_hours(row) for row in broad_review_neorig), 6),
            "already_planned_rows": len(broad_review_neorig) - len(broad_residual),
            "residual_rows": len(broad_residual),
            "residual_hours": round(sum(duration_hours(row) for row in broad_residual), 6),
            "status": "exhausted" if not broad_residual else "needs_plan",
            "evidence": str(args.broad_policy),
            "next_action": "No non-guarded broad ne-orig residual remains; use guarded candidate_after_listening_combined only after listening-review approval.",
        },
        {
            "pool": "podcast_extra_top50_native_residual",
            "source_rows": len(podcast_native),
            "source_hours": round(sum(duration_hours(row) for row in podcast_native), 6),
            "already_planned_rows": len(podcast_native) - len(podcast_residual),
            "residual_rows": len(podcast_residual),
            "residual_hours": round(sum(duration_hours(row) for row in podcast_residual), 6),
            "status": "exhausted" if not podcast_residual else "needs_plan",
            "evidence": str(args.podcast_top50),
            "next_action": "Podcast top-50 native-caption pool is exhausted by podcast_extra_20260613 plus Dabali incremental gates.",
        },
    ]

    report = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "scope": "Residual native-caption source pools after completed or guarded TTS plans; ASR and final TTS-base counts are separate.",
        "planned_video_ids": len(all_planned),
        "residual_candidate_hours": round(sum(float(row["residual_hours"]) for row in rows), 6),
        "pools": rows,
        "top_broad_residual_channels": summarize_by_channel(broad_residual),
        "top_podcast_residual_channels": summarize_by_channel(podcast_residual),
        "counting_rule": "Residual rows count 0 TTS silver hours until a new isolated k2 gate passes promotion/audit/source proof/text cleanup/dedupe/listening/handoff.",
    }

    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        fieldnames = [
            "pool",
            "source_rows",
            "source_hours",
            "already_planned_rows",
            "residual_rows",
            "residual_hours",
            "status",
            "evidence",
            "next_action",
        ]
        writer = csv.DictWriter(f, delimiter="\t", fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
