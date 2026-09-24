#!/usr/bin/env python3
"""Discover and deduplicate YouTube channels from evidence-bearing search hits."""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]


def read_queries(path: Path, priorities: set[int] | None) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    if priorities:
        rows = [row for row in rows if int(row["priority"]) in priorities]
    return rows


def search(yt_dlp: str, query: str, limit: int, timeout: int) -> list[dict[str, Any]]:
    cmd = [
        yt_dlp,
        "--flat-playlist",
        "--playlist-end",
        str(limit),
        "--dump-single-json",
        f"ytsearch{limit}:{query}",
    ]
    raw = subprocess.check_output(cmd, text=True, stderr=subprocess.PIPE, timeout=timeout)
    data = json.loads(raw)
    return [entry for entry in data.get("entries", []) if entry]


def channel_url(channel_id: str) -> str:
    return f"https://www.youtube.com/channel/{channel_id}"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--queries",
        type=Path,
        default=ROOT / "sources" / "nepali_tts_source_queries.tsv",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=ROOT / "manifests" / "bronze" / "nepali_tts_source_search_hits.jsonl",
    )
    parser.add_argument(
        "--channels-out",
        type=Path,
        default=ROOT / "manifests" / "bronze" / "nepali_tts_source_search_channels.tsv",
    )
    parser.add_argument("--yt-dlp", default="yt-dlp")
    parser.add_argument("--per-query", type=int, default=20)
    parser.add_argument("--priorities", default="1,2,3,4")
    parser.add_argument("--timeout", type=int, default=120)
    args = parser.parse_args()

    priorities = {int(item) for item in args.priorities.split(",") if item.strip()}
    queries = read_queries(args.queries, priorities)
    discovered_at = datetime.now(timezone.utc).isoformat()
    hits: list[dict[str, Any]] = []
    errors: list[str] = []

    for item in queries:
        print(f"query={item['query_id']} category={item['category']}")
        try:
            entries = search(args.yt_dlp, item["query"], args.per_query, args.timeout)
        except Exception as exc:  # noqa: BLE001 - preserve failed queries in output
            errors.append(f"{item['query_id']}:{type(exc).__name__}:{exc}")
            continue
        for rank, entry in enumerate(entries, start=1):
            channel_id = entry.get("channel_id") or entry.get("uploader_id")
            if not channel_id or not str(channel_id).startswith("UC"):
                continue
            video_id = entry.get("id")
            hits.append(
                {
                    "query_id": item["query_id"],
                    "query": item["query"],
                    "category": item["category"],
                    "priority": int(item["priority"]),
                    "search_rank": rank,
                    "channel": entry.get("channel") or entry.get("uploader"),
                    "channel_id": channel_id,
                    "channel_url": channel_url(str(channel_id)),
                    "video_id": video_id,
                    "video_url": f"https://www.youtube.com/watch?v={video_id}" if video_id else None,
                    "title": entry.get("title"),
                    "duration_sec": entry.get("duration"),
                    "discovered_at": discovered_at,
                }
            )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as f:
        for row in hits:
            f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")

    grouped: dict[str, dict[str, Any]] = {}
    categories: dict[str, set[str]] = defaultdict(set)
    query_ids: dict[str, set[str]] = defaultdict(set)
    titles: dict[str, list[str]] = defaultdict(list)
    durations: dict[str, float] = defaultdict(float)
    for row in hits:
        channel_id = str(row["channel_id"])
        grouped.setdefault(
            channel_id,
            {
                "channel": row["channel"] or "",
                "channel_id": channel_id,
                "channel_url": row["channel_url"],
                "best_priority": row["priority"],
                "search_hits": 0,
            },
        )
        grouped[channel_id]["best_priority"] = min(grouped[channel_id]["best_priority"], row["priority"])
        grouped[channel_id]["search_hits"] += 1
        categories[channel_id].add(str(row["category"]))
        query_ids[channel_id].add(str(row["query_id"]))
        durations[channel_id] += float(row.get("duration_sec") or 0)
        if row.get("title") and len(titles[channel_id]) < 5:
            titles[channel_id].append(str(row["title"]))

    channel_rows = []
    for channel_id, row in grouped.items():
        channel_rows.append(
            {
                **row,
                "categories": ",".join(sorted(categories[channel_id])),
                "query_ids": ",".join(sorted(query_ids[channel_id])),
                "sample_hit_hours": round(durations[channel_id] / 3600.0, 3),
                "sample_titles": " | ".join(titles[channel_id]),
                "verification_status": "search_lead_unverified",
                "discovered_at": discovered_at,
            }
        )
    channel_rows.sort(key=lambda row: (row["best_priority"], -row["search_hits"], row["channel"]))

    args.channels_out.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "channel",
        "channel_id",
        "channel_url",
        "best_priority",
        "categories",
        "search_hits",
        "query_ids",
        "sample_hit_hours",
        "verification_status",
        "discovered_at",
        "sample_titles",
    ]
    with args.channels_out.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows(channel_rows)

    print(f"queries={len(queries)} hits={len(hits)} channels={len(channel_rows)} errors={len(errors)}")
    for error in errors:
        print(f"error={error}")
    print(f"hits_out={args.out}")
    print(f"channels_out={args.channels_out}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
