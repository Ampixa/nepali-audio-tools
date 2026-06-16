#!/usr/bin/env python3
"""Track partial stop/go review progress against the 1000h clean-audio target."""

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
DEFAULT_HOUR_ACCOUNTING_TSV = CATALOG / "asr_assisted_hour_accounting_preview_20260614.tsv"
DEFAULT_HOUR_ACCOUNTING_JSON = CATALOG / "asr_assisted_hour_accounting_preview_20260614.json"
DEFAULT_STOP_GO_REVIEW = CATALOG / "single_human_stop_go_review_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "single_human_stop_go_progress_20260614.json"
DEFAULT_OUT_MD = CATALOG / "single_human_stop_go_progress_20260614.md"
DEFAULT_OUT_TSV = CATALOG / "single_human_stop_go_progress_20260614.tsv"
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
    parser.add_argument("--prefill", type=Path, default=DEFAULT_PREFILL)
    parser.add_argument("--hour-accounting-tsv", type=Path, default=DEFAULT_HOUR_ACCOUNTING_TSV)
    parser.add_argument("--hour-accounting-json", type=Path, default=DEFAULT_HOUR_ACCOUNTING_JSON)
    parser.add_argument("--stop-go-review", type=Path, default=DEFAULT_STOP_GO_REVIEW)
    parser.add_argument("--exception-export", type=Path)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    prefill_rows = read_tsv(args.prefill)
    hour_rows = read_tsv(args.hour_accounting_tsv)
    hour_accounting = read_json(args.hour_accounting_json)
    stop_go_review = read_json(args.stop_go_review)
    exception_export = args.exception_export or Path(stop_go_review["expected_review_export"])
    export_exists = exception_export.exists()
    export_rows = read_tsv(exception_export) if export_exists else []

    hour_by_key = {key(row): row for row in hour_rows}
    export_by_key = {key(row): row for row in export_rows}
    duplicate_export_keys = [row_key for row_key, count in Counter(key(row) for row in export_rows).items() if count > 1]

    machine_all_pass_hours = float(hour_accounting["machine_all_pass_represented_hours"])
    base_gap_hours = float(hour_accounting["target_hours"]) - float(hour_accounting["accepted_clean_hours_now"])
    exception_keep_needed = float(hour_accounting["gap_if_machine_all_pass_only"])
    reject_budget_hours = float(hour_accounting["surplus_if_all_keep"])

    keep_exception_hours = 0.0
    reject_exception_hours = 0.0
    partial_exception_hours = 0.0
    untouched_exception_hours = 0.0
    missing_human_fields = 0
    filled_human_fields = 0
    rows_by_decision = Counter()
    hours_by_decision = Counter()
    rows_by_pack: dict[str, Counter[str]] = defaultdict(Counter)
    detail_rows: list[dict[str, str]] = []

    for proposal in prefill_rows:
        row_key = key(proposal)
        hour_row = hour_by_key.get(row_key, {})
        represented_hours = fnum(hour_row, "represented_duration_hours") if hour_row else 0.0
        required = human_fields(proposal)
        export = export_by_key.get(row_key, {})
        missing_fields = []
        filled_fields = []
        failed_fields = []
        for field in required:
            value = str(export.get(field) or "").strip() if export_exists else ""
            if value:
                filled_fields.append(field)
                if not label_pass(value):
                    failed_fields.append(field)
            else:
                missing_fields.append(field)

        filled_human_fields += len(filled_fields)
        missing_human_fields += len(missing_fields)

        if not required:
            decision = "machine_all_pass"
            decision_reason = "no_human_fields_required"
        elif not export_exists or not export:
            decision = "untouched"
            decision_reason = "export_missing" if not export_exists else "row_not_exported"
            untouched_exception_hours += represented_hours
        elif missing_fields:
            decision = "partial"
            decision_reason = "some_required_fields_missing"
            partial_exception_hours += represented_hours
        elif failed_fields:
            decision = "reject"
            decision_reason = "failed_" + ",".join(failed_fields)
            reject_exception_hours += represented_hours
        else:
            decision = "keep"
            decision_reason = "all_required_fields_pass"
            keep_exception_hours += represented_hours

        rows_by_decision[decision] += 1
        hours_by_decision[decision] += represented_hours
        rows_by_pack[proposal["pack"]][decision] += 1
        rows_by_pack[proposal["pack"]]["represented_hours"] += represented_hours
        detail_rows.append(
            {
                "pack": proposal["pack"],
                "row_index": proposal["row_index"],
                "id": proposal["id"],
                "represented_duration_hours": f"{represented_hours:.9f}",
                "decision": decision,
                "decision_reason": decision_reason,
                "required_fields": ",".join(required),
                "filled_human_fields": ",".join(filled_fields),
                "missing_human_fields": ",".join(missing_fields),
                "failed_fields": ",".join(failed_fields),
                "asr_bucket": proposal.get("asr_bucket", ""),
            }
        )

    current_total_if_counted = float(hour_accounting["accepted_clean_hours_now"]) + machine_all_pass_hours + keep_exception_hours
    success_reached = keep_exception_hours >= exception_keep_needed
    fallback_required_now = reject_exception_hours > reject_budget_hours
    keep_exception_hours_remaining = max(0.0, exception_keep_needed - keep_exception_hours)
    reject_budget_remaining = reject_budget_hours - reject_exception_hours

    if duplicate_export_keys:
        status = "blocked_duplicate_export_keys"
        next_action = "Remove duplicate rows from the stop/go export before interpreting progress."
    elif not export_exists:
        status = "waiting_for_single_human_export"
        next_action = f"Export partial or complete labels from {stop_go_review['review_html']} to {exception_export}."
    elif fallback_required_now:
        status = "fallback_required_by_current_rejects"
        next_action = "Size fallback hours before spending more review time on this route."
    elif success_reached:
        status = "target_reached_pending_packaging"
        next_action = "Run full post-export accounting, packaging, and final acceptance gates before counting hours."
    else:
        status = "in_progress"
        next_action = "Continue reviewing in stop/go order; rerun this monitor after the next export."

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": status,
        "exception_export": str(exception_export),
        "exception_export_exists": export_exists,
        "input_export_rows": len(export_rows),
        "duplicate_export_keys": [
            {"pack": row_key[0], "row_index": row_key[1], "id": row_key[2]} for row_key in duplicate_export_keys
        ],
        "accepted_clean_hours_now": hour_accounting["accepted_clean_hours_now"],
        "target_hours": hour_accounting["target_hours"],
        "base_gap_hours": h(base_gap_hours),
        "machine_all_pass_represented_hours": h(machine_all_pass_hours),
        "exception_keep_needed_after_machine_all_pass_hours": h(exception_keep_needed),
        "keep_exception_represented_hours": h(keep_exception_hours),
        "reject_exception_represented_hours": h(reject_exception_hours),
        "partial_exception_represented_hours": h(partial_exception_hours),
        "untouched_exception_represented_hours": h(untouched_exception_hours),
        "keep_exception_hours_remaining_to_target": h(keep_exception_hours_remaining),
        "reject_budget_hours": h(reject_budget_hours),
        "reject_budget_hours_remaining": h(reject_budget_remaining),
        "fallback_required_now": fallback_required_now,
        "success_reached_before_packaging": success_reached,
        "current_total_if_counted": h(current_total_if_counted),
        "current_surplus_if_counted": h(current_total_if_counted - float(hour_accounting["target_hours"])),
        "filled_human_fields": filled_human_fields,
        "missing_human_fields": missing_human_fields,
        "rows_by_decision": dict(rows_by_decision),
        "hours_by_decision": {decision: h(value) for decision, value in sorted(hours_by_decision.items())},
        "packs": [
            {"pack": pack, **dict(counts)}
            for pack, counts in sorted(rows_by_pack.items())
        ],
        "out_tsv": str(args.out_tsv),
        "next_action": next_action,
        "policy": "Live progress only. No hours count until post-export accounting, packaging, final gates, and release markers pass.",
        "source_artifacts": {
            "prefill": str(args.prefill),
            "hour_accounting_tsv": str(args.hour_accounting_tsv),
            "hour_accounting_json": str(args.hour_accounting_json),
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
        "required_fields",
        "filled_human_fields",
        "missing_human_fields",
        "failed_fields",
        "asr_bucket",
    ]
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows(detail_rows)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Single-human stop/go progress",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        f"Status: **{summary['status']}**. Export exists: **{summary['exception_export_exists']}**. Export rows: **{summary['input_export_rows']}**.",
        f"Machine all-pass represented hours: **{summary['machine_all_pass_represented_hours']}h**. Exception keep needed: **{summary['exception_keep_needed_after_machine_all_pass_hours']}h**.",
        f"Current exception keep: **{summary['keep_exception_represented_hours']}h**. Exception keep remaining: **{summary['keep_exception_hours_remaining_to_target']}h**.",
        f"Current exception reject: **{summary['reject_exception_represented_hours']}h**. Reject budget remaining: **{summary['reject_budget_hours_remaining']}h**.",
        f"Current total if counted: **{summary['current_total_if_counted']}h**. Success reached before packaging: **{summary['success_reached_before_packaging']}**. Fallback required now: **{summary['fallback_required_now']}**.",
        f"Human fields filled: **{summary['filled_human_fields']}**. Missing human fields: **{summary['missing_human_fields']}**.",
        f"Next action: {summary['next_action']}",
        "",
        "## Decisions",
        "",
        *line_table(
            ["Decision", "Rows", "Represented h"],
            [
                [decision, summary["rows_by_decision"].get(decision, 0), summary["hours_by_decision"].get(decision, 0)]
                for decision in ["machine_all_pass", "keep", "reject", "partial", "untouched"]
            ],
        ),
        "",
        f"Progress TSV: `{summary['out_tsv']}`",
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
