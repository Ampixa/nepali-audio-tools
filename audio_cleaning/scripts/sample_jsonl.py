#!/usr/bin/env python3
"""Deterministically sample rows from a JSONL manifest."""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path


def read_rows(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("input")
    parser.add_argument("--out", required=True)
    parser.add_argument("--n", type=int, default=200)
    parser.add_argument("--seed", type=int, default=20260612)
    parser.add_argument("--min-duration", type=float, default=0.0)
    parser.add_argument("--max-duration", type=float, default=999999.0)
    args = parser.parse_args()

    rows = [
        row
        for row in read_rows(Path(args.input))
        if args.min_duration <= float(row.get("duration_sec") or 0.0) <= args.max_duration
    ]
    rng = random.Random(args.seed)
    sample = rng.sample(rows, min(args.n, len(rows)))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as f:
        for row in sample:
            f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    hours = sum(float(row.get("duration_sec") or 0.0) for row in sample) / 3600.0
    print(f"sampled rows={len(sample)} hours={hours:.4f} out={out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
