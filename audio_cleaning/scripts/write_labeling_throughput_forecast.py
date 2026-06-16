#!/usr/bin/env python3
"""Write a reviewer-throughput forecast for the clean-audio labeling gate."""

from __future__ import annotations

import argparse
import json
import math
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_REVIEW_INDEX = CATALOG / "listening_review_pack_index_20260614.json"
DEFAULT_YIELD_THRESHOLDS = CATALOG / "acceptance_yield_thresholds_20260614.json"
DEFAULT_LOW_RISK_YIELD = CATALOG / "risk_exclusion_label_yield_forecast_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "labeling_throughput_forecast_20260614.json"
DEFAULT_OUT_MD = CATALOG / "labeling_throughput_forecast_20260614.md"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def r3(value: float) -> float:
    return round(value, 3)


def line_table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def forecast_rows(rows: int) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for seconds_per_row in [60, 90, 120]:
        reviewer_hours = rows * seconds_per_row / 3600.0
        for reviewers in [1, 2, 4]:
            for focused_hours_per_reviewer_day in [4, 6]:
                calendar_days = reviewer_hours / (reviewers * focused_hours_per_reviewer_day)
                out.append(
                    {
                        "seconds_per_row": seconds_per_row,
                        "reviewers": reviewers,
                        "focused_hours_per_reviewer_day": focused_hours_per_reviewer_day,
                        "reviewer_hours": r3(reviewer_hours),
                        "calendar_days": r3(calendar_days),
                        "rounded_working_days": math.ceil(calendar_days),
                    }
                )
    return out


