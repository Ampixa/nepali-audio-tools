#!/usr/bin/env python3
"""Classify incomplete or locked progress-cycle state without mutating it."""

from __future__ import annotations

import argparse
import json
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

import run_queryable_listening_review_progress_cycle as cycle_runner  # noqa: E402
from host_safety import require_heavy_worker  # noqa: E402


AUDITOR_VERSION = "queryable_listening_review_progress_cycle_recovery_auditor_v1"
SOURCE_PINS_VERSION = (
    "queryable_listening_review_progress_cycle_recovery_auditor_source_pins_v1"
)
AUDITOR_SOURCE_PATH = Path(__file__).resolve()
SOURCE_PATHS = {
    **cycle_runner.SOURCE_PATHS,
    "recovery_auditor": AUDITOR_SOURCE_PATH,
}
RUNNER_SOURCE_LABELS = set(cycle_runner.SOURCE_PATHS)
LOCK_OWNER_KEYS = {
    "version",
    "runner_version",
    "started_at",
    "host",
    "pid",
    "history_root",
    "output_root",
}
RUNNER_SUMMARY_KEYS = {
    "generated_at",
    "status",
    "runner_version",
    "host",
    "worker_memory_bytes",
    "output_root",
    "history_root",
    "sequence",
    "previous_chain_validated",
    "prior_history_file_count",
    "progress_report",
    "continuity_from_previous",
    "chain_manifest",
    "chain_audit",
    "cycle_count",
    "chain_status",
    "review_progress_status",
    "completed_review_rows",
    "completed_assigned_audio_hours",
    "ready_for_full_export_registry",
    "inputs",
    "sources",
    "prior_history_immutable",
    "rollback_on_caught_failure",
    "completion_marker_written_last",
    "candidate_audio_hours",
    "counted_hours",
    "final_accepted_hours",
    "ready_for_counting",
    "production_host_policy",
    "counting_rule",
}


sha256_file = cycle_runner.sha256_file
require_sha256 = cycle_runner.require_sha256
verify_hash = cycle_runner.verify_hash
evidence = cycle_runner.evidence
parse_timestamp = cycle_runner.continuity_auditor.parse_timestamp


def read_source_pins(path: Path, expected_sha256: str) -> tuple[dict[str, str], str]:
    pins_hash = verify_hash(path, expected_sha256, "recovery auditor source pins")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or set(value) != {"version", "sources"}:
        raise ValueError("recovery auditor source pins keys mismatch")
    if value.get("version") != SOURCE_PINS_VERSION:
        raise ValueError("recovery auditor source pins version mismatch")
    sources = value.get("sources")
    if not isinstance(sources, dict) or set(sources) != set(SOURCE_PATHS):
        raise ValueError("recovery auditor source pins source keys mismatch")
    result = {}
    for label, record in sources.items():
        if not isinstance(record, dict) or set(record) != {"sha256"}:
            raise ValueError(f"recovery source pin {label} must contain only sha256")
        result[label] = require_sha256(
            record.get("sha256"), f"recovery source pin {label}"
        )
    return result, pins_hash


def verify_sources(pins: dict[str, str]) -> dict[str, str]:
    return {
        label: verify_hash(path, pins[label], f"{label} source")
        for label, path in SOURCE_PATHS.items()
    }


def read_runner_source_pins(
    path: Path,
    expected_sha256: str,
    source_hashes: dict[str, str],
) -> str:
    pins_hash = verify_hash(path, expected_sha256, "cycle runner source pins")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or set(value) != {"version", "sources"}:
        raise ValueError("cycle runner source pins keys mismatch")
    if value.get("version") != cycle_runner.SOURCE_PINS_VERSION:
        raise ValueError("cycle runner source pins version mismatch")
    sources = value.get("sources")
    if not isinstance(sources, dict) or set(sources) != RUNNER_SOURCE_LABELS:
        raise ValueError("cycle runner source pins source keys mismatch")
    for label, record in sources.items():
        if record != {"sha256": source_hashes[label]}:
            raise ValueError(f"cycle runner source pin mismatch: {label}")
    return pins_hash


def require_root(path_value: Path, label: str) -> Path:
    path = path_value.resolve()
    if not path_value.is_dir() or path_value.is_symlink():
        raise ValueError(f"{label} is not a non-symlink directory")
    return path


