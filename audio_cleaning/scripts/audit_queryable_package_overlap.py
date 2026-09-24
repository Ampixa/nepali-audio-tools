#!/usr/bin/env python3
"""Audit how an external package manifest maps onto a pinned queryable source."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pyarrow.compute as pc
import pyarrow.parquet as pq


EVIDENCE_FIELDS = (
    "audio_path",
    "sha256",
    "sample_rate",
    "channels",
    "speaker_id",
    "gender",
    "snr",
    "text",
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def has_value(row: dict[str, Any], field: str) -> bool:
    value = row.get(field)
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    return True


def audit(
    base_path: Path,
    package_manifest: Path,
    base_source: str,
    package_id_prefix: str,
    package_speaker_prefix: str,
    duration_tolerance_sec: float,
) -> dict[str, Any]:
    base = pq.read_table(
        base_path,
        columns=["id", "source", "duration_sec", "text", "speaker_global_id"],
    )
    source_rows = base.filter(pc.equal(base["source"], base_source)).to_pylist()
    base_by_id = {str(row["id"]): row for row in source_rows}
    if len(base_by_id) != len(source_rows):
        raise ValueError(f"base source {base_source} contains duplicate IDs")

    package_ids: set[str] = set()
    mapped_base_ids: set[str] = set()
    duplicate_package_ids = 0
    package_rows = 0
    package_seconds = 0.0
    mapped_rows = 0
    mapped_package_seconds = 0.0
    mapped_base_seconds = 0.0
    duration_mismatch_rows = 0
    duration_delta_max_sec = 0.0
    text_mismatch_rows = 0
    speaker_mismatch_rows = 0
    absent_base_ids: list[str] = []
    evidence_counts: Counter[str] = Counter()
    gender_counts: Counter[str] = Counter()

    with package_manifest.open(encoding="utf-8") as f:
        for line_number, line in enumerate(f, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError(f"{package_manifest}:{line_number}: expected object")
            package_id = str(row.get("id") or "").strip()
            if not package_id:
                raise ValueError(f"{package_manifest}:{line_number}: missing id")
            package_rows += 1
            if package_id in package_ids:
                duplicate_package_ids += 1
            package_ids.add(package_id)
            duration = float(row.get("duration") or row.get("duration_sec") or 0.0)
            package_seconds += duration
            for field in EVIDENCE_FIELDS:
                if has_value(row, field):
                    evidence_counts[field] += 1
            gender_counts[str(row.get("gender") or "unknown")] += 1

            base_id = f"{package_id_prefix}{package_id}"
            base_row = base_by_id.get(base_id)
            if base_row is None:
                if len(absent_base_ids) < 20:
                    absent_base_ids.append(base_id)
                continue
            mapped_rows += 1
            mapped_base_ids.add(base_id)
            mapped_package_seconds += duration
            base_duration = float(base_row.get("duration_sec") or 0.0)
            mapped_base_seconds += base_duration
            duration_delta = abs(duration - base_duration)
            duration_delta_max_sec = max(duration_delta_max_sec, duration_delta)
            if duration_delta > duration_tolerance_sec:
                duration_mismatch_rows += 1
            if str(row.get("text") or "") != str(base_row.get("text") or ""):
                text_mismatch_rows += 1
            expected_speaker = f"{package_speaker_prefix}{row.get('speaker_id') or ''}"
            if expected_speaker != str(base_row.get("speaker_global_id") or ""):
                speaker_mismatch_rows += 1

    unmatched_base_ids = sorted(set(base_by_id) - mapped_base_ids)
    evidence_coverage = {
        field: {
            "rows": evidence_counts[field],
            "coverage_pct": round(100.0 * evidence_counts[field] / package_rows, 6)
            if package_rows
            else 0.0,
        }
        for field in EVIDENCE_FIELDS
    }
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "complete",
        "base_path": str(base_path),
        "base_source": base_source,
        "base_source_rows": len(source_rows),
        "base_source_hours": round(
            sum(float(row.get("duration_sec") or 0.0) for row in source_rows) / 3600.0,
            6,
        ),
        "package_manifest": str(package_manifest),
        "package_manifest_sha256": sha256_file(package_manifest),
        "package_id_prefix": package_id_prefix,
        "package_speaker_prefix": package_speaker_prefix,
        "package_rows": package_rows,
        "package_unique_ids": len(package_ids),
        "package_duplicate_ids": duplicate_package_ids,
        "package_hours": round(package_seconds / 3600.0, 6),
        "mapped_rows": mapped_rows,
        "mapped_package_hours": round(mapped_package_seconds / 3600.0, 6),
        "mapped_base_hours": round(mapped_base_seconds / 3600.0, 6),
        "package_rows_absent_from_base": package_rows - mapped_rows,
        "package_rows_absent_from_base_samples": absent_base_ids,
        "base_rows_absent_from_package": len(unmatched_base_ids),
        "base_rows_absent_from_package_samples": unmatched_base_ids[:20],
        "duration_tolerance_sec": duration_tolerance_sec,
        "duration_mismatch_rows": duration_mismatch_rows,
        "duration_delta_max_sec": round(duration_delta_max_sec, 9),
        "text_mismatch_rows": text_mismatch_rows,
        "speaker_mismatch_rows": speaker_mismatch_rows,
        "evidence_coverage": evidence_coverage,
        "gender_counts": dict(sorted(gender_counts.items())),
        "ready_for_contract_mapping": (
            package_rows > 0
            and duplicate_package_ids == 0
            and mapped_rows == package_rows
            and duration_mismatch_rows == 0
            and text_mismatch_rows == 0
            and speaker_mismatch_rows == 0
            and all(evidence_counts[field] == package_rows for field in EVIDENCE_FIELDS)
        ),
        "counting_rule": "Overlap and evidence coverage do not imply final acceptance.",
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--package-manifest", type=Path, required=True)
    parser.add_argument("--base-source", required=True)
    parser.add_argument("--package-id-prefix", default="")
    parser.add_argument("--package-speaker-prefix", default="")
    parser.add_argument("--duration-tolerance-sec", type=float, default=0.001)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    summary = audit(
        args.base,
        args.package_manifest,
        args.base_source,
        args.package_id_prefix,
        args.package_speaker_prefix,
        args.duration_tolerance_sec,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
