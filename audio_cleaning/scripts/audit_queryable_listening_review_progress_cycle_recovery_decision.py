#!/usr/bin/env python3
"""Audit a non-destructive decision bound to a progress-cycle recovery report."""

from __future__ import annotations

import argparse
import json
import os
import re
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

import audit_queryable_listening_review_progress_cycle_recovery as recovery_auditor  # noqa: E402
from host_safety import require_heavy_worker  # noqa: E402


AUDITOR_VERSION = (
    "queryable_listening_review_progress_cycle_recovery_decision_auditor_v1"
)
DECISION_VERSION = "queryable_listening_review_progress_cycle_recovery_decision_v1"
SOURCE_PINS_VERSION = (
    "queryable_listening_review_progress_cycle_recovery_decision_auditor_source_pins_v1"
)
AUDITOR_SOURCE_PATH = Path(__file__).resolve()
SOURCE_PATHS = {
    **recovery_auditor.SOURCE_PATHS,
    "recovery_decision_auditor": AUDITOR_SOURCE_PATH,
}
RECOVERY_SOURCE_LABELS = set(recovery_auditor.SOURCE_PATHS)
DECISION_ID_PATTERN = re.compile(r"^recovery-decision-[a-z0-9][a-z0-9._-]{0,95}$")
RECOVERY_REPORT_KEYS = {
    "generated_at",
    "status",
    "auditor_version",
    "host",
    "worker_memory_bytes",
    "output",
    "recovery_state",
    "requires_operator_inspection",
    "safe_next_action",
    "history",
    "cycle_output",
    "cycle_lock",
    "inputs",
    "sources",
    "assessed_file_count",
    "assessed_roots_mutated",
    "automatic_recovery_permitted",
    "automatic_deletion_permitted",
    "candidate_audio_hours",
    "counted_hours",
    "final_accepted_hours",
    "ready_for_counting",
    "production_host_policy",
    "counting_rule",
}
RECOVERY_INPUT_KEYS = {
    "history_root",
    "cycle_output_root",
    "runner_source_pins",
    "source_pins",
}
DECISION_KEYS = {
    "version",
    "decision_id",
    "created_at",
    "recovery_audit",
    "recovery_state",
    "decision_class",
    "decision_status",
    "owner_role",
    "review",
    "scope",
    "required_preconditions",
    "prohibited_actions",
    "mutation_authorized",
    "automatic_recovery_authorized",
    "automatic_deletion_authorized",
    "counted_hours",
    "final_accepted_hours",
}
SCOPE_KEYS = {"history_root", "cycle_output_root", "cycle_lock"}
REVIEW_KEYS = {"reviewed_at", "reviewer_role", "review_reference"}
STATE_DECISION_CLASSES = {
    "clean_complete_cycle": "retain_verified_cycle_evidence",
    "clean_no_cycle_in_progress": "no_recovery_required",
    "active_cycle_finalizing": "wait_for_active_runner",
    "active_incomplete_cycle": "wait_for_active_runner",
    "stale_lock_after_complete_cycle": "request_manual_recovery_plan",
    "stale_lock_incomplete_cycle": "request_manual_recovery_plan",
    "orphan_incomplete_cycle_output": "request_manual_recovery_plan",
    "orphan_terminal_progress_report": "request_manual_recovery_plan",
    "unresolved_lock_after_complete_cycle": "preserve_and_escalate",
    "unresolved_locked_cycle": "preserve_and_escalate",
    "invalid_cycle_completion_evidence": "preserve_and_escalate",
    "invalid_progress_history": "preserve_and_escalate",
}
REQUIRED_PRECONDITIONS = {
    "retain_verified_cycle_evidence": [],
    "no_recovery_required": [],
    "wait_for_active_runner": [
        "fresh_recovery_audit_before_any_state_change",
    ],
    "request_manual_recovery_plan": [
        "explicit_execution_authorization_in_separate_record",
        "fresh_recovery_audit_immediately_before_action",
        "incident_evidence_preserved",
    ],
    "preserve_and_escalate": [
        "incident_evidence_preserved",
        "owner_review_required",
    ],
}
PROHIBITED_ACTIONS = [
    "automatic_deletion",
    "automatic_recovery",
    "unlogged_mutation",
]