def require_output_location(
    output_path_value: Path,
    history_root: Path,
    cycle_output_root: Path,
    lock_path: Path,
) -> Path:
    output_path = output_path_value.resolve()
    for protected, label in (
        (history_root, "history root"),
        (cycle_output_root, "cycle output root"),
        (lock_path, "cycle lock"),
    ):
        if output_path == protected or output_path.is_relative_to(protected):
            raise ValueError(f"recovery audit output must be outside the {label}")
    if os.path.lexists(output_path):
        raise ValueError(f"recovery audit output already exists: {output_path}")
    return output_path


def probe_owner_process(pid: int, owner_host: str, current_host: str) -> str:
    if owner_host != current_host:
        return "different_host_unverifiable"
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return "not_running"
    except PermissionError:
        return "permission_denied_unverifiable"
    return "running"


def inventory_directory(root: Path) -> list[dict[str, Any]]:
    if not root.is_dir() or root.is_symlink():
        return []
    records = []
    for path in sorted(root.rglob("*"), key=lambda value: str(value.relative_to(root))):
        record = {
            "relative_path": str(path.relative_to(root)),
            "regular_file": path.is_file() and not path.is_symlink(),
            "directory": path.is_dir() and not path.is_symlink(),
            "symlink": path.is_symlink(),
        }
        if record["regular_file"]:
            record["sha256"] = sha256_file(path)
        records.append(record)
    return records


def inspect_lock(
    lock_path: Path,
    history_root: Path,
    cycle_output_root: Path,
    now: datetime,
) -> dict[str, Any]:
    if not os.path.lexists(lock_path):
        return {
            "path": str(lock_path),
            "present": False,
            "metadata_status": "absent",
            "owner": None,
            "owner_process_state": "absent",
            "owner_age_seconds": None,
            "entry_names": [],
            "inventory": [],
        }
    if not lock_path.is_dir() or lock_path.is_symlink():
        return {
            "path": str(lock_path),
            "present": True,
            "metadata_status": "invalid_lock_path",
            "owner": None,
            "owner_process_state": "unverifiable",
            "owner_age_seconds": None,
            "entry_names": [],
            "inventory": [],
        }
    entry_names = sorted(path.name for path in lock_path.iterdir())
    inventory = inventory_directory(lock_path)
    owner_path = lock_path / cycle_runner.LOCK_OWNER_FILENAME
    if entry_names != [cycle_runner.LOCK_OWNER_FILENAME]:
        status = "missing_owner_metadata" if not entry_names else "unexpected_lock_entries"
        return {
            "path": str(lock_path),
            "present": True,
            "metadata_status": status,
            "owner": None,
            "owner_process_state": "unverifiable",
            "owner_age_seconds": None,
            "entry_names": entry_names,
            "inventory": inventory,
        }
    if not owner_path.is_file() or owner_path.is_symlink():
        return {
            "path": str(lock_path),
            "present": True,
            "metadata_status": "invalid_owner_file",
            "owner": None,
            "owner_process_state": "unverifiable",
            "owner_age_seconds": None,
            "entry_names": entry_names,
            "inventory": inventory,
        }
    try:
        owner = json.loads(owner_path.read_text(encoding="utf-8"))
        if not isinstance(owner, dict) or set(owner) != LOCK_OWNER_KEYS:
            raise ValueError("owner keys mismatch")
        if (
            owner.get("version") != cycle_runner.LOCK_OWNER_VERSION
            or owner.get("runner_version") != cycle_runner.RUNNER_VERSION
            or owner.get("history_root") != str(history_root)
            or owner.get("output_root") != str(cycle_output_root)
            or not str(owner.get("host") or "").strip()
            or type(owner.get("pid")) is not int
            or owner["pid"] < 1
        ):
            raise ValueError("owner identity mismatch")
        started_at = parse_timestamp(owner.get("started_at"), "lock owner started_at")
        if started_at > now:
            raise ValueError("owner start time is in the future")
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        return {
            "path": str(lock_path),
            "present": True,
            "metadata_status": "invalid_owner_metadata",
            "metadata_error": str(exc),
            "owner": evidence(owner_path),
            "owner_process_state": "unverifiable",
            "owner_age_seconds": None,
            "entry_names": entry_names,
            "inventory": inventory,
        }
    process_state = probe_owner_process(
        owner["pid"], owner["host"], socket.gethostname()
    )
    return {
        "path": str(lock_path),
        "present": True,
        "metadata_status": "valid",
        "owner": {**owner, "sha256": sha256_file(owner_path)},
        "owner_process_state": process_state,
        "owner_age_seconds": round((now - started_at).total_seconds(), 6),
        "entry_names": entry_names,
        "inventory": inventory,
    }


