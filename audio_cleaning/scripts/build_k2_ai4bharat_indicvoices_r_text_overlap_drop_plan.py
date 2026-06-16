#!/usr/bin/env python3
"""Build a deterministic drop plan for IndicVoices-R exact text overlaps."""

from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_TEXT_OVERLAP = CATALOG / "k2_ai4bharat_indicvoices_r_text_overlap_20260614.json"
DEFAULT_HITS_TSV = CATALOG / "k2_ai4bharat_indicvoices_r_text_overlap_20260614.tsv"
DEFAULT_OUT_JSON = CATALOG / "k2_ai4bharat_indicvoices_r_text_overlap_drop_plan_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "k2_ai4bharat_indicvoices_r_text_overlap_drop_plan_20260614.tsv"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def write_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = [
        "action",
        "indic_id",
        "duration_sec",
        "split",
        "scenario",
        "speaker_id",
        "text",
        "accepted_datasets",
        "accepted_ids",
        "hit_rows",
    ]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows([{field: row.get(field, "") for field in fields} for row in rows])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--text-overlap", type=Path, default=DEFAULT_TEXT_OVERLAP)
    parser.add_argument("--hits-tsv", type=Path, default=DEFAULT_HITS_TSV)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    overlap = read_json(args.text_overlap)
    hits = read_tsv(args.hits_tsv)
    by_indic: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in hits:
        by_indic[row["indic_id"]].append(row)

    rows: list[dict[str, Any]] = []
    for indic_id, group in sorted(by_indic.items()):
        first = group[0]
        rows.append(
            {
                "action": "drop_exact_accepted_text_overlap",
                "indic_id": indic_id,
                "duration_sec": float(first.get("duration") or 0.0),
                "split": first.get("split", ""),
                "scenario": first.get("scenario", ""),
                "speaker_id": first.get("speaker_id", ""),
                "text": first.get("text", ""),
                "accepted_datasets": ",".join(sorted({row.get("accepted_dataset", "") for row in group if row.get("accepted_dataset")})),
                "accepted_ids": ",".join(sorted({row.get("accepted_id", "") for row in group if row.get("accepted_id")})),
                "hit_rows": len(group),
            }
        )

    drop_seconds = sum(float(row["duration_sec"]) for row in rows)
    source_hours = float(overlap.get("duration_hours") or 0.0)
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": "AI4Bharat_IndicVoices_R_Nepali",
        "source_text_overlap": str(args.text_overlap),
        "source_hits_tsv": str(args.hits_tsv),
        "status": "ready",
        "action": "drop_exact_accepted_text_overlap",
        "source_rows": overlap.get("rows", 0),
        "source_hours": source_hours,
        "drop_rows": len(rows),
        "drop_hit_rows": len(hits),
        "drop_hours": round(drop_seconds / 3600.0, 6),
        "rows_after_drop": int(overlap.get("rows") or 0) - len(rows),
        "hours_after_drop": round(source_hours - (drop_seconds / 3600.0), 6),
        "internal_duplicate_text_groups": overlap.get("internal_duplicate_text_groups", 0),
        "internal_duplicate_text_surplus_rows": overlap.get("internal_duplicate_text_surplus_rows", 0),
        "internal_duplicate_text_policy": "document_only_not_dropped",
        "rows": rows,
        "out_tsv": str(args.out_tsv),
        "counted_clean_hours": 0.0,
        "counting_rule": "This plan drops exact transcript overlaps with accepted local clean JSONLs only. It does not drop repeated short prompts within IndicVoices-R and does not count clean hours until listening labels and final packaging pass.",
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, rows)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
