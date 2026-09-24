#!/usr/bin/env python3
"""Audit partial queryable listening-review shard progress without counting it."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import re
import shutil
import socket
import sqlite3
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator


SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
sys.path.insert(0, str(SCRIPT_DIR.parent))

import assemble_queryable_listening_reviews as review_assembler  # noqa: E402
import build_queryable_listening_assignments as assignment_builder  # noqa: E402
import build_queryable_listening_review_export_registry as export_registry_builder  # noqa: E402
from host_safety import require_heavy_worker  # noqa: E402


AUDITOR_VERSION = "queryable_listening_review_progress_auditor_v2"
SOURCE_PINS_VERSION = "queryable_listening_review_progress_auditor_source_pins_v1"
AUDITOR_SOURCE_PATH = Path(__file__).resolve()
SOURCE_PATHS = {
    "assignment_builder": Path(assignment_builder.__file__).resolve(),
    "export_registry_builder": Path(export_registry_builder.__file__).resolve(),
    "handoff_auditor": Path(export_registry_builder.handoff_auditor.__file__).resolve(),
    "progress_auditor": AUDITOR_SOURCE_PATH,
    "review_assembler": Path(review_assembler.__file__).resolve(),
    "review_ui_registry_builder": (
        SCRIPT_DIR / "build_queryable_listening_review_ui_registry.py"
    ).resolve(),
}
PART_FILENAME_PATTERN = re.compile(
    r"^(?P<reviewer_id>.+)\.part-(?P<part_index>[0-9]{5})\.jsonl$"
)
DECISIVE_LABELS = {"pass", "fail"}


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


def evidence(path: Path, digest: str | None = None) -> dict[str, str]:
    return {
        "path": str(path.resolve()),
        "sha256": digest if digest is not None else sha256_file(path),
    }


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


def require_export_root(path_value: Path) -> Path:
    path = path_value.resolve()
    if not path_value.is_dir() or path_value.is_symlink():
        raise ValueError("export root is not a non-symlink directory")
    return path


def discover_parts(
    export_root: Path,
    expected_parts: dict[str, list[dict[str, Any]]],
) -> list[tuple[str, int, Path, dict[str, Any]]]:
    expected_by_name = {
        part["filename"]: (reviewer_id, part_index, part)
        for reviewer_id, reviewer_parts in expected_parts.items()
        for part_index, part in enumerate(reviewer_parts, 1)
    }
    parts = []
    unexpected = []
    for path in export_root.iterdir():
        match = PART_FILENAME_PATTERN.fullmatch(path.name)
        expected = expected_by_name.get(path.name)
        if match is None or expected is None:
            unexpected.append(path.name)
            continue
        reviewer_id = match.group("reviewer_id")
        part_index = int(match.group("part_index"))
        expected_reviewer_id, expected_part_index, expected_part = expected
        if (
            reviewer_id != expected_reviewer_id
            or part_index != expected_part_index
        ):
            unexpected.append(path.name)
            continue
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"review export part is not a regular file: {path.name}")
        parts.append((reviewer_id, part_index, path, expected_part))
    if unexpected:
        raise ValueError(f"unexpected export-root entries: {sorted(unexpected)}")
    return sorted(parts, key=lambda item: (item[0], item[1]))


def create_database(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA synchronous=FULL")
    connection.execute(
        """
        CREATE TABLE assignments (
            reviewer_id TEXT NOT NULL,
            review_index INTEGER NOT NULL,
            assignment_id TEXT NOT NULL,
            segment_id TEXT NOT NULL,
            duration_sec REAL NOT NULL,
            PRIMARY KEY (reviewer_id, review_index),
            UNIQUE (assignment_id)
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE completed (
            reviewer_id TEXT NOT NULL,
            review_index INTEGER NOT NULL,
            part_name TEXT NOT NULL,
            PRIMARY KEY (reviewer_id, review_index)
        )
        """
    )
    return connection


def index_reviewer_sheet(
    connection: sqlite3.Connection, path: Path, reviewer_id: str
) -> tuple[int, float]:
    rows = 0
    duration_sec = 0.0
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if tuple(reader.fieldnames or ()) != assignment_builder.SHEET_FIELDS:
            raise ValueError(f"reviewer sheet columns mismatch: {reviewer_id}")
        for expected_index, row in enumerate(reader, 1):
            assignment_id = str(row.get("assignment_id") or "").strip()
            segment_id = str(row.get("id") or "").strip()
            try:
                row_duration = float(str(row.get("duration_sec") or "").strip())
            except ValueError as exc:
                raise ValueError(
                    f"reviewer sheet duration mismatch: {reviewer_id}:{expected_index}"
                ) from exc
            if (
                str(row.get("review_index") or "").strip() != str(expected_index)
                or not assignment_id
                or not segment_id
                or not math.isfinite(row_duration)
                or row_duration <= 0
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
                raise ValueError(
                    f"reviewer sheet evidence mismatch: {reviewer_id}:{expected_index}"
                )
            try:
                connection.execute(
                    "INSERT INTO assignments "
                    "(reviewer_id, review_index, assignment_id, segment_id, duration_sec) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (
                        reviewer_id,
                        expected_index,
                        assignment_id,
                        segment_id,
                        row_duration,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError(
                    f"duplicate reviewer-sheet assignment: {assignment_id}"
                ) from exc
            rows += 1
            duration_sec += row_duration
    return rows, duration_sec


def validate_export_row(
    connection: sqlite3.Connection,
    reviewer_id: str,
    path: Path,
    line_number: int,
    value: dict[str, Any],
) -> tuple[int, float, str, datetime]:
    if (
        set(value) - review_assembler.EXPORT_OPTIONAL_KEYS
        != review_assembler.EXPORT_REQUIRED_KEYS
    ):
        raise ValueError(f"{path}:{line_number}: review export keys mismatch")
    review_index = value.get("review_index")
    if type(review_index) is not int or review_index < 1:
        raise ValueError(f"{path}:{line_number}: review_index must be a positive integer")
    assignment = connection.execute(
        "SELECT assignment_id, segment_id, duration_sec FROM assignments "
        "WHERE reviewer_id = ? AND review_index = ?",
        (reviewer_id, review_index),
    ).fetchone()
    if assignment is None:
        raise ValueError(f"review assignment/order mismatch: {reviewer_id}:{review_index}")
    assignment_id, segment_id, duration_sec = assignment
    if (
        str(value.get("assignment_id") or "").strip() != assignment_id
        or str(value.get("id") or "").strip() != segment_id
        or str(value.get("reviewer_id") or "").strip() != reviewer_id
    ):
        raise ValueError(f"review assignment/order mismatch: {reviewer_id}:{review_index}")
    if value.get("full_playback_confirmed") is not True:
        raise ValueError(
            f"{assignment_id}: full_playback_confirmed must be the JSON boolean true"
        )
    for field in (
        "label_audio_clean",
        "label_text_match",
        "label_single_speaker",
    ):
        if str(value.get(field) or "").strip().lower() not in DECISIVE_LABELS:
            raise ValueError(f"{assignment_id}: {field} must be pass or fail")
    notes = value.get("notes")
    if notes is not None and not isinstance(notes, str):
        raise ValueError(f"{assignment_id}: notes must be a JSON string")
    timestamp_text = review_assembler.require_timestamp(
        value.get("reviewed_at"), f"{assignment_id}: reviewed_at"
    )
    timestamp = datetime.fromisoformat(timestamp_text.replace("Z", "+00:00")).astimezone(
        timezone.utc
    )
    try:
        connection.execute(
            "INSERT INTO completed (reviewer_id, review_index, part_name) VALUES (?, ?, ?)",
            (reviewer_id, review_index, path.name),
        )
    except sqlite3.IntegrityError as exc:
        raise ValueError(
            f"overlapping completed review index: {reviewer_id}:{review_index}"
        ) from exc
    return review_index, float(duration_sec), timestamp_text, timestamp


def audit_part(
    connection: sqlite3.Connection,
    reviewer_id: str,
    part_index: int,
    path: Path,
    part_sha256: str,
    expected_part: dict[str, Any],
) -> dict[str, Any]:
    rows = 0
    duration_sec = 0.0
    first_review_index: int | None = None
    last_review_index: int | None = None
    earliest: tuple[datetime, str] | None = None
    latest: tuple[datetime, str] | None = None
    for line_number, value in strict_jsonl_rows(path):
        review_index, row_duration, timestamp_text, timestamp = validate_export_row(
            connection, reviewer_id, path, line_number, value
        )
        if last_review_index is not None and review_index != last_review_index + 1:
            raise ValueError(f"review export part is not internally contiguous: {path.name}")
        if first_review_index is None:
            first_review_index = review_index
        last_review_index = review_index
        duration_sec += row_duration
        rows += 1
        if earliest is None or timestamp < earliest[0]:
            earliest = (timestamp, timestamp_text)
        if latest is None or timestamp > latest[0]:
            latest = (timestamp, timestamp_text)
    if not rows or first_review_index is None or last_review_index is None:
        raise ValueError(f"review export part is empty: {path.name}")
    if (
        rows != expected_part["rows"]
        or first_review_index != expected_part["start_review_index"]
        or last_review_index != expected_part["end_review_index"]
    ):
        raise ValueError(f"review export part does not match registered shard: {path.name}")
    return {
        "reviewer_id": reviewer_id,
        "part_index": part_index,
        "path": str(path),
        "sha256": part_sha256,
        "review_rows": rows,
        "start_review_index": first_review_index,
        "end_review_index": last_review_index,
        "registered_review_rows": expected_part["rows"],
        "registered_start_review_index": expected_part["start_review_index"],
        "registered_end_review_index": expected_part["end_review_index"],
        "assigned_audio_hours": round(duration_sec / 3600, 9),
        "earliest_reviewed_at": earliest[1],
        "latest_reviewed_at": latest[1],
    }


def build(
    assignment_summary_path: Path,
    assignment_summary_sha256: str,
    review_handoff_audit_path: Path,
    review_handoff_audit_sha256: str,
    export_root_value: Path,
    source_pins_path: Path,
    source_pins_sha256: str,
    output_path_value: Path,
) -> dict[str, Any]:
    worker_memory_bytes = require_heavy_worker(
        "production queryable listening review progress audit"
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
    output_path = output_path_value.resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if os.path.lexists(output_path):
        raise ValueError(f"output already exists: {output_path}")
    lock_path = output_path.parent / f".{output_path.name}.review-progress.lock"
    try:
        lock_path.mkdir()
    except FileExistsError as exc:
        raise ValueError(f"review progress lock already exists: {lock_path}") from exc

    staging_root: Path | None = None
    detached_candidate: Path | None = None
    try:
        staging_root = Path(
            tempfile.mkdtemp(prefix=f".{output_path.name}.staging-", dir=output_path.parent)
        )
        connection = create_database(staging_root / "progress.sqlite3")
        try:
            reviewer_stats = {}
            for reviewer_id in assignment_summary["active_reviewers"]:
                rows, duration_sec = index_reviewer_sheet(
                    connection, sheets[reviewer_id][0], reviewer_id
                )
                reviewer_stats[reviewer_id] = {
                    "assigned_review_rows": rows,
                    "assigned_duration_sec": duration_sec,
                }
            connection.commit()
            indexed_rows = sum(
                record["assigned_review_rows"] for record in reviewer_stats.values()
            )
            if indexed_rows != assignment_summary["assignment_rows"]:
                raise ValueError("reviewer-sheet coverage does not match assignments")
            assigned_reviewers = {
                reviewer_id
                for reviewer_id, record in reviewer_stats.items()
                if record["assigned_review_rows"]
            }
            assigned_reviewer_order = sorted(assigned_reviewers)
            expected_parts, handoff_records = (
                export_registry_builder.read_handoff_contract(
                    review_handoff_audit_path,
                    review_handoff_audit_sha256,
                    assignment_summary_path,
                    assignment_summary_hash,
                    assigned_reviewer_order,
                    {
                        reviewer_id: reviewer_stats[reviewer_id][
                            "assigned_review_rows"
                        ]
                        for reviewer_id in assigned_reviewer_order
                    },
                    source_hashes,
                )
            )
            initial_export_names = sorted(path.name for path in export_root.iterdir())
            parts = discover_parts(export_root, expected_parts)
            if sorted(path.name for _, _, path, _ in parts) != initial_export_names:
                raise ValueError("export root changed during progress audit discovery")
            initial_part_hashes = {
                path: sha256_file(path) for _, _, path, _ in parts
            }
            part_records = [
                audit_part(
                    connection,
                    reviewer_id,
                    part_index,
                    path,
                    initial_part_hashes[path],
                    expected_part,
                )
                for reviewer_id, part_index, path, expected_part in parts
            ]
            connection.commit()

            reviewer_progress = {}
            ready_for_full_registry = True
            for reviewer_id in assignment_summary["active_reviewers"]:
                assigned_rows = reviewer_stats[reviewer_id]["assigned_review_rows"]
                assigned_duration_sec = reviewer_stats[reviewer_id][
                    "assigned_duration_sec"
                ]
                completed_rows, completed_duration_sec = connection.execute(
                    "SELECT COUNT(*), COALESCE(SUM(a.duration_sec), 0) "
                    "FROM completed c JOIN assignments a USING (reviewer_id, review_index) "
                    "WHERE c.reviewer_id = ?",
                    (reviewer_id,),
                ).fetchone()
                part_indexes = [
                    record["part_index"]
                    for record in part_records
                    if record["reviewer_id"] == reviewer_id
                ]
                registered_part_indexes = list(
                    range(1, len(expected_parts.get(reviewer_id, [])) + 1)
                )
                expected_indexes = list(range(1, max(part_indexes, default=0) + 1))
                sequence_contiguous = part_indexes == expected_indexes
                expected_review_index = 1
                parts_form_sheet_prefix = True
                for record in part_records:
                    if record["reviewer_id"] != reviewer_id:
                        continue
                    if record["start_review_index"] != expected_review_index:
                        parts_form_sheet_prefix = False
                        break
                    expected_review_index = record["end_review_index"] + 1
                complete = completed_rows == assigned_rows
                reviewer_ready = complete and (
                    assigned_rows == 0
                    or part_indexes == registered_part_indexes
                )
                ready_for_full_registry = ready_for_full_registry and reviewer_ready
                reviewer_progress[reviewer_id] = {
                    "assigned_review_rows": assigned_rows,
                    "completed_review_rows": completed_rows,
                    "remaining_review_rows": assigned_rows - completed_rows,
                    "assigned_audio_hours": round(assigned_duration_sec / 3600, 9),
                    "completed_assigned_audio_hours": round(
                        completed_duration_sec / 3600, 9
                    ),
                    "completion_fraction": round(
                        completed_rows / assigned_rows if assigned_rows else 1.0, 9
                    ),
                    "submitted_part_count": len(part_indexes),
                    "submitted_part_indexes": part_indexes,
                    "registered_part_count": len(registered_part_indexes),
                    "registered_part_indexes": registered_part_indexes,
                    "part_sequence_contiguous_from_one": sequence_contiguous,
                    "submitted_parts_form_contiguous_sheet_prefix": (
                        parts_form_sheet_prefix
                    ),
                    "complete": complete,
                    "ready_for_full_export_registry": reviewer_ready,
                }
            completed_rows = connection.execute(
                "SELECT COUNT(*) FROM completed"
            ).fetchone()[0]
            completed_duration_sec = connection.execute(
                "SELECT COALESCE(SUM(a.duration_sec), 0) "
                "FROM completed c JOIN assignments a USING (reviewer_id, review_index)"
            ).fetchone()[0]
            assigned_duration_sec = sum(
                record["assigned_duration_sec"] for record in reviewer_stats.values()
            )
        finally:
            connection.close()

        inputs = {
            "assignment_summary": evidence(
                assignment_summary_path, assignment_summary_hash
            ),
            "review_handoff_audit": evidence(
                review_handoff_audit_path,
                handoff_records["review_handoff_audit"][1],
            ),
            "review_ui_registry": evidence(*handoff_records["review_ui_registry"]),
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
                f"export_part_{index:06d}": evidence(path, initial_part_hashes[path])
                for index, (_, _, path, _) in enumerate(parts, 1)
            },
        }
        for label, record in closing_records.items():
            if sha256_file(Path(record["path"])) != record["sha256"]:
                raise ValueError(f"{label} changed before progress audit completion")
        if sorted(path.name for path in export_root.iterdir()) != initial_export_names:
            raise ValueError("export root changed before progress audit completion")

        total_rows = assignment_summary["assignment_rows"]
        if ready_for_full_registry:
            progress_status = "complete"
        elif completed_rows == 0:
            progress_status = "not_started"
        else:
            progress_status = "in_progress"
        result = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "status": "passed",
            "auditor_version": AUDITOR_VERSION,
            "host": socket.gethostname(),
            "worker_memory_bytes": worker_memory_bytes,
            "output": str(output_path),
            "review_progress_status": progress_status,
            "assignment_rows": total_rows,
            "completed_review_rows": completed_rows,
            "remaining_review_rows": total_rows - completed_rows,
            "completion_fraction": round(
                completed_rows / total_rows if total_rows else 1.0, 9
            ),
            "assigned_audio_hours": round(assigned_duration_sec / 3600, 9),
            "completed_assigned_audio_hours": round(
                completed_duration_sec / 3600, 9
            ),
            "submitted_part_count": len(part_records),
            "submitted_reviewer_count": len(
                {record["reviewer_id"] for record in part_records}
            ),
            "reviewer_progress": reviewer_progress,
            "source_export_parts": part_records,
            "inputs": inputs,
            "sources": sources,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
            "ready_for_full_export_registry": ready_for_full_registry,
            "ready_for_counting": False,
            "production_host_policy": "remote_worker_only_not_orchestration_mac",
            "counting_rule": (
                "Completed assigned-audio hours measure reviewer playback workload only. "
                "Partial progress counts zero corpus hours and must still pass the complete "
                "export registry, assembler, independent listening audit, and v4 counting "
                "receipt."
            ),
        }
        candidate_path = staging_root / output_path.name
        candidate_path.write_text(
            json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        detached_candidate = output_path.parent / (
            f".{output_path.name}.candidate-{staging_root.name}"
        )
        os.rename(candidate_path, detached_candidate)
        shutil.rmtree(staging_root)
        staging_root = None
        os.rename(detached_candidate, output_path)
        detached_candidate = None
        return result
    except BaseException:
        if staging_root is not None:
            shutil.rmtree(staging_root, ignore_errors=True)
        if detached_candidate is not None:
            detached_candidate.unlink(missing_ok=True)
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
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = build(
        args.assignment_summary,
        args.assignment_summary_sha256,
        args.review_handoff_audit,
        args.review_handoff_audit_sha256,
        args.export_root,
        args.source_pins,
        args.source_pins_sha256,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
