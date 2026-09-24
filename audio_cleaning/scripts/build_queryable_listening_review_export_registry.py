#!/usr/bin/env python3
"""Seal completed assignment-bound review exports into a hash-pinned registry."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import shutil
import socket
import sys
import tempfile
from datetime import datetime, timezone
from itertools import zip_longest
from pathlib import Path
from typing import Any, Iterator


SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
sys.path.insert(0, str(SCRIPT_DIR.parent))

import assemble_queryable_listening_reviews as review_assembler  # noqa: E402
import audit_queryable_listening_review_handoff as handoff_auditor  # noqa: E402
import build_queryable_listening_assignments as assignment_builder  # noqa: E402
from host_safety import require_heavy_worker  # noqa: E402


REGISTRY_BUILDER_VERSION = "queryable_listening_review_export_registry_builder_v3"
SOURCE_PINS_VERSION = (
    "queryable_listening_review_export_registry_builder_source_pins_v1"
)
REGISTRY_BUILDER_SOURCE_PATH = Path(__file__).resolve()
SOURCE_PATHS = {
    "assignment_builder": Path(assignment_builder.__file__).resolve(),
    "handoff_auditor": Path(handoff_auditor.__file__).resolve(),
    "registry_builder": REGISTRY_BUILDER_SOURCE_PATH,
    "review_assembler": Path(review_assembler.__file__).resolve(),
    "review_ui_registry_builder": (
        SCRIPT_DIR / "build_queryable_listening_review_ui_registry.py"
    ).resolve(),
}
REGISTRY_FILENAME = "export_registry.json"
SUMMARY_FILENAME = "summary.json"
MERGED_EXPORT_DIRECTORY = "review_exports"
DECISIVE_LABELS = {"pass", "fail"}
HANDOFF_REPORT_KEYS = {
    "generated_at",
    "status",
    "auditor_version",
    "host",
    "worker_memory_bytes",
    "expected_maximum_assigned_audio_hours",
    "assigned_audio_hours",
    "reviewer_count",
    "review_rows",
    "shard_count",
    "inputs",
    "sources",
    "evidence_file_count",
    "audio_copied_or_decoded",
    "remote_action_taken",
    "candidate_audio_hours",
    "counted_hours",
    "final_accepted_hours",
    "ready_for_authorized_review_release",
    "production_host_policy",
    "counting_rule",
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def require_sha256(value: Any, label: str) -> str:
    text = str(value or "").strip()
    if len(text) != 64 or any(char not in "0123456789abcdef" for char in text):
        raise ValueError(f"{label} is not a lowercase SHA-256")
    return text


def require_positive_int(value: Any, label: str) -> int:
    if type(value) is not int or value < 1:
        raise ValueError(f"{label} must be a positive integer")
    return value


def require_nonnegative_int(value: Any, label: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{label} must be a nonnegative integer")
    return value


def require_nonnegative_float(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a nonnegative finite number")
    parsed = float(value)
    if not math.isfinite(parsed) or parsed < 0:
        raise ValueError(f"{label} must be a nonnegative finite number")
    return parsed


def verify_hash(path: Path, expected: str, label: str) -> str:
    expected = require_sha256(expected, f"expected {label} hash")
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"{label} is not a regular non-symlink file: {path}")
    actual = sha256_file(path)
    if actual != expected:
        raise ValueError(
            f"sha256 mismatch for {label} {path}: expected {expected}, got {actual}"
        )
    return actual


def evidence(path: Path, digest: str | None = None) -> dict[str, str]:
    return {
        "path": str(path.resolve()),
        "sha256": digest if digest is not None else sha256_file(path),
    }


def require_evidence_record(
    value: Any,
    label: str,
    expected_path: Path | None = None,
    expected_sha256: str | None = None,
) -> tuple[Path, str]:
    if not isinstance(value, dict) or set(value) != {"path", "sha256"}:
        raise ValueError(f"{label} evidence keys mismatch")
    path = Path(str(value.get("path") or ""))
    digest = require_sha256(value.get("sha256"), f"{label} hash")
    if not path.is_absolute() or path.resolve() != path:
        raise ValueError(f"{label} path must be canonical and absolute")
    if expected_path is not None and path != expected_path.resolve():
        raise ValueError(f"{label} path mismatch")
    if expected_sha256 is not None and digest != expected_sha256:
        raise ValueError(f"{label} hash mismatch")
    verify_hash(path, digest, label)
    return path, digest


def read_source_pins(path: Path, expected_sha256: str) -> tuple[dict[str, str], str]:
    pins_hash = verify_hash(path, expected_sha256, "source pins")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or set(value) != {"version", "sources"}:
        raise ValueError("source pins keys mismatch")
    if value.get("version") != SOURCE_PINS_VERSION:
        raise ValueError("source pins version mismatch")
    sources = value.get("sources")
    if not isinstance(sources, dict) or set(sources) != set(SOURCE_PATHS):
        raise ValueError("source pins source keys mismatch")
    result = {}
    for label, record in sources.items():
        if not isinstance(record, dict) or set(record) != {"sha256"}:
            raise ValueError(f"source pin {label} must contain only sha256")
        result[label] = require_sha256(record.get("sha256"), f"source pin {label}")
    return result, pins_hash


def verify_sources(pins: dict[str, str]) -> dict[str, str]:
    return {
        label: verify_hash(path, pins[label], f"{label} source")
        for label, path in SOURCE_PATHS.items()
    }


def count_sheet_rows(path: Path, reviewer_id: str) -> int:
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if tuple(reader.fieldnames or ()) != assignment_builder.SHEET_FIELDS:
            raise ValueError(f"reviewer sheet columns mismatch: {reviewer_id}")
        rows = 0
        for expected_index, row in enumerate(reader, 1):
            if (
                str(row.get("review_index") or "").strip() != str(expected_index)
                or any(
                    str(row.get(field) or "").strip()
                    for field in (
                        "label_audio_clean",
                        "label_text_match",
                        "label_single_speaker",
                        "notes",
                    )
                )
            ):
                raise ValueError(f"reviewer sheet evidence mismatch: {reviewer_id}")
            rows += 1
    return rows


def read_handoff_contract(
    handoff_path: Path,
    handoff_sha256: str,
    assignment_summary_path: Path,
    assignment_summary_sha256: str,
    assigned_reviewers: list[str],
    reviewer_rows: dict[str, int],
    source_hashes: dict[str, str],
) -> tuple[
    dict[str, list[dict[str, Any]]],
    dict[str, tuple[Path, str]],
]:
    handoff_hash = verify_hash(handoff_path, handoff_sha256, "review handoff audit")
    handoff = json.loads(handoff_path.read_text(encoding="utf-8"))
    if not isinstance(handoff, dict) or set(handoff) != HANDOFF_REPORT_KEYS:
        raise ValueError("review handoff audit keys mismatch")
    if (
        handoff.get("status") != "passed"
        or handoff.get("auditor_version") != handoff_auditor.AUDITOR_VERSION
        or handoff.get("ready_for_authorized_review_release") is not True
        or handoff.get("audio_copied_or_decoded") is not False
        or handoff.get("remote_action_taken") is not False
        or handoff.get("production_host_policy")
        != "remote_worker_only_not_orchestration_mac"
    ):
        raise ValueError("review handoff audit identity mismatch")
    for key in ("candidate_audio_hours", "counted_hours", "final_accepted_hours"):
        if handoff.get(key) != 0 or isinstance(handoff.get(key), bool):
            raise ValueError(f"review handoff audit {key} must be exactly zero")
    expected_maximum_hours = require_nonnegative_float(
        handoff.get("expected_maximum_assigned_audio_hours"),
        "review handoff maximum assigned hours",
    )
    if expected_maximum_hours <= 0:
        raise ValueError("review handoff maximum assigned hours must be positive")
    assigned_audio_hours = require_nonnegative_float(
        handoff.get("assigned_audio_hours"),
        "review handoff assigned hours",
    )
    if assigned_audio_hours > expected_maximum_hours + 1e-12:
        raise ValueError("review handoff assigned hours exceed approved maximum")
    if (
        require_nonnegative_int(handoff.get("reviewer_count"), "handoff reviewer count")
        != len(assigned_reviewers)
        or require_nonnegative_int(handoff.get("review_rows"), "handoff review rows")
        != sum(reviewer_rows.values())
    ):
        raise ValueError("review handoff assignment coverage mismatch")
    inputs = handoff.get("inputs")
    if not isinstance(inputs, dict) or set(inputs) != {
        "assignment_summary",
        "review_ui_registry_summary",
        "review_ui_registry",
        "source_pins",
    }:
        raise ValueError("review handoff audit input keys mismatch")
    assignment_path, assignment_hash = require_evidence_record(
        inputs["assignment_summary"],
        "handoff assignment summary",
        assignment_summary_path,
        assignment_summary_sha256,
    )
    registry_summary_path, registry_summary_hash = require_evidence_record(
        inputs["review_ui_registry_summary"],
        "handoff review UI registry summary",
    )
    registry_path, registry_hash = require_evidence_record(
        inputs["review_ui_registry"],
        "handoff review UI registry",
    )
    handoff_pins_path, handoff_pins_hash = require_evidence_record(
        inputs["source_pins"],
        "handoff source pins",
    )
    sources = handoff.get("sources")
    if not isinstance(sources, dict) or set(sources) != {"auditor", "registry_builder"}:
        raise ValueError("review handoff audit source keys mismatch")
    handoff_auditor_path, handoff_auditor_hash = require_evidence_record(
        sources["auditor"],
        "handoff auditor source",
        SOURCE_PATHS["handoff_auditor"],
        source_hashes["handoff_auditor"],
    )
    ui_registry_builder_path, ui_registry_builder_hash = require_evidence_record(
        sources["registry_builder"],
        "review UI registry builder source",
        SOURCE_PATHS["review_ui_registry_builder"],
        source_hashes["review_ui_registry_builder"],
    )

    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    if not isinstance(registry, dict) or set(registry) != {
        "version",
        "assignment_summary_sha256",
        "maximum_assigned_audio_hours",
        "assigned_audio_hours",
        "reviewers",
    }:
        raise ValueError("review UI registry keys mismatch")
    if (
        registry.get("version") != handoff_auditor.REGISTRY_VERSION
        or registry.get("assignment_summary_sha256") != assignment_hash
        or registry.get("maximum_assigned_audio_hours") != expected_maximum_hours
        or registry.get("assigned_audio_hours") != assigned_audio_hours
    ):
        raise ValueError("review UI registry identity mismatch")
    reviewers = registry.get("reviewers")
    if not isinstance(reviewers, list):
        raise ValueError("review UI registry reviewers must be an array")
    reviewer_ids = [
        str(reviewer.get("reviewer_id") or "")
        if isinstance(reviewer, dict)
        else ""
        for reviewer in reviewers
    ]
    if reviewer_ids != assigned_reviewers:
        raise ValueError("review UI registry reviewer coverage mismatch")

    expected_parts: dict[str, list[dict[str, Any]]] = {}
    total_shards = 0
    for reviewer in reviewers:
        if not isinstance(reviewer, dict) or set(reviewer) != {
            "reviewer_id",
            "review_rows",
            "assigned_audio_hours",
            "review_ui_summary",
            "review_ui_summary_sha256",
            "shards",
        }:
            raise ValueError("review UI registry reviewer keys mismatch")
        reviewer_id = reviewer["reviewer_id"]
        if (
            require_positive_int(
                reviewer.get("review_rows"),
                f"review UI registry {reviewer_id} rows",
            )
            != reviewer_rows[reviewer_id]
        ):
            raise ValueError(f"review UI registry row count mismatch: {reviewer_id}")
        shards = reviewer.get("shards")
        if not isinstance(shards, list) or not shards:
            raise ValueError(f"review UI registry shards are empty: {reviewer_id}")
        expected_parts[reviewer_id] = []
        next_review_index = 1
        for expected_index, shard in enumerate(shards, 1):
            if not isinstance(shard, dict) or set(shard) != {
                "shard_index",
                "start_review_index",
                "end_review_index",
                "review_rows",
                "assigned_audio_hours",
                "review_html",
                "review_html_sha256",
                "expected_export_filename",
            }:
                raise ValueError(
                    f"review UI registry shard keys mismatch: {reviewer_id}"
                )
            shard_index = require_positive_int(
                shard.get("shard_index"),
                f"review UI registry {reviewer_id} shard index",
            )
            start = require_positive_int(
                shard.get("start_review_index"),
                f"review UI registry {reviewer_id} shard start",
            )
            end = require_positive_int(
                shard.get("end_review_index"),
                f"review UI registry {reviewer_id} shard end",
            )
            rows = require_positive_int(
                shard.get("review_rows"),
                f"review UI registry {reviewer_id} shard rows",
            )
            filename = f"{reviewer_id}.part-{expected_index:05d}.jsonl"
            require_sha256(
                shard.get("review_html_sha256"),
                f"review UI registry {reviewer_id} HTML hash",
            )
            if (
                shard_index != expected_index
                or start != next_review_index
                or end != start + rows - 1
                or end > reviewer_rows[reviewer_id]
                or shard.get("expected_export_filename") != filename
            ):
                raise ValueError(f"review UI registry shard mismatch: {reviewer_id}")
            expected_parts[reviewer_id].append(
                {
                    "filename": filename,
                    "start_review_index": start,
                    "end_review_index": end,
                    "rows": rows,
                }
            )
            next_review_index = end + 1
            total_shards += 1
        if next_review_index != reviewer_rows[reviewer_id] + 1:
            raise ValueError(f"review UI registry shard coverage mismatch: {reviewer_id}")
    if require_nonnegative_int(handoff.get("shard_count"), "handoff shard count") != total_shards:
        raise ValueError("review handoff shard count mismatch")
    return expected_parts, {
        "review_handoff_audit": (handoff_path.resolve(), handoff_hash),
        "review_ui_registry": (registry_path, registry_hash),
        "review_ui_registry_summary": (registry_summary_path, registry_summary_hash),
        "handoff_source_pins": (handoff_pins_path, handoff_pins_hash),
        "handoff_auditor_source": (handoff_auditor_path, handoff_auditor_hash),
        "review_ui_registry_builder_source": (
            ui_registry_builder_path,
            ui_registry_builder_hash,
        ),
        "handoff_assignment_summary": (assignment_path, assignment_hash),
    }


def strict_jsonl_rows(path: Path) -> Iterator[tuple[int, dict[str, Any]]]:
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                raise ValueError(f"{path}:{line_number}: blank JSONL row")
            try:
                value = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_number}: invalid JSON") from exc
            if not isinstance(value, dict):
                raise ValueError(f"{path}:{line_number}: expected a JSON object")
            yield line_number, value


def strict_chunk_rows(
    paths: list[Path],
) -> Iterator[tuple[Path, int, dict[str, Any]]]:
    for path in paths:
        for line_number, value in strict_jsonl_rows(path):
            yield path, line_number, value


def timestamp_key(value: Any, label: str) -> tuple[str, datetime]:
    text = review_assembler.require_timestamp(value, label)
    parsed = datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(timezone.utc)
    return text, parsed


def validate_and_merge_export(
    sheet_path: Path,
    export_paths: list[Path],
    expected_parts: list[dict[str, Any]],
    merged_path: Path,
    reviewer_id: str,
) -> tuple[int, str, str, dict[Path, int]]:
    earliest: tuple[datetime, str] | None = None
    latest: tuple[datetime, str] | None = None
    rows = 0
    chunk_rows = {path: 0 for path in export_paths}
    with (
        sheet_path.open(encoding="utf-8", newline="") as sheet_handle,
        merged_path.open("w", encoding="utf-8") as merged_handle,
    ):
        sheet_reader = csv.DictReader(sheet_handle, delimiter="\t")
        if tuple(sheet_reader.fieldnames or ()) != assignment_builder.SHEET_FIELDS:
            raise ValueError(f"reviewer sheet columns mismatch: {reviewer_id}")
        pairs = zip_longest(sheet_reader, strict_chunk_rows(export_paths))
        for expected_index, (sheet_row, export_item) in enumerate(pairs, 1):
            if sheet_row is None:
                raise ValueError(f"review export has extra rows: {reviewer_id}")
            if export_item is None:
                raise ValueError(f"review export is missing rows: {reviewer_id}")
            export_path, line_number, export_row = export_item
            if (
                set(export_row) - review_assembler.EXPORT_OPTIONAL_KEYS
                != review_assembler.EXPORT_REQUIRED_KEYS
            ):
                raise ValueError(
                    f"{export_path}:{line_number}: review export keys mismatch"
                )
            assignment_id = str(sheet_row.get("assignment_id") or "").strip()
            segment_id = str(sheet_row.get("id") or "").strip()
            if (
                str(sheet_row.get("review_index") or "").strip()
                != str(expected_index)
                or str(export_row.get("review_index") or "").strip()
                != str(expected_index)
                or str(export_row.get("assignment_id") or "").strip()
                != assignment_id
                or str(export_row.get("id") or "").strip() != segment_id
                or str(export_row.get("reviewer_id") or "").strip()
                != reviewer_id
            ):
                raise ValueError(f"review assignment/order mismatch: {reviewer_id}")
            if export_row.get("full_playback_confirmed") is not True:
                raise ValueError(
                    f"{assignment_id}: full_playback_confirmed must be the JSON boolean true"
                )
            for field in (
                "label_audio_clean",
                "label_text_match",
                "label_single_speaker",
            ):
                if str(export_row.get(field) or "").strip().lower() not in DECISIVE_LABELS:
                    raise ValueError(f"{assignment_id}: {field} must be pass or fail")
            notes = export_row.get("notes")
            if notes is not None and not isinstance(notes, str):
                raise ValueError(f"{assignment_id}: notes must be a JSON string")
            timestamp_text, timestamp = timestamp_key(
                export_row.get("reviewed_at"), f"{assignment_id}: reviewed_at"
            )
            if earliest is None or timestamp < earliest[0]:
                earliest = (timestamp, timestamp_text)
            if latest is None or timestamp > latest[0]:
                latest = (timestamp, timestamp_text)
            merged_handle.write(
                json.dumps(
                    export_row,
                    ensure_ascii=False,
                    separators=(",", ":"),
                    sort_keys=True,
                )
                + "\n"
            )
            chunk_rows[export_path] += 1
            rows += 1
    if not rows or earliest is None or latest is None:
        raise ValueError(f"review export is empty: {reviewer_id}")
    for export_path, part_rows in chunk_rows.items():
        if part_rows == 0:
            raise ValueError(f"review export part is empty: {export_path.name}")
    for export_path, expected_part in zip(export_paths, expected_parts, strict=True):
        if chunk_rows[export_path] != expected_part["rows"]:
            raise ValueError(
                f"review export part row count mismatch: {export_path.name}: "
                f"expected {expected_part['rows']}, got {chunk_rows[export_path]}"
            )
    return rows, earliest[1], latest[1], chunk_rows


def require_export_root(path_value: Path) -> Path:
    path = path_value.resolve()
    if not path_value.is_dir() or path_value.is_symlink():
        raise ValueError("export root is not a non-symlink directory")
    return path


def discover_export_chunks(
    export_root: Path,
    expected_parts: dict[str, list[dict[str, Any]]],
) -> dict[str, list[Path]]:
    expected_names = {
        part["filename"]
        for reviewer_parts in expected_parts.values()
        for part in reviewer_parts
    }
    actual_names = {path.name for path in export_root.iterdir()}
    missing = sorted(expected_names - actual_names)
    unexpected = sorted(actual_names - expected_names)
    if missing or unexpected:
        raise ValueError(
            "export root coverage mismatch: "
            f"missing={missing}, unexpected={unexpected}"
        )
    return {
        reviewer_id: [
            export_root / part["filename"] for part in reviewer_parts
        ]
        for reviewer_id, reviewer_parts in expected_parts.items()
    }


def build(
    assignment_summary_path: Path,
    assignment_summary_sha256: str,
    review_handoff_audit_path: Path,
    review_handoff_audit_sha256: str,
    export_root_value: Path,
    source_pins_path: Path,
    source_pins_sha256: str,
    output_root_value: Path,
) -> dict[str, Any]:
    worker_memory_bytes = require_heavy_worker(
        "production queryable listening review export registry construction"
    )
    source_pins, source_pins_hash = read_source_pins(
        source_pins_path, source_pins_sha256
    )
    source_hashes = verify_sources(source_pins)
    (
        assignment_summary,
        assignment_summary_hash,
        assignment_records,
        sheets,
        nested_records,
    ) = review_assembler.read_assignment_summary(
        assignment_summary_path,
        assignment_summary_sha256,
        source_hashes["assignment_builder"],
    )
    export_root = require_export_root(export_root_value)
    reviewer_rows = {
        reviewer_id: count_sheet_rows(sheets[reviewer_id][0], reviewer_id)
        for reviewer_id in assignment_summary["active_reviewers"]
    }
    assigned_reviewers = sorted(
        reviewer_id for reviewer_id, rows in reviewer_rows.items() if rows
    )
    expected_parts, handoff_records = read_handoff_contract(
        review_handoff_audit_path,
        review_handoff_audit_sha256,
        assignment_summary_path,
        assignment_summary_hash,
        assigned_reviewers,
        {reviewer_id: reviewer_rows[reviewer_id] for reviewer_id in assigned_reviewers},
        source_hashes,
    )
    export_chunks = discover_export_chunks(export_root, expected_parts)
    for reviewer_id, chunk_paths in export_chunks.items():
        for chunk_path in chunk_paths:
            if not chunk_path.is_file() or chunk_path.is_symlink():
                raise ValueError(
                    "review export part is not a regular non-symlink file: "
                    f"{reviewer_id}: {chunk_path.name}"
                )

    output_root = output_root_value.resolve()
    output_parent = output_root.parent
    output_parent.mkdir(parents=True, exist_ok=True)
    if os.path.lexists(output_root):
        raise ValueError(f"output root already exists: {output_root}")
    lock_path = output_parent / f".{output_root.name}.review-export-registry.lock"
    try:
        lock_path.mkdir()
    except FileExistsError as exc:
        raise ValueError(f"review export registry lock already exists: {lock_path}") from exc

    staging_root: Path | None = None
    try:
        staging_root = Path(
            tempfile.mkdtemp(prefix=f".{output_root.name}.staging-", dir=output_parent)
        )
        merged_root = staging_root / MERGED_EXPORT_DIRECTORY
        merged_root.mkdir()
        export_records: dict[str, dict[str, Any]] = {}
        source_chunk_records: dict[str, list[dict[str, Any]]] = {}
        total_rows = 0
        for reviewer_id in assigned_reviewers:
            chunk_paths = export_chunks[reviewer_id]
            initial_chunks = [
                {"path": str(path), "sha256": sha256_file(path)}
                for path in chunk_paths
            ]
            merged_filename = f"{reviewer_id}.jsonl"
            merged_path = merged_root / merged_filename
            rows, earliest, latest, chunk_rows = validate_and_merge_export(
                sheets[reviewer_id][0],
                chunk_paths,
                expected_parts[reviewer_id],
                merged_path,
                reviewer_id,
            )
            if rows != reviewer_rows[reviewer_id]:
                raise ValueError(f"review export row count mismatch: {reviewer_id}")
            merged_hash = sha256_file(merged_path)
            final_merged_path = output_root / MERGED_EXPORT_DIRECTORY / merged_filename
            source_chunk_records[reviewer_id] = [
                {
                    **record,
                    "rows": chunk_rows[Path(record["path"])],
                    "start_review_index": expected_part["start_review_index"],
                    "end_review_index": expected_part["end_review_index"],
                }
                for record, expected_part in zip(
                    initial_chunks,
                    expected_parts[reviewer_id],
                    strict=True,
                )
            ]
            export_records[reviewer_id] = {
                "path": str(final_merged_path),
                "sha256": merged_hash,
                "rows": rows,
                "earliest_reviewed_at": earliest,
                "latest_reviewed_at": latest,
                "source_chunks": source_chunk_records[reviewer_id],
            }
            total_rows += rows
        if total_rows != assignment_summary["assignment_rows"]:
            raise ValueError("completed review coverage does not match assignments")

        registry = {
            "version": review_assembler.EXPORT_REGISTRY_VERSION,
            "assignment_summary_sha256": assignment_summary_hash,
            "exports": [
                {
                    "reviewer_id": reviewer_id,
                    "review_export": record["path"],
                    "review_export_sha256": record["sha256"],
                }
                for reviewer_id, record in sorted(export_records.items())
            ],
        }
        registry_path = staging_root / REGISTRY_FILENAME
        registry_path.write_text(
            json.dumps(registry, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        registry_hash = sha256_file(registry_path)
        inputs = {
            "assignment_summary": evidence(
                assignment_summary_path, assignment_summary_hash
            ),
            "review_handoff_audit": evidence(
                review_handoff_audit_path,
                handoff_records["review_handoff_audit"][1],
            ),
            "review_ui_registry": evidence(
                *handoff_records["review_ui_registry"]
            ),
            "review_ui_registry_summary": evidence(
                *handoff_records["review_ui_registry_summary"]
            ),
            "source_pins": evidence(source_pins_path, source_pins_hash),
        }
        sources = {
            label: evidence(SOURCE_PATHS[label], source_hashes[label])
            for label in sorted(SOURCE_PATHS)
        }
        closing_records = {
            **inputs,
            **sources,
            **{
                f"assignment_{name}": evidence(path, digest)
                for name, (path, digest) in assignment_records.items()
            },
            **{
                f"sheet_{name}": evidence(path, digest)
                for name, (path, digest) in sheets.items()
            },
            **{
                f"nested_{name}": evidence(path, digest)
                for name, (path, digest) in nested_records.items()
            },
            **{
                f"handoff_{name}": evidence(path, digest)
                for name, (path, digest) in handoff_records.items()
            },
            **{
                f"export_part_{reviewer_id}_{part_index:05d}": {
                    "path": chunk_record["path"],
                    "sha256": chunk_record["sha256"],
                }
                for reviewer_id, chunk_records in source_chunk_records.items()
                for part_index, chunk_record in enumerate(chunk_records, 1)
            },
        }
        for label, record in closing_records.items():
            if sha256_file(Path(record["path"])) != record["sha256"]:
                raise ValueError(f"{label} changed before registry completion")
        result = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "status": "complete",
            "registry_builder_version": REGISTRY_BUILDER_VERSION,
            "host": socket.gethostname(),
            "worker_memory_bytes": worker_memory_bytes,
            "output_root": str(output_root),
            "assignment_rows": assignment_summary["assignment_rows"],
            "review_rows": total_rows,
            "reviewer_count": len(export_records),
            "source_export_part_count": sum(
                len(records) for records in source_chunk_records.values()
            ),
            "registry": {
                "path": str(output_root / REGISTRY_FILENAME),
                "sha256": registry_hash,
            },
            "review_exports": export_records,
            "inputs": inputs,
            "sources": sources,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
            "ready_for_review_assembly": True,
            "production_host_policy": "remote_worker_only_not_orchestration_mac",
            "counting_rule": (
                "Registry construction seals completed review exports and counts zero "
                "hours. The exports must still pass assignment-bound assembly, the "
                "independent listening audit, and the v4 counting receipt."
            ),
        }
        (staging_root / SUMMARY_FILENAME).write_text(
            json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        os.rename(staging_root, output_root)
        staging_root = None
        return result
    except BaseException:
        if staging_root is not None:
            shutil.rmtree(staging_root, ignore_errors=True)
        raise
    finally:
        lock_path.rmdir()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assignment-summary", required=True, type=Path)
    parser.add_argument("--assignment-summary-sha256", required=True)
    parser.add_argument("--review-handoff-audit", required=True, type=Path)
    parser.add_argument("--review-handoff-audit-sha256", required=True)
    parser.add_argument("--export-root", required=True, type=Path)
    parser.add_argument("--source-pins", required=True, type=Path)
    parser.add_argument("--source-pins-sha256", required=True)
    parser.add_argument("--output-root", required=True, type=Path)
    args = parser.parse_args()
    result = build(
        args.assignment_summary,
        args.assignment_summary_sha256,
        args.review_handoff_audit,
        args.review_handoff_audit_sha256,
        args.export_root,
        args.source_pins,
        args.source_pins_sha256,
        args.output_root,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
