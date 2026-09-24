#!/usr/bin/env python3
"""Audit terminal completion of both serialized OMAC transfer tranches."""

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


AUDIT_VERSION = "remote_job_liveness_completion_audit_v1"
SCOPE_FIELDS = (
    "source_host",
    "source_root",
    "destination",
    "transfer_manifest",
    "transfer_manifest_sha256",
)
TERMINAL_STATUSES = {"complete", "failed", "interrupted"}
LIVE_DEPENDENT_STATUSES = {"waiting", "running"}


def verified_manifest_record(
    snapshot: dict[str, Any],
    manifest_sha256: str,
    label: str,
    issues: list[str],
) -> dict[str, Any]:
    matches = []
    for record in snapshot.get("transfer_records") or []:
        job = record.get("job") or {}
        if (
            job.get("kind") == "rsync_transfer"
            and job.get("transfer_manifest_sha256") == manifest_sha256
            and job.get("status") == "complete"
            and job.get("exit_code") == 0
            and job.get("verification_differences") == 0
        ):
            matches.append(record)
    if len(matches) != 1:
        issues.append(f"{label}_verified_manifest_record_missing_or_duplicated")
        return {}
    return matches[0]


def audit_terminal_dependents(
    snapshot: dict[str, Any],
    before_dependents: dict[str, dict[str, Any]],
    max_heartbeat_age_sec: float,
    issues: list[str],
) -> dict[str, str]:
    records = snapshot.get("dependent_records") or []
    by_id = {
        str((record.get("job") or {}).get("job_id") or ""): record
        for record in records
    }
    if set(by_id) != set(EXPECTED_DEPENDENCIES):
        issues.append("after_dependent_job_set_mismatch")

    statuses: dict[str, str] = {}
    for job_id, (_, role, upstream_name) in EXPECTED_DEPENDENCIES.items():
        before_record = before_dependents.get(job_id) or {}
        before_job = before_record.get("job") or {}
        record = by_id.get(job_id) or {}
        job = record.get("job") or {}
        status = str(job.get("status") or "")
        statuses[job_id] = status
        if status not in LIVE_DEPENDENT_STATUSES | TERMINAL_STATUSES:
            issues.append(f"after_dependent_status_invalid:{job_id}")
        if job.get("pid") != before_job.get("pid"):
            issues.append(f"dependent_pid_changed:{job_id}")
        if status in LIVE_DEPENDENT_STATUSES:
            if record.get("pid_live") is not True or record.get("process_role") != role:
                issues.append(f"after_dependent_process_not_live:{job_id}")
            heartbeat_age = record.get("updated_age_sec")
            if heartbeat_age is None or float(heartbeat_age) > max_heartbeat_age_sec:
                issues.append(f"after_dependent_heartbeat_stale:{job_id}")
        elif record.get("pid_live") is True and record.get("process_role") == role:
            issues.append(f"after_terminal_dependent_process_still_live:{job_id}")

        actual_upstream = job.get("upstream_job")
        if upstream_name is None:
            if actual_upstream not in {None, ""}:
                issues.append(f"after_dependent_upstream_mismatch:{job_id}")
        elif Path(str(actual_upstream or "")).name != upstream_name:
            issues.append(f"after_dependent_upstream_mismatch:{job_id}")
        require_zero_hours(job, f"after_dependent_{job_id}", issues)

    predecessors_complete = True
    for job_id in EXPECTED_DEPENDENCIES:
        status = statuses.get(job_id, "")
        if status in {"running", "complete"} and not predecessors_complete:
            issues.append(f"after_dependent_started_out_of_order:{job_id}")
        predecessors_complete = predecessors_complete and status == "complete"
    return statuses


