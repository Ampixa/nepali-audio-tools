#!/usr/bin/env python3
"""Audit the frozen corpus inventory without inferring ASR acceptance from TTS tiers."""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from audio_cleaning.asr_contract import (  # pyright: ignore[reportMissingImports]  # noqa: E402
    sha256_file,
    validate_policy_overlay,
    write_json_atomic,
)


AUDITOR_VERSION = "emotion_asr_inventory_auditor_v2"
AUDITOR_SOURCE = Path(__file__).resolve()
CONTRACT_SOURCE = REPOSITORY_ROOT / "audio_cleaning" / "asr_contract.py"
SCHEMA_SOURCE = (
    REPOSITORY_ROOT
    / "audio_cleaning"
    / "schemas"
    / "emotion_asr_segment_v1.schema.json"
)
PROGRAM_CONFIG_SOURCE = (
    REPOSITORY_ROOT
    / "audio_cleaning"
    / "sources"
    / "nepali_emotion_asr_program_v1.json"
)
FROZEN_V6_REPOSITORY = "voidash/nepali-speech-corpus-v4"
FROZEN_V6_REVISION = "46fa3071fc56b27b9f1f0f6a102585bb81606f42"
FROZEN_V6_SEGMENTS_SHA256 = "e6898ee511c77066a840d4d0e48842d89c53083b8a908e1480792fa6757e434c"
FROZEN_V6_SPEAKERS_SHA256 = "9701e7e6cc2e2a465ace338cc58172ba59d1059b4b6ed1b3083078cf3d0a190f"
FROZEN_V6_ROWS = 791_762
FROZEN_V6_SEGMENT_DURATION_SUM_HOURS = 1_773.804584
FROZEN_V6_SPEAKERS = 4_607
FROZEN_V6_SEGMENT_SPEAKER_IDS = 80_507
FROZEN_V6_RESOLVED_SEGMENT_SPEAKER_IDS = 3_726
FROZEN_V6_UNRESOLVED_SEGMENT_SPEAKER_IDS = 76_781
FROZEN_V6_ORPHAN_SPEAKER_INDEX_IDS = 881
FROZEN_V6_NULL_SPEAKER_ROWS = 50_616
FROZEN_V6_BY_SOURCE = {
    "youtube": {"rows": 464_184, "hours": 1_081.730891},
    "youtube_chirp2": {"rows": 50_616, "hours": 248.441986},
    "openslr54": {"rows": 157_905, "hours": 154.637111},
    "indicvoices_r": {"rows": 42_276, "hours": 103.573483},
    "shunyalabs": {"rows": 36_360, "hours": 91.542546},
    "bijay13_codeswitch": {"rows": 7_624, "hours": 34.552001},
    "biplov_tts": {"rows": 19_290, "hours": 30.452238},
    "pujanpaudel": {"rows": 8_207, "hours": 22.064526},
    "amitpant7": {"rows": 2_650, "hours": 3.404901},
    "kshitiz": {"rows": 2_650, "hours": 3.404901},
}
FROZEN_V6_BY_PARENT_RIGHTS = {
    "permission_required": {"rows": 514_800, "hours": 1_330.172877},
    "redistributable": {"rows": 157_905, "hours": 154.637111},
    "research_only": {"rows": 42_276, "hours": 103.573483},
    "unknown_do_not_train": {"rows": 76_781, "hours": 185.421113},
}
REQUIRED_SEGMENT_COLUMNS = {"id", "source", "text", "duration_sec", "speaker_global_id"}
REQUIRED_SPEAKER_COLUMNS = {"speaker_global_id"}


def now() -> str:
    """Return a timezone-aware generation timestamp."""
    return datetime.now(timezone.utc).isoformat()


def require_expected_hash(path: Path, expected: str, label: str) -> str:
    """Verify one pinned regular file and return its digest."""
    if len(expected) != 64 or any(char not in "0123456789abcdef" for char in expected):
        raise ValueError(f"{label} expected SHA-256 is invalid")
    actual = sha256_file(path)
    if actual != expected:
        raise ValueError(f"{label} SHA-256 mismatch: expected {expected}, got {actual}")
    return actual


