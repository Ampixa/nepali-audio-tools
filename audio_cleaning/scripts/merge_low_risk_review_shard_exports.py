#!/usr/bin/env python3
"""Merge optional low-risk shard exports into the canonical expected exports."""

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
DEFAULT_SHARDS = CATALOG / "low_risk_review_shards_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "low_risk_review_shard_merge_20260614.json"
DEFAULT_OUT_MD = CATALOG / "low_risk_review_shard_merge_20260614.md"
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
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def key(row: dict[str, Any]) -> tuple[str, str]:
    return (str(row.get("review_index") or ""), str(row.get("id") or ""))


def has_any_label(row: dict[str, Any]) -> bool:
    return any(str(row.get(field) or "").strip() for field in LABEL_FIELDS)


def row_for_jsonl(row: dict[str, str]) -> dict[str, str]:
    out = {"review_index": str(row.get("review_index") or ""), "id": str(row.get("id") or "")}
    for field in LABEL_FIELDS:
        if field in row:
            out[field] = str(row.get(field) or "")
    return out


def merge_pack(pack: dict[str, Any], *, write: bool) -> dict[str, Any]:
    exports = [Path(shard["expected_shard_export"]) for shard in pack["shards"]]
    missing_exports = [str(path) for path in exports if not path.exists()]
    fieldnames: list[str] = []
    rows: list[dict[str, str]] = []
    if not missing_exports:
        for path in exports:
            shard_fields, shard_rows = read_tsv(path)
            if not fieldnames:
                fieldnames = shard_fields
            rows.extend(shard_rows)
    duplicate_keys = [item for item, count in Counter(key(row) for row in rows).items() if count > 1]
    labeled_rows = [row for row in rows if has_any_label(row)]
    canonical = Path(pack["canonical_expected_export"])
    status = "ready_to_merge"
    if missing_exports:
        status = "waiting_for_shard_exports"
    elif duplicate_keys:
        status = "duplicate_label_keys"
    elif len(rows) != int(pack["rows"]):
        status = "row_count_mismatch"
    if write and status == "ready_to_merge":
        canonical.parent.mkdir(parents=True, exist_ok=True)
        if canonical.suffix.lower() == ".jsonl":
            with canonical.open("w", encoding="utf-8") as f:
                for row in rows:
                    f.write(json.dumps(row_for_jsonl(row), ensure_ascii=False) + "\n")
        else:
            write_tsv(canonical, fieldnames, rows)
    return {
        "pack": pack["name"],
        "status": status,
        "canonical_expected_export": str(canonical),
        "canonical_exists": canonical.exists(),
        "shard_exports": len(exports),
        "missing_shard_exports": len(missing_exports),
        "missing_shard_export_sample": missing_exports[:10],
        "merged_rows": len(rows),
        "rows_expected": int(pack["rows"]),
        "rows_with_any_label": len(labeled_rows),
        "duplicate_label_keys": [{"review_index": item[0], "id": item[1]} for item in duplicate_keys],
    }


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
    parser.add_argument("--shards", type=Path, default=DEFAULT_SHARDS)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()

    shards = read_json(args.shards)
    rows = [merge_pack(pack, write=args.write) for pack in shards["packs"]]
    ready = [row for row in rows if row["status"] == "ready_to_merge"]
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "mode": "write" if args.write else "dry_run",
        "status": "ready_to_apply" if len(ready) == len(rows) else "waiting_for_shard_exports",
        "pack_rows": len(rows),
        "ready_pack_rows": len(ready),
        "missing_shard_exports": sum(row["missing_shard_exports"] for row in rows),
        "merged_rows": sum(row["merged_rows"] for row in rows),
        "rows_with_any_label": sum(row["rows_with_any_label"] for row in rows),
        "rows": rows,
        "source_artifacts": {"shards": str(args.shards)},
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Low-risk shard merge",
        "",
        f"Status: **{summary['status']}**. Ready packs: **{summary['ready_pack_rows']} / {summary['pack_rows']}**. Missing shard exports: **{summary['missing_shard_exports']}**.",
        "",
        *line_table(
            ["Pack", "Status", "Merged rows", "Rows with labels", "Missing shard exports", "Canonical export"],
            [
                [
                    row["pack"],
                    row["status"],
                    f"{row['merged_rows']} / {row['rows_expected']}",
                    row["rows_with_any_label"],
                    row["missing_shard_exports"],
                    row["canonical_expected_export"],
                ]
                for row in rows
            ],
        ),
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)


if __name__ == "__main__":
    main()
