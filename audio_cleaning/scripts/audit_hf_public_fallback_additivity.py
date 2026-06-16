#!/usr/bin/env python3
"""Audit whether non-guarded HF fallback pools can jointly cover the post-silver gap."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_PATH_SUMMARY = CATALOG / "clean_audio_1000h_path_20260613.json"
DEFAULT_HF_LARGE_SAMPLE = CATALOG / "hf_large_parquet_audio_sample_audit_20260614.json"
DEFAULT_HF_LARGE_DEEP = CATALOG / "hf_large_parquet_audio_sample_audit_20260614_deep.json"
DEFAULT_HF_LARGE_DEEP_ROWS = CATALOG / "hf_large_parquet_audio_sample_rows_20260614_deep.tsv"
DEFAULT_HF_PODCAST = CATALOG / "hf_bijay13_nepali_podcast_code_switch_audit_20260614.json"
DEFAULT_HF_PODCAST_ROWS = CATALOG / "hf_bijay13_nepali_podcast_code_switch_rows_20260614.tsv"
DEFAULT_OUT_JSON = CATALOG / "hf_public_fallback_additivity_audit_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "hf_public_fallback_additivity_audit_20260614.tsv"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def hashes_from_tsv(path: Path, fields: list[str]) -> set[str]:
    hashes: set[str] = set()
    with path.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            for field in fields:
                value = (row.get(field) or "").strip()
                if value:
                    hashes.add(value)
    return hashes


def r6(value: float) -> float:
    return round(float(value), 6)


def write_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = [
        "pool",
        "gross_hours",
        "fresh_hours",
        "counted_clean_hours",
        "basis",
        "status",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, delimiter="\t", fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fields})


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--path-summary", type=Path, default=DEFAULT_PATH_SUMMARY)
    parser.add_argument("--hf-large-sample", type=Path, default=DEFAULT_HF_LARGE_SAMPLE)
    parser.add_argument("--hf-large-deep", type=Path, default=DEFAULT_HF_LARGE_DEEP)
    parser.add_argument("--hf-large-deep-rows", type=Path, default=DEFAULT_HF_LARGE_DEEP_ROWS)
    parser.add_argument("--hf-podcast", type=Path, default=DEFAULT_HF_PODCAST)
    parser.add_argument("--hf-podcast-rows", type=Path, default=DEFAULT_HF_PODCAST_ROWS)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    path_summary = read_json(args.path_summary)
    hf_large_sample = read_json(args.hf_large_sample)
    hf_large_deep = read_json(args.hf_large_deep)
    hf_podcast = read_json(args.hf_podcast)

    large_hashes = hashes_from_tsv(args.hf_large_deep_rows, ["text_norm_sha1"])
    podcast_text_hashes = hashes_from_tsv(args.hf_podcast_rows, ["text_norm_sha1"])
    podcast_sentence_hashes = hashes_from_tsv(args.hf_podcast_rows, ["sentence_norm_sha1"])
    large_vs_podcast_text_overlap = len(large_hashes & podcast_text_hashes)
    large_vs_podcast_sentence_overlap = len(large_hashes & podcast_sentence_hashes)

    gap_after_silver = float(path_summary["gap_after_audio_unique_tts_silver_if_accepted_hours"])
    large_original_fresh = float(hf_large_sample["estimated_locally_fresh_after_text_overlap_hours"])
    large_deep_fresh = float(hf_large_deep["estimated_locally_fresh_after_text_overlap_hours"])
    podcast_fresh = float(hf_podcast["locally_fresh_after_video_or_text_overlap_hours"])
    original_combined = large_original_fresh + podcast_fresh
    deep_combined = large_deep_fresh + podcast_fresh

    rows = [
        {
            "pool": "hf_large_parquet_original_sample",
            "gross_hours": hf_large_sample["estimated_duration_hours"],
            "fresh_hours": large_original_fresh,
            "counted_clean_hours": hf_large_sample["counted_clean_hours"],
            "basis": f"{hf_large_sample['sample_rows']} sampled rows",
            "status": hf_large_sample["status"],
        },
        {
            "pool": "hf_large_parquet_deep_sample",
            "gross_hours": hf_large_deep["estimated_duration_hours"],
            "fresh_hours": large_deep_fresh,
            "counted_clean_hours": hf_large_deep["counted_clean_hours"],
            "basis": f"{hf_large_deep['sample_rows']} sampled rows",
            "status": hf_large_deep["status"],
        },
        {
            "pool": "hf_bijay13_podcast_code_switch",
            "gross_hours": hf_podcast["duration_hours"],
            "fresh_hours": podcast_fresh,
            "counted_clean_hours": hf_podcast["counted_clean_hours"],
            "basis": f"{hf_podcast['audited_rows']} fully audited embedded-audio rows",
            "status": hf_podcast["status"],
        },
    ]

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_path_summary": str(args.path_summary),
        "source_hf_large_sample": str(args.hf_large_sample),
        "source_hf_large_deep": str(args.hf_large_deep),
        "source_hf_podcast": str(args.hf_podcast),
        "gap_after_audio_unique_tts_silver_if_accepted_hours": r6(gap_after_silver),
        "hf_large_original_sample_rows": int(hf_large_sample["sample_rows"]),
        "hf_large_original_estimated_fresh_hours": r6(large_original_fresh),
        "hf_large_deep_sample_rows": int(hf_large_deep["sample_rows"]),
        "hf_large_deep_estimated_fresh_hours": r6(large_deep_fresh),
        "hf_large_deep_minus_original_fresh_hours": r6(large_deep_fresh - large_original_fresh),
        "hf_podcast_full_audited_rows": int(hf_podcast["audited_rows"]),
        "hf_podcast_locally_fresh_hours": r6(podcast_fresh),
        "large_deep_unique_text_hashes": len(large_hashes),
        "podcast_unique_text_hashes": len(podcast_text_hashes),
        "podcast_unique_sentence_hashes": len(podcast_sentence_hashes),
        "large_deep_vs_podcast_exact_text_overlap_hashes": large_vs_podcast_text_overlap,
        "large_deep_vs_podcast_exact_sentence_overlap_hashes": large_vs_podcast_sentence_overlap,
        "combined_original_sample_plus_podcast_fresh_hours": r6(original_combined),
        "combined_original_sample_margin_after_silver_hours": r6(original_combined - gap_after_silver),
        "combined_deep_sample_plus_podcast_fresh_hours": r6(deep_combined),
        "combined_deep_sample_margin_after_silver_hours": r6(deep_combined - gap_after_silver),
        "can_cover_post_silver_gap_by_estimate": deep_combined >= gap_after_silver,
        "counted_clean_hours": 0.0,
        "status": "estimate_additive_not_counted",
        "rows": rows,
        "counting_rule": "HF fallback estimates remain 0 counted clean hours until full materialization/duration, license/source proof, exact PCM/text dedupe, code-switch and audio-quality listening, and final packaging pass.",
        "known_holes": [
            "The large-parquet component is still a sampled duration estimate, not a full duration audit.",
            "Exact cross-pool text overlap is checked between the deep large-parquet sample and full podcast rows; full large-parquet cross-overlap is still open.",
            "No exact PCM/audio fingerprint cross-dedupe exists between the large-parquet pool and podcast pool.",
            "The estimated margin above the post-silver gap is small enough that quality or license attrition can erase it.",
        ],
        "out_tsv": str(args.out_tsv),
    }

    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, rows)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
