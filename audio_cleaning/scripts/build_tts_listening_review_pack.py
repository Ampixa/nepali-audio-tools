#!/usr/bin/env python3
"""Build a deterministic TTS listening review pack from a manifest JSONL."""

from __future__ import annotations

import argparse
import csv
import json
import math
import random
import shutil
from collections import Counter
from pathlib import Path
from typing import Any


EDGE_BUCKETS = [
    ("highest_music_score", "music_score", True, 8),
    ("highest_noise_score", "noise_score", True, 6),
    ("lowest_snr_proxy", "snr_proxy_db", False, 6),
    ("quietest_rms", "rms_dbfs", False, 4),
    ("loudest_peak", "peak_dbfs", True, 3),
    ("lowest_speech_event_score", "speech_event_score", False, 3),
]

SHEET_FIELDS = [
    "review_index",
    "review_bucket",
    "id",
    "video_id",
    "channel",
    "title",
    "duration_sec",
    "segment_start_sec",
    "segment_end_sec",
    "speaker_id",
    "music_score",
    "noise_score",
    "snr_proxy_db",
    "rms_dbfs",
    "peak_dbfs",
    "speech_event_score",
    "caption_lang",
    "source_url",
    "audio_file",
    "text",
    "label_audio_clean",
    "label_text_match",
    "label_single_speaker",
    "notes",
]


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def duration(row: dict[str, Any]) -> float:
    return float(row.get("duration_sec") or row.get("duration") or row.get("audio_duration") or 0.0)


def metric(row: dict[str, Any], name: str) -> float:
    if row.get(name) is not None:
        return float(row.get(name) or 0.0)
    quality = row.get("quality") or {}
    audio = quality.get("audio_basic") or {}
    return float(audio.get(name) or 0.0)


def add_edge_rows(rows: list[dict[str, Any]], selected: dict[str, tuple[str, dict[str, Any]]]) -> None:
    for bucket, key, reverse, count in EDGE_BUCKETS:
        ranked = sorted(rows, key=lambda row: metric(row, key), reverse=reverse)
        added = 0
        for row in ranked:
            row_id = str(row.get("id") or "")
            if not row_id or row_id in selected:
                continue
            selected[row_id] = (bucket, row)
            added += 1
            if added >= count:
                break


def add_random_rows(
    rows: list[dict[str, Any]],
    selected: dict[str, tuple[str, dict[str, Any]]],
    rng: random.Random,
    target: int,
) -> None:
    remaining = [row for row in rows if str(row.get("id") or "") not in selected]
    rng.shuffle(remaining)
    channel_counts = Counter(str(row.get("channel") or "") for _, row in selected.values())
    channel_cap = max(1, math.ceil(target / max(1, len({str(row.get("channel") or "") for row in rows}))))

    deferred: list[dict[str, Any]] = []
    for row in remaining:
        if len(selected) >= target:
            return
        channel = str(row.get("channel") or "")
        if channel_counts[channel] >= channel_cap:
            deferred.append(row)
            continue
        row_id = str(row.get("id") or "")
        selected[row_id] = ("random_channel_capped", row)
        channel_counts[channel] += 1

    for row in deferred:
        if len(selected) >= target:
            return
        row_id = str(row.get("id") or "")
        selected[row_id] = ("random_channel_capped", row)


def source_audio(row: dict[str, Any]) -> Path:
    for key in ("audio_filepath", "audio_path"):
        value = row.get(key)
        if value:
            return Path(str(value))
    raise KeyError(f"missing audio path for {row.get('id')}")