sha256_file = recovery_auditor.sha256_file
require_sha256 = recovery_auditor.require_sha256
verify_hash = recovery_auditor.verify_hash
evidence = recovery_auditor.evidence
parse_timestamp = recovery_auditor.parse_timestamp


def read_source_pins(path: Path, expected_sha256: str) -> tuple[dict[str, str], str]:
    pins_hash = verify_hash(path, expected_sha256, "decision auditor source pins")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or set(value) != {"version", "sources"}:
        raise ValueError("decision auditor source pins keys mismatch")
    if value.get("version") != SOURCE_PINS_VERSION:
        raise ValueError("decision auditor source pins version mismatch")
    sources = value.get("sources")
    if not isinstance(sources, dict) or set(sources) != set(SOURCE_PATHS):
        raise ValueError("decision auditor source pins source keys mismatch")
    result = {}
    for label, record in sources.items():
        if not isinstance(record, dict) or set(record) != {"sha256"}:
            raise ValueError(f"decision source pin {label} must contain only sha256")
        result[label] = require_sha256(
            record.get("sha256"), f"decision source pin {label}"
        )
    return result, pins_hash


def verify_sources(pins: dict[str, str]) -> dict[str, str]:
    return {
        label: verify_hash(path, pins[label], f"{label} source")
        for label, path in SOURCE_PATHS.items()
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
    if not path.is_absolute() or path.resolve() != path:
        raise ValueError(f"{label} evidence path must be canonical and absolute")
    if expected_path is not None and path != expected_path.resolve():
        raise ValueError(f"{label} evidence path mismatch")
    digest = verify_hash(path, value.get("sha256"), label)
    if expected_sha256 is not None and digest != expected_sha256:
        raise ValueError(f"{label} evidence hash mismatch")
    return path, digest


def require_root_record(value: Any, label: str) -> Path:
    if not isinstance(value, dict) or set(value) != {"path"}:
        raise ValueError(f"{label} root evidence keys mismatch")
    path = Path(str(value.get("path") or ""))
    if not path.is_absolute() or path.resolve() != path:
        raise ValueError(f"{label} root path must be canonical and absolute")
    return path


def verify_assessed_state(report: dict[str, Any]) -> list[tuple[str, Path, str]]:
    inputs = report["inputs"]
    history_root = require_root_record(inputs["history_root"], "history")
    cycle_output_root = require_root_record(inputs["cycle_output_root"], "cycle output")
    lock_path = Path(str(report["cycle_lock"].get("path") or ""))
    if not lock_path.is_absolute() or lock_path.resolve() != lock_path:
        raise ValueError("cycle lock path must be canonical and absolute")
    expected_lock_path = (
        history_root.parent / f".{history_root.name}.progress-cycle.lock"
    )
    if lock_path != expected_lock_path:
        raise ValueError("cycle lock path does not match the history root")
    if not history_root.is_dir() or history_root.is_symlink():
        raise ValueError("recovery-assessed history is not a non-symlink directory")

    generated_at = parse_timestamp(
        report["generated_at"], "recovery report generated_at"
    )
    current_history = recovery_auditor.inspect_history(history_root)
    current_lock = recovery_auditor.inspect_lock(
        lock_path, history_root, cycle_output_root, generated_at
    )
    current_cycle_output = recovery_auditor.inspect_cycle_output(
        cycle_output_root, history_root, current_history
    )
    if current_history != report["history"]:
        raise ValueError("recovery-assessed history changed after audit")
    if current_lock != report["cycle_lock"]:
        raise ValueError("recovery-assessed lock changed after audit")
    if current_cycle_output != report["cycle_output"]:
        raise ValueError("recovery-assessed cycle output changed after audit")
    current_state = recovery_auditor.classify_state(
        current_lock, current_history, current_cycle_output
    )
    reported_state = (
        report["recovery_state"],
        report["requires_operator_inspection"],
        report["safe_next_action"],
    )
    if current_state != reported_state:
        raise ValueError("recovery report classification mismatch")

    records = [
        (
            f"history_{record['name']}",
            history_root / record["name"],
            record["sha256"],
        )
        for record in report["history"].get("files", [])
        if record.get("regular_file") is True
    ]
    records.extend(
        (
            f"lock_{record['relative_path']}",
            lock_path / record["relative_path"],
            record["sha256"],
        )
        for record in report["cycle_lock"].get("inventory", [])
        if record.get("regular_file") is True
    )
    records.extend(
        (
            f"cycle_output_{record['relative_path']}",
            cycle_output_root / record["relative_path"],
            record["sha256"],
        )
        for record in report["cycle_output"].get("inventory", [])
        if record.get("regular_file") is True
    )
    return records


def read_recovery_report(
    path: Path,
    expected_sha256: str,
    source_hashes: dict[str, str],
) -> tuple[dict[str, Any], str, list[tuple[str, Path, str]]]:
    report_hash = verify_hash(path, expected_sha256, "recovery audit")
    report = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(report, dict) or set(report) != RECOVERY_REPORT_KEYS:
        raise ValueError("recovery report keys mismatch")
    if (
        report.get("status") != "passed"
        or report.get("auditor_version") != recovery_auditor.AUDITOR_VERSION
        or report.get("output") != str(path.resolve())
        or report.get("recovery_state") not in STATE_DECISION_CLASSES
        or not str(report.get("host") or "").strip()
        or type(report.get("worker_memory_bytes")) is not int
        or report["worker_memory_bytes"] <= 0
        or report.get("assessed_roots_mutated") is not False
        or report.get("automatic_recovery_permitted") is not False
        or report.get("automatic_deletion_permitted") is not False
        or report.get("ready_for_counting") is not False
        or report.get("production_host_policy")
        != "remote_worker_only_not_orchestration_mac"
        or not str(report.get("safe_next_action") or "").strip()
        or not str(report.get("counting_rule") or "").strip()
    ):
        raise ValueError("recovery report identity mismatch")
    parse_timestamp(report.get("generated_at"), "recovery report generated_at")
    for field in ("candidate_audio_hours", "counted_hours", "final_accepted_hours"):
        if report.get(field) != 0 or isinstance(report.get(field), bool):
            raise ValueError(f"recovery report {field} must be exactly zero")
    if type(report.get("assessed_file_count")) is not int or report["assessed_file_count"] < 1:
        raise ValueError("recovery report assessed file count mismatch")

    inputs = report.get("inputs")
    if not isinstance(inputs, dict) or set(inputs) != RECOVERY_INPUT_KEYS:
        raise ValueError("recovery report input keys mismatch")
    records = []
    runner_pins_path, runner_pins_hash = read_evidence_record(
        inputs["runner_source_pins"], "recovery runner_source_pins"
    )
    recovery_pins_path, recovery_pins_hash = read_evidence_record(
        inputs["source_pins"], "recovery source_pins"
    )
    recovery_pins, verified_recovery_pins_hash = recovery_auditor.read_source_pins(
        recovery_pins_path, recovery_pins_hash
    )
    if verified_recovery_pins_hash != recovery_pins_hash or recovery_pins != {
        label: source_hashes[label] for label in RECOVERY_SOURCE_LABELS
    }:
        raise ValueError("recovery auditor source pins do not match decision pins")
    verified_runner_pins_hash = recovery_auditor.read_runner_source_pins(
        runner_pins_path, runner_pins_hash, source_hashes
    )
    if verified_runner_pins_hash != runner_pins_hash:
        raise ValueError("recovery runner source pins hash mismatch")
    records.extend(
        [
            ("recovery_input_runner_source_pins", runner_pins_path, runner_pins_hash),
            ("recovery_input_source_pins", recovery_pins_path, recovery_pins_hash),
        ]
    )
    require_root_record(inputs["history_root"], "history")
    require_root_record(inputs["cycle_output_root"], "cycle output")

    sources = report.get("sources")
    if not isinstance(sources, dict) or set(sources) != RECOVERY_SOURCE_LABELS:
        raise ValueError("recovery report source keys mismatch")
    for label in sorted(RECOVERY_SOURCE_LABELS):
        source_path, source_hash = read_evidence_record(
            sources[label],
            f"recovery source {label}",
            recovery_auditor.SOURCE_PATHS[label],
            source_hashes[label],
        )
        records.append((f"recovery_source_{label}", source_path, source_hash))
    records.extend(verify_assessed_state(report))
    if report["assessed_file_count"] != len({str(path) for _, path, _ in records}):
        raise ValueError("recovery report assessed file count mismatch")
    return report, report_hash, records


def read_decision(
    path: Path,
    recovery_report: dict[str, Any],
    recovery_path: Path,
    recovery_hash: str,
) -> tuple[dict[str, Any], str]:
    if not path.is_file() or path.is_symlink():
        raise ValueError("recovery decision is not a regular non-symlink file")
    decision_hash = sha256_file(path)
    decision = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(decision, dict) or set(decision) != DECISION_KEYS:
        raise ValueError("recovery decision keys mismatch")
    if decision.get("version") != DECISION_VERSION:
        raise ValueError("recovery decision version mismatch")
    decision_id = str(decision.get("decision_id") or "")
    if DECISION_ID_PATTERN.fullmatch(decision_id) is None:
        raise ValueError("recovery decision ID mismatch")
    created_at = parse_timestamp(decision.get("created_at"), "decision created_at")
    recovery_generated_at = parse_timestamp(
        recovery_report["generated_at"], "recovery generated_at"
    )
    if created_at < recovery_generated_at:
        raise ValueError("recovery decision predates recovery audit")
    read_evidence_record(
        decision.get("recovery_audit"),
        "decision recovery audit",
        recovery_path,
        recovery_hash,
    )
    recovery_state = recovery_report["recovery_state"]
    decision_class = STATE_DECISION_CLASSES[recovery_state]
    if (
        decision.get("recovery_state") != recovery_state
        or decision.get("decision_class") != decision_class
    ):
        raise ValueError("recovery decision state or class mismatch")
    if decision.get("owner_role") != "review_operations_owner":
        raise ValueError("recovery decision owner role mismatch")
    if decision.get("required_preconditions") != REQUIRED_PRECONDITIONS[decision_class]:
        raise ValueError("recovery decision preconditions mismatch")
    if decision.get("prohibited_actions") != PROHIBITED_ACTIONS:
        raise ValueError("recovery decision prohibited actions mismatch")
    for field in (
        "mutation_authorized",
        "automatic_recovery_authorized",
        "automatic_deletion_authorized",
    ):
        if decision.get(field) is not False:
            raise ValueError(f"recovery decision {field} must be false")
    for field in ("counted_hours", "final_accepted_hours"):
        if decision.get(field) != 0 or isinstance(decision.get(field), bool):
            raise ValueError(f"recovery decision {field} must be exactly zero")

    scope = decision.get("scope")
    inputs = recovery_report["inputs"]
    expected_scope = {
        "history_root": inputs["history_root"]["path"],
        "cycle_output_root": inputs["cycle_output_root"]["path"],
        "cycle_lock": recovery_report["cycle_lock"]["path"],
    }
    if not isinstance(scope, dict) or set(scope) != SCOPE_KEYS or scope != expected_scope:
        raise ValueError("recovery decision scope mismatch")

    status = decision.get("decision_status")
    review = decision.get("review")
    if status == "draft_not_approved":
        if review is not None:
            raise ValueError("draft recovery decision cannot contain review")
    elif status == "reviewed_no_mutation_authorized":
        if not isinstance(review, dict) or set(review) != REVIEW_KEYS:
            raise ValueError("reviewed recovery decision review keys mismatch")
        reviewed_at = parse_timestamp(review.get("reviewed_at"), "decision reviewed_at")
        if reviewed_at < created_at:
            raise ValueError("recovery decision review predates decision")
        if (
            review.get("reviewer_role") != "review_operations_owner"
            or not str(review.get("review_reference") or "").strip()
        ):
            raise ValueError("recovery decision review identity mismatch")
    else:
        raise ValueError("recovery decision status mismatch")
    return decision, decision_hash


def require_output_location(
    output_path_value: Path,
    decision_path: Path,
    recovery_path: Path,
    recovery_report: dict[str, Any],
) -> Path:
    output_path = output_path_value.resolve()
    protected = [
        decision_path.resolve(),
        recovery_path.resolve(),
        Path(recovery_report["inputs"]["history_root"]["path"]),
        Path(recovery_report["inputs"]["cycle_output_root"]["path"]),
        Path(recovery_report["cycle_lock"]["path"]),
    ]
    for path in protected:
        if output_path == path or output_path.is_relative_to(path):
            raise ValueError("decision audit output is inside a protected input path")
    if os.path.lexists(output_path):
        raise ValueError(f"decision audit output already exists: {output_path}")
    return output_path


def verify_closing_state(
    closing_records: list[tuple[str, Path, str]],
    recovery_report: dict[str, Any],
) -> None:
    for label, path, digest in closing_records:
        if not path.is_file() or path.is_symlink() or sha256_file(path) != digest:
            raise ValueError(f"{label} changed before decision audit completion")
    verify_assessed_state(recovery_report)


def build(
    decision_path: Path,
    recovery_path: Path,
    recovery_sha256: str,
    source_pins_path: Path,
    source_pins_sha256: str,
    output_path_value: Path,
) -> dict[str, Any]:
    worker_memory_bytes = require_heavy_worker(
        "production queryable listening review progress cycle recovery decision audit"
    )
    pins, source_pins_hash = read_source_pins(source_pins_path, source_pins_sha256)
    source_hashes = verify_sources(pins)
    recovery_report, recovery_hash, recovery_records = read_recovery_report(
        recovery_path, recovery_sha256, source_hashes
    )
    decision, decision_hash = read_decision(
        decision_path, recovery_report, recovery_path, recovery_hash
    )
    output_path = require_output_location(
        output_path_value, decision_path, recovery_path, recovery_report
    )

    closing_records = [
        ("decision", decision_path.resolve(), decision_hash),
        ("recovery_audit", recovery_path.resolve(), recovery_hash),
        ("source_pins", source_pins_path.resolve(), source_pins_hash),
        *[
            (f"source_{label}", SOURCE_PATHS[label], source_hashes[label])
            for label in sorted(SOURCE_PATHS)
        ],
        *recovery_records,
    ]
    verify_closing_state(closing_records, recovery_report)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = output_path.parent / f".{output_path.name}.recovery-decision-audit.lock"
    try:
        lock_path.mkdir()
    except FileExistsError as exc:
        raise ValueError(f"decision audit lock already exists: {lock_path}") from exc
    staging_root: Path | None = None
    detached_candidate: Path | None = None
    try:
        staging_root = Path(
            tempfile.mkdtemp(prefix=f".{output_path.name}.staging-", dir=output_path.parent)
        )
        result = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "status": "passed",
            "auditor_version": AUDITOR_VERSION,
            "host": socket.gethostname(),
            "worker_memory_bytes": worker_memory_bytes,
            "output": str(output_path),
            "decision_id": decision["decision_id"],
            "decision_status": decision["decision_status"],
            "recovery_state": recovery_report["recovery_state"],
            "decision_class": decision["decision_class"],
            "requires_operator_inspection": recovery_report[
                "requires_operator_inspection"
            ],
            "required_preconditions": decision["required_preconditions"],
            "prohibited_actions": decision["prohibited_actions"],
            "inputs": {
                "decision": evidence(decision_path, decision_hash),
                "recovery_audit": evidence(recovery_path, recovery_hash),
                "source_pins": evidence(source_pins_path, source_pins_hash),
            },
            "sources": {
                label: evidence(SOURCE_PATHS[label], source_hashes[label])
                for label in sorted(SOURCE_PATHS)
            },
            "evidence_file_count": len({str(path) for _, path, _ in closing_records}),
            "assessed_roots_mutated": False,
            "mutation_authorized": False,
            "automatic_recovery_authorized": False,
            "automatic_deletion_authorized": False,
            "ready_for_manual_mutation": False,
            "requires_separate_execution_authorization": (
                decision["decision_class"] == "request_manual_recovery_plan"
            ),
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
            "ready_for_counting": False,
            "production_host_policy": "remote_worker_only_not_orchestration_mac",
            "counting_rule": (
                "A recovery decision records triage only. It authorizes no "
                "mutation, performs no recovery, and counts zero corpus hours."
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
        verify_closing_state(closing_records, recovery_report)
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
    parser.add_argument("--decision", required=True, type=Path)
    parser.add_argument("--recovery-audit", required=True, type=Path)
    parser.add_argument("--recovery-audit-sha256", required=True)
    parser.add_argument("--source-pins", required=True, type=Path)
    parser.add_argument("--source-pins-sha256", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = build(
        args.decision,
        args.recovery_audit,
        args.recovery_audit_sha256,
        args.source_pins,
        args.source_pins_sha256,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
