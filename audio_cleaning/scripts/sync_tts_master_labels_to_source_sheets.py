#!/usr/bin/env python3
"""Propagate filled labels from the TTS master review queue to source sheets."""

from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_MASTER = CATALOG / "tts_listening_master_queue_20260613.tsv"
DEFAULT_OUT = CATALOG / "tts_master_label_sync_summary_20260613.json"
LABEL_FIELDS = ["label_audio_clean", "label_text_match", "label_single_speaker", "notes"]


def read_tsv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        return list(reader.fieldnames or []), list(reader)


def write_tsv(path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, delimiter="\t", fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def has_any_label(row: dict[str, str]) -> bool:
    return any((row.get(field) or "").strip() for field in LABEL_FIELDS)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--master", type=Path, default=DEFAULT_MASTER)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--write", action="store_true", help="Write updates to source review sheets. Default is dry-run.")
    args = parser.parse_args()

    _master_fields, master_rows = read_tsv(args.master)
    labeled_master_rows = [row for row in master_rows if has_any_label(row)]
    by_sheet: dict[Path, list[dict[str, str]]] = defaultdict(list)
    for row in labeled_master_rows:
        by_sheet[Path(row["source_review_sheet"])].append(row)

    sheet_summaries: list[dict[str, Any]] = []
    total_updates = 0
    errors: list[str] = []

    for sheet_path, updates in sorted(by_sheet.items(), key=lambda item: str(item[0])):
        fieldnames, source_rows = read_tsv(sheet_path)
        row_map = {(row.get("review_index") or "", row.get("id") or ""): row for row in source_rows}
        sheet_updates = 0
        sheet_errors: list[str] = []

        for master_row in updates:
            key = (master_row.get("source_review_index") or "", master_row.get("source_row_id") or "")
            source_row = row_map.get(key)
            if source_row is None:
                sheet_errors.append(
                    f"{master_row.get('master_review_id')}: missing source row review_index={key[0]} id={key[1]}"
                )
                continue

            changed = False
            for field in LABEL_FIELDS:
                if field not in fieldnames:
                    sheet_errors.append(f"{master_row.get('master_review_id')}: source sheet missing {field}")
                    continue
                new_value = master_row.get(field) or ""
                if source_row.get(field, "") != new_value:
                    source_row[field] = new_value
                    changed = True
            if changed:
                sheet_updates += 1

        if sheet_updates and args.write:
            write_tsv(sheet_path, fieldnames, source_rows)

        total_updates += sheet_updates
        errors.extend(f"{sheet_path}: {error}" for error in sheet_errors)
        sheet_summaries.append(
            {
                "source_review_sheet": str(sheet_path),
                "labeled_master_rows": len(updates),
                "rows_to_update": sheet_updates,
                "errors": sheet_errors,
            }
        )

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "mode": "write" if args.write else "dry_run",
        "master": str(args.master),
        "master_rows": len(master_rows),
        "labeled_master_rows": len(labeled_master_rows),
        "source_sheets_touched": len(by_sheet),
        "rows_to_update": total_updates,
        "errors": errors,
        "sheets": sheet_summaries,
        "usage_note": "Fill labels in the master TSV, run this script first as dry-run, then rerun with --write and refresh reports.",
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
