#!/usr/bin/env python3
"""Preview represented clean-hour yield after the staged single-human export exists."""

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
DEFAULT_PREFILL = CATALOG / "asr_assisted_machine_label_prefill_20260614.tsv"
DEFAULT_HOUR_ACCOUNTING = CATALOG / "asr_assisted_hour_accounting_preview_20260614.tsv"
DEFAULT_REVIEW_SEQUENCE = CATALOG / "single_human_review_sequence_20260614.json"
DEFAULT_STOP_GO_REVIEW = CATALOG / "single_human_stop_go_review_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "single_human_post_export_accounting_preview_20260614.json"
DEFAULT_OUT_MD = CATALOG / "single_human_post_export_accounting_preview_20260614.md"
DEFAULT_OUT_TSV = CATALOG / "single_human_post_export_accounting_preview_20260614.tsv"
ACCEPTED_CLEAN_HOURS = 758.2035
TARGET_HOURS = 1000.0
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


def key(row: dict[str, str]) -> tuple[str, str, str]:
    return (str(row.get("pack") or ""), str(row.get("row_index") or ""), str(row.get("id") or ""))


def human_fields(row: dict[str, str]) -> list[str]:
    return [field for field in str(row.get("human_required_fields") or "").split(",") if field]


def fnum(row: dict[str, str], field: str) -> float:
    value = str(row.get(field) or "").strip()
    return float(value) if value else 0.0