def validate_frozen_manifest(
    manifest_path: Path,
    expected_sha256: str,
    segments_sha256: str,
    speakers_sha256: str,
    parent_policy_path: Path,
    overlay_policy_path: Path,
) -> tuple[dict[str, Any], str]:
    """Validate the externally pinned data, policy, program, and implementation manifest."""
    manifest_sha256 = require_expected_hash(
        manifest_path, expected_sha256, "frozen manifest"
    )
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read frozen manifest: {exc}") from exc
    if not isinstance(manifest, dict):
        raise ValueError("frozen manifest must be a JSON object")
    if manifest.get("version") != "nepali_emotion_asr_frozen_v6_manifest_v1":
        raise ValueError("frozen manifest version mismatch")
    if manifest.get("auditor_version") != AUDITOR_VERSION:
        raise ValueError("frozen manifest auditor version mismatch")
    artifacts = manifest.get("artifacts")
    policies = manifest.get("policies")
    implementation = manifest.get("implementation")
    if not all(isinstance(value, dict) for value in (artifacts, policies, implementation)):
        raise ValueError("frozen manifest sections are incomplete")
    expected_hashes = {
        "segments": (artifacts, segments_sha256),
        "speakers": (artifacts, speakers_sha256),
        "parent_source_policy": (policies, sha256_file(parent_policy_path)),
        "asr_source_policy": (policies, sha256_file(overlay_policy_path)),
        "auditor": (implementation, sha256_file(AUDITOR_SOURCE)),
        "contract": (implementation, sha256_file(CONTRACT_SOURCE)),
        "schema": (implementation, sha256_file(SCHEMA_SOURCE)),
        "program_config": (implementation, sha256_file(PROGRAM_CONFIG_SOURCE)),
    }
    for label, (section, actual_hash) in expected_hashes.items():
        record = section.get(label)
        if not isinstance(record, dict) or record.get("sha256") != actual_hash:
            raise ValueError(f"frozen manifest hash mismatch: {label}")
    if manifest.get("repository") != FROZEN_V6_REPOSITORY:
        raise ValueError("frozen manifest repository mismatch")
    if manifest.get("revision") != FROZEN_V6_REVISION:
        raise ValueError("frozen manifest revision mismatch")
    expected_baseline = {
        "segment_rows": FROZEN_V6_ROWS,
        "segment_duration_sum_hours": FROZEN_V6_SEGMENT_DURATION_SUM_HOURS,
        "speaker_index_rows": FROZEN_V6_SPEAKERS,
        "source_count": len(FROZEN_V6_BY_SOURCE),
        "by_source": FROZEN_V6_BY_SOURCE,
        "by_source_rights_status": FROZEN_V6_BY_PARENT_RIGHTS,
        "speaker_integrity": {
            "segment_distinct_speaker_ids": FROZEN_V6_SEGMENT_SPEAKER_IDS,
            "speaker_index_rows": FROZEN_V6_SPEAKERS,
            "segment_speaker_ids_resolved_in_index": FROZEN_V6_RESOLVED_SEGMENT_SPEAKER_IDS,
            "segment_speaker_ids_unresolved": FROZEN_V6_UNRESOLVED_SEGMENT_SPEAKER_IDS,
            "speaker_index_ids_unreferenced_by_segments": FROZEN_V6_ORPHAN_SPEAKER_INDEX_IDS,
            "segment_rows_without_speaker_id": FROZEN_V6_NULL_SPEAKER_ROWS,
        },
    }
    if manifest.get("expected_baseline") != expected_baseline:
        raise ValueError("frozen manifest expected baseline mismatch")
    return manifest, manifest_sha256


def require_columns(parquet_file: pq.ParquetFile, required: set[str], label: str) -> None:
    """Fail if a Parquet input omits a required logical column."""
    columns = set(parquet_file.schema_arrow.names)
    missing = sorted(required - columns)
    if missing:
        raise ValueError(f"{label} is missing required columns: {missing}")


def hours(seconds: float) -> float:
    """Convert seconds to the six-decimal receipt convention."""
    return round(seconds / 3600.0, 6)


