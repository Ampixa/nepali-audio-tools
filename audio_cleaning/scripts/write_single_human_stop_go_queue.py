#!/usr/bin/env python3
"""Build a stop/go queue for the single-human clean-audio review."""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_STAGED_REVIEW = CATALOG / "single_human_review_sequence_20260614" / "single_human_staged_review_sheet.tsv"
DEFAULT_SHORTFALL_PLAN = CATALOG / "low_risk_yield_shortfall_fallback_plan_20260614.json"
DEFAULT_RESIDUAL_PACKET = CATALOG / "single_human_residual_decision_packet_20260614.json"
DEFAULT_HOUR_ACCOUNTING = CATALOG / "asr_assisted_hour_accounting_preview_20260614.json"
DEFAULT_SECONDARY_NOISE_PROXY = CATALOG / "secondary_noise_proxy_audit_20260614.tsv"
DEFAULT_OUT_JSON = CATALOG / "single_human_stop_go_queue_20260614.json"
DEFAULT_OUT_MD = CATALOG / "single_human_stop_go_queue_20260614.md"
DEFAULT_OUT_TSV = CATALOG / "single_human_stop_go_queue_20260614.tsv"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def fnum(row: dict[str, str], field: str) -> float:
    value = str(row.get(field) or "").strip()
    return float(value) if value else 0.0


def key(row: dict[str, str]) -> tuple[str, str, str]:
    return (str(row.get("pack") or ""), str(row.get("row_index") or ""), str(row.get("id") or ""))


def human_fields(row: dict[str, str]) -> list[str]:
    return [field for field in str(row.get("human_required_fields") or "").split(",") if field]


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


def risk_bucket(row: dict[str, str]) -> str:
    fields = set(human_fields(row))
    if row.get("stage") == "stage_1_asr_fail_priority_salvage":
        return "asr_fail_priority"
    if "label_speaker_suitable_tts" in fields:
        return "speaker_suitability_audio_risk"
    if "label_audio_clean" in fields and "label_text_match" in fields:
        return "audio_and_text_risk"
    if "label_audio_clean" in fields:
        return "audio_risk"
    if row.get("asr_bucket") == "machine_fail_text_mismatch":
        return "asr_fail_text_risk"
    if "label_text_match" in fields:
        return "asr_uncertain_text_risk"
    return "manual_risk"


