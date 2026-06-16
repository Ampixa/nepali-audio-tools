#!/usr/bin/env python3
"""Summarize the remaining single-human decisions after machine prefill."""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_STAGED_REVIEW = CATALOG / "single_human_review_sequence_20260614" / "single_human_staged_review_sheet.tsv"
DEFAULT_ASR_PREFILL = CATALOG / "asr_assisted_machine_label_prefill_20260614.json"
DEFAULT_HOUR_ACCOUNTING = CATALOG / "asr_assisted_hour_accounting_preview_20260614.json"
DEFAULT_BACKGROUND = CATALOG / "background_noise_automation_coverage_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "single_human_residual_decision_packet_20260614.json"
DEFAULT_OUT_MD = CATALOG / "single_human_residual_decision_packet_20260614.md"
DEFAULT_OUT_TSV = CATALOG / "single_human_residual_decision_packet_20260614.tsv"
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


def fnum(row: dict[str, str], field: str) -> float:
    value = str(row.get(field) or "").strip()
    return float(value) if value else 0.0


def hours(value: float) -> float:
    return round(value, 6)


def line_table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def reason_for(field: str, row: dict[str, str]) -> str:
    if field == "label_text_match":
        bucket = row.get("asr_bucket") or "manual_text_check"
        if bucket == "machine_fail_text_mismatch":
            return "asr_fail_text_mismatch_policy_or_listen"
        if bucket == "uncertain_human_text_check":
            return "asr_uncertain_text_match_listen"
        return bucket
    if field == "label_audio_clean":
        return row.get("audio_reason") or "audio_threshold_exception"
    if field == "label_speaker_suitable_tts":
        return "tts_speaker_suitability_human_judgment"
    return "manual_review"


