#!/usr/bin/env python3
"""Audit a resumed OMAC v2 transfer from a read-only liveness snapshot."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDIT_VERSION = "omac_transfer_resume_audit_v2"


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


def require_zero_hours(value: dict[str, Any], label: str, issues: list[str]) -> None:
    for field in ("candidate_audio_hours", "counted_hours", "final_accepted_hours"):
        if float(value.get(field) or 0.0) != 0.0:
            issues.append(f"{label}_{field}_nonzero")


def activity_age(record: dict[str, Any]) -> float:
    ages = [record.get("file_age_sec"), record.get("updated_age_sec")]
    log = record.get("log") or {}
    if log.get("exists"):
        ages.append(log.get("age_sec"))
    values = [float(value) for value in ages if value is not None]
    return min(values) if values else float("inf")


def find_record(
    records: list[dict[str, Any]], job_id: str, label: str, issues: list[str]
) -> dict[str, Any]:
    matches = [record for record in records if (record.get("job") or {}).get("job_id") == job_id]
    if len(matches) != 1:
        issues.append(f"{label}_missing_or_duplicated")
        return {}
    return matches[0]


def audit(
    snapshot_path: Path,
    expected_controller_id: str,
    expected_current_job_id: str,
    expected_predecessor_job_id: str,
    expected_v1_job_id: str,
    expected_v2_manifest_sha256: str,
    expected_v1_manifest_sha256: str,
    expected_bandwidth_limit_kib: int,
    max_controller_age_sec: float,
    max_transfer_activity_age_sec: float,
    output: Path,
    expected_predecessor_terminal_source: str = "controller_dead_pid_reconciliation",
    expected_remote_rsync_binary: str | None = None,
    expected_effective_manifest_sha256: str | None = None,
    expected_manifest_total_lines: int | None = None,
    expected_manifest_comment_lines_excluded: int | None = None,
    expected_manifest_blank_lines_excluded: int | None = None,
    expected_manifest_data_lines: int | None = None,
) -> dict[str, Any]:
    if expected_bandwidth_limit_kib <= 0:
        raise ValueError("expected bandwidth limit must be positive")
    if min(max_controller_age_sec, max_transfer_activity_age_sec) <= 0:
        raise ValueError("activity age ceilings must be positive")
    normalization_expectations = (
        expected_effective_manifest_sha256,
        expected_manifest_total_lines,
        expected_manifest_comment_lines_excluded,
        expected_manifest_blank_lines_excluded,
        expected_manifest_data_lines,
    )
    normalized_manifest_expected = all(
        value is not None for value in normalization_expectations
    )
    if any(value is not None for value in normalization_expectations) and not (
        normalized_manifest_expected
    ):
        raise ValueError("normalized manifest expectations must be supplied together")
    if normalized_manifest_expected and any(
        int(value) < 0 for value in normalization_expectations[1:]
    ):
        raise ValueError("normalized manifest line expectations cannot be negative")

    snapshot = load_json(snapshot_path)
    issues: list[str] = []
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
    if controller_job.get("phase") != "v2" or controller_job.get("status") not in {
        "launching",
        "running",
        "waiting",
    }:
        issues.append("controller_not_live_in_v2")
    if controller.get("pid_live") is not True or controller.get("process_role") != "transfer_controller":
        issues.append("controller_process_not_live")
    controller_age = float(controller.get("updated_age_sec") or float("inf"))
    if controller_age > max_controller_age_sec:
        issues.append("controller_heartbeat_stale")

    transfers = snapshot.get("transfer_records") or []
    current = find_record(transfers, expected_current_job_id, "current_transfer", issues)
    current_job = current.get("job") or {}
    current_path = str(current.get("path") or "")
    if Path(str(controller_job.get("current_job") or "")).name != Path(current_path).name:
        issues.append("controller_current_job_mismatch")
    if current_job.get("status") != "running":
        issues.append("current_transfer_status_not_running")
    if current.get("pid_live") is not True or current.get("process_role") != "transfer_worker":
        issues.append("current_transfer_process_not_live")
    current_process = current.get("process") or {}
    if int(current_process.get("ppid") or 0) != int(controller_job.get("pid") or 0):
        issues.append("current_transfer_not_child_of_controller")
    if int(controller_job.get("active_transfer_pid") or 0) != int(current_job.get("pid") or 0):
        issues.append("controller_active_transfer_pid_mismatch")
    current_activity_age = activity_age(current) if current else float("inf")
    current_record_activity_stale = current_activity_age > max_transfer_activity_age_sec
    attempts_completed = int(current_job.get("attempts_completed") or 0)
    max_attempts = int(current_job.get("max_attempts") or 0)
    if max_attempts <= 0 or attempts_completed >= max_attempts:
        issues.append("current_transfer_retry_budget_exhausted")
    if current_job.get("active_rsync_phase") != "transfer":
        issues.append("current_transfer_not_in_rsync_phase")
    active_rsync_pid = int(current_job.get("active_rsync_pid") or 0)
    if active_rsync_pid <= 0:
        issues.append("current_transfer_active_rsync_pid_missing")
    if int(current_job.get("bandwidth_limit_kib") or 0) != expected_bandwidth_limit_kib:
        issues.append("current_transfer_bandwidth_limit_mismatch")
    if current_job.get("transfer_manifest_sha256") != expected_v2_manifest_sha256:
        issues.append("current_transfer_manifest_mismatch")
    effective_manifest = str(current_job.get("effective_transfer_manifest") or "")
    if normalized_manifest_expected:
        if (
            current_job.get("effective_transfer_manifest_sha256")
            != expected_effective_manifest_sha256
        ):
            issues.append("current_effective_manifest_mismatch")
        expected_line_fields = {
            "transfer_manifest_total_lines": expected_manifest_total_lines,
            "transfer_manifest_comment_lines_excluded": (
                expected_manifest_comment_lines_excluded
            ),
            "transfer_manifest_blank_lines_excluded": (
                expected_manifest_blank_lines_excluded
            ),
            "transfer_manifest_data_lines": expected_manifest_data_lines,
        }
        for field, expected_value in expected_line_fields.items():
            if current_job.get(field) != expected_value:
                issues.append(f"current_{field}_mismatch")
        if not effective_manifest:
            issues.append("current_effective_manifest_path_missing")
    if expected_remote_rsync_binary:
        expected_remote_path = f"/usr/bin/nice -n 19 {expected_remote_rsync_binary}"
        if current_job.get("remote_rsync_binary") != expected_remote_rsync_binary:
            issues.append("current_transfer_remote_rsync_binary_mismatch")
        if current_job.get("remote_rsync_path") != expected_remote_path:
            issues.append("current_transfer_remote_rsync_path_mismatch")
        if (
            controller_job.get("transfer_remote_rsync_binary")
            != expected_remote_rsync_binary
        ):
            issues.append("controller_remote_rsync_binary_mismatch")

    relevant_processes = snapshot.get("relevant_processes") or []
    rsync_matches = [
        process
        for process in relevant_processes
        if int(process.get("pid") or 0) == active_rsync_pid
        and process.get("role") == "rsync_descendant"
    ]
    if len(rsync_matches) != 1:
        issues.append("active_rsync_process_missing_or_duplicated")
        active_rsync = {}
    else:
        active_rsync = rsync_matches[0]
    rsync_parent_verified = int(active_rsync.get("ppid") or 0) == int(
        current_job.get("pid") or 0
    )
    if not rsync_parent_verified:
        issues.append("active_rsync_not_child_of_worker")
    rsync_state = str(active_rsync.get("state") or "")
    rsync_state_verified = bool(rsync_state) and not rsync_state.upper().startswith("Z")
    if not rsync_state_verified:
        issues.append("active_rsync_state_invalid")
    rsync_command = str(active_rsync.get("command") or "")
    required_rsync_fragments = (
        f"--bwlimit={expected_bandwidth_limit_kib}",
        "--partial",
        "--timeout=1800",
    )
    files_from_fragment = (
        f"--files-from={effective_manifest}"
        if normalized_manifest_expected and effective_manifest
        else "omac_k2_transfer_v2.txt"
    )
    required_rsync_fragments = (*required_rsync_fragments, files_from_fragment)
    missing_rsync_fragments = []
    for required_fragment in required_rsync_fragments:
        if required_fragment not in rsync_command:
            missing_rsync_fragments.append(required_fragment)
            issues.append(f"active_rsync_command_missing:{required_fragment}")
    if expected_remote_rsync_binary:
        remote_path_fragment = (
            f"--rsync-path=/usr/bin/nice -n 19 {expected_remote_rsync_binary}"
        )
        if remote_path_fragment not in rsync_command:
            missing_rsync_fragments.append(remote_path_fragment)
            issues.append(f"active_rsync_command_missing:{remote_path_fragment}")
    live_rsync_verified = (
        len(rsync_matches) == 1
        and rsync_parent_verified
        and rsync_state_verified
        and not missing_rsync_fragments
    )
    if current_record_activity_stale and not live_rsync_verified:
        issues.append("current_transfer_activity_stale_without_live_rsync")
    activity_evidence = (
        "live_recorded_rsync_process"
        if current_record_activity_stale
        else "recent_job_or_log_and_live_recorded_rsync_process"
    )

    predecessor = find_record(transfers, expected_predecessor_job_id, "predecessor", issues)
    predecessor_job = predecessor.get("job") or {}
    if predecessor_job.get("status") != "interrupted" or predecessor.get("pid_live") is not False:
        issues.append("predecessor_not_reconciled_dead")
    if predecessor_job.get("terminal_state_source") != expected_predecessor_terminal_source:
        issues.append("predecessor_reconciliation_source_mismatch")
    if expected_predecessor_terminal_source == "controller_dead_pid_reconciliation":
        reconciliation = predecessor_job.get("reconciliation") or {}
        if reconciliation.get("reconciled_by_controller") != expected_controller_id:
            issues.append("predecessor_reconciled_by_mismatch")
    elif expected_predecessor_terminal_source == "worker_signal_trap":
        if predecessor_job.get("interrupted_signal") != "TERM":
            issues.append("predecessor_signal_terminal_mismatch")
    else:
        issues.append("unsupported_predecessor_terminal_source")
    if predecessor_job.get("active_rsync_pid") is not None:
        issues.append("predecessor_active_rsync_pid_not_cleared")

    v1 = find_record(transfers, expected_v1_job_id, "verified_v1", issues)
    v1_job = v1.get("job") or {}
    if not (
        v1_job.get("status") == "complete"
        and v1_job.get("exit_code") == 0
        and v1_job.get("verification_differences") == 0
    ):
        issues.append("v1_not_verified_complete")
    if v1_job.get("transfer_manifest_sha256") != expected_v1_manifest_sha256:
        issues.append("v1_manifest_mismatch")

    live_transfer_ids = sorted(
        str((record.get("job") or {}).get("job_id") or "")
        for record in transfers
        if record.get("pid_live") is True and record.get("process_role") == "transfer_worker"
    )
    if live_transfer_ids != [expected_current_job_id]:
        issues.append("unexpected_live_transfer_workers")
    stale_running_ids = sorted(
        str((record.get("job") or {}).get("job_id") or "")
        for record in transfers
        if (record.get("job") or {}).get("status") == "running"
        and record.get("pid_live") is not True
    )
    if stale_running_ids:
        issues.append("stale_running_transfer_records_remain")
    for dependent in snapshot.get("dependent_records") or []:
        require_zero_hours(dependent.get("job") or {}, "dependent", issues)

    if issues:
        raise ValueError("OMAC transfer resume audit failed: " + ", ".join(sorted(set(issues))))

    result = {
        "audit_version": AUDIT_VERSION,
        "status": "verified_omac_v2_resume_live",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "snapshot": str(snapshot_path.resolve()),
        "snapshot_sha256": sha256_file(snapshot_path),
        "snapshot_captured_at": snapshot.get("captured_at"),
        "snapshot_host": snapshot.get("host"),
        "controller_id": expected_controller_id,
        "controller_pid": controller_job.get("pid"),
        "controller_updated_age_sec": controller_age,
        "current_transfer_job_id": expected_current_job_id,
        "current_transfer_pid": current_job.get("pid"),
        "current_transfer_activity_age_sec": current_activity_age,
        "current_transfer_record_activity_stale": current_record_activity_stale,
        "current_transfer_activity_evidence": activity_evidence,
        "current_transfer_attempts_completed": attempts_completed,
        "current_transfer_max_attempts": max_attempts,
        "current_transfer_attempts_remaining": max_attempts - attempts_completed,
        "active_rsync_pid": active_rsync_pid,
        "active_rsync_state": rsync_state,
        "active_rsync_elapsed": active_rsync.get("elapsed"),
        "bandwidth_limit_kib": expected_bandwidth_limit_kib,
        "v2_manifest_sha256": expected_v2_manifest_sha256,
        "manifest_normalization": (
            {
                "source_manifest_sha256": expected_v2_manifest_sha256,
                "effective_manifest": effective_manifest,
                "effective_manifest_sha256": expected_effective_manifest_sha256,
                "total_lines": expected_manifest_total_lines,
                "comment_lines_excluded": expected_manifest_comment_lines_excluded,
                "blank_lines_excluded": expected_manifest_blank_lines_excluded,
                "data_lines": expected_manifest_data_lines,
                "active_rsync_uses_effective_manifest": True,
                "missing_data_paths_remain_fatal": True,
            }
            if normalized_manifest_expected
            else None
        ),
        "reconciled_predecessor_job_id": expected_predecessor_job_id,
        "terminal_predecessor_job_id": expected_predecessor_job_id,
        "predecessor_terminal_source": expected_predecessor_terminal_source,
        "verified_complete_v1_job_id": expected_v1_job_id,
        "v1_manifest_sha256": expected_v1_manifest_sha256,
        "live_transfer_worker_count": 1,
        "stale_running_transfer_record_count": 0,
        "transfer_completion_status": "in_progress_not_verified_complete",
        "operator_intervention_required_now": False,
        "safe_next_action": "continue_bounded_transfer_and_recapture_liveness",
        "remote_rsync_binary": expected_remote_rsync_binary,
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "This audit verifies only the live, serialized OMAC transfer recovery. Transfer "
            "activity and mirrored bytes do not count as queryable or accepted corpus hours."
        ),
    }
    write_json_atomic(output, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--expected-controller-id", required=True)
    parser.add_argument("--expected-current-job-id", required=True)
    parser.add_argument("--expected-predecessor-job-id", required=True)
    parser.add_argument("--expected-v1-job-id", required=True)
    parser.add_argument("--expected-v2-manifest-sha256", required=True)
    parser.add_argument("--expected-v1-manifest-sha256", required=True)
    parser.add_argument(
        "--expected-predecessor-terminal-source",
        choices=("controller_dead_pid_reconciliation", "worker_signal_trap"),
        default="controller_dead_pid_reconciliation",
    )
    parser.add_argument("--expected-remote-rsync-binary")
    parser.add_argument("--expected-effective-manifest-sha256")
    parser.add_argument("--expected-manifest-total-lines", type=int)
    parser.add_argument("--expected-manifest-comment-lines-excluded", type=int)
    parser.add_argument("--expected-manifest-blank-lines-excluded", type=int)
    parser.add_argument("--expected-manifest-data-lines", type=int)
    parser.add_argument("--expected-bandwidth-limit-kib", type=int, default=5000)
    parser.add_argument("--max-controller-age-sec", type=float, default=180)
    parser.add_argument("--max-transfer-activity-age-sec", type=float, default=300)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(
        args.snapshot,
        args.expected_controller_id,
        args.expected_current_job_id,
        args.expected_predecessor_job_id,
        args.expected_v1_job_id,
        args.expected_v2_manifest_sha256,
        args.expected_v1_manifest_sha256,
        args.expected_bandwidth_limit_kib,
        args.max_controller_age_sec,
        args.max_transfer_activity_age_sec,
        args.output,
        args.expected_predecessor_terminal_source,
        args.expected_remote_rsync_binary,
        args.expected_effective_manifest_sha256,
        args.expected_manifest_total_lines,
        args.expected_manifest_comment_lines_excluded,
        args.expected_manifest_blank_lines_excluded,
        args.expected_manifest_data_lines,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
