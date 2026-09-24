#!/usr/bin/env python3
"""Audit a successful serialized OMAC transfer phase transition."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from audit_remote_job_liveness_rollover import (
    EXPECTED_DEPENDENCIES,
    SNAPSHOT_VERSION,
    activity_age,
    audit_dependents,
    load_json,
    parse_timestamp,
    record_at_path,
    require_zero_hours,
    sha256_file,
    stale_running_names,
    write_json_atomic,
)


AUDIT_VERSION = "remote_job_liveness_phase_transition_audit_v1"
CONTINUITY_FIELDS = ("source_host", "source_root", "destination")


def audit(
    before_snapshot_path: Path,
    after_snapshot_path: Path,
    expected_controller_id: str,
    expected_before_phase: str,
    expected_after_phase: str,
    expected_before_manifest_sha256: str,
    expected_after_manifest_sha256: str,
    expected_stale_running_records: int,
    max_observation_gap_sec: float,
    max_current_activity_age_sec: float,
    max_dependent_heartbeat_age_sec: float,
    output: Path,
) -> dict[str, Any]:
    if expected_stale_running_records < 0:
        raise ValueError("expected stale running record count cannot be negative")
    if expected_before_phase == expected_after_phase:
        raise ValueError("expected phases must differ")
    if (
        len(expected_before_manifest_sha256) != 64
        or len(expected_after_manifest_sha256) != 64
        or expected_before_manifest_sha256 == expected_after_manifest_sha256
    ):
        raise ValueError("expected manifest SHA-256 values must be distinct 64-character hashes")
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

    before_time = parse_timestamp(before.get("captured_at"), "before_captured_at", issues)
    after_time = parse_timestamp(after.get("captured_at"), "after_captured_at", issues)
    interval_sec = 0.0
    if before_time is not None and after_time is not None:
        interval_sec = (after_time - before_time).total_seconds()
        if interval_sec <= 0:
            issues.append("snapshots_not_chronological")
        elif interval_sec > max_observation_gap_sec:
            issues.append("observation_gap_too_large")

    before_controller = before.get("controller") or {}
    after_controller = after.get("controller") or {}
    before_controller_job = before_controller.get("job") or {}
    after_controller_job = after_controller.get("job") or {}
    for label, controller, job in (
        ("before", before_controller, before_controller_job),
        ("after", after_controller, after_controller_job),
    ):
        if job.get("controller_id") != expected_controller_id:
            issues.append(f"{label}_controller_id_mismatch")
        if job.get("kind") != "sequential_transfer_controller":
            issues.append(f"{label}_controller_kind_mismatch")
        if job.get("status") not in {"running", "launching", "waiting", "verified"}:
            issues.append(f"{label}_controller_status_not_live")
        if controller.get("pid_live") is not True or controller.get("process_role") != "transfer_controller":
            issues.append(f"{label}_controller_process_not_live")
    if before_controller_job.get("pid") != after_controller_job.get("pid"):
        issues.append("controller_pid_changed")
    if before_controller_job.get("phase") != expected_before_phase:
        issues.append("before_controller_phase_mismatch")
    if after_controller_job.get("phase") != expected_after_phase:
        issues.append("after_controller_phase_mismatch")

    previous_path = str(before_controller_job.get("current_job") or "")
    replacement_path = str(after_controller_job.get("current_job") or "")
    if not previous_path or not replacement_path or previous_path == replacement_path:
        issues.append("current_transfer_did_not_change_for_phase_transition")
    before_previous = record_at_path(before, previous_path)
    after_previous = record_at_path(after, previous_path)
    after_replacement = record_at_path(after, replacement_path)
    if not before_previous:
        issues.append("before_previous_transfer_missing_or_duplicated")
    if not after_previous:
        issues.append("after_previous_transfer_missing_or_duplicated")
    if not after_replacement:
        issues.append("after_replacement_transfer_missing_or_duplicated")

    before_previous_job = before_previous.get("job") or {}
    after_previous_job = after_previous.get("job") or {}
    replacement_job = after_replacement.get("job") or {}
    if before_previous_job.get("status") != "running" or before_previous.get("pid_live") is not True:
        issues.append("before_previous_transfer_not_live_running")
    if before_previous.get("process_role") != "transfer_worker":
        issues.append("before_previous_transfer_role_invalid")
    before_process = before_previous.get("process") or {}
    if int(before_process.get("ppid") or 0) != int(before_controller_job.get("pid") or 0):
        issues.append("before_previous_transfer_not_child_of_controller")
    if after_previous_job.get("status") != "complete" or after_previous.get("pid_live") is not False:
        issues.append("after_previous_transfer_not_verified_complete")
    if after_previous_job.get("exit_code") is None or int(after_previous_job["exit_code"]) != 0:
        issues.append("previous_transfer_exit_code_not_zero")
    if after_previous_job.get("verification_differences") is None or int(
        after_previous_job["verification_differences"]
    ) != 0:
        issues.append("previous_transfer_verification_not_zero_difference")
    if before_previous_job.get("job_id") != after_previous_job.get("job_id"):
        issues.append("previous_transfer_identity_changed")
    if before_previous_job.get("pid") != after_previous_job.get("pid"):
        issues.append("previous_transfer_pid_changed")
    previous_attempts = int(after_previous_job.get("attempts_completed") or 0)
    previous_max_attempts = int(after_previous_job.get("max_attempts") or 0)
    if previous_attempts <= 0 or previous_max_attempts <= 0 or previous_attempts > previous_max_attempts:
        issues.append("previous_transfer_attempt_count_invalid")

    if replacement_job.get("kind") != "rsync_transfer" or replacement_job.get("status") != "running":
        issues.append("replacement_transfer_status_or_kind_invalid")
    if after_replacement.get("pid_live") is not True or after_replacement.get("process_role") != "transfer_worker":
        issues.append("replacement_transfer_process_not_live")
    replacement_process = after_replacement.get("process") or {}
    if int(replacement_process.get("ppid") or 0) != int(after_controller_job.get("pid") or 0):
        issues.append("replacement_transfer_not_child_of_controller")
    if activity_age(after_replacement) > max_current_activity_age_sec:
        issues.append("replacement_transfer_has_no_recent_activity")
    replacement_attempts = int(replacement_job.get("attempts_completed") or 0)
    replacement_max_attempts = int(replacement_job.get("max_attempts") or 0)
    if replacement_max_attempts <= 0 or replacement_attempts >= replacement_max_attempts:
        issues.append("replacement_transfer_retry_budget_exhausted")

    before_manifest = before_previous_job.get("transfer_manifest_sha256")
    terminal_manifest = after_previous_job.get("transfer_manifest_sha256")
    replacement_manifest = replacement_job.get("transfer_manifest_sha256")
    if before_manifest != expected_before_manifest_sha256:
        issues.append("before_transfer_manifest_sha256_mismatch")
    if terminal_manifest != expected_before_manifest_sha256:
        issues.append("terminal_transfer_manifest_sha256_mismatch")
    if replacement_manifest != expected_after_manifest_sha256:
        issues.append("replacement_transfer_manifest_sha256_mismatch")
    if Path(str(before_previous_job.get("transfer_manifest") or "")).name == Path(
        str(replacement_job.get("transfer_manifest") or "")
    ).name:
        issues.append("transfer_manifest_path_did_not_change")
    for field in CONTINUITY_FIELDS:
        before_value = before_previous_job.get(field)
        terminal_value = after_previous_job.get(field)
        replacement_value = replacement_job.get(field)
        if not before_value or before_value != terminal_value:
            issues.append(f"previous_transfer_scope_changed:{field}")
        if terminal_value != replacement_value:
            issues.append(f"phase_transition_scope_changed:{field}")

    previous_finished = parse_timestamp(
        after_previous_job.get("finished_at"), "previous_finished_at", issues
    )
    replacement_started = parse_timestamp(
        replacement_job.get("started_at"), "replacement_started_at", issues
    )
    if previous_finished is not None and replacement_started is not None:
        if replacement_started < previous_finished:
            issues.append("replacement_started_before_previous_finished")

    before_stale = stale_running_names(before, previous_path, "before", issues)
    after_stale = stale_running_names(after, replacement_path, "after", issues)
    if len(before_stale) != expected_stale_running_records:
        issues.append("before_stale_running_transfer_record_count_mismatch")
    if len(after_stale) != expected_stale_running_records:
        issues.append("after_stale_running_transfer_record_count_mismatch")
    if before_stale != after_stale:
        issues.append("stale_running_transfer_record_set_changed")
    before_live_workers = sorted(
        str(record.get("path") or "")
        for record in before.get("transfer_records") or []
        if record.get("pid_live") is True and record.get("process_role") == "transfer_worker"
    )
    after_live_workers = sorted(
        str(record.get("path") or "")
        for record in after.get("transfer_records") or []
        if record.get("pid_live") is True and record.get("process_role") == "transfer_worker"
    )
    if before_live_workers != [previous_path]:
        issues.append("before_live_transfer_worker_set_invalid")
    if after_live_workers != [replacement_path]:
        issues.append("after_live_transfer_worker_set_invalid")

    before_dependents = audit_dependents(
        before, "before", max_dependent_heartbeat_age_sec, issues
    )
    after_dependents = audit_dependents(
        after, "after", max_dependent_heartbeat_age_sec, issues
    )
    for job_id in EXPECTED_DEPENDENCIES:
        before_pid = ((before_dependents.get(job_id) or {}).get("job") or {}).get("pid")
        after_pid = ((after_dependents.get(job_id) or {}).get("job") or {}).get("pid")
        if before_pid != after_pid:
            issues.append(f"dependent_pid_changed:{job_id}")

    replacement_pid = int(replacement_job.get("pid") or 0)
    direct_rsync = [
        process
        for process in after.get("relevant_processes") or []
        if process.get("role") == "rsync_descendant"
        and int(process.get("ppid") or 0) == replacement_pid
        and not str(process.get("state") or "").startswith("Z")
    ]
    if not direct_rsync:
        issues.append("after_snapshot_has_no_live_direct_rsync_child")

    if issues:
        raise ValueError(
            "remote job liveness phase transition audit failed: "
            + ", ".join(sorted(issues))
        )

    result = {
        "audit_version": AUDIT_VERSION,
        "status": "verified_serialized_transfer_phase_transition",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "before_snapshot": str(before_snapshot_path.resolve()),
        "before_snapshot_sha256": sha256_file(before_snapshot_path),
        "before_captured_at": before.get("captured_at"),
        "after_snapshot": str(after_snapshot_path.resolve()),
        "after_snapshot_sha256": sha256_file(after_snapshot_path),
        "after_captured_at": after.get("captured_at"),
        "observation_interval_sec": interval_sec,
        "snapshot_host": after.get("host"),
        "controller_id": expected_controller_id,
        "controller_pid": after_controller_job.get("pid"),
        "before_phase": expected_before_phase,
        "after_phase": expected_after_phase,
        "previous_transfer_job_id": after_previous_job.get("job_id"),
        "previous_transfer_pid": after_previous_job.get("pid"),
        "previous_transfer_attempts_completed": previous_attempts,
        "previous_transfer_status": after_previous_job.get("status"),
        "previous_transfer_verification_differences": 0,
        "previous_manifest_sha256": expected_before_manifest_sha256,
        "replacement_transfer_job_id": replacement_job.get("job_id"),
        "replacement_transfer_pid": replacement_job.get("pid"),
        "replacement_transfer_status": replacement_job.get("status"),
        "replacement_transfer_attempts_completed": replacement_attempts,
        "replacement_transfer_max_attempts": replacement_max_attempts,
        "replacement_transfer_attempts_remaining": replacement_max_attempts
        - replacement_attempts,
        "replacement_manifest_sha256": expected_after_manifest_sha256,
        "active_direct_rsync_child_count": len(direct_rsync),
        "active_direct_rsync_child_pids": sorted(int(row["pid"]) for row in direct_rsync),
        "stale_superseded_running_record_count": len(after_stale),
        "stale_superseded_running_records": after_stale,
        "dependent_job_count": len(EXPECTED_DEPENDENCIES),
        "dependent_chain_status": "stable_live_waiting_with_recent_heartbeats",
        "phase_transition_serialization_status": (
            "one_verified_predecessor_one_live_next_phase_worker"
        ),
        "full_transfer_completion_verified": False,
        "operator_intervention_required_now": False,
        "safe_next_action": "continue_observation_without_parallel_launch",
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "A verified phase transition proves one completed transfer tranche and serialized "
            "continuation only. It does not prove full mirror completion or count corpus hours."
        ),
    }
    write_json_atomic(output, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--before-snapshot", type=Path, required=True)
    parser.add_argument("--after-snapshot", type=Path, required=True)
    parser.add_argument("--expected-controller-id", required=True)
    parser.add_argument("--expected-before-phase", required=True)
    parser.add_argument("--expected-after-phase", required=True)
    parser.add_argument("--expected-before-manifest-sha256", required=True)
    parser.add_argument("--expected-after-manifest-sha256", required=True)
    parser.add_argument("--expected-stale-running-records", type=int, required=True)
    parser.add_argument("--max-observation-gap-sec", type=float, default=14400)
    parser.add_argument("--max-current-activity-age-sec", type=float, default=14400)
    parser.add_argument("--max-dependent-heartbeat-age-sec", type=float, default=900)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(
        args.before_snapshot,
        args.after_snapshot,
        args.expected_controller_id,
        args.expected_before_phase,
        args.expected_after_phase,
        args.expected_before_manifest_sha256,
        args.expected_after_manifest_sha256,
        args.expected_stale_running_records,
        args.max_observation_gap_sec,
        args.max_current_activity_age_sec,
        args.max_dependent_heartbeat_age_sec,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
