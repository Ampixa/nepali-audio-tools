#!/usr/bin/env python3
"""Build compact status tables for the k2 broader-review audio run."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RUN_DIR = ROOT / "catalog" / "k2_broader_review_audio_v1_20260612"


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def read_plan(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8", newline="") as f:
        return {row["video_id"]: row for row in csv.DictReader(f, delimiter="\t")}


def write_channel_summary(run_dir: Path, rows: list[dict], plan: dict[str, dict]) -> None:
    by_channel: dict[str, dict] = {}
    for row in rows:
        video_id = row.get("video_id", "")
        plan_row = plan.get(video_id, {})
        channel = plan_row.get("channel") or "UNKNOWN"
        current = by_channel.setdefault(
            channel,
            {
                "channel": channel,
                "downloaded_videos": 0,
                "download_failures": 0,
                "planned_hours_downloaded": 0.0,
                "tts_source_tiers": set(),
                "video_ids": [],
            },
        )
        current["downloaded_videos"] += 1
        current["download_failures"] += int(row.get("return_code") != 0)
        duration_sec = float(row.get("planned_duration_sec") or plan_row.get("duration_sec") or 0)
        current["planned_hours_downloaded"] += duration_sec / 3600.0
        if plan_row.get("tts_source_tier"):
            current["tts_source_tiers"].add(plan_row["tts_source_tier"])
        current["video_ids"].append(video_id)

    out = run_dir / "download_status_by_channel.tsv"
    with out.open("w", encoding="utf-8", newline="") as f:
        fieldnames = [
            "channel",
            "downloaded_videos",
            "download_failures",
            "planned_hours_downloaded",
            "tts_source_tiers",
            "video_ids",
        ]
        writer = csv.DictWriter(f, delimiter="\t", fieldnames=fieldnames)
        writer.writeheader()
        for item in sorted(by_channel.values(), key=lambda x: (-x["planned_hours_downloaded"], x["channel"])):
            writer.writerow(
                {
                    "channel": item["channel"],
                    "downloaded_videos": item["downloaded_videos"],
                    "download_failures": item["download_failures"],
                    "planned_hours_downloaded": f"{item['planned_hours_downloaded']:.4f}",
                    "tts_source_tiers": ",".join(sorted(item["tts_source_tiers"])),
                    "video_ids": ",".join(item["video_ids"]),
                }
            )


def write_status(args: argparse.Namespace, run_dir: Path, rows: list[dict], plan: dict[str, dict]) -> None:
    planned_total = len(plan) or int(args.planned_videos)
    planned_hours_total = sum(float(row.get("duration_sec") or 0) for row in plan.values()) / 3600.0
    if args.planned_hours_total is not None:
        planned_hours_total = args.planned_hours_total
    downloaded_hours = sum(float(row.get("planned_duration_sec") or 0) for row in rows) / 3600.0
    failures = sum(1 for row in rows if row.get("return_code") != 0)
    checked_at = args.checked_at or datetime.now().astimezone().isoformat(timespec="seconds")

    fieldnames = [
        "checked_at_local",
        "status",
        "pid",
        "downloaded_videos",
        "planned_videos",
        "download_failures",
        "planned_hours_downloaded",
        "planned_hours_total",
        "current_phase",
        "clean_hours_counted",
        "transcript_policy",
        "next_expected_artifacts",
        "notes",
    ]
    status_row = {
        "checked_at_local": checked_at,
        "status": args.status,
        "pid": args.pid,
        "downloaded_videos": len(rows),
        "planned_videos": planned_total,
        "download_failures": failures,
        "planned_hours_downloaded": f"{downloaded_hours:.4f}",
        "planned_hours_total": f"{planned_hours_total:.4f}",
        "current_phase": args.phase,
        "clean_hours_counted": f"{args.clean_hours:.4g}",
        "transcript_policy": "ne-orig original Nepali captions only; generic/translated YouTube ne captions stay out unless manually reviewed",
        "next_expected_artifacts": "segmentation summary, AST music/noise summary, diarization summary, promotion summary, audit_summary.json",
        "notes": args.notes,
    }

    out = run_dir / "status.tsv"
    with out.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, delimiter="\t", fieldnames=fieldnames)
        writer.writeheader()
        writer.writerow(status_row)

    if not args.no_history:
        history = run_dir / "status_history.tsv"
        existing_checked_at = set()
        if history.exists():
            with history.open("r", encoding="utf-8", newline="") as f:
                existing_checked_at = {row["checked_at_local"] for row in csv.DictReader(f, delimiter="\t")}
        with history.open("a", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, delimiter="\t", fieldnames=fieldnames)
            if not existing_checked_at:
                writer.writeheader()
            if checked_at not in existing_checked_at:
                writer.writerow(status_row)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-dir", type=Path, default=DEFAULT_RUN_DIR)
    parser.add_argument("--status", default="running")
    parser.add_argument("--pid", default="87216")
    parser.add_argument("--phase", default="download")
    parser.add_argument("--clean-hours", type=float, default=0.0)
    parser.add_argument("--planned-videos", type=int, default=90)
    parser.add_argument("--planned-hours-total", type=float, default=129.4817)
    parser.add_argument("--checked-at")
    parser.add_argument("--notes", required=True)
    parser.add_argument("--no-history", action="store_true", help="Do not append the current status row to status_history.tsv.")
    args = parser.parse_args()

    run_dir = args.run_dir
    rows = read_jsonl(run_dir / "download_status.jsonl")
    plan = read_plan(run_dir / "plan.review_sample.tsv")
    write_channel_summary(run_dir, rows, plan)
    write_status(args, run_dir, rows, plan)


if __name__ == "__main__":
    main()