def inspect_history(history_root: Path) -> dict[str, Any]:
    entries = sorted(history_root.iterdir(), key=lambda path: path.name)
    records = []
    progress_sequences = []
    continuity_links = []
    invalid_entries = []
    for path in entries:
        record = {"name": path.name, "regular_file": path.is_file() and not path.is_symlink()}
        if record["regular_file"]:
            record["sha256"] = sha256_file(path)
        records.append(record)
        if not record["regular_file"]:
            invalid_entries.append(path.name)
            continue
        progress_match = cycle_runner.manifest_builder.PROGRESS_PATTERN.fullmatch(path.name)
        continuity_match = cycle_runner.manifest_builder.CONTINUITY_PATTERN.fullmatch(
            path.name
        )
        if progress_match is not None:
            sequence = int(progress_match.group("sequence"))
            if sequence < 1:
                invalid_entries.append(path.name)
            else:
                progress_sequences.append(sequence)
        elif continuity_match is not None:
            before = int(continuity_match.group("before"))
            after = int(continuity_match.group("after"))
            if before < 1 or after != before + 1:
                invalid_entries.append(path.name)
            else:
                continuity_links.append((before, after))
        else:
            invalid_entries.append(path.name)

    progress_sequences.sort()
    continuity_links.sort()
    if not entries:
        structure_status = "empty"
        cycle_count = 0
    elif invalid_entries or not progress_sequences:
        structure_status = "invalid"
        cycle_count = len(progress_sequences)
    else:
        cycle_count = progress_sequences[-1]
        expected_progress = list(range(1, cycle_count + 1))
        expected_links = [(index - 1, index) for index in range(2, cycle_count + 1)]
        if progress_sequences == expected_progress and continuity_links == expected_links:
            structure_status = "complete"
        elif (
            cycle_count > 1
            and progress_sequences == expected_progress
            and continuity_links == expected_links[:-1]
        ):
            structure_status = "terminal_progress_without_continuity"
        else:
            structure_status = "invalid"
    return {
        "structure_status": structure_status,
        "cycle_count": cycle_count,
        "progress_sequences": progress_sequences,
        "continuity_links": [list(link) for link in continuity_links],
        "invalid_entries": sorted(set(invalid_entries)),
        "file_count": len(entries),
        "files": records,
    }


def read_evidence_record(
    value: Any,
    expected_path: Path,
    label: str,
) -> tuple[Path, str]:
    if not isinstance(value, dict) or set(value) != {"path", "sha256"}:
        raise ValueError(f"{label} evidence keys mismatch")
    path = Path(str(value.get("path") or ""))
    expected_path = expected_path.resolve()
    if not path.is_absolute() or path.resolve() != path or path != expected_path:
        raise ValueError(f"{label} evidence path mismatch")
    digest = verify_hash(path, value.get("sha256"), label)
    return path, digest


