#!/usr/bin/env python3
"""Audit a published queryable corpus before accepting any of its hours."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq


PUBLISHER_PATH = Path(__file__).with_name("publish_queryable_corpus.py")
SPEC = importlib.util.spec_from_file_location("queryable_contract_publisher", PUBLISHER_PATH)
publisher = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(publisher)

AUDITOR_VERSION = "queryable_corpus_contract_auditor_v1"
BASE_REQUIRED_COLUMNS = {
    "id",
    "source",
    "tier",
    "who_quality",
    "audio_available",
    "audio_ref",
    "text",
    "duration_sec",
    "speaker_global_id",
    "cleanliness",
    "snr_proxy_db",
    "music_score",
}
CONTRACT_COLUMNS = {name for name, _ in publisher.CONTRACT_FIELDS}
SPEAKER_REQUIRED_COLUMNS = {
    "speaker_global_id",
    "gender",
    "final_accepted_hours",
    "final_accepted_segments",
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_optional_hash(path: Path, expected: str | None) -> str:
    actual = sha256_file(path)
    if expected and actual != expected:
        raise ValueError(f"sha256 mismatch for {path}: expected {expected}, got {actual}")
    return actual


def audit(
    segments_path: Path,
    speakers_path: Path,
    source_policy_path: Path,
    expected_segments_sha256: str | None = None,
    expected_speakers_sha256: str | None = None,
    batch_size: int = 65_536,
    reference_fingerprint_paths: list[Path] | None = None,
) -> dict[str, Any]:
    if batch_size <= 0:
        raise ValueError("batch_size must be positive")

    segments_sha256 = verify_optional_hash(segments_path, expected_segments_sha256)
    speakers_sha256 = verify_optional_hash(speakers_path, expected_speakers_sha256)
    policies, policy_version, policy_sha256 = publisher.read_policy(source_policy_path)
    reference_fingerprint_paths = reference_fingerprint_paths or []
    reference_fingerprints = publisher.load_reference_fingerprints(
        reference_fingerprint_paths
    )
    segment_file = pq.ParquetFile(segments_path)
    segment_columns = set(segment_file.schema_arrow.names)
    missing_base_columns = sorted(BASE_REQUIRED_COLUMNS - segment_columns)
    if missing_base_columns:
        raise ValueError(
            f"segment index is missing required columns: {missing_base_columns}"
        )
    missing_contract_columns = sorted(CONTRACT_COLUMNS - segment_columns)
    if missing_contract_columns:
        legacy_gate_columns = {
            "acceptance_status",
            "contract_complete",
            "final_accepted",
        }
        missing_gate_columns = sorted(legacy_gate_columns - segment_columns)
        if missing_gate_columns:
            raise ValueError(
                "segment index cannot use legacy schema compatibility because gate "
                f"columns are missing: {missing_gate_columns}"
            )
        for batch in segment_file.iter_batches(
            batch_size=batch_size, columns=sorted(legacy_gate_columns)
        ):
            for row in batch.to_pylist():
                if (
                    row.get("contract_complete") is True
                    or row.get("final_accepted") is True
                    or str(row.get("acceptance_status") or "") == "final_accepted"
                ):
                    raise ValueError(
                        "segment index has final or contract-complete rows but is "
                        f"missing contract columns: {missing_contract_columns}"
                    )

    issue_counts: Counter[str] = Counter()
    issue_samples: dict[str, list[dict[str, str]]] = defaultdict(list)

    def issue(code: str, row_id: str, detail: str) -> None:
        issue_counts[code] += 1
        if len(issue_samples[code]) < 10:
            issue_samples[code].append({"id": row_id, "detail": detail})

    seen_ids: set[str] = set()
    used_final_fingerprints: set[str] = set(reference_fingerprints)
    final_by_speaker: dict[str, list[float | int]] = defaultdict(lambda: [0.0, 0])
    rows = 0
    total_seconds = 0.0
    final_rows = 0
    final_seconds = 0.0
    contract_complete_rows = 0
    by_acceptance_seconds: Counter[str] = Counter()
    by_rights_seconds: Counter[str] = Counter()
    by_source_seconds: Counter[str] = Counter()

    for batch in segment_file.iter_batches(batch_size=batch_size):
        for row in batch.to_pylist():
            rows += 1
            row_id = str(row.get("id") or "").strip()
            if not row_id:
                issue("empty_segment_id", f"row:{rows}", "id is empty")
                row_id = f"<row:{rows}>"
            elif row_id in seen_ids:
                issue("duplicate_segment_id", row_id, "id appears more than once")
            seen_ids.add(row_id)

            try:
                duration = float(row.get("duration_sec"))
            except (TypeError, ValueError):
                duration = math.nan
            if not math.isfinite(duration) or duration <= 0:
                issue("invalid_duration", row_id, str(row.get("duration_sec")))
                duration = 0.0
            total_seconds += duration
            acceptance = str(row.get("acceptance_status") or "")
            rights = str(row.get("rights_status") or "")
            source = str(row.get("source") or "")
            by_acceptance_seconds[acceptance] += duration
            by_rights_seconds[rights] += duration
            by_source_seconds[source] += duration

            expected_final = acceptance == "final_accepted"
            if row.get("final_accepted") is not expected_final:
                issue(
                    "final_flag_mismatch",
                    row_id,
                    f"acceptance_status={acceptance!r}, final_accepted={row.get('final_accepted')!r}",
                )

            policy = policies.get(source)
            if policy is None:
                issue("missing_source_policy", row_id, source)
            else:
                for key in ("rights_status", "license", "rights_evidence_url"):
                    expected = policy.get(key) or None
                    actual = row.get(key) or None
                    if actual != expected:
                        issue(
                            "source_policy_mismatch",
                            row_id,
                            f"{key}: expected {expected!r}, got {actual!r}",
                        )
                if row.get("source_policy_revision") != policy_sha256:
                    issue(
                        "source_policy_revision_mismatch",
                        row_id,
                        str(row.get("source_policy_revision")),
                    )

            contract_complete = row.get("contract_complete") is True
            if contract_complete:
                contract_complete_rows += 1
                if row.get("contract_version") != publisher.CONTRACT_VERSION:
                    issue(
                        "contract_version_mismatch",
                        row_id,
                        str(row.get("contract_version")),
                    )
                if str(row.get("contract_missing_fields") or "").strip():
                    issue(
                        "complete_contract_has_missing_fields",
                        row_id,
                        str(row.get("contract_missing_fields")),
                    )
                try:
                    publisher.validate_contract_row(
                        row, policies, used_final_fingerprints, "published row"
                    )
                except ValueError as exc:
                    issue("invalid_complete_contract", row_id, str(exc))
            else:
                if expected_final:
                    issue("final_contract_incomplete", row_id, "contract_complete is not true")
                if not str(row.get("contract_missing_fields") or "").strip():
                    issue(
                        "incomplete_contract_missing_reason",
                        row_id,
                        "contract_missing_fields is empty",
                    )

            if expected_final:
                final_rows += 1
                final_seconds += duration
                speaker_id = str(row.get("speaker_global_id") or "").strip()
                if not speaker_id:
                    issue("final_speaker_id_empty", row_id, "speaker_global_id is empty")
                else:
                    final_by_speaker[speaker_id][0] += duration / 3600.0
                    final_by_speaker[speaker_id][1] += 1

    speaker_file = pq.ParquetFile(speakers_path)
    speaker_columns = set(speaker_file.schema_arrow.names)
    missing_speaker_columns = sorted(SPEAKER_REQUIRED_COLUMNS - speaker_columns)
    if missing_speaker_columns:
        raise ValueError(f"speaker index is missing required columns: {missing_speaker_columns}")

    speaker_ids: set[str] = set()
    speaker_rows = 0
    speaker_gender: dict[str, str] = {}
    for batch in speaker_file.iter_batches(
        batch_size=batch_size, columns=sorted(SPEAKER_REQUIRED_COLUMNS)
    ):
        for row in batch.to_pylist():
            speaker_rows += 1
            speaker_id = str(row.get("speaker_global_id") or "").strip()
            if not speaker_id:
                issue("empty_speaker_id", f"speaker_row:{speaker_rows}", "speaker ID is empty")
                continue
            if speaker_id in speaker_ids:
                issue("duplicate_speaker_id", speaker_id, "speaker ID appears more than once")
            speaker_ids.add(speaker_id)
            speaker_gender[speaker_id] = str(row.get("gender") or "")
            expected_hours, expected_segments = final_by_speaker.get(speaker_id, [0.0, 0])
            try:
                actual_hours = float(row.get("final_accepted_hours") or 0.0)
                actual_segments = int(row.get("final_accepted_segments") or 0)
            except (TypeError, ValueError):
                issue("invalid_speaker_accounting", speaker_id, "non-numeric final accounting")
                continue
            if not math.isclose(actual_hours, float(expected_hours), abs_tol=1e-9):
                issue(
                    "speaker_hours_mismatch",
                    speaker_id,
                    f"expected {expected_hours}, got {actual_hours}",
                )
            if actual_segments != int(expected_segments):
                issue(
                    "speaker_segments_mismatch",
                    speaker_id,
                    f"expected {expected_segments}, got {actual_segments}",
                )

    for speaker_id in sorted(set(final_by_speaker) - speaker_ids):
        issue(
            "unresolved_final_speaker_id",
            speaker_id,
            "final segments reference a speaker absent from the speaker index",
        )

    def depth(threshold: int, female_only: bool = False) -> int:
        return sum(
            float(values[0]) >= threshold
            and (not female_only or speaker_gender.get(speaker_id, "").upper() == "F")
            for speaker_id, values in final_by_speaker.items()
        )

    total_issues = sum(issue_counts.values())
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "passed" if total_issues == 0 else "failed",
        "auditor_version": AUDITOR_VERSION,
        "publisher_contract_version": publisher.CONTRACT_VERSION,
        "final_quality_policy_version": publisher.FINAL_QUALITY_POLICY_VERSION,
        "final_quality_policy": publisher.FINAL_QUALITY_POLICY,
        "segments": str(segments_path.resolve()),
        "segments_sha256": segments_sha256,
        "speakers": str(speakers_path.resolve()),
        "speakers_sha256": speakers_sha256,
        "source_policy": str(source_policy_path.resolve()),
        "source_policy_version": policy_version,
        "source_policy_sha256": policy_sha256,
        "segment_schema_columns": sorted(segment_columns),
        "legacy_schema_compatibility_applied": bool(missing_contract_columns),
        "legacy_missing_contract_columns": missing_contract_columns,
        "rows": rows,
        "unique_segment_ids": len(seen_ids),
        "hours": round(total_seconds / 3600.0, 6),
        "contract_complete_rows": contract_complete_rows,
        "contract_incomplete_rows": rows - contract_complete_rows,
        "final_accepted_rows": final_rows,
        "final_accepted_hours": round(final_seconds / 3600.0, 6),
        "unique_final_audio_fingerprints": len(used_final_fingerprints)
        - len(reference_fingerprints),
        "reference_audio_fingerprints": len(reference_fingerprints),
        "reference_audio_fingerprint_files": [
            {"path": str(path.resolve()), "sha256": sha256_file(path)}
            for path in reference_fingerprint_paths
        ],
        "speaker_rows": speaker_rows,
        "scorecard": {
            "speakers_ge_10h": depth(10),
            "speakers_ge_20h": depth(20),
            "speakers_ge_50h": depth(50),
            "female_speakers_ge_10h": depth(10, True),
            "female_speakers_ge_20h": depth(20, True),
            "female_speakers_ge_50h": depth(50, True),
        },
        "hours_by_source": {
            key: round(value / 3600.0, 6) for key, value in sorted(by_source_seconds.items())
        },
        "hours_by_rights_status": {
            key: round(value / 3600.0, 6) for key, value in sorted(by_rights_seconds.items())
        },
        "hours_by_acceptance_status": {
            key: round(value / 3600.0, 6)
            for key, value in sorted(by_acceptance_seconds.items())
        },
        "issue_count": total_issues,
        "issue_counts": dict(sorted(issue_counts.items())),
        "issue_samples": dict(sorted(issue_samples.items())),
        "ready_for_counting": total_issues == 0,
        "counting_rule": (
            "Only deduplicated final_accepted rows in a passed audit contribute to the target. "
            "Physical audio-object and listening-review ledgers remain separate required evidence."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--segments", type=Path, required=True)
    parser.add_argument("--segments-sha256")
    parser.add_argument("--speakers", type=Path, required=True)
    parser.add_argument("--speakers-sha256")
    parser.add_argument("--source-policy", type=Path, required=True)
    parser.add_argument("--batch-size", type=int, default=65_536)
    parser.add_argument(
        "--reference-audio-fingerprints", type=Path, action="append", default=[]
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = audit(
        args.segments,
        args.speakers,
        args.source_policy,
        args.segments_sha256,
        args.speakers_sha256,
        args.batch_size,
        args.reference_audio_fingerprints,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report["ready_for_counting"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
