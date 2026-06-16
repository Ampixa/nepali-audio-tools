#!/usr/bin/env python3
"""Write a fillable IndicVoices-R policy decision record template."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_PACKET = CATALOG / "ai4bharat_indicvoices_r_policy_decision_packet_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "ai4bharat_indicvoices_r_policy_decision_record_TEMPLATE_20260614.json"
DEFAULT_OUT_MD = CATALOG / "ai4bharat_indicvoices_r_policy_decision_record_TEMPLATE_20260614.md"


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


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--packet", type=Path, default=DEFAULT_PACKET)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    packet = read_json(args.packet)
    record = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "template_policy_decision_not_made",
        "source": packet["source"],
        "candidate_hours": packet["candidate_hours"],
        "candidate_rows": packet["candidate_rows"],
        "license_spdx": packet["license_spdx"],
        "license_url": packet["license_url"],
        "allowed_decisions": [option["decision"] for option in packet["decision_options"]],
        "decision": "",
        "policy_owner_name": "",
        "policy_owner_role": "",
        "decision_date": "",
        "decision_rationale": "",
        "required_acceptance_checks": [
            {
                "check": "CC-BY-4.0 accepted for intended TTS training/release use",
                "state": "unchecked",
            },
            {
                "check": "Attribution text approved",
                "state": "unchecked",
            },
            {
                "check": "Attribution targets approved: dataset/model card, training manifest README, training package NOTICE, downstream release notes",
                "state": "unchecked",
            },
            {
                "check": "No implied endorsement language retained",
                "state": "unchecked",
            },
            {
                "check": "Known privacy/publicity/moral-rights caveat accepted or escalated",
                "state": "unchecked",
            },
            {
                "check": "HF gated access/release-policy risk accepted or escalated",
                "state": "unchecked",
            },
        ],
        "prepared_attribution_notice": packet["prepared_attribution_notice"],
        "notice_path": packet["notice_path"],
        "open_non_policy_gates": [
            gate for gate in packet["blocking_gates"] if gate != "license_policy"
        ],
        "counting_rule": (
            "This template does not approve the policy gate. Fill it and regenerate the policy/audit "
            "artifacts before any IndicVoices-R hours can count."
        ),
        "source_artifacts": packet["source_artifacts"] | {"policy_decision_packet": str(args.packet)},
    }

    args.out_json.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md = [
        "# IndicVoices-R policy decision record template",
        "",
        f"Generated: {record['generated_at']}",
        "",
        "## Decision Fields",
        "",
        *line_table(
            ["Field", "Value"],
            [
                ["source", record["source"]],
                ["candidate hours", record["candidate_hours"]],
                ["candidate rows", record["candidate_rows"]],
                ["license", f"{record['license_spdx']} ({record['license_url']})"],
                ["allowed decisions", ", ".join(record["allowed_decisions"])],
                ["decision", ""],
                ["policy owner name", ""],
                ["policy owner role", ""],
                ["decision date", ""],
                ["decision rationale", ""],
            ],
        ),
        "",
        "## Required Checks For accept_with_attribution",
        "",
        *[f"- [ ] {row['check']}" for row in record["required_acceptance_checks"]],
        "",
        "## Prepared Attribution",
        "",
        record["prepared_attribution_notice"],
        "",
        f"Notice file: `{record['notice_path']}`",
        "",
        "## Non-Policy Gates Still Open",
        "",
        *[f"- {gate}" for gate in record["open_non_policy_gates"]],
        "",
        f"Counting rule: {record['counting_rule']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)


if __name__ == "__main__":
    main()
