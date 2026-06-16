#!/usr/bin/env python3
"""Summarize durations and private-staging overlap for public HF OpenSLR metadata."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_METADATA_SUMMARY = CATALOG / "public_hf_openslr_metadata_samples_20260613" / "summary.json"
DEFAULT_PRIVATE_FILES = CATALOG / "hf_visible_20260613" / "voidash__nepali-asr-staging_files.txt"
DEFAULT_OUT_JSON = CATALOG / "public_hf_openslr_metadata_duration_audit_20260613.json"
DEFAULT_OUT_TSV = CATALOG / "public_hf_openslr_metadata_duration_audit_20260613.tsv"
AUDIO_EXTS = {".wav", ".flac", ".mp3", ".m4a", ".ogg", ".opus"}


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def private_audio_stems(path: Path) -> set[str]:
    stems: set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        item = line.strip()
        if item and Path(item).suffix.lower() in AUDIO_EXTS:
            stems.add(Path(item).stem)
    return stems


def summarize_csv_duration(path: Path, private_stems: set[str]) -> dict[str, Any]:
    rows = 0
    total_sec = 0.0
    unique_stems: set[str] = set()
    overlap_stems: set[str] = set()
    sample_rates: set[str] = set()
    quality_counts: dict[str, int] = {}
    speed_counts: dict[str, int] = {}
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows += 1
            try:
                total_sec += float(row.get("duration") or 0.0)
            except ValueError:
                pass
            stem = Path(row.get("file_name") or "").stem
            if stem:
                unique_stems.add(stem)
                if stem in private_stems:
                    overlap_stems.add(stem)
            if row.get("sample_rate"):
                sample_rates.add(row["sample_rate"])
            quality = row.get("quality") or ""
            if quality:
                quality_counts[quality] = quality_counts.get(quality, 0) + 1
            speed = row.get("speed") or ""
            if speed:
                speed_counts[speed] = speed_counts.get(speed, 0) + 1
    return {
        "rows": rows,
        "duration_seconds": round(total_sec, 6),
        "duration_hours": round(total_sec / 3600.0, 6),
        "duration_method": "sum_duration_column_seconds",
        "unique_metadata_stems": len(unique_stems),
        "private_stem_overlap": len(overlap_stems),
        "private_stem_overlap_sample": sorted(overlap_stems)[:20],
        "sample_rates": ",".join(sorted(sample_rates)),
        "quality_counts": quality_counts,
        "speed_counts": speed_counts,
    }


def summarize_tsv_samples_duration(path: Path, private_stems: set[str]) -> dict[str, Any]:
    rows = 0
    total_samples = 0
    unique_stems: set[str] = set()
    overlap_stems: set[str] = set()
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for row in reader:
            rows += 1
            try:
                total_samples += int(row.get("num_frames") or 0)
            except ValueError:
                pass
            stem = row.get("utterance_id") or ""
            if stem:
                unique_stems.add(stem)
                if stem in private_stems:
                    overlap_stems.add(stem)
    total_sec = total_samples / 16000.0
    return {
        "rows": rows,
        "duration_seconds": round(total_sec, 6),
        "duration_hours": round(total_sec / 3600.0, 6),
        "duration_method": "sum_num_frames_as_16khz_sample_count",
        "unique_metadata_stems": len(unique_stems),
        "private_stem_overlap": len(overlap_stems),
        "private_stem_overlap_sample": sorted(overlap_stems)[:20],
        "sample_rates": "16000_assumed_from_num_frames_scale",
        "quality_counts": {},
        "speed_counts": {},
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--metadata-summary", type=Path, default=DEFAULT_METADATA_SUMMARY)
    parser.add_argument("--private-files", type=Path, default=DEFAULT_PRIVATE_FILES)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    metadata = read_json(args.metadata_summary)
    private_stems = private_audio_stems(args.private_files)
    rows: list[dict[str, Any]] = []
    for item in metadata.get("rows", []):
        local_path = item.get("local_path") or ""
        if not local_path:
            rows.append(
                {
                    "repo_id": item["repo_id"],
                    "file": item["file"],
                    "rows": item.get("rows") or "",
                    "duration_hours": "",
                    "duration_method": "not_downloaded",
                    "unique_metadata_stems": "",
                    "private_stem_overlap": "",
                    "counted_clean_hours": 0.0,
                    "status": item["status"],
                    "notes": "Payload not downloaded; count 0 until manifest, duration, dedupe, listening, and license checks pass.",
                }
            )
            continue
        path = Path(local_path)
        if item["file"].endswith(".csv"):
            summary = summarize_csv_duration(path, private_stems)
            notes = "Duration comes from metadata duration column. Overlap check compares metadata file stems to private HF staging audio stems."
        elif item["file"].endswith(".tsv"):
            summary = summarize_tsv_samples_duration(path, private_stems)
            notes = "num_frames matches 16 kHz sample-count scale, not 10 ms frame-count scale; duration is num_frames/16000."
        else:
            continue
        rows.append(
            {
                "repo_id": item["repo_id"],
                "file": item["file"],
                "rows": summary["rows"],
                "duration_hours": summary["duration_hours"],
                "duration_method": summary["duration_method"],
                "unique_metadata_stems": summary["unique_metadata_stems"],
                "private_stem_overlap": summary["private_stem_overlap"],
                "counted_clean_hours": 0.0,
                "status": "duration_and_overlap_audited_not_counted",
                "sample_rates": summary["sample_rates"],
                "quality_counts": summary["quality_counts"],
                "speed_counts": summary["speed_counts"],
                "private_stem_overlap_sample": summary["private_stem_overlap_sample"],
                "notes": notes,
            }
        )

    non_augmented = [
        row
        for row in rows
        if row["repo_id"] != "Aananda-giri/openSLR-Nepali"
        or row["file"] == "metadata.csv"
    ]
    unique_non_aug_duration = round(
        sum(float(row["duration_hours"] or 0.0) for row in non_augmented if row["duration_hours"] != ""),
        6,
    )
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_metadata_summary": str(args.metadata_summary),
        "private_staging_file_list": str(args.private_files),
        "private_audio_stems": len(private_stems),
        "rows": rows,
        "counted_clean_hours": 0.0,
        "unique_non_augmented_public_manifest_hours": unique_non_aug_duration,
        "counting_rule": "This is manifest-level source evidence only. Count 0 clean hours until license/access, full dedupe against accepted ASR/TTS ledgers, random listening, and final packaging pass.",
    }

    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        fieldnames = [
            "repo_id",
            "file",
            "rows",
            "duration_hours",
            "duration_method",
            "unique_metadata_stems",
            "private_stem_overlap",
            "counted_clean_hours",
            "status",
            "notes",
        ]
        writer = csv.DictWriter(f, delimiter="\t", fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in fieldnames})
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
