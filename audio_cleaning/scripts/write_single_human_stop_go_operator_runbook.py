#!/usr/bin/env python3
"""Write the single-human stop/go operator runbook from current artifacts."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_QUEUE = CATALOG / "single_human_stop_go_queue_20260614.json"
DEFAULT_REVIEW = CATALOG / "single_human_stop_go_review_20260614.json"
DEFAULT_PROGRESS = CATALOG / "single_human_stop_go_progress_20260614.json"
DEFAULT_EXPORT_PROCESS = CATALOG / "single_human_stop_go_review_export_process_20260614.json"
DEFAULT_POST_EXPORT_ACCOUNTING = CATALOG / "single_human_post_export_accounting_preview_20260614.json"
DEFAULT_DASHBOARD = CATALOG / "asr_assisted_single_human_dashboard_20260614.json"
DEFAULT_CAPTION_POLICY_DECISION = CATALOG / "caption_stability_policy_decision_packet_20260614.json"
DEFAULT_CAPTION_POLICY_REDUCED_REVIEW = CATALOG / "caption_policy_reduced_stop_go_review_20260614.json"
DEFAULT_CAPTION_POLICY_COMBINE = CATALOG / "caption_policy_reduced_export_combine_20260614.json"
DEFAULT_CAPTION_POLICY_ROUNDTRIP = CATALOG / "caption_policy_reduced_roundtrip_20260614.json"
DEFAULT_ENHANCED_CANDIDATE_REVIEW_PACKET = CATALOG / "stop_go_enhanced_candidate_review_packet_20260614.json"
DEFAULT_ENHANCED_AUDIO_REVIEW_INDEX = CATALOG / "enhanced_audio_review_index_20260615.json"
DEFAULT_OUT_JSON = CATALOG / "single_human_stop_go_operator_runbook_20260614.json"
DEFAULT_OUT_MD = CATALOG / "single_human_stop_go_operator_runbook_20260614.md"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def h(value: Any) -> float:
    return round(float(value or 0), 6)


def line_table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def rows_from_counts(counts: dict[str, Any], hours: dict[str, Any] | None = None) -> list[list[Any]]:
    rows = []
    for name, count in sorted(counts.items()):
        if hours and name in hours:
            rows.append([name, count, f"{h(hours[name])}h"])
        else:
            rows.append([name, count])
    return rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--queue", type=Path, default=DEFAULT_QUEUE)
    parser.add_argument("--review", type=Path, default=DEFAULT_REVIEW)
    parser.add_argument("--progress", type=Path, default=DEFAULT_PROGRESS)
    parser.add_argument("--export-process", type=Path, default=DEFAULT_EXPORT_PROCESS)
    parser.add_argument("--post-export-accounting", type=Path, default=DEFAULT_POST_EXPORT_ACCOUNTING)
    parser.add_argument("--dashboard", type=Path, default=DEFAULT_DASHBOARD)
    parser.add_argument("--caption-policy-decision", type=Path, default=DEFAULT_CAPTION_POLICY_DECISION)
    parser.add_argument("--caption-policy-reduced-review", type=Path, default=DEFAULT_CAPTION_POLICY_REDUCED_REVIEW)
    parser.add_argument("--caption-policy-combine", type=Path, default=DEFAULT_CAPTION_POLICY_COMBINE)
    parser.add_argument("--caption-policy-roundtrip", type=Path, default=DEFAULT_CAPTION_POLICY_ROUNDTRIP)
    parser.add_argument("--enhanced-candidate-review-packet", type=Path, default=DEFAULT_ENHANCED_CANDIDATE_REVIEW_PACKET)
    parser.add_argument("--enhanced-audio-review-index", type=Path, default=DEFAULT_ENHANCED_AUDIO_REVIEW_INDEX)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    queue = read_json(args.queue)
    review = read_json(args.review)
    progress = read_json(args.progress)
    export_process = read_json(args.export_process)
    post_export = read_json(args.post_export_accounting)
    dashboard = read_json(args.dashboard)
    caption_policy_decision = read_json(args.caption_policy_decision)
    caption_policy_reduced_review = read_json(args.caption_policy_reduced_review)
    caption_policy_combine = read_json(args.caption_policy_combine)
    caption_policy_roundtrip = read_json(args.caption_policy_roundtrip)
    enhanced_candidate_review = read_json(args.enhanced_candidate_review_packet)
    enhanced_audio_review_index = read_json(args.enhanced_audio_review_index)

    required_field_counts = dashboard.get("field_counts") or {}
    required_field_hours = (dashboard.get("single_human_residual_decision_packet") or {}).get(
        "field_represented_hours_touched", {}
    )
    if not required_field_hours:
        required_field_hours = {
            "label_audio_clean": 103.374585,
            "label_text_match": 127.032379,
            "label_speaker_suitable_tts": 33.05855,
        }

    review_html = review["review_html"]
    expected_export = review["expected_review_export"]
    export_exists = bool(progress["exception_export_exists"])

    after_export_commands = [
        "python3 audio_cleaning/scripts/write_single_human_stop_go_progress.py",
        (
            "python3 audio_cleaning/scripts/process_machine_prefill_exception_export.py "
            "--prefill audio_cleaning/catalog/asr_assisted_machine_label_prefill_20260614.tsv "
            "--exception-export audio_cleaning/catalog/single_human_stop_go_review_20260614/"
            "single_human_stop_go_review.labeled.tsv "
            "--out-dir audio_cleaning/catalog/single_human_stop_go_review_export_preview_20260614 "
            "--out-json audio_cleaning/catalog/single_human_stop_go_review_export_process_20260614.json "
            "--out-md audio_cleaning/catalog/single_human_stop_go_review_export_process_20260614.md"
        ),
        "python3 audio_cleaning/scripts/write_single_human_post_export_accounting_preview.py",
        "python3 audio_cleaning/scripts/write_clean_audio_status_report.py",
        "python3 audio_cleaning/scripts/validate_clean_audio_reports.py",
    ]

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_waiting_for_export" if not export_exists else "ready_with_export_progress",
        "operator": "single_human",
        "workflow": "stop_go_review",
        "current_state": {
            "accepted_clean_asr_base_hours": progress["accepted_clean_hours_now"],
            "target_hours": progress["target_hours"],
            "counted_tts_silver_pair_hours_now": 0.0,
            "post_export_accounting_status": post_export["status"],
            "real_export_exists": export_exists,
            "export_process_status": export_process["status"],
        },
        "review_scope": {
            "review_rows": queue["review_rows"],
            "open_field_decisions": queue["open_field_decisions"],
            "machine_all_pass_represented_hours": queue["machine_all_pass_represented_hours"],
            "exception_keep_needed_after_machine_all_pass_hours": queue[
                "exception_keep_needed_after_machine_all_pass_hours"
            ],
            "reject_budget_hours": queue["reject_budget_hours"],
            "success_checkpoint_row": queue["success_stop_index_if_all_reviewed_keep"],
            "success_checkpoint_fields": queue["queue_review_fields_through_success_stop"],
            "fallback_trigger_row": queue["fallback_trigger_index_if_all_reviewed_reject"],
            "fallback_trigger_rejected_hours": queue["fallback_trigger_cumulative_reject_hours"],
        },
        "paths": {
            "review_html": review_html,
            "review_sheet": review["review_tsv"],
            "expected_export": expected_export,
            "queue_tsv": queue["out_tsv"],
            "progress_tsv": progress["out_tsv"],
        },
        "caption_policy_optional_path": {
            "status": caption_policy_decision["status"],
            "policy_name": caption_policy_decision["policy_name"],
            "decision_closed": caption_policy_decision["policy_decision_closed"],
            "counted_clean_hours": caption_policy_decision["counted_clean_hours"],
            "decision_record_template": caption_policy_decision["decision_record_template"],
            "allowed_decisions": [row["decision"] for row in caption_policy_decision["decision_options"]],
            "reduced_review_rows": caption_policy_reduced_review["reduced_review_rows"],
            "remaining_field_decisions": caption_policy_reduced_review["remaining_field_decisions"],
            "text_match_seed_rows": caption_policy_reduced_review["waived_text_match_seed_rows"],
            "reduced_review_html": caption_policy_reduced_review["review_html"],
            "expected_reduced_export": caption_policy_reduced_review["expected_reduced_export"],
            "text_match_seed_tsv": caption_policy_reduced_review["waived_seed_tsv"],
            "combined_exception_export_target": caption_policy_reduced_review["combined_exception_export_target"],
            "combine_status": caption_policy_combine["status"],
            "real_reduced_export_exists": caption_policy_combine["reduced_export_exists"],
            "roundtrip_status": caption_policy_roundtrip["status"],
            "roundtrip_combined_rows": caption_policy_roundtrip["combine_combined_rows"],
            "roundtrip_process_status": caption_policy_roundtrip["process_status"],
            "roundtrip_process_missing_fields": caption_policy_roundtrip["process_missing_human_fields"],
        },
        "enhanced_candidate_side_review": {
            "status": enhanced_candidate_review["status"],
            "rows": enhanced_candidate_review["rows"],
            "represented_hours": enhanced_candidate_review["represented_hours"],
            "review_ready_rows": enhanced_candidate_review["review_ready_rows"],
            "review_ready_hours": enhanced_candidate_review["review_ready_hours"],
            "enhanced_still_text_fail_rows": enhanced_candidate_review["enhanced_still_text_fail_rows"],
            "enhanced_still_text_fail_hours": enhanced_candidate_review["enhanced_still_text_fail_hours"],
            "missing_audio_files": enhanced_candidate_review["missing_audio_files"],
            "counted_clean_hours": enhanced_candidate_review["counted_clean_hours"],
            "review_html": enhanced_candidate_review["review_html"],
            "review_sheet": enhanced_candidate_review["review_sheet"],
            "operator_rule": "Use only as side-by-side evidence for rows where noisereduce improved FastConformer text agreement; do not count or replace raw audio without audio-clean/artifact/speaker acceptance.",
        },
        "enhanced_audio_review_index": {
            "status": enhanced_audio_review_index["status"],
            "lanes": enhanced_audio_review_index["lanes"],
            "total_primary_review_rows": enhanced_audio_review_index["total_primary_review_rows"],
            "total_primary_review_hours": enhanced_audio_review_index["total_primary_review_hours"],
            "total_candidate_rows": enhanced_audio_review_index["total_candidate_rows"],
            "total_candidate_hours": enhanced_audio_review_index["total_candidate_hours"],
            "missing_audio_files": enhanced_audio_review_index["missing_audio_files"],
            "counted_clean_hours": enhanced_audio_review_index["counted_clean_hours"],
            "out_md": enhanced_audio_review_index["out_md"],
            "rows": enhanced_audio_review_index["rows"],
            "operator_rule": enhanced_audio_review_index["policy"],
        },
        "lane_counts": queue["risk_bucket_counts"],
        "required_field_counts": required_field_counts,
        "required_field_represented_hours": required_field_hours,
        "secondary_noise_proxy_counts": queue["secondary_noise_proxy_counts"],
        "secondary_noise_flag_counts": queue["secondary_noise_flag_counts"],
        "secondary_noise_flagged_represented_hours": queue["secondary_noise_flagged_represented_hours"],
        "operator_rules": [
            "Use the stop/go review HTML as the working dashboard.",
            "Review in queue order first; the live counter tells when enough keep hours have been reached.",
            "Stop and export when kept exception hours reach the keep-needed target, then run accounting.",
            "If rejected represented hours exceed the reject budget, size fallback hours before spending more review time.",
            "The secondary-noise filter is routing evidence only; it does not accept or reject a row by itself.",
            "FastConformer is text-match evidence only; it is not audio-clean evidence for TTS-base acceptance.",
            "Enhanced/noisereduce audio is a side review only; raw remains the default unless human artifact and speaker checks accept enhanced audio.",
            "No TTS/silver hours count until export, post-export accounting, packaging, final gates, and release markers pass.",
        ],
        "label_meaning": {
            "label_audio_clean": "Human confirms the audio is clean enough for TTS-base training where machine audio gates flagged risk.",
            "label_text_match": "Human or accepted ASR policy confirms transcript/caption matches the spoken audio.",
            "label_single_speaker": "Human confirms one usable speaker if this field appears as required.",
            "label_speaker_suitable_tts": "Human confirms speaker voice, delivery, and consistency are suitable for TTS-base.",
        },
        "automation_holes": [
            "Steady noise, rumble, hiss, clipping, silence, music/noise event scores, SNR proxies, and FastConformer reduce review load but can miss subtle beds, overlap, edits, or perceptual speaker problems.",
            "Generated captions can be stable and still not prove audio cleanliness.",
            "A row can pass text checks and still fail TTS-base because of background noise, multi-speaker audio, code-switching, or unsuitable voice quality.",
        ],
        "after_export_commands": after_export_commands,
        "source_artifacts": {
            "queue": str(args.queue),
            "review": str(args.review),
            "progress": str(args.progress),
            "export_process": str(args.export_process),
            "post_export_accounting": str(args.post_export_accounting),
            "dashboard": str(args.dashboard),
            "caption_policy_decision": str(args.caption_policy_decision),
            "caption_policy_reduced_review": str(args.caption_policy_reduced_review),
            "caption_policy_combine": str(args.caption_policy_combine),
            "caption_policy_roundtrip": str(args.caption_policy_roundtrip),
            "enhanced_candidate_review_packet": str(args.enhanced_candidate_review_packet),
            "enhanced_audio_review_index": str(args.enhanced_audio_review_index),
        },
    }

    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Single-human stop/go operator runbook",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        (
            f"Status: **{summary['status']}**. Real export exists: **{export_exists}**. "
            f"Post-export accounting: **{post_export['status']}**."
        ),
        (
            f"Current counted clean ASR base: **{progress['accepted_clean_hours_now']}h**. "
            "Current counted TTS/silver-pair hours: **0.0h**."
        ),
        (
            f"Open human work: **{queue['review_rows']}** rows / **{queue['open_field_decisions']}** fields. "
            f"Machine all-pass represented hours: **{queue['machine_all_pass_represented_hours']}h**. "
            f"Exception keep needed: **{queue['exception_keep_needed_after_machine_all_pass_hours']}h**. "
            f"Reject budget: **{queue['reject_budget_hours']}h**."
        ),
        (
            f"If all reviewed rows are kept in order, success checkpoint is row **{queue['success_stop_index_if_all_reviewed_keep']}** "
            f"after **{queue['queue_review_fields_through_success_stop']}** fields. "
            f"If rejects reach **{queue['fallback_trigger_cumulative_reject_hours']}h** by row "
            f"**{queue['fallback_trigger_index_if_all_reviewed_reject']}**, fallback sizing is required."
        ),
        "",
        "## What labels mean",
        "",
        "- `label_audio_clean`: audio is clean enough for TTS-base where machine noise gates flagged risk.",
        "- `label_text_match`: transcript/caption matches the spoken audio.",
        "- `label_single_speaker`: one usable speaker, only when required.",
        "- `label_speaker_suitable_tts`: voice, delivery, and consistency are suitable for TTS-base.",
        "",
        "## Operator path",
        "",
        f"Open: `{review_html}`",
        f"Export to: `{expected_export}`",
        f"Enhanced candidate side review: `{enhanced_candidate_review['review_html']}`",
        f"Enhanced audio review index: `{enhanced_audio_review_index['out_md']}`",
        "",
        "Use the live kept/rejected hour counter in the UI. Work in queue order first, use filters only to batch similar decisions, and stop once the live counter says the route target is reached. If rejected represented hours exceed the reject budget, stop and size fallback hours.",
        "",
        "## Enhanced audio side review",
        "",
        (
            f"Status: **{enhanced_candidate_review['status']}**. Rows: **{enhanced_candidate_review['rows']}** / "
            f"**{enhanced_candidate_review['represented_hours']}h**. Side-by-side ready: "
            f"**{enhanced_candidate_review['review_ready_rows']}** rows / "
            f"**{enhanced_candidate_review['review_ready_hours']}h**. Still text-fail: "
            f"**{enhanced_candidate_review['enhanced_still_text_fail_rows']}** rows / "
            f"**{enhanced_candidate_review['enhanced_still_text_fail_hours']}h**. Counted clean hours: "
            f"**{enhanced_candidate_review['counted_clean_hours']}h**."
        ),
        (
            "Use this only for raw-vs-noisereduce listening where FastConformer text agreement improved. "
            "It is not acceptance: enhanced audio still needs audio-clean, artifact, single-speaker, and speaker-suitability judgment before any TTS-base use."
        ),
        "",
        "## Combined enhanced-audio index",
        "",
        (
            f"Status: **{enhanced_audio_review_index['status']}**. Primary side-by-side review: "
            f"**{enhanced_audio_review_index['total_primary_review_rows']}** rows / "
            f"**{enhanced_audio_review_index['total_primary_review_hours']}h**. Candidate exposure: "
            f"**{enhanced_audio_review_index['total_candidate_rows']}** rows / "
            f"**{enhanced_audio_review_index['total_candidate_hours']}h**. Missing audio: "
            f"**{enhanced_audio_review_index['missing_audio_files']}**. Counted clean hours: "
            f"**{enhanced_audio_review_index['counted_clean_hours']}h**."
        ),
        *line_table(
            ["Lane", "Primary review", "Excluded/low priority", "Counted", "Review HTML"],
            [
                [
                    row["lane"],
                    f"{row['primary_review_rows']} rows / {row['primary_review_hours']}h",
                    f"{row['excluded_or_low_priority_rows']} rows / {row['excluded_or_low_priority_hours']}h",
                    f"{row['counted_clean_hours']}h",
                    row["review_html"],
                ]
                for row in enhanced_audio_review_index["rows"]
            ],
        ),
        "",
        enhanced_audio_review_index["policy"],
        "",
        "## Optional caption-policy path",
        "",
        (
            f"Status: **{caption_policy_decision['status']}**. Decision closed: "
            f"**{caption_policy_decision['policy_decision_closed']}**. Counted hours: "
            f"**{caption_policy_decision['counted_clean_hours']}h**."
        ),
        (
            "This path is usable only if the policy record accepts stable/source captions as text-match evidence. "
            "It does not waive audio-clean or TTS speaker-suitability review."
        ),
        "",
        *line_table(
            ["Item", "Value"],
            [
                ["decision template", caption_policy_decision["decision_record_template"]],
                [
                    "reduced review",
                    f"{caption_policy_reduced_review['reduced_review_rows']} rows / {caption_policy_reduced_review['remaining_field_decisions']} fields",
                ],
                ["reduced review HTML", caption_policy_reduced_review["review_html"]],
                ["expected reduced export", caption_policy_reduced_review["expected_reduced_export"]],
                ["text-match seed TSV", caption_policy_reduced_review["waived_seed_tsv"]],
                ["combined export target", caption_policy_reduced_review["combined_exception_export_target"]],
                [
                    "synthetic roundtrip",
                    f"{caption_policy_roundtrip['status']} ({caption_policy_roundtrip['combine_combined_rows']} combined rows, process {caption_policy_roundtrip['process_status']})",
                ],
            ],
        ),
        "",
        "Reduced-path order: fill the decision record, export the reduced review labels, run `combine_caption_policy_reduced_export.py`, then feed the combined exception export to the standard processor and accounting commands.",
        "",
        "## Lane filters",
        "",
        *line_table(["Lane", "Rows"], rows_from_counts(queue["risk_bucket_counts"])),
        "",
        "## Required-field filters",
        "",
        *line_table(["Field", "Rows", "Represented h touched"], rows_from_counts(required_field_counts, required_field_hours)),
        "",
        "## Secondary-noise filters",
        "",
        *line_table(["Bucket", "Rows"], rows_from_counts(queue["secondary_noise_proxy_counts"])),
        "",
        f"Secondary-noise flagged represented hours in the stop/go queue: **{queue['secondary_noise_flagged_represented_hours']}h**.",
        "",
        "## Verification and holes",
        "",
        "- Audio-clean automation uses basic audio scoring, SNR/silence/clipping/level proxies, AST event scores, and secondary spectral/dynamic proxies.",
        "- FastConformer is used for text-match triage only, not as audio-clean proof.",
        "- Generated captions can remain stable without proving the audio is clean for TTS-base.",
        "- The remaining holes are subtle background beds, overlap, clipping artifacts, bad edits, multi-speaker leakage, and TTS speaker suitability.",
        "",
        "## After export",
        "",
    ]
    md.extend(f"```bash\n{cmd}\n```" for cmd in after_export_commands)
    md.extend(
        [
            "",
            "## Source artifacts",
            "",
            f"- Queue: `{args.queue}`",
            f"- Review UI summary: `{args.review}`",
            f"- Progress: `{args.progress}`",
            f"- Export process: `{args.export_process}`",
            f"- Post-export accounting: `{args.post_export_accounting}`",
            f"- Dashboard: `{args.dashboard}`",
            f"- Caption policy decision: `{args.caption_policy_decision}`",
            f"- Caption policy reduced review: `{args.caption_policy_reduced_review}`",
            f"- Caption policy combine: `{args.caption_policy_combine}`",
            f"- Caption policy roundtrip: `{args.caption_policy_roundtrip}`",
            f"- Enhanced audio review index: `{args.enhanced_audio_review_index}`",
        ]
    )
    args.out_md.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
