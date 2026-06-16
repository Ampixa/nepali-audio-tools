#!/usr/bin/env python3
"""Summarize the machine-proposed acceptance boundary for the 1000h route."""

from __future__ import annotations

import argparse
import csv
import json
import wave
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_PREFILL = CATALOG / "asr_assisted_machine_label_prefill_20260614.json"
DEFAULT_PREFILL_TSV = CATALOG / "asr_assisted_machine_label_prefill_20260614.tsv"
DEFAULT_AUDIO_EVIDENCE = CATALOG / "low_risk_machine_audio_evidence_20260614.json"
DEFAULT_BACKGROUND_NOISE = CATALOG / "background_noise_automation_coverage_20260614.json"
DEFAULT_SECONDARY_NOISE = CATALOG / "secondary_noise_proxy_audit_20260614.json"
DEFAULT_HOUR_ACCOUNTING = CATALOG / "asr_assisted_hour_accounting_preview_20260614.json"
DEFAULT_STOP_GO_QUEUE = CATALOG / "single_human_stop_go_queue_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "machine_acceptance_frontier_20260614.json"
DEFAULT_OUT_MD = CATALOG / "machine_acceptance_frontier_20260614.md"
DEFAULT_OUT_TSV = CATALOG / "machine_acceptance_frontier_20260614.tsv"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def h(value: float) -> float:
    return round(value, 6)


def line_table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def fnum(row: dict[str, str], field: str) -> float:
    value = str(row.get(field) or "").strip()
    return float(value) if value else 0.0


