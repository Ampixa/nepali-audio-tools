#!/usr/bin/env python3
"""Write the post-label acceptance checklist for the 1000h closure path."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_TTS_GATE = CATALOG / "tts_final_acceptance_gate_audit_20260614.json"
DEFAULT_INDIC_READINESS = CATALOG / "ai4bharat_indicvoices_r_acceptance_readiness_20260614.json"
DEFAULT_INDIC_LICENSE = CATALOG / "ai4bharat_indicvoices_r_license_attribution_20260614.json"
DEFAULT_LABEL_STATUS = CATALOG / "shortest_path_labeling_status_20260614.json"
DEFAULT_BLOCKER_BOARD = CATALOG / "clean_audio_1000h_closure_blocker_board_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "post_label_acceptance_checklist_20260614.json"
DEFAULT_OUT_MD = CATALOG / "post_label_acceptance_checklist_20260614.md"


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


def gate(state: bool) -> str:
    return "closed" if state else "open"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tts-gate", type=Path, default=DEFAULT_TTS_GATE)
    parser.add_argument("--indic-readiness", type=Path, default=DEFAULT_INDIC_READINESS)
    parser.add_argument("--indic-license", type=Path, default=DEFAULT_INDIC_LICENSE)
    parser.add_argument("--label-status", type=Path, default=DEFAULT_LABEL_STATUS)
    parser.add_argument("--blocker-board", type=Path, default=DEFAULT_BLOCKER_BOARD)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    tts = read_json(args.tts_gate)
    indic = read_json(args.indic_readiness)
    indic_license = read_json(args.indic_license)
    label_status = read_json(args.label_status)
    board = read_json(args.blocker_board)

    tts_labels_closed = int(tts["unlabeled_rows"]) == 0 and int(tts["labeled_rows"]) == int(tts["sample_rows"])
    tts_all_keep = tts_labels_closed and tts.get("decision_counts", {}).get("keep", 0) == int(tts["sample_rows"])
    tts_machine_package_closed = (
        tts["prefinal_package_audit_status"] == "ok"
        and int(tts["prefinal_package_missing_audio_files"]) == 0
        and int(tts["prefinal_package_absolute_audio_path_rows"]) == 0
        and int(tts["prefinal_package_exact_pcm_duplicate_groups"]) == 0
        and int(tts["prefinal_training_package_ready_lanes"]) == int(tts["lane_count"])
    )
    tts_final_promotion_closed = int(tts["final_packaging_closed_lanes"]) == int(tts["lane_count"])

    indic_gate_state = {row["gate"]: row["state"] for row in indic["gates"]}
    indic_labels_closed = "human_listening_labels" not in indic["blocking_gates"]
    indic_policy_closed = indic_gate_state.get("license_policy") == "closed" and indic_license.get("policy_decision_closed") is True
    indic_machine_risk_closed = indic_gate_state.get("machine_audio_quality") == "closed"
    indic_package_closed = indic_gate_state.get("final_promotion_packaging") == "closed"
    indic_materialization_closed = all(
        indic_gate_state.get(gate_name) == "closed"
        for gate_name in [
            "hf_access_probe",
            "full_audio_materialization",
            "exact_pcm_dedupe",
            "accepted_text_overlap",
            "internal_repeated_text_policy",
            "filtered_candidate_audio_package",
            "listening_pack",
        ]
    )

    items = [
        {
            "item": "promote_audio_unique_tts_silver",
            "candidate_hours": tts["eligible_audio_unique_hours"],
            "current_status": tts["status"],
            "counted_now_hours": 0.0,
            "post_label_acceptance_state": "blocked",
            "gates": [
                {"gate": "labels_all_keep", "state": gate(tts_all_keep), "evidence": f"labeled={tts['labeled_rows']}; unlabeled={tts['unlabeled_rows']}; decisions={tts['decision_counts']}"},
                {"gate": "prefinal_package", "state": gate(tts_machine_package_closed), "evidence": f"status={tts['prefinal_package_audit_status']}; rows={tts['prefinal_package_rows']}; hours={tts['prefinal_package_hours']}; missing={tts['prefinal_package_missing_audio_files']}; duplicate_groups={tts['prefinal_package_exact_pcm_duplicate_groups']}"},
                {"gate": "final_promotion_closure", "state": gate(tts_final_promotion_closed), "evidence": f"closed_lanes={tts['final_packaging_closed_lanes']}/{tts['lane_count']}"},
                {"gate": "acceptance_decision", "state": "open", "evidence": "No accepted clean-base accounting update has been made."},
            ],
            "accept_if": "All 640 rows are keep, prefinal package remains ok, final promotion closure is explicit, and acceptance decision records the audio-unique hours.",
            "reject_or_hold_if": "Any reject/review/unknown/unlabeled row remains, package audit regresses, or final promotion is not explicitly closed.",
            "post_acceptance_hours": tts["eligible_audio_unique_hours"],
        },
        {
            "item": "AI4Bharat_IndicVoices_R_Nepali",
            "candidate_hours": indic["candidate_hours"],
            "current_status": indic["status"],
            "counted_now_hours": 0.0,
            "post_label_acceptance_state": "blocked",
            "gates": [
                {"gate": "labels_all_keep_or_policy_accepted_yield", "state": gate(indic_labels_closed), "evidence": "; ".join(g["evidence"] for g in indic["gates"] if g["gate"] == "human_listening_labels")},
                {"gate": "license_policy", "state": gate(indic_policy_closed), "evidence": f"license_status={indic_license['status']}; policy_decision_closed={indic_license['policy_decision_closed']}; notice={indic_license['notice_path']}"},
                {"gate": "machine_audio_quality_policy", "state": gate(indic_machine_risk_closed), "evidence": "; ".join(g["evidence"] for g in indic["gates"] if g["gate"] == "machine_audio_quality")},
                {"gate": "materialization_dedupe_text_package", "state": gate(indic_materialization_closed), "evidence": f"closed_gates={','.join(indic['closed_gates'])}"},
                {"gate": "final_promotion_packaging", "state": gate(indic_package_closed), "evidence": "; ".join(g["evidence"] for g in indic["gates"] if g["gate"] == "final_promotion_packaging")},
            ],
            "accept_if": "Listening labels support the realized yield, CC-BY-4.0 policy is explicitly accepted with attribution placement, machine-risk rows are accepted/rejected from evidence, and final package remains ok.",
            "reject_or_hold_if": "Policy does not accept CC-BY-4.0 obligations, machine-risk listening evidence is poor, or the realized keep yield is below the remaining gap.",
            "post_acceptance_hours": indic["candidate_hours"],
        },
    ]

    for item in items:
        open_gates = [row["gate"] for row in item["gates"] if row["state"] != "closed"]
        item["open_gates"] = open_gates
        item["post_label_acceptance_state"] = "ready_for_acceptance" if not open_gates else "blocked"

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "blocked",
        "accepted_clean_hours": board["accepted_clean_hours"],
        "post_silver_projected_hours": board["projected_after_full_audio_unique_tts_silver_hours"],
        "post_silver_gap_hours": board["gap_after_full_audio_unique_tts_silver_hours"],
        "label_status": {
            "labeled_rows": label_status["labeled_rows"],
            "total_rows": label_status["total_rows"],
            "exported_files_present": label_status["exported_files_present"],
        },
        "items": items,
        "next_acceptance_actions": [
            "Fill and apply the four shortest-path label exports.",
            "Refresh reports so TTS and Indic label summaries update.",
            "For TTS silver, close final promotion/acceptance only if all labels are keep and package audit remains ok.",
            "For IndicVoices, close CC-BY-4.0 policy and machine-risk acceptance before counting any hours.",
        ],
        "counting_rule": "This checklist is an acceptance decision aid only. It does not count hours; accepted clean hours change only after the acceptance artifacts and ledgers are updated and validation passes.",
        "source_artifacts": {
            "tts_gate": str(args.tts_gate),
            "indic_readiness": str(args.indic_readiness),
            "indic_license": str(args.indic_license),
            "label_status": str(args.label_status),
            "blocker_board": str(args.blocker_board),
        },
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Post-label acceptance checklist",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        "## Summary",
        "",
        *line_table(
            ["Metric", "Value"],
            [
                ["status", summary["status"]],
                ["accepted clean hours", summary["accepted_clean_hours"]],
                ["post-silver projected hours", summary["post_silver_projected_hours"]],
                ["post-silver gap", summary["post_silver_gap_hours"]],
                ["shortest-path labels", f"{label_status['labeled_rows']} / {label_status['total_rows']}"],
                ["exported label files", label_status["exported_files_present"]],
            ],
        ),
        "",
        "## Items",
        "",
        *line_table(
            ["Item", "Hours", "State", "Open gates", "Accept if"],
            [
                [
                    item["item"],
                    item["candidate_hours"],
                    item["post_label_acceptance_state"],
                    ",".join(item["open_gates"]),
                    item["accept_if"],
                ]
                for item in items
            ],
        ),
        "",
        "## Next Acceptance Actions",
        "",
        *[f"- {item}" for item in summary["next_acceptance_actions"]],
        "",
        f"Counting rule: {summary['counting_rule']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)


if __name__ == "__main__":
    main()
