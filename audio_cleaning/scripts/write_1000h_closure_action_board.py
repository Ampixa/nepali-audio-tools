#!/usr/bin/env python3
"""Write the ranked action board for closing the 1000h clean-audio target."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_DASHBOARD = CATALOG / "asr_assisted_single_human_dashboard_20260614.json"
DEFAULT_OPERATOR_RUNBOOK = CATALOG / "single_human_stop_go_operator_runbook_20260614.json"
DEFAULT_POLICY_BOARD = CATALOG / "policy_export_gate_board_20260615.json"
DEFAULT_AUTOMATION = CATALOG / "audio_clean_automation_scorecard_20260615.json"
DEFAULT_TOOLING = CATALOG / "github_local_tooling_scorecard_20260615.json"
DEFAULT_SOURCE_LEDGER = CATALOG / "clean_audio_source_ledger_20260614.json"
DEFAULT_FALLBACK = CATALOG / "clean_audio_fallback_readiness_board_20260614.json"
DEFAULT_YOUTUBE_LEDGER = CATALOG / "youtube_podcast_source_ledger_20260614.json"
DEFAULT_HF_PROVENANCE = CATALOG / "hf_machine_clean_provenance_matrix_20260614.json"
DEFAULT_INDIC_POLICY = CATALOG / "ai4bharat_indicvoices_r_policy_decision_packet_20260614.json"
DEFAULT_CURRENT = CATALOG / "clean_audio_current_snapshot_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "clean_audio_1000h_closure_action_board_20260615.json"
DEFAULT_OUT_TSV = CATALOG / "clean_audio_1000h_closure_action_board_20260615.tsv"
DEFAULT_OUT_MD = CATALOG / "clean_audio_1000h_closure_action_board_20260615.md"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def h(value: Any) -> float:
    try:
        return round(float(value), 6)
    except (TypeError, ValueError):
        return 0.0


def add_row(
    rows: list[dict[str, Any]],
    *,
    rank: int,
    action: str,
    owner: str,
    status: str,
    first_blocker: str,
    candidate_hours: float,
    can_close_target: bool,
    human_rows: int = 0,
    human_fields: int = 0,
    estimated_human_hours: float = 0.0,
    counted_now_hours: float = 0.0,
    next_command_or_artifact: str = "",
    expected_export_or_record: str = "",
    evidence: str = "",
    note: str = "",
) -> None:
    rows.append(
        {
            "rank": rank,
            "action": action,
            "owner": owner,
            "status": status,
            "first_blocker": first_blocker,
            "candidate_hours": h(candidate_hours),
            "counted_now_hours": h(counted_now_hours),
            "can_close_target": bool(can_close_target),
            "human_rows": int(human_rows or 0),
            "human_fields": int(human_fields or 0),
            "estimated_human_hours": h(estimated_human_hours),
            "next_command_or_artifact": next_command_or_artifact,
            "expected_export_or_record": expected_export_or_record,
            "evidence": evidence,
            "note": note,
        }
    )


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
    parser.add_argument("--dashboard", type=Path, default=DEFAULT_DASHBOARD)
    parser.add_argument("--operator-runbook", type=Path, default=DEFAULT_OPERATOR_RUNBOOK)
    parser.add_argument("--policy-board", type=Path, default=DEFAULT_POLICY_BOARD)
    parser.add_argument("--automation", type=Path, default=DEFAULT_AUTOMATION)
    parser.add_argument("--tooling", type=Path, default=DEFAULT_TOOLING)
    parser.add_argument("--source-ledger", type=Path, default=DEFAULT_SOURCE_LEDGER)
    parser.add_argument("--fallback", type=Path, default=DEFAULT_FALLBACK)
    parser.add_argument("--youtube-ledger", type=Path, default=DEFAULT_YOUTUBE_LEDGER)
    parser.add_argument("--hf-provenance", type=Path, default=DEFAULT_HF_PROVENANCE)
    parser.add_argument("--indic-policy", type=Path, default=DEFAULT_INDIC_POLICY)
    parser.add_argument("--current", type=Path, default=DEFAULT_CURRENT)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    dashboard = read_json(args.dashboard)
    operator = read_json(args.operator_runbook)
    policy_board = read_json(args.policy_board)
    automation = read_json(args.automation)
    tooling = read_json(args.tooling)
    source_ledger = read_json(args.source_ledger)
    fallback = read_json(args.fallback)
    youtube_ledger = read_json(args.youtube_ledger)
    hf_provenance = read_json(args.hf_provenance)
    indic_policy = read_json(args.indic_policy)
    current = read_json(args.current)

    accepted = h(current.get("accepted_clean_hours_now", dashboard.get("accepted_clean_hours_now", 0)))
    target = h(current.get("target_hours", dashboard.get("target_hours", 1000)))
    gap = h(target - accepted)
    staged_silver = h(current.get("staged_audio_unique_tts_silver_hours", 0))
    projected_after_silver = h(current.get("projected_hours_after_accepting_audio_unique_silver", 0))
    post_silver_gap = h(current.get("gap_after_accepting_audio_unique_silver_hours", 0))
    single_human_hours = h(dashboard.get("represented_candidate_hours", source_ledger.get("single_human_route_represented_hours", 0)))
    all_keep_total = h(dashboard.get("all_keep_total_hours", source_ledger.get("single_human_all_keep_total_hours", 0)))
    time_estimates = dashboard.get("time_estimates_hours") or {}
    policy_rows = {row["gate"]: row for row in policy_board.get("rows", [])}

    rows: list[dict[str, Any]] = []
    add_row(
        rows,
        rank=1,
        action="complete_single_human_stop_go_export",
        owner="single_human",
        status=operator.get("status", dashboard.get("stop_go_review_status", "")),
        first_blocker="real_export",
        candidate_hours=single_human_hours,
        can_close_target=all_keep_total >= target,
        human_rows=dashboard.get("stop_go_review_rows", operator.get("review_scope", {}).get("review_rows", 0)),
        human_fields=dashboard.get("stop_go_open_field_decisions", operator.get("review_scope", {}).get("open_field_decisions", 0)),
        estimated_human_hours=time_estimates.get("normal_row_plus_audit", 0),
        next_command_or_artifact=dashboard.get("stop_go_review_html", ""),
        expected_export_or_record=dashboard.get("stop_go_expected_export", ""),
        evidence=str(args.dashboard),
        note=(
            f"All-keep route reaches {all_keep_total}h; success checkpoint is "
            f"{dashboard.get('stop_go_success_stop_index', 0)} rows / {dashboard.get('stop_go_success_stop_fields', 0)} fields."
        ),
    )
    add_row(
        rows,
        rank=2,
        action="close_machine_acceptance_policy_and_audit",
        owner="policy_owner_plus_single_human_audit",
        status=policy_rows.get("machine_acceptance_policy", {}).get("status", dashboard.get("machine_acceptance_policy_status", "")),
        first_blocker="policy_decision_and_audit_export",
        candidate_hours=automation.get("machine_proposed_keep_hours", dashboard.get("machine_proposed_keep_represented_hours", 0)),
        can_close_target=False,
        human_rows=dashboard.get("machine_acceptance_policy_audit_rows", 0),
        human_fields=dashboard.get("machine_acceptance_policy_audit_rows", 0),
        estimated_human_hours=h(dashboard.get("machine_acceptance_policy_audit_rows", 0) * 45 / 3600),
        next_command_or_artifact=dashboard.get("machine_acceptance_policy_md", ""),
        expected_export_or_record=policy_rows.get("machine_acceptance_policy", {}).get("decision_record", ""),
        evidence=str(args.policy_board),
        note="Accepting this can reduce review pressure but still leaves exception keep target open.",
    )
    add_row(
        rows,
        rank=3,
        action="decide_caption_stability_policy_or_use_conservative_review",
        owner="policy_owner",
        status=policy_rows.get("caption_stability_policy", {}).get("status", dashboard.get("caption_policy_status", "")),
        first_blocker="policy_decision",
        candidate_hours=dashboard.get("caption_policy_waivable_text_match_hours", 0),
        can_close_target=False,
        human_rows=dashboard.get("caption_policy_reduced_review_rows", 0),
        human_fields=dashboard.get("caption_policy_remaining_field_decisions", 0),
        estimated_human_hours=h(dashboard.get("caption_policy_remaining_field_decisions", 0) * 45 / 3600),
        next_command_or_artifact=dashboard.get("caption_policy_reduced_review_html", ""),
        expected_export_or_record=policy_rows.get("caption_stability_policy", {}).get("decision_record", ""),
        evidence=str(args.policy_board),
        note="Policy acceptance waives stable-caption text-match rows; otherwise use the conservative stop/go export.",
    )
    add_row(
        rows,
        rank=4,
        action="promote_audio_unique_tts_silver_after_final_acceptance",
        owner="single_human_plus_final_acceptance",
        status="blocked_by_final_tts_acceptance",
        first_blocker="listening_labels_and_final_promotion",
        candidate_hours=staged_silver,
        can_close_target=projected_after_silver >= target,
        human_rows=0,
        human_fields=0,
        estimated_human_hours=0.0,
        next_command_or_artifact=str(args.current),
        expected_export_or_record="final_acceptance_record",
        evidence=str(args.source_ledger),
        note=f"After acceptance this projects to {projected_after_silver}h, leaving {post_silver_gap}h.",
    )
    add_row(
        rows,
        rank=5,
        action="approve_guarded_youtube_or_legacy_podcast_k2_run",
        owner="explicit_approval",
        status=youtube_ledger.get("guarded_candidate_status", ""),
        first_blocker="guarded_approval",
        candidate_hours=youtube_ledger.get("guarded_candidate_estimated_clean_hours", 0),
        can_close_target=(projected_after_silver + h(youtube_ledger.get("guarded_candidate_estimated_clean_hours", 0))) >= target,
        next_command_or_artifact=str(args.youtube_ledger),
        expected_export_or_record="ACK_LISTENING_REVIEW",
        evidence=str(args.youtube_ledger),
        note="k2/tooling is ready, but this route is intentionally not launched without approval.",
    )
    add_row(
        rows,
        rank=6,
        action="resolve_hf_machine_clean_source_license",
        owner="source_policy",
        status=hf_provenance.get("status", ""),
        first_blocker="source_license_evidence",
        candidate_hours=hf_provenance.get("selected_hours", 0),
        can_close_target=(projected_after_silver + h(hf_provenance.get("source_license_evidence_present_selected_hours", 0))) >= target,
        next_command_or_artifact=str(args.hf_provenance),
        expected_export_or_record="upstream_license_source_evidence",
        evidence=str(args.hf_provenance),
        note=(
            f"{hf_provenance.get('missing_license_selected_hours', 0)}h missing license; "
            f"{hf_provenance.get('upstream_source_incomplete_selected_hours', 0)}h upstream-source incomplete."
        ),
    )
    add_row(
        rows,
        rank=7,
        action="decide_indicvoices_license_policy_and_labels",
        owner="policy_owner_plus_listening",
        status=indic_policy.get("status", ""),
        first_blocker="license_policy_and_human_listening_labels",
        candidate_hours=indic_policy.get("candidate_hours", 0),
        can_close_target=(projected_after_silver + h(indic_policy.get("candidate_hours", 0))) >= target,
        next_command_or_artifact=str(args.indic_policy),
        expected_export_or_record=indic_policy.get("decision_record_template", ""),
        evidence=str(args.indic_policy),
        note="CC-BY-4.0 attribution package exists, but policy/listening/machine-risk gates remain open.",
    )

    countable_now = h(sum(row["counted_now_hours"] for row in rows))
    real_exports_present = policy_board.get("real_exports_present", 0)
    policy_decisions_closed = policy_board.get("policy_decisions_closed", 0)
    board = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_1000h_closure_action_board_not_acceptance",
        "target_hours": target,
        "accepted_clean_hours_now": accepted,
        "accepted_gap_now_hours": gap,
        "final_tts_base_ready_hours": h(current.get("final_tts_base_ready_hours", 0)),
        "ranked_action_count": len(rows),
        "single_human_primary_action": "complete_single_human_stop_go_export",
        "single_human_review_rows": dashboard.get("stop_go_review_rows", 0),
        "single_human_open_fields": dashboard.get("stop_go_open_field_decisions", 0),
        "single_human_estimated_hours": h(time_estimates.get("normal_row_plus_audit", 0)),
        "single_human_all_keep_total_hours": all_keep_total,
        "single_human_can_close_target_if_all_keep": all_keep_total >= target,
        "machine_policy_candidate_hours": h(automation.get("machine_proposed_keep_hours", 0)),
        "caption_policy_waivable_hours": h(dashboard.get("caption_policy_waivable_text_match_hours", 0)),
        "guarded_youtube_candidate_hours": h(youtube_ledger.get("guarded_candidate_estimated_clean_hours", 0)),
        "github_audio_counted_clean_hours": h(tooling.get("github_audio_counted_clean_hours", 0)),
        "private_hf_additive_hours_now": h(source_ledger.get("private_hf_additive_hours_now", 0)),
        "real_exports_present": real_exports_present,
        "policy_decisions_closed": policy_decisions_closed,
        "counted_clean_hours_from_actions_now": countable_now,
        "rows": rows,
        "counting_rule": "This is an action board only. It moves 0 hours until the named exports/records, final accounting, packaging, and validation close.",
        "known_holes": [
            "Human export presence is required before post-export accounting can move hours.",
            "Machine and caption policies need explicit decision records; templates do not count.",
            "Guarded YouTube/podcast jobs remain intentionally unlaunched without approval.",
            "HF and IndicVoices alternatives need source/license/listening gates before use.",
        ],
        "source_artifacts": {
            "dashboard": str(args.dashboard),
            "operator_runbook": str(args.operator_runbook),
            "policy_board": str(args.policy_board),
            "automation": str(args.automation),
            "tooling": str(args.tooling),
            "source_ledger": str(args.source_ledger),
            "fallback": str(args.fallback),
            "youtube_ledger": str(args.youtube_ledger),
            "hf_provenance": str(args.hf_provenance),
            "indic_policy": str(args.indic_policy),
            "current": str(args.current),
        },
        "out_tsv": str(args.out_tsv),
        "out_md": str(args.out_md),
    }

    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(board, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        fields = [
            "rank",
            "action",
            "owner",
            "status",
            "first_blocker",
            "candidate_hours",
            "counted_now_hours",
            "can_close_target",
            "human_rows",
            "human_fields",
            "estimated_human_hours",
            "next_command_or_artifact",
            "expected_export_or_record",
            "evidence",
            "note",
        ]
        writer = csv.DictWriter(f, fields, delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)

    md = [
        "# 1000h closure action board",
        "",
        f"Status: **{board['status']}**",
        "",
        f"Accepted clean hours now: **{accepted}h**",
        f"Gap to target: **{gap}h**",
        f"Primary single-human action: **{board['single_human_primary_action']}**",
        f"Single-human review: **{board['single_human_review_rows']} rows / {board['single_human_open_fields']} fields**, about **{board['single_human_estimated_hours']}h** at the current estimate.",
        "",
        *line_table(
            ["Rank", "Action", "Owner", "Blocker", "Candidate h", "Rows", "Fields", "Can close"],
            [
                [
                    row["rank"],
                    row["action"],
                    row["owner"],
                    row["first_blocker"],
                    row["candidate_hours"],
                    row["human_rows"],
                    row["human_fields"],
                    row["can_close_target"],
                ]
                for row in rows
            ],
        ),
        "",
        f"Counting rule: {board['counting_rule']}",
    ]
    args.out_md.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(json.dumps({"out_json": str(args.out_json), "status": board["status"], "ranked_action_count": len(rows)}, indent=2))


if __name__ == "__main__":
    main()
