#!/usr/bin/env python3
"""Seal all assignment-bound reviewer UIs into one immutable handoff registry."""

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
from pathlib import Path
from typing import Any


SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
sys.path.insert(0, str(SCRIPT_DIR.parent))

import assemble_queryable_listening_reviews as review_assembler  # noqa: E402
import build_queryable_listening_assignments as assignment_builder  # noqa: E402
import build_queryable_listening_review_ui as ui_builder  # noqa: E402
from host_safety import require_heavy_worker  # noqa: E402


REGISTRY_BUILDER_VERSION = "queryable_listening_review_ui_registry_builder_v2"
REGISTRY_VERSION = "queryable_listening_review_ui_registry_v2"
SOURCE_PINS_VERSION = "queryable_listening_review_ui_registry_builder_source_pins_v1"
REGISTRY_BUILDER_SOURCE_PATH = Path(__file__).resolve()
CANONICAL_UI_SOURCE_PINS_PATH = (
    SCRIPT_DIR.parent
    / "sources"
    / "queryable_listening_review_ui_builder_source_pins_v1.json"
).resolve()
SOURCE_PATHS = {
    "assignment_builder": Path(assignment_builder.__file__).resolve(),
    "registry_builder": REGISTRY_BUILDER_SOURCE_PATH,
    "review_assembler": Path(review_assembler.__file__).resolve(),
    "review_ui_source_pins": CANONICAL_UI_SOURCE_PINS_PATH,
    "ui_builder": Path(ui_builder.__file__).resolve(),
}
REGISTRY_FILENAME = "review_ui_registry.json"
SUMMARY_FILENAME = "summary.json"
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
SHARD_KEYS = {
    "shard_index",
    "start_review_index",
    "end_review_index",
    "review_rows",
    "assigned_audio_hours",
    "html",
    "export_filename",
}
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


def require_zero(value: Any, label: str) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != 0:
        raise ValueError(f"{label} must be exactly zero")


def require_positive_int(value: Any, label: str) -> int:
    if type(value) is not int or value < 1:
        raise ValueError(f"{label} must be a positive integer")
    return value