def inspect_cycle_output(
    cycle_output_root: Path,
    history_root: Path,
    history: dict[str, Any],
) -> dict[str, Any]:
    if not os.path.lexists(cycle_output_root):
        return {
            "path": str(cycle_output_root),
            "present": False,
            "marker_present": False,
            "validation_status": "absent",
            "entry_names": [],
            "inventory": [],
            "summary": None,
        }
    if not cycle_output_root.is_dir() or cycle_output_root.is_symlink():
        return {
            "path": str(cycle_output_root),
            "present": True,
            "marker_present": False,
            "validation_status": "invalid_output_root",
            "entry_names": [],
            "inventory": [],
            "summary": None,
        }
    entry_names = sorted(path.name for path in cycle_output_root.iterdir())
    inventory = inventory_directory(cycle_output_root)
    summary_path = cycle_output_root / cycle_runner.SUMMARY_FILENAME
    if not summary_path.is_file() or summary_path.is_symlink():
        return {
            "path": str(cycle_output_root),
            "present": True,
            "marker_present": False,
            "validation_status": "incomplete_missing_marker",
            "entry_names": entry_names,
            "inventory": inventory,
            "summary": None,
        }
    try:
        expected_entries = sorted(
            [
                cycle_runner.MANIFEST_DIRECTORY,
                cycle_runner.CHAIN_AUDIT_FILENAME,
                cycle_runner.SUMMARY_FILENAME,
            ]
        )
        if entry_names != expected_entries:
            raise ValueError("cycle output coverage mismatch")
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        if not isinstance(summary, dict) or set(summary) != RUNNER_SUMMARY_KEYS:
            raise ValueError("cycle summary keys mismatch")
        sequence = summary.get("sequence")
        if (
            summary.get("status") != "complete"
            or summary.get("runner_version") != cycle_runner.RUNNER_VERSION
            or summary.get("output_root") != str(cycle_output_root)
            or summary.get("history_root") != str(history_root)
            or type(sequence) is not int
            or sequence < 1
            or summary.get("cycle_count") != sequence
            or summary.get("chain_status") != "verified_gap_free_monotonic_history"
            or summary.get("prior_history_immutable") is not True
            or summary.get("rollback_on_caught_failure") is not True
            or summary.get("completion_marker_written_last") is not True
            or summary.get("ready_for_counting") is not False
            or summary.get("production_host_policy")
            != "remote_worker_only_not_orchestration_mac"
        ):
            raise ValueError("cycle summary identity mismatch")
        for field in ("candidate_audio_hours", "counted_hours", "final_accepted_hours"):
            if summary.get(field) != 0 or isinstance(summary.get(field), bool):
                raise ValueError(f"cycle summary {field} must be exactly zero")
        if history["structure_status"] != "complete" or history["cycle_count"] != sequence:
            raise ValueError("cycle summary history structure mismatch")
        progress_path = history_root / f"progress-{sequence:06d}.json"
        read_evidence_record(summary.get("progress_report"), progress_path, "progress report")
        continuity = summary.get("continuity_from_previous")
        if sequence == 1:
            if continuity is not None:
                raise ValueError("initial cycle summary has continuity")
        else:
            continuity_path = history_root / (
                f"continuity-{sequence - 1:06d}-{sequence:06d}.json"
            )
            read_evidence_record(continuity, continuity_path, "continuity report")
        manifest_path = (
            cycle_output_root
            / cycle_runner.MANIFEST_DIRECTORY
            / cycle_runner.manifest_builder.MANIFEST_FILENAME
        )
        _, manifest_hash = read_evidence_record(
            summary.get("chain_manifest"), manifest_path, "chain manifest"
        )
        chain_audit_path = cycle_output_root / cycle_runner.CHAIN_AUDIT_FILENAME
        read_evidence_record(summary.get("chain_audit"), chain_audit_path, "chain audit")
        chain_report = json.loads(chain_audit_path.read_text(encoding="utf-8"))
        if (
            not isinstance(chain_report, dict)
            or chain_report.get("status") != "passed"
            or chain_report.get("auditor_version")
            != cycle_runner.chain_auditor.AUDITOR_VERSION
            or chain_report.get("output") != str(chain_audit_path)
            or chain_report.get("history_root") != str(history_root)
            or chain_report.get("cycle_count") != sequence
            or chain_report.get("chain_status")
            != "verified_gap_free_monotonic_history"
            or chain_report.get("inputs", {}).get("chain_manifest")
            != {"path": str(manifest_path), "sha256": manifest_hash}
            or chain_report.get("latest_progress_report")
            != summary.get("progress_report")
        ):
            raise ValueError("chain audit identity mismatch")
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        return {
            "path": str(cycle_output_root),
            "present": True,
            "marker_present": True,
            "validation_status": "invalid_completion_marker",
            "validation_error": str(exc),
            "entry_names": entry_names,
            "inventory": inventory,
            "summary": evidence(summary_path),
        }
    return {
        "path": str(cycle_output_root),
        "present": True,
        "marker_present": True,
        "validation_status": "valid_complete_cycle",
        "entry_names": entry_names,
        "inventory": inventory,
        "summary": evidence(summary_path),
        "sequence": sequence,
        "review_progress_status": summary["review_progress_status"],
        "ready_for_full_export_registry": summary["ready_for_full_export_registry"],
    }


