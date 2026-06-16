#!/usr/bin/env python3
"""Write acceptance gates for the 1000h machine-risk-exclusion strategy."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_TRIAGE = CATALOG / "machine_low_risk_1000h_triage_20260614.json"
DEFAULT_BACKFILL_STATUS = CATALOG / "low_risk_backfill_review_packs_20260614" / "low_risk_backfill_labeling_status.json"
DEFAULT_HANDOFF = CATALOG / "low_risk_labeling_handoff_20260614.json"
DEFAULT_POLICY_PACKET = CATALOG / "ai4bharat_indicvoices_r_policy_decision_packet_20260614.json"
DEFAULT_TTS_GATE = CATALOG / "tts_final_acceptance_gate_audit_20260614.json"
DEFAULT_RISK_EXCLUDED_PACKAGE = CATALOG / "risk_excluded_low_risk_package_20260614.json"
DEFAULT_RISK_EXCLUDED_PACKAGE_AUDIT = CATALOG / "risk_excluded_low_risk_package_audit_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "risk_exclusion_acceptance_checklist_20260614.json"
DEFAULT_OUT_MD = CATALOG / "risk_exclusion_acceptance_checklist_20260614.md"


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


def gate(closed: bool) -> str:
    return "closed" if closed else "open"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--triage", type=Path, default=DEFAULT_TRIAGE)
    parser.add_argument("--backfill-status", type=Path, default=DEFAULT_BACKFILL_STATUS)
    parser.add_argument("--handoff", type=Path, default=DEFAULT_HANDOFF)
    parser.add_argument("--policy-packet", type=Path, default=DEFAULT_POLICY_PACKET)
    parser.add_argument("--tts-gate", type=Path, default=DEFAULT_TTS_GATE)
    parser.add_argument("--risk-excluded-package", type=Path, default=DEFAULT_RISK_EXCLUDED_PACKAGE)
    parser.add_argument("--risk-excluded-package-audit", type=Path, default=DEFAULT_RISK_EXCLUDED_PACKAGE_AUDIT)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    triage = read_json(args.triage)
    backfill = read_json(args.backfill_status)
    handoff = read_json(args.handoff)
    policy = read_json(args.policy_packet)
    tts_gate = read_json(args.tts_gate)
    risk_excluded_package = read_json(args.risk_excluded_package)
    risk_excluded_package_audit = read_json(args.risk_excluded_package_audit)

    sources = {row["source"]: row for row in triage["sources"]}
    tts_low_risk_hours = sources["current_audio_unique_tts_silver"]["machine_low_risk_hours"]
    indic_low_risk_hours = sources["AI4Bharat_IndicVoices_R_Nepali"]["machine_low_risk_hours"]
    projected_total = triage["projected_hours_if_machine_low_risk_accepted"]
    projected_surplus = triage["projected_surplus_if_machine_low_risk_accepted"]

    handoff_rows = {row["name"]: row for row in handoff["rows"]}

    def handoff_row_closed(name: str) -> bool:
        row = handoff_rows[name]
        return int(row["unlabeled_low_risk_rows"]) == 0 and int(row["labeled_low_risk_rows"]) == int(row["low_risk_rows_required"])

    tts_existing_labels_closed = handoff_row_closed("tts_existing_random_low_risk_subset")
    tts_backfill_labels_closed = handoff_row_closed("tts_low_risk_backfill")
    indic_existing_labels_closed = handoff_row_closed("indicvoices_existing_strict_low_risk_subset")
    indic_backfill_labels_closed = handoff_row_closed("indicvoices_low_risk_backfill")
    tts_package_ok = (
        tts_gate["prefinal_package_audit_status"] == "ok"
        and int(tts_gate["prefinal_package_missing_audio_files"]) == 0
        and int(tts_gate["prefinal_package_exact_pcm_duplicate_groups"]) == 0
    )
    indic_policy_closed = policy["policy_decision_closed"] is True
    risk_excluded_package_closed = (
        risk_excluded_package["status"] == "ok_risk_excluded_package_staged"
        and risk_excluded_package_audit["status"] == "ok"
        and risk_excluded_package_audit["manifest_rows"] == risk_excluded_package["rows"]
        and risk_excluded_package_audit["missing_audio_files"] == 0
        and risk_excluded_package_audit["exact_pcm_duplicate_groups"] == 0
        and risk_excluded_package_audit["absolute_audio_path_rows"] == 0
    )

    items = [
        {
            "item": "risk_exclusion_tts_low_risk_slice",
            "candidate_hours": tts_low_risk_hours,
            "counted_now_hours": 0.0,
            "gates": [
                {
                    "gate": "base_random_low_risk_labels",
                    "state": gate(tts_existing_labels_closed),
                    "evidence": f"labeled={handoff_rows['tts_existing_random_low_risk_subset']['labeled_low_risk_rows']}/{handoff_rows['tts_existing_random_low_risk_subset']['low_risk_rows_required']}; export_exists={handoff_rows['tts_existing_random_low_risk_subset']['export_exists']}",
                },
                {
                    "gate": "backfill_low_risk_labels",
                    "state": gate(tts_backfill_labels_closed),
                    "evidence": f"labeled={handoff_rows['tts_low_risk_backfill']['labeled_low_risk_rows']}/{handoff_rows['tts_low_risk_backfill']['low_risk_rows_required']}; export_exists={handoff_rows['tts_low_risk_backfill']['export_exists']}",
                },
                {
                    "gate": "exclude_machine_risk_rows_from_package",
                    "state": gate(risk_excluded_package_closed),
                    "evidence": f"package_status={risk_excluded_package['status']}; audit_status={risk_excluded_package_audit['status']}; rows={risk_excluded_package_audit['manifest_rows']}; missing={risk_excluded_package_audit['missing_audio_files']}; duplicate_groups={risk_excluded_package_audit['exact_pcm_duplicate_groups']}",
                },
                {
                    "gate": "prefinal_package_ok",
                    "state": gate(tts_package_ok),
                    "evidence": f"status={tts_gate['prefinal_package_audit_status']}; missing={tts_gate['prefinal_package_missing_audio_files']}; duplicate_groups={tts_gate['prefinal_package_exact_pcm_duplicate_groups']}",
                },
                {
                    "gate": "final_acceptance_accounting",
                    "state": "open",
                    "evidence": "No ledger/accepted-clean accounting update has counted the low-risk slice.",
                },
            ],
        },
        {
            "item": "risk_exclusion_indicvoices_low_risk_slice",
            "candidate_hours": indic_low_risk_hours,
            "counted_now_hours": 0.0,
            "gates": [
                {
                    "gate": "strict_random_low_risk_labels",
                    "state": gate(indic_existing_labels_closed),
                    "evidence": f"labeled={handoff_rows['indicvoices_existing_strict_low_risk_subset']['labeled_low_risk_rows']}/{handoff_rows['indicvoices_existing_strict_low_risk_subset']['low_risk_rows_required']}; export_exists={handoff_rows['indicvoices_existing_strict_low_risk_subset']['export_exists']}",
                },
                {
                    "gate": "backfill_low_risk_labels",
                    "state": gate(indic_backfill_labels_closed),
                    "evidence": f"labeled={handoff_rows['indicvoices_low_risk_backfill']['labeled_low_risk_rows']}/{handoff_rows['indicvoices_low_risk_backfill']['low_risk_rows_required']}; export_exists={handoff_rows['indicvoices_low_risk_backfill']['export_exists']}",
                },
                {
                    "gate": "license_policy",
                    "state": gate(indic_policy_closed),
                    "evidence": f"policy_status={policy['status']}; policy_decision_closed={policy['policy_decision_closed']}",
                },
                {
                    "gate": "exclude_machine_risk_rows_from_package",
                    "state": gate(risk_excluded_package_closed),
                    "evidence": f"package_status={risk_excluded_package['status']}; audit_status={risk_excluded_package_audit['status']}; rows={risk_excluded_package_audit['manifest_rows']}; missing={risk_excluded_package_audit['missing_audio_files']}; duplicate_groups={risk_excluded_package_audit['exact_pcm_duplicate_groups']}",
                },
                {
                    "gate": "final_acceptance_accounting",
                    "state": "open",
                    "evidence": "No ledger/accepted-clean accounting update has counted the low-risk slice.",
                },
            ],
        },
    ]
    for item in items:
        item["open_gates"] = [row["gate"] for row in item["gates"] if row["state"] != "closed"]
        item["state"] = "ready_for_acceptance" if not item["open_gates"] else "blocked"

    checklist = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "blocked",
        "strategy": "exclude_machine_risk_rows",
        "accepted_clean_hours": triage["accepted_clean_hours"],
        "counted_clean_hours_added": 0.0,
        "combined_machine_low_risk_hours": triage["combined_machine_low_risk_hours"],
        "projected_hours_if_accepted": projected_total,
        "projected_surplus_if_accepted": projected_surplus,
        "risk_excluded_package_status": risk_excluded_package["status"],
        "risk_excluded_package_audit_status": risk_excluded_package_audit["status"],
        "risk_excluded_package_rows": risk_excluded_package_audit["manifest_rows"],
        "risk_excluded_package_hours": risk_excluded_package_audit["duration_hours"],
        "risk_excluded_package_duplicate_groups": risk_excluded_package_audit["exact_pcm_duplicate_groups"],
        "backfill_label_status": {
            "overall_status": backfill["overall_status"],
            "total_rows": backfill["total_rows"],
            "labeled_rows": backfill["labeled_rows"],
            "unlabeled_rows": backfill["unlabeled_rows"],
        },
        "low_risk_label_status": {
            "status": handoff["status"],
            "total_rows": handoff["required_low_risk_label_rows"],
            "labeled_rows": handoff["labeled_low_risk_rows"],
            "unlabeled_rows": handoff["unlabeled_low_risk_rows"],
            "exported_files_present": handoff["exported_files_present"],
        },
        "items": items,
        "next_actions": [
            "Finish the 640-row low-risk handoff, preferably via the balanced 10-shard reviewer assignment route.",
            "Decide IndicVoices CC-BY-4.0 policy before counting IndicVoices hours.",
            "Keep the staged risk-excluded package and its dedupe/audio audit green.",
            "Update accepted-clean accounting only after labels, policy, packaging, and validation pass.",
        ],
        "counting_rule": "This checklist is not acceptance. It only records the gates required before the machine-low-risk slices can count.",
        "source_artifacts": {
            "triage": str(args.triage),
            "backfill_status": str(args.backfill_status),
            "handoff": str(args.handoff),
            "policy_packet": str(args.policy_packet),
            "tts_gate": str(args.tts_gate),
            "risk_excluded_package": str(args.risk_excluded_package),
            "risk_excluded_package_audit": str(args.risk_excluded_package_audit),
        },
    }
    args.out_json.write_text(json.dumps(checklist, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Risk-exclusion acceptance checklist",
        "",
        f"Generated: {checklist['generated_at']}",
        "",
        "## Summary",
        "",
        *line_table(
            ["Metric", "Value"],
            [
                ["status", checklist["status"]],
                ["strategy", checklist["strategy"]],
                ["accepted clean hours", checklist["accepted_clean_hours"]],
                ["counted clean hours added", checklist["counted_clean_hours_added"]],
                ["combined machine low-risk hours", checklist["combined_machine_low_risk_hours"]],
                ["projected hours if accepted", checklist["projected_hours_if_accepted"]],
                ["projected surplus if accepted", checklist["projected_surplus_if_accepted"]],
                ["risk-excluded package audit", checklist["risk_excluded_package_audit_status"]],
                ["risk-excluded package rows", checklist["risk_excluded_package_rows"]],
                ["low-risk labels", f"{handoff['labeled_low_risk_rows']} / {handoff['required_low_risk_label_rows']}"],
                ["backfill labels", f"{backfill['labeled_rows']} / {backfill['total_rows']}"],
            ],
        ),
        "",
        "## Items",
        "",
        *line_table(
            ["Item", "Hours", "State", "Open gates"],
            [
                [
                    item["item"],
                    item["candidate_hours"],
                    item["state"],
                    ",".join(item["open_gates"]),
                ]
                for item in items
            ],
        ),
        "",
        "## Next Actions",
        "",
        *[f"- {item}" for item in checklist["next_actions"]],
        "",
        f"Counting rule: {checklist['counting_rule']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)


if __name__ == "__main__":
    main()
