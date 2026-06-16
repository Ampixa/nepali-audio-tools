#!/usr/bin/env python3
"""Write a single-reviewer low-risk shard review plan."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_SHARDS = CATALOG / "low_risk_review_shards_20260614.json"
DEFAULT_PROGRESS = CATALOG / "low_risk_reviewer_progress_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "single_human_low_risk_review_plan_20260614.json"
DEFAULT_OUT_MD = CATALOG / "single_human_low_risk_review_plan_20260614.md"
SAFE_PROCESS_COMMAND = "python3 audio_cleaning/scripts/process_low_risk_label_exports.py --write"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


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


def ordered_shards(shards: dict[str, Any]) -> list[dict[str, Any]]:
    order = {
        "tts_existing_random_low_risk_subset": 1,
        "tts_low_risk_backfill": 2,
        "indicvoices_existing_strict_low_risk_subset": 3,
        "indicvoices_low_risk_backfill": 4,
    }
    rows: list[dict[str, Any]] = []
    for pack in shards.get("packs", []):
        for shard in pack.get("shards", []):
            rows.append(
                {
                    "pack": pack["name"],
                    "pack_order": order.get(pack["name"], 99),
                    "shard": int(shard["shard"]),
                    "rows": int(shard["rows"]),
                    "review_html": shard["review_html"],
                    "expected_shard_export": shard["expected_shard_export"],
                    "canonical_expected_export": pack["canonical_expected_export"],
                    "estimated_hours_at_90s_per_row": round(int(shard["rows"]) * 90 / 3600, 3),
                }
            )
    return sorted(rows, key=lambda row: (row["pack_order"], row["shard"]))


def session_for_index(index: int) -> int:
    # Ten shards become four work sessions of roughly four hours each.
    if index <= 2:
        return 1
    if index <= 4:
        return 2
    if index <= 7:
        return 3
    return 4


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--shards", type=Path, default=DEFAULT_SHARDS)
    parser.add_argument("--progress", type=Path, default=DEFAULT_PROGRESS)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    shards_summary = read_json(args.shards)
    progress = read_json(args.progress) if args.progress.exists() else {}
    shards = ordered_shards(shards_summary)
    for index, row in enumerate(shards, start=1):
        row["order"] = index
        row["session"] = session_for_index(index)

    total_rows = sum(row["rows"] for row in shards)
    total_hours = round(total_rows * 90 / 3600, 3)
    sessions: list[dict[str, Any]] = []
    for session in sorted({row["session"] for row in shards}):
        session_rows = [row for row in shards if row["session"] == session]
        rows = sum(row["rows"] for row in session_rows)
        sessions.append(
            {
                "session": session,
                "shards": len(session_rows),
                "rows": rows,
                "estimated_hours_at_90s_per_row": round(rows * 90 / 3600, 3),
                "first_order": min(row["order"] for row in session_rows),
                "last_order": max(row["order"] for row in session_rows),
            }
        )

    out = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_single_reviewer",
        "total_rows": total_rows,
        "total_shards": len(shards),
        "labeled_rows": progress.get("labeled_rows", 0),
        "missing_shard_exports": progress.get("missing_shard_exports", len(shards)),
        "estimated_total_hours_at_90s_per_row": total_hours,
        "recommended_session_count": len(sessions),
        "safe_process_command": SAFE_PROCESS_COMMAND,
        "sessions": sessions,
        "shards": shards,
        "counting_rule": "This plan only makes the human workflow doable by one reviewer. Hours still require complete exports, safe processing, policy gates, packaging, and acceptance.",
        "source_artifacts": {"shards": str(args.shards), "progress": str(args.progress)},
    }
    args.out_json.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Single-human low-risk review plan",
        "",
        f"Generated: {out['generated_at']}",
        "",
        f"Status: **{out['status']}**. Rows: **{out['labeled_rows']} / {out['total_rows']}**. Shards: **{out['total_shards']}**. Missing exports: **{out['missing_shard_exports']}**.",
        f"At 90s/row this is about **{out['estimated_total_hours_at_90s_per_row']} hours** for one reviewer. Split it into **{out['recommended_session_count']} sessions** so it is doable.",
        "",
        "After all ten shard exports exist in Downloads, run:",
        "",
        "```bash",
        out["safe_process_command"],
        "```",
        "",
        "## Sessions",
        "",
        *line_table(
            ["Session", "Shard orders", "Rows", "Estimated h at 90s/row"],
            [
                [
                    row["session"],
                    f"{row['first_order']}-{row['last_order']}",
                    row["rows"],
                    row["estimated_hours_at_90s_per_row"],
                ]
                for row in sessions
            ],
        ),
        "",
        "## Queue",
        "",
        *line_table(
            ["Order", "Session", "Pack", "Shard", "Rows", "Estimated h", "Review", "Expected export"],
            [
                [
                    row["order"],
                    row["session"],
                    row["pack"],
                    row["shard"],
                    row["rows"],
                    row["estimated_hours_at_90s_per_row"],
                    md_link("open", row["review_html"]),
                    row["expected_shard_export"],
                ]
                for row in shards
            ],
        ),
        "",
        f"Counting rule: {out['counting_rule']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)


if __name__ == "__main__":
    main()
