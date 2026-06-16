#!/usr/bin/env python3
"""Summarize public audio source leads for clean-audio planning."""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_IN = CATALOG / "public_audio_source_leads_20260613.tsv"
DEFAULT_OUT = CATALOG / "public_audio_source_leads_20260613.json"


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, default=DEFAULT_IN)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    rows = read_tsv(args.input)
    class_counts = Counter(row["class"] for row in rows)
    status_counts = Counter(row["status"] for row in rows)
    candidate_rows = [
        row
        for row in rows
        if row["status"].startswith("candidate") or row["class"] in {"public_asr_corpus", "public_human_tts_corpus"}
    ]
    summary: dict[str, Any] = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_tsv": str(args.input),
        "lead_rows": len(rows),
        "candidate_rows": len(candidate_rows),
        "counted_clean_hours": round(sum(float(row.get("counted_clean_hours") or 0.0) for row in rows), 6),
        "class_counts": dict(class_counts),
        "status_counts": dict(status_counts),
        "top_candidates": [
            {
                "source": row["source"],
                "class": row["class"],
                "hours_or_size": row["hours_or_size"],
                "status": row["status"],
                "source_url": row["source_url"],
                "next_action": row["next_action"],
            }
            for row in candidate_rows
        ],
        "counting_rule": "Public leads count 0 clean hours until license/access, manifest audit, dedupe against private HF/k2 ledgers, random listening, and packaging pass.",
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
