#!/usr/bin/env python3
"""Write the current single-human dashboard for ASR-assisted TTS triage."""

from __future__ import annotations

import argparse
import csv
import html
import json
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_EXCEPTION_REVIEW = CATALOG / "asr_assisted_exception_review_20260614.json"
DEFAULT_ASR_PREFILL = CATALOG / "asr_assisted_machine_label_prefill_20260614.json"
DEFAULT_AUDIO_EVIDENCE = CATALOG / "low_risk_machine_audio_evidence_20260614.json"
DEFAULT_BACKGROUND_NOISE_COVERAGE = CATALOG / "background_noise_automation_coverage_20260614.json"
DEFAULT_STRONGER_NOISE_AUTOMATION_DECISION = CATALOG / "stronger_noise_automation_decision_20260614.json"
DEFAULT_STOP_GO_STRONGER_NOISE_PROBE = CATALOG / "stop_go_stronger_noise_probe_20260614.json"
DEFAULT_ENHANCED_CANDIDATE_REVIEW_PACKET = CATALOG / "stop_go_enhanced_candidate_review_packet_20260614.json"
DEFAULT_ENHANCED_AUDIO_REVIEW_INDEX = CATALOG / "enhanced_audio_review_index_20260615.json"
DEFAULT_MACHINE_ACCEPTANCE_FRONTIER = CATALOG / "machine_acceptance_frontier_20260614.json"
DEFAULT_MACHINE_ACCEPTANCE_POLICY_PACKET = CATALOG / "machine_acceptance_policy_packet_20260614.json"
DEFAULT_CURRENT_SNAPSHOT = CATALOG / "clean_audio_current_snapshot_20260614.json"
DEFAULT_SOURCE_LEDGER = CATALOG / "clean_audio_source_ledger_20260614.json"
DEFAULT_CANDIDATE_GATE_MATRIX = CATALOG / "clean_audio_candidate_gate_matrix_20260614.json"
DEFAULT_HOUR_ACCOUNTING = CATALOG / "asr_assisted_hour_accounting_preview_20260614.json"
DEFAULT_ASR_FAIL_PRIORITY_AUDIT = CATALOG / "asr_fail_priority_audit_review_20260614.json"
DEFAULT_REVIEW_SEQUENCE = CATALOG / "single_human_review_sequence_20260614.json"
DEFAULT_STAGED_EXPORT_PROCESS = CATALOG / "single_human_staged_review_export_process_20260614.json"
DEFAULT_STAGED_ROUNDTRIP = CATALOG / "single_human_staged_review_roundtrip_20260614.json"
DEFAULT_POST_EXPORT_ACCOUNTING = CATALOG / "single_human_post_export_accounting_preview_20260614.json"
DEFAULT_STOP_GO_REVIEW = CATALOG / "single_human_stop_go_review_20260614.json"
DEFAULT_STOP_GO_OPERATOR_RUNBOOK = CATALOG / "single_human_stop_go_operator_runbook_20260614.json"
DEFAULT_CAPTION_POLICY_DECISION_PACKET = CATALOG / "caption_stability_policy_decision_packet_20260614.json"
DEFAULT_CAPTION_POLICY_REDUCED_REVIEW = CATALOG / "caption_policy_reduced_stop_go_review_20260614.json"
DEFAULT_CAPTION_POLICY_REDUCED_EXPORT_COMBINE = CATALOG / "caption_policy_reduced_export_combine_20260614.json"
DEFAULT_CAPTION_POLICY_REDUCED_ROUNDTRIP = CATALOG / "caption_policy_reduced_roundtrip_20260614.json"
DEFAULT_CAPTION_POLICY_DECISION_TEMPLATE = CATALOG / "caption_stability_policy_decision_record_TEMPLATE_20260614.json"
DEFAULT_EXPORT_PROCESS = CATALOG / "asr_assisted_exception_export_process_20260614.json"
DEFAULT_ROUNDTRIP = CATALOG / "asr_assisted_exception_roundtrip_20260614.json"
DEFAULT_SCORE_MERGE = CATALOG / "tts_low_risk_backfill_machine_audio_score_merge_20260614.json"
DEFAULT_OUT_HTML = CATALOG / "asr_assisted_single_human_dashboard_20260614.html"
DEFAULT_OUT_JSON = CATALOG / "asr_assisted_single_human_dashboard_20260614.json"
DEFAULT_OUT_MD = CATALOG / "asr_assisted_single_human_dashboard_20260614.md"
LABEL_FIELDS = [
    "label_audio_clean",
    "label_text_match",
    "label_single_speaker",
    "label_speaker_suitable_tts",
]


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def human_fields(row: dict[str, str]) -> list[str]:
    return [field for field in str(row.get("human_required_fields") or "").split(",") if field]


def esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def href(path: str | Path) -> str:
    p = Path(path)
    if not p.is_absolute():
        p = ROOT.parent / p
    return p.resolve().as_uri()