def audit_segments(
    path: Path,
    source_policy: dict[str, dict[str, Any]],
    batch_size: int,
) -> dict[str, Any]:
    """Stream the canonical segment table and build inventory-only accounting."""
    parquet_file = pq.ParquetFile(path)
    require_columns(parquet_file, REQUIRED_SEGMENT_COLUMNS, "segments Parquet")
    seen_ids: set[str] = set()
    segment_speaker_ids: set[str] = set()
    null_speaker_rows = 0
    rows = 0
    blank_text_rows = 0
    source_rows: Counter[str] = Counter()
    source_second_partials: dict[str, list[float]] = defaultdict(list)
    tts_semantic_columns = sorted(
        {"tier", "acceptance_status", "final_accepted"}.intersection(
            parquet_file.schema_arrow.names
        )
    )

    for batch in parquet_file.iter_batches(
        batch_size=batch_size,
        columns=["id", "source", "text", "duration_sec", "speaker_global_id"],
    ):
        values = batch.to_pydict()
        batch_source_seconds: dict[str, list[float]] = defaultdict(list)
        for row_id_raw, source_raw, text_raw, duration_raw, speaker_raw in zip(
            values["id"],
            values["source"],
            values["text"],
            values["duration_sec"],
            values["speaker_global_id"],
        ):
            row_id = str(row_id_raw or "").strip()
            if not row_id:
                raise ValueError(f"segments row {rows + 1} has no ID")
            if row_id in seen_ids:
                raise ValueError(f"duplicate segment ID: {row_id}")
            seen_ids.add(row_id)
            source = str(source_raw or "").strip()
            if not source:
                raise ValueError(f"segment {row_id} has no source")
            if source not in source_policy:
                raise ValueError(f"segment {row_id} has no ASR source policy: {source}")
            text = str(text_raw or "").strip()
            if not text:
                blank_text_rows += 1
            speaker_id = str(speaker_raw or "").strip()
            if speaker_id:
                segment_speaker_ids.add(speaker_id)
            else:
                null_speaker_rows += 1
            if isinstance(duration_raw, bool):
                raise ValueError(f"segment {row_id} has a boolean duration")
            try:
                duration = float(duration_raw)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"segment {row_id} has an invalid duration") from exc
            if not math.isfinite(duration) or duration <= 0.0:
                raise ValueError(f"segment {row_id} has a non-positive duration")
            rows += 1
            source_rows[source] += 1
            batch_source_seconds[source].append(duration)
        for source, durations in batch_source_seconds.items():
            source_second_partials[source].append(math.fsum(durations))

    if rows != parquet_file.metadata.num_rows:
        raise ValueError(
            f"segment streaming row count mismatch: {rows} != {parquet_file.metadata.num_rows}"
        )
    by_source = {}
    for source in sorted(source_rows):
        policy = source_policy[source]
        by_source[source] = {
            "rows": source_rows[source],
            "segment_duration_sum_hours": hours(
                math.fsum(source_second_partials[source])
            ),
            "source_rights_status": policy["source_rights_status"],
            "program_rights_tier": policy["program_rights_tier"],
        }
    return {
        "rows": rows,
        "unique_ids": len(seen_ids),
        "segment_duration_sum_hours": hours(
            math.fsum(
                math.fsum(partials) for partials in source_second_partials.values()
            )
        ),
        "blank_text_rows": blank_text_rows,
        "null_speaker_rows": null_speaker_rows,
        "segment_speaker_ids": len(segment_speaker_ids),
        "_segment_speaker_ids": segment_speaker_ids,
        "sources": len(by_source),
        "by_source": by_source,
        "legacy_tts_semantic_columns_ignored": tts_semantic_columns,
    }


def audit_speakers(path: Path, batch_size: int) -> dict[str, Any]:
    """Stream the speaker index and verify global ID uniqueness."""
    parquet_file = pq.ParquetFile(path)
    require_columns(parquet_file, REQUIRED_SPEAKER_COLUMNS, "speakers Parquet")
    seen_ids: set[str] = set()
    rows = 0
    for batch in parquet_file.iter_batches(
        batch_size=batch_size,
        columns=["speaker_global_id"],
    ):
        for speaker_raw in batch.column(0).to_pylist():
            speaker_id = str(speaker_raw or "").strip()
            if not speaker_id:
                raise ValueError(f"speaker row {rows + 1} has no speaker_global_id")
            if speaker_id in seen_ids:
                raise ValueError(f"duplicate speaker_global_id: {speaker_id}")
            seen_ids.add(speaker_id)
            rows += 1
    if rows != parquet_file.metadata.num_rows:
        raise ValueError(
            f"speaker streaming row count mismatch: {rows} != {parquet_file.metadata.num_rows}"
        )
    return {"rows": rows, "unique_ids": len(seen_ids), "_speaker_ids": seen_ids}