def sort_key(row: dict[str, str]) -> tuple[int, int, float, float]:
    stage_rank = 0 if row.get("stage") == "stage_1_asr_fail_priority_salvage" else 1
    fields = human_fields(row)
    field_count = max(1, len(fields))
    represented_hours = fnum(row, "represented_duration_hours")
    efficiency = represented_hours / field_count
    return (stage_rank, -len(fields), -efficiency, -represented_hours)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--staged-review", type=Path, default=DEFAULT_STAGED_REVIEW)
    parser.add_argument("--shortfall-plan", type=Path, default=DEFAULT_SHORTFALL_PLAN)
    parser.add_argument("--residual-packet", type=Path, default=DEFAULT_RESIDUAL_PACKET)
    parser.add_argument("--hour-accounting", type=Path, default=DEFAULT_HOUR_ACCOUNTING)
    parser.add_argument("--secondary-noise-proxy", type=Path, default=DEFAULT_SECONDARY_NOISE_PROXY)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    rows = read_tsv(args.staged_review)
    shortfall = read_json(args.shortfall_plan)
    residual = read_json(args.residual_packet)
    hour_accounting = read_json(args.hour_accounting)
    secondary_by_key = {key(row): row for row in read_tsv(args.secondary_noise_proxy)} if args.secondary_noise_proxy.exists() else {}

    base_gap_hours = float(shortfall["base_gap_hours"])
    reject_budget_hours = float(shortfall["all_keep_surplus_hours"])
    candidate_hours = float(shortfall["combined_low_risk_candidate_hours"])
    required_keep_pct = float(shortfall["required_low_risk_keep_pct"])
    machine_all_pass_hours = float(hour_accounting["machine_all_pass_represented_hours"])
    exception_keep_needed_hours = max(0.0, base_gap_hours - machine_all_pass_hours)

    ordered = sorted(rows, key=sort_key)
    out_rows: list[dict[str, Any]] = []
    cumulative_reviewed = 0.0
    cumulative_fields = 0
    stage_counts = Counter()
    risk_counts = Counter()
    secondary_counts = Counter()
    secondary_flag_counts = Counter()
    secondary_flagged_hours = 0.0
    secondary_machine_pass_flagged_hours = 0.0
    secondary_exception_flagged_hours = 0.0
    success_stop_index = 0
    fallback_trigger_index = 0

    for idx, row in enumerate(ordered, start=1):
        represented_hours = fnum(row, "represented_duration_hours")
        fields = human_fields(row)
        field_count = len(fields)
        secondary = secondary_by_key.get(key(row), {})
        secondary_bucket = secondary.get("secondary_noise_bucket", "")
        secondary_flags = secondary.get("secondary_noise_flags", "")
        secondary_flag_list = [flag for flag in secondary_flags.split(",") if flag]
        cumulative_reviewed += represented_hours
        cumulative_fields += field_count
        if not success_stop_index and cumulative_reviewed >= exception_keep_needed_hours:
            success_stop_index = idx
        if not fallback_trigger_index and cumulative_reviewed > reject_budget_hours:
            fallback_trigger_index = idx
        bucket = risk_bucket(row)
        stage_counts[row["stage"]] += 1
        risk_counts[bucket] += 1
        if secondary_bucket:
            secondary_counts[secondary_bucket] += 1
        if secondary_flag_list:
            secondary_flagged_hours += represented_hours
            if row.get("audio_bucket") == "machine_audio_clean_pass":
                secondary_machine_pass_flagged_hours += represented_hours
            else:
                secondary_exception_flagged_hours += represented_hours
            for flag in secondary_flag_list:
                secondary_flag_counts[flag] += 1
        out_rows.append(
            {
                "queue_rank": idx,
                "stage": row["stage"],
                "sequence_index": row["sequence_index"],
                "risk_bucket": bucket,
                "represented_duration_hours": f"{represented_hours:.9f}",
                "cumulative_if_all_reviewed_keep_hours": f"{cumulative_reviewed:.9f}",
                "cumulative_if_all_reviewed_reject_hours": f"{cumulative_reviewed:.9f}",
                "success_if_keep_through_here": cumulative_reviewed >= base_gap_hours,
                "fallback_if_reject_through_here": cumulative_reviewed > reject_budget_hours,
                "human_required_field_count": field_count,
                "human_required_fields": ",".join(fields),
                "hours_per_field": f"{(represented_hours / max(1, field_count)):.9f}",
                "pack": row["pack"],
                "row_index": row["row_index"],
                "id": row["id"],
                "asr_bucket": row.get("asr_bucket", ""),
                "asr_cer": row.get("asr_cer", ""),
                "audio_reason": row.get("audio_reason", ""),
                "secondary_noise_bucket": secondary_bucket,
                "secondary_noise_flags": secondary_flags,
                "secondary_noise_flag_count": len(secondary_flag_list),
                "audio_file": row.get("audio_file", ""),
                "text": row.get("text", ""),
            }
        )

    success_stop_hours = fnum(out_rows[success_stop_index - 1], "cumulative_if_all_reviewed_keep_hours") if success_stop_index else 0.0
    fallback_trigger_hours = (
        fnum(out_rows[fallback_trigger_index - 1], "cumulative_if_all_reviewed_reject_hours")
        if fallback_trigger_index
        else 0.0
    )
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_stop_go_queue",
        "review_rows": len(rows),
        "open_field_decisions": residual["open_field_decisions"],
        "candidate_hours": h(candidate_hours),
        "base_gap_hours": h(base_gap_hours),
        "machine_all_pass_represented_hours": h(machine_all_pass_hours),
        "exception_keep_needed_after_machine_all_pass_hours": h(exception_keep_needed_hours),
        "reject_budget_hours": h(reject_budget_hours),
        "required_keep_pct": h(required_keep_pct),
        "success_stop_index_if_all_reviewed_keep": success_stop_index,
        "success_stop_cumulative_keep_hours": h(success_stop_hours),
        "fallback_trigger_index_if_all_reviewed_reject": fallback_trigger_index,
        "fallback_trigger_cumulative_reject_hours": h(fallback_trigger_hours),
        "queue_review_fields_through_success_stop": sum(
            int(row["human_required_field_count"]) for row in out_rows[:success_stop_index]
        )
        if success_stop_index
        else 0,
        "stage_counts": dict(stage_counts),
        "risk_bucket_counts": dict(risk_counts),
        "secondary_noise_proxy_counts": dict(secondary_counts),
        "secondary_noise_flag_counts": dict(secondary_flag_counts),
        "secondary_noise_flagged_represented_hours": h(secondary_flagged_hours),
        "secondary_noise_machine_pass_flagged_represented_hours": h(secondary_machine_pass_flagged_hours),
        "secondary_noise_exception_flagged_represented_hours": h(secondary_exception_flagged_hours),
        "first_20_rows": out_rows[:20],
        "out_tsv": str(args.out_tsv),
        "stop_go_rules": [
            f"If machine all-pass hours plus accepted exception-review hours reach {h(base_gap_hours)}h, the current route can cross 1000h before reviewing every remaining row.",
            f"With {h(machine_all_pass_hours)}h machine-all-pass represented hours, the exception-review queue needs {h(exception_keep_needed_hours)}h accepted represented hours.",
            f"If rejected represented hours exceed {h(reject_budget_hours)}h, the current low-risk-only route cannot reach 1000h and fallback sizing should start.",
            "A row is still only countable after final label export, accounting, packaging, and acceptance gates pass.",
        ],
        "source_artifacts": {
            "staged_review": str(args.staged_review),
            "shortfall_plan": str(args.shortfall_plan),
            "residual_packet": str(args.residual_packet),
            "hour_accounting": str(args.hour_accounting),
            "secondary_noise_proxy": str(args.secondary_noise_proxy),
        },
    }

    fields = [
        "queue_rank",
        "stage",
        "sequence_index",
        "risk_bucket",
        "represented_duration_hours",
        "cumulative_if_all_reviewed_keep_hours",
        "cumulative_if_all_reviewed_reject_hours",
        "success_if_keep_through_here",
        "fallback_if_reject_through_here",
        "human_required_field_count",
        "human_required_fields",
        "hours_per_field",
        "pack",
        "row_index",
        "id",
        "asr_bucket",
        "asr_cer",
        "audio_reason",
        "secondary_noise_bucket",
        "secondary_noise_flags",
        "secondary_noise_flag_count",
        "audio_file",
        "text",
    ]
    args.out_tsv.parent.mkdir(parents=True, exist_ok=True)
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows(out_rows)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Single-human stop/go queue",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        f"Status: **{summary['status']}**. Review rows: **{summary['review_rows']}**. Open field decisions: **{summary['open_field_decisions']}**.",
        f"Candidate hours: **{summary['candidate_hours']}h**. Base gap: **{summary['base_gap_hours']}h**. Machine all-pass represented hours: **{summary['machine_all_pass_represented_hours']}h**. Exception-review keep needed: **{summary['exception_keep_needed_after_machine_all_pass_hours']}h**. Reject budget: **{summary['reject_budget_hours']}h**. Required keep rate: **{summary['required_keep_pct']}%**.",
        f"If every reviewed row is kept in queue order, the success checkpoint appears at row **{summary['success_stop_index_if_all_reviewed_keep']}** with **{summary['success_stop_cumulative_keep_hours']}h** cumulative represented keep and **{summary['queue_review_fields_through_success_stop']}** field decisions.",
        f"If every reviewed row is rejected in queue order, fallback would be triggered by row **{summary['fallback_trigger_index_if_all_reviewed_reject']}** with **{summary['fallback_trigger_cumulative_reject_hours']}h** rejected.",
        "",
        "## Stop/Go Rules",
        "",
        *[f"- {rule}" for rule in summary["stop_go_rules"]],
        "",
        "## Stage Counts",
        "",
        *line_table(["Stage", "Rows"], [[stage, count] for stage, count in sorted(stage_counts.items())]),
        "",
        "## Risk Buckets",
        "",
        *line_table(["Risk bucket", "Rows"], [[bucket, count] for bucket, count in sorted(risk_counts.items())]),
        "",
        "## Secondary Noise Proxy",
        "",
        *line_table(["Proxy bucket", "Rows"], [[bucket, count] for bucket, count in sorted(secondary_counts.items())]),
        "",
        *line_table(["Flag", "Rows"], [[flag, count] for flag, count in sorted(secondary_flag_counts.items())]),
        "",
        "## First 20 Rows",
        "",
        *line_table(
            ["Rank", "Stage", "Risk", "Rep h", "Fields", "Cumulative h", "ID"],
            [
                [
                    row["queue_rank"],
                    row["stage"],
                    row["risk_bucket"],
                    row["represented_duration_hours"],
                    row["human_required_field_count"],
                    row["cumulative_if_all_reviewed_keep_hours"],
                    row["id"],
                ]
                for row in out_rows[:20]
            ],
        ),
        "",
        f"Queue TSV: `{summary['out_tsv']}`",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)
    print(args.out_tsv)


if __name__ == "__main__":
    main()
