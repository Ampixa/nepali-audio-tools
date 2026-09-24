#!/usr/bin/env python3
"""Audit monotonic continuity between two listening-review progress reports."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil
import socket
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
sys.path.insert(0, str(SCRIPT_DIR.parent))

import audit_queryable_listening_review_progress as progress_auditor  # noqa: E402
from host_safety import require_heavy_worker  # noqa: E402


AUDITOR_VERSION = "queryable_listening_review_progress_continuity_auditor_v1"
SOURCE_PINS_VERSION = (
    "queryable_listening_review_progress_continuity_auditor_source_pins_v1"
)
AUDITOR_SOURCE_PATH = Path(__file__).resolve()
SOURCE_PATHS = {
    **progress_auditor.SOURCE_PATHS,
    "continuity_auditor": AUDITOR_SOURCE_PATH,
}
PROGRESS_SOURCE_LABELS = set(progress_auditor.SOURCE_PATHS)
PROGRESS_REPORT_KEYS = {
    "generated_at",
    "status",
    "auditor_version",
    "host",
    "worker_memory_bytes",
    "output",
    "review_progress_status",
    "assignment_rows",
    "completed_review_rows",
    "remaining_review_rows",
    "completion_fraction",
    "assigned_audio_hours",
    "completed_assigned_audio_hours",
    "submitted_part_count",
    "submitted_reviewer_count",
    "reviewer_progress",
    "source_export_parts",
    "inputs",
    "sources",
    "candidate_audio_hours",
    "counted_hours",
    "final_accepted_hours",
    "ready_for_full_export_registry",
    "ready_for_counting",
    "production_host_policy",
    "counting_rule",
}
PROGRESS_INPUT_KEYS = {
    "assignment_summary",
    "review_handoff_audit",
    "review_ui_registry",
    "review_ui_registry_summary",
    "source_pins",
}
REVIEWER_PROGRESS_KEYS = {
    "assigned_review_rows",
    "completed_review_rows",
    "remaining_review_rows",
    "assigned_audio_hours",
    "completed_assigned_audio_hours",
    "completion_fraction",
    "submitted_part_count",
    "submitted_part_indexes",
    "registered_part_count",
    "registered_part_indexes",
    "part_sequence_contiguous_from_one",
    "submitted_parts_form_contiguous_sheet_prefix",
    "complete",
    "ready_for_full_export_registry",
}
PART_KEYS = {
    "reviewer_id",
    "part_index",
    "path",
    "sha256",
    "review_rows",
    "start_review_index",
    "end_review_index",
    "registered_review_rows",
    "registered_start_review_index",
    "registered_end_review_index",
    "assigned_audio_hours",
    "earliest_reviewed_at",
    "latest_reviewed_at",
}
PROGRESS_STATUS_ORDER = {"not_started": 0, "in_progress": 1, "complete": 2}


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


def require_nonnegative_int(value: Any, label: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{label} must be a nonnegative integer")
    return value


def require_positive_int(value: Any, label: str) -> int:
    if type(value) is not int or value < 1:
        raise ValueError(f"{label} must be a positive integer")
    return value


def require_nonnegative_number(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a nonnegative finite number")
    parsed = float(value)
    if not math.isfinite(parsed) or parsed < 0:
        raise ValueError(f"{label} must be a nonnegative finite number")
    return parsed


def parse_timestamp(value: Any, label: str) -> datetime:
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"{label} timestamp is empty")
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{label} timestamp is invalid") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{label} timestamp must include an explicit timezone")
    return parsed.astimezone(timezone.utc)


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


def read_evidence_record(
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


def rounded_sum_matches(actual: float, values: list[float]) -> bool:
    tolerance = (len(values) + 1) * 0.5e-9 + 1e-12
    return abs(actual - sum(values)) <= tolerance


def validate_reviewer_progress(
    reviewer_id: str,
    value: Any,
) -> dict[str, Any]:
    label = f"reviewer progress {reviewer_id}"
    if not reviewer_id or not isinstance(value, dict) or set(value) != REVIEWER_PROGRESS_KEYS:
        raise ValueError(f"{label} keys mismatch")
    assigned_rows = require_nonnegative_int(
        value.get("assigned_review_rows"), f"{label} assigned rows"
    )
    completed_rows = require_nonnegative_int(
        value.get("completed_review_rows"), f"{label} completed rows"
    )
    remaining_rows = require_nonnegative_int(
        value.get("remaining_review_rows"), f"{label} remaining rows"
    )
    assigned_hours = require_nonnegative_number(
        value.get("assigned_audio_hours"), f"{label} assigned hours"
    )
    completed_hours = require_nonnegative_number(
        value.get("completed_assigned_audio_hours"), f"{label} completed hours"
    )
    completion_fraction = require_nonnegative_number(
        value.get("completion_fraction"), f"{label} completion fraction"
    )
    submitted_count = require_nonnegative_int(
        value.get("submitted_part_count"), f"{label} submitted part count"
    )
    registered_count = require_nonnegative_int(
        value.get("registered_part_count"), f"{label} registered part count"
    )
    submitted_indexes = value.get("submitted_part_indexes")
    registered_indexes = value.get("registered_part_indexes")
    if (
        not isinstance(submitted_indexes, list)
        or any(type(index) is not int or index < 1 for index in submitted_indexes)
        or submitted_indexes != sorted(set(submitted_indexes))
    ):
        raise ValueError(f"{label} submitted part indexes mismatch")
    if registered_indexes != list(range(1, registered_count + 1)):
        raise ValueError(f"{label} registered part indexes mismatch")
    if (
        submitted_count != len(submitted_indexes)
        or not set(submitted_indexes).issubset(registered_indexes)
        or completed_rows > assigned_rows
        or remaining_rows != assigned_rows - completed_rows
        or completed_hours > assigned_hours + 1e-9
        or completion_fraction
        != round(completed_rows / assigned_rows if assigned_rows else 1.0, 9)
    ):
        raise ValueError(f"{label} aggregate mismatch")
    expected_sequence = list(range(1, max(submitted_indexes, default=0) + 1))
    complete = completed_rows == assigned_rows
    ready = complete and (
        assigned_rows == 0 or submitted_indexes == registered_indexes
    )
    for field, expected in (
        ("part_sequence_contiguous_from_one", submitted_indexes == expected_sequence),
        ("complete", complete),
        ("ready_for_full_export_registry", ready),
    ):
        if value.get(field) is not expected:
            raise ValueError(f"{label} {field} mismatch")
    if type(value.get("submitted_parts_form_contiguous_sheet_prefix")) is not bool:
        raise ValueError(f"{label} sheet-prefix flag must be boolean")
    return {
        **value,
        "assigned_audio_hours": assigned_hours,
        "completed_assigned_audio_hours": completed_hours,
        "completion_fraction": completion_fraction,
    }


def validate_part(
    value: Any,
    reviewers: dict[str, dict[str, Any]],
    label: str,
) -> tuple[tuple[str, int], dict[str, Any], tuple[Path, str]]:
    if not isinstance(value, dict) or set(value) != PART_KEYS:
        raise ValueError(f"{label} keys mismatch")
    reviewer_id = str(value.get("reviewer_id") or "")
    if reviewer_id not in reviewers:
        raise ValueError(f"{label} reviewer mismatch")
    part_index = require_positive_int(value.get("part_index"), f"{label} part index")
    rows = require_positive_int(value.get("review_rows"), f"{label} rows")
    start = require_positive_int(value.get("start_review_index"), f"{label} start")
    end = require_positive_int(value.get("end_review_index"), f"{label} end")
    registered_rows = require_positive_int(
        value.get("registered_review_rows"), f"{label} registered rows"
    )
    registered_start = require_positive_int(
        value.get("registered_start_review_index"), f"{label} registered start"
    )
    registered_end = require_positive_int(
        value.get("registered_end_review_index"), f"{label} registered end"
    )
    assigned_hours = require_nonnegative_number(
        value.get("assigned_audio_hours"), f"{label} assigned hours"
    )
    if (
        part_index not in reviewers[reviewer_id]["submitted_part_indexes"]
        or rows != end - start + 1
        or registered_rows != rows
        or registered_start != start
        or registered_end != end
        or assigned_hours <= 0
    ):
        raise ValueError(f"{label} registered shard mismatch")
    earliest = parse_timestamp(value.get("earliest_reviewed_at"), f"{label} earliest")
    latest = parse_timestamp(value.get("latest_reviewed_at"), f"{label} latest")
    if latest < earliest:
        raise ValueError(f"{label} review timestamp order mismatch")
    path, digest = read_evidence_record(
        {"path": value.get("path"), "sha256": value.get("sha256")},
        label,
    )
    expected_filename = f"{reviewer_id}.part-{part_index:05d}.jsonl"
    if path.name != expected_filename:
        raise ValueError(f"{label} filename mismatch")
    return (
        (reviewer_id, part_index),
        {**value, "assigned_audio_hours": assigned_hours},
        (path, digest),
    )


def read_progress_report(
    path: Path,
    expected_sha256: str,
    source_hashes: dict[str, str],
    label: str,
) -> dict[str, Any]:
    report_hash = verify_hash(path, expected_sha256, f"{label} progress report")
    report = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(report, dict) or set(report) != PROGRESS_REPORT_KEYS:
        raise ValueError(f"{label} progress report keys mismatch")
    if (
        report.get("status") != "passed"
        or report.get("auditor_version") != progress_auditor.AUDITOR_VERSION
        or report.get("output") != str(path.resolve())
        or not str(report.get("host") or "").strip()
        or type(report.get("worker_memory_bytes")) is not int
        or report["worker_memory_bytes"] <= 0
        or report.get("production_host_policy")
        != "remote_worker_only_not_orchestration_mac"
        or report.get("ready_for_counting") is not False
        or not str(report.get("counting_rule") or "").strip()
    ):
        raise ValueError(f"{label} progress report identity mismatch")
    generated_at = parse_timestamp(report.get("generated_at"), f"{label} generated_at")
    progress_status = str(report.get("review_progress_status") or "")
    if progress_status not in PROGRESS_STATUS_ORDER:
        raise ValueError(f"{label} progress status mismatch")
    for field in ("candidate_audio_hours", "counted_hours", "final_accepted_hours"):
        if report.get(field) != 0 or isinstance(report.get(field), bool):
            raise ValueError(f"{label} progress report {field} must be exactly zero")

    assignment_rows = require_nonnegative_int(
        report.get("assignment_rows"), f"{label} assignment rows"
    )
    completed_rows = require_nonnegative_int(
        report.get("completed_review_rows"), f"{label} completed rows"
    )
    remaining_rows = require_nonnegative_int(
        report.get("remaining_review_rows"), f"{label} remaining rows"
    )
    completion_fraction = require_nonnegative_number(
        report.get("completion_fraction"), f"{label} completion fraction"
    )
    assigned_hours = require_nonnegative_number(
        report.get("assigned_audio_hours"), f"{label} assigned hours"
    )
    completed_hours = require_nonnegative_number(
        report.get("completed_assigned_audio_hours"), f"{label} completed hours"
    )
    submitted_part_count = require_nonnegative_int(
        report.get("submitted_part_count"), f"{label} submitted part count"
    )
    submitted_reviewer_count = require_nonnegative_int(
        report.get("submitted_reviewer_count"),
        f"{label} submitted reviewer count",
    )
    if (
        completed_rows > assignment_rows
        or remaining_rows != assignment_rows - completed_rows
        or completion_fraction
        != round(completed_rows / assignment_rows if assignment_rows else 1.0, 9)
        or completed_hours > assigned_hours + 1e-9
    ):
        raise ValueError(f"{label} progress report aggregate mismatch")

    inputs = report.get("inputs")
    if not isinstance(inputs, dict) or set(inputs) != PROGRESS_INPUT_KEYS:
        raise ValueError(f"{label} progress input keys mismatch")
    evidence_records: list[tuple[str, Path, str]] = []
    for name in sorted(PROGRESS_INPUT_KEYS):
        evidence_path, digest = read_evidence_record(
            inputs[name], f"{label} input {name}"
        )
        evidence_records.append((f"input_{name}", evidence_path, digest))

    sources = report.get("sources")
    if not isinstance(sources, dict) or set(sources) != PROGRESS_SOURCE_LABELS:
        raise ValueError(f"{label} progress source keys mismatch")
    for name in sorted(PROGRESS_SOURCE_LABELS):
        source_path, digest = read_evidence_record(
            sources[name],
            f"{label} source {name}",
            progress_auditor.SOURCE_PATHS[name],
            source_hashes[name],
        )
        evidence_records.append((f"source_{name}", source_path, digest))

    reviewer_values = report.get("reviewer_progress")
    if not isinstance(reviewer_values, dict):
        raise ValueError(f"{label} reviewer progress must be an object")
    reviewers = {
        reviewer_id: validate_reviewer_progress(reviewer_id, value)
        for reviewer_id, value in reviewer_values.items()
    }
    if list(reviewer_values) != sorted(reviewer_values):
        raise ValueError(f"{label} reviewer progress order mismatch")

    part_values = report.get("source_export_parts")
    if not isinstance(part_values, list):
        raise ValueError(f"{label} source export parts must be an array")
    parts: dict[tuple[str, int], dict[str, Any]] = {}
    part_keys = []
    reviewer_parts: dict[str, list[dict[str, Any]]] = {
        reviewer_id: [] for reviewer_id in reviewers
    }
    for index, value in enumerate(part_values, 1):
        key, part, part_evidence = validate_part(
            value, reviewers, f"{label} source part {index}"
        )
        if key in parts:
            raise ValueError(f"{label} duplicate source part: {key}")
        parts[key] = part
        part_keys.append(key)
        reviewer_parts[key[0]].append(part)
        evidence_records.append((f"source_part_{index:06d}", *part_evidence))
    if part_keys != sorted(part_keys):
        raise ValueError(f"{label} source part order mismatch")

    for reviewer_id, reviewer in reviewers.items():
        records = reviewer_parts[reviewer_id]
        indexes = [record["part_index"] for record in records]
        rows = sum(record["review_rows"] for record in records)
        hours = [record["assigned_audio_hours"] for record in records]
        expected_start = 1
        forms_prefix = True
        for record in records:
            if record["start_review_index"] != expected_start:
                forms_prefix = False
                break
            expected_start = record["end_review_index"] + 1
        if (
            indexes != reviewer["submitted_part_indexes"]
            or rows != reviewer["completed_review_rows"]
            or not rounded_sum_matches(
                reviewer["completed_assigned_audio_hours"], hours
            )
            or reviewer["submitted_parts_form_contiguous_sheet_prefix"]
            is not forms_prefix
        ):
            raise ValueError(f"{label} reviewer part aggregate mismatch: {reviewer_id}")

    reviewer_rows = [value["assigned_review_rows"] for value in reviewers.values()]
    reviewer_completed_rows = [
        value["completed_review_rows"] for value in reviewers.values()
    ]
    reviewer_assigned_hours = [
        value["assigned_audio_hours"] for value in reviewers.values()
    ]
    reviewer_completed_hours = [
        value["completed_assigned_audio_hours"] for value in reviewers.values()
    ]
    ready = all(
        value["ready_for_full_export_registry"] for value in reviewers.values()
    )
    expected_status = (
        "complete" if ready else "not_started" if completed_rows == 0 else "in_progress"
    )
    if (
        sum(reviewer_rows) != assignment_rows
        or sum(reviewer_completed_rows) != completed_rows
        or not rounded_sum_matches(assigned_hours, reviewer_assigned_hours)
        or not rounded_sum_matches(completed_hours, reviewer_completed_hours)
        or submitted_part_count != len(parts)
        or submitted_reviewer_count
        != len({reviewer_id for reviewer_id, _ in parts})
        or report.get("ready_for_full_export_registry") is not ready
        or progress_status != expected_status
    ):
        raise ValueError(f"{label} progress report cross-aggregate mismatch")
    return {
        "path": path.resolve(),
        "sha256": report_hash,
        "report": report,
        "generated_at": generated_at,
        "reviewers": reviewers,
        "parts": parts,
        "evidence_records": evidence_records,
    }


def compare_reports(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    before_report = before["report"]
    after_report = after["report"]
    issues = []
    if before["path"] == after["path"]:
        issues.append("progress_report_paths_not_distinct")
    interval_sec = (after["generated_at"] - before["generated_at"]).total_seconds()
    if interval_sec <= 0:
        issues.append("progress_reports_not_chronological")
    for field in ("assignment_rows", "assigned_audio_hours", "inputs", "sources"):
        if before_report[field] != after_report[field]:
            issues.append(f"progress_{field}_changed")
    if PROGRESS_STATUS_ORDER[after_report["review_progress_status"]] < PROGRESS_STATUS_ORDER[
        before_report["review_progress_status"]
    ]:
        issues.append("progress_status_rolled_back")
    for field in (
        "completed_review_rows",
        "completion_fraction",
        "completed_assigned_audio_hours",
        "submitted_part_count",
        "submitted_reviewer_count",
    ):
        if after_report[field] + (1e-12 if isinstance(after_report[field], float) else 0) < before_report[field]:
            issues.append(f"progress_{field}_rolled_back")
    if after_report["remaining_review_rows"] > before_report["remaining_review_rows"]:
        issues.append("progress_remaining_review_rows_increased")
    if (
        before_report["ready_for_full_export_registry"]
        and not after_report["ready_for_full_export_registry"]
    ):
        issues.append("progress_full_registry_readiness_rolled_back")

    before_reviewers = before["reviewers"]
    after_reviewers = after["reviewers"]
    if set(before_reviewers) != set(after_reviewers):
        issues.append("progress_reviewer_set_changed")
    reviewer_deltas = {}
    for reviewer_id in sorted(set(before_reviewers) & set(after_reviewers)):
        old = before_reviewers[reviewer_id]
        new = after_reviewers[reviewer_id]
        for field in (
            "assigned_review_rows",
            "assigned_audio_hours",
            "registered_part_count",
            "registered_part_indexes",
        ):
            if old[field] != new[field]:
                issues.append(f"reviewer_assignment_changed:{reviewer_id}:{field}")
        if not set(old["submitted_part_indexes"]).issubset(
            new["submitted_part_indexes"]
        ):
            issues.append(f"reviewer_submitted_parts_rolled_back:{reviewer_id}")
        for field in (
            "completed_review_rows",
            "completion_fraction",
            "completed_assigned_audio_hours",
            "submitted_part_count",
        ):
            if new[field] + (1e-12 if isinstance(new[field], float) else 0) < old[field]:
                issues.append(f"reviewer_progress_rolled_back:{reviewer_id}:{field}")
        if new["remaining_review_rows"] > old["remaining_review_rows"]:
            issues.append(f"reviewer_remaining_rows_increased:{reviewer_id}")
        if old["complete"] and not new["complete"]:
            issues.append(f"reviewer_completion_rolled_back:{reviewer_id}")
        if old["ready_for_full_export_registry"] and not new[
            "ready_for_full_export_registry"
        ]:
            issues.append(f"reviewer_registry_readiness_rolled_back:{reviewer_id}")
        reviewer_deltas[reviewer_id] = {
            "new_review_rows": new["completed_review_rows"]
            - old["completed_review_rows"],
            "new_assigned_audio_hours": round(
                new["completed_assigned_audio_hours"]
                - old["completed_assigned_audio_hours"],
                9,
            ),
            "new_part_count": new["submitted_part_count"]
            - old["submitted_part_count"],
            "complete_after": new["complete"],
        }

    before_parts = before["parts"]
    after_parts = after["parts"]
    missing_parts = sorted(set(before_parts) - set(after_parts))
    if missing_parts:
        issues.append(f"previously_submitted_parts_missing:{missing_parts}")
    changed_parts = sorted(
        key
        for key in set(before_parts) & set(after_parts)
        if before_parts[key] != after_parts[key]
    )
    if changed_parts:
        issues.append(f"previously_submitted_parts_changed:{changed_parts}")
    if issues:
        raise ValueError(
            "listening review progress continuity audit failed: "
            + ", ".join(sorted(issues))
        )
    return {
        "observation_interval_sec": interval_sec,
        "new_part_count": len(set(after_parts) - set(before_parts)),
        "new_review_rows": after_report["completed_review_rows"]
        - before_report["completed_review_rows"],
        "new_assigned_audio_hours": round(
            after_report["completed_assigned_audio_hours"]
            - before_report["completed_assigned_audio_hours"],
            9,
        ),
        "reviewer_deltas": reviewer_deltas,
    }


def build(
    before_progress_path: Path,
    before_progress_sha256: str,
    after_progress_path: Path,
    after_progress_sha256: str,
    source_pins_path: Path,
    source_pins_sha256: str,
    output_path_value: Path,
) -> dict[str, Any]:
    worker_memory_bytes = require_heavy_worker(
        "production queryable listening review progress continuity audit"
    )
    source_pins, source_pins_hash = read_source_pins(
        source_pins_path, source_pins_sha256
    )
    source_hashes = verify_sources(source_pins)
    before = read_progress_report(
        before_progress_path,
        before_progress_sha256,
        source_hashes,
        "before",
    )
    after = read_progress_report(
        after_progress_path,
        after_progress_sha256,
        source_hashes,
        "after",
    )
    continuity = compare_reports(before, after)

    output_path = output_path_value.resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if os.path.lexists(output_path):
        raise ValueError(f"output already exists: {output_path}")
    lock_path = output_path.parent / f".{output_path.name}.review-progress-continuity.lock"
    try:
        lock_path.mkdir()
    except FileExistsError as exc:
        raise ValueError(f"review progress continuity lock already exists: {lock_path}") from exc

    staging_root: Path | None = None
    detached_candidate: Path | None = None
    try:
        staging_root = Path(
            tempfile.mkdtemp(prefix=f".{output_path.name}.staging-", dir=output_path.parent)
        )
        inputs = {
            "before_progress_report": evidence(before["path"], before["sha256"]),
            "after_progress_report": evidence(after["path"], after["sha256"]),
            "source_pins": evidence(source_pins_path, source_pins_hash),
        }
        sources = {
            label: evidence(SOURCE_PATHS[label], source_hashes[label])
            for label in sorted(SOURCE_PATHS)
        }
        closing_records = [
            ("before_progress_report", before["path"], before["sha256"]),
            ("after_progress_report", after["path"], after["sha256"]),
            ("source_pins", source_pins_path.resolve(), source_pins_hash),
            *[
                (f"source_{label}", SOURCE_PATHS[label], source_hashes[label])
                for label in sorted(SOURCE_PATHS)
            ],
            *[
                (f"before_{name}", path, digest)
                for name, path, digest in before["evidence_records"]
            ],
            *[
                (f"after_{name}", path, digest)
                for name, path, digest in after["evidence_records"]
            ],
        ]
        for label, path, digest in closing_records:
            if sha256_file(path) != digest:
                raise ValueError(f"{label} changed before continuity audit completion")

        before_report = before["report"]
        after_report = after["report"]
        result = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "status": "passed",
            "auditor_version": AUDITOR_VERSION,
            "host": socket.gethostname(),
            "worker_memory_bytes": worker_memory_bytes,
            "output": str(output_path),
            "continuity_status": "verified_monotonic_progress",
            "before_progress_status": before_report["review_progress_status"],
            "after_progress_status": after_report["review_progress_status"],
            "observation_interval_sec": continuity["observation_interval_sec"],
            "before_completed_review_rows": before_report["completed_review_rows"],
            "after_completed_review_rows": after_report["completed_review_rows"],
            "new_review_rows": continuity["new_review_rows"],
            "before_completed_assigned_audio_hours": before_report[
                "completed_assigned_audio_hours"
            ],
            "after_completed_assigned_audio_hours": after_report[
                "completed_assigned_audio_hours"
            ],
            "new_assigned_audio_hours": continuity["new_assigned_audio_hours"],
            "before_submitted_part_count": before_report["submitted_part_count"],
            "after_submitted_part_count": after_report["submitted_part_count"],
            "new_part_count": continuity["new_part_count"],
            "reviewer_deltas": continuity["reviewer_deltas"],
            "inputs": inputs,
            "sources": sources,
            "evidence_file_count": len({str(path) for _, path, _ in closing_records}),
            "prior_shards_immutable": True,
            "ready_for_full_export_registry": after_report[
                "ready_for_full_export_registry"
            ],
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
            "ready_for_counting": False,
            "production_host_policy": "remote_worker_only_not_orchestration_mac",
            "counting_rule": (
                "Progress continuity proves monotonic review workload evidence only. "
                "It counts zero corpus hours and does not replace the complete export "
                "registry, assembler, independent listening audit, or v4 counting receipt."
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
    parser.add_argument("--before-progress", required=True, type=Path)
    parser.add_argument("--before-progress-sha256", required=True)
    parser.add_argument("--after-progress", required=True, type=Path)
    parser.add_argument("--after-progress-sha256", required=True)
    parser.add_argument("--source-pins", required=True, type=Path)
    parser.add_argument("--source-pins-sha256", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = build(
        args.before_progress,
        args.before_progress_sha256,
        args.after_progress,
        args.after_progress_sha256,
        args.source_pins,
        args.source_pins_sha256,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