def classify_state(
    lock: dict[str, Any],
    history: dict[str, Any],
    cycle_output: dict[str, Any],
) -> tuple[str, bool, str]:
    process_state = lock["owner_process_state"]
    output_status = cycle_output["validation_status"]
    history_status = history["structure_status"]
    if output_status == "valid_complete_cycle":
        if not lock["present"]:
            return "clean_complete_cycle", False, "retain_verified_cycle_evidence"
        if process_state == "not_running":
            return (
                "stale_lock_after_complete_cycle",
                True,
                "capture_process_absence_then_follow_approved_lock_cleanup_procedure",
            )
        if process_state == "running":
            return "active_cycle_finalizing", False, "wait_for_runner_lock_release"
        return "unresolved_lock_after_complete_cycle", True, "inspect_lock_owner_on_recorded_host"
    if output_status == "invalid_completion_marker":
        return "invalid_cycle_completion_evidence", True, "quarantine_and_investigate_without_deletion"
    if lock["present"]:
        if process_state == "running":
            return "active_incomplete_cycle", False, "wait_for_runner_completion"
        if process_state == "not_running":
            return "stale_lock_incomplete_cycle", True, "capture_incident_evidence_before_controlled_recovery"
        return "unresolved_locked_cycle", True, "inspect_lock_owner_on_recorded_host"
    if cycle_output["present"]:
        return "orphan_incomplete_cycle_output", True, "quarantine_output_before_controlled_recovery"
    if history_status == "terminal_progress_without_continuity":
        return "orphan_terminal_progress_report", True, "quarantine_terminal_progress_before_controlled_recovery"
    if history_status == "invalid":
        return "invalid_progress_history", True, "quarantine_and_investigate_history_without_deletion"
    return "clean_no_cycle_in_progress", False, "start_next_cycle_with_locked_runner"


