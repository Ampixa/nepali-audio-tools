#!/usr/bin/env python3
"""Classify which strict auditor should inspect a new OMAC liveness snapshot."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


CLASSIFICATION_VERSION = "remote_job_liveness_transition_classification_v1"
SNAPSHOT_VERSION = "remote_job_liveness_snapshot_v1"
ZERO_HOUR_FIELDS = ("candidate_audio_hours", "counted_hours", "final_accepted_hours")
SCOPE_FIELDS = ("source_host", "source_root", "destination")
EXPECTED_DEPENDENT_IDS = {
    "omac_post_transfer_audits_20260715",
    "omac_queryable_reproduction_audit_20260715",
    "omac_indicvoices_ast_pilot_20260715",
    "omac_indicvoices_fingerprint_audit_20260715",
}
AUDITORS = {
    "same_worker_attempt_progress": "audit_remote_job_liveness_progress.py",
    "same_worker_same_attempt_continuity": "audit_remote_job_liveness_continuity.py",
    "same_worker_point_liveness": "audit_remote_job_liveness.py",
    "same_phase_retry_rollover": "audit_remote_job_liveness_rollover.py",
    "phase_transition": "audit_remote_job_liveness_phase_transition.py",
    "terminal_transfer_completion": "audit_remote_job_liveness_completion.py",
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_json_object(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path}: expected a JSON object")
    return value


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            json.dump(value, output, ensure_ascii=False, indent=2, sort_keys=True)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def parse_timestamp(value: Any, label: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError) as error:
        raise ValueError(f"{label} timestamp is invalid") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{label} timestamp is not timezone-aware")
    return parsed


def require_zero_hours(
    value: dict[str, Any], label: str, *, require_present: bool = True
) -> None:
    for field in ZERO_HOUR_FIELDS:
        if field not in value:
            if require_present:
                raise ValueError(f"{label} is missing {field}")
            continue
        if float(value[field]) != 0.0:
            raise ValueError(f"{label} {field} must remain zero")


def records_by_path(snapshot: dict[str, Any], label: str) -> dict[str, dict[str, Any]]:
    records = snapshot.get("transfer_records")
    if not isinstance(records, list) or not records:
        raise ValueError(f"{label} transfer records are missing")
    result: dict[str, dict[str, Any]] = {}
    job_ids: set[str] = set()
    for record in records:
        if not isinstance(record, dict):
            raise ValueError(f"{label} transfer record is not an object")
        path = str(record.get("path") or "")
        if not path or path in result:
            raise ValueError(f"{label} transfer record path is missing or duplicated")
        result[path] = record
        job_id = str((record.get("job") or {}).get("job_id") or "")
        if job_id:
            if job_id in job_ids:
                raise ValueError(f"{label} transfer job ID is duplicated")
            job_ids.add(job_id)
    return result


def validate_snapshot(
    snapshot: dict[str, Any],
    label: str,
    expected_dependent_ids: set[str] | None = None,
) -> tuple[dict[str, dict[str, Any]], set[str]]:
    if snapshot.get("snapshot_version") != SNAPSHOT_VERSION:
        raise ValueError(f"{label} snapshot version mismatch")
    if snapshot.get("status") != "captured_read_only_job_liveness":
        raise ValueError(f"{label} snapshot status mismatch")
    if "omac" not in str(snapshot.get("host") or "").casefold():
        raise ValueError(f"{label} snapshot host is not OMAC")
    require_zero_hours(snapshot, f"{label} snapshot")

    dependents = snapshot.get("dependent_records")
    if not isinstance(dependents, list):
        raise ValueError(f"{label} dependent records are missing")
    dependent_ids = [str((record.get("job") or {}).get("job_id") or "") for record in dependents]
    dependent_id_set = set(dependent_ids)
    if (
        not dependent_ids
        or any(not job_id for job_id in dependent_ids)
        or len(dependent_ids) != len(dependent_id_set)
    ):
        raise ValueError(f"{label} dependent job set mismatch")
    if expected_dependent_ids is not None and dependent_id_set != expected_dependent_ids:
        raise ValueError(f"{label} dependent job set mismatch")
    for record in dependents:
        require_zero_hours(
            record.get("job") or {}, f"{label} dependent job", require_present=False
        )
    return records_by_path(snapshot, label), dependent_id_set


def current_record(
    records: dict[str, dict[str, Any]], path: str, label: str
) -> dict[str, Any]:
    record = records.get(path)
    if record is None:
        raise ValueError(f"{label} current transfer record is missing")
    return record


def live_worker_paths(snapshot: dict[str, Any]) -> list[str]:
    return sorted(
        str(record.get("path") or "")
        for record in snapshot.get("transfer_records") or []
        if record.get("pid_live") is True
        and record.get("process_role") == "transfer_worker"
    )


def direct_rsync_children(snapshot: dict[str, Any], worker_pid: int) -> list[dict[str, Any]]:
    return [
        process
        for process in snapshot.get("relevant_processes") or []
        if process.get("role") == "rsync_descendant"
        and int(process.get("ppid") or 0) == worker_pid
        and not str(process.get("state") or "").startswith("Z")
    ]


def require_worker(record: dict[str, Any], label: str, controller_pid: int) -> dict[str, Any]:
    job = record.get("job") or {}
    if job.get("kind") != "rsync_transfer" or job.get("status") != "running":
        raise ValueError(f"{label} transfer is not a running rsync job")
    if record.get("pid_live") is not True or record.get("process_role") != "transfer_worker":
        raise ValueError(f"{label} transfer worker is not live")
    process = record.get("process") or {}
    if int(process.get("ppid") or 0) != controller_pid:
        raise ValueError(f"{label} transfer worker is not a controller child")
    return job


def require_same_identity(before_job: dict[str, Any], after_job: dict[str, Any]) -> None:
    for field in ("job_id", "pid", "max_attempts", *SCOPE_FIELDS, "transfer_manifest_sha256"):
        if not before_job.get(field) or before_job.get(field) != after_job.get(field):
            raise ValueError(f"same-worker identity changed: {field}")


def classify(
    before_snapshot_path: Path,
    after_snapshot_path: Path,
    expected_controller_id: str,
    output: Path,
) -> dict[str, Any]:
    before = load_json_object(before_snapshot_path)
    after = load_json_object(after_snapshot_path)
    before_records, dependent_ids = validate_snapshot(before, "before")
    after_records, _ = validate_snapshot(after, "after", dependent_ids)
    if before.get("host") != after.get("host"):
        raise ValueError("snapshot host changed")

    before_time = parse_timestamp(before.get("captured_at"), "before captured_at")
    after_time = parse_timestamp(after.get("captured_at"), "after captured_at")
    observation_gap_sec = (after_time - before_time).total_seconds()
    if observation_gap_sec <= 0:
        raise ValueError("snapshots are not chronological")

    before_controller = before.get("controller") or {}
    after_controller = after.get("controller") or {}
    before_controller_job = before_controller.get("job") or {}
    after_controller_job = after_controller.get("job") or {}
    for label, job in (("before", before_controller_job), ("after", after_controller_job)):
        if job.get("controller_id") != expected_controller_id:
            raise ValueError(f"{label} controller ID mismatch")
        if job.get("kind") != "sequential_transfer_controller":
            raise ValueError(f"{label} controller kind mismatch")
    controller_pid = int(before_controller_job.get("pid") or 0)
    if controller_pid <= 0 or int(after_controller_job.get("pid") or 0) != controller_pid:
        raise ValueError("controller PID changed")
    if before_controller.get("pid_live") is not True or before_controller.get(
        "process_role"
    ) != "transfer_controller":
        raise ValueError("before controller is not live")

    before_path = str(before_controller_job.get("current_job") or "")
    if not before_path:
        raise ValueError("before controller has no current transfer")
    before_current = current_record(before_records, before_path, "before")
    before_job = require_worker(before_current, "before", controller_pid)
    if live_worker_paths(before) != [before_path]:
        raise ValueError("before snapshot has ambiguous live transfer workers")

    after_path = str(after_controller_job.get("current_job") or "")
    after_status = after_controller_job.get("status")
    after_phase = after_controller_job.get("phase")
    before_phase = before_controller_job.get("phase")
    details: dict[str, Any]

    if after_status == "complete" and after_phase == "complete" and not after_path:
        if after_controller.get("pid_live") is not False:
            raise ValueError("terminal controller process is still live")
        finished = current_record(after_records, before_path, "after terminal")
        finished_job = finished.get("job") or {}
        require_same_identity(before_job, finished_job)
        if (
            finished_job.get("status") != "complete"
            or finished.get("pid_live") is not False
            or int(
                finished_job["exit_code"]
                if finished_job.get("exit_code") is not None
                else -1
            )
            != 0
            or int(
                finished_job["verification_differences"]
                if finished_job.get("verification_differences") is not None
                else -1
            )
            != 0
        ):
            raise ValueError("terminal transfer lacks zero-difference completion shape")
        if live_worker_paths(after):
            raise ValueError("terminal snapshot still has a live transfer worker")
        if any(
            process.get("role") == "rsync_descendant"
            and not str(process.get("state") or "").startswith("Z")
            for process in after.get("relevant_processes") or []
        ):
            raise ValueError("terminal snapshot still has a live rsync descendant")
        transition_kind = "terminal_transfer_completion"
        details = {
            "before_phase": before_phase,
            "after_phase": after_phase,
            "previous_transfer_job_id": before_job.get("job_id"),
            "previous_attempts_completed": before_job.get("attempts_completed"),
            "terminal_attempts_completed": finished_job.get("attempts_completed"),
            "terminal_verification_differences": 0,
        }
    else:
        if after_controller.get("pid_live") is not True or after_controller.get(
            "process_role"
        ) != "transfer_controller":
            raise ValueError("after controller is not live")
        if after_status not in {"running", "launching", "waiting"} or not after_path:
            raise ValueError("after controller state is not classifiable")
        after_current = current_record(after_records, after_path, "after")
        after_job = require_worker(after_current, "after", controller_pid)
        if live_worker_paths(after) != [after_path]:
            raise ValueError("after snapshot has ambiguous live transfer workers")

        before_attempts = int(before_job.get("attempts_completed") or 0)
        after_attempts = int(after_job.get("attempts_completed") or 0)
        if after_path == before_path:
            require_same_identity(before_job, after_job)
            if after_phase != before_phase:
                raise ValueError("controller phase changed without changing transfer")
            if after_attempts < before_attempts:
                raise ValueError("same-worker attempt count regressed")
            after_rsync = direct_rsync_children(after, int(after_job.get("pid") or 0))
            if len(after_rsync) > 1:
                raise ValueError("after snapshot has multiple direct rsync children")
            if after_attempts > before_attempts and after_rsync:
                transition_kind = "same_worker_attempt_progress"
            elif after_attempts == before_attempts:
                before_rsync = direct_rsync_children(before, int(before_job.get("pid") or 0))
                if len(before_rsync) > 1:
                    raise ValueError("before snapshot has multiple direct rsync children")
                if (
                    len(before_rsync) == 1
                    and len(after_rsync) == 1
                    and before_rsync[0].get("pid") == after_rsync[0].get("pid")
                    and before_rsync[0].get("command") == after_rsync[0].get("command")
                ):
                    transition_kind = "same_worker_same_attempt_continuity"
                else:
                    transition_kind = "same_worker_point_liveness"
            else:
                transition_kind = "same_worker_point_liveness"
            details = {
                "phase": after_phase,
                "transfer_job_id": after_job.get("job_id"),
                "transfer_pid": after_job.get("pid"),
                "attempts_completed_before": before_attempts,
                "attempts_completed_after": after_attempts,
                "active_direct_rsync_child_count_after": len(after_rsync),
            }
        else:
            previous_after = current_record(after_records, before_path, "after previous")
            previous_job = previous_after.get("job") or {}
            require_same_identity(before_job, previous_job)
            if previous_after.get("pid_live") is not False:
                raise ValueError("previous transfer remains live after replacement")
            if after_phase != before_phase:
                if (
                    previous_job.get("status") != "complete"
                    or int(
                        previous_job["exit_code"]
                        if previous_job.get("exit_code") is not None
                        else -1
                    )
                    != 0
                    or int(
                        previous_job["verification_differences"]
                        if previous_job.get("verification_differences") is not None
                        else -1
                    )
                    != 0
                ):
                    raise ValueError("phase transition predecessor is not complete")
                transition_kind = "phase_transition"
            else:
                previous_attempts = int(previous_job.get("attempts_completed") or 0)
                previous_max = int(previous_job.get("max_attempts") or 0)
                if (
                    previous_job.get("status") != "failed"
                    or previous_max <= 0
                    or previous_attempts != previous_max
                    or int(previous_job.get("exit_code") or 0) == 0
                ):
                    raise ValueError("same-phase predecessor is not an exhausted failure")
                for field in (*SCOPE_FIELDS, "transfer_manifest_sha256"):
                    if not previous_job.get(field) or previous_job.get(field) != after_job.get(field):
                        raise ValueError(f"rollover transfer scope changed: {field}")
                transition_kind = "same_phase_retry_rollover"
            details = {
                "before_phase": before_phase,
                "after_phase": after_phase,
                "previous_transfer_job_id": previous_job.get("job_id"),
                "previous_transfer_status": previous_job.get("status"),
                "previous_attempts_completed": previous_job.get("attempts_completed"),
                "replacement_transfer_job_id": after_job.get("job_id"),
                "replacement_attempts_completed": after_job.get("attempts_completed"),
            }

    result = {
        "classification_version": CLASSIFICATION_VERSION,
        "status": "classified_transition_candidate_strict_audit_required",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "before_snapshot": str(before_snapshot_path.resolve()),
        "before_snapshot_sha256": sha256_file(before_snapshot_path),
        "before_captured_at": before.get("captured_at"),
        "after_snapshot": str(after_snapshot_path.resolve()),
        "after_snapshot_sha256": sha256_file(after_snapshot_path),
        "after_captured_at": after.get("captured_at"),
        "snapshot_host": after.get("host"),
        "observation_gap_sec": observation_gap_sec,
        "controller_id": expected_controller_id,
        "controller_pid": controller_pid,
        "dependent_job_ids": sorted(dependent_ids),
        "transition_kind": transition_kind,
        "transition_details": details,
        "recommended_auditor": AUDITORS[transition_kind],
        "strict_audit_required": True,
        "checkpoint_promotion_authorized": False,
        "operator_intervention_required_now": False,
        "safe_next_action": f"run_{AUDITORS[transition_kind].removesuffix('.py')}_with_policy_ceiling_inputs",
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "This artifact selects a candidate strict auditor only. Classification does not "
            "verify liveness, continuity, progress, rollover, phase transition, terminal "
            "completion, corpus eligibility, or accepted hours."
        ),
    }
    write_json_atomic(output, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--before-snapshot", type=Path, required=True)
    parser.add_argument("--after-snapshot", type=Path, required=True)
    parser.add_argument("--expected-controller-id", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = classify(
        args.before_snapshot,
        args.after_snapshot,
        args.expected_controller_id,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
