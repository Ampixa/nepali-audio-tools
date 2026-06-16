#!/usr/bin/env python3
"""Write the caption-stability text-match policy decision packet."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_IMPACT = CATALOG / "caption_stability_policy_impact_20260614.json"
DEFAULT_REDUCED_REVIEW = CATALOG / "caption_policy_reduced_stop_go_review_20260614.json"
DEFAULT_COMBINE = CATALOG / "caption_policy_reduced_export_combine_20260614.json"
DEFAULT_ROUNDTRIP = CATALOG / "caption_policy_reduced_roundtrip_20260614.json"
DEFAULT_TEMPLATE = CATALOG / "caption_stability_policy_decision_record_TEMPLATE_20260614.md"
DEFAULT_OUT_JSON = CATALOG / "caption_stability_policy_decision_packet_20260614.json"
DEFAULT_OUT_MD = CATALOG / "caption_stability_policy_decision_packet_20260614.md"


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
    parser.add_argument("--impact", type=Path, default=DEFAULT_IMPACT)
    parser.add_argument("--reduced-review", type=Path, default=DEFAULT_REDUCED_REVIEW)
    parser.add_argument("--combine", type=Path, default=DEFAULT_COMBINE)
    parser.add_argument("--roundtrip", type=Path, default=DEFAULT_ROUNDTRIP)
    parser.add_argument("--decision-record-template", type=Path, default=DEFAULT_TEMPLATE)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    impact = read_json(args.impact)
    reduced = read_json(args.reduced_review)
    combine = read_json(args.combine)
    roundtrip = read_json(args.roundtrip)

    decision_options = [
        {
            "decision": "accept_text_match_waiver_for_stable_source_captions",
            "meaning": "Policy owner accepts stable/source captions as enough text-match evidence for text-only rows in this stop/go queue.",
            "still_required": [
                "review/export the reduced audio/speaker queue",
                "combine reduced export with seed rows",
                "run post-export accounting",
                "final packaging, acceptance gates, and release markers",
            ],
        },
        {
            "decision": "reject_text_match_waiver",
            "meaning": "Keep the conservative 446-row stop/go review; stable/source captions alone are not accepted for text-match pass.",
            "still_required": [
                "complete the conservative stop/go review export",
                "run post-export accounting and final gates",
            ],
        },
        {
            "decision": "hold_for_more_asr_or_sampling",
            "meaning": "Do not accept or reject yet; gather more ASR/listening evidence before changing review scope.",
            "still_required": [
                "define the extra evidence threshold",
                "keep all caption-policy hours at 0 counted",
            ],
        },
    ]
    blocking_gates = [
        "caption_stability_policy_decision",
        "reduced_human_export",
        "post_export_accounting",
        "final_packaging",
        "acceptance_gates",
    ]
    packet = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "policy_decision_required",
        "policy_name": impact["policy_name"],
        "counted_clean_hours": 0.0,
        "policy_decision_closed": False,
        "recommended_current_action": "hold_until_policy_owner_decision_or_use_conservative_stop_go",
        "conservative_review_rows": impact["review_rows_before_policy"],
        "conservative_open_fields": impact["open_field_decisions_before_policy"],
        "text_only_rows_waivable_if_policy_accepted": impact["text_only_rows_waivable_if_policy_accepted"],
        "text_only_represented_hours_waivable_if_policy_accepted": impact[
            "text_only_represented_hours_waivable_if_policy_accepted"
        ],
        "reduced_review_rows_if_policy_accepted": reduced["reduced_review_rows"],
        "remaining_field_decisions_if_policy_accepted": reduced["remaining_field_decisions"],
        "remaining_represented_hours_if_policy_accepted": reduced["remaining_represented_hours"],
        "exception_keep_needed_after_policy_hours": impact["exception_keep_needed_after_caption_policy_hours"],
        "success_stop_remaining_index_if_all_reviewed_keep": impact[
            "success_stop_remaining_index_if_all_reviewed_keep"
        ],
        "success_stop_original_queue_rank_if_all_reviewed_keep": impact[
            "success_stop_original_queue_rank_if_all_reviewed_keep"
        ],
        "mechanical_roundtrip_status": roundtrip["status"],
        "mechanical_roundtrip_combined_rows": roundtrip["combine_combined_rows"],
        "mechanical_roundtrip_process_missing_fields": roundtrip["process_missing_human_fields"],
        "real_reduced_export_status": combine["status"],
        "real_reduced_export_exists": combine["reduced_export_exists"],
        "decision_record_template": str(args.decision_record_template),
        "decision_options": decision_options,
        "open_risks": [
            "This is not a legal/license decision; it is only a transcript/text-match evidence policy.",
            "Stable/generated/source captions can still contain systematic transcript drift or omissions.",
            "This policy does not prove audio cleanliness, background-noise absence, single-speaker quality, or TTS speaker suitability.",
            "Reduced path is mechanically roundtrip-tested only with synthetic labels; real reduced export is still missing.",
            "No hours count until policy decision, real labels, accounting, final packaging, and validation all pass.",
        ],
        "blocking_gates": blocking_gates,
        "counting_rule": (
            "Caption-stability waiver remains 0 counted clean/TTS-base hours until a policy decision record is filled, "
            "the reduced review export exists, combine/accounting/final gates pass, and report validation succeeds."
        ),
        "source_artifacts": {
            "impact": str(args.impact),
            "reduced_review": str(args.reduced_review),
            "combine": str(args.combine),
            "roundtrip": str(args.roundtrip),
            "decision_record_template": str(args.decision_record_template),
        },
    }
    args.out_json.write_text(json.dumps(packet, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Caption-stability text-match policy decision packet",
        "",
        f"Generated: {packet['generated_at']}",
        "",
        "## Summary",
        "",
        *line_table(
            ["Metric", "Value"],
            [
                ["status", packet["status"]],
                ["policy", packet["policy_name"]],
                ["counted clean hours", packet["counted_clean_hours"]],
                ["conservative review", f"{packet['conservative_review_rows']} rows / {packet['conservative_open_fields']} fields"],
                [
                    "waivable if accepted",
                    f"{packet['text_only_rows_waivable_if_policy_accepted']} rows / {packet['text_only_represented_hours_waivable_if_policy_accepted']}h",
                ],
                [
                    "reduced review if accepted",
                    f"{packet['reduced_review_rows_if_policy_accepted']} rows / {packet['remaining_field_decisions_if_policy_accepted']} fields",
                ],
                ["mechanical roundtrip", packet["mechanical_roundtrip_status"]],
                ["real reduced export exists", packet["real_reduced_export_exists"]],
            ],
        ),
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
        *[f"- {risk}" for risk in packet["open_risks"]],
        "",
        f"Decision record template: `{packet['decision_record_template']}`",
        "",
        f"Counting rule: {packet['counting_rule']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)


if __name__ == "__main__":
    main()
