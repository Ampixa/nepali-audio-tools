#!/usr/bin/env python3
"""Write a concise blocker/action board for reaching 1000h clean audio."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_GATE_MATRIX = CATALOG / "clean_audio_candidate_gate_matrix_20260614.json"
DEFAULT_YIELD_THRESHOLDS = CATALOG / "acceptance_yield_thresholds_20260614.json"
DEFAULT_LABEL_STATUS = CATALOG / "shortest_path_labeling_status_20260614.json"
DEFAULT_TTS_FINAL_GATE = CATALOG / "tts_final_acceptance_gate_audit_20260614.json"
DEFAULT_INDIC_READINESS = CATALOG / "ai4bharat_indicvoices_r_acceptance_readiness_20260614.json"
DEFAULT_GUARDED_PREFLIGHT = CATALOG / "guarded_youtube_candidate_preflight_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "clean_audio_1000h_closure_blocker_board_20260614.json"
DEFAULT_OUT_MD = CATALOG / "clean_audio_1000h_closure_blocker_board_20260614.md"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def line_table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def gate_row(rows_by_item: dict[str, dict[str, Any]], item: str) -> dict[str, Any]:
    return rows_by_item[item]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--gate-matrix", type=Path, default=DEFAULT_GATE_MATRIX)
    parser.add_argument("--yield-thresholds", type=Path, default=DEFAULT_YIELD_THRESHOLDS)
    parser.add_argument("--label-status", type=Path, default=DEFAULT_LABEL_STATUS)
    parser.add_argument("--tts-final-gate", type=Path, default=DEFAULT_TTS_FINAL_GATE)
    parser.add_argument("--indic-readiness", type=Path, default=DEFAULT_INDIC_READINESS)
    parser.add_argument("--guarded-preflight", type=Path, default=DEFAULT_GUARDED_PREFLIGHT)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    gate_matrix = read_json(args.gate_matrix)
    yield_thresholds = read_json(args.yield_thresholds)
    label_status = read_json(args.label_status)
    tts_final_gate = read_json(args.tts_final_gate)
    indic_readiness = read_json(args.indic_readiness)
    guarded = read_json(args.guarded_preflight)
    rows_by_item = {row["item"]: row for row in gate_matrix["rows"]}
    scenarios = {row["scenario"]: row for row in yield_thresholds["rows"]}

    accepted = float(gate_matrix["accepted_clean_hours_now"])
    target = float(gate_matrix["target_hours"])
    silver = gate_row(rows_by_item, "promote_audio_unique_tts_silver")
    indic = gate_row(rows_by_item, "AI4Bharat_IndicVoices_R_Nepali")
    guarded_row = gate_row(rows_by_item, "candidate_after_listening_combined")
    shunya = rows_by_item.get("hf_shunyalabs_nepali_speech_dataset", {})

    board_rows = [
        {
            "rank": 1,
            "item": "promote_audio_unique_tts_silver",
            "hours": silver["hours"],
            "counted_now_hours": silver["counted_now_hours"],
            "owner": "reviewer + final_acceptance",
            "status": "prefinal_package_ready_labels_open",
            "blocking_gates": silver["blocking_gates"],
            "machine_ready": True,
            "label_rows": int(tts_final_gate["sample_rows"]),
            "labeled_rows": int(tts_final_gate["labeled_rows"]),
            "unlabeled_rows": int(tts_final_gate["unlabeled_rows"]),
            "next_action": "Finish 480 base labels plus 160 QC-risk labels, then close explicit final promotion/acceptance.",
            "why_it_matters": "This raises accepted clean audio from 758.2035h to 948.32115h if fully accepted.",
        },
        {
            "rank": 2,
            "item": "AI4Bharat_IndicVoices_R_Nepali",
            "hours": indic["hours"],
            "counted_now_hours": indic["counted_now_hours"],
            "owner": "reviewer + policy",
            "status": indic_readiness["status"],
            "blocking_gates": indic_readiness["blocking_gates"],
            "machine_ready": False,
            "label_rows": 320,
            "labeled_rows": 0,
            "unlabeled_rows": 320,
            "next_action": "Finish strict/random and QC-risk labels; decide CC-BY-4.0 policy; accept/reject machine-risk rows via listening evidence.",
            "why_it_matters": (
                f"After full silver acceptance, only {scenarios['silver_full_then_indicvoices']['required_yield_pct']}% "
                f"IndicVoices yield, about {scenarios['silver_full_then_indicvoices']['approx_required_label_rows']} keep labels, is needed to cross 1000h."
            ),
        },
        {
            "rank": 3,
            "item": "candidate_after_listening_combined",
            "hours": guarded_row["hours"],
            "counted_now_hours": guarded_row["counted_now_hours"],
            "owner": "approval + k2_machine + reviewer",
            "status": guarded["status"],
            "blocking_gates": guarded_row["blocking_gates"],
            "machine_ready": False,
            "label_rows": "",
            "labeled_rows": "",
            "unlabeled_rows": "",
            "next_action": "Only after explicit approval, run guarded k2 extraction/cleaning and then dedupe/listen/package.",
            "why_it_matters": (
                f"After full silver acceptance, guarded YouTube needs {scenarios['silver_full_then_guarded_youtube']['required_yield_pct']}% "
                "of estimated clean hours to close the gap, but it is not part of the current label workload."
            ),
        },
        {
            "rank": 4,
            "item": "hf_shunyalabs_nepali_speech_dataset",
            "hours": shunya.get("hours", 0.0),
            "counted_now_hours": shunya.get("counted_now_hours", 0.0),
            "owner": "policy + source_provenance + reviewer + packaging",
            "status": shunya.get("status", ""),
            "blocking_gates": shunya.get("blocking_gates", []),
            "machine_ready": False,
            "label_rows": 320,
            "labeled_rows": 0,
            "unlabeled_rows": 320,
            "next_action": "Use only as fallback: resolve missing license/source provenance, then finish random/QC-risk labels and packaging.",
            "why_it_matters": (
                f"Numerically sufficient after silver at {scenarios['silver_full_then_shunyalabs']['required_yield_pct']}% yield, "
                "but weaker than IndicVoices because license/source provenance is open."
            ),
        },
    ]

    action_owner_counts: dict[str, int] = {}
    for row in board_rows:
        action_owner_counts[row["owner"]] = action_owner_counts.get(row["owner"], 0) + 1

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "target_hours": target,
        "accepted_clean_hours": accepted,
        "base_gap_hours": round(target - accepted, 6),
        "projected_after_full_audio_unique_tts_silver_hours": gate_matrix["projected_hours_after_accepting_audio_unique_silver"],
        "gap_after_full_audio_unique_tts_silver_hours": gate_matrix["gap_after_accepting_audio_unique_silver_hours"],
        "shortest_path_label_status": {
            "overall_status": label_status["overall_status"],
            "labeled_rows": label_status["labeled_rows"],
            "total_rows": label_status["total_rows"],
            "exported_files_present": label_status["exported_files_present"],
        },
        "shortest_path_equal_yield_required_pct": yield_thresholds["shortest_path_equal_yield_required_pct"],
        "shortest_path_equal_yield_approx_label_rows": yield_thresholds["shortest_path_equal_yield_approx_label_rows"],
        "rows": board_rows,
        "action_owner_counts": action_owner_counts,
        "next_best_path": [
            "Finish 640 TTS silver labels and final promotion closure.",
            "Finish 320 IndicVoices labels and decide CC-BY-4.0 policy/machine-risk acceptance.",
            "Use guarded YouTube or Shunyalabs only if the silver+IndicVoices yield is insufficient or policy blocks IndicVoices.",
        ],
        "counting_rule": "Rows are blocker/action planning only. Hours still count 0 until each source's labels, policy gates, dedupe, packaging/promotion, and final acceptance pass.",
        "source_artifacts": {
            "gate_matrix": str(args.gate_matrix),
            "yield_thresholds": str(args.yield_thresholds),
            "label_status": str(args.label_status),
            "tts_final_gate": str(args.tts_final_gate),
            "indic_readiness": str(args.indic_readiness),
            "guarded_preflight": str(args.guarded_preflight),
        },
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# 1000h closure blocker board",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        "## Summary",
        "",
        *line_table(
            ["Metric", "Value"],
            [
                ["accepted clean hours", accepted],
                ["base gap", summary["base_gap_hours"]],
                ["after full audio-unique TTS silver", summary["projected_after_full_audio_unique_tts_silver_hours"]],
                ["gap after full audio-unique TTS silver", summary["gap_after_full_audio_unique_tts_silver_hours"]],
                ["shortest-path labels", f"{label_status['labeled_rows']} / {label_status['total_rows']}"],
                ["shortest-path exported files", label_status["exported_files_present"]],
                ["equal-yield keep rate needed", f"{summary['shortest_path_equal_yield_required_pct']}%"],
                ["approx keep labels needed", summary["shortest_path_equal_yield_approx_label_rows"]],
            ],
        ),
        "",
        "## Board",
        "",
        *line_table(
            ["Rank", "Item", "Hours", "Owner", "Status", "Blocking gates", "Labels", "Next action"],
            [
                [
                    row["rank"],
                    row["item"],
                    row["hours"],
                    row["owner"],
                    row["status"],
                    ",".join(row["blocking_gates"]),
                    f"{row['labeled_rows']}/{row['label_rows']}" if row["label_rows"] != "" else "",
                    row["next_action"],
                ]
                for row in board_rows
            ],
        ),
        "",
        "## Next Best Path",
        "",
        *[f"- {item}" for item in summary["next_best_path"]],
        "",
        f"Counting rule: {summary['counting_rule']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)


if __name__ == "__main__":
    main()
