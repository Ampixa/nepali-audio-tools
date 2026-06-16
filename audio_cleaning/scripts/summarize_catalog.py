#!/usr/bin/env python3
"""Summarize local HF clean-audio manifests into compact catalog tables."""

from __future__ import annotations

import csv
import json
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean


ROOT = Path(__file__).resolve().parents[1]
JSONL_ROOT = ROOT / "catalog" / "hf_jsonl" / "clean" / "v1"
MANIFEST_ROOT = ROOT / "catalog" / "hf_manifests" / "clean" / "v1"
OUT = ROOT / "catalog"


def read_jsonl(path: Path):
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                yield json.loads(line)


def duration(row: dict) -> float:
    value = row.get("duration_sec", row.get("duration", 0.0))
    return float(value or 0.0)


def load_manifest_hours(dataset: str) -> float | None:
    path = MANIFEST_ROOT / dataset / "manifest.json"
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    return data.get("hours")


def summarize_dataset(path: Path) -> dict:
    dataset = path.stem
    rows = 0
    hours = 0.0
    ids = set()
    videos = set()
    channels = Counter()
    tiers = Counter()
    sources = Counter()
    decisions = Counter()
    cers = []
    dnsmos = defaultdict(list)
    dup_keys = Counter()

    for row in read_jsonl(path):
        rows += 1
        dur = duration(row)
        hours += dur / 3600.0
        if row.get("id"):
            ids.add(row["id"])
        if row.get("video_id"):
            videos.add(row["video_id"])
        if row.get("channel"):
            channels[row["channel"]] += 1
        if row.get("tier"):
            tiers[row["tier"]] += 1
        if row.get("source"):
            sources[row["source"]] += 1
        if row.get("committee_decision"):
            decisions[row["committee_decision"]] += 1
        if row.get("quality", {}).get("source_caption_promotion_decision"):
            decisions[row["quality"]["source_caption_promotion_decision"]] += 1
        if row.get("max_pairwise_cer") is not None:
            cers.append(float(row["max_pairwise_cer"]))
        for key in ("ovrl", "sig", "bak", "p808"):
            if row.get(key) is not None:
                dnsmos[key].append(float(row[key]))
        if row.get("video_id") and row.get("segment_start_sec") is not None and row.get("segment_end_sec") is not None:
            dup_keys[(row["video_id"], round(float(row["segment_start_sec"]), 2), round(float(row["segment_end_sec"]), 2))] += 1

    return {
        "dataset": dataset,
        "rows": rows,
        "hours_from_rows": round(hours, 6),
        "hours_manifest": load_manifest_hours(dataset),
        "unique_ids": len(ids),
        "unique_videos": len(videos),
        "unique_channels": len(channels),
        "source": ",".join(f"{k}:{v}" for k, v in sources.most_common()),
        "tier": ",".join(f"{k}:{v}" for k, v in tiers.most_common()),
        "decisions": ",".join(f"{k}:{v}" for k, v in decisions.most_common()),
        "mean_max_pairwise_cer": round(mean(cers), 4) if cers else "",
        "mean_dnsmos_ovrl": round(mean(dnsmos["ovrl"]), 4) if dnsmos["ovrl"] else "",
        "mean_dnsmos_sig": round(mean(dnsmos["sig"]), 4) if dnsmos["sig"] else "",
        "mean_dnsmos_bak": round(mean(dnsmos["bak"]), 4) if dnsmos["bak"] else "",
        "mean_dnsmos_p808": round(mean(dnsmos["p808"]), 4) if dnsmos["p808"] else "",
        "duplicate_time_keys": sum(1 for _, n in dup_keys.items() if n > 1),
    }


def write_tsv(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()), delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)


def youtube_channel_table(paths: list[Path]) -> list[dict]:
    acc: dict[tuple[str, str, str], dict] = {}
    for path in paths:
        dataset = path.stem
        for row in read_jsonl(path):
            if row.get("source") != "youtube":
                continue
            key = (dataset, row.get("channel_id") or "", row.get("channel") or "")
            item = acc.setdefault(
                key,
                {
                    "dataset": dataset,
                    "channel_id": row.get("channel_id") or "",
                    "channel": row.get("channel") or "",
                    "rows": 0,
                    "hours": 0.0,
                    "unique_videos": set(),
                },
            )
            item["rows"] += 1
            item["hours"] += duration(row) / 3600.0
            if row.get("video_id"):
                item["unique_videos"].add(row["video_id"])
    rows = []
    for item in acc.values():
        rows.append(
            {
                "dataset": item["dataset"],
                "channel_id": item["channel_id"],
                "channel": item["channel"],
                "rows": item["rows"],
                "hours": round(item["hours"], 6),
                "unique_videos": len(item["unique_videos"]),
            }
        )
    return sorted(rows, key=lambda r: (r["dataset"], -r["hours"], r["channel"]))


def overlap_report(paths: list[Path]) -> list[dict]:
    by_dataset = {}
    for path in paths:
        ids = set()
        videos = set()
        for row in read_jsonl(path):
            if row.get("id"):
                ids.add(row["id"])
            if row.get("video_id"):
                videos.add(row["video_id"])
        by_dataset[path.stem] = {"ids": ids, "videos": videos}
    names = sorted(by_dataset)
    rows = []
    for i, left in enumerate(names):
        for right in names[i + 1 :]:
            rows.append(
                {
                    "left": left,
                    "right": right,
                    "shared_ids": len(by_dataset[left]["ids"] & by_dataset[right]["ids"]),
                    "shared_videos": len(by_dataset[left]["videos"] & by_dataset[right]["videos"]),
                }
            )
    return rows


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    paths = sorted(JSONL_ROOT.glob("*/*.jsonl"))
    summaries = [summarize_dataset(path) for path in paths]
    write_tsv(OUT / "source_summary.tsv", summaries)
    write_tsv(OUT / "youtube_channels.tsv", youtube_channel_table(paths))
    write_tsv(OUT / "dataset_overlap.tsv", overlap_report(paths))
    print(f"wrote {OUT / 'source_summary.tsv'}")
    print(f"wrote {OUT / 'youtube_channels.tsv'}")
    print(f"wrote {OUT / 'dataset_overlap.tsv'}")


if __name__ == "__main__":
    main()
