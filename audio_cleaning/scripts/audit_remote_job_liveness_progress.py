#!/usr/bin/env python3
"""Audit forward progress between two read-only OMAC job snapshots."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDIT_VERSION = "remote_job_liveness_progress_audit_v1"
SNAPSHOT_VERSION = "remote_job_liveness_snapshot_v1"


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


def parse_timestamp(value: Any, label: str, issues: list[str]) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        issues.append(f"{label}_captured_at_invalid")
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        issues.append(f"{label}_captured_at_not_timezone_aware")
        return None
    return parsed


def require_zero_hours(value: dict[str, Any], label: str, issues: list[str]) -> None:
    for field in ("candidate_audio_hours", "counted_hours", "final_accepted_hours"):
        if field in value and float(value.get(field) or 0.0) != 0.0:
            issues.append(f"{label}_{field}_nonzero")


def activity_age(record: dict[str, Any]) -> float:
    values = [record.get("file_age_sec")]
    log = record.get("log") or {}
    if log.get("exists"):
        values.append(log.get("age_sec"))
    ages = [float(value) for value in values if value is not None]
    return min(ages) if ages else float("inf")


def current_transfer(
    snapshot: dict[str, Any],
    label: str,
    expected_controller_id: str,
    max_activity_age_sec: float,
    issues: list[str],
) -> tuple[dict[str, Any], dict[str, Any]]:
    controller = snapshot.get("controller") or {}
    controller_job = controller.get("job") or {}
    if controller_job.get("controller_id") != expected_controller_id:
        issues.append(f"{label}_controller_id_mismatch")
    if controller_job.get("kind") != "sequential_transfer_controller":
        issues.append(f"{label}_controller_kind_mismatch")
    if controller_job.get("status") not in {"running", "launching", "waiting"}:
        issues.append(f"{label}_controller_status_not_live")
    if controller.get("pid_live") is not True or controller.get("process_role") != "transfer_controller":
        issues.append(f"{label}_controller_process_not_live")

    current_path = str(controller_job.get("current_job") or "")
    matches = [
        record
        for record in snapshot.get("transfer_records") or []
        if str(record.get("path") or "") == current_path
    ]
    if len(matches) != 1:
        issues.append(f"{label}_current_transfer_record_missing_or_duplicated")
        return controller, {}

    current = matches[0]
    job = current.get("job") or {}
    if job.get("status") != "running":
        issues.append(f"{label}_current_transfer_status_not_running")
    if current.get("pid_live") is not True or current.get("process_role") != "transfer_worker":
        issues.append(f"{label}_current_transfer_process_not_live")
    process = current.get("process") or {}
    if int(process.get("ppid") or 0) != int(controller_job.get("pid") or 0):
        issues.append(f"{label}_current_transfer_not_child_of_controller")
    if activity_age(current) > max_activity_age_sec:
        issues.append(f"{label}_current_transfer_has_no_recent_activity")
    return controller, current


def stale_running_names(snapshot: dict[str, Any], current: dict[str, Any], label: str, issues: list[str]) -> list[str]:
    current_path = str(current.get("path") or "")
    stale = []
    for record in snapshot.get("transfer_records") or []:
        if str(record.get("path") or "") == current_path:
            continue
        if (record.get("job") or {}).get("status") != "running":
            continue
        if record.get("pid_live") is True and record.get("process_role") == "transfer_worker":
            issues.append(f"{label}_superseded_transfer_process_still_live")
            continue
        stale.append(Path(str(record.get("path") or "")).name)
    return sorted(stale)


def audit_dependent_chain(
    snapshot: dict[str, Any],
    label: str,
    max_heartbeat_age_sec: float,
    issues: list[str],
    expected: dict[str, dict[str, Any]] | None = None,
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    records = snapshot.get("dependent_records") or []
    by_id: dict[str, dict[str, Any]] = {}
    duplicate_ids: set[str] = set()
    for record in records:
        job_id = str((record.get("job") or {}).get("job_id") or "").strip()
        if not job_id:
            issues.append(f"{label}_dependent_job_id_missing")
            continue
        if job_id in by_id:
            duplicate_ids.add(job_id)
            continue
        by_id[job_id] = record
    for job_id in sorted(duplicate_ids):
        issues.append(f"{label}_dependent_job_id_duplicated:{job_id}")
    if not by_id:
        issues.append(f"{label}_dependent_job_set_empty")
    if expected is not None and set(by_id) != set(expected):
        issues.append(f"{label}_dependent_job_set_mismatch")

    contracts: dict[str, dict[str, Any]] = {}
    path_to_id: dict[str, str] = {}
    for job_id, record in by_id.items():
        job = record.get("job") or {}
        path = str(record.get("path") or "")
        phase = str(job.get("phase") or "")
        role = str(record.get("process_role") or "")
        upstream = str(job.get("upstream_job") or "")
        pid = job.get("pid")
        if not path or Path(path).name != f"{job_id}.json":
            issues.append(f"{label}_dependent_path_mismatch:{job_id}")
        elif path in path_to_id:
            issues.append(f"{label}_dependent_path_duplicated:{job_id}")
        else:
            path_to_id[path] = job_id
        if job.get("status") != "waiting" or phase not in {"transfer", "upstream"}:
            issues.append(f"{label}_dependent_status_or_phase_mismatch:{job_id}")
        if record.get("pid_live") is not True or not role:
            issues.append(f"{label}_dependent_process_not_live:{job_id}")
        process = record.get("process") or {}
        if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
            issues.append(f"{label}_dependent_pid_invalid:{job_id}")
        elif int(process.get("pid") or 0) != pid:
            issues.append(f"{label}_dependent_process_pid_mismatch:{job_id}")
        heartbeat_age = record.get("updated_age_sec")
        if heartbeat_age is None or float(heartbeat_age) > max_heartbeat_age_sec:
            issues.append(f"{label}_dependent_heartbeat_stale:{job_id}")
        require_zero_hours(job, f"{label}_dependent_{job_id}", issues)
        contracts[job_id] = {
            "path": path,
            "phase": phase,
            "process_role": role,
            "upstream_job": upstream,
            "pid": pid,
        }

    roots = []
    parent_by_id: dict[str, str] = {}
    child_counts: dict[str, int] = {}
    for job_id, contract in contracts.items():
        upstream = contract["upstream_job"]
        if not upstream:
            roots.append(job_id)
            if contract["phase"] != "transfer" or contract["process_role"] != "post_transfer_audit":
                issues.append(f"{label}_dependent_root_contract_mismatch:{job_id}")
            continue
        parent_id = path_to_id.get(upstream)
        if parent_id is None or parent_id == job_id:
            issues.append(f"{label}_dependent_upstream_mismatch:{job_id}")
            continue
        parent_by_id[job_id] = parent_id
        child_counts[parent_id] = child_counts.get(parent_id, 0) + 1
        if contract["phase"] != "upstream":
            issues.append(f"{label}_dependent_status_or_phase_mismatch:{job_id}")
    if len(roots) != 1:
        issues.append(f"{label}_dependent_root_count_mismatch")
    if any(count > 1 for count in child_counts.values()):
        issues.append(f"{label}_dependent_chain_branches")
    if len(roots) == 1:
        root = roots[0]
        for job_id in contracts:
            seen: set[str] = set()
            current = job_id
            while current != root and current in parent_by_id and current not in seen:
                seen.add(current)
                current = parent_by_id[current]
            if current != root:
                issues.append(f"{label}_dependent_chain_disconnected:{job_id}")

    if expected is not None:
        for job_id in sorted(set(by_id) & set(expected)):
            if contracts[job_id] != expected[job_id]:
                issues.append(f"{label}_dependent_contract_changed:{job_id}")
    return by_id, contracts


def audit(
    before_snapshot_path: Path,
    after_snapshot_path: Path,
    expected_controller_id: str,
    expected_stale_running_records: int,
    minimum_attempt_advance: int,
    max_observation_gap_sec: float,
    max_current_activity_age_sec: float,
    max_dependent_heartbeat_age_sec: float,
    output: Path,
) -> dict[str, Any]:
    if expected_stale_running_records < 0:
        raise ValueError("expected stale running record count cannot be negative")
    if minimum_attempt_advance <= 0:
        raise ValueError("minimum attempt advance must be positive")
    if min(
        max_observation_gap_sec,
        max_current_activity_age_sec,
        max_dependent_heartbeat_age_sec,
    ) <= 0:
        raise ValueError("time ceilings must be positive")

    before = load_json(before_snapshot_path)
    after = load_json(after_snapshot_path)
    issues: list[str] = []
    for label, snapshot in (("before", before), ("after", after)):
        if snapshot.get("snapshot_version") != SNAPSHOT_VERSION:
            issues.append(f"{label}_snapshot_version_mismatch")
        if snapshot.get("status") != "captured_read_only_job_liveness":
            issues.append(f"{label}_snapshot_status_mismatch")
        if "omac" not in str(snapshot.get("host") or "").casefold():
            issues.append(f"{label}_snapshot_host_is_not_omac")
        require_zero_hours(snapshot, label, issues)
    if before.get("host") != after.get("host"):
        issues.append("snapshot_host_changed")

    before_time = parse_timestamp(before.get("captured_at"), "before", issues)
    after_time = parse_timestamp(after.get("captured_at"), "after", issues)
    interval_sec = 0.0
    if before_time is not None and after_time is not None:
        interval_sec = (after_time - before_time).total_seconds()
        if interval_sec <= 0:
            issues.append("snapshots_not_chronological")
        elif interval_sec > max_observation_gap_sec:
            issues.append("observation_gap_too_large")

    before_controller, before_current = current_transfer(
        before,
        "before",
        expected_controller_id,
        max_current_activity_age_sec,
        issues,
    )
    after_controller, after_current = current_transfer(
        after,
        "after",
        expected_controller_id,
        max_current_activity_age_sec,
        issues,
    )
    before_controller_job = before_controller.get("job") or {}
    after_controller_job = after_controller.get("job") or {}
    before_job = before_current.get("job") or {}
    after_job = after_current.get("job") or {}
    if before_controller_job.get("pid") != after_controller_job.get("pid"):
        issues.append("controller_pid_changed")
    if before_job.get("job_id") != after_job.get("job_id"):
        issues.append("current_transfer_job_changed")
    if before_job.get("pid") != after_job.get("pid"):
        issues.append("current_transfer_pid_changed")
    if before_job.get("max_attempts") != after_job.get("max_attempts"):
        issues.append("current_transfer_retry_budget_changed")

    before_attempts = int(before_job.get("attempts_completed") or 0)
    after_attempts = int(after_job.get("attempts_completed") or 0)
    max_attempts = int(after_job.get("max_attempts") or 0)
    attempt_advance = after_attempts - before_attempts
    if attempt_advance < minimum_attempt_advance:
        issues.append("current_transfer_attempts_did_not_advance")
    if max_attempts <= 0 or after_attempts >= max_attempts:
        issues.append("current_transfer_retry_budget_exhausted")

    before_stale = stale_running_names(before, before_current, "before", issues)
    after_stale = stale_running_names(after, after_current, "after", issues)
    if len(before_stale) != expected_stale_running_records:
        issues.append("before_stale_running_transfer_record_count_mismatch")
    if len(after_stale) != expected_stale_running_records:
        issues.append("after_stale_running_transfer_record_count_mismatch")
    if before_stale != after_stale:
        issues.append("stale_running_transfer_record_set_changed")

    before_dependents, dependent_contracts = audit_dependent_chain(
        before,
        "before",
        max_dependent_heartbeat_age_sec,
        issues,
    )
    after_dependents, _ = audit_dependent_chain(
        after,
        "after",
        max_dependent_heartbeat_age_sec,
        issues,
        dependent_contracts,
    )
    for job_id in sorted(set(before_dependents) & set(after_dependents)):
        before_pid = ((before_dependents.get(job_id) or {}).get("job") or {}).get("pid")
        after_pid = ((after_dependents.get(job_id) or {}).get("job") or {}).get("pid")
        if before_pid != after_pid:
            issues.append(f"dependent_pid_changed:{job_id}")

    after_worker_pid = int(after_job.get("pid") or 0)
    direct_rsync = [
        process
        for process in after.get("relevant_processes") or []
        if process.get("role") == "rsync_descendant"
        and int(process.get("ppid") or 0) == after_worker_pid
        and not str(process.get("state") or "").startswith("Z")
    ]
    if not direct_rsync:
        issues.append("after_snapshot_has_no_live_direct_rsync_child")

    if issues:
        raise ValueError("remote job liveness progress audit failed: " + ", ".join(sorted(issues)))

    result = {
        "audit_version": AUDIT_VERSION,
        "status": "verified_retry_progress_with_active_rsync",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "before_snapshot": str(before_snapshot_path.resolve()),
        "before_snapshot_sha256": sha256_file(before_snapshot_path),
        "before_captured_at": before.get("captured_at"),
        "after_snapshot": str(after_snapshot_path.resolve()),
        "after_snapshot_sha256": sha256_file(after_snapshot_path),
        "after_captured_at": after.get("captured_at"),
        "snapshot_host": after.get("host"),
        "observation_interval_sec": interval_sec,
        "controller_id": expected_controller_id,
        "controller_pid": after_controller_job.get("pid"),
        "current_transfer_job_id": after_job.get("job_id"),
        "current_transfer_pid": after_job.get("pid"),
        "attempts_completed_before": before_attempts,
        "attempts_completed_after": after_attempts,
        "attempt_advance": attempt_advance,
        "max_attempts": max_attempts,
        "attempts_remaining_after": max_attempts - after_attempts,
        "after_transfer_activity_age_sec": activity_age(after_current),
        "active_direct_rsync_child_count": len(direct_rsync),
        "active_direct_rsync_child_pids": sorted(int(process["pid"]) for process in direct_rsync),
        "stale_superseded_running_record_count": len(after_stale),
        "stale_superseded_running_records": after_stale,
        "dependent_job_count": len(dependent_contracts),
        "dependent_job_ids": sorted(dependent_contracts),
        "dependent_chain_status": "stable_live_waiting_with_recent_heartbeats",
        "program_progress_status": "transfer_retrying_with_verified_forward_progress",
        "transfer_completion_verified": False,
        "operator_intervention_required_now": False,
        "safe_next_action": "continue_observation_without_parallel_launch",
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "The snapshot pair proves bounded retry and process progress only. Attempt advance "
            "does not measure transferred bytes, verify mirror completion, establish corpus "
            "eligibility, or count any audio hours."
        ),
    }
    write_json_atomic(output, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--before-snapshot", type=Path, required=True)
    parser.add_argument("--after-snapshot", type=Path, required=True)
    parser.add_argument("--expected-controller-id", required=True)
    parser.add_argument("--expected-stale-running-records", type=int, required=True)
    parser.add_argument("--minimum-attempt-advance", type=int, default=1)
    parser.add_argument("--max-observation-gap-sec", type=float, default=14400)
    parser.add_argument("--max-current-activity-age-sec", type=float, default=14400)
    parser.add_argument("--max-dependent-heartbeat-age-sec", type=float, default=900)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(
        args.before_snapshot,
        args.after_snapshot,
        args.expected_controller_id,
        args.expected_stale_running_records,
        args.minimum_attempt_advance,
        args.max_observation_gap_sec,
        args.max_current_activity_age_sec,
        args.max_dependent_heartbeat_age_sec,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
