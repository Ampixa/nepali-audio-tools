#!/usr/bin/env python3
"""Merge machine-prefill proposals and human exception labels into pack exports."""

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
DEFAULT_PREFILL = CATALOG / "machine_label_prefill_plan_20260614.tsv"
DEFAULT_REVIEW_NOW = CATALOG / "low_risk_review_now_20260614.json"
DEFAULT_EXCEPTION_EXPORT = Path.home() / "Downloads" / "machine_prefill_low_risk_exceptions.labeled.tsv"
DEFAULT_OUT_DIR = CATALOG / "machine_prefill_low_risk_export_preview_20260614"
DEFAULT_OUT_JSON = CATALOG / "machine_prefill_exception_export_process_20260614.json"
DEFAULT_OUT_MD = CATALOG / "machine_prefill_exception_export_process_20260614.md"
LABEL_FIELDS = [
    "label_audio_clean",
    "label_text_match",
    "label_single_speaker",
    "label_speaker_suitable_tts",
    "notes",
]


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_tsv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        return list(reader.fieldnames or []), list(reader)


def write_tsv(path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def write_jsonl(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def row_key(row: dict[str, str]) -> tuple[str, str, str]:
    return (str(row.get("pack") or ""), str(row.get("id") or ""), str(row.get("row_index") or row.get("review_index") or ""))


def pack_row_key(pack: str, row: dict[str, str], row_index: int) -> tuple[str, str, str]:
    return (pack, str(row.get("id") or ""), str(row_index))


def human_fields(row: dict[str, str]) -> list[str]:
    return [field for field in str(row.get("human_required_fields") or "").split(",") if field]


def read_exception_rows(path: Path) -> tuple[list[str], list[dict[str, str]], bool]:
    if not path.exists():
        return [], [], False
    fields, rows = read_tsv(path)
    return fields, rows, True


def labels_for_jsonl(row: dict[str, str], fieldnames: list[str]) -> dict[str, str]:
    out = {"review_index": str(row.get("review_index") or ""), "id": str(row.get("id") or "")}
    for field in LABEL_FIELDS:
        if field in fieldnames:
            out[field] = str(row.get(field) or "")
    return out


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
    parser.add_argument("--review-now", type=Path, default=DEFAULT_REVIEW_NOW)
    parser.add_argument("--exception-export", type=Path, default=DEFAULT_EXCEPTION_EXPORT)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    parser.add_argument("--write-preview", action="store_true", help="Write reconstructed exports to the preview directory.")
    args = parser.parse_args()

    _prefill_fields, prefill_rows = read_tsv(args.prefill)
    _exception_fields, exception_rows, exception_exists = read_exception_rows(args.exception_export)
    review_now = read_json(args.review_now)

    prefill_by_key = {row_key(row): row for row in prefill_rows}
    exception_by_key = {row_key(row): row for row in exception_rows}
    duplicate_exception_keys = [
        key for key, count in Counter(row_key(row) for row in exception_rows).items() if count > 1
    ]

    pack_summaries: list[dict[str, Any]] = []
    total_missing_human_fields = 0
    total_missing_exception_rows = 0
    total_output_rows = 0
    total_rows_with_any_label = 0

    for pack in review_now.get("rows", []):
        pack_name = pack["name"]
        review_sheet = Path(pack["review_sheet"])
        fieldnames, sheet_rows = read_tsv(review_sheet)
        out_rows: list[dict[str, str]] = []
        missing_prefill_rows = 0
        missing_exception_rows = 0
        missing_human_fields = 0
        machine_filled_fields = 0
        human_filled_fields = 0

        for row_index, source_row in enumerate(sheet_rows, start=1):
            key = pack_row_key(pack_name, source_row, row_index)
            proposal = prefill_by_key.get(key)
            if proposal is None:
                missing_prefill_rows += 1
                continue
            exception = exception_by_key.get(key, {})
            out = dict(source_row)
            required = set(human_fields(proposal))
            if required and not exception:
                missing_exception_rows += 1
            for field in LABEL_FIELDS:
                if field not in fieldnames:
                    continue
                if field in required:
                    value = str(exception.get(field) or "")
                    if value:
                        human_filled_fields += 1
                    else:
                        missing_human_fields += 1
                    out[field] = value
                elif field == "notes":
                    out[field] = str(exception.get(field) or source_row.get(field) or "")
                elif proposal.get(field) == "pass":
                    out[field] = "pass"
                    machine_filled_fields += 1
                else:
                    out[field] = str(source_row.get(field) or "")
            out_rows.append(out)

        preview_export = args.out_dir / f"{pack_name}.machine_prefill_merged"
        canonical = Path(pack["expected_export"])
        if canonical.suffix.lower() == ".jsonl":
            preview_export = preview_export.with_suffix(".jsonl")
            if args.write_preview:
                write_jsonl(preview_export, [labels_for_jsonl(row, fieldnames) for row in out_rows])
        else:
            preview_export = preview_export.with_suffix(".tsv")
            if args.write_preview:
                write_tsv(preview_export, fieldnames, out_rows)

        rows_with_any_label = sum(
            any(str(row.get(field) or "").strip() for field in LABEL_FIELDS if field in fieldnames)
            for row in out_rows
        )
        total_missing_human_fields += missing_human_fields
        total_missing_exception_rows += missing_exception_rows
        total_output_rows += len(out_rows)
        total_rows_with_any_label += rows_with_any_label
        pack_summaries.append(
            {
                "pack": pack_name,
                "review_sheet": str(review_sheet),
                "canonical_expected_export": str(canonical),
                "preview_export": str(preview_export),
                "rows": len(sheet_rows),
                "output_rows": len(out_rows),
                "rows_with_any_label": rows_with_any_label,
                "missing_prefill_rows": missing_prefill_rows,
                "missing_exception_rows": missing_exception_rows,
                "missing_human_fields": missing_human_fields,
                "machine_filled_fields": machine_filled_fields,
                "human_filled_fields": human_filled_fields,
            }
        )

    if duplicate_exception_keys:
        status = "blocked_duplicate_exception_keys"
        next_action = "Remove duplicate rows from the exception export and rerun."
    elif not exception_exists:
        status = "waiting_for_exception_export"
        next_action = f"Export the exception review page to {args.exception_export.name}, then rerun."
    elif total_missing_exception_rows or total_missing_human_fields:
        status = "waiting_for_complete_exception_labels"
        next_action = "Fill all exception labels in the exported TSV, then rerun."
    else:
        status = "ready_preview_exports" if args.write_preview else "ready_to_write_preview"
        next_action = "Inspect preview exports, then use the explicit post-policy path to apply labels."

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "mode": "write_preview" if args.write_preview else "dry_run",
        "status": status,
        "source_prefill": str(args.prefill),
        "exception_export": str(args.exception_export),
        "exception_export_exists": exception_exists,
        "packs": pack_summaries,
        "pack_rows": len(pack_summaries),
        "input_prefill_rows": len(prefill_rows),
        "input_exception_rows": len(exception_rows),
        "output_rows": total_output_rows,
        "rows_with_any_label": total_rows_with_any_label,
        "missing_exception_rows": total_missing_exception_rows,
        "missing_human_fields": total_missing_human_fields,
        "duplicate_exception_keys": [
            {"pack": key[0], "id": key[1], "row_index": key[2]} for key in duplicate_exception_keys
        ],
        "preview_dir": str(args.out_dir),
        "next_action": next_action,
        "policy": "This writes preview exports only. Canonical application still requires explicit policy acceptance and the existing clean-hour accounting gates.",
        "source_artifacts": {
            "prefill": str(args.prefill),
            "review_now": str(args.review_now),
        },
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Machine-prefill exception export process",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        f"Status: **{summary['status']}**. Exception export exists: **{summary['exception_export_exists']}**. Output rows: **{summary['output_rows']}**. Rows with any label: **{summary['rows_with_any_label']}**.",
        f"Missing exception rows: **{summary['missing_exception_rows']}**. Missing human fields: **{summary['missing_human_fields']}**.",
        f"Next action: {summary['next_action']}",
        "",
        "## Packs",
        "",
        *line_table(
            [
                "Pack",
                "Rows",
                "Rows with labels",
                "Missing exception rows",
                "Missing human fields",
                "Preview export",
            ],
            [
                [
                    row["pack"],
                    f"{row['output_rows']} / {row['rows']}",
                    row["rows_with_any_label"],
                    row["missing_exception_rows"],
                    row["missing_human_fields"],
                    row["preview_export"],
                ]
                for row in pack_summaries
            ],
        ),
        "",
        f"Policy: {summary['policy']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)


if __name__ == "__main__":
    main()