def build(
    history_root_value: Path,
    cycle_output_root_value: Path,
    runner_source_pins_path: Path,
    runner_source_pins_sha256: str,
    source_pins_path: Path,
    source_pins_sha256: str,
    output_path_value: Path,
) -> dict[str, Any]:
    worker_memory_bytes = require_heavy_worker(
        "production queryable listening review progress cycle recovery audit"
    )
    pins, source_pins_hash = read_source_pins(source_pins_path, source_pins_sha256)
    source_hashes = verify_sources(pins)
    runner_pins_hash = read_runner_source_pins(
        runner_source_pins_path, runner_source_pins_sha256, source_hashes
    )
    history_root = require_root(history_root_value, "progress history root")
    cycle_output_root = cycle_output_root_value.resolve()
    lock_path = history_root.parent / f".{history_root.name}.progress-cycle.lock"
    output_path = require_output_location(
        output_path_value, history_root, cycle_output_root, lock_path
    )

    now = datetime.now(timezone.utc)
    lock = inspect_lock(lock_path, history_root, cycle_output_root, now)
    history = inspect_history(history_root)
    cycle_output = inspect_cycle_output(cycle_output_root, history_root, history)
    lock_was_directory = lock_path.is_dir() and not lock_path.is_symlink()
    cycle_output_was_directory = (
        cycle_output_root.is_dir() and not cycle_output_root.is_symlink()
    )
    recovery_state, inspection_required, safe_next_action = classify_state(
        lock, history, cycle_output
    )

    assessed_records = [
        ("runner_source_pins", runner_source_pins_path.resolve(), runner_pins_hash),
        ("source_pins", source_pins_path.resolve(), source_pins_hash),
        *[
            (f"source_{label}", SOURCE_PATHS[label], source_hashes[label])
            for label in sorted(SOURCE_PATHS)
        ],
        *[
            (f"history_{record['name']}", history_root / record["name"], record["sha256"])
            for record in history["files"]
            if record["regular_file"]
        ],
        *[
            (
                f"lock_{record['relative_path']}",
                lock_path / record["relative_path"],
                record["sha256"],
            )
            for record in lock["inventory"]
            if record["regular_file"]
        ],
        *[
            (
                f"cycle_output_{record['relative_path']}",
                cycle_output_root / record["relative_path"],
                record["sha256"],
            )
            for record in cycle_output["inventory"]
            if record["regular_file"]
        ],
    ]
    if lock.get("owner") and isinstance(lock["owner"], dict) and lock["owner"].get("sha256"):
        assessed_records.append(
            (
                "lock_owner",
                lock_path / cycle_runner.LOCK_OWNER_FILENAME,
                lock["owner"]["sha256"],
            )
        )
    if cycle_output.get("summary"):
        assessed_records.append(
            (
                "cycle_summary",
                cycle_output_root / cycle_runner.SUMMARY_FILENAME,
                cycle_output["summary"]["sha256"],
            )
        )
    for label, path, digest in assessed_records:
        if not path.is_file() or path.is_symlink() or sha256_file(path) != digest:
            raise ValueError(f"{label} changed before recovery audit completion")
    if inspect_history(history_root) != history:
        raise ValueError("progress history changed before recovery audit completion")
    if os.path.lexists(lock_path) != lock["present"]:
        raise ValueError("cycle lock presence changed before recovery audit completion")
    if (lock_path.is_dir() and not lock_path.is_symlink()) != lock_was_directory:
        raise ValueError("cycle lock type changed before recovery audit completion")
    if lock_was_directory and inventory_directory(lock_path) != lock["inventory"]:
        raise ValueError("cycle lock changed before recovery audit completion")
    if (
        os.path.lexists(cycle_output_root) != cycle_output["present"]
    ):
        raise ValueError("cycle output presence changed before recovery audit completion")
    if (
        cycle_output_root.is_dir() and not cycle_output_root.is_symlink()
    ) != cycle_output_was_directory:
        raise ValueError("cycle output type changed before recovery audit completion")
    if (
        cycle_output_was_directory
        and inventory_directory(cycle_output_root) != cycle_output["inventory"]
    ):
        raise ValueError("cycle output changed before recovery audit completion")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    lock_output_path = output_path.parent / f".{output_path.name}.recovery-audit.lock"
    try:
        lock_output_path.mkdir()
    except FileExistsError as exc:
        raise ValueError(f"recovery audit lock already exists: {lock_output_path}") from exc
    staging_root: Path | None = None
    detached_candidate: Path | None = None
    try:
        staging_root = Path(
            tempfile.mkdtemp(prefix=f".{output_path.name}.staging-", dir=output_path.parent)
        )
        result = {
            "generated_at": now.isoformat(),
            "status": "passed",
            "auditor_version": AUDITOR_VERSION,
            "host": socket.gethostname(),
            "worker_memory_bytes": worker_memory_bytes,
            "output": str(output_path),
            "recovery_state": recovery_state,
            "requires_operator_inspection": inspection_required,
            "safe_next_action": safe_next_action,
            "history": history,
            "cycle_output": cycle_output,
            "cycle_lock": lock,
            "inputs": {
                "history_root": {"path": str(history_root)},
                "cycle_output_root": {"path": str(cycle_output_root)},
                "runner_source_pins": evidence(
                    runner_source_pins_path, runner_pins_hash
                ),
                "source_pins": evidence(source_pins_path, source_pins_hash),
            },
            "sources": {
                label: evidence(SOURCE_PATHS[label], source_hashes[label])
                for label in sorted(SOURCE_PATHS)
            },
            "assessed_file_count": len({str(path) for _, path, _ in assessed_records}),
            "assessed_roots_mutated": False,
            "automatic_recovery_permitted": False,
            "automatic_deletion_permitted": False,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
            "ready_for_counting": False,
            "production_host_policy": "remote_worker_only_not_orchestration_mac",
            "counting_rule": (
                "Recovery-state evidence counts zero corpus hours. This auditor "
                "does not repair, delete, promote, or authorize any cycle artifact."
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
        lock_output_path.rmdir()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--history-root", required=True, type=Path)
    parser.add_argument("--cycle-output-root", required=True, type=Path)
    parser.add_argument("--runner-source-pins", required=True, type=Path)
    parser.add_argument("--runner-source-pins-sha256", required=True)
    parser.add_argument("--source-pins", required=True, type=Path)
    parser.add_argument("--source-pins-sha256", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = build(
        args.history_root,
        args.cycle_output_root,
        args.runner_source_pins,
        args.runner_source_pins_sha256,
        args.source_pins,
        args.source_pins_sha256,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
