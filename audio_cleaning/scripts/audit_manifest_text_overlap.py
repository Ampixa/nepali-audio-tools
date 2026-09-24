#!/usr/bin/env python3
"""Audit normalized exact-text overlap between one source and reference manifests."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import socket
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDIT_VERSION = "manifest_exact_text_overlap_v1"
NORMALIZATION_VERSION = "unicode_nfc_whitespace_v1"


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def normalize(value: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", value).strip())


def text_value(row: dict[str, Any]) -> str:
    for key in ("text", "sentence", "transcript", "normalized", "verbatim"):
        value = str(row.get(key) or "").strip()
        if value:
            return value
    return ""


def duration_value(row: dict[str, Any]) -> float:
    for key in ("duration_sec", "duration", "audio_duration", "header_duration_sec"):
        value = row.get(key)
        if value in (None, ""):
            continue
        try:
            return float(value)
        except (TypeError, ValueError):
            continue
    return 0.0


def read_rows(path: Path) -> list[dict[str, Any]]:
    if path.suffix.lower() == ".tsv":
        return read_two_column_tsv(path)
    rows = []
    with path.open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError(f"{path}:{line_number}: expected object")
            row_id = str(row.get("id") or "").strip()
            if not row_id:
                raise ValueError(f"{path}:{line_number}: missing id")
            rows.append(row)
    return rows


def read_two_column_tsv(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open(encoding="utf-8", newline="") as source:
        reader = csv.reader(source, delimiter="\t")
        for line_number, fields in enumerate(reader, 1):
            if not fields or not any(value.strip() for value in fields):
                continue
            if len(fields) < 2:
                raise ValueError(f"{path}:{line_number}: expected at least two TSV fields")
            row_id = fields[0].strip()
            text = fields[1].strip()
            if line_number == 1 and row_id.lower() in {"id", "filename", "segment_id"}:
                continue
            if not row_id:
                raise ValueError(f"{path}:{line_number}: missing id")
            rows.append({"id": row_id, "text": text})
    return rows


def audit(
    source_manifest: Path,
    reference_manifests: list[Path],
    hits_path: Path,
    summary_path: Path,
    job_path: Path,
) -> dict[str, Any]:
    started_at = now()
    job = {
        "job_id": job_path.stem,
        "kind": "manifest_exact_text_overlap",
        "status": "running",
        "host": socket.gethostname(),
        "pid": os.getpid(),
        "audit_version": AUDIT_VERSION,
        "normalization_version": NORMALIZATION_VERSION,
        "source_manifest": str(source_manifest.resolve()),
        "reference_manifests": [str(path.resolve()) for path in reference_manifests],
        "hits": str(hits_path.resolve()),
        "summary": str(summary_path.resolve()),
        "started_at": started_at,
        "updated_at": started_at,
        "counted_hours": 0.0,
    }
    write_json_atomic(job_path, job)
    try:
        source_rows = read_rows(source_manifest)
        reference_rows: list[dict[str, Any]] = []
        for manifest in reference_manifests:
            for row in read_rows(manifest):
                row = dict(row)
                row["_reference_manifest"] = str(manifest.resolve())
                reference_rows.append(row)

        references_by_text: dict[str, list[dict[str, Any]]] = defaultdict(list)
        blank_reference_text = 0
        for row in reference_rows:
            text = normalize(text_value(row))
            if not text:
                blank_reference_text += 1
                continue
            references_by_text[text].append(row)

        source_text_counts: Counter[str] = Counter()
        blank_source_text = 0
        overlap_rows = 0
        overlap_seconds = 0.0
        nonoverlap_seconds = 0.0
        reference_hit_ids: set[tuple[str, str]] = set()
        hits_path.parent.mkdir(parents=True, exist_ok=True)
        hits_temp = hits_path.with_suffix(hits_path.suffix + ".tmp")
        with hits_temp.open("w", encoding="utf-8") as output:
            for row in source_rows:
                text = normalize(text_value(row))
                if not text:
                    blank_source_text += 1
                    nonoverlap_seconds += duration_value(row)
                    continue
                source_text_counts[text] += 1
                matches = references_by_text.get(text, [])
                if not matches:
                    nonoverlap_seconds += duration_value(row)
                    continue
                overlap_rows += 1
                overlap_seconds += duration_value(row)
                references = []
                for match in matches:
                    reference_manifest = str(match["_reference_manifest"])
                    reference_id = str(match["id"])
                    reference_hit_ids.add((reference_manifest, reference_id))
                    references.append(
                        {
                            "manifest": reference_manifest,
                            "id": reference_id,
                            "duration_sec": duration_value(match),
                        }
                    )
                output.write(
                    json.dumps(
                        {
                            "source_id": str(row["id"]),
                            "source_duration_sec": duration_value(row),
                            "normalized_text_sha256": hashlib.sha256(
                                text.encode("utf-8")
                            ).hexdigest(),
                            "reference_matches": references,
                        },
                        ensure_ascii=False,
                        sort_keys=True,
                    )
                    + "\n"
                )
        hits_temp.replace(hits_path)

        source_seconds = sum(duration_value(row) for row in source_rows)
        summary = {
            "status": "complete",
            "audit_version": AUDIT_VERSION,
            "normalization_version": NORMALIZATION_VERSION,
            "generated_at": now(),
            "source_manifest": str(source_manifest.resolve()),
            "source_manifest_sha256": sha256_file(source_manifest),
            "reference_manifests": [
                {
                    "path": str(path.resolve()),
                    "sha256": sha256_file(path),
                }
                for path in reference_manifests
            ],
            "hits": str(hits_path.resolve()),
            "hits_sha256": sha256_file(hits_path),
            "source_rows": len(source_rows),
            "source_hours": round(source_seconds / 3600.0, 6),
            "reference_rows": len(reference_rows),
            "source_overlap_rows": overlap_rows,
            "source_overlap_hours": round(overlap_seconds / 3600.0, 6),
            "source_nonoverlap_rows": len(source_rows) - overlap_rows,
            "source_nonoverlap_hours": round(nonoverlap_seconds / 3600.0, 6),
            "reference_hit_rows": len(reference_hit_ids),
            "blank_source_text_rows": blank_source_text,
            "blank_reference_text_rows": blank_reference_text,
            "source_internal_duplicate_text_groups": sum(
                count > 1 for count in source_text_counts.values()
            ),
            "counted_hours": 0.0,
            "counting_rule": "Exact text overlap is dedupe evidence and does not imply acceptance or automatic exclusion.",
        }
        write_json_atomic(summary_path, summary)
        job.update(
            status="complete",
            updated_at=now(),
            finished_at=now(),
            source_rows=summary["source_rows"],
            source_hours=summary["source_hours"],
            source_overlap_rows=summary["source_overlap_rows"],
            source_overlap_hours=summary["source_overlap_hours"],
            source_nonoverlap_rows=summary["source_nonoverlap_rows"],
            source_nonoverlap_hours=summary["source_nonoverlap_hours"],
            hits_sha256=summary["hits_sha256"],
            summary_sha256=sha256_file(summary_path),
        )
        write_json_atomic(job_path, job)
        return summary
    except Exception as exc:
        job.update(
            status="failed",
            updated_at=now(),
            finished_at=now(),
            error=f"{type(exc).__name__}: {exc}"[:1000],
        )
        write_json_atomic(job_path, job)
        raise


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-manifest", type=Path, required=True)
    parser.add_argument("--reference-manifest", type=Path, action="append", required=True)
    parser.add_argument("--hits", type=Path, required=True)
    parser.add_argument("--summary", type=Path, required=True)
    parser.add_argument("--job", type=Path, required=True)
    args = parser.parse_args()
    summary = audit(
        args.source_manifest,
        args.reference_manifest,
        args.hits,
        args.summary,
        args.job,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
