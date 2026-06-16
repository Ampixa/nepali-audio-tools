#!/usr/bin/env python3
"""Write the policy packet for accepting or rejecting machine-proposed keep rows."""

from __future__ import annotations

import argparse
import csv
import json
import wave
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_FRONTIER = CATALOG / "machine_acceptance_frontier_20260614.json"
DEFAULT_EXCEPTION_REVIEW = CATALOG / "asr_assisted_exception_review_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "machine_acceptance_policy_packet_20260614.json"
DEFAULT_OUT_MD = CATALOG / "machine_acceptance_policy_packet_20260614.md"
DEFAULT_TEMPLATE_MD = CATALOG / "machine_acceptance_policy_decision_record_TEMPLATE_20260614.md"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def h(value: float) -> float:
    return round(value, 6)


def audio_duration_sec(row: dict[str, str], cache: dict[str, float]) -> float:
    value = str(row.get("duration_sec") or "").strip()
    if value:
        return float(value)
    audio_file = str(row.get("audio_file") or "").strip()
    if not audio_file:
        return 0.0
    path = Path(audio_file)
    if not path.is_absolute():
        path = ROOT.parent / path
    key = str(path)
    if key in cache:
        return cache[key]
    try:
        with wave.open(str(path), "rb") as wav:
            rate = wav.getframerate()
            duration = wav.getnframes() / rate if rate else 0.0
    except (OSError, EOFError, wave.Error):
        duration = 0.0
    cache[key] = duration
    return duration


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
    parser.add_argument("--frontier", type=Path, default=DEFAULT_FRONTIER)
    parser.add_argument("--exception-review", type=Path, default=DEFAULT_EXCEPTION_REVIEW)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    parser.add_argument("--template-md", type=Path, default=DEFAULT_TEMPLATE_MD)
    args = parser.parse_args()

    frontier = read_json(args.frontier)
    review = read_json(args.exception_review)
    audit_tsv = Path(review["audit_tsv"])
    audit_rows = read_tsv(audit_tsv)
    duration_cache: dict[str, float] = {}
    audit_sample_hours = h(sum(audio_duration_sec(row, duration_cache) for row in audit_rows) / 3600.0)
    expected_audit_export = str(Path(review["audit_html"]).parent / review["audit_export_filename"])

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "policy_decision_required",
        "policy_name": "machine_proposed_keep_acceptance",
        "policy_decision_closed": False,
        "counted_final_tts_base_hours": 0.0,
        "machine_proposed_keep_rows": frontier["machine_proposed_keep_rows"],
        "machine_proposed_keep_sample_hours": frontier["machine_proposed_keep_sample_hours"],
        "machine_proposed_keep_represented_hours": frontier["machine_proposed_keep_represented_hours"],
        "audit_sample_rows": review["audit_sample_rows"],
        "audit_sample_hours": audit_sample_hours,
        "audit_missing_audio_files": review["audit_missing_audio_files"],
        "audit_html": review["audit_html"],
        "audit_tsv": review["audit_tsv"],
        "expected_audit_export": expected_audit_export,
        "exception_rows_if_machine_policy_accepted": frontier["human_exception_rows"],
        "exception_keep_needed_after_machine_policy_hours": frontier[
            "exception_keep_needed_after_machine_proposed_hours"
        ],
        "success_stop_index_if_all_reviewed_keep": frontier["success_stop_index_if_all_reviewed_keep"],
        "queue_review_fields_through_success_stop": frontier["queue_review_fields_through_success_stop"],
        "decision_record_template": str(args.template_md),
        "decision_options": [
            {
                "decision": "accept_machine_proposed_keep_after_clean_audit",
                "meaning": "Use the 194 machine-proposed keep rows as proposed labels if the all-pass audit export has no policy-breaking failures.",
                "still_required": "exception review export, package-level accounting, final TTS-base promotion, and report validation",
            },
            {
                "decision": "reject_machine_proposed_keep",
                "meaning": "Do not rely on the machine-proposed keep rows; route those rows to human review or fallback pools.",
                "still_required": "larger human review or fallback source activation",
            },
            {
                "decision": "hold_for_more_audit",
                "meaning": "Increase all-pass audit depth before accepting or rejecting the machine proposal.",
                "still_required": "additional sampled audit rows and updated packet",
            },
        ],
        "blocking_gates": [
            "policy_decision_record_not_filled",
            "audit_export_not_applied",
            "exception_review_export_not_applied",
            "final_package_accounting_not_closed",
            "final_tts_base_acceptance_not_closed",
        ],
        "known_holes": [
            "A 32-row audit bounds obvious machine-proposal failures but cannot prove every machine-proposed row is clean.",
            "Machine audio-clean/text/speaker passes are routing evidence, not final TTS-base acceptance.",
            "Represented hours are scaled from review samples and must be reconciled in final package accounting.",
            "Any audit failure should trigger either deeper audit or routing of the affected class back to human review.",
        ],
        "source_artifacts": {
            "frontier": str(args.frontier),
            "exception_review": str(args.exception_review),
            "audit_tsv": str(audit_tsv),
        },
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Machine Acceptance Policy Packet",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        f"Status: **{summary['status']}**. Counted final TTS-base hours: **0.0h**.",
        f"Machine-proposed keep: **{summary['machine_proposed_keep_rows']}** rows / **{summary['machine_proposed_keep_represented_hours']}h** represented. Audit sample: **{summary['audit_sample_rows']}** rows / **{summary['audit_sample_hours']}h** actual audio, missing audio **{summary['audit_missing_audio_files']}**.",
        f"If accepted, the remaining exception review is **{summary['exception_rows_if_machine_policy_accepted']}** rows and still needs **{summary['exception_keep_needed_after_machine_policy_hours']}h** represented keep; success checkpoint is row **{summary['success_stop_index_if_all_reviewed_keep']}** / **{summary['queue_review_fields_through_success_stop']}** fields.",
        "",
        "## Decision Options",
        "",
        *line_table(
            ["Decision", "Meaning", "Still required"],
            [
                [row["decision"], row["meaning"], row["still_required"]]
                for row in summary["decision_options"]
            ],
        ),
        "",
        "## Required Files",
        "",
        *line_table(
            ["Item", "Path"],
            [
                ["audit HTML", summary["audit_html"]],
                ["audit TSV", summary["audit_tsv"]],
                ["expected audit export", summary["expected_audit_export"]],
                ["decision record template", summary["decision_record_template"]],
            ],
        ),
        "",
        "## Known Holes",
        "",
        *[f"- {hole}" for hole in summary["known_holes"]],
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")

    template = [
        "# Machine Acceptance Policy Decision Record",
        "",
        "decision: <accept_machine_proposed_keep_after_clean_audit | reject_machine_proposed_keep | hold_for_more_audit>",
        "decision_owner: <name>",
        "decision_time: <YYYY-MM-DDTHH:MM:SS+05:45>",
        "",
        "## Evidence Reviewed",
        "",
        f"- policy packet: {args.out_json}",
        f"- audit HTML: {summary['audit_html']}",
        f"- expected audit export: {summary['expected_audit_export']}",
        f"- machine-proposed keep rows: {summary['machine_proposed_keep_rows']}",
        f"- machine-proposed represented hours: {summary['machine_proposed_keep_represented_hours']}",
        "",
        "## Audit Result",
        "",
        "audit_export_exists: <true|false>",
        "audit_fail_rows: <integer>",
        "audit_review_rows: <integer>",
        "notes: <short justification>",
        "",
        "## Counting Rule",
        "",
        "This decision record alone does not count clean hours. Counting still requires exception export processing, final package accounting, final TTS-base promotion, and validation.",
        "",
    ]
    args.template_md.write_text("\n".join(template), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)
    print(args.template_md)


if __name__ == "__main__":
    main()