def line_table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def hours(seconds: float) -> float:
    return round(seconds / 3600.0, 2)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--exception-review", type=Path, default=DEFAULT_EXCEPTION_REVIEW)
    parser.add_argument("--asr-prefill", type=Path, default=DEFAULT_ASR_PREFILL)
    parser.add_argument("--audio-evidence", type=Path, default=DEFAULT_AUDIO_EVIDENCE)
    parser.add_argument("--background-noise-coverage", type=Path, default=DEFAULT_BACKGROUND_NOISE_COVERAGE)
    parser.add_argument("--stronger-noise-automation-decision", type=Path, default=DEFAULT_STRONGER_NOISE_AUTOMATION_DECISION)
    parser.add_argument("--stop-go-stronger-noise-probe", type=Path, default=DEFAULT_STOP_GO_STRONGER_NOISE_PROBE)
    parser.add_argument("--enhanced-candidate-review-packet", type=Path, default=DEFAULT_ENHANCED_CANDIDATE_REVIEW_PACKET)
    parser.add_argument("--enhanced-audio-review-index", type=Path, default=DEFAULT_ENHANCED_AUDIO_REVIEW_INDEX)
    parser.add_argument("--machine-acceptance-frontier", type=Path, default=DEFAULT_MACHINE_ACCEPTANCE_FRONTIER)
    parser.add_argument("--machine-acceptance-policy-packet", type=Path, default=DEFAULT_MACHINE_ACCEPTANCE_POLICY_PACKET)
    parser.add_argument("--current-snapshot", type=Path, default=DEFAULT_CURRENT_SNAPSHOT)
    parser.add_argument("--source-ledger", type=Path, default=DEFAULT_SOURCE_LEDGER)
    parser.add_argument("--candidate-gate-matrix", type=Path, default=DEFAULT_CANDIDATE_GATE_MATRIX)
    parser.add_argument("--hour-accounting", type=Path, default=DEFAULT_HOUR_ACCOUNTING)
    parser.add_argument("--asr-fail-priority-audit", type=Path, default=DEFAULT_ASR_FAIL_PRIORITY_AUDIT)
    parser.add_argument("--review-sequence", type=Path, default=DEFAULT_REVIEW_SEQUENCE)
    parser.add_argument("--staged-export-process", type=Path, default=DEFAULT_STAGED_EXPORT_PROCESS)
    parser.add_argument("--staged-roundtrip", type=Path, default=DEFAULT_STAGED_ROUNDTRIP)
    parser.add_argument("--post-export-accounting", type=Path, default=DEFAULT_POST_EXPORT_ACCOUNTING)
    parser.add_argument("--stop-go-review", type=Path, default=DEFAULT_STOP_GO_REVIEW)
    parser.add_argument("--stop-go-operator-runbook", type=Path, default=DEFAULT_STOP_GO_OPERATOR_RUNBOOK)
    parser.add_argument("--caption-policy-decision-packet", type=Path, default=DEFAULT_CAPTION_POLICY_DECISION_PACKET)
    parser.add_argument("--caption-policy-reduced-review", type=Path, default=DEFAULT_CAPTION_POLICY_REDUCED_REVIEW)
    parser.add_argument("--caption-policy-reduced-export-combine", type=Path, default=DEFAULT_CAPTION_POLICY_REDUCED_EXPORT_COMBINE)
    parser.add_argument("--caption-policy-reduced-roundtrip", type=Path, default=DEFAULT_CAPTION_POLICY_REDUCED_ROUNDTRIP)
    parser.add_argument("--caption-policy-decision-template", type=Path, default=DEFAULT_CAPTION_POLICY_DECISION_TEMPLATE)
    parser.add_argument("--export-process", type=Path, default=DEFAULT_EXPORT_PROCESS)
    parser.add_argument("--roundtrip", type=Path, default=DEFAULT_ROUNDTRIP)
    parser.add_argument("--score-merge", type=Path, default=DEFAULT_SCORE_MERGE)
    parser.add_argument("--out-html", type=Path, default=DEFAULT_OUT_HTML)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    review = read_json(args.exception_review)
    prefill = read_json(args.asr_prefill)
    audio = read_json(args.audio_evidence)
    background_noise = read_json(args.background_noise_coverage)
    stronger_noise = read_json(args.stronger_noise_automation_decision)
    stronger_noise_probe = read_json(args.stop_go_stronger_noise_probe)
    enhanced_candidate_review_packet = read_json(args.enhanced_candidate_review_packet)
    enhanced_audio_review_index = read_json(args.enhanced_audio_review_index)
    machine_acceptance_frontier = read_json(args.machine_acceptance_frontier)
    machine_acceptance_policy_packet = read_json(args.machine_acceptance_policy_packet)
    current_snapshot = read_json(args.current_snapshot)
    source_ledger = read_json(args.source_ledger)
    candidate_gate_matrix = read_json(args.candidate_gate_matrix)
    hour_accounting = read_json(args.hour_accounting)
    asr_fail_priority = read_json(args.asr_fail_priority_audit)
    review_sequence = read_json(args.review_sequence)
    staged_export_process = read_json(args.staged_export_process)
    staged_roundtrip = read_json(args.staged_roundtrip)
    post_export_accounting = read_json(args.post_export_accounting)
    stop_go_review = read_json(args.stop_go_review)
    stop_go_operator_runbook = read_json(args.stop_go_operator_runbook)
    caption_policy_decision = read_json(args.caption_policy_decision_packet)
    caption_policy_reduced_review = read_json(args.caption_policy_reduced_review)
    caption_policy_combine = read_json(args.caption_policy_reduced_export_combine)
    caption_policy_roundtrip = read_json(args.caption_policy_reduced_roundtrip)
    caption_policy_decision_template = read_json(args.caption_policy_decision_template)
    export_process = read_json(args.export_process)
    roundtrip = read_json(args.roundtrip)
    score_merge = read_json(args.score_merge)
    prefill_rows = read_tsv(Path(prefill["out_tsv"]))
    exception_rows = read_tsv(Path(review["exception_tsv"]))
    audit_rows = read_tsv(Path(review["audit_tsv"]))

    field_counts: Counter[str] = Counter()
    field_status_counts: dict[str, Counter[str]] = {field: Counter() for field in LABEL_FIELDS}
    pack_counts: dict[str, Counter[str]] = {}
    asr_bucket_counts: Counter[str] = Counter()
    for row in prefill_rows:
        for field in LABEL_FIELDS:
            value = str(row.get(field) or "").strip() or "blank_or_policy_unset"
            field_status_counts[field][value] += 1

    for row in exception_rows:
        pack = row["pack"]
        pack_counts.setdefault(pack, Counter())
        pack_counts[pack]["rows"] += 1
        pack_counts[pack]["fields"] += int(row.get("human_required_field_count") or 0)
        if row.get("asr_bucket"):
            asr_bucket_counts[row["asr_bucket"]] += 1
        for field in human_fields(row):
            field_counts[field] += 1
            pack_counts[pack][field] += 1

    field_seconds = {
        "fast": review["human_required_fields"] * 30,
        "normal": review["human_required_fields"] * 45,
        "slow": review["human_required_fields"] * 60,
    }
    row_seconds = {
        "fast": review["human_exception_rows"] * 60,
        "normal": review["human_exception_rows"] * 90,
        "slow": review["human_exception_rows"] * 120,
    }
    audit_seconds = {
        "normal": review["audit_sample_rows"] * 45,
    }
    total_normal_hours = hours(row_seconds["normal"] + audit_seconds["normal"])
    total_possible_field_decisions = len(prefill_rows) * len(LABEL_FIELDS)
    machine_prefilled_field_decisions = sum(
        counts.get("pass", 0) for counts in field_status_counts.values()
    )
    human_open_field_decisions = review["human_required_fields"]
    policy_unset_field_decisions = total_possible_field_decisions - machine_prefilled_field_decisions - human_open_field_decisions
    automation_reduction_pct = round((machine_prefilled_field_decisions / total_possible_field_decisions) * 100.0, 3)

    pack_rows = [
        {
            "pack": pack,
            "rows": counts["rows"],
            "fields": counts["fields"],
            "audio_clean": counts["label_audio_clean"],
            "text_match": counts["label_text_match"],
            "single_speaker": counts["label_single_speaker"],
            "speaker_suitable_tts": counts["label_speaker_suitable_tts"],
        }
        for pack, counts in sorted(pack_counts.items())
    ]
    status = "ready"
    if review["status"] != "ready" or roundtrip["status"] != "ok":
        status = "needs_attention"
    candidate_gate_rows = [
        {
            "rank": row.get("rank", ""),
            "item": row.get("item", ""),
            "hours": row.get("hours", 0.0),
            "status": row.get("status", ""),
            "counted_now_hours": row.get("counted_now_hours", 0.0),
            "can_close_post_silver_gap": row.get("can_close_post_silver_gap", ""),
            "blocking_gates": ",".join(row.get("blocking_gates") or []),
            "next_action": row.get("next_action", ""),
        }
        for row in candidate_gate_matrix.get("rows", [])
        if row.get("rank", 99) in {0, 1, 2, 3, 4}
    ]
    source_ledger_rows = [
        {
            "source_class": row.get("source_class", ""),
            "source_id": row.get("source_id", ""),
            "status": row.get("status", ""),
            "candidate_hours": row.get("candidate_hours", 0.0),
            "machine_clean_hours": row.get("machine_clean_hours", 0.0),
            "counted_clean_hours": row.get("counted_clean_hours", 0.0),
            "open_gates": ",".join(row.get("blocking_gates") or []),
            "next_action": row.get("next_action", ""),
        }
        for row in source_ledger.get("rows", [])
    ]

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": status,
        "dashboard_html": str(args.out_html),
        "target_hours": current_snapshot["target_hours"],
        "accepted_clean_hours_now": current_snapshot["accepted_clean_hours_now"],
        "accepted_gap_now_hours": current_snapshot["accepted_gap_now_hours"],
        "final_tts_base_ready_hours": current_snapshot["final_tts_base_ready_hours"],
        "staged_audio_unique_tts_silver_hours": current_snapshot["staged_audio_unique_tts_silver_hours"],
        "staged_audio_unique_tts_silver_rows": current_snapshot["staged_audio_unique_tts_silver_rows"],
        "projected_hours_after_accepting_audio_unique_silver": current_snapshot["projected_hours_after_accepting_audio_unique_silver"],
        "gap_after_accepting_audio_unique_silver_hours": current_snapshot["gap_after_accepting_audio_unique_silver_hours"],
        "guarded_candidate_hours": current_snapshot["guarded_candidate_hours"],
        "source_ledger_status": source_ledger["status"],
        "source_ledger_row_count": source_ledger["row_count"],
        "source_ledger_tsv": source_ledger["out_tsv"],
        "source_ledger_md": source_ledger["out_md"],
        "source_ledger_hf_lead_fresh_hours_not_counted": source_ledger["hf_lead_fresh_hours_not_counted"],
        "source_ledger_hf_machine_clean_cross_source_selected_hours": source_ledger[
            "hf_machine_clean_cross_source_selected_hours"
        ],
        "source_ledger_private_hf_additive_hours_now": source_ledger["private_hf_additive_hours_now"],
        "source_ledger_cached_hf_dataset_count": source_ledger["cached_hf_dataset_count"],
        "source_ledger_rows": source_ledger_rows,
        "candidate_gate_rows": candidate_gate_rows,
        "exception_rows": review["human_exception_rows"],
        "human_required_fields": review["human_required_fields"],
        "machine_all_pass_rows": review["machine_all_pass_rows"],
        "audit_sample_rows": review["audit_sample_rows"],
        "total_possible_field_decisions": total_possible_field_decisions,
        "machine_prefilled_field_decisions": machine_prefilled_field_decisions,
        "machine_prefilled_field_decision_pct": automation_reduction_pct,
        "policy_unset_field_decisions": policy_unset_field_decisions,
        "field_status_counts": {field: dict(counts) for field, counts in field_status_counts.items()},
        "field_counts": dict(field_counts),
        "pack_rows": pack_rows,
        "asr_bucket_counts_in_exception_queue": dict(asr_bucket_counts),
        "audio_clean_machine_pass_rows": audio["machine_audio_clean_pass_rows"],
        "audio_clean_exception_rows": audio["human_audio_clean_exception_rows"],
        "represented_candidate_hours": hour_accounting["represented_candidate_hours"],
        "all_keep_total_hours": hour_accounting["preview_total_if_all_keep"],
        "asr_fail_rejected_total_hours": hour_accounting["preview_total_if_asr_fail_rejected"],
        "machine_audio_clean_pass_represented_hours": background_noise["machine_audio_clean_pass_represented_hours"],
        "human_audio_clean_exception_represented_hours": background_noise["human_audio_clean_exception_represented_hours"],
        "audio_metric_gap_represented_hours": background_noise["metric_gap_represented_hours"],
        "audio_threshold_exception_represented_hours": background_noise["threshold_exception_represented_hours"],
        "audio_automation_tools": background_noise.get("automation_tools", []),
        "hf_fastconformer_provenance": background_noise.get("hf_fastconformer_provenance", {}),
        "stronger_noise_status": stronger_noise["status"],
        "stronger_noise_next_rows": stronger_noise["recommended_next_run"]["rows"],
        "stronger_noise_next_hours": stronger_noise["recommended_next_run"]["represented_hours"],
        "stronger_noise_counted_clean_hours": stronger_noise["counted_clean_hours"],
        "stronger_noise_artifact": str(args.stronger_noise_automation_decision),
        "stronger_noise_probe_status": stronger_noise_probe["status"],
        "stronger_noise_probe_rows": stronger_noise_probe["rows"],
        "stronger_noise_probe_hours": stronger_noise_probe["represented_hours"],
        "stronger_noise_probe_promising_rows": stronger_noise_probe["promising_rows"],
        "stronger_noise_probe_promising_hours": stronger_noise_probe["promising_hours"],
        "stronger_noise_probe_raw_preferred_rows": stronger_noise_probe["raw_preferred_rows"],
        "stronger_noise_probe_raw_preferred_hours": stronger_noise_probe["raw_preferred_hours"],
        "stronger_noise_probe_artifact": str(args.stop_go_stronger_noise_probe),
        "enhanced_candidate_review_status": enhanced_candidate_review_packet["status"],
        "enhanced_candidate_review_rows": enhanced_candidate_review_packet["rows"],
        "enhanced_candidate_review_hours": enhanced_candidate_review_packet["represented_hours"],
        "enhanced_candidate_review_ready_rows": enhanced_candidate_review_packet["review_ready_rows"],
        "enhanced_candidate_review_ready_hours": enhanced_candidate_review_packet["review_ready_hours"],
        "enhanced_candidate_review_still_fail_rows": enhanced_candidate_review_packet["enhanced_still_text_fail_rows"],
        "enhanced_candidate_review_still_fail_hours": enhanced_candidate_review_packet["enhanced_still_text_fail_hours"],
        "enhanced_candidate_review_missing_audio": enhanced_candidate_review_packet["missing_audio_files"],
        "enhanced_candidate_review_counted_clean_hours": enhanced_candidate_review_packet["counted_clean_hours"],
        "enhanced_candidate_review_html": enhanced_candidate_review_packet["review_html"],
        "enhanced_candidate_review_sheet": enhanced_candidate_review_packet["review_sheet"],
        "enhanced_audio_review_index_status": enhanced_audio_review_index["status"],
        "enhanced_audio_review_index_lanes": enhanced_audio_review_index["lanes"],
        "enhanced_audio_review_index_rows": enhanced_audio_review_index["total_primary_review_rows"],
        "enhanced_audio_review_index_hours": enhanced_audio_review_index["total_primary_review_hours"],
        "enhanced_audio_review_index_candidate_rows": enhanced_audio_review_index["total_candidate_rows"],
        "enhanced_audio_review_index_candidate_hours": enhanced_audio_review_index["total_candidate_hours"],
        "enhanced_audio_review_index_missing_audio": enhanced_audio_review_index["missing_audio_files"],
        "enhanced_audio_review_index_counted_clean_hours": enhanced_audio_review_index["counted_clean_hours"],
        "enhanced_audio_review_index_md": enhanced_audio_review_index["out_md"],
        "enhanced_audio_review_index_rows_by_lane": enhanced_audio_review_index["rows"],
        "machine_acceptance_frontier_status": machine_acceptance_frontier["status"],
        "machine_acceptance_frontier_rows": machine_acceptance_frontier["rows"],
        "machine_acceptance_frontier_candidate_hours": machine_acceptance_frontier["candidate_hours"],
        "machine_proposed_keep_rows": machine_acceptance_frontier["machine_proposed_keep_rows"],
        "machine_proposed_keep_represented_hours": machine_acceptance_frontier[
            "machine_proposed_keep_represented_hours"
        ],
        "machine_frontier_human_exception_rows": machine_acceptance_frontier["human_exception_rows"],
        "machine_frontier_human_exception_represented_hours": machine_acceptance_frontier[
            "human_exception_represented_hours"
        ],
        "machine_frontier_exception_keep_needed_hours": machine_acceptance_frontier[
            "exception_keep_needed_after_machine_proposed_hours"
        ],
        "machine_frontier_success_stop_index": machine_acceptance_frontier[
            "success_stop_index_if_all_reviewed_keep"
        ],
        "machine_frontier_success_stop_fields": machine_acceptance_frontier[
            "queue_review_fields_through_success_stop"
        ],
        "machine_frontier_counted_final_tts_base_hours": machine_acceptance_frontier[
            "counted_final_tts_base_hours"
        ],
        "machine_acceptance_frontier_md": machine_acceptance_frontier["out_md"],
        "machine_acceptance_frontier_tsv": machine_acceptance_frontier["out_tsv"],
        "machine_acceptance_policy_status": machine_acceptance_policy_packet["status"],
        "machine_acceptance_policy_decision_closed": machine_acceptance_policy_packet["policy_decision_closed"],
        "machine_acceptance_policy_audit_rows": machine_acceptance_policy_packet["audit_sample_rows"],
        "machine_acceptance_policy_audit_hours": machine_acceptance_policy_packet["audit_sample_hours"],
        "machine_acceptance_policy_audit_missing_audio": machine_acceptance_policy_packet["audit_missing_audio_files"],
        "machine_acceptance_policy_counted_final_tts_base_hours": machine_acceptance_policy_packet[
            "counted_final_tts_base_hours"
        ],
        "machine_acceptance_policy_md": str(args.machine_acceptance_policy_packet.with_suffix(".md")),
        "machine_acceptance_policy_template_md": machine_acceptance_policy_packet["decision_record_template"],
        "asr_fail_priority_rows": asr_fail_priority["review_rows"],
        "asr_fail_priority_represented_hours": asr_fail_priority["represented_hours"],
        "asr_fail_priority_margin_hours": asr_fail_priority["represented_hours_margin"],
        "review_sequence_status": review_sequence["status"],
        "review_sequence_total_rows": review_sequence["total_rows"],
        "review_sequence_total_fields": review_sequence["total_field_decisions"],
        "staged_review_html": review_sequence["review_html"],
        "staged_review_tsv": review_sequence["review_tsv"],
        "staged_review_missing_audio": review_sequence["review_missing_audio_files"],
        "staged_review_expected_export": review_sequence["expected_review_export"],
        "staged_export_status": staged_export_process["status"],
        "staged_export_missing_rows": staged_export_process["missing_exception_rows"],
        "staged_export_missing_fields": staged_export_process["missing_human_fields"],
        "staged_roundtrip_status": staged_roundtrip["status"],
        "staged_roundtrip_synthetic_rows": staged_roundtrip["synthetic_rows"],
        "staged_roundtrip_synthetic_fields": staged_roundtrip["synthetic_filled_fields"],
        "staged_roundtrip_process_status": staged_roundtrip["process_status"],
        "staged_roundtrip_missing_preview_files": len(staged_roundtrip["missing_preview_files"]),
        "post_export_accounting_status": post_export_accounting["status"],
        "post_export_accounting_export_exists": post_export_accounting["exception_export_exists"],
        "post_export_keep_represented_hours": post_export_accounting["keep_represented_hours"],
        "post_export_reject_represented_hours": post_export_accounting["reject_represented_hours"],
        "post_export_undecided_represented_hours": post_export_accounting["undecided_represented_hours"],
        "post_export_preview_total_if_keep_only": post_export_accounting["preview_total_if_keep_only"],
        "post_export_surplus_if_keep_only": post_export_accounting["surplus_if_keep_only"],
        "post_export_reaches_target_if_keep_only": post_export_accounting["reaches_target_if_keep_only"],
        "stop_go_review_status": stop_go_review["status"],
        "stop_go_review_rows": stop_go_review["review_rows"],
        "stop_go_open_field_decisions": stop_go_review["open_field_decisions"],
        "stop_go_review_html": stop_go_review["review_html"],
        "stop_go_review_tsv": stop_go_review["review_tsv"],
        "stop_go_expected_export": stop_go_review["expected_review_export"],
        "stop_go_missing_audio": stop_go_review["ui_missing_audio_files"],
        "stop_go_success_stop_index": stop_go_review["success_stop_index_if_all_reviewed_keep"],
        "stop_go_success_stop_fields": stop_go_review["queue_review_fields_through_success_stop"],
        "stop_go_fallback_trigger_index": stop_go_review["fallback_trigger_index_if_all_reviewed_reject"],
        "stop_go_fallback_trigger_cumulative_reject_hours": stop_go_review["fallback_trigger_cumulative_reject_hours"],
        "operator_runbook_status": stop_go_operator_runbook["status"],
        "operator_runbook_md": str(args.stop_go_operator_runbook.with_suffix(".md")),
        "caption_policy_status": caption_policy_decision["status"],
        "caption_policy_name": caption_policy_decision["policy_name"],
        "caption_policy_decision_closed": caption_policy_decision["policy_decision_closed"],
        "caption_policy_counted_clean_hours": caption_policy_decision["counted_clean_hours"],
        "caption_policy_recommended_current_action": caption_policy_decision["recommended_current_action"],
        "caption_policy_decision_template_md": caption_policy_decision["decision_record_template"],
        "caption_policy_conservative_review_rows": caption_policy_decision["conservative_review_rows"],
        "caption_policy_conservative_open_fields": caption_policy_decision["conservative_open_fields"],
        "caption_policy_waivable_text_match_rows": caption_policy_decision["text_only_rows_waivable_if_policy_accepted"],
        "caption_policy_waivable_text_match_hours": caption_policy_decision["text_only_represented_hours_waivable_if_policy_accepted"],
        "caption_policy_reduced_review_rows": caption_policy_reduced_review["reduced_review_rows"],
        "caption_policy_remaining_field_decisions": caption_policy_reduced_review["remaining_field_decisions"],
        "caption_policy_remaining_represented_hours": caption_policy_reduced_review["remaining_represented_hours"],
        "caption_policy_keep_needed_hours": caption_policy_reduced_review["keep_needed_after_caption_policy_hours"],
        "caption_policy_success_stop_remaining_index": caption_policy_reduced_review["success_stop_remaining_index_if_all_reviewed_keep"],
        "caption_policy_success_stop_original_rank": caption_policy_reduced_review["success_stop_original_queue_rank_if_all_reviewed_keep"],
        "caption_policy_success_stop_remaining_fields": caption_policy_reduced_review["success_stop_remaining_field_decisions"],
        "caption_policy_reduced_review_status": caption_policy_reduced_review["status"],
        "caption_policy_reduced_ui_status": caption_policy_reduced_review["ui_status"],
        "caption_policy_reduced_missing_audio": caption_policy_reduced_review["ui_missing_audio_files"],
        "caption_policy_reduced_review_html": caption_policy_reduced_review["review_html"],
        "caption_policy_reduced_review_tsv": caption_policy_reduced_review["review_tsv"],
        "caption_policy_expected_reduced_export": caption_policy_reduced_review["expected_reduced_export"],
        "caption_policy_seed_tsv": caption_policy_reduced_review["waived_seed_tsv"],
        "caption_policy_combined_export_target": caption_policy_reduced_review["combined_exception_export_target"],
        "caption_policy_combine_status": caption_policy_combine["status"],
        "caption_policy_reduced_export_exists": caption_policy_combine["reduced_export_exists"],
        "caption_policy_reduced_export_rows": caption_policy_combine["reduced_export_rows"],
        "caption_policy_seed_rows": caption_policy_combine["seed_rows"],
        "caption_policy_combined_rows": caption_policy_combine["combined_rows"],
        "caption_policy_expected_combined_rows": caption_policy_combine["expected_combined_rows"],
        "caption_policy_roundtrip_status": caption_policy_roundtrip["status"],
        "caption_policy_roundtrip_synthetic_reduced_rows": caption_policy_roundtrip["synthetic_reduced_rows"],
        "caption_policy_roundtrip_synthetic_fields": caption_policy_roundtrip["synthetic_filled_fields"],
        "caption_policy_roundtrip_combined_rows": caption_policy_roundtrip["combine_combined_rows"],
        "caption_policy_roundtrip_process_status": caption_policy_roundtrip["process_status"],
        "caption_policy_roundtrip_process_missing_fields": caption_policy_roundtrip["process_missing_human_fields"],
        "caption_policy_decision_record_template_status": caption_policy_decision_template["status"],
        "stage_1_rows": review_sequence["stage_1"]["rows"],
        "stage_1_fields": review_sequence["stage_1"]["field_decisions"],
        "stage_1_represented_hours": review_sequence["stage_1"]["represented_hours"],
        "stage_2_rows": review_sequence["stage_2"]["rows"],
        "stage_2_fields": review_sequence["stage_2"]["field_decisions"],
        "stage_2_represented_hours": review_sequence["stage_2"]["represented_hours"],
        "priority_subset_no_duplicates": review_sequence["priority_rows_are_subset_of_exception_queue"]
        and review_sequence["duplicate_exception_keys"] == 0,
        "score_merge_rows": score_merge["rows"],
        "score_merge_audio_clean_pass_rows": score_merge["audio_clean_pass_rows_under_prefill_threshold"],
        "export_status": export_process["status"],
        "roundtrip_status": roundtrip["status"],
        "roundtrip_synthetic_rows": roundtrip["synthetic_rows"],
        "roundtrip_synthetic_fields": roundtrip["synthetic_filled_fields"],
        "time_estimates_hours": {
            "field_fast_30s": hours(field_seconds["fast"]),
            "field_normal_45s": hours(field_seconds["normal"]),
            "field_slow_60s": hours(field_seconds["slow"]),
            "row_fast_60s": hours(row_seconds["fast"]),
            "row_normal_90s": hours(row_seconds["normal"]),
            "row_slow_120s": hours(row_seconds["slow"]),
            "audit_sample_45s": hours(audit_seconds["normal"]),
            "normal_row_plus_audit": total_normal_hours,
        },
        "links": {
            "exception_html": review["exception_html"],
            "exception_tsv": review["exception_tsv"],
            "audit_html": review["audit_html"],
            "audit_tsv": review["audit_tsv"],
            "complete_tsv": review["complete_tsv"],
            "expected_exception_export": str(Path(review["exception_html"]).parent / review["exception_export_filename"]),
            "asr_fail_priority_html": asr_fail_priority["review_html"],
            "asr_fail_priority_tsv": asr_fail_priority["review_tsv"],
            "review_sequence_tsv": review_sequence["out_tsv"],
            "staged_review_html": review_sequence["review_html"],
            "staged_review_tsv": review_sequence["review_tsv"],
            "staged_review_expected_export": review_sequence["expected_review_export"],
            "stop_go_review_html": stop_go_review["review_html"],
            "stop_go_review_tsv": stop_go_review["review_tsv"],
            "stop_go_expected_export": stop_go_review["expected_review_export"],
            "operator_runbook_md": str(args.stop_go_operator_runbook.with_suffix(".md")),
            "caption_policy_reduced_review_html": caption_policy_reduced_review["review_html"],
            "caption_policy_reduced_review_tsv": caption_policy_reduced_review["review_tsv"],
            "caption_policy_expected_reduced_export": caption_policy_reduced_review["expected_reduced_export"],
            "caption_policy_seed_tsv": caption_policy_reduced_review["waived_seed_tsv"],
            "caption_policy_combined_export_target": caption_policy_reduced_review["combined_exception_export_target"],
            "caption_policy_decision_template_md": caption_policy_decision["decision_record_template"],
            "enhanced_candidate_review_html": enhanced_candidate_review_packet["review_html"],
            "enhanced_candidate_review_sheet": enhanced_candidate_review_packet["review_sheet"],
            "enhanced_audio_review_index_md": enhanced_audio_review_index["out_md"],
            "machine_acceptance_frontier_md": machine_acceptance_frontier["out_md"],
            "machine_acceptance_frontier_tsv": machine_acceptance_frontier["out_tsv"],
            "machine_acceptance_policy_md": str(args.machine_acceptance_policy_packet.with_suffix(".md")),
            "machine_acceptance_policy_template_md": machine_acceptance_policy_packet["decision_record_template"],
            "source_ledger_md": source_ledger["out_md"],
            "source_ledger_tsv": source_ledger["out_tsv"],
        },
        "policy": "Single-human workflow: label only ASR-assisted exception rows, optionally audit the all-pass sample, then process the export. This is still proposal-only until final acceptance policy is applied.",
        "source_artifacts": {
            "exception_review": str(args.exception_review),
            "asr_prefill": str(args.asr_prefill),
            "audio_evidence": str(args.audio_evidence),
            "background_noise_coverage": str(args.background_noise_coverage),
            "stronger_noise_automation_decision": str(args.stronger_noise_automation_decision),
            "stop_go_stronger_noise_probe": str(args.stop_go_stronger_noise_probe),
            "enhanced_candidate_review_packet": str(args.enhanced_candidate_review_packet),
            "enhanced_audio_review_index": str(args.enhanced_audio_review_index),
            "machine_acceptance_frontier": str(args.machine_acceptance_frontier),
            "machine_acceptance_policy_packet": str(args.machine_acceptance_policy_packet),
            "hour_accounting": str(args.hour_accounting),
            "asr_fail_priority_audit": str(args.asr_fail_priority_audit),
            "review_sequence": str(args.review_sequence),
            "staged_export_process": str(args.staged_export_process),
            "staged_roundtrip": str(args.staged_roundtrip),
            "post_export_accounting": str(args.post_export_accounting),
            "stop_go_review": str(args.stop_go_review),
            "stop_go_operator_runbook": str(args.stop_go_operator_runbook),
            "caption_policy_decision_packet": str(args.caption_policy_decision_packet),
            "caption_policy_reduced_review": str(args.caption_policy_reduced_review),
            "caption_policy_reduced_export_combine": str(args.caption_policy_reduced_export_combine),
            "caption_policy_reduced_roundtrip": str(args.caption_policy_reduced_roundtrip),
            "caption_policy_decision_template": str(args.caption_policy_decision_template),
            "export_process": str(args.export_process),
            "roundtrip": str(args.roundtrip),
            "score_merge": str(args.score_merge),
            "current_snapshot": str(args.current_snapshot),
            "source_ledger": str(args.source_ledger),
            "candidate_gate_matrix": str(args.candidate_gate_matrix),
        },
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    pack_html = "\n".join(
        "<tr>"
        f"<td>{esc(row['pack'])}</td>"
        f"<td>{row['rows']}</td>"
        f"<td>{row['fields']}</td>"
        f"<td>{row['audio_clean']}</td>"
        f"<td>{row['text_match']}</td>"
        f"<td>{row['speaker_suitable_tts']}</td>"
        "</tr>"
        for row in pack_rows
    )
    field_html = "\n".join(
        f"<tr><td>{esc(field)}</td><td>{count}</td></tr>"
        for field, count in sorted(field_counts.items())
    )
    field_status_html = "\n".join(
        "<tr>"
        f"<td>{esc(field)}</td>"
        f"<td>{counts.get('pass', 0)}</td>"
        f"<td>{counts.get('review', 0)}</td>"
        f"<td>{counts.get('blank_or_policy_unset', 0)}</td>"
        "</tr>"
        for field, counts in sorted(field_status_counts.items())
    )
    asr_html = "\n".join(
        f"<tr><td>{esc(bucket)}</td><td>{count}</td></tr>"
        for bucket, count in sorted(asr_bucket_counts.items())
    )
    automation_tool_html = "\n".join(
        "<tr>"
        f"<td>{esc(tool.get('name', ''))}</td>"
        f"<td>{esc(tool.get('used_for', ''))}</td>"
        f"<td>{esc(tool.get('purpose', ''))}</td>"
        "</tr>"
        for tool in summary["audio_automation_tools"]
    )
    enhanced_audio_lane_html = "\n".join(
        "<tr>"
        f"<td>{esc(row.get('lane', ''))}</td>"
        f"<td>{esc(row.get('status', ''))}</td>"
        f"<td>{esc(row.get('primary_review_rows', ''))} / {esc(row.get('primary_review_hours', ''))}h</td>"
        f"<td>{esc(row.get('excluded_or_low_priority_rows', ''))} / {esc(row.get('excluded_or_low_priority_hours', ''))}h</td>"
        f"<td>{esc(row.get('counted_clean_hours', ''))}h</td>"
        f"<td>{esc(row.get('operator_use', ''))}</td>"
        "</tr>"
        for row in summary["enhanced_audio_review_index_rows_by_lane"]
    )
    candidate_gate_html = "\n".join(
        "<tr>"
        f"<td>{esc(row['rank'])}</td>"
        f"<td>{esc(row['item'])}</td>"
        f"<td>{esc(row['hours'])}</td>"
        f"<td>{esc(row['counted_now_hours'])}</td>"
        f"<td>{esc(row['status'])}</td>"
        f"<td>{esc(row['blocking_gates'])}</td>"
        f"<td>{esc(row['next_action'])}</td>"
        "</tr>"
        for row in summary["candidate_gate_rows"]
    )
    source_ledger_html = "\n".join(
        "<tr>"
        f"<td>{esc(row['source_class'])}</td>"
        f"<td>{esc(row['source_id'])}</td>"
        f"<td>{esc(row['status'])}</td>"
        f"<td>{esc(row['candidate_hours'])}</td>"
        f"<td>{esc(row['machine_clean_hours'])}</td>"
        f"<td>{esc(row['counted_clean_hours'])}</td>"
        f"<td>{esc(row['open_gates'])}</td>"
        "</tr>"
        for row in summary["source_ledger_rows"]
    )
    hf_fastconformer = summary["hf_fastconformer_provenance"]
    html_text = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>ASR-Assisted Single-Human TTS Triage</title>
  <style>
    :root {{ color-scheme: light; --bg:#f6f7f9; --panel:#fff; --line:#d4dbe3; --ink:#17212b; --muted:#64717d; --accent:#0f5f6e; }}
    * {{ box-sizing:border-box; }}
    body {{ margin:0; font:14px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; color:var(--ink); background:var(--bg); }}
    header {{ position:sticky; top:0; z-index:2; padding:14px 18px; background:#fff; border-bottom:1px solid var(--line); }}
    h1 {{ margin:0; font-size:20px; letter-spacing:0; }}
    main {{ max-width:1180px; margin:0 auto; padding:18px; display:grid; gap:18px; }}
    .metrics {{ display:grid; grid-template-columns:repeat(4,minmax(130px,1fr)); gap:10px; }}
    .metric {{ background:var(--panel); border:1px solid var(--line); border-radius:6px; padding:10px; }}
    .metric b {{ display:block; font-size:19px; }}
    .metric span {{ color:var(--muted); font-size:12px; }}
    .actions {{ display:flex; flex-wrap:wrap; gap:8px; }}
    a.button {{ display:inline-flex; align-items:center; min-height:34px; padding:7px 10px; border:1px solid var(--accent); border-radius:6px; color:#fff; background:var(--accent); text-decoration:none; }}
    a.secondary {{ color:var(--accent); background:#fff; }}
    table {{ width:100%; border-collapse:collapse; background:#fff; border:1px solid var(--line); }}
    th, td {{ border-bottom:1px solid var(--line); padding:8px 10px; text-align:left; vertical-align:top; }}
    th {{ background:#eef2f6; font-weight:650; }}
    h2 {{ margin:0 0 8px; font-size:17px; }}
    p {{ margin:0 0 8px; }}
    code {{ font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace; font-size:12px; }}
    @media (max-width:800px) {{ .metrics {{ grid-template-columns:repeat(2,minmax(0,1fr)); }} table {{ font-size:12px; }} }}
  </style>
</head>
<body>
<header>
  <h1>ASR-Assisted Single-Human TTS Triage</h1>
  <div>Generated {esc(summary['generated_at'])}</div>
</header>
<main>
  <section class="metrics">
    <div class="metric"><b>{summary['exception_rows']}</b><span>exception rows to label</span></div>
    <div class="metric"><b>{summary['human_required_fields']}</b><span>field decisions</span></div>
    <div class="metric"><b>{summary['machine_prefilled_field_decisions']}</b><span>machine-prefilled fields</span></div>
    <div class="metric"><b>{summary['machine_prefilled_field_decision_pct']}%</b><span>field grid machine-prefilled</span></div>
    <div class="metric"><b>{summary['represented_candidate_hours']}h</b><span>represented candidate route</span></div>
    <div class="metric"><b>{summary['all_keep_total_hours']}h</b><span>all-keep total preview</span></div>
    <div class="metric"><b>{summary['machine_all_pass_rows']}</b><span>machine all-pass rows</span></div>
    <div class="metric"><b>{total_normal_hours}h</b><span>90s/row + audit estimate</span></div>
    <div class="metric"><b>{summary['audio_clean_machine_pass_rows']}</b><span>machine audio-clean pass</span></div>
    <div class="metric"><b>{summary['audio_clean_exception_rows']}</b><span>audio-clean exceptions</span></div>
    <div class="metric"><b>{summary['machine_audio_clean_pass_represented_hours']}h</b><span>machine audio-clean exposure</span></div>
    <div class="metric"><b>{summary['human_audio_clean_exception_represented_hours']}h</b><span>audio-clean exception exposure</span></div>
    <div class="metric"><b>{summary['stronger_noise_next_rows']}</b><span>stronger-noise target rows</span></div>
    <div class="metric"><b>{summary['stronger_noise_next_hours']}h</b><span>stronger-noise target exposure</span></div>
    <div class="metric"><b>{summary['stronger_noise_probe_promising_rows']}</b><span>enhancement-follow-up rows</span></div>
    <div class="metric"><b>{summary['stronger_noise_probe_promising_hours']}h</b><span>enhancement-follow-up exposure</span></div>
    <div class="metric"><b>{summary['enhanced_candidate_review_rows']}</b><span>enhanced-ASR-better rows</span></div>
    <div class="metric"><b>{summary['enhanced_candidate_review_hours']}h</b><span>enhanced candidate exposure</span></div>
    <div class="metric"><b>{summary['enhanced_audio_review_index_rows']}</b><span>combined enhanced review rows</span></div>
    <div class="metric"><b>{summary['enhanced_audio_review_index_hours']}h</b><span>combined enhanced review exposure</span></div>
    <div class="metric"><b>{summary['asr_fail_priority_rows']}</b><span>ASR-fail priority rows</span></div>
    <div class="metric"><b>{summary['asr_fail_priority_represented_hours']}h</b><span>ASR-fail salvage exposure</span></div>
    <div class="metric"><b>{summary['stage_2_rows']}</b><span>stage 2 remaining rows</span></div>
    <div class="metric"><b>{summary['stage_2_fields']}</b><span>stage 2 remaining fields</span></div>
    <div class="metric"><b>{summary['staged_roundtrip_status']}</b><span>staged export roundtrip</span></div>
    <div class="metric"><b>{summary['staged_export_status']}</b><span>staged export status</span></div>
    <div class="metric"><b>{summary['post_export_accounting_status']}</b><span>post-export accounting</span></div>
    <div class="metric"><b>{summary['post_export_preview_total_if_keep_only']}h</b><span>post-export keep-only total</span></div>
  </section>
  <section class="actions">
    <a class="button" href="{href(stop_go_review['review_html'])}">Open stop/go review</a>
    <a class="button" href="{href(review_sequence['review_html'])}">Open staged review</a>
    <a class="button secondary" href="{href(caption_policy_reduced_review['review_html'])}">Open caption-policy reduced review</a>
    <a class="button secondary" href="{href(caption_policy_decision['decision_record_template'])}">Caption policy decision template</a>
    <a class="button secondary" href="{href(args.stop_go_operator_runbook.with_suffix('.md'))}">Operator runbook</a>
    <a class="button secondary" href="{href(review['exception_html'])}">Open legacy exception review</a>
    <a class="button secondary" href="{href(asr_fail_priority['review_html'])}">Open ASR-fail priority</a>
    <a class="button secondary" href="{href(review['audit_html'])}">Open all-pass audit</a>
    <a class="button secondary" href="{href(stop_go_review['review_tsv'])}">Stop/go TSV</a>
    <a class="button secondary" href="{href(review['exception_tsv'])}">Exception TSV</a>
    <a class="button secondary" href="{href(asr_fail_priority['review_tsv'])}">ASR-fail TSV</a>
    <a class="button secondary" href="{href(review_sequence['review_tsv'])}">Staged TSV</a>
    <a class="button secondary" href="{href(review_sequence['out_tsv'])}">Sequence TSV</a>
    <a class="button secondary" href="{href(review['complete_tsv'])}">Complete TSV</a>
    <a class="button secondary" href="{href(summary['stronger_noise_artifact'])}">Stronger noise plan</a>
    <a class="button secondary" href="{href(summary['stronger_noise_probe_artifact'])}">Stronger noise probe</a>
    <a class="button secondary" href="{href(summary['enhanced_audio_review_index_md'])}">Enhanced audio index</a>
    <a class="button secondary" href="{href(summary['enhanced_candidate_review_html'])}">Enhanced candidate review</a>
    <a class="button secondary" href="{href(summary['machine_acceptance_frontier_md'])}">Machine frontier</a>
    <a class="button secondary" href="{href(summary['machine_acceptance_frontier_tsv'])}">Machine frontier TSV</a>
    <a class="button secondary" href="{href(summary['machine_acceptance_policy_md'])}">Machine policy packet</a>
    <a class="button secondary" href="{href(summary['machine_acceptance_policy_template_md'])}">Machine policy template</a>
    <a class="button secondary" href="{href(summary['source_ledger_md'])}">Source ledger</a>
    <a class="button secondary" href="{href(summary['source_ledger_tsv'])}">Source ledger TSV</a>
  </section>
  <section>
    <h2>Current Accounting And Candidate Pool</h2>
    <table>
      <tbody>
        <tr><th>Accepted clean hours now</th><td>{summary['accepted_clean_hours_now']}h of {summary['target_hours']}h; open gap {summary['accepted_gap_now_hours']}h</td></tr>
        <tr><th>Final TTS-base ready now</th><td>{summary['final_tts_base_ready_hours']}h</td></tr>
        <tr><th>Staged audio-unique TTS silver</th><td>{summary['staged_audio_unique_tts_silver_hours']}h / {summary['staged_audio_unique_tts_silver_rows']} rows; projected total if accepted {summary['projected_hours_after_accepting_audio_unique_silver']}h; post-silver gap {summary['gap_after_accepting_audio_unique_silver_hours']}h</td></tr>
        <tr><th>Guarded YouTube candidate</th><td>{summary['guarded_candidate_hours']}h, not launched and not counted</td></tr>
      </tbody>
    </table>
    <table><thead><tr><th>Rank</th><th>Candidate</th><th>Hours</th><th>Counted now</th><th>Status</th><th>Open gates</th><th>Next action</th></tr></thead><tbody>{candidate_gate_html}</tbody></table>
  </section>
  <section>
    <h2>Source Ledger</h2>
    <table>
      <tbody>
        <tr><th>Status</th><td>{summary['source_ledger_status']}; {summary['source_ledger_row_count']} source classes indexed</td></tr>
        <tr><th>Private HF additive</th><td>{summary['source_ledger_private_hf_additive_hours_now']}h</td></tr>
        <tr><th>HF leads fresh but uncounted</th><td>{summary['source_ledger_hf_lead_fresh_hours_not_counted']}h</td></tr>
        <tr><th>HF machine-clean routing candidate</th><td>{summary['source_ledger_hf_machine_clean_cross_source_selected_hours']}h</td></tr>
        <tr><th>Cached HF dataset hints</th><td>{summary['source_ledger_cached_hf_dataset_count']}</td></tr>
      </tbody>
    </table>
    <table><thead><tr><th>Class</th><th>Source</th><th>Status</th><th>Candidate h</th><th>Machine-clean h</th><th>Counted h</th><th>Open gates</th></tr></thead><tbody>{source_ledger_html}</tbody></table>
  </section>
  <section>
    <h2>Human Workload Reduction</h2>
    <table>
      <tbody>
        <tr><th>Total row-field grid</th><td>{summary['total_possible_field_decisions']} decisions over {len(prefill_rows)} rows and {len(LABEL_FIELDS)} label fields</td></tr>
        <tr><th>Machine-prefilled pass decisions</th><td>{summary['machine_prefilled_field_decisions']} ({summary['machine_prefilled_field_decision_pct']}%)</td></tr>
        <tr><th>Human-open decisions</th><td>{summary['human_required_fields']}</td></tr>
        <tr><th>Policy-unset / not auto-accepted decisions</th><td>{summary['policy_unset_field_decisions']}</td></tr>
      </tbody>
    </table>
    <table><thead><tr><th>Field</th><th>Pass</th><th>Review</th><th>Blank / policy unset</th></tr></thead><tbody>{field_status_html}</tbody></table>
  </section>
  <section>
    <h2>Primary Stop/Go Route</h2>
    <table>
      <tbody>
        <tr><th>Status</th><td>{summary['stop_go_review_status']} review, {summary['operator_runbook_status']} runbook</td></tr>
        <tr><th>Human work</th><td>{summary['stop_go_review_rows']} rows / {summary['stop_go_open_field_decisions']} fields / {summary['stop_go_missing_audio']} missing audio files</td></tr>
        <tr><th>Success checkpoint</th><td>row {summary['stop_go_success_stop_index']} after {summary['stop_go_success_stop_fields']} fields if reviewed rows keep</td></tr>
        <tr><th>Fallback trigger</th><td>row {summary['stop_go_fallback_trigger_index']} if reviewed rows reject, at {summary['stop_go_fallback_trigger_cumulative_reject_hours']}h rejected</td></tr>
        <tr><th>Expected export</th><td><code>{esc(summary['stop_go_expected_export'])}</code></td></tr>
      </tbody>
    </table>
  </section>
  <section>
    <h2>Caption-Policy Reduced Path</h2>
    <table>
      <tbody>
        <tr><th>Policy status</th><td>{summary['caption_policy_status']}; decision closed: {summary['caption_policy_decision_closed']}; counted clean hours: {summary['caption_policy_counted_clean_hours']}h</td></tr>
        <tr><th>Reason held</th><td>{esc(summary['caption_policy_recommended_current_action'])}</td></tr>
        <tr><th>Reduction if accepted</th><td>{summary['caption_policy_conservative_review_rows']} rows / {summary['caption_policy_conservative_open_fields']} fields becomes {summary['caption_policy_reduced_review_rows']} rows / {summary['caption_policy_remaining_field_decisions']} fields. Seeded text-match rows: {summary['caption_policy_seed_rows']} / {summary['caption_policy_waivable_text_match_hours']}h.</td></tr>
        <tr><th>Remaining route</th><td>{summary['caption_policy_remaining_represented_hours']}h represented, {summary['caption_policy_keep_needed_hours']}h keep needed, success at reduced row {summary['caption_policy_success_stop_remaining_index']} / original queue rank {summary['caption_policy_success_stop_original_rank']} / {summary['caption_policy_success_stop_remaining_fields']} fields.</td></tr>
        <tr><th>Reduced UI</th><td>{summary['caption_policy_reduced_review_status']} / {summary['caption_policy_reduced_ui_status']}, missing audio {summary['caption_policy_reduced_missing_audio']}</td></tr>
        <tr><th>Real export</th><td>{summary['caption_policy_combine_status']}; exists: {summary['caption_policy_reduced_export_exists']}; rows: {summary['caption_policy_reduced_export_rows']} / expected {summary['caption_policy_reduced_review_rows']}</td></tr>
        <tr><th>Synthetic roundtrip</th><td>{summary['caption_policy_roundtrip_status']}: {summary['caption_policy_roundtrip_synthetic_reduced_rows']} reduced rows / {summary['caption_policy_roundtrip_synthetic_fields']} fields, combined rows {summary['caption_policy_roundtrip_combined_rows']}, process {summary['caption_policy_roundtrip_process_status']}, missing fields {summary['caption_policy_roundtrip_process_missing_fields']}</td></tr>
        <tr><th>Expected reduced export</th><td><code>{esc(summary['caption_policy_expected_reduced_export'])}</code></td></tr>
        <tr><th>Combined export target</th><td><code>{esc(summary['caption_policy_combined_export_target'])}</code></td></tr>
      </tbody>
    </table>
  </section>
  <section>
    <h2>Review Order</h2>
    <table>
      <tbody>
        <tr><th>1</th><td>Complete the ASR-fail priority rows first: {summary['stage_1_rows']} rows / {summary['stage_1_fields']} fields / {summary['stage_1_represented_hours']}h represented exposure. These rows are already part of the main exception queue; do not label them twice.</td></tr>
        <tr><th>2</th><td>Then complete the remaining exception queue: {summary['stage_2_rows']} rows / {summary['stage_2_fields']} fields / {summary['stage_2_represented_hours']}h represented exposure.</td></tr>
        <tr><th>3</th><td>Export <code>{esc(summary['links']['staged_review_expected_export'])}</code>, then keep the 32-row all-pass audit as the sanity check before applying labels.</td></tr>
        <tr><th>4</th><td>Roundtrip is already checked with {summary['staged_roundtrip_synthetic_rows']} synthetic rows / {summary['staged_roundtrip_synthetic_fields']} fields and {summary['staged_roundtrip_missing_preview_files']} missing preview files.</td></tr>
        <tr><th>5</th><td>After export, post-export accounting status is {summary['post_export_accounting_status']}; keep-only preview is {summary['post_export_preview_total_if_keep_only']}h with {summary['post_export_surplus_if_keep_only']}h surplus.</td></tr>
      </tbody>
    </table>
  </section>
  <section>
    <h2>Audio-Clean Automation</h2>
    <table>
      <tbody>
        <tr><th>Machine acceptance frontier</th><td>{summary['machine_acceptance_frontier_status']}; machine-proposed keep {summary['machine_proposed_keep_rows']} rows / {summary['machine_proposed_keep_represented_hours']}h; human exceptions {summary['machine_frontier_human_exception_rows']} rows / {summary['machine_frontier_human_exception_represented_hours']}h; counted final TTS-base {summary['machine_frontier_counted_final_tts_base_hours']}h</td></tr>
        <tr><th>Machine policy packet</th><td>{summary['machine_acceptance_policy_status']}; audit {summary['machine_acceptance_policy_audit_rows']} rows / {summary['machine_acceptance_policy_audit_hours']}h, missing audio {summary['machine_acceptance_policy_audit_missing_audio']}; decision closed {summary['machine_acceptance_policy_decision_closed']}; counted final TTS-base {summary['machine_acceptance_policy_counted_final_tts_base_hours']}h</td></tr>
        <tr><th>Frontier stop/go</th><td>Exception keep needed after machine-proposed keep: {summary['machine_frontier_exception_keep_needed_hours']}h; success checkpoint row {summary['machine_frontier_success_stop_index']} / {summary['machine_frontier_success_stop_fields']} fields</td></tr>
        <tr><th>Machine audio-clean exposure</th><td>{summary['machine_audio_clean_pass_represented_hours']}h</td></tr>
        <tr><th>Human audio-clean exception exposure</th><td>{summary['human_audio_clean_exception_represented_hours']}h</td></tr>
        <tr><th>Metric-gap exposure</th><td>{summary['audio_metric_gap_represented_hours']}h</td></tr>
        <tr><th>Threshold-exception exposure</th><td>{summary['audio_threshold_exception_represented_hours']}h</td></tr>
        <tr><th>If ASR-fail rejected</th><td>{summary['asr_fail_rejected_total_hours']}h total preview</td></tr>
        <tr><th>FastConformer HF model</th><td>{esc(hf_fastconformer.get('public_model', ''))}</td></tr>
        <tr><th>ampixa public FastConformer models</th><td>{esc(hf_fastconformer.get('ampixa_public_fastconformer_models_checked', ''))}</td></tr>
        <tr><th>Stronger noise automation</th><td>{summary['stronger_noise_status']}; next target {summary['stronger_noise_next_rows']} rows / {summary['stronger_noise_next_hours']}h; counted clean hours {summary['stronger_noise_counted_clean_hours']}h</td></tr>
        <tr><th>Stop/go stronger-noise probe</th><td>{summary['stronger_noise_probe_status']}; probed {summary['stronger_noise_probe_rows']} rows / {summary['stronger_noise_probe_hours']}h; promising follow-up {summary['stronger_noise_probe_promising_rows']} rows / {summary['stronger_noise_probe_promising_hours']}h; raw-preferred {summary['stronger_noise_probe_raw_preferred_rows']} rows / {summary['stronger_noise_probe_raw_preferred_hours']}h</td></tr>
        <tr><th>Enhanced candidate review</th><td>{summary['enhanced_candidate_review_status']}; {summary['enhanced_candidate_review_rows']} rows / {summary['enhanced_candidate_review_hours']}h where noisereduce improved FastConformer text agreement; side-by-side ready {summary['enhanced_candidate_review_ready_rows']} rows / {summary['enhanced_candidate_review_ready_hours']}h; still text-fail {summary['enhanced_candidate_review_still_fail_rows']} rows / {summary['enhanced_candidate_review_still_fail_hours']}h; missing audio {summary['enhanced_candidate_review_missing_audio']}; counted clean hours {summary['enhanced_candidate_review_counted_clean_hours']}h</td></tr>
        <tr><th>Combined enhanced audio index</th><td>{summary['enhanced_audio_review_index_status']}; lanes {summary['enhanced_audio_review_index_lanes']}; primary side-by-side review {summary['enhanced_audio_review_index_rows']} rows / {summary['enhanced_audio_review_index_hours']}h; candidate exposure {summary['enhanced_audio_review_index_candidate_rows']} rows / {summary['enhanced_audio_review_index_candidate_hours']}h; missing audio {summary['enhanced_audio_review_index_missing_audio']}; counted clean hours {summary['enhanced_audio_review_index_counted_clean_hours']}h</td></tr>
      </tbody>
    </table>
    <table><thead><tr><th>Enhanced lane</th><th>Status</th><th>Primary review</th><th>Excluded/low priority</th><th>Counted</th><th>Operator use</th></tr></thead><tbody>{enhanced_audio_lane_html}</tbody></table>
    <table><thead><tr><th>Tool</th><th>Used for</th><th>Purpose</th></tr></thead><tbody>{automation_tool_html}</tbody></table>
  </section>
  <section>
    <h2>Time Estimate</h2>
    <table>
      <tbody>
        <tr><th>30s per field</th><td>{summary['time_estimates_hours']['field_fast_30s']}h</td></tr>
        <tr><th>45s per field</th><td>{summary['time_estimates_hours']['field_normal_45s']}h</td></tr>
        <tr><th>60s per row</th><td>{summary['time_estimates_hours']['row_fast_60s']}h</td></tr>
        <tr><th>90s per row</th><td>{summary['time_estimates_hours']['row_normal_90s']}h</td></tr>
        <tr><th>32-row all-pass audit at 45s</th><td>{summary['time_estimates_hours']['audit_sample_45s']}h</td></tr>
      </tbody>
    </table>
  </section>
  <section>
    <h2>Open Field Types</h2>
    <table><thead><tr><th>Field</th><th>Open decisions</th></tr></thead><tbody>{field_html}</tbody></table>
  </section>
  <section>
    <h2>Packs</h2>
    <table><thead><tr><th>Pack</th><th>Rows</th><th>Fields</th><th>Audio clean</th><th>Text match</th><th>TTS suitability</th></tr></thead><tbody>{pack_html}</tbody></table>
  </section>
  <section>
    <h2>ASR Buckets In Exception Queue</h2>
    <table><thead><tr><th>Bucket</th><th>Rows</th></tr></thead><tbody>{asr_html}</tbody></table>
  </section>
  <section>
    <h2>Export</h2>
    <p>Expected exception export path: <code>{esc(summary['links']['expected_exception_export'])}</code></p>
    <p>Roundtrip verified with {summary['roundtrip_synthetic_rows']} synthetic rows and {summary['roundtrip_synthetic_fields']} synthetic fields.</p>
  </section>
</main>
</body>
</html>
"""
    args.out_html.write_text(html_text, encoding="utf-8")

    md = [
        "# ASR-assisted single-human dashboard",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        f"Status: **{summary['status']}**. Exception rows: **{summary['exception_rows']}**. Field decisions: **{summary['human_required_fields']}**. Machine all-pass rows: **{summary['machine_all_pass_rows']}**.",
        f"Current accounting: **{summary['accepted_clean_hours_now']}h** accepted clean hours against **{summary['target_hours']}h** target; gap **{summary['accepted_gap_now_hours']}h**; final TTS-base ready now **{summary['final_tts_base_ready_hours']}h**.",
        f"Staged candidate pool: audio-unique TTS silver **{summary['staged_audio_unique_tts_silver_hours']}h** / **{summary['staged_audio_unique_tts_silver_rows']}** rows, projected post-silver total **{summary['projected_hours_after_accepting_audio_unique_silver']}h**, post-silver gap **{summary['gap_after_accepting_audio_unique_silver_hours']}h**. Guarded YouTube candidate **{summary['guarded_candidate_hours']}h** remains not launched and not counted.",
        f"Source ledger: **{summary['source_ledger_status']}**, **{summary['source_ledger_row_count']}** source classes. Private-HF additive **{summary['source_ledger_private_hf_additive_hours_now']}h**; HF leads fresh but uncounted **{summary['source_ledger_hf_lead_fresh_hours_not_counted']}h**; HF machine-clean routing candidate **{summary['source_ledger_hf_machine_clean_cross_source_selected_hours']}h**; cached HF dataset hints **{summary['source_ledger_cached_hf_dataset_count']}**.",
        f"Workload reduction: **{summary['machine_prefilled_field_decisions']} / {summary['total_possible_field_decisions']}** field-grid decisions machine-prefilled (**{summary['machine_prefilled_field_decision_pct']}%**), **{summary['human_required_fields']}** human-open decisions, **{summary['policy_unset_field_decisions']}** policy-unset/not-auto-accepted decisions.",
        f"Normal estimate: **{total_normal_hours}h** including the {summary['audit_sample_rows']}-row audit sample. Represented candidate route: **{summary['represented_candidate_hours']}h**; all-keep preview total: **{summary['all_keep_total_hours']}h**.",
        f"Machine acceptance frontier: **{summary['machine_acceptance_frontier_status']}**, machine-proposed keep **{summary['machine_proposed_keep_rows']}** rows / **{summary['machine_proposed_keep_represented_hours']}h**, human exceptions **{summary['machine_frontier_human_exception_rows']}** rows / **{summary['machine_frontier_human_exception_represented_hours']}h**, exception keep needed **{summary['machine_frontier_exception_keep_needed_hours']}h**, success checkpoint **{summary['machine_frontier_success_stop_index']}** rows / **{summary['machine_frontier_success_stop_fields']}** fields, counted final TTS-base **{summary['machine_frontier_counted_final_tts_base_hours']}h**.",
        f"Machine policy packet: **{summary['machine_acceptance_policy_status']}**, audit sample **{summary['machine_acceptance_policy_audit_rows']}** rows / **{summary['machine_acceptance_policy_audit_hours']}h**, missing audio **{summary['machine_acceptance_policy_audit_missing_audio']}**, decision closed **{summary['machine_acceptance_policy_decision_closed']}**, counted final TTS-base **{summary['machine_acceptance_policy_counted_final_tts_base_hours']}h**.",
        f"ASR-fail priority review: **{summary['asr_fail_priority_rows']}** rows / **{summary['asr_fail_priority_represented_hours']}h** represented, margin **{summary['asr_fail_priority_margin_hours']}h**.",
        f"No-duplicate review sequence: stage 1 **{summary['stage_1_rows']}** rows / **{summary['stage_1_fields']}** fields, stage 2 **{summary['stage_2_rows']}** rows / **{summary['stage_2_fields']}** fields. Priority subset has no duplicate work: **{summary['priority_subset_no_duplicates']}**. Staged review missing audio: **{summary['staged_review_missing_audio']}**.",
        f"Primary stop/go route: **{summary['stop_go_review_rows']}** rows / **{summary['stop_go_open_field_decisions']}** fields, success checkpoint row **{summary['stop_go_success_stop_index']}** after **{summary['stop_go_success_stop_fields']}** fields, fallback trigger row **{summary['stop_go_fallback_trigger_index']}**.",
        f"Caption-policy reduced path: **{summary['caption_policy_status']}**, decision closed **{summary['caption_policy_decision_closed']}**, counted clean hours **{summary['caption_policy_counted_clean_hours']}h**. If accepted, review becomes **{summary['caption_policy_reduced_review_rows']}** rows / **{summary['caption_policy_remaining_field_decisions']}** fields with **{summary['caption_policy_seed_rows']}** seeded text-match rows.",
        f"Caption-policy mechanics: combine status **{summary['caption_policy_combine_status']}**, real reduced export exists **{summary['caption_policy_reduced_export_exists']}**, synthetic roundtrip **{summary['caption_policy_roundtrip_status']}**, process status **{summary['caption_policy_roundtrip_process_status']}**, process missing fields **{summary['caption_policy_roundtrip_process_missing_fields']}**.",
        f"Staged export process: **{summary['staged_export_status']}**, missing rows **{summary['staged_export_missing_rows']}**, missing fields **{summary['staged_export_missing_fields']}**. Synthetic roundtrip: **{summary['staged_roundtrip_status']}**, process status **{summary['staged_roundtrip_process_status']}**, missing preview files **{summary['staged_roundtrip_missing_preview_files']}**.",
        f"Post-export accounting: **{summary['post_export_accounting_status']}**, export exists **{summary['post_export_accounting_export_exists']}**, keep **{summary['post_export_keep_represented_hours']}h**, reject **{summary['post_export_reject_represented_hours']}h**, undecided **{summary['post_export_undecided_represented_hours']}h**, keep-only total **{summary['post_export_preview_total_if_keep_only']}h**.",
        f"Audio-clean automation: machine pass **{summary['machine_audio_clean_pass_represented_hours']}h**, human exception **{summary['human_audio_clean_exception_represented_hours']}h**, metric gaps **{summary['audio_metric_gap_represented_hours']}h**, threshold exceptions **{summary['audio_threshold_exception_represented_hours']}h**.",
        f"Stronger noise automation: **{summary['stronger_noise_status']}**, next target **{summary['stronger_noise_next_rows']}** rows / **{summary['stronger_noise_next_hours']}h**, counted clean hours **{summary['stronger_noise_counted_clean_hours']}h**.",
        f"Stop/go stronger-noise probe: **{summary['stronger_noise_probe_status']}**, probed **{summary['stronger_noise_probe_rows']}** rows / **{summary['stronger_noise_probe_hours']}h**; promising follow-up **{summary['stronger_noise_probe_promising_rows']}** rows / **{summary['stronger_noise_probe_promising_hours']}h**; raw-preferred **{summary['stronger_noise_probe_raw_preferred_rows']}** rows / **{summary['stronger_noise_probe_raw_preferred_hours']}h**.",
        f"Enhanced candidate review: **{summary['enhanced_candidate_review_status']}**, **{summary['enhanced_candidate_review_rows']}** rows / **{summary['enhanced_candidate_review_hours']}h** where noisereduce improved FastConformer text agreement; side-by-side ready **{summary['enhanced_candidate_review_ready_rows']}** rows / **{summary['enhanced_candidate_review_ready_hours']}h**; still text-fail **{summary['enhanced_candidate_review_still_fail_rows']}** rows / **{summary['enhanced_candidate_review_still_fail_hours']}h**; counted clean hours **{summary['enhanced_candidate_review_counted_clean_hours']}h**.",
        f"Combined enhanced audio index: **{summary['enhanced_audio_review_index_status']}**, lanes **{summary['enhanced_audio_review_index_lanes']}**, primary side-by-side review **{summary['enhanced_audio_review_index_rows']}** rows / **{summary['enhanced_audio_review_index_hours']}h**, candidate exposure **{summary['enhanced_audio_review_index_candidate_rows']}** rows / **{summary['enhanced_audio_review_index_candidate_hours']}h**, missing audio **{summary['enhanced_audio_review_index_missing_audio']}**, counted clean hours **{summary['enhanced_audio_review_index_counted_clean_hours']}h**.",
        f"FastConformer provenance: public model **{hf_fastconformer.get('public_model', '')}**, public space **{hf_fastconformer.get('public_space', '')}**, ampixa public FastConformer models checked **{hf_fastconformer.get('ampixa_public_fastconformer_models_checked', '')}**. It is used for text-match triage, not audio-clean acceptance.",
        "",
        "## Candidate Gate Rows",
        "",
        *line_table(
            ["Rank", "Candidate", "Hours", "Counted now", "Status", "Open gates"],
            [
                [
                    row["rank"],
                    row["item"],
                    row["hours"],
                    row["counted_now_hours"],
                    row["status"],
                    row["blocking_gates"],
                ]
                for row in summary["candidate_gate_rows"]
            ],
        ),
        "",
        "## Source Ledger",
        "",
        *line_table(
            ["Class", "Source", "Status", "Candidate h", "Machine-clean h", "Counted h", "Open gates"],
            [
                [
                    row["source_class"],
                    row["source_id"],
                    row["status"],
                    row["candidate_hours"],
                    row["machine_clean_hours"],
                    row["counted_clean_hours"],
                    row["open_gates"],
                ]
                for row in summary["source_ledger_rows"]
            ],
        ),
        "",
        "## Automation Tools",
        "",
        *line_table(
            ["Tool", "Used for", "Purpose"],
            [
                [tool.get("name", ""), tool.get("used_for", ""), tool.get("purpose", "")]
                for tool in summary["audio_automation_tools"]
            ],
        ),
        "",
        "## Field Counts",
        "",
        *line_table(["Field", "Open decisions"], [[field, count] for field, count in sorted(field_counts.items())]),
        "",
        "## Field Status Grid",
        "",
        *line_table(
            ["Field", "Pass", "Review", "Blank / policy unset"],
            [
                [
                    field,
                    counts.get("pass", 0),
                    counts.get("review", 0),
                    counts.get("blank_or_policy_unset", 0),
                ]
                for field, counts in sorted(field_status_counts.items())
            ],
        ),
        "",
        "## Packs",
        "",
        *line_table(
            ["Pack", "Rows", "Fields", "Audio clean", "Text match", "TTS suitability"],
            [
                [row["pack"], row["rows"], row["fields"], row["audio_clean"], row["text_match"], row["speaker_suitable_tts"]]
                for row in pack_rows
            ],
        ),
        "",
        f"Dashboard HTML: `{summary['dashboard_html']}`",
        f"Staged review HTML: `{summary['links']['staged_review_html']}`",
        f"Staged review expected export: `{summary['links']['staged_review_expected_export']}`",
        f"Stop/go review HTML: `{summary['links']['stop_go_review_html']}`",
        f"Stop/go expected export: `{summary['links']['stop_go_expected_export']}`",
        f"Operator runbook: `{summary['links']['operator_runbook_md']}`",
        f"Caption-policy reduced review HTML: `{summary['links']['caption_policy_reduced_review_html']}`",
        f"Caption-policy expected reduced export: `{summary['links']['caption_policy_expected_reduced_export']}`",
        f"Caption-policy combined export target: `{summary['links']['caption_policy_combined_export_target']}`",
        f"Caption-policy decision template: `{summary['links']['caption_policy_decision_template_md']}`",
        f"Enhanced candidate review HTML: `{summary['links']['enhanced_candidate_review_html']}`",
        f"Enhanced candidate review sheet: `{summary['links']['enhanced_candidate_review_sheet']}`",
        f"Enhanced audio review index: `{summary['links']['enhanced_audio_review_index_md']}`",
        f"Machine frontier: `{summary['links']['machine_acceptance_frontier_md']}`",
        f"Machine frontier TSV: `{summary['links']['machine_acceptance_frontier_tsv']}`",
        f"Machine policy packet: `{summary['links']['machine_acceptance_policy_md']}`",
        f"Machine policy template: `{summary['links']['machine_acceptance_policy_template_md']}`",
        f"Source ledger: `{summary['links']['source_ledger_md']}`",
        f"Source ledger TSV: `{summary['links']['source_ledger_tsv']}`",
        f"Exception review: `{summary['links']['exception_html']}`",
        f"ASR-fail priority review: `{summary['links']['asr_fail_priority_html']}`",
        f"Review sequence TSV: `{summary['links']['review_sequence_tsv']}`",
        f"Expected export: `{summary['links']['expected_exception_export']}`",
        "",
        f"Policy: {summary['policy']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_html)
    print(args.out_json)
    print(args.out_md)


if __name__ == "__main__":
    main()