def label_pass(value: str) -> bool:
    return str(value).strip().lower() == "pass"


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


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--prefill", type=Path, default=DEFAULT_PREFILL)
    parser.add_argument("--hour-accounting", type=Path, default=DEFAULT_HOUR_ACCOUNTING)
    parser.add_argument("--review-sequence", type=Path, default=DEFAULT_REVIEW_SEQUENCE)
    parser.add_argument("--stop-go-review", type=Path, default=DEFAULT_STOP_GO_REVIEW)
    parser.add_argument("--exception-export", type=Path)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    review_sequence = read_json(args.review_sequence)
    stop_go_review = read_json(args.stop_go_review) if args.stop_go_review.exists() else {}
    preferred_export = Path(stop_go_review.get("expected_review_export") or review_sequence["expected_review_export"])
    staged_export = Path(review_sequence["expected_review_export"])
    exception_export = args.exception_export or preferred_export
    export_route = (
        "explicit"
        if args.exception_export
        else "stop_go_review"
        if stop_go_review.get("expected_review_export")
        else "staged_review"
    )
    prefill_rows = read_tsv(args.prefill)
    hour_rows = read_tsv(args.hour_accounting)
    hour_by_key = {key(row): row for row in hour_rows}
    export_exists = exception_export.exists()
    export_rows = read_tsv(exception_export) if export_exists else []
    export_by_key = {key(row): row for row in export_rows}
    duplicate_export_keys = [row_key for row_key, count in Counter(key(row) for row in export_rows).items() if count > 1]

    rows: list[dict[str, str]] = []
    missing_export_rows = 0
    missing_human_fields = 0
    missing_hour_rows = 0
    keep_hours = 0.0
    reject_hours = 0.0
    undecided_hours = 0.0
    hours_by_decision_reason = Counter()
    hours_by_pack: dict[str, Counter[str]] = defaultdict(Counter)
    rows_by_decision = Counter()

    for proposal in prefill_rows:
        row_key = key(proposal)
        hour_row = hour_by_key.get(row_key, {})
        represented_hours = fnum(hour_row, "represented_duration_hours") if hour_row else 0.0
        if not hour_row:
            missing_hour_rows += 1
        required = human_fields(proposal)
        export = export_by_key.get(row_key, {})
        if required and export_exists and not export:
            missing_export_rows += 1

        final_labels: dict[str, str] = {}
        missing_fields: list[str] = []
        failed_fields: list[str] = []
        for field in LABEL_FIELDS:
            if field in required:
                value = str(export.get(field) or "").strip() if export_exists else ""
                if not value:
                    missing_fields.append(field)
                final_labels[field] = value
            else:
                final_labels[field] = str(proposal.get(field) or "").strip()

        for field, value in final_labels.items():
            if value and not label_pass(value):
                failed_fields.append(field)
        missing_human_fields += len(missing_fields)

        if not export_exists:
            decision = "waiting_for_export"
            decision_reason = "exception_export_missing"
            undecided_hours += represented_hours
        elif duplicate_export_keys:
            decision = "blocked"
            decision_reason = "duplicate_export_keys"
            undecided_hours += represented_hours
        elif missing_fields:
            decision = "undecided"
            decision_reason = "missing_human_fields"
            undecided_hours += represented_hours
        elif failed_fields:
            decision = "reject"
            decision_reason = "failed_" + ",".join(failed_fields)
            reject_hours += represented_hours
        else:
            decision = "keep"
            decision_reason = "all_required_and_machine_prefill_pass"
            keep_hours += represented_hours

        rows_by_decision[decision] += 1
        hours_by_decision_reason[decision_reason] += represented_hours
        pack = proposal["pack"]
        hours_by_pack[pack]["represented_hours"] += represented_hours
        hours_by_pack[pack][decision] += represented_hours

        rows.append(
            {
                "pack": pack,
                "row_index": proposal["row_index"],
                "id": proposal["id"],
                "represented_duration_hours": f"{represented_hours:.9f}",
                "decision": decision,
                "decision_reason": decision_reason,
                "human_required_fields": proposal.get("human_required_fields", ""),
                "missing_human_fields": ",".join(missing_fields),
                "failed_fields": ",".join(failed_fields),
                "asr_bucket": proposal.get("asr_bucket", ""),
                "label_audio_clean": final_labels.get("label_audio_clean", ""),
                "label_text_match": final_labels.get("label_text_match", ""),
                "label_single_speaker": final_labels.get("label_single_speaker", ""),
                "label_speaker_suitable_tts": final_labels.get("label_speaker_suitable_tts", ""),
            }
        )

    preview_total_if_keep_only = ACCEPTED_CLEAN_HOURS + keep_hours
    if duplicate_export_keys:
        status = "blocked_duplicate_export_keys"
        next_action = "Remove duplicate rows from the staged export and rerun this preview."
    elif not export_exists:
        status = "waiting_for_single_human_export"
        next_action = f"Complete the single-human stop/go review and export {exception_export}."
    elif missing_export_rows or missing_human_fields:
        status = "waiting_for_complete_staged_labels"
        next_action = "Fill every required staged-review label, then rerun this preview."
    else:
        status = "ready_post_export_preview_not_counted"
        next_action = "Use this preview for the acceptance decision, then run packaging/final gate checks before counting hours."

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": status,
        "accepted_clean_hours_now": ACCEPTED_CLEAN_HOURS,
        "target_hours": TARGET_HOURS,
        "exception_export": str(exception_export),
        "export_route": export_route,
        "preferred_stop_go_export": str(preferred_export),
        "legacy_staged_export": str(staged_export),
        "exception_export_exists": export_exists,
        "input_prefill_rows": len(prefill_rows),
        "input_export_rows": len(export_rows),
        "output_rows": len(rows),
        "missing_hour_rows": missing_hour_rows,
        "missing_export_rows": missing_export_rows,
        "missing_human_fields": missing_human_fields,
        "duplicate_export_keys": [
            {"pack": row_key[0], "row_index": row_key[1], "id": row_key[2]} for row_key in duplicate_export_keys
        ],
        "keep_rows": rows_by_decision["keep"],
        "reject_rows": rows_by_decision["reject"],
        "undecided_rows": rows_by_decision["undecided"] + rows_by_decision["waiting_for_export"] + rows_by_decision["blocked"],
        "keep_represented_hours": hours(keep_hours),
        "reject_represented_hours": hours(reject_hours),
        "undecided_represented_hours": hours(undecided_hours),
        "preview_total_if_keep_only": round(preview_total_if_keep_only, 6),
        "surplus_if_keep_only": round(preview_total_if_keep_only - TARGET_HOURS, 6),
        "reaches_target_if_keep_only": preview_total_if_keep_only >= TARGET_HOURS,
        "decision_reason_represented_hours": {
            reason: hours(value) for reason, value in sorted(hours_by_decision_reason.items())
        },
        "packs": [
            {
                "pack": pack,
                "represented_hours": hours(counts["represented_hours"]),
                "keep_represented_hours": hours(counts["keep"]),
                "reject_represented_hours": hours(counts["reject"]),
                "undecided_represented_hours": hours(
                    counts["undecided"] + counts["waiting_for_export"] + counts["blocked"]
                ),
            }
            for pack, counts in sorted(hours_by_pack.items())
        ],
        "out_tsv": str(args.out_tsv),
        "next_action": next_action,
        "policy": "Post-export preview only. Keep hours are not counted until final acceptance, dedupe/package, and release-marker gates pass.",
        "source_artifacts": {
            "prefill": str(args.prefill),
            "hour_accounting": str(args.hour_accounting),
            "review_sequence": str(args.review_sequence),
            "stop_go_review": str(args.stop_go_review),
        },
    }

    args.out_tsv.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "pack",
        "row_index",
        "id",
        "represented_duration_hours",
        "decision",
        "decision_reason",
        "human_required_fields",
        "missing_human_fields",
        "failed_fields",
        "asr_bucket",
        "label_audio_clean",
        "label_text_match",
        "label_single_speaker",
        "label_speaker_suitable_tts",
    ]
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Single-human post-export accounting preview",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        f"Status: **{summary['status']}**. Export exists: **{summary['exception_export_exists']}**. Input export rows: **{summary['input_export_rows']}**.",
        f"Keep preview: **{summary['keep_represented_hours']}h** / **{summary['keep_rows']}** rows. Reject preview: **{summary['reject_represented_hours']}h** / **{summary['reject_rows']}** rows. Undecided: **{summary['undecided_represented_hours']}h** / **{summary['undecided_rows']}** rows.",
        f"Total if keep-only accepted: **{summary['preview_total_if_keep_only']}h**. Surplus vs 1000h: **{summary['surplus_if_keep_only']}h**. Reaches target: **{summary['reaches_target_if_keep_only']}**.",
        f"Missing export rows: **{summary['missing_export_rows']}**. Missing human fields: **{summary['missing_human_fields']}**. Duplicate export keys: **{len(summary['duplicate_export_keys'])}**.",
        f"Next action: {summary['next_action']}",
        "",
        "## Packs",
        "",
        *line_table(
            ["Pack", "Represented h", "Keep h", "Reject h", "Undecided h"],
            [
                [
                    row["pack"],
                    row["represented_hours"],
                    row["keep_represented_hours"],
                    row["reject_represented_hours"],
                    row["undecided_represented_hours"],
                ]
                for row in summary["packs"]
            ],
        ),
        "",
        "## Decision Reasons",
        "",
        *line_table(
            ["Reason", "Represented h"],
            [[reason, value] for reason, value in summary["decision_reason_represented_hours"].items()],
        ),
        "",
        f"Preview TSV: `{summary['out_tsv']}`",
        "",
        f"Policy: {summary['policy']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)
    print(args.out_tsv)


if __name__ == "__main__":
    main()