def audit(
    before_snapshot_path: Path,
    after_snapshot_path: Path,
    expected_controller_id: str,
    expected_final_phase: str,
    expected_first_manifest_sha256: str,
    expected_final_manifest_sha256: str,
    expected_stale_running_records: int,
    max_observation_gap_sec: float,
    max_current_activity_age_sec: float,
    max_dependent_heartbeat_age_sec: float,
    output: Path,
) -> dict[str, Any]:
    if expected_stale_running_records < 0:
        raise ValueError("expected stale running record count cannot be negative")
    if not expected_final_phase:
        raise ValueError("expected final phase cannot be empty")
    if (
        len(expected_first_manifest_sha256) != 64
        or len(expected_final_manifest_sha256) != 64
        or expected_first_manifest_sha256 == expected_final_manifest_sha256
    ):
        raise ValueError(
            "expected manifest SHA-256 values must be distinct 64-character hashes"
        )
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
    for label, job in (
        ("before", before_controller_job),
        ("after", after_controller_job),
    ):
        if job.get("controller_id") != expected_controller_id:
            issues.append(f"{label}_controller_id_mismatch")
        if job.get("kind") != "sequential_transfer_controller":
            issues.append(f"{label}_controller_kind_mismatch")
    if before_controller_job.get("status") not in {"running", "launching", "waiting"}:
        issues.append("before_controller_status_not_live")
    if before_controller.get("pid_live") is not True or before_controller.get(
        "process_role"
    ) != "transfer_controller":
        issues.append("before_controller_process_not_live")
    if before_controller_job.get("phase") != expected_final_phase:
        issues.append("before_controller_phase_mismatch")
    if after_controller_job.get("status") != "complete":
        issues.append("after_controller_status_not_complete")
    if after_controller_job.get("phase") != "complete":
        issues.append("after_controller_phase_not_complete")
    if str(after_controller_job.get("current_job") or ""):
        issues.append("after_controller_current_job_not_empty")
    if after_controller_job.get("active_transfer_pid") not in {None, 0}:
        issues.append("after_controller_active_transfer_pid_not_empty")
    if after_controller.get("pid_live") is True and after_controller.get(
        "process_role"
    ) == "transfer_controller":
        issues.append("after_controller_process_still_live")
    if before_controller_job.get("pid") != after_controller_job.get("pid"):
        issues.append("controller_pid_changed")
    if before_controller_job.get("started_at") != after_controller_job.get("started_at"):
        issues.append("controller_started_at_changed")

    final_path = str(before_controller_job.get("current_job") or "")
    if not final_path:
        issues.append("before_controller_current_job_empty")
    before_final = record_at_path(before, final_path)
    after_final = record_at_path(after, final_path)
    if not before_final:
        issues.append("before_final_transfer_missing_or_duplicated")
    if not after_final:
        issues.append("after_final_transfer_missing_or_duplicated")
    before_final_job = before_final.get("job") or {}
    after_final_job = after_final.get("job") or {}
    if before_final_job.get("kind") != "rsync_transfer" or before_final_job.get(
        "status"
    ) != "running":
        issues.append("before_final_transfer_status_or_kind_invalid")
    if before_final.get("pid_live") is not True or before_final.get(
        "process_role"
    ) != "transfer_worker":
        issues.append("before_final_transfer_process_not_live")
    before_final_process = before_final.get("process") or {}
    if int(before_final_process.get("ppid") or 0) != int(
        before_controller_job.get("pid") or 0
    ):
        issues.append("before_final_transfer_not_child_of_controller")
    if activity_age(before_final) > max_current_activity_age_sec:
        issues.append("before_final_transfer_has_no_recent_activity")

    if after_final_job.get("status") != "complete":
        issues.append("after_final_transfer_not_complete")
    if after_final_job.get("exit_code") != 0:
        issues.append("after_final_transfer_exit_code_not_zero")
    if after_final_job.get("verification_differences") != 0:
        issues.append("after_final_transfer_verification_not_zero_difference")
    if after_final.get("pid_live") is True and after_final.get(
        "process_role"
    ) == "transfer_worker":
        issues.append("after_final_transfer_process_still_live")
    for field in ("job_id", "pid", "max_attempts", *SCOPE_FIELDS):
        if before_final_job.get(field) != after_final_job.get(field):
            issues.append(f"final_transfer_{field}_changed")
    before_final_attempts = int(before_final_job.get("attempts_completed") or 0)
    final_attempts = int(after_final_job.get("attempts_completed") or 0)
    final_max_attempts = int(after_final_job.get("max_attempts") or 0)
    if (
        before_final_attempts <= 0
        or final_attempts < before_final_attempts
        or final_max_attempts <= 0
        or final_attempts > final_max_attempts
    ):
        issues.append("final_transfer_attempt_count_invalid")
    if before_final_job.get("transfer_manifest_sha256") != expected_final_manifest_sha256:
        issues.append("before_final_manifest_sha256_mismatch")
    if after_final_job.get("transfer_manifest_sha256") != expected_final_manifest_sha256:
        issues.append("after_final_manifest_sha256_mismatch")
    final_finished = parse_timestamp(
        after_final_job.get("finished_at"), "final_transfer_finished_at", issues
    )
    if before_time is not None and final_finished is not None and final_finished < before_time:
        issues.append("final_transfer_finished_before_active_snapshot")
    if after_time is not None and final_finished is not None and final_finished > after_time:
        issues.append("final_transfer_finished_after_terminal_snapshot")

    before_first = verified_manifest_record(
        before, expected_first_manifest_sha256, "before_first", issues
    )
    after_first = verified_manifest_record(
        after, expected_first_manifest_sha256, "after_first", issues
    )
    before_first_job = before_first.get("job") or {}
    after_first_job = after_first.get("job") or {}
    if before_first and after_first:
        if before_first.get("path") != after_first.get("path"):
            issues.append("first_transfer_path_changed")
        for field in ("job_id", "pid", "finished_at", *SCOPE_FIELDS):
            if before_first_job.get(field) != after_first_job.get(field):
                issues.append(f"first_transfer_{field}_changed")
        if Path(str(before_first_job.get("transfer_manifest") or "")).name == Path(
            str(before_final_job.get("transfer_manifest") or "")
        ).name:
            issues.append("transfer_manifest_path_did_not_change")
        for field in ("source_host", "source_root", "destination"):
            if before_first_job.get(field) != before_final_job.get(field):
                issues.append(f"transfer_scope_changed:{field}")

    before_stale = stale_running_names(before, final_path, "before", issues)
    after_stale = stale_running_names(after, final_path, "after", issues)
    if len(before_stale) != expected_stale_running_records:
        issues.append("before_stale_running_transfer_record_count_mismatch")
    if len(after_stale) != expected_stale_running_records:
        issues.append("after_stale_running_transfer_record_count_mismatch")
    if before_stale != after_stale:
        issues.append("stale_running_transfer_record_set_changed")
    after_live_workers = [
        record
        for record in after.get("transfer_records") or []
        if record.get("pid_live") is True
        and record.get("process_role") == "transfer_worker"
    ]
    if after_live_workers:
        issues.append("after_snapshot_has_live_transfer_worker")

    before_rsync = [
        process
        for process in before.get("relevant_processes") or []
        if process.get("role") == "rsync_descendant"
        and int(process.get("ppid") or 0) == int(before_final_job.get("pid") or 0)
        and not str(process.get("state") or "").startswith("Z")
    ]
    if len(before_rsync) != 1:
        issues.append("before_snapshot_direct_rsync_child_count_mismatch")
    after_rsync = [
        process
        for process in after.get("relevant_processes") or []
        if process.get("role") == "rsync_descendant"
        and int(process.get("ppid") or 0) == int(after_final_job.get("pid") or 0)
        and not str(process.get("state") or "").startswith("Z")
    ]
    if after_rsync:
        issues.append("after_snapshot_has_surviving_final_rsync_child")

    before_dependents = audit_dependents(
        before, "before", max_dependent_heartbeat_age_sec, issues
    )
    dependent_statuses = audit_terminal_dependents(
        after,
        before_dependents,
        max_dependent_heartbeat_age_sec,
        issues,
    )

    require_zero_hours(before_final_job, "before_final_transfer", issues)
    require_zero_hours(after_final_job, "after_final_transfer", issues)
    require_zero_hours(before_first_job, "before_first_transfer", issues)
    require_zero_hours(after_first_job, "after_first_transfer", issues)
    if issues:
        raise ValueError(
            "remote job liveness completion audit failed: "
            + ", ".join(sorted(issues))
        )

    post_status = dependent_statuses["omac_post_transfer_audits_20260715"]
    failed_dependents = sorted(
        job_id
        for job_id, status in dependent_statuses.items()
        if status in {"failed", "interrupted"}
    )
    result = {
        "audit_version": AUDIT_VERSION,
        "status": "verified_serialized_transfer_completion",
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
        "controller_status": after_controller_job.get("status"),
        "controller_phase": after_controller_job.get("phase"),
        "first_transfer_job_id": after_first_job.get("job_id"),
        "first_transfer_manifest_sha256": expected_first_manifest_sha256,
        "first_transfer_verification_differences": 0,
        "final_transfer_job_id": after_final_job.get("job_id"),
        "final_transfer_pid": after_final_job.get("pid"),
        "final_transfer_attempts_completed": final_attempts,
        "final_transfer_max_attempts": final_max_attempts,
        "final_transfer_manifest_sha256": expected_final_manifest_sha256,
        "final_transfer_verification_differences": 0,
        "stale_superseded_running_record_count": len(after_stale),
        "stale_superseded_running_records": after_stale,
        "live_transfer_worker_count_after": 0,
        "live_final_rsync_child_count_after": 0,
        "dependent_job_count": len(EXPECTED_DEPENDENCIES),
        "dependent_statuses": dependent_statuses,
        "failed_or_interrupted_dependents": failed_dependents,
        "dependent_chain_status": (
            "existing_serialized_downstream_chain_failed"
            if failed_dependents
            else (
                "waiting_for_controller_poll"
                if post_status == "waiting"
                else "existing_serialized_downstream_chain_released"
            )
        ),
        "full_transfer_completion_verified": True,
        "operator_intervention_required_now": bool(failed_dependents),
        "safe_next_action": (
            "inspect_existing_serialized_downstream_failure"
            if failed_dependents
            else "continue_existing_serialized_downstream_chain"
        ),
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "Zero-difference completion of both transfer tranches establishes mirror handoff "
            "evidence only. It does not establish source eligibility, corpus quality, human "
            "review, queryability, or accepted audio hours."
        ),
    }
    write_json_atomic(output, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--before-snapshot", type=Path, required=True)
    parser.add_argument("--after-snapshot", type=Path, required=True)
    parser.add_argument("--expected-controller-id", required=True)
    parser.add_argument("--expected-final-phase", required=True)
    parser.add_argument("--expected-first-manifest-sha256", required=True)
    parser.add_argument("--expected-final-manifest-sha256", required=True)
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
        args.expected_final_phase,
        args.expected_first_manifest_sha256,
        args.expected_final_manifest_sha256,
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
