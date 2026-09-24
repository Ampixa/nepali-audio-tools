#!/usr/bin/env python3
"""Audit a guarded OMAC downstream chain waiting behind a live transfer."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDIT_VERSION = "omac_downstream_relaunch_audit_v1"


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
    for field in (
        "candidate_hours",
        "candidate_audio_hours",
        "counted_hours",
        "final_accepted_hours",
    ):
        if float(value.get(field) or 0.0) != 0.0:
            issues.append(f"{label}_{field}_nonzero")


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
    expected_post_job_id: str,
    expected_query_job_id: str,
    expected_ast_pilot_job_id: str,
    expected_fingerprint_job_id: str,
    expected_ast_full_job_id: str,
    max_heartbeat_age_sec: float,
    output: Path,
) -> dict[str, Any]:
    if max_heartbeat_age_sec <= 0:
        raise ValueError("heartbeat age ceiling must be positive")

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
    if controller_job.get("status") not in {"launching", "running", "waiting"}:
        issues.append("controller_status_not_live")
    if controller.get("pid_live") is not True or controller.get("process_role") != "transfer_controller":
        issues.append("controller_process_not_live")
    if float(controller.get("updated_age_sec") or float("inf")) > max_heartbeat_age_sec:
        issues.append("controller_heartbeat_stale")

    current_path = str(controller_job.get("current_job") or "")
    transfers = snapshot.get("transfer_records") or []
    current_matches = [record for record in transfers if str(record.get("path") or "") == current_path]
    if len(current_matches) != 1:
        issues.append("current_transfer_missing_or_duplicated")
        current = {}
    else:
        current = current_matches[0]
    current_job = current.get("job") or {}
    if current_job.get("status") != "running":
        issues.append("current_transfer_not_running")
    if current.get("pid_live") is not True or current.get("process_role") != "transfer_worker":
        issues.append("current_transfer_process_not_live")
    current_process = current.get("process") or {}
    if int(current_process.get("ppid") or 0) != int(controller_job.get("pid") or 0):
        issues.append("current_transfer_not_child_of_controller")
    if int(controller_job.get("active_transfer_pid") or 0) != int(current_job.get("pid") or 0):
        issues.append("controller_active_transfer_pid_mismatch")
    active_rsync_pid = int(current_job.get("active_rsync_pid") or 0)
    relevant_processes = snapshot.get("relevant_processes") or []
    rsync_matches = [
        process
        for process in relevant_processes
        if int(process.get("pid") or 0) == active_rsync_pid
        and process.get("role") == "rsync_descendant"
    ]
    if len(rsync_matches) != 1:
        issues.append("active_rsync_process_missing_or_duplicated")

    definitions = (
        (expected_post_job_id, "transfer", "post_transfer_audit", None),
        (expected_query_job_id, "upstream", "queryable_reproduction_audit", expected_post_job_id),
        (expected_ast_pilot_job_id, "upstream", "indicvoices_ast_pilot", expected_query_job_id),
        (
            expected_fingerprint_job_id,
            "upstream",
            "indicvoices_fingerprint_audit",
            expected_ast_pilot_job_id,
        ),
        (
            expected_ast_full_job_id,
            "upstream",
            "indicvoices_ast_full_quality",
            expected_fingerprint_job_id,
        ),
    )
    dependent_records = snapshot.get("dependent_records") or []
    actual_ids = sorted(
        str((record.get("job") or {}).get("job_id") or "") for record in dependent_records
    )
    expected_ids = sorted(definition[0] for definition in definitions)
    if actual_ids != expected_ids:
        issues.append("dependent_job_set_mismatch")

    runner_pids: list[int] = []
    guard_pids: list[int] = []
    summaries = []
    for job_id, phase, role, upstream_id in definitions:
        record = find_record(dependent_records, job_id, f"dependent:{job_id}", issues)
        job = record.get("job") or {}
        if job.get("status") != "waiting" or job.get("phase") != phase:
            issues.append(f"dependent_status_or_phase_mismatch:{job_id}")
        if record.get("pid_live") is not True or record.get("process_role") != role:
            issues.append(f"dependent_process_not_live_or_typed:{job_id}")
        heartbeat_age = record.get("updated_age_sec")
        if heartbeat_age is None or float(heartbeat_age) > max_heartbeat_age_sec:
            issues.append(f"dependent_heartbeat_stale:{job_id}")
        if job.get("active_child_pid") is not None:
            issues.append(f"dependent_started_compute_while_waiting:{job_id}")
        require_zero_hours(job, f"dependent:{job_id}", issues)

        if upstream_id is None:
            if Path(str(job.get("transfer_controller") or "")).stem != expected_controller_id:
                issues.append(f"dependent_controller_mismatch:{job_id}")
        elif Path(str(job.get("upstream_job") or "")).stem != upstream_id:
            issues.append(f"dependent_upstream_mismatch:{job_id}")

        runner_pid = int(job.get("pid") or 0)
        guard = job.get("sleep_guard") or {}
        guard_pid = int(guard.get("pid") or 0)
        if not (
            runner_pid > 0
            and guard_pid > 0
            and int(guard.get("bound_pid") or 0) == runner_pid
            and guard.get("binding") == "process_bound_caffeinate"
            and guard.get("command") == f"/usr/bin/caffeinate -s -w {runner_pid}"
        ):
            issues.append(f"dependent_sleep_guard_contract_mismatch:{job_id}")
        guard_matches = [
            process
            for process in relevant_processes
            if int(process.get("pid") or 0) == guard_pid
        ]
        if len(guard_matches) != 1:
            issues.append(f"dependent_sleep_guard_process_missing:{job_id}")
        else:
            guard_process = guard_matches[0]
            if (
                int(guard_process.get("ppid") or 0) != runner_pid
                or guard_process.get("command") != guard.get("command")
            ):
                issues.append(f"dependent_sleep_guard_process_mismatch:{job_id}")
        runner_pids.append(runner_pid)
        guard_pids.append(guard_pid)
        summaries.append(
            {
                "job_id": job_id,
                "status": job.get("status"),
                "phase": job.get("phase"),
                "process_role": role,
                "pid": runner_pid,
                "sleep_guard_pid": guard_pid,
                "heartbeat_age_sec": heartbeat_age,
                "upstream_job_id": upstream_id,
            }
        )

    full_record = find_record(
        dependent_records, expected_ast_full_job_id, "full_ast_quality", issues
    )
    full_job = full_record.get("job") or {}
    if Path(str(full_job.get("ast_pilot_job") or "")).stem != expected_ast_pilot_job_id:
        issues.append("full_ast_quality_pilot_cross_link_mismatch")
    if Path(str(full_job.get("basic_quality_job") or "")).stem != expected_post_job_id:
        issues.append("full_ast_quality_basic_cross_link_mismatch")

    if len(set(runner_pids)) != len(runner_pids) or any(pid <= 0 for pid in runner_pids):
        issues.append("dependent_runner_pids_not_unique")
    if len(set(guard_pids)) != len(guard_pids) or any(pid <= 0 for pid in guard_pids):
        issues.append("dependent_sleep_guard_pids_not_unique")
    if set(runner_pids) & set(guard_pids):
        issues.append("dependent_runner_and_guard_pids_overlap")

    if issues:
        raise ValueError("OMAC downstream relaunch audit failed: " + ", ".join(sorted(set(issues))))

    result = {
        "audit_version": AUDIT_VERSION,
        "status": "verified_omac_downstream_relaunch_waiting",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "snapshot": str(snapshot_path.resolve()),
        "snapshot_sha256": sha256_file(snapshot_path),
        "snapshot_captured_at": snapshot.get("captured_at"),
        "snapshot_host": snapshot.get("host"),
        "controller_id": expected_controller_id,
        "controller_pid": controller_job.get("pid"),
        "current_transfer_job_id": current_job.get("job_id"),
        "current_transfer_pid": current_job.get("pid"),
        "active_rsync_pid": active_rsync_pid,
        "dependent_job_count": len(summaries),
        "live_waiting_runner_count": len(runner_pids),
        "live_process_bound_sleep_guard_count": len(guard_pids),
        "dependent_jobs": summaries,
        "chain_status": "serialized_live_waiting_with_process_bound_sleep_guards",
        "downstream_compute_started": False,
        "transfer_completion_verified": False,
        "operator_intervention_required_now": False,
        "safe_next_action": "continue_serialized_waiting_chain_without_parallel_launch",
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "Live waiting runners and sleep guards prove only guarded orchestration. No "
            "transfer completion, downstream result, or accepted corpus hours are inferred."
        ),
    }
    write_json_atomic(output, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--expected-controller-id", required=True)
    parser.add_argument("--expected-post-job-id", required=True)
    parser.add_argument("--expected-query-job-id", required=True)
    parser.add_argument("--expected-ast-pilot-job-id", required=True)
    parser.add_argument("--expected-fingerprint-job-id", required=True)
    parser.add_argument("--expected-ast-full-job-id", required=True)
    parser.add_argument("--max-heartbeat-age-sec", type=float, default=180)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(
        args.snapshot,
        args.expected_controller_id,
        args.expected_post_job_id,
        args.expected_query_job_id,
        args.expected_ast_pilot_job_id,
        args.expected_fingerprint_job_id,
        args.expected_ast_full_job_id,
        args.max_heartbeat_age_sec,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
