#!/usr/bin/env python3
"""Assign low-risk review shards across reviewers for parallel labeling."""

from __future__ import annotations

import argparse
import json
import math
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_SHARDS = CATALOG / "low_risk_review_shards_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "low_risk_reviewer_assignments_20260614.json"
DEFAULT_OUT_MD = CATALOG / "low_risk_reviewer_assignments_20260614.md"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def r3(value: float) -> float:
    return round(value, 3)


def md_link(label: str, path: str | Path) -> str:
    return f"[{label}]({Path(path).resolve()})"


def line_table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def flatten_shards(shards: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for pack in shards.get("packs", []):
        for shard in pack.get("shards", []):
            rows.append(
                {
                    "pack": pack["name"],
                    "shard": int(shard["shard"]),
                    "rows": int(shard["rows"]),
                    "review_html": shard["review_html"],
                    "review_sheet": shard["review_sheet"],
                    "expected_shard_export": shard["expected_shard_export"],
                    "canonical_expected_export": pack["canonical_expected_export"],
                    "ui_status": shard.get("ui_status"),
                    "missing_audio_files": int(shard.get("missing_audio_files", 0)),
                }
            )
    return rows


def assign(shards: list[dict[str, Any]], reviewers: int) -> list[dict[str, Any]]:
    assignments = [
        {
            "reviewer": f"reviewer_{idx:02d}",
            "rows": 0,
            "estimated_minutes_at_90s_per_row": 0.0,
            "shards": [],
        }
        for idx in range(1, reviewers + 1)
    ]
    for shard in sorted(shards, key=lambda row: (-int(row["rows"]), row["pack"], row["shard"])):
        target = min(assignments, key=lambda row: (row["rows"], row["reviewer"]))
        target["shards"].append(shard)
        target["rows"] += shard["rows"]
    for row in assignments:
        row["estimated_minutes_at_90s_per_row"] = r3(row["rows"] * 90 / 60)
        row["estimated_hours_at_90s_per_row"] = r3(row["rows"] * 90 / 3600)
        row["shard_count"] = len(row["shards"])
    return assignments


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--shards", type=Path, default=DEFAULT_SHARDS)
    parser.add_argument("--reviewers", type=int, default=4)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()
    if args.reviewers < 1:
        raise SystemExit("--reviewers must be >= 1")

    shard_summary = read_json(args.shards)
    shard_rows = flatten_shards(shard_summary)
    broken = [
        row
        for row in shard_rows
        if row["ui_status"] != "ready" or row["missing_audio_files"] != 0
    ]
    assignments = assign(shard_rows, args.reviewers)
    total_rows = sum(row["rows"] for row in assignments)
    max_rows = max((row["rows"] for row in assignments), default=0)
    min_rows = min((row["rows"] for row in assignments), default=0)

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_for_assignment" if not broken and total_rows == shard_summary.get("review_rows") else "broken",
        "reviewers": args.reviewers,
        "total_shards": len(shard_rows),
        "total_rows": total_rows,
        "expected_rows": shard_summary.get("review_rows"),
        "broken_shards": len(broken),
        "max_assigned_rows": max_rows,
        "min_assigned_rows": min_rows,
        "row_spread": max_rows - min_rows,
        "estimated_total_reviewer_hours_at_90s_per_row": r3(total_rows * 90 / 3600),
        "estimated_clock_hours_if_parallel_at_90s_per_row": r3(max_rows * 90 / 3600),
        "assignments": assignments,
        "after_exports_command": "python3 audio_cleaning/scripts/process_low_risk_label_exports.py --write",
        "low_level_apply_command": "python3 audio_cleaning/scripts/apply_available_shortest_path_labels.py --write --refresh",
        "counting_rule": "Assignments only divide review work. Hours still require exported labels, policy gates, final packaging/promotion, and acceptance.",
        "source_artifacts": {"shards": str(args.shards)},
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Low-risk reviewer assignments",
        "",
        f"Status: **{summary['status']}**. Reviewers: **{args.reviewers}**. Shards: **{len(shard_rows)}**. Rows: **{total_rows} / {summary['expected_rows']}**.",
        f"At 90s/row this is **{summary['estimated_total_reviewer_hours_at_90s_per_row']} reviewer-hours** and about **{summary['estimated_clock_hours_if_parallel_at_90s_per_row']} clock-hours** if reviewers work in parallel.",
        f"Assignment spread: **{min_rows}-{max_rows} rows** per reviewer.",
        "",
        *line_table(
            ["Reviewer", "Rows", "Shards", "Estimated h at 90s/row"],
            [
                [
                    row["reviewer"],
                    row["rows"],
                    row["shard_count"],
                    row["estimated_hours_at_90s_per_row"],
                ]
                for row in assignments
            ],
        ),
        "",
        "## Shards",
        "",
        "| Reviewer | Pack | Shard | Rows | Review | Expected shard export |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for assignment in assignments:
        for shard in assignment["shards"]:
            md.append(
                "| "
                + " | ".join(
                    [
                        assignment["reviewer"],
                        shard["pack"],
                        str(shard["shard"]),
                        str(shard["rows"]),
                        md_link("review", shard["review_html"]),
                        shard["expected_shard_export"],
                    ]
                )
                + " |"
            )
    md.extend(
        [
            "",
            "After all ten shard exports exist in Downloads, run the safe processor:",
            "",
            "```bash",
            summary["after_exports_command"],
            "```",
            "",
            "Low-level apply command for debugging only:",
            "",
            "```bash",
            summary["low_level_apply_command"],
            "```",
            "",
            summary["counting_rule"],
            "",
        ]
    )
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)
    if summary["status"] != "ready_for_assignment":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