def sheet_row(index: int, bucket: str, row: dict[str, Any], review_audio: Path) -> dict[str, Any]:
    quality = row.get("quality") or {}
    return {
        "review_index": index,
        "review_bucket": bucket,
        "id": row.get("id") or "",
        "video_id": row.get("video_id") or "",
        "channel": row.get("channel") or "",
        "title": row.get("title") or "",
        "duration_sec": duration(row),
        "segment_start_sec": row.get("segment_start_sec", row.get("start", "")),
        "segment_end_sec": row.get("segment_end_sec", row.get("end", "")),
        "speaker_id": row.get("speaker_id") or quality.get("speaker_id") or "",
        "music_score": metric(row, "music_score"),
        "noise_score": metric(row, "noise_score"),
        "snr_proxy_db": metric(row, "snr_proxy_db"),
        "rms_dbfs": metric(row, "rms_dbfs"),
        "peak_dbfs": metric(row, "peak_dbfs"),
        "speech_event_score": metric(row, "speech_event_score"),
        "caption_lang": row.get("caption_lang") or "",
        "source_url": row.get("source_url") or "",
        "audio_file": str(review_audio),
        "text": row.get("text") or row.get("reference_text") or "",
        "label_audio_clean": "",
        "label_text_match": "",
        "label_single_speaker": "",
        "notes": "",
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--pack-dir", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=20260613)
    parser.add_argument("--sample-rows", type=int, default=80)
    args = parser.parse_args()

    rows = read_jsonl(args.manifest)
    rng = random.Random(args.seed)
    selected: dict[str, tuple[str, dict[str, Any]]] = {}
    add_edge_rows(rows, selected)
    add_random_rows(rows, selected, rng, min(args.sample_rows, len(rows)))

    args.pack_dir.mkdir(parents=True, exist_ok=True)
    audio_dir = args.pack_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    review_manifest = args.pack_dir / "review_manifest.jsonl"
    review_sheet = args.pack_dir / "review_sheet.tsv"
    summary_path = args.pack_dir / "review_pack_summary.json"

    copied = 0
    missing: list[dict[str, str]] = []
    bucket_counts: Counter[str] = Counter()
    channels: Counter[str] = Counter()
    sample_hours = 0.0

    ordered = sorted(selected.values(), key=lambda item: (item[0] != "random_channel_capped", item[0], str(item[1].get("id") or "")))
    with review_manifest.open("w", encoding="utf-8") as mf, review_sheet.open("w", encoding="utf-8", newline="") as sf:
        writer = csv.DictWriter(sf, fieldnames=SHEET_FIELDS, delimiter="\t")
        writer.writeheader()
        for index, (bucket, row) in enumerate(ordered, start=1):
            src = source_audio(row)
            review_audio = audio_dir / f"{index:03d}_{row.get('id')}.wav"
            copied_ok = False
            if src.exists():
                shutil.copy2(src, review_audio)
                copied += 1
                copied_ok = True
            else:
                missing.append({"id": str(row.get("id") or ""), "audio": str(src)})
            row_out = dict(row)
            row_out["review_index"] = index
            row_out["review_bucket"] = bucket
            row_out["review_audio_file"] = str(review_audio)
            row_out["review_audio_copied"] = copied_ok
            mf.write(json.dumps(row_out, ensure_ascii=False) + "\n")
            writer.writerow(sheet_row(index, bucket, row, review_audio))
            bucket_counts[bucket] += 1
            channels[str(row.get("channel") or "")] += 1
            sample_hours += duration(row) / 3600.0

    summary = {
        "status": "ready_for_human_review" if not missing else "missing_audio_files",
        "seed": args.seed,
        "source_manifest": str(args.manifest),
        "pack_dir": str(args.pack_dir),
        "audio_dir": str(audio_dir),
        "review_manifest": str(review_manifest),
        "review_sheet": str(review_sheet),
        "sample_rows": len(ordered),
        "copied_audio_files": copied,
        "missing_audio_files": len(missing),
        "sample_hours": round(sample_hours, 6),
        "bucket_counts": dict(bucket_counts),
        "unique_channels": len(channels),
        "missing": missing,
    }
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if not missing else 1


if __name__ == "__main__":
    raise SystemExit(main())
