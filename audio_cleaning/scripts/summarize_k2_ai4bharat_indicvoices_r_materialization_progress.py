#!/usr/bin/env python3
"""Summarize k2 IndicVoices-R Nepali materialization progress."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_DURATION = CATALOG / "ai4bharat_indicvoices_r_nepali_duration_20260613.json"
DEFAULT_OUT_JSON = CATALOG / "k2_ai4bharat_indicvoices_r_materialization_progress_20260613.json"
DEFAULT_OUT_MD = CATALOG / "k2_ai4bharat_indicvoices_r_materialization_progress_20260613.md"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def discover_chunks(catalog: Path) -> list[Path]:
    paths = []
    paths.extend(catalog.glob("k2_ai4bharat_indicvoices_r_train_shard*_materialization_*.json"))
    paths.extend(catalog.glob("k2_ai4bharat_indicvoices_r_train_shards*_materialization_*.json"))
    return sorted(set(paths))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--duration-audit", type=Path, default=DEFAULT_DURATION)
    parser.add_argument("--catalog", type=Path, default=CATALOG)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    duration = read_json(args.duration_audit)
    train_total = duration.get("split_totals", {}).get("train", {})
    chunks = []
    failed_chunks = []
    for path in discover_chunks(args.catalog):
        item = read_json(path)
        if item.get("split") != "train":
            continue
        chunk = {
            "artifact": str(path),
            "status": item.get("status", ""),
            "shard_offset": item.get("shard_offset", 0),
            "shard_limit": item.get("shard_limit", 0),
            "selected_shards": item.get("selected_shards", 0),
            "rows_written": item.get("rows_written", 0),
            "duration_hours_header": item.get("duration_hours_header", 0.0),
            "duration_hours_metadata": item.get("duration_hours_metadata", 0.0),
            "error_rows": item.get("error_rows", 0),
            "max_duration_delta_seconds": item.get("max_duration_delta_seconds", ""),
            "sample_rate_counts": item.get("sample_rate_counts", {}),
            "channel_counts": item.get("channel_counts", {}),
            "sample_width_counts": item.get("sample_width_counts", {}),
            "manifest_path": item.get("manifest_path", ""),
            "out_dir": item.get("out_dir", ""),
            "elapsed_sec": item.get("elapsed_sec", 0.0),
        }
        if chunk["status"] == "ok":
            chunks.append(chunk)
        else:
            chunk["error"] = item.get("error", "")
            failed_chunks.append(chunk)

    selected_shards = sum(int(chunk["selected_shards"] or 0) for chunk in chunks)
    rows_written = sum(int(chunk["rows_written"] or 0) for chunk in chunks)
    duration_hours_header = round(sum(float(chunk["duration_hours_header"] or 0.0) for chunk in chunks), 6)
    duration_hours_metadata = round(sum(float(chunk["duration_hours_metadata"] or 0.0) for chunk in chunks), 6)
    elapsed_sec = round(sum(float(chunk["elapsed_sec"] or 0.0) for chunk in chunks), 3)
    error_rows = sum(int(chunk["error_rows"] or 0) for chunk in chunks)
    train_hours = float(train_total.get("duration_hours") or 0.0)
    train_rows = int(train_total.get("rows") or 0)
    train_shards = int(train_total.get("shards") or 0)
    remaining_train_rows = train_rows - rows_written
    remaining_train_shards = train_shards - selected_shards
    remaining_train_hours = round(train_hours - duration_hours_header, 6)
    if remaining_train_rows == 0 and remaining_train_shards == 0 and abs(remaining_train_hours) <= 0.00001:
        remaining_train_hours = 0.0
    hours_per_elapsed_hour = round(duration_hours_header / (elapsed_sec / 3600.0), 6) if elapsed_sec else 0.0
    status = "train_materialized" if remaining_train_rows == 0 and remaining_train_shards == 0 and error_rows == 0 else "partial_materialized" if chunks and error_rows == 0 else "open"

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": "AI4Bharat_IndicVoices_R_Nepali",
        "split": "train",
        "status": status,
        "counted_clean_hours": 0.0,
        "counting_rule": "Materialization progress does not count clean hours until dedupe, listening review, and final packaging pass.",
        "train_total_hours": train_hours,
        "train_total_rows": train_rows,
        "train_total_shards": train_shards,
        "materialized_train_hours_header": duration_hours_header,
        "materialized_train_hours_metadata": duration_hours_metadata,
        "materialized_train_rows": rows_written,
        "materialized_train_shards": selected_shards,
        "remaining_train_hours": remaining_train_hours,
        "remaining_train_rows": remaining_train_rows,
        "remaining_train_shards": remaining_train_shards,
        "materialized_fraction_of_train_hours": round(duration_hours_header / train_hours, 6) if train_hours else 0.0,
        "materialized_fraction_of_train_rows": round(rows_written / train_rows, 6) if train_rows else 0.0,
        "error_rows": error_rows,
        "max_duration_delta_seconds": max(
            float(chunk["max_duration_delta_seconds"] or 0.0) for chunk in chunks
        ) if chunks else "",
        "elapsed_sec_sum": elapsed_sec,
        "materialized_audio_hours_per_elapsed_hour": hours_per_elapsed_hour,
        "chunks": chunks,
        "failed_chunks": failed_chunks,
        "failed_chunk_count": len(failed_chunks),
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# k2 IndicVoices-R Nepali materialization progress",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        *table(
            ["Counter", "Value"],
            [
                ["counted clean hours", summary["counted_clean_hours"]],
                ["train materialized hours", summary["materialized_train_hours_header"]],
                ["train materialized rows", summary["materialized_train_rows"]],
                ["train materialized shards", summary["materialized_train_shards"]],
                ["remaining train hours", summary["remaining_train_hours"]],
                ["remaining train rows", summary["remaining_train_rows"]],
                ["remaining train shards", summary["remaining_train_shards"]],
                ["max duration delta seconds", summary["max_duration_delta_seconds"]],
                ["error rows", summary["error_rows"]],
                ["audio hours per elapsed hour", summary["materialized_audio_hours_per_elapsed_hour"]],
            ],
        ),
        "",
        "## Chunks",
        "",
        *table(
            ["Artifact", "Status", "Shards", "Rows", "Hours", "Manifest"],
            [
                [
                    Path(chunk["artifact"]).name,
                    chunk["status"],
                    f"{chunk['shard_offset']}+{chunk['selected_shards']}",
                    chunk["rows_written"],
                    chunk["duration_hours_header"],
                    chunk["manifest_path"],
                ]
                for chunk in chunks
            ],
        ),
        "",
        "## Failed attempts",
        "",
        *table(
            ["Artifact", "Status", "Shards", "Rows", "Hours", "Error"],
            [
                [
                    Path(chunk["artifact"]).name,
                    chunk["status"],
                    f"{chunk['shard_offset']}+{chunk['selected_shards']}",
                    chunk["rows_written"],
                    chunk["duration_hours_header"],
                    chunk.get("error", ""),
                ]
                for chunk in failed_chunks
            ],
        ),
        "",
        f"Counting rule: {summary['counting_rule']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)


if __name__ == "__main__":
    main()
