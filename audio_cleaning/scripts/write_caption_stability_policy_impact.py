#!/usr/bin/env python3
"""Estimate the impact of accepting stable captions as text-match evidence."""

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
DEFAULT_QUEUE_TSV = CATALOG / "single_human_stop_go_queue_20260614.tsv"
DEFAULT_QUEUE_JSON = CATALOG / "single_human_stop_go_queue_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "caption_stability_policy_impact_20260614.json"
DEFAULT_OUT_MD = CATALOG / "caption_stability_policy_impact_20260614.md"
DEFAULT_OUT_TSV = CATALOG / "caption_stability_policy_impact_20260614.tsv"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def fields(row: dict[str, str]) -> set[str]:
    return {field for field in str(row.get("human_required_fields") or "").split(",") if field}


def fnum(row: dict[str, str], field: str) -> float:
    value = str(row.get(field) or "").strip()
    return float(value) if value else 0.0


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


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--queue-tsv", type=Path, default=DEFAULT_QUEUE_TSV)
    parser.add_argument("--queue-json", type=Path, default=DEFAULT_QUEUE_JSON)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    rows = read_tsv(args.queue_tsv)
    queue = read_json(args.queue_json)

    text_only_rows: list[dict[str, str]] = []
    remaining_rows: list[dict[str, str]] = []
    combination_counts = Counter()
    combination_hours = Counter()
    remaining_field_counts = Counter()
    remaining_field_hours = Counter()
    detail_rows: list[dict[str, Any]] = []

    for row in rows:
        row_fields = fields(row)
        represented_hours = fnum(row, "represented_duration_hours")
        combo_key = ",".join(sorted(row_fields))
        combination_counts[combo_key] += 1
        combination_hours[combo_key] += represented_hours
        after_waiver = row_fields - {"label_text_match"}

        if row_fields == {"label_text_match"}:
            text_only_rows.append(row)
            disposition = "caption_policy_would_waive_text_only_review"
        elif after_waiver:
            remaining_rows.append(row)
            disposition = "still_needs_audio_or_tts_speaker_review"
            for field in after_waiver:
                remaining_field_counts[field] += 1
                remaining_field_hours[field] += represented_hours
        else:
            disposition = "already_machine_all_pass_or_no_fields"

        detail_rows.append(
            {
                "queue_rank": row["queue_rank"],
                "pack": row["pack"],
                "row_index": row["row_index"],
                "id": row["id"],
                "represented_duration_hours": row["represented_duration_hours"],
                "original_required_fields": ",".join(sorted(row_fields)),
                "required_fields_after_caption_policy": ",".join(sorted(after_waiver)),
                "policy_disposition": disposition,
                "asr_bucket": row.get("asr_bucket", ""),
                "asr_cer": row.get("asr_cer", ""),
                "secondary_noise_bucket": row.get("secondary_noise_bucket", ""),
                "secondary_noise_flags": row.get("secondary_noise_flags", ""),
            }
        )

    waived_text_only_hours = sum(fnum(row, "represented_duration_hours") for row in text_only_rows)
    remaining_review_hours = sum(fnum(row, "represented_duration_hours") for row in remaining_rows)
    machine_all_pass_hours = float(queue["machine_all_pass_represented_hours"])
    original_keep_needed = float(queue["exception_keep_needed_after_machine_all_pass_hours"])
    keep_needed_after_caption_policy = max(0.0, original_keep_needed - waived_text_only_hours)
    cumulative_remaining_keep = 0.0
    cumulative_remaining_fields = 0
    success_stop_remaining_index = None
    success_stop_original_queue_rank = None
    success_stop_remaining_hours = 0.0

    for index, row in enumerate(remaining_rows, 1):
        row_fields = fields(row) - {"label_text_match"}
        cumulative_remaining_keep += fnum(row, "represented_duration_hours")
        cumulative_remaining_fields += len(row_fields)
        if cumulative_remaining_keep >= keep_needed_after_caption_policy:
            success_stop_remaining_index = index
            success_stop_original_queue_rank = int(row["queue_rank"])
            success_stop_remaining_hours = cumulative_remaining_keep
            break

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "policy_impact_only_not_applied",
        "policy_name": "stable_caption_text_match_waiver",
        "review_rows_before_policy": len(rows),
        "open_field_decisions_before_policy": queue["open_field_decisions"],
        "text_match_fields_before_policy": sum(1 for row in rows if "label_text_match" in fields(row)),
        "text_only_rows_waivable_if_policy_accepted": len(text_only_rows),
        "text_only_represented_hours_waivable_if_policy_accepted": h(waived_text_only_hours),
        "remaining_review_rows_after_policy": len(remaining_rows),
        "remaining_field_decisions_after_policy": sum(remaining_field_counts.values()),
        "remaining_represented_hours_after_policy": h(remaining_review_hours),
        "machine_all_pass_represented_hours_before_policy": h(machine_all_pass_hours),
        "machine_or_policy_pass_hours_after_caption_policy": h(machine_all_pass_hours + waived_text_only_hours),
        "exception_keep_needed_before_policy_hours": h(original_keep_needed),
        "exception_keep_needed_after_caption_policy_hours": h(keep_needed_after_caption_policy),
        "reject_budget_hours": queue["reject_budget_hours"],
        "success_stop_remaining_index_if_all_reviewed_keep": success_stop_remaining_index,
        "success_stop_original_queue_rank_if_all_reviewed_keep": success_stop_original_queue_rank,
        "success_stop_remaining_cumulative_keep_hours": h(success_stop_remaining_hours),
        "success_stop_remaining_field_decisions": cumulative_remaining_fields,
        "required_field_counts_after_policy": dict(remaining_field_counts),
        "required_field_represented_hours_after_policy": {
            field: h(value) for field, value in sorted(remaining_field_hours.items())
        },
        "original_field_combination_counts": dict(combination_counts),
        "original_field_combination_hours": {field: h(value) for field, value in sorted(combination_hours.items())},
        "policy_holes": [
            "Caption stability can only waive text-match review if the source-caption policy is explicitly accepted.",
            "Caption stability does not prove waveform cleanliness, lack of background noise, single-speaker quality, or TTS speaker suitability.",
            "Rows with audio-clean or TTS-speaker fields still need review or a separate accepted machine-audio policy.",
            "This artifact changes no labels and counts no hours.",
        ],
        "out_tsv": str(args.out_tsv),
        "source_artifacts": {
            "queue_tsv": str(args.queue_tsv),
            "queue_json": str(args.queue_json),
        },
    }

    fields_out = [
        "queue_rank",
        "pack",
        "row_index",
        "id",
        "represented_duration_hours",
        "original_required_fields",
        "required_fields_after_caption_policy",
        "policy_disposition",
        "asr_bucket",
        "asr_cer",
        "secondary_noise_bucket",
        "secondary_noise_flags",
    ]
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields_out, delimiter="\t")
        writer.writeheader()
        writer.writerows(detail_rows)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Caption-stability policy impact",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        (
            f"Status: **{summary['status']}**. This is not applied and counts **0h**. "
            "It only quantifies what would happen if stable/source captions are accepted as text-match evidence."
        ),
        "",
        (
            f"Before policy: **{summary['review_rows_before_policy']}** rows / "
            f"**{summary['open_field_decisions_before_policy']}** fields."
        ),
        (
            f"Waivable text-only review: **{summary['text_only_rows_waivable_if_policy_accepted']}** rows / "
            f"**{summary['text_only_represented_hours_waivable_if_policy_accepted']}h**."
        ),
        (
            f"Remaining review after policy: **{summary['remaining_review_rows_after_policy']}** rows / "
            f"**{summary['remaining_field_decisions_after_policy']}** fields / "
            f"**{summary['remaining_represented_hours_after_policy']}h**."
        ),
        (
            f"Exception keep needed falls from **{summary['exception_keep_needed_before_policy_hours']}h** to "
            f"**{summary['exception_keep_needed_after_caption_policy_hours']}h** after counting text-only rows as policy-pass."
        ),
        (
            f"If every remaining reviewed row is kept in order, the new success checkpoint is remaining row "
            f"**{summary['success_stop_remaining_index_if_all_reviewed_keep']}** "
            f"(original queue rank **{summary['success_stop_original_queue_rank_if_all_reviewed_keep']}**) "
            f"after **{summary['success_stop_remaining_field_decisions']}** fields."
        ),
        "",
        "## Remaining required fields",
        "",
        *line_table(
            ["Field", "Rows", "Represented h touched"],
            [
                [field, summary["required_field_counts_after_policy"][field], f"{hours}h"]
                for field, hours in summary["required_field_represented_hours_after_policy"].items()
            ],
        ),
        "",
        "## Holes",
        "",
        "- Caption stability can waive only text-match review, and only after explicit source-caption policy acceptance.",
        "- It does not prove clean waveform quality, background-noise absence, single-speaker quality, or TTS speaker suitability.",
        "- This audit does not modify labels, packaging, acceptance, or counted hours.",
        "",
        f"Detail TSV: `{args.out_tsv}`",
    ]
    args.out_md.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
