#!/usr/bin/env python3
"""Write the IndicVoices-R policy decision packet for clean-audio acceptance."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_LICENSE_ATTRIBUTION = CATALOG / "ai4bharat_indicvoices_r_license_attribution_20260614.json"
DEFAULT_ACCEPTANCE_READINESS = CATALOG / "ai4bharat_indicvoices_r_acceptance_readiness_20260614.json"
DEFAULT_DECISION_RECORD_TEMPLATE = CATALOG / "ai4bharat_indicvoices_r_policy_decision_record_TEMPLATE_20260614.md"
DEFAULT_OUT_JSON = CATALOG / "ai4bharat_indicvoices_r_policy_decision_packet_20260614.json"
DEFAULT_OUT_MD = CATALOG / "ai4bharat_indicvoices_r_policy_decision_packet_20260614.md"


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
    parser.add_argument("--license-attribution", type=Path, default=DEFAULT_LICENSE_ATTRIBUTION)
    parser.add_argument("--acceptance-readiness", type=Path, default=DEFAULT_ACCEPTANCE_READINESS)
    parser.add_argument("--decision-record-template", type=Path, default=DEFAULT_DECISION_RECORD_TEMPLATE)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    license_attribution = read_json(args.license_attribution)
    readiness = read_json(args.acceptance_readiness)

    cc_by_40_summary = {
        "official_deed_url": license_attribution["license_url"],
        "summary_source": "Creative Commons Attribution 4.0 International deed",
        "permissions_summary": [
            "The deed describes share and adapt permissions, including commercial use, while license terms are followed.",
        ],
        "obligations_summary": [
            "Give appropriate credit.",
            "Provide a link to the license.",
            "Indicate if changes were made.",
            "Avoid implying licensor endorsement.",
            "Do not apply additional legal or technical restrictions that block license-permitted uses.",
        ],
        "notices_summary": [
            "The deed is a summary, not the legal license text.",
            "Other rights such as publicity, privacy, or moral rights may still matter for the intended use.",
            "No warranties are provided by the license deed.",
        ],
    }

    required_attribution_targets = [
        "final dataset card or model card",
        "training manifest README",
        "training package NOTICE",
        "release notes for any downstream dataset/model built from this candidate",
    ]
    decision_options = [
        {
            "decision": "accept_with_attribution",
            "meaning": "Policy owner accepts CC-BY-4.0 for this TTS-base use and confirms the attribution targets before hours can be counted.",
            "still_required": [
                "human listening labels",
                "machine-risk acceptance from listening evidence",
                "final clean-hour accounting update",
            ],
        },
        {
            "decision": "reject_for_release_policy",
            "meaning": "Do not use IndicVoices-R in the 1000h TTS base because CC-BY-4.0 or upstream-rights risk does not fit release/training policy.",
            "still_required": [
                "keep this candidate at 0 counted hours",
                "use guarded YouTube or another fallback for the post-silver gap",
            ],
        },
        {
            "decision": "hold_for_legal_review",
            "meaning": "Keep the package ready but uncounted until a policy/legal reviewer signs off on license and rights risk.",
            "still_required": [
                "named reviewer decision",
                "approved attribution placement",
                "human listening labels before any clean-hour acceptance",
            ],
        },
    ]

    open_risks = [
        "This packet is not legal approval.",
        "HF license metadata says CC-BY-4.0, but upstream speaker consent and third-party rights are not independently proven here.",
        "Creative Commons notes that publicity, privacy, or moral rights may still limit intended use.",
        "The dataset is gated=auto on Hugging Face, so access terms and release policy still need owner acceptance.",
        "Attribution placement in final release/training artifacts is prepared but not approved.",
        "Machine QC found acoustic-risk rows; the QC-risk listening pack is still unlabeled.",
        "Human listening labels are still open, so generated/stable captions alone are not enough to count this as clean TTS-base audio.",
    ]

    blocking_gates = list(readiness.get("blocking_gates", []))
    if "license_policy" not in blocking_gates:
        blocking_gates.append("license_policy")

    packet = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": license_attribution["source"],
        "status": "policy_decision_required",
        "counted_clean_hours": 0.0,
        "candidate_rows": license_attribution["candidate_rows"],
        "candidate_hours": license_attribution["candidate_hours"],
        "repo_id": license_attribution["repo_id"],
        "source_url": license_attribution["source_url"],
        "gated": license_attribution["gated"],
        "hf_license_tag": license_attribution["hf_license_tag"],
        "license_name": license_attribution["license_name"],
        "license_spdx": license_attribution["license_spdx"],
        "license_url": license_attribution["license_url"],
        "policy_decision_closed": False,
        "recommended_current_action": "hold_until_labels_and_policy_owner_decision",
        "cc_by_40_summary": cc_by_40_summary,
        "prepared_attribution_notice": license_attribution["attribution_notice"],
        "notice_path": license_attribution["notice_path"],
        "decision_record_template": str(args.decision_record_template),
        "required_attribution_targets": required_attribution_targets,
        "decision_options": decision_options,
        "open_risks": open_risks,
        "evidence": {
            "candidate_rows": readiness["candidate_rows"],
            "candidate_hours": readiness["candidate_hours"],
            "removed_accepted_text_overlap_rows": license_attribution["removed_accepted_text_overlap_rows"],
            "removed_accepted_text_overlap_hours": license_attribution["removed_accepted_text_overlap_hours"],
            "removed_internal_repeated_text_rows": license_attribution["removed_internal_repeated_text_rows"],
            "removed_internal_repeated_text_hours": license_attribution["removed_internal_repeated_text_hours"],
            "package_ready": license_attribution["package_ready"],
            "prefinal_package_rows": license_attribution["prefinal_package_rows"],
            "prefinal_package_hours": license_attribution["prefinal_package_hours"],
            "acceptance_status": readiness["status"],
            "acceptance_blocking_gates": readiness["blocking_gates"],
        },
        "blocking_gates": blocking_gates,
        "counting_rule": (
            "IndicVoices-R remains 0 counted clean/TTS-base hours until policy decision, human listening "
            "labels, machine-risk acceptance, final accounting, and report validation are closed."
        ),
        "source_artifacts": {
            "license_attribution": str(args.license_attribution),
            "acceptance_readiness": str(args.acceptance_readiness),
            "decision_record_template": str(args.decision_record_template),
            "official_cc_by_40_deed": license_attribution["license_url"],
        },
    }

    args.out_json.write_text(json.dumps(packet, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# IndicVoices-R policy decision packet",
        "",
        f"Generated: {packet['generated_at']}",
        "",
        "## Summary",
        "",
        *line_table(
            ["Metric", "Value"],
            [
                ["status", packet["status"]],
                ["source", packet["source"]],
                ["counted clean hours", packet["counted_clean_hours"]],
                ["candidate hours", packet["candidate_hours"]],
                ["candidate rows", packet["candidate_rows"]],
                ["repo", packet["repo_id"]],
                ["source URL", packet["source_url"]],
                ["license", f"{packet['license_spdx']} ({packet['license_url']})"],
                ["policy decision closed", packet["policy_decision_closed"]],
                ["recommended current action", packet["recommended_current_action"]],
            ],
        ),
        "",
        "## CC-BY-4.0 Decision Context",
        "",
        f"Official deed: {packet['license_url']}",
        "",
        "The official Creative Commons deed describes broad share/adapt permissions, including commercial use, if license terms are followed. The key operational obligations for this packet are attribution, license link, change indication, no implied endorsement, and no extra restrictions. The deed also says the deed is only a summary and that other rights such as privacy, publicity, or moral rights may still affect intended use.",
        "",
        "## Prepared Attribution",
        "",
        packet["prepared_attribution_notice"],
        "",
        f"Notice file: `{packet['notice_path']}`",
        f"Decision record template: `{packet['decision_record_template']}`",
        "",
        "## Required Attribution Targets",
        "",
        *[f"- {target}" for target in required_attribution_targets],
        "",
        "## Decision Options",
        "",
        *line_table(
            ["Decision", "Meaning"],
            [[option["decision"], option["meaning"]] for option in decision_options],
        ),
        "",
        "## Open Risks",
        "",
        *[f"- {risk}" for risk in open_risks],
        "",
        "## Evidence",
        "",
        *line_table(
            ["Metric", "Value"],
            [[key, value] for key, value in packet["evidence"].items()],
        ),
        "",
        f"Counting rule: {packet['counting_rule']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)


if __name__ == "__main__":
    main()
