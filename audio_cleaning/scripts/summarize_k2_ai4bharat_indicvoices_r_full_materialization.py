#!/usr/bin/env python3
"""Reconcile full k2 IndicVoices-R Nepali materialization against duration audit."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_DURATION = CATALOG / "ai4bharat_indicvoices_r_nepali_duration_20260613.json"
DEFAULT_TRAIN = CATALOG / "k2_ai4bharat_indicvoices_r_materialization_progress_20260613.json"
DEFAULT_TEST = CATALOG / "k2_ai4bharat_indicvoices_r_test_materialization_20260613.json"
DEFAULT_OUT_JSON = CATALOG / "k2_ai4bharat_indicvoices_r_full_materialization_reconciliation_20260614.json"
DEFAULT_OUT_MD = CATALOG / "k2_ai4bharat_indicvoices_r_full_materialization_reconciliation_20260614.md"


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


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--duration-audit", type=Path, default=DEFAULT_DURATION)
    parser.add_argument("--train-progress", type=Path, default=DEFAULT_TRAIN)
    parser.add_argument("--test-materialization", type=Path, default=DEFAULT_TEST)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    duration = read_json(args.duration_audit)
    train = read_json(args.train_progress)
    test = read_json(args.test_materialization)
    split_totals = duration["split_totals"]

    materialized_rows = int(train["materialized_train_rows"]) + int(test["rows_written"])
    materialized_shards = int(train["materialized_train_shards"]) + int(split_totals["test"]["shards"])
    materialized_header_hours = round(float(train["materialized_train_hours_header"]) + float(test["duration_hours_header"]), 6)
    materialized_metadata_hours = round(float(train["materialized_train_hours_metadata"]) + float(test["duration_hours_metadata"]), 6)
    expected_rows = int(duration["rows"])
    expected_shards = int(duration["shards"])
    expected_hours = float(duration["duration_hours"])
    duration_delta_hours = round(materialized_header_hours - expected_hours, 6)
    duration_delta_seconds = round(duration_delta_hours * 3600.0, 6)
    status = (
        "full_audio_materialized"
        if train["status"] == "train_materialized"
        and test["status"] == "ok"
        and materialized_rows == expected_rows
        and materialized_shards == expected_shards
        and abs(duration_delta_seconds) <= 0.01
        and int(train["error_rows"]) == 0
        and int(test["error_rows"]) == 0
        and float(train["max_duration_delta_seconds"]) == 0.0
        and float(test["max_duration_delta_seconds"]) == 0.0
        else "partial_or_mismatched"
    )
    generated_at = datetime.now().astimezone().isoformat(timespec="seconds")
    summary = {
        "generated_at": generated_at,
        "source": "AI4Bharat_IndicVoices_R_Nepali",
        "status": status,
        "counted_clean_hours": 0.0,
        "counting_rule": "Full materialization and duration reconciliation do not count clean hours until dedupe, random listening, and final packaging pass.",
        "expected_rows": expected_rows,
        "expected_shards": expected_shards,
        "expected_duration_hours": expected_hours,
        "materialized_rows": materialized_rows,
        "materialized_shards": materialized_shards,
        "materialized_header_hours": materialized_header_hours,
        "materialized_metadata_hours": materialized_metadata_hours,
        "duration_delta_hours": duration_delta_hours,
        "duration_delta_seconds": duration_delta_seconds,
        "train_rows": train["materialized_train_rows"],
        "train_shards": train["materialized_train_shards"],
        "train_header_hours": train["materialized_train_hours_header"],
        "train_status": train["status"],
        "test_rows": test["rows_written"],
        "test_shards": split_totals["test"]["shards"],
        "test_header_hours": test["duration_hours_header"],
        "test_status": test["status"],
        "error_rows": int(train["error_rows"]) + int(test["error_rows"]),
        "max_duration_delta_seconds": max(float(train["max_duration_delta_seconds"]), float(test["max_duration_delta_seconds"])),
        "train_progress_artifact": str(args.train_progress),
        "test_materialization_artifact": str(args.test_materialization),
        "duration_audit_artifact": str(args.duration_audit),
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# k2 IndicVoices-R Nepali full materialization reconciliation",
        "",
        f"Generated: {generated_at}",
        "",
        *table(
            ["Counter", "Value"],
            [
                ["status", summary["status"]],
                ["counted clean hours", summary["counted_clean_hours"]],
                ["materialized rows", summary["materialized_rows"]],
                ["materialized shards", summary["materialized_shards"]],
                ["materialized header hours", summary["materialized_header_hours"]],
                ["expected duration hours", summary["expected_duration_hours"]],
                ["duration delta seconds", summary["duration_delta_seconds"]],
                ["error rows", summary["error_rows"]],
                ["max row duration delta seconds", summary["max_duration_delta_seconds"]],
            ],
        ),
        "",
        *table(
            ["Split", "Status", "Rows", "Shards", "Header hours"],
            [
                ["train", summary["train_status"], summary["train_rows"], summary["train_shards"], summary["train_header_hours"]],
                ["test", summary["test_status"], summary["test_rows"], summary["test_shards"], summary["test_header_hours"]],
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
