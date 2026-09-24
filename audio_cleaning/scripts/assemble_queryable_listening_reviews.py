#!/usr/bin/env python3
"""Assemble assignment-bound reviewer exports into a canonical listening ledger."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import shutil
import socket
import sqlite3
import sys
import tempfile
from collections import Counter
from datetime import datetime, timezone
from itertools import zip_longest
from pathlib import Path
from typing import Any, Iterator


SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
sys.path.insert(0, str(SCRIPT_DIR.parent))

import build_queryable_listening_assignments as assignment_builder  # noqa: E402
from host_safety import require_heavy_worker  # noqa: E402


ASSEMBLER_VERSION = "queryable_listening_review_assembler_v3"
EXPORT_REGISTRY_VERSION = "queryable_listening_review_export_registry_v2"
SOURCE_PINS_VERSION = "queryable_listening_review_assembler_source_pins_v1"
ASSEMBLER_SOURCE_PATH = Path(__file__).resolve()
SOURCE_PATHS = {
    "assembler": ASSEMBLER_SOURCE_PATH,
    "assignment_builder": Path(assignment_builder.__file__).resolve(),
}
ASSIGNMENT_SUMMARY_KEYS = {
    "generated_at",
    "status",
    "builder_version",
    "host",
    "worker_memory_bytes",
    "output_root",
    "assignment_seed",
    "minimum_passes",
    "active_reviewers",
    "active_reviewer_count",
    "final_segments",
    "assignment_rows",
    "minimum_assignments_per_reviewer",
    "maximum_assignments_per_reviewer",
    "assignments",
    "reviewer_sheets",
    "inputs",
    "sources",
    "candidate_audio_hours",
    "counted_hours",
    "final_accepted_hours",
    "ready_for_human_review",
    "production_host_policy",
    "counting_rule",
}
ASSIGNMENT_INPUT_KEYS = {
    "packaging_summary",
    "reviewer_roster",
    "review_protocol",
    "source_pins",
}
ASSIGNMENT_SOURCE_KEYS = {"builder", "packaging_summary_reader"}
EXPORT_REQUIRED_KEYS = {
    "assignment_id",
    "id",
    "review_index",
    "reviewer_id",
    "reviewed_at",
    "full_playback_confirmed",
    "label_audio_clean",
    "label_text_match",
    "label_single_speaker",
}
EXPORT_OPTIONAL_KEYS = {"notes"}
DECISIVE_LABELS = {"pass": True, "fail": False}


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


def read_json(path: Path, expected_sha256: str, label: str) -> tuple[dict[str, Any], str]:
    digest = verify_hash(path, expected_sha256, label)
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be a JSON object")
    return value, digest


def read_source_pins(path: Path, expected_sha256: str) -> tuple[dict[str, str], str]:
    value, pins_hash = read_json(path, expected_sha256, "source pins")
    if value.get("version") != SOURCE_PINS_VERSION:
        raise ValueError("source pins version mismatch")
    sources = value.get("sources")
    if not isinstance(sources, dict) or set(sources) != set(SOURCE_PATHS):
        raise ValueError("source pins keys mismatch")
    pins = {}
    for label, record in sources.items():
        if not isinstance(record, dict) or set(record) != {"sha256"}:
            raise ValueError(f"source pin {label} must contain only sha256")
        pins[label] = require_sha256(record.get("sha256"), f"source pin {label}")
    return pins, pins_hash


def verify_sources(pins: dict[str, str]) -> dict[str, str]:
    return {
        label: verify_hash(path, pins[label], f"{label} source")
        for label, path in SOURCE_PATHS.items()
    }


def evidence(path: Path, digest: str | None = None) -> dict[str, str]:
    return {
        "path": str(path.resolve()),
        "sha256": digest if digest is not None else sha256_file(path),
    }


def require_zero(value: Any, label: str) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != 0:
        raise ValueError(f"{label} must be exactly zero")


def read_evidence_records(
    value: Any, expected_keys: set[str], label: str
) -> dict[str, tuple[Path, str]]:
    if not isinstance(value, dict) or set(value) != expected_keys:
        raise ValueError(f"{label} evidence keys mismatch")
    records = {}
    for name, record in value.items():
        if not isinstance(record, dict) or set(record) != {"path", "sha256"}:
            raise ValueError(f"{label} evidence {name} keys mismatch")
        path = Path(str(record.get("path") or ""))
        if not path.is_absolute() or path.resolve() != path:
            raise ValueError(f"{label} evidence {name} path is not canonical absolute")
        digest = verify_hash(
            path,
            require_sha256(record.get("sha256"), f"{label} evidence {name}"),
            f"{label} evidence {name}",
        )
        records[name] = (path, digest)
    return records


def read_assignment_summary(
    path: Path, expected_sha256: str, assignment_builder_hash: str
) -> tuple[
    dict[str, Any],
    str,
    dict[str, tuple[Path, str]],
    dict[str, tuple[Path, str]],
    dict[str, tuple[Path, str]],
]:
    value, summary_hash = read_json(path, expected_sha256, "assignment summary")
    if set(value) != ASSIGNMENT_SUMMARY_KEYS:
        raise ValueError("assignment summary keys mismatch")
    if (
        value.get("status") != "complete"
        or value.get("builder_version") != assignment_builder.BUILDER_VERSION
        or value.get("ready_for_human_review") is not True
    ):
        raise ValueError("assignment summary readiness mismatch")
    for key in ("candidate_audio_hours", "counted_hours", "final_accepted_hours"):
        require_zero(value.get(key), f"assignment summary {key}")
    active_reviewers = value.get("active_reviewers")
    if (
        not isinstance(active_reviewers, list)
        or not active_reviewers
        or active_reviewers != sorted(set(active_reviewers))
        or value.get("active_reviewer_count") != len(active_reviewers)
    ):
        raise ValueError("assignment summary active reviewers mismatch")
    for key in ("minimum_passes", "final_segments", "assignment_rows"):
        field = value.get(key)
        if isinstance(field, bool) or not isinstance(field, int) or field < 0:
            raise ValueError(f"assignment summary {key} is invalid")
    if value["minimum_passes"] < 1:
        raise ValueError("assignment summary minimum passes is invalid")
    if value["assignment_rows"] != value["final_segments"] * value["minimum_passes"]:
        raise ValueError("assignment summary coverage mismatch")

    assignments = read_evidence_records(
        {"assignments": value.get("assignments")},
        {"assignments"},
        "assignment ledger",
    )
    sheets = read_evidence_records(
        value.get("reviewer_sheets"), set(active_reviewers), "reviewer sheet"
    )
    inputs = read_evidence_records(
        value.get("inputs"), ASSIGNMENT_INPUT_KEYS, "assignment input"
    )
    sources = read_evidence_records(
        value.get("sources"), ASSIGNMENT_SOURCE_KEYS, "assignment source"
    )
    if sources["builder"] != (
        SOURCE_PATHS["assignment_builder"],
        assignment_builder_hash,
    ):
        raise ValueError("assignment summary builder source mismatch")
    return value, summary_hash, assignments, sheets, {**inputs, **sources}


def require_timestamp(value: Any, label: str) -> str:
    text = str(value or "").strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{label} is not an ISO 8601 timestamp") from exc
    if not text or parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{label} must include an explicit timezone")
    return text


def read_export_registry(
    path: Path,
    expected_sha256: str,
    assignment_summary_sha256: str,
) -> tuple[dict[str, dict[str, Any]], str]:
    value, registry_hash = read_json(path, expected_sha256, "export registry")
    if set(value) != {"version", "assignment_summary_sha256", "exports"}:
        raise ValueError("export registry keys mismatch")
    if value.get("version") != EXPORT_REGISTRY_VERSION:
        raise ValueError("export registry version mismatch")
    if value.get("assignment_summary_sha256") != assignment_summary_sha256:
        raise ValueError("export registry assignment summary hash mismatch")
    exports = value.get("exports")
    if not isinstance(exports, list):
        raise ValueError("export registry exports must be a list")
    records = {}
    for index, record in enumerate(exports, 1):
        expected_keys = {"reviewer_id", "review_export", "review_export_sha256"}
        if not isinstance(record, dict) or set(record) != expected_keys:
            raise ValueError(f"export registry row {index} keys mismatch")
        reviewer_id = str(record.get("reviewer_id") or "").strip()
        if not reviewer_id or reviewer_id in records:
            raise ValueError(f"duplicate or empty export reviewer: {reviewer_id}")
        export_path = Path(str(record.get("review_export") or ""))
        if not export_path.is_absolute() or export_path.resolve() != export_path:
            raise ValueError(f"export registry row {index} path is not canonical absolute")
        export_hash = verify_hash(
            export_path,
            record.get("review_export_sha256"),
            f"review export {reviewer_id}",
        )
        records[reviewer_id] = {
            "reviewer_id": reviewer_id,
            "path": export_path,
            "sha256": export_hash,
        }
    return records, registry_hash


def read_protocol_identity(path: Path, expected_sha256: str) -> tuple[str, str]:
    value, protocol_hash = read_json(path, expected_sha256, "review protocol")
    version = str(value.get("version") or "").strip()
    if not version:
        raise ValueError("review protocol version is empty")
    return version, protocol_hash


def create_database(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA synchronous=FULL")
    connection.execute(
        """
        CREATE TABLE assignments (
            assignment_id TEXT PRIMARY KEY,
            segment_id TEXT NOT NULL,
            reviewer_id TEXT NOT NULL,
            pass_index INTEGER NOT NULL,
            protocol_version TEXT NOT NULL,
            protocol_sha256 TEXT NOT NULL,
            audio_file TEXT NOT NULL,
            text_value TEXT NOT NULL,
            duration_text TEXT NOT NULL,
            speaker_id TEXT NOT NULL,
            source_value TEXT NOT NULL,
            sheet_seen INTEGER NOT NULL DEFAULT 0,
            export_seen INTEGER NOT NULL DEFAULT 0,
            UNIQUE(segment_id, reviewer_id),
            UNIQUE(segment_id, pass_index)
        )
        """
    )
    return connection


def jsonl_rows(path: Path) -> Iterator[tuple[int, dict[str, Any]]]:
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            value = json.loads(line)
            if not isinstance(value, dict):
                raise ValueError(f"{path}:{line_number}: expected a JSON object")
            yield line_number, value


def index_assignments(
    connection: sqlite3.Connection,
    path: Path,
    active_reviewers: set[str],
    minimum_passes: int,
    expected_protocol_version: str,
    expected_protocol_sha256: str,
) -> int:
    rows = 0
    expected_keys = set(assignment_builder.ASSIGNMENT_FIELDS)
    for line_number, value in jsonl_rows(path):
        if set(value) != expected_keys:
            raise ValueError(f"{path}:{line_number}: assignment keys mismatch")
        assignment_id = str(value.get("assignment_id") or "").strip()
        segment_id = str(value.get("segment_id") or "").strip()
        reviewer_id = str(value.get("reviewer_id") or "").strip()
        row_protocol_version = str(
            value.get("review_protocol_version") or ""
        ).strip()
        row_protocol_sha256 = require_sha256(
            value.get("review_protocol_sha256"),
            f"{path}:{line_number}: review protocol",
        )
        pass_index = value.get("pass_index")
        audio_file = str(value.get("audio_file") or "").strip()
        text_value = str(value.get("text") or "")
        duration_sec = value.get("duration_sec")
        speaker_id = str(value.get("speaker_global_id") or "").strip()
        source_value = str(value.get("source") or "").strip()
        if (
            not assignment_id
            or not segment_id
            or not reviewer_id
            or not row_protocol_version
            or isinstance(pass_index, bool)
            or not isinstance(pass_index, int)
            or pass_index < 1
            or pass_index > minimum_passes
            or not audio_file
            or not text_value.strip()
            or isinstance(duration_sec, bool)
            or not isinstance(duration_sec, (int, float))
            or not math.isfinite(float(duration_sec))
            or float(duration_sec) <= 0
            or not speaker_id
            or not source_value
        ):
            raise ValueError(f"{path}:{line_number}: invalid assignment identity")
        if reviewer_id not in active_reviewers:
            raise ValueError(f"{path}:{line_number}: inactive assignment reviewer")
        if (
            row_protocol_version != expected_protocol_version
            or row_protocol_sha256 != expected_protocol_sha256
        ):
            raise ValueError(f"{path}:{line_number}: assignment protocol mismatch")
        try:
            connection.execute(
                "INSERT INTO assignments "
                "(assignment_id, segment_id, reviewer_id, pass_index, "
                "protocol_version, protocol_sha256, audio_file, text_value, "
                "duration_text, speaker_id, source_value) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    assignment_id,
                    segment_id,
                    reviewer_id,
                    pass_index,
                    row_protocol_version,
                    row_protocol_sha256,
                    audio_file,
                    text_value,
                    str(duration_sec),
                    speaker_id,
                    source_value,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"duplicate assignment identity: {assignment_id}") from exc
        rows += 1
    connection.commit()
    return rows


def validate_assignment_index(
    connection: sqlite3.Connection, summary: dict[str, Any]
) -> None:
    segment_rows = connection.execute(
        "SELECT COUNT(DISTINCT segment_id) FROM assignments"
    ).fetchone()[0]
    coverage_errors = connection.execute(
        "SELECT COUNT(*) FROM ("
        "SELECT segment_id FROM assignments GROUP BY segment_id "
        "HAVING COUNT(*) != ? OR MIN(pass_index) != 1 OR MAX(pass_index) != ?)",
        (summary["minimum_passes"], summary["minimum_passes"]),
    ).fetchone()[0]
    if segment_rows != summary["final_segments"] or coverage_errors:
        raise ValueError("assignment ledger pass coverage mismatch")
    reviewer_counts = dict(
        connection.execute(
            "SELECT reviewer_id, COUNT(*) FROM assignments GROUP BY reviewer_id"
        )
    )
    counts = [
        reviewer_counts.get(reviewer_id, 0)
        for reviewer_id in summary["active_reviewers"]
    ]
    if (
        min(counts, default=0) != summary["minimum_assignments_per_reviewer"]
        or max(counts, default=0) != summary["maximum_assignments_per_reviewer"]
    ):
        raise ValueError("assignment ledger reviewer-count mismatch")


def parse_label(value: Any, label: str) -> bool:
    text = str(value or "").strip().lower()
    if text not in DECISIVE_LABELS:
        raise ValueError(f"{label} must be pass or fail")
    return DECISIVE_LABELS[text]


def review_id(provenance: dict[str, Any]) -> str:
    canonical = json.dumps(provenance, sort_keys=True, separators=(",", ":"))
    return "review_" + hashlib.sha256(canonical.encode()).hexdigest()


def read_export_rows(path: Path) -> Iterator[tuple[int, dict[str, Any]]]:
    yield from jsonl_rows(path)


def assemble_reviewer(
    connection: sqlite3.Connection,
    reviewer_id: str,
    sheet_path: Path,
    sheet_sha256: str,
    export: dict[str, Any] | None,
    ledger_handle: Any,
) -> tuple[int, Counter[str]]:
    with sheet_path.open(encoding="utf-8", newline="") as sheet_handle:
        sheet_reader = csv.DictReader(sheet_handle, delimiter="\t")
        if tuple(sheet_reader.fieldnames or ()) != assignment_builder.SHEET_FIELDS:
            raise ValueError(f"reviewer sheet columns mismatch: {reviewer_id}")
        export_rows = (
            read_export_rows(export["path"]) if export is not None else iter(())
        )
        rows = 0
        statuses: Counter[str] = Counter()
        for review_index, pair in enumerate(
            zip_longest(sheet_reader, export_rows), 1
        ):
            sheet_row, export_item = pair
            if sheet_row is None:
                raise ValueError(f"review export has extra rows: {reviewer_id}")
            if export_item is None:
                raise ValueError(f"review export is missing rows: {reviewer_id}")
            line_number, export_row = export_item
            if set(export_row) - EXPORT_OPTIONAL_KEYS != EXPORT_REQUIRED_KEYS:
                raise ValueError(
                    f"{export['path']}:{line_number}: review export keys mismatch"
                )
            assignment_id = str(sheet_row.get("assignment_id") or "").strip()
            segment_id = str(sheet_row.get("id") or "").strip()
            if (
                str(sheet_row.get("review_index") or "").strip()
                != str(review_index)
                or str(export_row.get("review_index") or "").strip()
                != str(review_index)
                or str(export_row.get("assignment_id") or "").strip()
                != assignment_id
                or str(export_row.get("id") or "").strip() != segment_id
                or str(export_row.get("reviewer_id") or "").strip()
                != reviewer_id
            ):
                raise ValueError(f"review assignment/order mismatch: {reviewer_id}")
            assignment = connection.execute(
                "SELECT segment_id, reviewer_id, pass_index, protocol_version, "
                "protocol_sha256, audio_file, text_value, duration_text, "
                "speaker_id, source_value, sheet_seen, export_seen "
                "FROM assignments WHERE assignment_id = ?",
                (assignment_id,),
            ).fetchone()
            if assignment is None:
                raise ValueError(f"unknown assignment_id: {assignment_id}")
            (
                expected_segment,
                expected_reviewer,
                expected_pass,
                protocol_version,
                protocol_sha256,
                expected_audio_file,
                expected_text,
                expected_duration,
                expected_speaker,
                expected_source,
                sheet_seen,
                export_seen,
            ) = assignment
            if (
                expected_segment != segment_id
                or expected_reviewer != reviewer_id
                or str(sheet_row.get("pass_index") or "").strip()
                != str(expected_pass)
                or str(sheet_row.get("review_protocol_version") or "").strip()
                != protocol_version
                or str(sheet_row.get("review_protocol_sha256") or "").strip()
                != protocol_sha256
                or str(sheet_row.get("audio_file") or "") != expected_audio_file
                or str(sheet_row.get("text") or "") != expected_text
                or str(sheet_row.get("duration_sec") or "") != expected_duration
                or str(sheet_row.get("speaker_global_id") or "")
                != expected_speaker
                or str(sheet_row.get("source") or "") != expected_source
                or any(
                    str(sheet_row.get(key) or "").strip()
                    for key in (
                        "label_audio_clean",
                        "label_text_match",
                        "label_single_speaker",
                        "notes",
                    )
                )
                or sheet_seen
                or export_seen
            ):
                raise ValueError(f"assignment evidence mismatch: {assignment_id}")
            if export_row.get("full_playback_confirmed") is not True:
                raise ValueError(
                    f"{assignment_id}: full_playback_confirmed must be the JSON boolean true"
                )
            labels = {
                key: parse_label(export_row.get(key), f"{assignment_id}: {key}")
                for key in (
                    "label_audio_clean",
                    "label_text_match",
                    "label_single_speaker",
                )
            }
            status = "human_pass" if all(labels.values()) else "human_reject"
            statuses[status] += 1
            reviewed_at = require_timestamp(
                export_row.get("reviewed_at"),
                f"{assignment_id}: reviewed_at",
            )
            provenance = {
                "assignment_id": assignment_id,
                "segment_id": segment_id,
                "reviewer_id": reviewer_id,
                "reviewed_at": reviewed_at,
                "review_protocol_version": protocol_version,
                "review_protocol_sha256": protocol_sha256,
                "full_playback_confirmed": True,
                "source_review_export_sha256": export["sha256"],
                "source_review_sheet_sha256": sheet_sha256,
            }
            ledger_row = {
                "review_id": review_id(provenance),
                **provenance,
                "review_status": status,
                **labels,
                "source_review_index": review_index,
            }
            notes = export_row.get("notes")
            if notes is not None and str(notes).strip():
                ledger_row["notes"] = str(notes).strip()
            ledger_handle.write(
                json.dumps(ledger_row, ensure_ascii=False, sort_keys=True) + "\n"
            )
            connection.execute(
                "UPDATE assignments SET sheet_seen = 1, export_seen = 1 "
                "WHERE assignment_id = ?",
                (assignment_id,),
            )
            rows += 1
        connection.commit()
    if rows and export is None:
        raise ValueError(f"missing review export for assigned reviewer: {reviewer_id}")
    if not rows and export is not None:
        raise ValueError(f"unexpected review export for empty reviewer: {reviewer_id}")
    return rows, statuses


def assemble(
    assignment_summary_path: Path,
    assignment_summary_sha256: str,
    export_registry_path: Path,
    export_registry_sha256: str,
    source_pins_path: Path,
    source_pins_sha256: str,
    output_root_path: Path,
) -> dict[str, Any]:
    worker_memory_bytes = require_heavy_worker(
        "production queryable listening review assembly"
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
    ) = read_assignment_summary(
        assignment_summary_path,
        assignment_summary_sha256,
        source_hashes["assignment_builder"],
    )
    exports, registry_hash = read_export_registry(
        export_registry_path,
        export_registry_sha256,
        assignment_summary_hash,
    )
    unknown_export_reviewers = sorted(
        set(exports) - set(assignment_summary["active_reviewers"])
    )
    if unknown_export_reviewers:
        raise ValueError(f"exports contain unknown reviewers: {unknown_export_reviewers}")
    protocol_version, protocol_hash = read_protocol_identity(
        nested_records["review_protocol"][0],
        nested_records["review_protocol"][1],
    )

    output_root = output_root_path.absolute()
    output_parent = output_root.parent
    output_parent.mkdir(parents=True, exist_ok=True)
    if output_root.exists() or output_root.is_symlink():
        raise ValueError(f"output root already exists: {output_root}")
    lock_path = output_parent / f".{output_root.name}.listening-review-assembler.lock"
    try:
        lock_path.mkdir()
    except FileExistsError as exc:
        raise ValueError(f"listening review assembler lock already exists: {lock_path}") from exc

    staging_root: Path | None = None
    connection: sqlite3.Connection | None = None
    try:
        staging_root = Path(
            tempfile.mkdtemp(prefix=f".{output_root.name}.tmp-", dir=output_parent)
        )
        database_path = staging_root / "assignments.sqlite3"
        connection = create_database(database_path)
        assignment_rows = index_assignments(
            connection,
            assignment_records["assignments"][0],
            set(assignment_summary["active_reviewers"]),
            assignment_summary["minimum_passes"],
            protocol_version,
            protocol_hash,
        )
        if assignment_rows != assignment_summary["assignment_rows"]:
            raise ValueError("assignment ledger row count mismatch")
        validate_assignment_index(connection, assignment_summary)

        ledger_path = staging_root / "listening_reviews.jsonl"
        total_rows = 0
        status_counts: Counter[str] = Counter()
        used_exports = set()
        with ledger_path.open("x", encoding="utf-8") as ledger_handle:
            for reviewer_id in assignment_summary["active_reviewers"]:
                rows, statuses = assemble_reviewer(
                    connection,
                    reviewer_id,
                    sheets[reviewer_id][0],
                    sheets[reviewer_id][1],
                    exports.get(reviewer_id),
                    ledger_handle,
                )
                if rows:
                    used_exports.add(reviewer_id)
                total_rows += rows
                status_counts.update(statuses)
            ledger_handle.flush()
            os.fsync(ledger_handle.fileno())
        if used_exports != set(exports):
            raise ValueError("export registry coverage mismatch")
        unseen = connection.execute(
            "SELECT COUNT(*) FROM assignments WHERE sheet_seen != 1 OR export_seen != 1"
        ).fetchone()[0]
        if unseen or total_rows != assignment_rows:
            raise ValueError("completed review coverage does not match assignments")
        connection.close()
        connection = None
        database_path.unlink()
        for suffix in ("-shm", "-wal"):
            database_path.with_name(database_path.name + suffix).unlink(missing_ok=True)

        explicit_inputs = {
            "assignment_summary": evidence(
                assignment_summary_path, assignment_summary_hash
            ),
            "export_registry": evidence(export_registry_path, registry_hash),
            "source_pins": evidence(source_pins_path, source_pins_hash),
        }
        source_records = {
            label: evidence(SOURCE_PATHS[label], source_hashes[label])
            for label in sorted(SOURCE_PATHS)
        }
        export_evidence = {
            reviewer_id: evidence(record["path"], record["sha256"])
            for reviewer_id, record in sorted(exports.items())
        }
        closing_records = {
            **explicit_inputs,
            **source_records,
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
            **{f"export_{name}": record for name, record in export_evidence.items()},
        }
        for label, record in closing_records.items():
            if sha256_file(Path(record["path"])) != record["sha256"]:
                raise ValueError(f"{label} changed before assembler completion")

        ledger_hash = sha256_file(ledger_path)
        summary = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "status": "complete",
            "assembler_version": ASSEMBLER_VERSION,
            "host": socket.gethostname(),
            "worker_memory_bytes": worker_memory_bytes,
            "output_root": str(output_root),
            "assignment_rows": assignment_rows,
            "review_rows": total_rows,
            "full_playback_confirmed_rows": total_rows,
            "reviewer_count": len(used_exports),
            "status_counts": dict(sorted(status_counts.items())),
            "listening_ledger": {
                "path": str(output_root / ledger_path.name),
                "sha256": ledger_hash,
            },
            "inputs": explicit_inputs,
            "review_exports": export_evidence,
            "sources": source_records,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
            "ready_for_listening_audit": True,
            "production_host_policy": "remote_worker_only_not_orchestration_mac",
            "counting_rule": (
                "Assembly preserves assignment-bound human decisions and counts zero hours. "
                "The canonical ledger must still pass the independent listening audit."
            ),
        }
        summary_path = staging_root / "summary.json"
        summary_path.write_text(
            json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        os.rename(staging_root, output_root)
        staging_root = None
        return summary
    except BaseException:
        if connection is not None:
            connection.close()
        if staging_root is not None:
            shutil.rmtree(staging_root, ignore_errors=True)
        raise
    finally:
        lock_path.rmdir()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--assignment-summary", type=Path, required=True)
    parser.add_argument("--assignment-summary-sha256", required=True)
    parser.add_argument("--export-registry", type=Path, required=True)
    parser.add_argument("--export-registry-sha256", required=True)
    parser.add_argument("--source-pins", type=Path, required=True)
    parser.add_argument("--source-pins-sha256", required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    args = parser.parse_args()
    summary = assemble(
        args.assignment_summary,
        args.assignment_summary_sha256,
        args.export_registry,
        args.export_registry_sha256,
        args.source_pins,
        args.source_pins_sha256,
        args.output_root,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
