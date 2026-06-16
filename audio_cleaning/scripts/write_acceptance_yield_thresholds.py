#!/usr/bin/env python3
"""Write yield thresholds for crossing 1000h clean audio."""

from __future__ import annotations

import argparse
import json
import math
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_GATE_MATRIX = CATALOG / "clean_audio_candidate_gate_matrix_20260614.json"
DEFAULT_REVIEW_INDEX = CATALOG / "listening_review_pack_index_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "acceptance_yield_thresholds_20260614.json"
DEFAULT_OUT_MD = CATALOG / "acceptance_yield_thresholds_20260614.md"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def pct(value: float | None) -> float | str:
    if value is None:
        return ""
    return round(value * 100, 3)


def r6(value: float) -> float:
    return round(value, 6)


def line_table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def required_yield(gap: float, hours: float) -> float | None:
    return gap / hours if hours else None


def approx_label_rows(required: float | None, rows: int) -> int | str:
    if required is None:
        return ""
    if required > 1.0:
        return f">{rows}"
    return math.ceil(max(0.0, min(required, 1.0)) * rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--gate-matrix", type=Path, default=DEFAULT_GATE_MATRIX)
    parser.add_argument("--review-index", type=Path, default=DEFAULT_REVIEW_INDEX)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    gate_matrix = read_json(args.gate_matrix)
    review_index = read_json(args.review_index)
    rows_by_item = {row["item"]: row for row in gate_matrix["rows"]}
    groups = {row["group"]: row for row in review_index["group_rows"]}

    target = float(gate_matrix["target_hours"])
    accepted = float(gate_matrix["accepted_clean_hours_now"])
    base_gap = r6(target - accepted)
    silver = float(rows_by_item["promote_audio_unique_tts_silver"]["hours"])
    indic = float(rows_by_item["AI4Bharat_IndicVoices_R_Nepali"]["hours"])
    guarded = float(rows_by_item["candidate_after_listening_combined"]["hours"])
    shunya = float(rows_by_item["hf_shunyalabs_nepali_speech_dataset"]["hours"])

    silver_labels = int(groups["current_audio_unique_tts_silver"]["required_label_rows"])
    indic_labels = int(groups["AI4Bharat_IndicVoices_R_Nepali"]["required_label_rows"])
    shortest_labels = int(review_index["shortest_path_unlabeled_rows"])

    gap_after_silver = r6(max(0.0, target - accepted - silver))
    scenarios = [
        {
            "scenario": "silver_only",
            "formula": "accepted + silver",
            "candidate_hours": r6(silver),
            "required_yield": required_yield(base_gap, silver),
            "required_yield_pct": pct(required_yield(base_gap, silver)),
            "approx_required_label_rows": approx_label_rows(required_yield(base_gap, silver), silver_labels),
            "label_rows_basis": silver_labels,
            "can_reach_1000": required_yield(base_gap, silver) is not None and required_yield(base_gap, silver) <= 1.0,
            "note": "Cannot close 1000h alone even at full yield.",
        },
        {
            "scenario": "silver_full_then_indicvoices",
            "formula": "accepted + 100% silver + IndicVoices yield",
            "candidate_hours": r6(indic),
            "required_yield": required_yield(gap_after_silver, indic),
            "required_yield_pct": pct(required_yield(gap_after_silver, indic)),
            "approx_required_label_rows": approx_label_rows(required_yield(gap_after_silver, indic), indic_labels),
            "label_rows_basis": indic_labels,
            "can_reach_1000": True,
            "note": "Shortest non-guarded path if silver is fully accepted; IndicVoices still has license and machine-QC policy gates.",
        },
        {
            "scenario": "indicvoices_full_then_silver",
            "formula": "accepted + 100% IndicVoices + silver yield",
            "candidate_hours": r6(silver),
            "required_yield": required_yield(target - accepted - indic, silver),
            "required_yield_pct": pct(required_yield(target - accepted - indic, silver)),
            "approx_required_label_rows": approx_label_rows(required_yield(target - accepted - indic, silver), silver_labels),
            "label_rows_basis": silver_labels,
            "can_reach_1000": True,
            "note": "Useful if IndicVoices policy is accepted before silver promotion.",
        },
        {
            "scenario": "equal_yield_silver_plus_indicvoices",
            "formula": "accepted + same yield on silver and IndicVoices",
            "candidate_hours": r6(silver + indic),
            "required_yield": required_yield(base_gap, silver + indic),
            "required_yield_pct": pct(required_yield(base_gap, silver + indic)),
            "approx_required_label_rows": approx_label_rows(required_yield(base_gap, silver + indic), shortest_labels),
            "label_rows_basis": shortest_labels,
            "can_reach_1000": True,
            "note": "A compact threshold for interpreting the 960-label shortest path as one combined review effort.",
        },
        {
            "scenario": "silver_full_then_guarded_youtube",
            "formula": "accepted + 100% silver + guarded YouTube yield",
            "candidate_hours": r6(guarded),
            "required_yield": required_yield(gap_after_silver, guarded),
            "required_yield_pct": pct(required_yield(gap_after_silver, guarded)),
            "approx_required_label_rows": "",
            "label_rows_basis": "",
            "can_reach_1000": True,
            "note": "Requires explicit approval before the guarded run; not part of current label workload.",
        },
        {
            "scenario": "silver_full_then_shunyalabs",
            "formula": "accepted + 100% silver + Shunyalabs yield",
            "candidate_hours": r6(shunya),
            "required_yield": required_yield(gap_after_silver, shunya),
            "required_yield_pct": pct(required_yield(gap_after_silver, shunya)),
            "approx_required_label_rows": approx_label_rows(required_yield(gap_after_silver, shunya), int(groups["hf_shunyalabs_nepali_speech_dataset"]["required_label_rows"])),
            "label_rows_basis": int(groups["hf_shunyalabs_nepali_speech_dataset"]["required_label_rows"]),
            "can_reach_1000": True,
            "note": "Numerically sufficient after silver, but license/source provenance and machine-QC gates remain open.",
        },
    ]

    for row in scenarios:
        req = row["required_yield"]
        if req is None:
            row["projected_total_at_required_yield_hours"] = ""
            row["gap_at_required_yield_hours"] = ""
        else:
            if row["scenario"] == "silver_only":
                total = accepted + silver * min(req, 1.0)
            elif row["scenario"] == "silver_full_then_indicvoices":
                total = accepted + silver + indic * req
            elif row["scenario"] == "indicvoices_full_then_silver":
                total = accepted + indic + silver * req
            elif row["scenario"] == "equal_yield_silver_plus_indicvoices":
                total = accepted + (silver + indic) * req
            elif row["scenario"] == "silver_full_then_guarded_youtube":
                total = accepted + silver + guarded * req
            else:
                total = accepted + silver + shunya * req
            row["projected_total_at_required_yield_hours"] = r6(total)
            row["gap_at_required_yield_hours"] = r6(max(0.0, target - total))
        row["required_yield"] = r6(req) if req is not None else ""

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "target_hours": target,
        "accepted_clean_hours": accepted,
        "base_gap_hours": base_gap,
        "audio_unique_tts_silver_hours": silver,
        "indicvoices_hours": indic,
        "guarded_youtube_hours": guarded,
        "shunyalabs_hours": shunya,
        "shortest_path_label_rows": shortest_labels,
        "shortest_path_hours": r6(silver + indic),
        "shortest_path_equal_yield_required_pct": pct(required_yield(base_gap, silver + indic)),
        "shortest_path_equal_yield_approx_label_rows": approx_label_rows(required_yield(base_gap, silver + indic), shortest_labels),
        "rows": scenarios,
        "counting_rule": "Thresholds are planning math only. No hours count until source-specific labels, policy gates, dedupe, packaging/promotion, and acceptance pass.",
        "source_artifacts": {
            "gate_matrix": str(args.gate_matrix),
            "review_index": str(args.review_index),
        },
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Acceptance yield thresholds",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        "## Summary",
        "",
        *line_table(
            ["Metric", "Value"],
            [
                ["accepted clean hours", accepted],
                ["base gap to 1000h", base_gap],
                ["audio-unique TTS silver", silver],
                ["IndicVoices strict candidate", indic],
                ["shortest-path label rows", shortest_labels],
                ["shortest-path hours", summary["shortest_path_hours"]],
                ["shortest-path equal yield required", f"{summary['shortest_path_equal_yield_required_pct']}%"],
                ["approx labels at equal yield", summary["shortest_path_equal_yield_approx_label_rows"]],
            ],
        ),
        "",
        "## Scenarios",
        "",
        *line_table(
            ["Scenario", "Required yield", "Approx labels", "Can reach", "Note"],
            [
                [
                    row["scenario"],
                    f"{row['required_yield_pct']}%" if row["required_yield_pct"] != "" else "",
                    row["approx_required_label_rows"],
                    row["can_reach_1000"],
                    row["note"],
                ]
                for row in scenarios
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
