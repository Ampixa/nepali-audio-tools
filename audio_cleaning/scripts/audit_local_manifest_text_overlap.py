#!/usr/bin/env python3
"""Audit exact normalized-text overlap for a local JSONL manifest."""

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
DEFAULT_OVERLAP_ROOT = CATALOG
DEFAULT_OUT_JSON = CATALOG / "local_manifest_text_overlap_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "local_manifest_text_overlap_rows_20260614.tsv"
TEXT_FIELDS = [
    "text",
    "sentence",
    "transcript",
    "transcription",
    "reference_text",
    "normalized",
    "verbatim",
    "utt",
    "caption",
]


def normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", value or "")).strip()


def text_hash(value: str) -> str:
    normalized = normalize_text(value)
    if not normalized:
        return ""
    return hashlib.sha1(normalized.encode("utf-8")).hexdigest()


def add_mapping_text_hashes(mapping: dict[str, Any], hashes: set[str]) -> None:
    for field in TEXT_FIELDS:
        value = mapping.get(field)
        if isinstance(value, str):
            digest = text_hash(value)
            if digest:
                hashes.add(digest)


def collect_reference_text_hashes(root: Path, exclude_paths: set[Path], exclude_substrings: list[str]) -> set[str]:
    hashes: set[str] = set()
    for path in root.rglob("*"):
        path_text = str(path)
        if any(substring and substring in path_text for substring in exclude_substrings):
            continue
        if path.resolve() in exclude_paths:
            continue
        if path.suffix not in {".json", ".jsonl", ".tsv", ".csv"}:
            continue
        if path.name.startswith("hf_large_parquet_audio_sample"):
            continue
        try:
            if path.stat().st_size > 250_000_000:
                continue
            if path.suffix == ".jsonl":
                with path.open("r", encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        if not line.strip():
                            continue
                        try:
                            item = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if isinstance(item, dict):
                            add_mapping_text_hashes(item, hashes)
            elif path.suffix == ".json":
                try:
                    item = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
                except json.JSONDecodeError:
                    continue
                stack = [item]
                while stack:
                    current = stack.pop()
                    if isinstance(current, dict):
                        add_mapping_text_hashes(current, hashes)
                        stack.extend(current.values())
                    elif isinstance(current, list):
                        stack.extend(current)
            else:
                with path.open("r", encoding="utf-8", errors="ignore", newline="") as f:
                    reader = csv.DictReader(f, delimiter="\t" if path.suffix == ".tsv" else ",")
                    for row in reader:
                        add_mapping_text_hashes(row, hashes)
        except OSError:
            continue
    return hashes


def read_manifest(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            row["_line_no"] = line_no
            rows.append(row)
    return rows


def write_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = [
        "line_no",
        "id",
        "duration_sec",
        "text_norm_sha1",
        "local_catalog_text_overlap",
        "text",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows([{field: row.get(field, "") for field in fields} for row in rows])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-label", required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--overlap-root", type=Path, default=DEFAULT_OVERLAP_ROOT)
    parser.add_argument(
        "--exclude-substring",
        action="append",
        default=[],
        help="Skip reference files whose path contains this substring; repeatable.",
    )
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    source_manifest = args.manifest.resolve()
    out_json = args.out_json.resolve()
    out_tsv = args.out_tsv.resolve()
    reference_hashes = collect_reference_text_hashes(
        args.overlap_root,
        {source_manifest, out_json, out_tsv},
        args.exclude_substring,
    )
    rows = read_manifest(args.manifest)
    detail_rows: list[dict[str, Any]] = []
    overlap_rows = 0
    overlap_sec = 0.0
    total_sec = 0.0
    for row in rows:
        duration = float(row.get("duration_sec") or row.get("duration") or 0.0)
        total_sec += duration
        digest = row.get("text_norm_sha1") or text_hash(str(row.get("text") or ""))
        overlap = bool(digest and digest in reference_hashes)
        if overlap:
            overlap_rows += 1
            overlap_sec += duration
        detail_rows.append(
            {
                "line_no": row.get("_line_no", ""),
                "id": row.get("id", ""),
                "duration_sec": duration,
                "text_norm_sha1": digest,
                "local_catalog_text_overlap": overlap,
                "text": row.get("text", ""),
            }
        )

    fresh_rows = len(rows) - overlap_rows
    fresh_sec = total_sec - overlap_sec
    status = "exact_text_overlap_found" if overlap_rows else "ok_no_exact_text_overlap"
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_label": args.source_label,
        "manifest": str(args.manifest),
        "status": status,
        "reference_text_hashes": len(reference_hashes),
        "excluded_reference_path_substrings": args.exclude_substring,
        "rows": len(rows),
        "duration_hours": round(total_sec / 3600.0, 6),
        "local_catalog_exact_text_overlap_rows": overlap_rows,
        "local_catalog_exact_text_overlap_hours": round(overlap_sec / 3600.0, 6),
        "locally_fresh_after_text_overlap_rows": fresh_rows,
        "locally_fresh_after_text_overlap_hours": round(fresh_sec / 3600.0, 6),
        "out_tsv": str(args.out_tsv),
        "counted_clean_hours": 0.0,
        "counting_rule": "Exact local-catalog text overlap only; no clean hours counted without license/source policy, PCM dedupe, listening, and packaging.",
        "known_holes": [
            "Exact normalized-text overlap does not catch paraphrases, punctuation-normalization misses, or near-duplicate audio.",
            "Reference coverage is limited to local catalog text-bearing JSON/JSONL/TSV/CSV artifacts.",
        ],
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, detail_rows)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