def aggregate_rights(
    by_source: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Aggregate source inventory hours by parent and ASR program rights state."""
    parent_rows: Counter[str] = Counter()
    parent_hours: defaultdict[str, float] = defaultdict(float)
    program_rows: Counter[str] = Counter()
    program_hours: defaultdict[str, float] = defaultdict(float)
    for row in by_source.values():
        parent = str(row["source_rights_status"])
        program = str(row["program_rights_tier"])
        parent_rows[parent] += int(row["rows"])
        parent_hours[parent] += float(row["segment_duration_sum_hours"])
        program_rows[program] += int(row["rows"])
        program_hours[program] += float(row["segment_duration_sum_hours"])
    by_parent = [
        {
            "source_rights_status": status,
            "rows": parent_rows[status],
            "segment_duration_sum_hours": round(parent_hours[status], 6),
        }
        for status in sorted(parent_rows)
    ]
    by_program = [
        {
            "program_rights_tier": tier,
            "rows": program_rows[tier],
            "segment_duration_sum_hours": round(program_hours[tier], 6),
        }
        for tier in sorted(program_rows)
    ]
    return by_parent, by_program


def assert_equal(actual: Any, expected: Any, label: str) -> None:
    """Raise a precise baseline mismatch error."""
    if actual != expected:
        raise ValueError(f"frozen v6 {label} mismatch: expected {expected}, got {actual}")


def build_speaker_integrity(
    segment_summary: dict[str, Any], speaker_summary: dict[str, Any]
) -> dict[str, int]:
    """Compare segment speaker labels with the separate global speaker index."""
    segment_ids = segment_summary["_segment_speaker_ids"]
    speaker_ids = speaker_summary["_speaker_ids"]
    if not isinstance(segment_ids, set) or not isinstance(speaker_ids, set):
        raise ValueError("speaker integrity inputs are not ID sets")
    return {
        "segment_distinct_speaker_ids": len(segment_ids),
        "speaker_index_rows": len(speaker_ids),
        "segment_speaker_ids_resolved_in_index": len(segment_ids & speaker_ids),
        "segment_speaker_ids_unresolved": len(segment_ids - speaker_ids),
        "speaker_index_ids_unreferenced_by_segments": len(speaker_ids - segment_ids),
        "segment_rows_without_speaker_id": int(segment_summary["null_speaker_rows"]),
    }


def verify_frozen_v6(
    segment_summary: dict[str, Any],
    speaker_summary: dict[str, Any],
    speaker_integrity: dict[str, int],
    by_parent_rights: list[dict[str, Any]],
) -> None:
    """Require exact reproduction of the frozen v6 metadata baseline."""
    assert_equal(segment_summary["rows"], FROZEN_V6_ROWS, "segment rows")
    assert_equal(segment_summary["unique_ids"], FROZEN_V6_ROWS, "unique segment IDs")
    assert_equal(
        segment_summary["segment_duration_sum_hours"],
        FROZEN_V6_SEGMENT_DURATION_SUM_HOURS,
        "segment-duration sum hours",
    )
    assert_equal(segment_summary["sources"], len(FROZEN_V6_BY_SOURCE), "source count")
    assert_equal(speaker_summary["rows"], FROZEN_V6_SPEAKERS, "speaker rows")
    assert_equal(speaker_summary["unique_ids"], FROZEN_V6_SPEAKERS, "unique speakers")
    expected_speaker_integrity = {
        "segment_distinct_speaker_ids": FROZEN_V6_SEGMENT_SPEAKER_IDS,
        "speaker_index_rows": FROZEN_V6_SPEAKERS,
        "segment_speaker_ids_resolved_in_index": FROZEN_V6_RESOLVED_SEGMENT_SPEAKER_IDS,
        "segment_speaker_ids_unresolved": FROZEN_V6_UNRESOLVED_SEGMENT_SPEAKER_IDS,
        "speaker_index_ids_unreferenced_by_segments": FROZEN_V6_ORPHAN_SPEAKER_INDEX_IDS,
        "segment_rows_without_speaker_id": FROZEN_V6_NULL_SPEAKER_ROWS,
    }
    assert_equal(speaker_integrity, expected_speaker_integrity, "speaker integrity")
    observed_sources = {
        source: {
            "rows": row["rows"],
            "hours": row["segment_duration_sum_hours"],
        }
        for source, row in segment_summary["by_source"].items()
    }
    assert_equal(observed_sources, FROZEN_V6_BY_SOURCE, "source composition")
    observed_parent_rights = {
        row["source_rights_status"]: {
            "rows": row["rows"],
            "hours": row["segment_duration_sum_hours"],
        }
        for row in by_parent_rights
    }
    assert_equal(
        observed_parent_rights,
        FROZEN_V6_BY_PARENT_RIGHTS,
        "rights segment-duration sums",
    )
    if segment_summary["blank_text_rows"]:
        raise ValueError(
            f"frozen v6 contains blank transcript rows: {segment_summary['blank_text_rows']}"
        )


def build_receipt(
    segments_path: Path,
    speakers_path: Path,
    segments_sha256: str,
    speakers_sha256: str,
    parent_policy_path: Path,
    overlay_policy_path: Path,
    segment_summary: dict[str, Any],
    speaker_summary: dict[str, Any],
    overlay: dict[str, Any],
    baseline: str,
    frozen_manifest_record: dict[str, Any] | None,
) -> dict[str, Any]:
    """Build the immutable metadata-only program receipt."""
    by_parent_rights, by_program_rights = aggregate_rights(segment_summary["by_source"])
    speaker_integrity = build_speaker_integrity(segment_summary, speaker_summary)
    if baseline == "frozen_v6":
        verify_frozen_v6(
            segment_summary,
            speaker_summary,
            speaker_integrity,
            by_parent_rights,
        )
    status = (
        "verified_frozen_v6_segment_sum_baseline"
        if baseline == "frozen_v6"
        else "self_consistent_inventory_scan"
    )
    return {
        "status": status,
        "auditor_version": AUDITOR_VERSION,
        "generated_at": now(),
        "baseline": baseline,
        "repository": FROZEN_V6_REPOSITORY if baseline == "frozen_v6" else None,
        "revision": FROZEN_V6_REVISION if baseline == "frozen_v6" else None,
        "inputs": {
            "segments": {
                "path": str(segments_path.resolve()),
                "sha256": segments_sha256,
            },
            "speakers": {
                "path": str(speakers_path.resolve()),
                "sha256": speakers_sha256,
            },
            "parent_source_policy": {
                "path": str(parent_policy_path.resolve()),
                "sha256": sha256_file(parent_policy_path),
            },
            "asr_source_policy": {
                "path": str(overlay_policy_path.resolve()),
                "sha256": sha256_file(overlay_policy_path),
                "version": overlay["version"],
            },
            "frozen_manifest": frozen_manifest_record,
        },
        "implementation": {
            "auditor": {
                "path": str(AUDITOR_SOURCE),
                "sha256": sha256_file(AUDITOR_SOURCE),
            },
            "contract": {
                "path": str(CONTRACT_SOURCE),
                "sha256": sha256_file(CONTRACT_SOURCE),
            },
            "schema": {
                "path": str(SCHEMA_SOURCE),
                "sha256": sha256_file(SCHEMA_SOURCE),
            },
            "program_config": {
                "path": str(PROGRAM_CONFIG_SOURCE),
                "sha256": sha256_file(PROGRAM_CONFIG_SOURCE),
            },
        },
        "inventory_rows": segment_summary["rows"],
        "unique_segment_ids": segment_summary["unique_ids"],
        "speaker_rows": speaker_summary["rows"],
        "unique_speaker_ids": speaker_summary["unique_ids"],
        "speaker_integrity": speaker_integrity,
        "source_count": segment_summary["sources"],
        "blank_text_rows": segment_summary["blank_text_rows"],
        "raw_segment_duration_sum_hours": segment_summary[
            "segment_duration_sum_hours"
        ],
        "by_source": segment_summary["by_source"],
        "by_source_rights_status": by_parent_rights,
        "by_program_rights_tier": by_program_rights,
        "hour_ledgers": {
            "inventory_hours": None,
            "asr_eligible_hours": None,
            "emotion_rights_eligible_hours": None,
            "emotion_rights_blocked_hours": None,
            "emotion_decision_coverage_hours": None,
            "emotion_enriched_hours": None,
            "emotion_abstained_hours": None,
            "emotion_gold_hours": None,
            "published_hours": None,
            "published_metadata_hours": None,
            "published_audio_hours": None,
        },
        "ledger_verification_status": {
            "inventory_hours": "not_audited_missing_coordinates_and_duplicate_representatives",
            "asr_eligible_hours": "not_audited",
            "emotion_rights_eligible_hours": "not_audited",
            "emotion_rights_blocked_hours": "not_audited",
            "emotion_decision_coverage_hours": "not_audited",
            "emotion_enriched_hours": "not_audited",
            "emotion_abstained_hours": "not_audited",
            "emotion_gold_hours": "not_audited",
            "published_hours": "not_audited",
        },
        "currently_evidenced_asr_eligible_hours": 0.0,
        "asr_acceptance_status": "pending_audio_transcript_rights_reaudit",
        "legacy_tts_semantic_columns_ignored": segment_summary[
            "legacy_tts_semantic_columns_ignored"
        ],
        "validations": {
            "pinned_data_hashes": baseline == "frozen_v6",
            "pinned_policy_and_implementation_manifest": frozen_manifest_record
            is not None,
            "batched_parquet_scan": True,
            "unique_segment_ids": True,
            "unique_speaker_ids": True,
            "complete_source_policy_coverage": True,
            "tts_acceptance_not_reused": True,
            "default_hf_concatenated_view_not_used": True,
            "no_audio_decoded": True,
            "no_remote_state_changed": True,
        },
        "counting_rule": (
            "The frozen v6 value is a sum of unique-ID segment durations, not verified interval-union hours. "
            "Inventory hours remain unverified until canonical recording/channel/sample coordinates and "
            "duplicate representatives are available. ASR and emotion ledgers remain null until audited; "
            "the currently evidenced accepted total is zero."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--segments", type=Path, required=True)
    parser.add_argument("--segments-sha256", required=True)
    parser.add_argument("--speakers", type=Path, required=True)
    parser.add_argument("--speakers-sha256", required=True)
    parser.add_argument("--parent-source-policy", type=Path, required=True)
    parser.add_argument("--source-policy", type=Path, required=True)
    parser.add_argument("--frozen-manifest", type=Path)
    parser.add_argument("--frozen-manifest-sha256")
    parser.add_argument("--baseline", choices=["frozen_v6", "none"], default="frozen_v6")
    parser.add_argument("--batch-size", type=int, default=65_536)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.batch_size <= 0:
        raise ValueError("batch size must be positive")
    segments_sha256 = require_expected_hash(
        args.segments, args.segments_sha256, "segments"
    )
    speakers_sha256 = require_expected_hash(
        args.speakers, args.speakers_sha256, "speakers"
    )
    frozen_manifest_record = None
    if args.baseline == "frozen_v6":
        if segments_sha256 != FROZEN_V6_SEGMENTS_SHA256:
            raise ValueError("segments input is not the pinned frozen v6 artifact")
        if speakers_sha256 != FROZEN_V6_SPEAKERS_SHA256:
            raise ValueError("speakers input is not the pinned frozen v6 artifact")
        if args.frozen_manifest is None or args.frozen_manifest_sha256 is None:
            raise ValueError("frozen v6 requires a manifest path and SHA-256")
        manifest, manifest_sha256 = validate_frozen_manifest(
            args.frozen_manifest,
            args.frozen_manifest_sha256,
            segments_sha256,
            speakers_sha256,
            args.parent_source_policy,
            args.source_policy,
        )
        frozen_manifest_record = {
            "path": str(args.frozen_manifest.resolve()),
            "sha256": manifest_sha256,
            "version": manifest["version"],
        }
    elif args.frozen_manifest is not None or args.frozen_manifest_sha256 is not None:
        raise ValueError("baseline none must not claim a frozen manifest")
    source_policy, overlay = validate_policy_overlay(
        args.parent_source_policy,
        args.source_policy,
    )
    segment_summary = audit_segments(args.segments, source_policy, args.batch_size)
    speaker_summary = audit_speakers(args.speakers, args.batch_size)
    receipt = build_receipt(
        args.segments,
        args.speakers,
        segments_sha256,
        speakers_sha256,
        args.parent_source_policy,
        args.source_policy,
        segment_summary,
        speaker_summary,
        overlay,
        args.baseline,
        frozen_manifest_record,
    )
    write_json_atomic(args.output, receipt)
    print(json.dumps(receipt, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
