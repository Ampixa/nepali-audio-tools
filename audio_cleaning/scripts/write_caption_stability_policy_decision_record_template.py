#!/usr/bin/env python3
"""Write a fillable caption-stability policy decision record template."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_PACKET = CATALOG / "caption_stability_policy_decision_packet_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "caption_stability_policy_decision_record_TEMPLATE_20260614.json"
DEFAULT_OUT_MD = CATALOG / "caption_stability_policy_decision_record_TEMPLATE_20260614.md"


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
        "policy_name": packet["policy_name"],
        "allowed_decisions": [option["decision"] for option in packet["decision_options"]],
        "decision": "",
        "policy_owner_name": "",
        "policy_owner_role": "",
        "decision_date": "",
        "decision_rationale": "",
        "conservative_review_rows": packet["conservative_review_rows"],
        "conservative_open_fields": packet["conservative_open_fields"],
        "reduced_review_rows_if_accepted": packet["reduced_review_rows_if_policy_accepted"],
        "remaining_field_decisions_if_accepted": packet["remaining_field_decisions_if_policy_accepted"],
        "required_acceptance_checks": [
            {"check": "Stable/source captions accepted as text-match evidence for text-only stop/go rows", "state": "unchecked"},
            {"check": "Policy applies only to this audited 20260614 stop/go queue", "state": "unchecked"},
            {"check": "Policy does not waive audio-clean or TTS speaker-suitability review", "state": "unchecked"},
            {"check": "Reduced review export will be combined with seeded text-match pass rows before accounting", "state": "unchecked"},
            {"check": "Final packaging, acceptance gates, and validation remain required before counting hours", "state": "unchecked"},
        ],
        "open_non_policy_gates": [
            gate for gate in packet["blocking_gates"] if gate != "caption_stability_policy_decision"
        ],
        "counting_rule": (
            "This template does not approve the caption-stability policy. Fill it and regenerate reports before "
            "using the reduced path for accounting."
        ),
        "source_artifacts": packet["source_artifacts"] | {"policy_decision_packet": str(args.packet)},
    }
    args.out_json.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Caption-stability policy decision record template",
        "",
        f"Generated: {record['generated_at']}",
        "",
        "## Decision Fields",
        "",
        *line_table(
            ["Field", "Value"],
            [
                ["policy", record["policy_name"]],
                ["allowed decisions", ", ".join(record["allowed_decisions"])],
                ["decision", ""],
                ["policy owner name", ""],
                ["policy owner role", ""],
                ["decision date", ""],
                ["decision rationale", ""],
                ["conservative review", f"{record['conservative_review_rows']} rows / {record['conservative_open_fields']} fields"],
                ["reduced review if accepted", f"{record['reduced_review_rows_if_accepted']} rows / {record['remaining_field_decisions_if_accepted']} fields"],
            ],
        ),
        "",
        "## Required Checks For accept_text_match_waiver_for_stable_source_captions",
        "",
        *[f"- [ ] {row['check']}" for row in record["required_acceptance_checks"]],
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