def audio_duration_sec(row: dict[str, str], cache: dict[str, float]) -> float:
    duration = fnum(row, "duration_sec")
    if duration:
        return duration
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
            frames = wav.getnframes()
            rate = wav.getframerate()
            duration = frames / rate if rate else 0.0
    except (OSError, EOFError, wave.Error):
        duration = 0.0
    cache[key] = duration
    return duration


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--prefill", type=Path, default=DEFAULT_PREFILL)
    parser.add_argument("--prefill-tsv", type=Path, default=DEFAULT_PREFILL_TSV)
    parser.add_argument("--audio-evidence", type=Path, default=DEFAULT_AUDIO_EVIDENCE)
    parser.add_argument("--background-noise", type=Path, default=DEFAULT_BACKGROUND_NOISE)
    parser.add_argument("--secondary-noise", type=Path, default=DEFAULT_SECONDARY_NOISE)
    parser.add_argument("--hour-accounting", type=Path, default=DEFAULT_HOUR_ACCOUNTING)
    parser.add_argument("--stop-go-queue", type=Path, default=DEFAULT_STOP_GO_QUEUE)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    prefill = read_json(args.prefill)
    rows = read_tsv(args.prefill_tsv)
    audio_evidence = read_json(args.audio_evidence)
    background_noise = read_json(args.background_noise)
    secondary_noise = read_json(args.secondary_noise)
    hour_accounting = read_json(args.hour_accounting)
    stop_go_queue = read_json(args.stop_go_queue)

    machine_all_pass_rows = [row for row in rows if str(row.get("machine_all_pass")) == "True"]
    human_required_rows = [row for row in rows if str(row.get("machine_all_pass")) != "True"]
    duration_cache: dict[str, float] = {}
    proposed_pack_counts = Counter(row.get("pack", "") for row in machine_all_pass_rows)
    exception_pack_counts = Counter(row.get("pack", "") for row in human_required_rows)
    proposed_asr_counts = Counter(row.get("asr_bucket", "") for row in machine_all_pass_rows)
    exception_asr_counts = Counter(row.get("asr_bucket", "") for row in human_required_rows)
    proposed_sample_hours = h(sum(audio_duration_sec(row, duration_cache) for row in machine_all_pass_rows) / 3600.0)
    exception_sample_hours = h(sum(audio_duration_sec(row, duration_cache) for row in human_required_rows) / 3600.0)

    frontier_rows = [
        {
            "frontier": "machine_proposed_keep",
            "rows": len(machine_all_pass_rows),
            "sample_hours": proposed_sample_hours,
            "represented_hours": h(float(hour_accounting["machine_all_pass_represented_hours"])),
            "counted_final_tts_base_hours": 0.0,
            "human_action": "audit_or_accept_machine_policy",
            "why_not_final": "policy/audit/final_packaging_not_closed",
        },
        {
            "frontier": "human_exception_required",
            "rows": len(human_required_rows),
            "sample_hours": exception_sample_hours,
            "represented_hours": h(float(hour_accounting["human_exception_represented_hours"])),
            "counted_final_tts_base_hours": 0.0,
            "human_action": "review_exception_rows_until_stop_go_rule",
            "why_not_final": "audio/text/speaker exceptions open",
        },
        {
            "frontier": "audio_clean_exception",
            "rows": int(audio_evidence["human_audio_clean_exception_rows"]),
            "sample_hours": "",
            "represented_hours": h(float(hour_accounting["audio_clean_exception_represented_hours"])),
            "counted_final_tts_base_hours": 0.0,
            "human_action": "listen_or_reject_audio_clean_exceptions",
            "why_not_final": "background_noise_or_audio_metric_uncertainty",
        },
        {
            "frontier": "secondary_noise_flagged",
            "rows": int(secondary_noise["secondary_proxy_flagged_rows"]),
            "sample_hours": "",
            "represented_hours": h(float(secondary_noise["secondary_proxy_flagged_represented_hours"])),
            "counted_final_tts_base_hours": 0.0,
            "human_action": "prioritize_noise_flagged_rows_in_audit",
            "why_not_final": "secondary_proxies_are_routing_signals_not_acceptance",
        },
    ]

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_machine_acceptance_frontier_not_acceptance",
        "rows": len(rows),
        "candidate_hours": h(float(stop_go_queue["candidate_hours"])),
        "accepted_clean_hours_now": h(float(hour_accounting["accepted_clean_hours_now"])),
        "target_hours": h(float(hour_accounting["target_hours"])),
        "base_gap_hours": h(float(stop_go_queue["base_gap_hours"])),
        "machine_proposed_keep_rows": len(machine_all_pass_rows),
        "machine_proposed_keep_sample_hours": proposed_sample_hours,
        "machine_proposed_keep_represented_hours": h(float(hour_accounting["machine_all_pass_represented_hours"])),
        "human_exception_rows": len(human_required_rows),
        "human_exception_sample_hours": exception_sample_hours,
        "human_exception_represented_hours": h(float(hour_accounting["human_exception_represented_hours"])),
        "audio_clean_exception_rows": int(audio_evidence["human_audio_clean_exception_rows"]),
        "audio_clean_exception_represented_hours": h(float(hour_accounting["audio_clean_exception_represented_hours"])),
        "secondary_noise_flagged_rows": int(secondary_noise["secondary_proxy_flagged_rows"]),
        "secondary_noise_flagged_represented_hours": h(float(secondary_noise["secondary_proxy_flagged_represented_hours"])),
        "exception_keep_needed_after_machine_proposed_hours": h(float(stop_go_queue["exception_keep_needed_after_machine_all_pass_hours"])),
        "success_stop_index_if_all_reviewed_keep": int(stop_go_queue["success_stop_index_if_all_reviewed_keep"]),
        "queue_review_fields_through_success_stop": int(stop_go_queue["queue_review_fields_through_success_stop"]),
        "fallback_trigger_index_if_all_reviewed_reject": int(stop_go_queue["fallback_trigger_index_if_all_reviewed_reject"]),
        "reject_budget_hours": h(float(stop_go_queue["reject_budget_hours"])),
        "machine_prefill_field_decisions": sum(prefill.get("field_pass_counts", {}).values()),
        "human_required_fields": int(prefill["human_required_fields"]),
        "counted_final_tts_base_hours": 0.0,
        "frontier_rows": frontier_rows,
        "machine_proposed_keep_pack_counts": dict(sorted(proposed_pack_counts.items())),
        "human_exception_pack_counts": dict(sorted(exception_pack_counts.items())),
        "machine_proposed_keep_asr_counts": dict(sorted(proposed_asr_counts.items())),
        "human_exception_asr_counts": dict(sorted(exception_asr_counts.items())),
        "automation_rule": (
            "Machine-proposed keep requires audio-clean pass, text-match pass, single-speaker pass, "
            "and no open TTS-suitability field. It remains a proposal until policy/audit/final packaging close."
        ),
        "holes": [
            "Classifier and proxy scores can miss subtle music beds, reverberation, overlap, or source artifacts.",
            "FastConformer text agreement is transcript evidence, not acoustic-clean proof.",
            "Represented hours are scaled from review samples, so final promotion still needs package-level accounting.",
            "No row is counted as final TTS base by this frontier artifact.",
        ],
        "out_tsv": str(args.out_tsv),
        "out_md": str(args.out_md),
        "source_artifacts": {
            "prefill": str(args.prefill),
            "prefill_tsv": str(args.prefill_tsv),
            "audio_evidence": str(args.audio_evidence),
            "background_noise": str(args.background_noise),
            "secondary_noise": str(args.secondary_noise),
            "hour_accounting": str(args.hour_accounting),
            "stop_go_queue": str(args.stop_go_queue),
        },
    }

    args.out_tsv.parent.mkdir(parents=True, exist_ok=True)
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(frontier_rows[0].keys()), delimiter="\t")
        writer.writeheader()
        writer.writerows(frontier_rows)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Machine Acceptance Frontier",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        f"Status: **{summary['status']}**. Candidate route: **{summary['candidate_hours']}h** over **{summary['rows']}** rows. Counted final TTS-base: **0.0h**.",
        f"Machine-proposed keep: **{summary['machine_proposed_keep_rows']}** rows / **{summary['machine_proposed_keep_represented_hours']}h** represented. Human exceptions: **{summary['human_exception_rows']}** rows / **{summary['human_exception_represented_hours']}h** represented.",
        f"After machine-proposed keep, the exception queue still needs **{summary['exception_keep_needed_after_machine_proposed_hours']}h** accepted represented hours. If all reviewed rows are kept in queue order, the success checkpoint is row **{summary['success_stop_index_if_all_reviewed_keep']}** with **{summary['queue_review_fields_through_success_stop']}** field decisions.",
        "",
        "## Frontier",
        "",
        *line_table(
            ["Frontier", "Rows", "Sample h", "Represented h", "Human action", "Why not final"],
            [
                [
                    row["frontier"],
                    row["rows"],
                    row["sample_hours"],
                    row["represented_hours"],
                    row["human_action"],
                    row["why_not_final"],
                ]
                for row in frontier_rows
            ],
        ),
        "",
        "## Holes",
        "",
        *[f"- {hole}" for hole in summary["holes"]],
        "",
        f"Frontier TSV: `{summary['out_tsv']}`",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)
    print(args.out_tsv)


if __name__ == "__main__":
    main()
