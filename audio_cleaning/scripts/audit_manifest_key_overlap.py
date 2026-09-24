#!/usr/bin/env python3
"""Audit exact key overlap and field equality across JSONL manifests."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import socket
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path, PurePath
from typing import Any


AUDIT_VERSION = "manifest_exact_key_overlap_v1"
NORMALIZATIONS = {"exact", "basename"}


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


def read_rows(path: Path) -> list[dict[str, Any]]:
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


def duration_value(row: dict[str, Any]) -> float:
    for field in ("duration_sec", "duration", "audio_duration", "header_duration_sec"):
        value = row.get(field)
        if value in (None, ""):
            continue
        try:
            return float(value)
        except (TypeError, ValueError):
            continue
    return 0.0


def normalize_key(value: Any, normalization: str) -> str:
    result = str(value or "").strip()
    if normalization == "basename" and result:
        result = PurePath(result).name
    return result


def parse_comparison(value: str) -> tuple[str, str]:
    source_field, separator, reference_field = value.partition("=")
    if not separator or not source_field.strip() or not reference_field.strip():
        raise argparse.ArgumentTypeError(
            "field comparison must be SOURCE_FIELD=REFERENCE_FIELD"
        )
    return source_field.strip(), reference_field.strip()


def comparison_result(
    source: dict[str, Any],
    reference: dict[str, Any],
    comparisons: list[tuple[str, str]],
) -> tuple[bool, list[dict[str, Any]]]:
    results = []
    full_match = True
    for source_field, reference_field in comparisons:
        source_value = source.get(source_field)
        reference_value = reference.get(reference_field)
        if source_value is None or reference_value is None:
            status = "missing"
            full_match = False
        elif source_value == reference_value:
            status = "equal"
        else:
            status = "mismatch"
            full_match = False
        results.append(
            {
                "source_field": source_field,
                "reference_field": reference_field,
                "source_value": source_value,
                "reference_value": reference_value,
                "status": status,
            }
        )
    return full_match, results


def audit(
    source_manifest: Path,
    source_field: str,
    reference_manifests: list[Path],
    reference_field: str,
    normalization: str,
    comparisons: list[tuple[str, str]],
    hits_path: Path,
    summary_path: Path,
    job_path: Path,
) -> dict[str, Any]:
    if normalization not in NORMALIZATIONS:
        raise ValueError(f"unsupported key normalization: {normalization}")
    started_at = now()
    job = {
        "job_id": job_path.stem,
        "kind": "manifest_exact_key_overlap",
        "status": "running",
        "host": socket.gethostname(),
        "pid": os.getpid(),
        "audit_version": AUDIT_VERSION,
        "source_manifest": str(source_manifest.resolve()),
        "source_field": source_field,
        "reference_manifests": [str(path.resolve()) for path in reference_manifests],
        "reference_field": reference_field,
        "normalization": normalization,
        "comparisons": [f"{left}={right}" for left, right in comparisons],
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
                item = dict(row)
                item["_reference_manifest"] = str(manifest.resolve())
                reference_rows.append(item)

        references_by_key: dict[str, list[dict[str, Any]]] = defaultdict(list)
        blank_reference_keys = 0
        for row in reference_rows:
            key = normalize_key(row.get(reference_field), normalization)
            if not key:
                blank_reference_keys += 1
                continue
            references_by_key[key].append(row)

        source_key_counts: Counter[str] = Counter()
        blank_source_keys = 0
        overlap_rows = 0
        overlap_seconds = 0.0
        nonoverlap_seconds = 0.0
        full_comparison_rows = 0
        full_comparison_seconds = 0.0
        ambiguous_reference_match_rows = 0
        reference_hit_ids: set[tuple[str, str]] = set()
        comparison_counts: Counter[str] = Counter()
        hits_path.parent.mkdir(parents=True, exist_ok=True)
        hits_temp = hits_path.with_suffix(hits_path.suffix + ".tmp")
        with hits_temp.open("w", encoding="utf-8") as output:
            for row in source_rows:
                duration = duration_value(row)
                key = normalize_key(row.get(source_field), normalization)
                if not key:
                    blank_source_keys += 1
                    nonoverlap_seconds += duration
                    continue
                source_key_counts[key] += 1
                matches = references_by_key.get(key, [])
                if not matches:
                    nonoverlap_seconds += duration
                    continue
                overlap_rows += 1
                overlap_seconds += duration
                if len(matches) > 1:
                    ambiguous_reference_match_rows += 1
                reference_matches = []
                row_has_full_comparison = False
                for match in matches:
                    manifest = str(match["_reference_manifest"])
                    reference_id = str(match["id"])
                    reference_hit_ids.add((manifest, reference_id))
                    full_match, results = comparison_result(row, match, comparisons)
                    row_has_full_comparison = row_has_full_comparison or full_match
                    for result in results:
                        comparison_counts[
                            f"{result['source_field']}={result['reference_field']}:{result['status']}"
                        ] += 1
                    reference_matches.append(
                        {
                            "manifest": manifest,
                            "id": reference_id,
                            "duration_sec": duration_value(match),
                            "full_comparison_match": full_match,
                            "comparisons": results,
                        }
                    )
                if row_has_full_comparison:
                    full_comparison_rows += 1
                    full_comparison_seconds += duration
                output.write(
                    json.dumps(
                        {
                            "source_id": str(row["id"]),
                            "source_duration_sec": duration,
                            "key_sha256": hashlib.sha256(key.encode("utf-8")).hexdigest(),
                            "has_full_comparison_match": row_has_full_comparison,
                            "reference_matches": reference_matches,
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
            "generated_at": now(),
            "normalization": normalization,
            "source_manifest": str(source_manifest.resolve()),
            "source_manifest_sha256": sha256_file(source_manifest),
            "source_field": source_field,
            "reference_manifests": [
                {"path": str(path.resolve()), "sha256": sha256_file(path)}
                for path in reference_manifests
            ],
            "reference_field": reference_field,
            "comparisons": [
                {"source_field": left, "reference_field": right}
                for left, right in comparisons
            ],
            "comparison_result_counts": dict(sorted(comparison_counts.items())),
            "hits": str(hits_path.resolve()),
            "hits_sha256": sha256_file(hits_path),
            "source_rows": len(source_rows),
            "source_hours": round(source_seconds / 3600.0, 6),
            "source_overlap_rows": overlap_rows,
            "source_overlap_hours": round(overlap_seconds / 3600.0, 6),
            "source_nonoverlap_rows": len(source_rows) - overlap_rows,
            "source_nonoverlap_hours": round(nonoverlap_seconds / 3600.0, 6),
            "source_rows_with_full_comparison_match": full_comparison_rows,
            "source_hours_with_full_comparison_match": round(
                full_comparison_seconds / 3600.0, 6
            ),
            "source_internal_duplicate_key_groups": sum(
                count > 1 for count in source_key_counts.values()
            ),
            "ambiguous_reference_match_source_rows": ambiguous_reference_match_rows,
            "reference_rows": len(reference_rows),
            "reference_hit_rows": len(reference_hit_ids),
            "blank_source_key_rows": blank_source_keys,
            "blank_reference_key_rows": blank_reference_keys,
            "counted_hours": 0.0,
            "counting_rule": (
                "Identifier and metadata equality are overlap evidence, not PCM identity, "
                "quality evidence, or acceptance."
            ),
        }
        write_json_atomic(summary_path, summary)
        job.update(
            status="complete",
            updated_at=now(),
            finished_at=now(),
            source_rows=summary["source_rows"],
            source_overlap_rows=summary["source_overlap_rows"],
            source_rows_with_full_comparison_match=summary[
                "source_rows_with_full_comparison_match"
            ],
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
    parser.add_argument("--source-field", required=True)
    parser.add_argument("--reference-manifest", type=Path, action="append", required=True)
    parser.add_argument("--reference-field", required=True)
    parser.add_argument("--normalization", choices=sorted(NORMALIZATIONS), default="exact")
    parser.add_argument("--compare-field", type=parse_comparison, action="append", default=[])
    parser.add_argument("--hits", type=Path, required=True)
    parser.add_argument("--summary", type=Path, required=True)
    parser.add_argument("--job", type=Path, required=True)
    args = parser.parse_args()
    summary = audit(
        args.source_manifest,
        args.source_field,
        args.reference_manifest,
        args.reference_field,
        args.normalization,
        args.compare_field,
        args.hits,
        args.summary,
        args.job,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