def recommendation_for(field: str, reason: str) -> str:
    if field == "label_text_match" and reason == "asr_fail_text_mismatch_policy_or_listen":
        return "Prioritize only enough high-impact rows to preserve the 1000h route; otherwise trigger fallback hours."
    if field == "label_text_match":
        return "Listen/check transcript only where ASR is uncertain; generated caption stability is not enough by itself."
    if field == "label_audio_clean":
        return "Use listening confirmation because AST/SNR/level gates flagged threshold risk."
    if field == "label_speaker_suitable_tts":
        return "Human judgment remains required; do not auto-pass speaker suitability from single-speaker metadata alone."
    return "Manual decision required."


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--staged-review", type=Path, default=DEFAULT_STAGED_REVIEW)
    parser.add_argument("--asr-prefill", type=Path, default=DEFAULT_ASR_PREFILL)
    parser.add_argument("--hour-accounting", type=Path, default=DEFAULT_HOUR_ACCOUNTING)
    parser.add_argument("--background", type=Path, default=DEFAULT_BACKGROUND)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    rows = read_tsv(args.staged_review)
    asr_prefill = read_json(args.asr_prefill)
    hour_accounting = read_json(args.hour_accounting)
    background = read_json(args.background)
    total_possible_field_decisions = int(asr_prefill["rows"]) * len(LABEL_FIELDS)
    machine_prefilled_field_decisions = sum(int(value) for value in asr_prefill["field_pass_counts"].values())
    policy_unset_field_decisions = total_possible_field_decisions - machine_prefilled_field_decisions - int(asr_prefill["human_required_fields"])
    machine_prefilled_pct = round((machine_prefilled_field_decisions / total_possible_field_decisions) * 100.0, 3)

    field_counts = Counter()
    field_hours = Counter()
    stage_counts: dict[str, Counter[str]] = defaultdict(Counter)
    stage_hours: dict[str, Counter[str]] = defaultdict(Counter)
    reason_counts: dict[str, Counter[str]] = defaultdict(Counter)
    reason_hours: dict[str, Counter[str]] = defaultdict(Counter)
    combo_counts = Counter()
    detail_rows: list[dict[str, Any]] = []

    for row in rows:
        open_fields = human_fields(row)
        combo_counts[",".join(open_fields)] += 1
        represented_hours = fnum(row, "represented_duration_hours")
        for field in open_fields:
            reason = reason_for(field, row)
            field_counts[field] += 1
            field_hours[field] += represented_hours
            stage_counts[row["stage"]][field] += 1
            stage_hours[row["stage"]][field] += represented_hours
            reason_counts[field][reason] += 1
            reason_hours[field][reason] += represented_hours
            detail_rows.append(
                {
                    "stage": row["stage"],
                    "sequence_index": row["sequence_index"],
                    "field": field,
                    "reason": reason,
                    "represented_duration_hours": f"{represented_hours:.9f}",
                    "pack": row["pack"],
                    "row_index": row["row_index"],
                    "id": row["id"],
                    "asr_bucket": row.get("asr_bucket", ""),
                    "asr_cer": row.get("asr_cer", ""),
                    "audio_reason": row.get("audio_reason", ""),
                    "recommendation": recommendation_for(field, reason),
                }
            )

    residual_groups = []
    for field in LABEL_FIELDS:
        for reason, count in sorted(reason_counts[field].items()):
            residual_groups.append(
                {
                    "field": field,
                    "reason": reason,
                    "open_decisions": count,
                    "represented_hours_touched": hours(reason_hours[field][reason]),
                    "recommendation": recommendation_for(field, reason),
                }
            )

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_residual_decision_packet",
        "review_rows": len(rows),
        "open_field_decisions": sum(field_counts.values()),
        "machine_prefilled_field_decisions": machine_prefilled_field_decisions,
        "total_possible_field_decisions": total_possible_field_decisions,
        "machine_prefilled_field_decision_pct": machine_prefilled_pct,
        "policy_unset_field_decisions": policy_unset_field_decisions,
        "represented_candidate_hours": hour_accounting["represented_candidate_hours"],
        "stage_1_open_decisions": sum(stage_counts["stage_1_asr_fail_priority_salvage"].values()),
        "stage_2_open_decisions": sum(stage_counts["stage_2_remaining_exception_queue"].values()),
        "field_counts": dict(field_counts),
        "field_represented_hours_touched": {field: hours(value) for field, value in sorted(field_hours.items())},
        "stage_field_counts": {stage: dict(counts) for stage, counts in sorted(stage_counts.items())},
        "stage_field_represented_hours_touched": {
            stage: {field: hours(value) for field, value in sorted(counts.items())}
            for stage, counts in sorted(stage_hours.items())
        },
        "open_field_combinations": dict(combo_counts),
        "residual_groups": residual_groups,
        "background_noise_machine_pass_hours": background["machine_audio_clean_pass_represented_hours"],
        "background_noise_human_exception_hours": background["human_audio_clean_exception_represented_hours"],
        "irreducible_holes": [
            "ASR/CER can route transcript risk, but ASR-fail and uncertain rows still require either listening policy or fallback hours.",
            "AST/SNR/level gates can identify background-noise risk, but threshold exceptions still need listening confirmation for TTS-base acceptance.",
            "TTS speaker suitability is a perceptual/training-fit judgment and remains human-only in this packet.",
        ],
        "out_tsv": str(args.out_tsv),
        "source_artifacts": {
            "staged_review": str(args.staged_review),
            "asr_prefill": str(args.asr_prefill),
            "hour_accounting": str(args.hour_accounting),
            "background": str(args.background),
        },
    }

    fields = [
        "stage",
        "sequence_index",
        "field",
        "reason",
        "represented_duration_hours",
        "pack",
        "row_index",
        "id",
        "asr_bucket",
        "asr_cer",
        "audio_reason",
        "recommendation",
    ]
    args.out_tsv.parent.mkdir(parents=True, exist_ok=True)
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows(detail_rows)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Single-human residual decision packet",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        f"Status: **{summary['status']}**. Review rows: **{summary['review_rows']}**. Open field decisions: **{summary['open_field_decisions']}**.",
        f"Machine-prefilled fields: **{summary['machine_prefilled_field_decisions']} / {summary['total_possible_field_decisions']}** (**{summary['machine_prefilled_field_decision_pct']}%**). Policy-unset/not-auto-accepted fields: **{summary['policy_unset_field_decisions']}**.",
        f"Stage 1 open decisions: **{summary['stage_1_open_decisions']}**. Stage 2 open decisions: **{summary['stage_2_open_decisions']}**.",
        "",
        "## Field Counts",
        "",
        *line_table(
            ["Field", "Open decisions", "Represented h touched"],
            [
                [field, field_counts[field], summary["field_represented_hours_touched"].get(field, 0)]
                for field in sorted(field_counts)
            ],
        ),
        "",
        "## Residual Groups",
        "",
        *line_table(
            ["Field", "Reason", "Decisions", "Represented h touched", "Recommendation"],
            [
                [
                    row["field"],
                    row["reason"],
                    row["open_decisions"],
                    row["represented_hours_touched"],
                    row["recommendation"],
                ]
                for row in residual_groups
            ],
        ),
        "",
        "## Irreducible Holes",
        "",
        *[f"- {hole}" for hole in summary["irreducible_holes"]],
        "",
        f"Detail TSV: `{summary['out_tsv']}`",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)
    print(args.out_tsv)


if __name__ == "__main__":
    main()