def require_positive_float(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a positive finite number")
    parsed = float(value)
    if not math.isfinite(parsed) or parsed <= 0:
        raise ValueError(f"{label} must be a positive finite number")
    return parsed


def read_sheet_durations(path: Path, reviewer_id: str) -> list[float]:
    durations = []
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if tuple(reader.fieldnames or ()) != assignment_builder.SHEET_FIELDS:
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


def require_evidence_record(
    value: Any,
    expected_path: Path,
    expected_sha256: str,
    label: str,
) -> None:
    if not isinstance(value, dict) or set(value) != {"path", "sha256"}:
        raise ValueError(f"{label} evidence keys mismatch")
    path = Path(str(value.get("path") or ""))
    expected_path = expected_path.resolve()
    if (
        not path.is_absolute()
        or path.resolve() != path
        or path != expected_path
        or value.get("sha256") != expected_sha256
    ):
        raise ValueError(f"{label} evidence mismatch")


def read_ui_summary(
    reviewer_dir: Path,
    reviewer_id: str,
    durations: list[float],
    assignment_summary_path: Path,
    assignment_summary_sha256: str,
    sheet_path: Path,
    sheet_sha256: str,
    protocol_path: Path,
    protocol_sha256: str,
    source_hashes: dict[str, str],
) -> tuple[dict[str, Any], str, list[dict[str, Any]]]:
    summary_path = reviewer_dir / ui_builder.SUMMARY_FILENAME
    if not summary_path.is_file() or summary_path.is_symlink():
        raise ValueError(f"review UI summary is unavailable: {reviewer_id}")
    summary_hash = sha256_file(summary_path)
    value = json.loads(summary_path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or set(value) != UI_SUMMARY_KEYS:
        raise ValueError(f"review UI summary keys mismatch: {reviewer_id}")
    if (
        value.get("status") != "complete"
        or value.get("ui_builder_version") != ui_builder.UI_BUILDER_VERSION
        or value.get("reviewer_id") != reviewer_id
        or Path(str(value.get("output_root") or "")) != reviewer_dir
        or value.get("ready_for_human_review") is not True
        or value.get("audio_copied_or_decoded") is not False
        or value.get("production_host_policy")
        != "remote_worker_only_not_orchestration_mac"
    ):
        raise ValueError(f"review UI summary identity mismatch: {reviewer_id}")
    for key in ("candidate_audio_hours", "counted_hours", "final_accepted_hours"):
        require_zero(value.get(key), f"review UI {reviewer_id} {key}")
    if value.get("playback_contract") != PLAYBACK_CONTRACT:
        raise ValueError(f"review UI playback contract mismatch: {reviewer_id}")

    inputs = value.get("inputs")
    if not isinstance(inputs, dict) or set(inputs) != {
        "assignment_summary",
        "reviewer_sheet",
        "review_protocol",
        "source_pins",
    }:
        raise ValueError(f"review UI input keys mismatch: {reviewer_id}")
    require_evidence_record(
        inputs["assignment_summary"],
        assignment_summary_path,
        assignment_summary_sha256,
        f"review UI {reviewer_id} assignment summary",
    )
    require_evidence_record(
        inputs["reviewer_sheet"],
        sheet_path,
        sheet_sha256,
        f"review UI {reviewer_id} sheet",
    )
    require_evidence_record(
        inputs["review_protocol"],
        protocol_path,
        protocol_sha256,
        f"review UI {reviewer_id} protocol",
    )
    require_evidence_record(
        inputs["source_pins"],
        CANONICAL_UI_SOURCE_PINS_PATH,
        source_hashes["review_ui_source_pins"],
        f"review UI {reviewer_id} source pins",
    )
    ui_sources = value.get("sources")
    expected_ui_sources = {
        label: evidence(ui_builder.SOURCE_PATHS[label], source_hashes[label])
        for label in sorted(ui_builder.SOURCE_PATHS)
    }
    if ui_sources != expected_ui_sources:
        raise ValueError(f"review UI source evidence mismatch: {reviewer_id}")

    review_rows = require_positive_int(
        value.get("review_rows"), f"review UI {reviewer_id} review_rows"
    )
    if review_rows != len(durations):
        raise ValueError(f"review UI row count mismatch: {reviewer_id}")
    assigned_audio_hours = round(sum(durations) / 3600, 9)
    if value.get("assigned_audio_hours") != assigned_audio_hours:
        raise ValueError(f"review UI assigned hours mismatch: {reviewer_id}")
    maximum_rows = require_positive_int(
        value.get("maximum_rows_per_shard"),
        f"review UI {reviewer_id} maximum rows",
    )
    maximum_hours = require_positive_float(
        value.get("maximum_audio_hours_per_shard"),
        f"review UI {reviewer_id} maximum hours",
    )
    shard_count = require_positive_int(
        value.get("shard_count"), f"review UI {reviewer_id} shard_count"
    )
    shards = value.get("shards")
    if not isinstance(shards, list) or len(shards) != shard_count:
        raise ValueError(f"review UI shard count mismatch: {reviewer_id}")

    registry_shards = []
    expected_files = {ui_builder.SUMMARY_FILENAME}
    next_review_index = 1
    for expected_shard_index, shard in enumerate(shards, 1):
        if not isinstance(shard, dict) or set(shard) != SHARD_KEYS:
            raise ValueError(f"review UI shard keys mismatch: {reviewer_id}")
        shard_index = require_positive_int(
            shard.get("shard_index"), f"review UI {reviewer_id} shard index"
        )
        start = require_positive_int(
            shard.get("start_review_index"),
            f"review UI {reviewer_id} shard start",
        )
        end = require_positive_int(
            shard.get("end_review_index"),
            f"review UI {reviewer_id} shard end",
        )
        rows = require_positive_int(
            shard.get("review_rows"), f"review UI {reviewer_id} shard rows"
        )
        if (
            shard_index != expected_shard_index
            or start != next_review_index
            or end != start + rows - 1
            or end > review_rows
            or rows > maximum_rows
        ):
            raise ValueError(f"review UI shard range mismatch: {reviewer_id}")
        shard_hours = round(sum(durations[start - 1 : end]) / 3600, 9)
        if shard.get("assigned_audio_hours") != shard_hours:
            raise ValueError(f"review UI shard hours mismatch: {reviewer_id}")
        if shard_hours > maximum_hours + 1e-9 and rows != 1:
            raise ValueError(f"review UI shard exceeds audio-hour bound: {reviewer_id}")

        html_filename = ui_builder.HTML_FILENAME_TEMPLATE.format(
            shard_index=shard_index
        )
        html_path = reviewer_dir / html_filename
        html_record = shard.get("html")
        if not isinstance(html_record, dict) or set(html_record) != {"path", "sha256"}:
            raise ValueError(f"review UI HTML evidence mismatch: {reviewer_id}")
        expected_html_hash = verify_hash(
            html_path,
            html_record.get("sha256"),
            f"review UI HTML {reviewer_id}:{shard_index}",
        )
        if Path(str(html_record.get("path") or "")) != html_path:
            raise ValueError(f"review UI HTML path mismatch: {reviewer_id}")
        export_filename = ui_builder.EXPORT_FILENAME_TEMPLATE.format(
            reviewer_id=reviewer_id,
            shard_index=shard_index,
        )
        if shard.get("export_filename") != export_filename:
            raise ValueError(f"review UI export filename mismatch: {reviewer_id}")
        expected_files.add(html_filename)
        registry_shards.append(
            {
                "shard_index": shard_index,
                "start_review_index": start,
                "end_review_index": end,
                "review_rows": rows,
                "assigned_audio_hours": shard_hours,
                "review_html": str(html_path),
                "review_html_sha256": expected_html_hash,
                "expected_export_filename": export_filename,
            }
        )
        next_review_index = end + 1
    if next_review_index != review_rows + 1:
        raise ValueError(f"review UI shard coverage mismatch: {reviewer_id}")
    actual_files = {path.name for path in reviewer_dir.iterdir()}
    if actual_files != expected_files:
        raise ValueError(
            f"review UI directory coverage mismatch: {reviewer_id}: "
            f"missing={sorted(expected_files - actual_files)}, "
            f"unexpected={sorted(actual_files - expected_files)}"
        )
    return value, summary_hash, registry_shards


def require_ui_root(path_value: Path) -> Path:
    path = path_value.resolve()
    if not path_value.is_dir() or path_value.is_symlink():
        raise ValueError("review UI root is not a non-symlink directory")
    return path


def build(
    assignment_summary_path: Path,
    assignment_summary_sha256: str,
    ui_root_value: Path,
    source_pins_path: Path,
    source_pins_sha256: str,
    maximum_assigned_audio_hours_value: Any,
    output_root_value: Path,
) -> dict[str, Any]:
    worker_memory_bytes = require_heavy_worker(
        "production queryable listening review UI registry construction"
    )
    maximum_assigned_audio_hours = require_positive_float(
        maximum_assigned_audio_hours_value,
        "maximum_assigned_audio_hours",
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
    protocol_path, protocol_sha256 = nested_records["review_protocol"]
    ui_root = require_ui_root(ui_root_value)
    reviewer_durations = {
        reviewer_id: read_sheet_durations(sheets[reviewer_id][0], reviewer_id)
        for reviewer_id in assignment_summary["active_reviewers"]
    }
    assigned_reviewers = sorted(
        reviewer_id
        for reviewer_id, durations in reviewer_durations.items()
        if durations
    )
    actual_reviewer_entries = {path.name for path in ui_root.iterdir()}
    if actual_reviewer_entries != set(assigned_reviewers):
        raise ValueError(
            "review UI root coverage mismatch: "
            f"missing={sorted(set(assigned_reviewers) - actual_reviewer_entries)}, "
            f"unexpected={sorted(actual_reviewer_entries - set(assigned_reviewers))}"
        )
    for reviewer_id in assigned_reviewers:
        reviewer_dir = ui_root / reviewer_id
        if not reviewer_dir.is_dir() or reviewer_dir.is_symlink():
            raise ValueError(f"review UI directory is invalid: {reviewer_id}")

    output_root = output_root_value.resolve()
    if output_root == ui_root or output_root.is_relative_to(ui_root):
        raise ValueError("output root must be outside the review UI root")
    output_parent = output_root.parent
    output_parent.mkdir(parents=True, exist_ok=True)
    if os.path.lexists(output_root):
        raise ValueError(f"output root already exists: {output_root}")
    lock_path = output_parent / f".{output_root.name}.review-ui-registry.lock"
    try:
        lock_path.mkdir()
    except FileExistsError as exc:
        raise ValueError(f"review UI registry lock already exists: {lock_path}") from exc

    staging_root: Path | None = None
    try:
        staging_root = Path(
            tempfile.mkdtemp(prefix=f".{output_root.name}.staging-", dir=output_parent)
        )
        reviewer_records = []
        ui_evidence = {}
        for reviewer_id in assigned_reviewers:
            reviewer_dir = ui_root / reviewer_id
            sheet_path, sheet_sha256 = sheets[reviewer_id]
            _, summary_hash, shards = read_ui_summary(
                reviewer_dir,
                reviewer_id,
                reviewer_durations[reviewer_id],
                assignment_summary_path,
                assignment_summary_hash,
                sheet_path,
                sheet_sha256,
                protocol_path,
                protocol_sha256,
                source_hashes,
            )
            summary_path = reviewer_dir / ui_builder.SUMMARY_FILENAME
            ui_evidence[f"summary_{reviewer_id}"] = evidence(
                summary_path, summary_hash
            )
            for shard in shards:
                html_path = Path(shard["review_html"])
                ui_evidence[
                    f"html_{reviewer_id}_{shard['shard_index']:05d}"
                ] = evidence(html_path, shard["review_html_sha256"])
            reviewer_records.append(
                {
                    "reviewer_id": reviewer_id,
                    "review_rows": len(reviewer_durations[reviewer_id]),
                    "assigned_audio_hours": round(
                        sum(reviewer_durations[reviewer_id]) / 3600, 9
                    ),
                    "review_ui_summary": str(summary_path),
                    "review_ui_summary_sha256": summary_hash,
                    "shards": shards,
                }
            )

        total_duration_seconds = sum(
            sum(reviewer_durations[reviewer_id])
            for reviewer_id in assigned_reviewers
        )
        exact_assigned_audio_hours = total_duration_seconds / 3600
        if exact_assigned_audio_hours > maximum_assigned_audio_hours + 1e-12:
            raise ValueError(
                "review UI registry exceeds maximum assigned audio hours: "
                f"assigned={exact_assigned_audio_hours:.9f}, "
                f"maximum={maximum_assigned_audio_hours:.9f}"
            )
        assigned_audio_hours = round(exact_assigned_audio_hours, 9)
        registry = {
            "version": REGISTRY_VERSION,
            "assignment_summary_sha256": assignment_summary_hash,
            "maximum_assigned_audio_hours": maximum_assigned_audio_hours,
            "assigned_audio_hours": assigned_audio_hours,
            "reviewers": reviewer_records,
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
            "review_ui_root": {"path": str(ui_root)},
            "source_pins": evidence(source_pins_path, source_pins_hash),
        }
        sources = {
            label: evidence(SOURCE_PATHS[label], source_hashes[label])
            for label in sorted(SOURCE_PATHS)
        }
        closing_records = {
            "assignment_summary": inputs["assignment_summary"],
            "source_pins": inputs["source_pins"],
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
            **ui_evidence,
        }
        for label, record in closing_records.items():
            if sha256_file(Path(record["path"])) != record["sha256"]:
                raise ValueError(f"{label} changed before UI registry completion")
        if {path.name for path in ui_root.iterdir()} != set(assigned_reviewers):
            raise ValueError("review UI root changed before registry completion")
        for reviewer in reviewer_records:
            reviewer_dir = ui_root / reviewer["reviewer_id"]
            expected_files = {
                ui_builder.SUMMARY_FILENAME,
                *(Path(shard["review_html"]).name for shard in reviewer["shards"]),
            }
            if {path.name for path in reviewer_dir.iterdir()} != expected_files:
                raise ValueError(
                    "review UI directory changed before registry completion: "
                    f"{reviewer['reviewer_id']}"
                )

        result = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "status": "complete",
            "registry_builder_version": REGISTRY_BUILDER_VERSION,
            "host": socket.gethostname(),
            "worker_memory_bytes": worker_memory_bytes,
            "output_root": str(output_root),
            "reviewer_count": len(reviewer_records),
            "review_rows": sum(record["review_rows"] for record in reviewer_records),
            "shard_count": sum(len(record["shards"]) for record in reviewer_records),
            "maximum_assigned_audio_hours": maximum_assigned_audio_hours,
            "assigned_audio_hours": assigned_audio_hours,
            "registry": {
                "path": str(output_root / REGISTRY_FILENAME),
                "sha256": registry_hash,
            },
            "inputs": inputs,
            "sources": sources,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
            "ready_for_review_handoff": True,
            "production_host_policy": "remote_worker_only_not_orchestration_mac",
            "counting_rule": (
                "The UI registry is immutable review-handoff evidence and counts zero "
                "hours. Returned decisions must still pass progress validation, complete "
                "export sealing, assembly, independent listening audit, and the v4 "
                "counting receipt."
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
    parser.add_argument("--review-ui-root", required=True, type=Path)
    parser.add_argument("--source-pins", required=True, type=Path)
    parser.add_argument("--source-pins-sha256", required=True)
    parser.add_argument(
        "--maximum-assigned-audio-hours",
        required=True,
        type=float,
    )
    parser.add_argument("--output-root", required=True, type=Path)
    args = parser.parse_args()
    result = build(
        args.assignment_summary,
        args.assignment_summary_sha256,
        args.review_ui_root,
        args.source_pins,
        args.source_pins_sha256,
        args.maximum_assigned_audio_hours,
        args.output_root,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
