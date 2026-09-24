#!/usr/bin/env python3
"""Audit a serialized OMAC transfer and downstream job chain from a snapshot."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDIT_VERSION = "remote_job_liveness_audit_v1"
EXPECTED_DEPENDENCIES = {
    "omac_post_transfer_audits_20260715": ("transfer", "post_transfer_audit", None),
    "omac_queryable_reproduction_audit_20260715": (
        "upstream",
        "queryable_reproduction_audit",
        "omac_post_transfer_audits_20260715.json",
    ),
    "omac_indicvoices_ast_pilot_20260715": (
        "upstream",
        "indicvoices_ast_pilot",
        "omac_queryable_reproduction_audit_20260715.json",
    ),
    "omac_indicvoices_fingerprint_audit_20260715": (
        "upstream",
        "indicvoices_fingerprint_audit",
        "omac_indicvoices_ast_pilot_20260715.json",
    ),
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path}: expected a JSON object")
    return value


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def record_name(record: dict[str, Any]) -> str:
    return Path(str(record.get("path") or "")).name


def activity_age(record: dict[str, Any]) -> float:
    ages = [record.get("file_age_sec")]
    log = record.get("log") or {}
    if log.get("exists"):
        ages.append(log.get("age_sec"))
    values = [float(value) for value in ages if value is not None]
    return min(values) if values else float("inf")


def require_zero_hours(value: dict[str, Any], label: str, issues: list[str]) -> None:
    for field in ("candidate_audio_hours", "counted_hours", "final_accepted_hours"):
        if field in value and float(value.get(field) or 0.0) != 0.0:
            issues.append(f"{label}_{field}_nonzero")


def audit(
    snapshot_path: Path,
    expected_controller_id: str,
    expected_stale_running_records: int,
    max_current_activity_age_sec: float,
    max_dependent_heartbeat_age_sec: float,
    output: Path,
) -> dict[str, Any]:
    if expected_stale_running_records < 0:
        raise ValueError("expected stale running record count cannot be negative")
    if min(max_current_activity_age_sec, max_dependent_heartbeat_age_sec) <= 0:
        raise ValueError("liveness age ceilings must be positive")

    snapshot = load_json(snapshot_path)
    issues = []
    if snapshot.get("snapshot_version") != "remote_job_liveness_snapshot_v1":
        issues.append("snapshot_version_mismatch")
    if snapshot.get("status") != "captured_read_only_job_liveness":
        issues.append("snapshot_status_mismatch")
    if "omac" not in str(snapshot.get("host") or "").casefold():
        issues.append("snapshot_host_is_not_omac")
    require_zero_hours(snapshot, "snapshot", issues)

    controller = snapshot.get("controller") or {}
    controller_job = controller.get("job") or {}
    if controller_job.get("controller_id") != expected_controller_id:
        issues.append("controller_id_mismatch")
    if controller_job.get("kind") != "sequential_transfer_controller":
        issues.append("controller_kind_mismatch")
    if controller_job.get("status") not in {"running", "launching", "waiting"}:
        issues.append("controller_status_not_live")
    if controller.get("pid_live") is not True or controller.get("process_role") != "transfer_controller":
        issues.append("controller_process_not_live")

    current_path = str(controller_job.get("current_job") or "")
    transfers = snapshot.get("transfer_records") or []
    current_matches = [record for record in transfers if str(record.get("path") or "") == current_path]
    if len(current_matches) != 1:
        issues.append("current_transfer_record_missing_or_duplicated")
        current = {}
    else:
        current = current_matches[0]
    current_job = current.get("job") or {}
    current_activity_age = activity_age(current) if current else float("inf")
    if current_job.get("status") != "running":
        issues.append("current_transfer_status_not_running")
    if current.get("pid_live") is not True or current.get("process_role") != "transfer_worker":
        issues.append("current_transfer_process_not_live")
    current_process = current.get("process") or {}
    if int(current_process.get("ppid") or 0) != int(controller_job.get("pid") or 0):
        issues.append("current_transfer_not_child_of_controller")
    if current_activity_age > max_current_activity_age_sec:
        issues.append("current_transfer_has_no_recent_activity")
    attempts_completed = int(current_job.get("attempts_completed") or 0)
    max_attempts = int(current_job.get("max_attempts") or 0)
    if max_attempts <= 0 or attempts_completed >= max_attempts:
        issues.append("current_transfer_retry_budget_exhausted")

    stale_running = []
    unexpected_live_superseded = []
    for record in transfers:
        if str(record.get("path") or "") == current_path:
            continue
        job = record.get("job") or {}
        if job.get("status") != "running":
            continue
        if record.get("pid_live") is True and record.get("process_role") == "transfer_worker":
            unexpected_live_superseded.append(record_name(record))
        else:
            stale_running.append(record_name(record))
    if unexpected_live_superseded:
        issues.append("superseded_transfer_process_still_live")
    if len(stale_running) != expected_stale_running_records:
        issues.append("stale_running_transfer_record_count_mismatch")

    dependents = snapshot.get("dependent_records") or []
    dependent_by_id = {
        str((record.get("job") or {}).get("job_id") or ""): record for record in dependents
    }
    if set(dependent_by_id) != set(EXPECTED_DEPENDENCIES):
        issues.append("dependent_job_set_mismatch")
    dependent_summaries = []
    for job_id, (phase, role, upstream_name) in EXPECTED_DEPENDENCIES.items():
        record = dependent_by_id.get(job_id) or {}
        job = record.get("job") or {}
        if job.get("status") != "waiting" or job.get("phase") != phase:
            issues.append(f"dependent_status_or_phase_mismatch:{job_id}")
        if record.get("pid_live") is not True or record.get("process_role") != role:
            issues.append(f"dependent_process_not_live:{job_id}")
        heartbeat_age = record.get("updated_age_sec")
        if heartbeat_age is None or float(heartbeat_age) > max_dependent_heartbeat_age_sec:
            issues.append(f"dependent_heartbeat_stale:{job_id}")
        actual_upstream = job.get("upstream_job")
        if upstream_name is None:
            if actual_upstream not in {None, ""}:
                issues.append(f"dependent_upstream_mismatch:{job_id}")
        elif Path(str(actual_upstream or "")).name != upstream_name:
            issues.append(f"dependent_upstream_mismatch:{job_id}")
        require_zero_hours(job, f"dependent_{job_id}", issues)
        dependent_summaries.append(
            {
                "job_id": job_id,
                "status": job.get("status"),
                "phase": job.get("phase"),
                "pid": job.get("pid"),
                "heartbeat_age_sec": heartbeat_age,
                "upstream_job": actual_upstream,
            }
        )

    if issues:
        raise ValueError("remote job liveness audit failed: " + ", ".join(sorted(issues)))

    controller_age = float(controller.get("updated_age_sec") or 0.0)
    result = {
        "audit_version": AUDIT_VERSION,
        "status": "verified_live_transfer_with_stale_superseded_records",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "snapshot": str(snapshot_path.resolve()),
        "snapshot_sha256": sha256_file(snapshot_path),
        "snapshot_host": snapshot.get("host"),
        "controller_id": expected_controller_id,
        "controller_pid": controller_job.get("pid"),
        "controller_status": controller_job.get("status"),
        "controller_updated_age_sec": controller_age,
        "controller_heartbeat_status": (
            "stale_while_synchronously_blocked_on_live_child"
            if controller_age > max_current_activity_age_sec
            else "recent"
        ),
        "current_transfer_job_id": current_job.get("job_id"),
        "current_transfer_pid": current_job.get("pid"),
        "current_transfer_status": current_job.get("status"),
        "current_transfer_activity_age_sec": current_activity_age,
        "current_transfer_attempts_completed": attempts_completed,
        "current_transfer_max_attempts": max_attempts,
        "current_transfer_attempts_remaining": max_attempts - attempts_completed,
        "current_transfer_last_exit_code": current_job.get("last_exit_code"),
        "current_transfer_next_retry_delay_sec": current_job.get("next_retry_delay_sec"),
        "transfer_record_status_counts": dict(
            sorted(Counter(str((record.get("job") or {}).get("status")) for record in transfers).items())
        ),
        "stale_superseded_running_record_count": len(stale_running),
        "stale_superseded_running_records": sorted(stale_running),
        "unexpected_live_superseded_process_count": 0,
        "dependent_job_count": len(dependent_summaries),
        "dependent_chain_status": "live_waiting_with_recent_heartbeats",
        "dependent_jobs": dependent_summaries,
        "program_progress_status": "transfer_retrying_not_verified_complete",
        "operator_intervention_required_now": False,
        "safe_next_action": "continue_observation_without_parallel_launch",
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "The snapshot proves only that one current bounded transfer process and its "
            "serialized waiting dependents were live at capture time. Stale superseded records "
            "are not progress, transfer completion is not inferred, and no corpus hours count."
        ),
    }
    write_json_atomic(output, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--expected-controller-id", required=True)
    parser.add_argument("--expected-stale-running-records", type=int, required=True)
    parser.add_argument("--max-current-activity-age-sec", type=float, default=14400)
    parser.add_argument("--max-dependent-heartbeat-age-sec", type=float, default=900)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(
        args.snapshot,
        args.expected_controller_id,
        args.expected_stale_running_records,
        args.max_current_activity_age_sec,
        args.max_dependent_heartbeat_age_sec,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
