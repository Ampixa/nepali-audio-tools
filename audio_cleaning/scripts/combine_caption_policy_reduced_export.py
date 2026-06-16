#!/usr/bin/env python3
"""Combine caption-policy reduced labels with seeded text-match pass rows."""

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
DEFAULT_REDUCED_REVIEW = CATALOG / "caption_policy_reduced_stop_go_review_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "caption_policy_reduced_export_combine_20260614.json"
DEFAULT_OUT_MD = CATALOG / "caption_policy_reduced_export_combine_20260614.md"
LABEL_FIELDS = [
    "label_audio_clean",
    "label_text_match",
    "label_single_speaker",
    "label_speaker_suitable_tts",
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


def key(row: dict[str, str]) -> tuple[str, str, str]:
    return (str(row.get("pack") or ""), str(row.get("id") or ""), str(row.get("row_index") or ""))


def human_fields(row: dict[str, str]) -> list[str]:
    return [field for field in str(row.get("human_required_fields") or "").split(",") if field]


def required_filled(row: dict[str, str]) -> tuple[list[str], list[str]]:
    required = human_fields(row)
    missing = [field for field in required if not str(row.get(field) or "").strip()]
    return required, missing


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
    parser.add_argument("--reduced-review", type=Path, default=DEFAULT_REDUCED_REVIEW)
    parser.add_argument("--reduced-export", type=Path)
    parser.add_argument("--seed-tsv", type=Path)
    parser.add_argument("--combined-export", type=Path)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    reduced_review = read_json(args.reduced_review)
    reduced_export = args.reduced_export or Path(reduced_review["expected_reduced_export"])
    seed_tsv = args.seed_tsv or Path(reduced_review["waived_seed_tsv"])
    combined_export = args.combined_export or Path(reduced_review["combined_exception_export_target"])
    reduced_export_exists = reduced_export.exists()

    seed_fields, seed_rows = read_tsv(seed_tsv)
    export_fields, export_rows = read_tsv(reduced_export) if reduced_export_exists else ([], [])
    seed_keys = Counter(key(row) for row in seed_rows)
    export_keys = Counter(key(row) for row in export_rows)
    duplicate_seed_keys = [row_key for row_key, count in seed_keys.items() if count > 1]
    duplicate_export_keys = [row_key for row_key, count in export_keys.items() if count > 1]
    overlapping_keys = sorted(set(seed_keys).intersection(export_keys))

    missing_required_fields = 0
    export_rows_with_missing_required = 0
    for row in export_rows:
        _required, missing = required_filled(row)
        if missing:
            export_rows_with_missing_required += 1
            missing_required_fields += len(missing)

    combined_rows: list[dict[str, str]] = []
    combined_fields = list(dict.fromkeys(seed_fields + export_fields))
    if reduced_export_exists and not duplicate_seed_keys and not duplicate_export_keys and not overlapping_keys:
        combined_rows = seed_rows + export_rows
        write_tsv(combined_export, combined_fields, combined_rows)

    if duplicate_seed_keys or duplicate_export_keys:
        status = "blocked_duplicate_keys"
        next_action = "Remove duplicate pack/id/row_index keys before combining."
    elif overlapping_keys:
        status = "blocked_seed_export_overlap"
        next_action = "Reduced export overlaps text-match seed rows; inspect policy split before combining."
    elif not reduced_export_exists:
        status = "waiting_for_reduced_export"
        next_action = f"Export reduced review labels to {reduced_export}, then rerun."
    elif missing_required_fields:
        status = "waiting_for_complete_reduced_labels"
        next_action = "Fill all required reduced-review labels before using the combined exception export."
    else:
        status = "combined_export_ready"
        next_action = (
            "Feed the combined exception export to process_machine_prefill_exception_export.py "
            "with --prefill audio_cleaning/catalog/asr_assisted_machine_label_prefill_20260614.tsv."
        )

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": status,
        "policy_name": reduced_review["policy_name"],
        "reduced_export": str(reduced_export),
        "reduced_export_exists": reduced_export_exists,
        "seed_tsv": str(seed_tsv),
        "seed_rows": len(seed_rows),
        "reduced_export_rows": len(export_rows),
        "expected_reduced_rows": reduced_review["reduced_review_rows"],
        "combined_export": str(combined_export),
        "combined_export_exists": combined_export.exists(),
        "combined_rows": len(combined_rows),
        "expected_combined_rows": reduced_review["source_rows"],
        "duplicate_seed_keys": [
            {"pack": row_key[0], "id": row_key[1], "row_index": row_key[2]} for row_key in duplicate_seed_keys
        ],
        "duplicate_export_keys": [
            {"pack": row_key[0], "id": row_key[1], "row_index": row_key[2]} for row_key in duplicate_export_keys
        ],
        "overlapping_seed_export_keys": [
            {"pack": row_key[0], "id": row_key[1], "row_index": row_key[2]} for row_key in overlapping_keys[:20]
        ],
        "export_rows_with_missing_required": export_rows_with_missing_required,
        "missing_required_fields": missing_required_fields,
        "next_action": next_action,
        "policy": "Policy-optional combine step only. It does not count hours and is valid only if stable/source captions are explicitly accepted as text-match evidence.",
        "source_artifacts": {
            "reduced_review": str(args.reduced_review),
            "seed_tsv": str(seed_tsv),
            "reduced_export": str(reduced_export),
        },
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Caption-policy reduced export combine",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        (
            f"Status: **{summary['status']}**. Reduced export exists: **{summary['reduced_export_exists']}**. "
            f"Seed rows: **{summary['seed_rows']}**. Reduced export rows: **{summary['reduced_export_rows']}**. "
            f"Combined rows: **{summary['combined_rows']} / {summary['expected_combined_rows']}**."
        ),
        f"Next action: {summary['next_action']}",
        "",
        "## Files",
        "",
        *line_table(
            ["Item", "Path"],
            [
                ["reduced export", summary["reduced_export"]],
                ["text-match seed TSV", summary["seed_tsv"]],
                ["combined export", summary["combined_export"]],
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