def throughput_rows(rows: int) -> list[dict[str, Any]]:
    return [
        {
            "rows_per_day": rows_per_day,
            "calendar_days": r3(rows / rows_per_day),
            "rounded_working_days": math.ceil(rows / rows_per_day),
        }
        for rows_per_day in [150, 250, 400, 640]
    ]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--review-index", type=Path, default=DEFAULT_REVIEW_INDEX)
    parser.add_argument("--yield-thresholds", type=Path, default=DEFAULT_YIELD_THRESHOLDS)
    parser.add_argument("--low-risk-yield", type=Path, default=DEFAULT_LOW_RISK_YIELD)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    review_index = read_json(args.review_index)
    yield_thresholds = read_json(args.yield_thresholds)
    low_risk_yield = read_json(args.low_risk_yield)
    shortest_groups = set(review_index["shortest_path_groups"])
    shortest_packs = [
        row
        for row in review_index["rows"]
        if row["active_gate"] and row["group"] in shortest_groups
    ]
    shortest_packs.sort(key=lambda row: (review_index["shortest_path_groups"].index(row["group"]), row["pack_kind"]))

    shortest_rows = int(review_index["shortest_path_unlabeled_rows"])
    low_risk_rows = sum(int(row["unlabeled_rows"]) for row in low_risk_yield["groups"])
    low_risk_candidate_hours = float(low_risk_yield["combined_low_risk_candidate_hours"])
    low_risk_required_keep_pct = float(low_risk_yield["aggregate_required_keep_pct"])
    low_risk_preview_total = float(low_risk_yield["preview_total_if_all_keep"])
    low_risk_preview_surplus = float(low_risk_yield["preview_surplus_if_all_keep"])
    total_active_rows = int(review_index["active_unlabeled_rows"])
    approx_keep_rows = int(yield_thresholds["shortest_path_equal_yield_approx_label_rows"])
    equal_yield_pct = float(yield_thresholds["shortest_path_equal_yield_required_pct"])
    silver_after_indic = next(
        row for row in yield_thresholds["rows"] if row["scenario"] == "silver_full_then_indicvoices"
    )

    forecast = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "shortest_path_groups": review_index["shortest_path_groups"],
        "shortest_path_unlabeled_rows": shortest_rows,
        "shortest_path_unlockable_hours": review_index["shortest_path_unlockable_hours"],
        "current_best_low_risk_unlabeled_rows": low_risk_rows,
        "current_best_low_risk_candidate_hours": low_risk_candidate_hours,
        "current_best_low_risk_required_keep_pct": low_risk_required_keep_pct,
        "current_best_low_risk_preview_total_if_all_keep": low_risk_preview_total,
        "current_best_low_risk_preview_surplus_if_all_keep": low_risk_preview_surplus,
        "total_active_unlabeled_rows": total_active_rows,
        "equal_yield_required_pct": equal_yield_pct,
        "approx_keep_labels_needed_at_equal_yield": approx_keep_rows,
        "silver_full_then_indicvoices_required_pct": silver_after_indic["required_yield_pct"],
        "silver_full_then_indicvoices_approx_labels": silver_after_indic["approx_required_label_rows"],
        "reviewer_time_assumptions": forecast_rows(shortest_rows),
        "current_best_low_risk_reviewer_time_assumptions": forecast_rows(low_risk_rows),
        "current_best_low_risk_rows_per_day_assumptions": throughput_rows(low_risk_rows),
        "rows_per_day_assumptions": throughput_rows(shortest_rows),
        "shortest_path_packs": [
            {
                "group": row["group"],
                "pack_kind": row["pack_kind"],
                "rows": row["unlabeled_rows"],
                "unlockable_hours": row["unlockable_hours"],
                "review_html": row["review_html"],
                "review_sheet": row["review_sheet"],
                "missing_audio_files": row["missing_audio_files"],
                "blocker_class": row["blocker_class"],
            }
            for row in shortest_packs
        ],
        "why_labeling_takes_time": [
            "The current best low-risk route is 640 separate listening decisions over 248.194511 candidate hours.",
            "That route has only 6.398011h surplus if every low-risk candidate is kept, so it needs a 97.422% aggregate keep rate.",
            "The shortest non-guarded path is 960 separate listening decisions, not a compute job.",
            "The current accepted clean total is 758.2035h, so the 1000h gap is 241.7965h.",
            "The 960-row path covers 294.117019h; if silver and IndicVoices have the same keep rate, 82.211% of the reviewed path must survive.",
            "TTS silver has 640 unlabeled rows and cannot close 1000h alone even at 100% yield.",
            "IndicVoices adds enough hours only after its human labels plus license, machine-QC, and acceptance gates pass.",
            "All active shortest-path review files and audio are present; the open work is judgment, policy, and final promotion.",
        ],
        "counting_rule": "Forecasts estimate human review time only. No hours count until labels, policy gates, dedupe, packaging/promotion, and final acceptance pass.",
        "source_artifacts": {
            "review_index": str(args.review_index),
            "yield_thresholds": str(args.yield_thresholds),
            "low_risk_yield": str(args.low_risk_yield),
        },
    }

    args.out_json.write_text(json.dumps(forecast, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Labeling throughput forecast",
        "",
        f"Generated: {forecast['generated_at']}",
        "",
        "## Summary",
        "",
        *line_table(
            ["Metric", "Value"],
            [
                ["shortest-path groups", ", ".join(forecast["shortest_path_groups"])],
                ["current best low-risk unlabeled rows", low_risk_rows],
                ["current best low-risk candidate hours", low_risk_candidate_hours],
                ["current best low-risk required keep rate", f"{low_risk_required_keep_pct}%"],
                ["current best low-risk all-keep surplus", low_risk_preview_surplus],
                ["shortest-path unlabeled rows", shortest_rows],
                ["shortest-path unlockable hours", forecast["shortest_path_unlockable_hours"]],
                ["total active unlabeled rows", total_active_rows],
                ["equal-yield required keep rate", f"{equal_yield_pct}%"],
                ["approx keep labels at equal yield", approx_keep_rows],
                ["if silver is fully accepted, IndicVoices required keep rate", f"{silver_after_indic['required_yield_pct']}%"],
                ["if silver is fully accepted, IndicVoices approx keep labels", silver_after_indic["approx_required_label_rows"]],
            ],
        ),
        "",
        "## Why it takes time",
        "",
        *[f"- {item}" for item in forecast["why_labeling_takes_time"]],
        "",
        "## Current best low-risk reviewer-time scenarios",
        "",
        *line_table(
            ["Sec/row", "Reviewers", "Focused h/day/reviewer", "Reviewer h", "Calendar days", "Rounded working days"],
            [
                [
                    row["seconds_per_row"],
                    row["reviewers"],
                    row["focused_hours_per_reviewer_day"],
                    row["reviewer_hours"],
                    row["calendar_days"],
                    row["rounded_working_days"],
                ]
                for row in forecast["current_best_low_risk_reviewer_time_assumptions"]
            ],
        ),
        "",
        "## Current best low-risk rows-per-day scenarios",
        "",
        *line_table(
            ["Rows/day", "Calendar days", "Rounded working days"],
            [
                [row["rows_per_day"], row["calendar_days"], row["rounded_working_days"]]
                for row in forecast["current_best_low_risk_rows_per_day_assumptions"]
            ],
        ),
        "",
        "## Broader 960-row reviewer-time scenarios",
        "",
        *line_table(
            ["Sec/row", "Reviewers", "Focused h/day/reviewer", "Reviewer h", "Calendar days", "Rounded working days"],
            [
                [
                    row["seconds_per_row"],
                    row["reviewers"],
                    row["focused_hours_per_reviewer_day"],
                    row["reviewer_hours"],
                    row["calendar_days"],
                    row["rounded_working_days"],
                ]
                for row in forecast["reviewer_time_assumptions"]
            ],
        ),
        "",
        "## Broader 960-row rows-per-day scenarios",
        "",
        *line_table(
            ["Rows/day", "Calendar days", "Rounded working days"],
            [
                [row["rows_per_day"], row["calendar_days"], row["rounded_working_days"]]
                for row in forecast["rows_per_day_assumptions"]
            ],
        ),
        "",
        "## Shortest-path pack order",
        "",
        *line_table(
            ["Group", "Pack", "Rows", "Unlockable h", "Missing audio", "Review HTML"],
            [
                [
                    row["group"],
                    row["pack_kind"],
                    row["rows"],
                    row["unlockable_hours"],
                    row["missing_audio_files"],
                    row["review_html"],
                ]
                for row in forecast["shortest_path_packs"]
            ],
        ),
        "",
        f"Counting rule: {forecast['counting_rule']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)


if __name__ == "__main__":
    main()
