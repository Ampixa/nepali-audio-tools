#!/usr/bin/env python3
"""Track per-reviewer progress for low-risk shard exports."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_ASSIGNMENTS = CATALOG / "low_risk_reviewer_assignments_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "low_risk_reviewer_progress_20260614.json"
DEFAULT_OUT_MD = CATALOG / "low_risk_reviewer_progress_20260614.md"
LABEL_FIELDS = [
    "label_audio_clean",
    "label_text_match",
    "label_single_speaker",
    "label_speaker_suitable_tts",
    "notes",
]


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_tsv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        return list(reader.fieldnames or []), list(reader)


def has_any_label(row: dict[str, str]) -> bool:
    return any(str(row.get(field) or "").strip() for field in LABEL_FIELDS)


def export_status(path: Path, expected_rows: int) -> dict[str, Any]:
    if not path.exists():
        return {
            "exists": False,
            "rows": 0,
            "rows_with_any_label": 0,
            "missing_rows": expected_rows,
            "status": "waiting_for_export",
        }
    _, rows = read_tsv(path)
    rows_with_any_label = sum(1 for row in rows if has_any_label(row))
    if len(rows) != expected_rows:
        status = "row_count_mismatch"
    elif rows_with_any_label != expected_rows:
        status = "partial_labels"
    else:
        status = "complete"
    return {
        "exists": True,
        "rows": len(rows),
        "rows_with_any_label": rows_with_any_label,
        "missing_rows": max(expected_rows - rows_with_any_label, 0),
        "status": status,
    }


def pct(numerator: int, denominator: int) -> float:
    if denominator <= 0:
        return 0.0
    return round(numerator * 100.0 / denominator, 3)


def line_table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--assignments", type=Path, default=DEFAULT_ASSIGNMENTS)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    assignments = read_json(args.assignments)
    reviewer_rows: list[dict[str, Any]] = []
    all_shards: list[dict[str, Any]] = []
    for assignment in assignments["assignments"]:
        shard_rows = []
        for shard in assignment["shards"]:
            expected_export = Path(shard["expected_shard_export"])
            state = export_status(expected_export, int(shard["rows"]))
            row = {
                "reviewer": assignment["reviewer"],
                "pack": shard["pack"],
                "shard": shard["shard"],
                "expected_rows": shard["rows"],
                "expected_shard_export": str(expected_export),
                **state,
            }
            shard_rows.append(row)
            all_shards.append(row)
        total_rows = sum(int(row["expected_rows"]) for row in shard_rows)
        labeled_rows = sum(int(row["rows_with_any_label"]) for row in shard_rows)
        missing_exports = sum(1 for row in shard_rows if not row["exists"])
        partial_exports = sum(1 for row in shard_rows if row["status"] in {"partial_labels", "row_count_mismatch"})
        complete_shards = sum(1 for row in shard_rows if row["status"] == "complete")
        if missing_exports:
            status = "waiting_for_exports"
        elif partial_exports:
            status = "partial"
        elif labeled_rows == total_rows:
            status = "complete"
        else:
            status = "partial"
        reviewer_rows.append(
            {
                "reviewer": assignment["reviewer"],
                "status": status,
                "assigned_rows": total_rows,
                "labeled_rows": labeled_rows,
                "unlabeled_rows": total_rows - labeled_rows,
                "completion_pct": pct(labeled_rows, total_rows),
                "shards": len(shard_rows),
                "complete_shards": complete_shards,
                "missing_exports": missing_exports,
                "partial_exports": partial_exports,
                "estimated_remaining_hours_at_90s_per_row": round((total_rows - labeled_rows) * 90 / 3600, 3),
                "shard_rows": shard_rows,
            }
        )

    total_rows = sum(int(row["assigned_rows"]) for row in reviewer_rows)
    labeled_rows = sum(int(row["labeled_rows"]) for row in reviewer_rows)
    missing_exports = sum(int(row["missing_exports"]) for row in reviewer_rows)
    partial_exports = sum(int(row["partial_exports"]) for row in reviewer_rows)
    complete_reviewers = sum(1 for row in reviewer_rows if row["status"] == "complete")
    if missing_exports:
        status = "waiting_for_exports"
    elif partial_exports:
        status = "partial"
    elif labeled_rows == total_rows:
        status = "complete"
    else:
        status = "partial"
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": status,
        "reviewers": len(reviewer_rows),
        "complete_reviewers": complete_reviewers,
        "total_shards": len(all_shards),
        "complete_shards": sum(1 for row in all_shards if row["status"] == "complete"),
        "missing_shard_exports": missing_exports,
        "partial_shard_exports": partial_exports,
        "assigned_rows": total_rows,
        "labeled_rows": labeled_rows,
        "unlabeled_rows": total_rows - labeled_rows,
        "completion_pct": pct(labeled_rows, total_rows),
        "estimated_remaining_reviewer_hours_at_90s_per_row": round((total_rows - labeled_rows) * 90 / 3600, 3),
        "reviewer_rows": reviewer_rows,
        "counting_rule": "Progress only tracks reviewer exports. Hours still require merge/apply, policy gates, final packaging/promotion, and acceptance.",
        "source_artifacts": {"assignments": str(args.assignments)},
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Low-risk reviewer progress",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        *line_table(
            ["Metric", "Value"],
            [
                ["status", summary["status"]],
                ["reviewers complete", f"{summary['complete_reviewers']} / {summary['reviewers']}"],
                ["shards complete", f"{summary['complete_shards']} / {summary['total_shards']}"],
                ["missing shard exports", summary["missing_shard_exports"]],
                ["labeled rows", f"{summary['labeled_rows']} / {summary['assigned_rows']}"],
                ["completion pct", summary["completion_pct"]],
                ["remaining reviewer h at 90s/row", summary["estimated_remaining_reviewer_hours_at_90s_per_row"]],
            ],
        ),
        "",
        "## Reviewers",
        "",
        *line_table(
            [
                "Reviewer",
                "Status",
                "Rows",
                "Complete shards",
                "Missing exports",
                "Partial exports",
                "Remaining h at 90s/row",
            ],
            [
                [
                    row["reviewer"],
                    row["status"],
                    f"{row['labeled_rows']} / {row['assigned_rows']}",
                    f"{row['complete_shards']} / {row['shards']}",
                    row["missing_exports"],
                    row["partial_exports"],
                    row["estimated_remaining_hours_at_90s_per_row"],
                ]
                for row in reviewer_rows
            ],
        ),
        "",
        "## Shards",
        "",
        *line_table(
            ["Reviewer", "Pack", "Shard", "Rows labeled", "Status", "Expected export"],
            [
                [
                    row["reviewer"],
                    row["pack"],
                    row["shard"],
                    f"{row['rows_with_any_label']} / {row['expected_rows']}",
                    row["status"],
                    row["expected_shard_export"],
                ]
                for row in all_shards
            ],
        ),
        "",
        f"Counting rule: {summary['counting_rule']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)


if __name__ == "__main__":
    main()
