#!/usr/bin/env python3
"""Apply exported listening-review labels back to a review-sheet TSV."""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any


LABEL_FIELDS = [
    "label_audio_clean",
    "label_text_match",
    "label_single_speaker",
    "label_speaker_suitable_tts",
    "notes",
]


def read_tsv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        return list(reader.fieldnames or []), list(reader)


def write_tsv(path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, delimiter="\t", fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def read_labels(path: Path) -> list[dict[str, Any]]:
    if path.suffix.lower() == ".jsonl":
        return read_jsonl(path)
    _fields, rows = read_tsv(path)
    return rows


def key_for(row: dict[str, Any]) -> tuple[str, str]:
    return (str(row.get("review_index") or ""), str(row.get("id") or ""))


def has_any_label(row: dict[str, Any]) -> bool:
    return any(str(row.get(field) or "").strip() for field in LABEL_FIELDS)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--review-sheet", required=True, type=Path, help="Existing review_sheet.tsv to update.")
    parser.add_argument("--labels", required=True, type=Path, help="Exported TSV or JSONL labels from the review UI.")
    parser.add_argument("--out-json", type=Path, help="Write an apply summary JSON.")
    parser.add_argument("--write", action="store_true", help="Write updates. Default is dry-run.")
    args = parser.parse_args()

    fieldnames, sheet_rows = read_tsv(args.review_sheet)
    missing_fields = [field for field in LABEL_FIELDS if field not in fieldnames and field != "label_speaker_suitable_tts"]
    if missing_fields:
        raise SystemExit(f"review sheet missing required label fields: {missing_fields}")
    updatable_fields = [field for field in LABEL_FIELDS if field in fieldnames]

    label_rows = read_labels(args.labels)
    labeled_rows = [row for row in label_rows if has_any_label(row)]
    sheet_by_key = {key_for(row): row for row in sheet_rows}

    changed_rows = 0
    changed_cells = 0
    missing: list[dict[str, str]] = []
    duplicate_counts = Counter(key_for(row) for row in label_rows)
    duplicate_keys = [key for key, count in duplicate_counts.items() if count > 1]

    for label_row in labeled_rows:
        key = key_for(label_row)
        target = sheet_by_key.get(key)
        if target is None:
            missing.append({"review_index": key[0], "id": key[1]})
            continue
        row_changed = False
        for field in updatable_fields:
            value = str(label_row.get(field) or "")
            if target.get(field, "") != value:
                target[field] = value
                changed_cells += 1
                row_changed = True
        if row_changed:
            changed_rows += 1

    if args.write and changed_rows:
        write_tsv(args.review_sheet, fieldnames, sheet_rows)

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "mode": "write" if args.write else "dry_run",
        "review_sheet": str(args.review_sheet),
        "labels": str(args.labels),
        "review_sheet_rows": len(sheet_rows),
        "exported_label_rows": len(label_rows),
        "exported_rows_with_any_label": len(labeled_rows),
        "rows_to_update": changed_rows,
        "cells_to_update": changed_cells,
        "missing_label_rows": missing,
        "duplicate_label_keys": [{"review_index": key[0], "id": key[1]} for key in duplicate_keys],
        "updated_fields": updatable_fields,
    }
    text = json.dumps(summary, ensure_ascii=False, indent=2) + "\n"
    if args.out_json:
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_text(text, encoding="utf-8")
    print(text, end="")
    if missing or duplicate_keys:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
