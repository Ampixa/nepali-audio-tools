#!/usr/bin/env python3
"""Summarize manual review labels and project clean yield for a source batch."""

from __future__ import annotations

import argparse
import json
import math
from collections import Counter
from pathlib import Path


def read_jsonl(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def wilson(success: int, total: int, z: float = 1.96) -> tuple[float, float]:
    if total == 0:
        return 0.0, 0.0
    phat = success / total
    denom = 1 + z * z / total
    center = (phat + z * z / (2 * total)) / denom
    half = z * math.sqrt((phat * (1 - phat) + z * z / (4 * total)) / total) / denom
    return max(0.0, center - half), min(1.0, center + half)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("labels", help="JSONL exported from review sheet")
    parser.add_argument("--batch-hours", type=float, required=True)
    parser.add_argument("--accept-labels", default="keep")
    args = parser.parse_args()

    rows = read_jsonl(Path(args.labels))
    accept = {item.strip() for item in args.accept_labels.split(",") if item.strip()}
    labeled = [row for row in rows if row.get("decision")]
    counts = Counter(row.get("decision") or "unlabeled" for row in rows)
    accepted = [row for row in labeled if row.get("decision") in accept]
    accepted_sec = sum(float(row.get("duration_sec") or 0.0) for row in accepted)
    labeled_sec = sum(float(row.get("duration_sec") or 0.0) for row in labeled)

    row_rate = len(accepted) / len(labeled) if labeled else 0.0
    time_rate = accepted_sec / labeled_sec if labeled_sec else 0.0
    low, high = wilson(len(accepted), len(labeled)) if labeled else (0.0, 0.0)

    print("review_rows", len(rows))
    print("labeled_rows", len(labeled))
    print("decision_counts", dict(counts))
    print("accepted_rows", len(accepted))
    print("accepted_row_rate", round(row_rate, 4))
    print("accepted_time_rate", round(time_rate, 4))
    print("wilson_row_rate_95", round(low, 4), round(high, 4))
    print("projected_clean_hours_time_rate", round(args.batch_hours * time_rate, 3))
    print("projected_clean_hours_wilson_rows_95", round(args.batch_hours * low, 3), round(args.batch_hours * high, 3))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
