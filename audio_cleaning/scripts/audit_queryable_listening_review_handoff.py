#!/usr/bin/env python3
"""Independently audit a registry-v2 listening-review handoff before release."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import socket
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR.parent))

from host_safety import require_heavy_worker  # noqa: E402


AUDITOR_VERSION = "queryable_listening_review_handoff_auditor_v1"
SOURCE_PINS_VERSION = "queryable_listening_review_handoff_auditor_source_pins_v1"
REGISTRY_BUILDER_VERSION = "queryable_listening_review_ui_registry_builder_v2"
REGISTRY_VERSION = "queryable_listening_review_ui_registry_v2"
UI_BUILDER_VERSION = "queryable_listening_review_ui_builder_v3"
REGISTRY_BUILDER_SOURCE_PINS_VERSION = (
    "queryable_listening_review_ui_registry_builder_source_pins_v1"
)
UI_BUILDER_SOURCE_PINS_VERSION = (
    "queryable_listening_review_ui_builder_source_pins_v1"
)
AUDITOR_SOURCE_PATH = Path(__file__).resolve()
REGISTRY_BUILDER_SOURCE_PATH = (
    SCRIPT_DIR / "build_queryable_listening_review_ui_registry.py"
).resolve()
SOURCE_PATHS = {
    "auditor": AUDITOR_SOURCE_PATH,
    "registry_builder": REGISTRY_BUILDER_SOURCE_PATH,
}
REGISTRY_SOURCE_PATHS = {
    "assignment_builder": (SCRIPT_DIR / "build_queryable_listening_assignments.py").resolve(),
    "registry_builder": REGISTRY_BUILDER_SOURCE_PATH,
    "review_assembler": (SCRIPT_DIR / "assemble_queryable_listening_reviews.py").resolve(),
    "review_ui_source_pins": (
        SCRIPT_DIR.parent
        / "sources"
        / "queryable_listening_review_ui_builder_source_pins_v1.json"
    ).resolve(),
    "ui_builder": (SCRIPT_DIR / "build_queryable_listening_review_ui.py").resolve(),
}
UI_SOURCE_PATHS = {
    label: REGISTRY_SOURCE_PATHS[label]
    for label in ("assignment_builder", "review_assembler", "ui_builder")
}
ASSIGNMENT_SOURCE_PATHS = {
    "builder": REGISTRY_SOURCE_PATHS["assignment_builder"],
    "packaging_summary_reader": (
        SCRIPT_DIR / "run_queryable_counting_receipt.py"
    ).resolve(),
}
SUMMARY_FILENAME = "summary.json"
REGISTRY_FILENAME = "review_ui_registry.json"
REGISTRY_SUMMARY_KEYS = {
    "generated_at",
    "status",
    "registry_builder_version",
    "host",
    "worker_memory_bytes",
    "output_root",
    "reviewer_count",
    "review_rows",
    "shard_count",
    "maximum_assigned_audio_hours",
    "assigned_audio_hours",
    "registry",
    "inputs",
    "sources",
    "candidate_audio_hours",
    "counted_hours",
    "final_accepted_hours",
    "ready_for_review_handoff",
    "production_host_policy",
    "counting_rule",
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
UI_SUMMARY_KEYS = {
    "generated_at",
    "status",
    "ui_builder_version",
    "host",
    "worker_memory_bytes",
    "output_root",
    "reviewer_id",
    "review_rows",
    "assigned_audio_hours",
    "shard_count",
    "maximum_rows_per_shard",
    "maximum_audio_hours_per_shard",
    "shards",
    "inputs",
    "sources",
    "playback_contract",
    "audio_copied_or_decoded",
    "candidate_audio_hours",
    "counted_hours",
    "final_accepted_hours",
    "ready_for_human_review",
    "production_host_policy",
    "counting_rule",
}
SHEET_FIELDS = (
    "review_index",
    "assignment_id",
    "pass_index",
    "id",
    "audio_file",
    "text",
    "duration_sec",
    "speaker_global_id",
    "source",
    "review_protocol_version",
    "review_protocol_sha256",
    "label_audio_clean",
    "label_text_match",
    "label_single_speaker",
    "notes",
)
PLAYBACK_CONTRACT = {
    "entire_clip_required": True,
    "playback_speed": 1.0,
    "seeking_invalidates_confirmation": True,
    "rate_change_invalidates_confirmation": True,
    "labels_locked_until_playback_confirmation": True,
    "export_requires_all_confirmations_and_decisions": True,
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


def require_positive_float(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a positive finite number")
    parsed = float(value)
    if not math.isfinite(parsed) or parsed <= 0:
        raise ValueError(f"{label} must be a positive finite number")
    return parsed


def require_nonnegative_float(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a nonnegative finite number")
    parsed = float(value)
    if not math.isfinite(parsed) or parsed < 0:
        raise ValueError(f"{label} must be a nonnegative finite number")
    return parsed


def require_zero(value: Any, label: str) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != 0:
        raise ValueError(f"{label} must be exactly zero")


def canonical_path(value: Any, label: str) -> Path:
    path = Path(str(value or ""))
    if not path.is_absolute() or path.resolve() != path:
        raise ValueError(f"{label} must be a canonical absolute path")
    return path


def verify_file(path: Path, expected_sha256: str, label: str) -> str:
    expected = require_sha256(expected_sha256, f"expected {label} hash")
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"{label} is not a regular non-symlink file: {path}")
    actual = sha256_file(path)
    if actual != expected:
        raise ValueError(
            f"sha256 mismatch for {label} {path}: expected {expected}, got {actual}"
        )
    return actual


def read_json(path: Path, expected_sha256: str, label: str) -> tuple[dict[str, Any], str]:
    digest = verify_file(path, expected_sha256, label)
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be a JSON object")
    return value, digest


def evidence_record(
    value: Any,
    label: str,
    expected_path: Path | None = None,
    expected_sha256: str | None = None,
) -> tuple[Path, str]:
    if not isinstance(value, dict) or set(value) != {"path", "sha256"}:
        raise ValueError(f"{label} evidence keys mismatch")
    path = canonical_path(value.get("path"), f"{label} path")
    digest = require_sha256(value.get("sha256"), f"{label} hash")
    if expected_path is not None and path != expected_path.resolve():
        raise ValueError(f"{label} path mismatch")
    if expected_sha256 is not None and digest != expected_sha256:
        raise ValueError(f"{label} hash mismatch")
    verify_file(path, digest, label)
    return path, digest


def read_source_pins(path: Path, expected_sha256: str) -> tuple[dict[str, str], str]:
    value, digest = read_json(path, expected_sha256, "handoff auditor source pins")
    if set(value) != {"version", "sources"} or value.get("version") != SOURCE_PINS_VERSION:
        raise ValueError("handoff auditor source pins contract mismatch")
    sources = value.get("sources")
    if not isinstance(sources, dict) or set(sources) != set(SOURCE_PATHS):
        raise ValueError("handoff auditor source pins source keys mismatch")
    pins = {}
    for label, record in sources.items():
        if not isinstance(record, dict) or set(record) != {"sha256"}:
            raise ValueError(f"handoff auditor source pin {label} keys mismatch")
        pins[label] = require_sha256(record.get("sha256"), f"source pin {label}")
        verify_file(SOURCE_PATHS[label], pins[label], f"{label} source")
    return pins, digest


def read_registry_builder_pins(path: Path, digest: str) -> dict[str, str]:
    value, _ = read_json(path, digest, "registry builder source pins")
    if (
        set(value) != {"version", "sources"}
        or value.get("version") != REGISTRY_BUILDER_SOURCE_PINS_VERSION
    ):
        raise ValueError("registry builder source pins contract mismatch")
    sources = value.get("sources")
    if not isinstance(sources, dict) or set(sources) != set(REGISTRY_SOURCE_PATHS):
        raise ValueError("registry builder source pins source keys mismatch")
    pins = {}
    for label, record in sources.items():
        if not isinstance(record, dict) or set(record) != {"sha256"}:
            raise ValueError(f"registry builder source pin {label} keys mismatch")
        pins[label] = require_sha256(record.get("sha256"), f"registry source pin {label}")
        verify_file(REGISTRY_SOURCE_PATHS[label], pins[label], f"{label} source")
    return pins


def read_ui_builder_pins(path: Path, digest: str) -> dict[str, str]:
    value, _ = read_json(path, digest, "review UI builder source pins")
    if (
        set(value) != {"version", "sources"}
        or value.get("version") != UI_BUILDER_SOURCE_PINS_VERSION
    ):
        raise ValueError("review UI builder source pins contract mismatch")
    sources = value.get("sources")
    if not isinstance(sources, dict) or set(sources) != set(UI_SOURCE_PATHS):
        raise ValueError("review UI builder source pins source keys mismatch")
    pins = {}
    for label, record in sources.items():
        if not isinstance(record, dict) or set(record) != {"sha256"}:
            raise ValueError(f"review UI builder source pin {label} keys mismatch")
        pins[label] = require_sha256(record.get("sha256"), f"review UI source pin {label}")
        verify_file(UI_SOURCE_PATHS[label], pins[label], f"{label} source")
    return pins


def read_sheet(path: Path, digest: str, reviewer_id: str) -> list[float]:
    verify_file(path, digest, f"reviewer sheet {reviewer_id}")
    durations = []
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if tuple(reader.fieldnames or ()) != SHEET_FIELDS:
            raise ValueError(f"reviewer sheet columns mismatch: {reviewer_id}")
        for expected_index, row in enumerate(reader, 1):
            try:
                duration = float(str(row.get("duration_sec") or "").strip())
            except ValueError as exc:
                raise ValueError(
                    f"reviewer sheet duration mismatch: {reviewer_id}:{expected_index}"
                ) from exc
            if (
                str(row.get("review_index") or "").strip() != str(expected_index)
                or not math.isfinite(duration)
                or duration <= 0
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
            durations.append(duration)
    return durations


def verify_ui_summary(
    reviewer_dir: Path,
    reviewer: dict[str, Any],
    durations: list[float],
    assignment_path: Path,
    assignment_sha256: str,
    sheet_path: Path,
    sheet_sha256: str,
    protocol_path: Path,
    protocol_sha256: str,
    registry_source_pins_path: Path,
    registry_source_pins_sha256: str,
    ui_source_hashes: dict[str, str],
) -> list[tuple[Path, str]]:
    reviewer_id = str(reviewer.get("reviewer_id") or "")
    summary_path = reviewer_dir / SUMMARY_FILENAME
    expected_summary_hash = require_sha256(
        reviewer.get("review_ui_summary_sha256"),
        f"reviewer {reviewer_id} summary hash",
    )
    if canonical_path(
        reviewer.get("review_ui_summary"),
        f"reviewer {reviewer_id} summary path",
    ) != summary_path:
        raise ValueError(f"reviewer summary path mismatch: {reviewer_id}")
    summary, _ = read_json(summary_path, expected_summary_hash, f"reviewer summary {reviewer_id}")
    if not isinstance(summary, dict) or set(summary) != UI_SUMMARY_KEYS:
        raise ValueError(f"review UI summary keys mismatch: {reviewer_id}")
    if (
        summary.get("status") != "complete"
        or summary.get("ui_builder_version") != UI_BUILDER_VERSION
        or summary.get("reviewer_id") != reviewer_id
        or canonical_path(summary.get("output_root"), "review UI output root") != reviewer_dir
        or summary.get("ready_for_human_review") is not True
        or summary.get("audio_copied_or_decoded") is not False
        or summary.get("production_host_policy")
        != "remote_worker_only_not_orchestration_mac"
        or summary.get("playback_contract") != PLAYBACK_CONTRACT
    ):
        raise ValueError(f"review UI summary identity mismatch: {reviewer_id}")
    for key in ("candidate_audio_hours", "counted_hours", "final_accepted_hours"):
        require_zero(summary.get(key), f"review UI {reviewer_id} {key}")
    expected_rows = len(durations)
    expected_hours = round(sum(durations) / 3600, 9)
    summary_rows = require_positive_int(
        summary.get("review_rows"),
        f"review UI {reviewer_id} rows",
    )
    registry_rows = require_positive_int(
        reviewer.get("review_rows"),
        f"registry reviewer {reviewer_id} rows",
    )
    summary_hours = require_nonnegative_float(
        summary.get("assigned_audio_hours"),
        f"review UI {reviewer_id} assigned hours",
    )
    registry_hours = require_nonnegative_float(
        reviewer.get("assigned_audio_hours"),
        f"registry reviewer {reviewer_id} assigned hours",
    )
    if (
        summary_rows != expected_rows
        or registry_rows != expected_rows
        or summary_hours != expected_hours
        or registry_hours != expected_hours
    ):
        raise ValueError(f"review UI workload mismatch: {reviewer_id}")
    inputs = summary.get("inputs")
    if not isinstance(inputs, dict) or set(inputs) != {
        "assignment_summary",
        "reviewer_sheet",
        "review_protocol",
        "source_pins",
    }:
        raise ValueError(f"review UI input keys mismatch: {reviewer_id}")
    input_records = [
        evidence_record(
            inputs["assignment_summary"],
            f"review UI {reviewer_id} assignment",
            assignment_path,
            assignment_sha256,
        ),
        evidence_record(
            inputs["reviewer_sheet"],
            f"review UI {reviewer_id} sheet",
            sheet_path,
            sheet_sha256,
        ),
        evidence_record(
            inputs["source_pins"],
            f"review UI {reviewer_id} source pins",
            registry_source_pins_path,
            registry_source_pins_sha256,
        ),
        evidence_record(
            inputs["review_protocol"],
            f"review UI {reviewer_id} protocol",
            protocol_path,
            protocol_sha256,
        ),
    ]
    sources = summary.get("sources")
    if not isinstance(sources, dict) or set(sources) != set(UI_SOURCE_PATHS):
        raise ValueError(f"review UI source keys mismatch: {reviewer_id}")
    source_records = [
        evidence_record(
            sources[label],
            f"review UI {reviewer_id} {label} source",
            UI_SOURCE_PATHS[label],
            ui_source_hashes[label],
        )
        for label in sorted(UI_SOURCE_PATHS)
    ]
    maximum_rows = require_positive_int(
        summary.get("maximum_rows_per_shard"),
        f"review UI {reviewer_id} maximum rows",
    )
    maximum_hours = require_positive_float(
        summary.get("maximum_audio_hours_per_shard"),
        f"review UI {reviewer_id} maximum hours",
    )
    summary_shards = summary.get("shards")
    registry_shards = reviewer.get("shards")
    shard_count = require_positive_int(
        summary.get("shard_count"),
        f"review UI {reviewer_id} shard count",
    )
    if (
        not isinstance(summary_shards, list)
        or not isinstance(registry_shards, list)
        or len(summary_shards) != shard_count
        or len(registry_shards) != shard_count
    ):
        raise ValueError(f"review UI shard count mismatch: {reviewer_id}")
    files = [(summary_path, expected_summary_hash), *input_records, *source_records]
    expected_files = {SUMMARY_FILENAME}
    next_review_index = 1
    for shard_index, (ui_shard, registry_shard) in enumerate(
        zip(summary_shards, registry_shards, strict=True), 1
    ):
        if not isinstance(ui_shard, dict) or set(ui_shard) != {
            "shard_index",
            "start_review_index",
            "end_review_index",
            "review_rows",
            "assigned_audio_hours",
            "html",
            "export_filename",
        }:
            raise ValueError(f"review UI shard keys mismatch: {reviewer_id}:{shard_index}")
        if not isinstance(registry_shard, dict) or set(registry_shard) != {
            "shard_index",
            "start_review_index",
            "end_review_index",
            "review_rows",
            "assigned_audio_hours",
            "review_html",
            "review_html_sha256",
            "expected_export_filename",
        }:
            raise ValueError(f"registry shard keys mismatch: {reviewer_id}:{shard_index}")
        start = require_positive_int(ui_shard.get("start_review_index"), "shard start")
        end = require_positive_int(ui_shard.get("end_review_index"), "shard end")
        rows = require_positive_int(ui_shard.get("review_rows"), "shard rows")
        registry_shard_index = require_positive_int(
            registry_shard.get("shard_index"),
            "registry shard index",
        )
        registry_start = require_positive_int(
            registry_shard.get("start_review_index"),
            "registry shard start",
        )
        registry_end = require_positive_int(
            registry_shard.get("end_review_index"),
            "registry shard end",
        )
        registry_rows = require_positive_int(
            registry_shard.get("review_rows"),
            "registry shard rows",
        )
        ui_shard_index = require_positive_int(
            ui_shard.get("shard_index"),
            "review UI shard index",
        )
        ui_shard_hours = require_nonnegative_float(
            ui_shard.get("assigned_audio_hours"),
            "review UI shard assigned hours",
        )
        registry_shard_hours = require_nonnegative_float(
            registry_shard.get("assigned_audio_hours"),
            "registry shard assigned hours",
        )
        expected_shard_hours = round(sum(durations[start - 1 : end]) / 3600, 9)
        html_filename = f"review-{shard_index:05d}.html"
        html_path = reviewer_dir / html_filename
        export_filename = f"{reviewer_id}.part-{shard_index:05d}.jsonl"
        html_record = ui_shard.get("html")
        if (
            ui_shard_index != shard_index
            or registry_shard_index != shard_index
            or start != next_review_index
            or registry_start != start
            or end != start + rows - 1
            or registry_end != end
            or registry_rows != rows
            or rows > maximum_rows
            or end > expected_rows
            or ui_shard_hours != expected_shard_hours
            or registry_shard_hours != expected_shard_hours
            or (expected_shard_hours > maximum_hours + 1e-9 and rows != 1)
            or ui_shard.get("export_filename") != export_filename
            or registry_shard.get("expected_export_filename") != export_filename
        ):
            raise ValueError(f"review shard mismatch: {reviewer_id}:{shard_index}")
        ui_html_path, ui_html_hash = evidence_record(
            html_record,
            f"review UI HTML {reviewer_id}:{shard_index}",
            html_path,
        )
        if (
            canonical_path(
                registry_shard.get("review_html"),
                f"registry HTML path {reviewer_id}:{shard_index}",
            )
            != html_path
            or registry_shard.get("review_html_sha256") != ui_html_hash
        ):
            raise ValueError(f"registry HTML mismatch: {reviewer_id}:{shard_index}")
        files.append((ui_html_path, ui_html_hash))
        expected_files.add(html_filename)
        next_review_index = end + 1
    if next_review_index != expected_rows + 1:
        raise ValueError(f"review UI shard coverage mismatch: {reviewer_id}")
    if {path.name for path in reviewer_dir.iterdir()} != expected_files:
        raise ValueError(f"review UI directory coverage mismatch: {reviewer_id}")
    return files


def audit(
    assignment_summary_path: Path,
    assignment_summary_sha256: str,
    registry_summary_path: Path,
    registry_summary_sha256: str,
    expected_maximum_assigned_audio_hours_value: Any,
    source_pins_path: Path,
    source_pins_sha256: str,
    output_path_value: Path,
) -> dict[str, Any]:
    worker_memory_bytes = require_heavy_worker(
        "production queryable listening review handoff audit"
    )
    expected_maximum_assigned_audio_hours = require_positive_float(
        expected_maximum_assigned_audio_hours_value,
        "expected_maximum_assigned_audio_hours",
    )
    source_hashes, source_pins_hash = read_source_pins(
        source_pins_path,
        source_pins_sha256,
    )
    registry_summary, registry_summary_hash = read_json(
        registry_summary_path,
        registry_summary_sha256,
        "review UI registry summary",
    )
    if set(registry_summary) != REGISTRY_SUMMARY_KEYS:
        raise ValueError("review UI registry summary keys mismatch")
    output_root = canonical_path(
        registry_summary.get("output_root"),
        "review UI registry output root",
    )
    if (
        registry_summary.get("status") != "complete"
        or registry_summary.get("registry_builder_version") != REGISTRY_BUILDER_VERSION
        or registry_summary_path.resolve().parent != output_root
        or registry_summary.get("ready_for_review_handoff") is not True
        or registry_summary.get("production_host_policy")
        != "remote_worker_only_not_orchestration_mac"
    ):
        raise ValueError("review UI registry summary identity mismatch")
    for key in ("candidate_audio_hours", "counted_hours", "final_accepted_hours"):
        require_zero(registry_summary.get(key), f"review UI registry {key}")
    maximum_hours = require_positive_float(
        registry_summary.get("maximum_assigned_audio_hours"),
        "registry maximum assigned audio hours",
    )
    if maximum_hours != expected_maximum_assigned_audio_hours:
        raise ValueError("registry maximum assigned audio hours mismatch")
    summary_reviewer_count = require_nonnegative_int(
        registry_summary.get("reviewer_count"),
        "registry summary reviewer count",
    )
    summary_review_rows = require_nonnegative_int(
        registry_summary.get("review_rows"),
        "registry summary review rows",
    )
    summary_shard_count = require_nonnegative_int(
        registry_summary.get("shard_count"),
        "registry summary shard count",
    )
    summary_assigned_hours = require_nonnegative_float(
        registry_summary.get("assigned_audio_hours"),
        "registry summary assigned hours",
    )

    inputs = registry_summary.get("inputs")
    if not isinstance(inputs, dict) or set(inputs) != {
        "assignment_summary",
        "review_ui_root",
        "source_pins",
    }:
        raise ValueError("review UI registry input keys mismatch")
    assignment_path, assignment_hash = evidence_record(
        inputs["assignment_summary"],
        "registry assignment summary",
        assignment_summary_path,
        require_sha256(assignment_summary_sha256, "assignment summary hash"),
    )
    ui_root_record = inputs.get("review_ui_root")
    if not isinstance(ui_root_record, dict) or set(ui_root_record) != {"path"}:
        raise ValueError("review UI root evidence keys mismatch")
    ui_root = canonical_path(ui_root_record.get("path"), "review UI root")
    if not ui_root.is_dir() or ui_root.is_symlink():
        raise ValueError("review UI root is not a non-symlink directory")
    registry_pins_path, registry_pins_hash = evidence_record(
        inputs["source_pins"],
        "registry builder source pins",
    )
    registry_source_hashes = read_registry_builder_pins(
        registry_pins_path,
        registry_pins_hash,
    )
    if registry_source_hashes["registry_builder"] != source_hashes["registry_builder"]:
        raise ValueError("registry builder source pin mismatch across contracts")
    ui_source_pins_path = REGISTRY_SOURCE_PATHS["review_ui_source_pins"]
    ui_source_pins_hash = registry_source_hashes["review_ui_source_pins"]
    ui_source_hashes = read_ui_builder_pins(
        ui_source_pins_path,
        ui_source_pins_hash,
    )
    sources = registry_summary.get("sources")
    if not isinstance(sources, dict) or set(sources) != set(REGISTRY_SOURCE_PATHS):
        raise ValueError("review UI registry source keys mismatch")
    registry_source_records = [
        evidence_record(
            sources[label],
            f"registry {label} source",
            REGISTRY_SOURCE_PATHS[label],
            registry_source_hashes[label],
        )
        for label in sorted(REGISTRY_SOURCE_PATHS)
    ]

    assignment_summary, _ = read_json(
        assignment_path,
        assignment_hash,
        "assignment summary",
    )
    if set(assignment_summary) != ASSIGNMENT_SUMMARY_KEYS:
        raise ValueError("assignment summary keys mismatch")
    active_reviewers = assignment_summary.get("active_reviewers")
    sheets = assignment_summary.get("reviewer_sheets")
    if (
        assignment_summary.get("status") != "complete"
        or assignment_summary.get("ready_for_human_review") is not True
        or not isinstance(active_reviewers, list)
        or any(not isinstance(value, str) or not value for value in active_reviewers)
        or active_reviewers != sorted(set(active_reviewers))
        or assignment_summary.get("active_reviewer_count") != len(active_reviewers)
        or not isinstance(sheets, dict)
        or set(sheets) != set(active_reviewers)
    ):
        raise ValueError("assignment summary reviewer contract mismatch")
    for key in ("candidate_audio_hours", "counted_hours", "final_accepted_hours"):
        require_zero(assignment_summary.get(key), f"assignment summary {key}")
    assignment_records = [
        evidence_record(
            assignment_summary.get("assignments"),
            "assignment ledger",
        )
    ]
    assignment_inputs = assignment_summary.get("inputs")
    if (
        not isinstance(assignment_inputs, dict)
        or set(assignment_inputs) != ASSIGNMENT_INPUT_KEYS
    ):
        raise ValueError("assignment summary input keys mismatch")
    assignment_input_records = {
        label: evidence_record(
            assignment_inputs[label],
            f"assignment {label} input",
        )
        for label in sorted(ASSIGNMENT_INPUT_KEYS)
    }
    assignment_records.extend(assignment_input_records.values())
    assignment_sources = assignment_summary.get("sources")
    if (
        not isinstance(assignment_sources, dict)
        or set(assignment_sources) != set(ASSIGNMENT_SOURCE_PATHS)
    ):
        raise ValueError("assignment summary source keys mismatch")
    for label in sorted(ASSIGNMENT_SOURCE_PATHS):
        expected_hash = (
            registry_source_hashes["assignment_builder"]
            if label == "builder"
            else None
        )
        assignment_records.append(
            evidence_record(
                assignment_sources[label],
                f"assignment {label} source",
                ASSIGNMENT_SOURCE_PATHS[label],
                expected_hash,
            )
        )
    sheet_records: dict[str, tuple[Path, str]] = {}
    reviewer_durations: dict[str, list[float]] = {}
    for reviewer_id in active_reviewers:
        sheet_path, sheet_hash = evidence_record(
            sheets[reviewer_id],
            f"assignment reviewer sheet {reviewer_id}",
        )
        sheet_records[reviewer_id] = (sheet_path, sheet_hash)
        reviewer_durations[reviewer_id] = read_sheet(
            sheet_path,
            sheet_hash,
            reviewer_id,
        )
    if assignment_summary.get("assignment_rows") != sum(
        len(rows) for rows in reviewer_durations.values()
    ):
        raise ValueError("assignment summary row count mismatch")

    registry_record = registry_summary.get("registry")
    registry_path, registry_hash = evidence_record(
        registry_record,
        "review UI registry",
        output_root / REGISTRY_FILENAME,
    )
    registry, _ = read_json(registry_path, registry_hash, "review UI registry")
    if set(registry) != {
        "version",
        "assignment_summary_sha256",
        "maximum_assigned_audio_hours",
        "assigned_audio_hours",
        "reviewers",
    }:
        raise ValueError("review UI registry keys mismatch")
    if (
        registry.get("version") != REGISTRY_VERSION
        or registry.get("assignment_summary_sha256") != assignment_hash
        or registry.get("maximum_assigned_audio_hours") != maximum_hours
    ):
        raise ValueError("review UI registry identity mismatch")
    reviewers = registry.get("reviewers")
    if not isinstance(reviewers, list):
        raise ValueError("review UI registry reviewers must be an array")
    assigned_reviewers = sorted(
        reviewer_id for reviewer_id, durations in reviewer_durations.items() if durations
    )
    reviewer_ids = [
        str(reviewer.get("reviewer_id") or "")
        if isinstance(reviewer, dict)
        else ""
        for reviewer in reviewers
    ]
    if reviewer_ids != assigned_reviewers:
        raise ValueError("review UI registry reviewer coverage mismatch")
    if {path.name for path in ui_root.iterdir()} != set(assigned_reviewers):
        raise ValueError("review UI root coverage mismatch")

    evidence: dict[Path, str] = {
        registry_summary_path.resolve(): registry_summary_hash,
        assignment_path: assignment_hash,
        source_pins_path.resolve(): source_pins_hash,
        registry_pins_path: registry_pins_hash,
        registry_path: registry_hash,
        **{SOURCE_PATHS[label]: digest for label, digest in source_hashes.items()},
        **{
            REGISTRY_SOURCE_PATHS[label]: digest
            for label, digest in registry_source_hashes.items()
        },
        **{path: digest for path, digest in registry_source_records},
        **{path: digest for path, digest in assignment_records},
        **{path: digest for path, digest in sheet_records.values()},
    }
    total_rows = 0
    total_shards = 0
    total_duration_seconds = 0.0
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
        reviewer_dir = ui_root / reviewer_id
        if not reviewer_dir.is_dir() or reviewer_dir.is_symlink():
            raise ValueError(f"review UI reviewer directory is invalid: {reviewer_id}")
        files = verify_ui_summary(
            reviewer_dir,
            reviewer,
            reviewer_durations[reviewer_id],
            assignment_path,
            assignment_hash,
            *sheet_records[reviewer_id],
            *assignment_input_records["review_protocol"],
            ui_source_pins_path,
            ui_source_pins_hash,
            ui_source_hashes,
        )
        for path, digest in files:
            prior = evidence.get(path)
            if prior is not None and prior != digest:
                raise ValueError(f"conflicting evidence hashes for {path}")
            evidence[path] = digest
        total_rows += reviewer["review_rows"]
        total_shards += len(reviewer["shards"])
        total_duration_seconds += sum(reviewer_durations[reviewer_id])
    assigned_audio_hours = round(total_duration_seconds / 3600, 9)
    registry_assigned_hours = require_nonnegative_float(
        registry.get("assigned_audio_hours"),
        "review UI registry assigned hours",
    )
    if (
        registry_assigned_hours != assigned_audio_hours
        or summary_assigned_hours != assigned_audio_hours
        or total_duration_seconds / 3600 > maximum_hours + 1e-12
        or summary_reviewer_count != len(reviewers)
        or summary_review_rows != total_rows
        or summary_shard_count != total_shards
    ):
        raise ValueError("review UI registry aggregate mismatch")
    for path, digest in evidence.items():
        if sha256_file(path) != digest:
            raise ValueError(f"handoff evidence changed before audit completion: {path}")
    if {path.name for path in ui_root.iterdir()} != set(assigned_reviewers):
        raise ValueError("review UI root changed before handoff audit completion")
    for reviewer in reviewers:
        reviewer_id = reviewer["reviewer_id"]
        expected_files = {
            SUMMARY_FILENAME,
            *(Path(shard["review_html"]).name for shard in reviewer["shards"]),
        }
        if {path.name for path in (ui_root / reviewer_id).iterdir()} != expected_files:
            raise ValueError(
                "review UI directory changed before handoff audit completion: "
                f"{reviewer_id}"
            )

    output_path = output_path_value.absolute()
    output_parent = output_path.parent
    output_parent.mkdir(parents=True, exist_ok=True)
    if os.path.lexists(output_path):
        raise ValueError(f"handoff audit output already exists: {output_path}")
    lock_path = output_parent / f".{output_path.name}.handoff-audit.lock"
    try:
        lock_path.mkdir()
    except FileExistsError as exc:
        raise ValueError(f"handoff audit lock already exists: {lock_path}") from exc
    temporary_path: Path | None = None
    try:
        report = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "status": "passed",
            "auditor_version": AUDITOR_VERSION,
            "host": socket.gethostname(),
            "worker_memory_bytes": worker_memory_bytes,
            "expected_maximum_assigned_audio_hours": expected_maximum_assigned_audio_hours,
            "assigned_audio_hours": assigned_audio_hours,
            "reviewer_count": len(reviewers),
            "review_rows": total_rows,
            "shard_count": total_shards,
            "inputs": {
                "assignment_summary": {
                    "path": str(assignment_path),
                    "sha256": assignment_hash,
                },
                "review_ui_registry_summary": {
                    "path": str(registry_summary_path.resolve()),
                    "sha256": registry_summary_hash,
                },
                "review_ui_registry": {
                    "path": str(registry_path),
                    "sha256": registry_hash,
                },
                "source_pins": {
                    "path": str(source_pins_path.resolve()),
                    "sha256": source_pins_hash,
                },
            },
            "sources": {
                label: {
                    "path": str(SOURCE_PATHS[label]),
                    "sha256": source_hashes[label],
                }
                for label in sorted(SOURCE_PATHS)
            },
            "evidence_file_count": len(evidence),
            "audio_copied_or_decoded": False,
            "remote_action_taken": False,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
            "ready_for_authorized_review_release": True,
            "production_host_policy": "remote_worker_only_not_orchestration_mac",
            "counting_rule": (
                "A passing handoff audit proves registry integrity and workload-cap "
                "compliance only. It does not authorize release, attest completed "
                "review, or count corpus hours."
            ),
        }
        file_descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{output_path.name}.",
            suffix=".tmp",
            dir=output_parent,
        )
        temporary_path = Path(temporary_name)
        with os.fdopen(file_descriptor, "w", encoding="utf-8") as handle:
            json.dump(report, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.rename(temporary_path, output_path)
        temporary_path = None
        return report
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
        lock_path.rmdir()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assignment-summary", required=True, type=Path)
    parser.add_argument("--assignment-summary-sha256", required=True)
    parser.add_argument("--review-ui-registry-summary", required=True, type=Path)
    parser.add_argument("--review-ui-registry-summary-sha256", required=True)
    parser.add_argument(
        "--expected-maximum-assigned-audio-hours",
        required=True,
        type=float,
    )
    parser.add_argument("--source-pins", required=True, type=Path)
    parser.add_argument("--source-pins-sha256", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = audit(
        args.assignment_summary,
        args.assignment_summary_sha256,
        args.review_ui_registry_summary,
        args.review_ui_registry_summary_sha256,
        args.expected_maximum_assigned_audio_hours,
        args.source_pins,
        args.source_pins_sha256,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
