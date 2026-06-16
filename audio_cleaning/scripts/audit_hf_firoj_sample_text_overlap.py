#!/usr/bin/env python3
"""Exact local text-overlap audit for the Firoj decoded duration sample."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_SAMPLE_JSON = CATALOG / "hf_firoj_nepali_asr_whisper_duration_sample_20260614.json"
DEFAULT_SAMPLE_ROWS = CATALOG / "hf_firoj_nepali_asr_whisper_duration_sample_rows_20260614.tsv"
DEFAULT_OUT_JSON = CATALOG / "hf_firoj_nepali_asr_whisper_sample_text_overlap_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "hf_firoj_nepali_asr_whisper_sample_text_overlap_rows_20260614.tsv"
TEXT_FIELDS = {
    "text",
    "sentence",
    "transcription",
    "reference_text",
    "reference_text_raw",
    "source_reference_text_raw",
    "normalized",
    "verbatim",
    "utt",
    "caption",
}


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", value or "")).strip()


def text_hash(value: str) -> str:
    normalized = normalize_text(value)
    if not normalized:
        return ""
    return hashlib.sha1(normalized.encode("utf-8")).hexdigest()


def collect_reference_text_hashes(root: Path) -> set[str]:
    hashes: set[str] = set()

    def add_from_mapping(mapping: dict[str, Any]) -> None:
        for field in TEXT_FIELDS:
            value = mapping.get(field)
            if isinstance(value, str):
                digest = text_hash(value)
                if digest:
                    hashes.add(digest)

    for path in root.rglob("*"):
        if path.suffix not in {".json", ".jsonl", ".tsv", ".csv"}:
            continue
        if path.name.startswith("hf_firoj_nepali_asr_whisper"):
            continue
        try:
            if path.stat().st_size > 250_000_000:
                continue
            if path.suffix == ".jsonl":
                with path.open("r", encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            item = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if isinstance(item, dict):
                            add_from_mapping(item)
            elif path.suffix == ".json":
                try:
                    item = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
                except json.JSONDecodeError:
                    continue
                stack = [item]
                while stack:
                    current = stack.pop()
                    if isinstance(current, dict):
                        add_from_mapping(current)
                        stack.extend(current.values())
                    elif isinstance(current, list):
                        stack.extend(current)
            else:
                with path.open("r", encoding="utf-8", errors="ignore", newline="") as f:
                    delimiter = "\t" if path.suffix == ".tsv" else ","
                    reader = csv.DictReader(f, delimiter=delimiter)
                    for row in reader:
                        add_from_mapping(row)
        except OSError:
            continue
    return hashes


def clean_cell(value: Any) -> str:
    if value is None:
        return ""
    return str(value)


def write_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = [
        "repo_id",
        "parquet_file",
        "row_group",
        "utt_id",
        "duration_sec",
        "sentence_norm_sha1",
        "local_catalog_text_overlap",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows([{field: clean_cell(row.get(field)) for field in fields} for row in rows])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sample-json", type=Path, default=DEFAULT_SAMPLE_JSON)
    parser.add_argument("--sample-rows", type=Path, default=DEFAULT_SAMPLE_ROWS)
    parser.add_argument("--overlap-root", type=Path, default=CATALOG)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    sample = read_json(args.sample_json)
    rows = read_tsv(args.sample_rows)
    reference_hashes = collect_reference_text_hashes(args.overlap_root)
    for row in rows:
        digest = row.get("sentence_norm_sha1") or ""
        row["local_catalog_text_overlap"] = bool(digest and digest in reference_hashes)

    overlap_rows = [row for row in rows if row["local_catalog_text_overlap"]]
    sample_duration_hours = round(sum(float(row.get("duration_sec") or 0.0) for row in rows) / 3600.0, 6)
    overlap_hours = round(sum(float(row.get("duration_sec") or 0.0) for row in overlap_rows) / 3600.0, 6)
    overlap_rate_rows = len(overlap_rows) / len(rows) if rows else 0.0
    overlap_rate_hours = overlap_hours / sample_duration_hours if sample_duration_hours else 0.0
    estimated_duration_hours = float(sample["estimated_duration_hours"])
    estimated_fresh_hours_by_row_rate = round(estimated_duration_hours * (1.0 - overlap_rate_rows), 6)
    estimated_fresh_hours_by_hour_rate = round(estimated_duration_hours * (1.0 - overlap_rate_hours), 6)
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_sample_json": str(args.sample_json),
        "source_sample_rows": str(args.sample_rows),
        "repo_id": sample["repo_id"],
        "reference_text_hashes": len(reference_hashes),
        "sample_rows": len(rows),
        "sample_duration_hours": sample_duration_hours,
        "local_catalog_exact_text_overlap_rows": len(overlap_rows),
        "local_catalog_exact_text_overlap_hours": overlap_hours,
        "local_catalog_exact_text_overlap_row_rate": round(overlap_rate_rows, 6),
        "local_catalog_exact_text_overlap_hour_rate": round(overlap_rate_hours, 6),
        "estimated_duration_hours": estimated_duration_hours,
        "estimated_locally_fresh_hours_by_row_rate": estimated_fresh_hours_by_row_rate,
        "estimated_locally_fresh_hours_by_hour_rate": estimated_fresh_hours_by_hour_rate,
        "out_tsv": str(args.out_tsv),
        "counted_clean_hours": 0.0,
        "status": "sample_text_overlap_estimated_not_counted",
        "counting_rule": "Firoj local-fresh estimates count 0 clean hours until full text/PCM dedupe, source/license review, random listening, and final packaging pass.",
        "known_holes": [
            "Overlap is exact normalized text on the decoded sample only.",
            "The estimate does not replace full-corpus text dedupe or exact PCM dedupe.",
            "No listening labels or final package exist for this candidate.",
        ],
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, rows)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
