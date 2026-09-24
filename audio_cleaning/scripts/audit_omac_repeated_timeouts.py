#!/usr/bin/env python3
"""Audit a bounded series of guarded OMAC rsync poll timeouts."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


AUDIT_VERSION = "omac_repeated_timeout_audit_v1"
SNAPSHOT_VERSION = "remote_job_liveness_snapshot_v1"
PROGRESS_VERSION = "remote_job_liveness_progress_audit_v1"
TRANSPORT_VERSION = "omac_transport_stall_audit_v1"
AVAILABILITY_VERSION = "remote_host_availability_audit_v2"
ATTEMPT_RE = re.compile(
    r"^\[(?P<started_at>[^]]+)] attempt (?P<attempt>\d+) of (?P<maximum>\d+)$"
)
TIMEOUT_RE = re.compile(r"^rsync\((?P<pid>\d+)\): error: poll: timeout$")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path}: expected a JSON object")
    return value


def parse_timestamp(value: Any, label: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label}_timestamp_invalid") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{label}_timestamp_missing_timezone")
    return parsed.astimezone(timezone.utc)


def require_zero_hours(value: dict[str, Any], label: str) -> None:
    for field in ("candidate_audio_hours", "counted_hours", "final_accepted_hours"):
        if field not in value or float(value[field]) != 0.0:
            raise ValueError(f"{label}_{field}_not_zero")


def source_record(path: Path) -> dict[str, str]:
    return {"path": str(path.resolve()), "sha256": sha256_file(path)}


def parse_transfer_log(path: Path) -> list[dict[str, Any]]:
    lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines()]
    lines = [line for line in lines if line]
    events: list[dict[str, Any]] = []
    for line in lines:
        attempt_match = ATTEMPT_RE.fullmatch(line)
        if attempt_match:
            event = attempt_match.groupdict()
            events.append(
                {
                    "attempt": int(event["attempt"]),
                    "maximum": int(event["maximum"]),
                    "started_at": parse_timestamp(
                        event["started_at"], f"attempt_{event['attempt']}"
                    ),
                    "timeout_rsync_pid": None,
                }
            )
            continue
        timeout_match = TIMEOUT_RE.fullmatch(line)
        if timeout_match is None or not events or events[-1]["timeout_rsync_pid"] is not None:
            raise ValueError("transfer_log_sequence_invalid")
        events[-1]["timeout_rsync_pid"] = int(timeout_match.group("pid"))
    if not events:
        raise ValueError("transfer_log_has_no_attempts")
    return events


def current_transfer(snapshot: dict[str, Any], expected_job_id: str) -> dict[str, Any]:
    matches = [
        record
        for record in snapshot.get("transfer_records") or []
        if (record.get("job") or {}).get("job_id") == expected_job_id
    ]
    if len(matches) != 1:
        raise ValueError("snapshot_current_transfer_count_mismatch")
    return matches[0]


def audit(
    transfer_log_path: Path,
    snapshot_path: Path,
    progress_path: Path,
    transport_path: Path,
    availability_path: Path,
    output: Path,
    expected_timeout_count: int = 3,
    max_runtime_overhead_sec: int = 30,
) -> dict[str, Any]:
    if expected_timeout_count <= 0 or max_runtime_overhead_sec < 0:
        raise ValueError("timeout_audit_bounds_invalid")

    snapshot = load_json(snapshot_path)
    progress = load_json(progress_path)
    transport = load_json(transport_path)
    availability = load_json(availability_path)
    if snapshot.get("snapshot_version") != SNAPSHOT_VERSION:
        raise ValueError("snapshot_version_mismatch")
    if snapshot.get("status") != "captured_read_only_job_liveness":
        raise ValueError("snapshot_status_mismatch")
    if "omac" not in str(snapshot.get("host") or "").casefold():
        raise ValueError("snapshot_host_is_not_omac")
    require_zero_hours(snapshot, "snapshot")

    if progress.get("audit_version") != PROGRESS_VERSION:
        raise ValueError("progress_version_mismatch")
    if progress.get("status") != "verified_retry_progress_with_active_rsync":
        raise ValueError("progress_status_mismatch")
    require_zero_hours(progress, "progress")
    if progress.get("after_snapshot_sha256") != sha256_file(snapshot_path):
        raise ValueError("progress_snapshot_hash_mismatch")
    if progress.get("transfer_completion_verified") is not False:
        raise ValueError("progress_claims_completion")
    if progress.get("operator_intervention_required_now") is not False:
        raise ValueError("progress_requires_intervention")
    if progress.get("safe_next_action") != "continue_observation_without_parallel_launch":
        raise ValueError("progress_safe_action_mismatch")

    controller = snapshot.get("controller") or {}
    controller_job = controller.get("job") or {}
    controller_id = str(progress.get("controller_id") or "")
    controller_pid = int(progress.get("controller_pid") or 0)
    if (
        controller_job.get("controller_id") != controller_id
        or int(controller_job.get("pid") or 0) != controller_pid
        or controller_pid <= 0
    ):
        raise ValueError("snapshot_progress_controller_mismatch")
    job_id = str(progress.get("current_transfer_job_id") or "")
    current = current_transfer(snapshot, job_id)
    job = current.get("job") or {}
    worker_pid = int(job.get("pid") or 0)
    if (
        current.get("pid_live") is not True
        or current.get("process_role") != "transfer_worker"
        or job.get("status") != "running"
        or worker_pid != int(progress.get("current_transfer_pid") or 0)
        or worker_pid <= 0
    ):
        raise ValueError("snapshot_progress_worker_mismatch")

    attempts_completed = int(job.get("attempts_completed") or 0)
    max_attempts = int(job.get("max_attempts") or 0)
    timeout_sec = int(job.get("rsync_timeout_sec") or 0)
    initial_retry_sec = int(job.get("initial_retry_delay_sec") or 0)
    max_retry_sec = int(job.get("max_retry_delay_sec") or 0)
    if attempts_completed != expected_timeout_count:
        raise ValueError("snapshot_completed_attempt_count_mismatch")
    if (
        max_attempts <= attempts_completed
        or timeout_sec <= 0
        or initial_retry_sec <= 0
        or max_retry_sec < initial_retry_sec
        or int(job.get("last_exit_code") or 0) != 12
    ):
        raise ValueError("snapshot_retry_contract_invalid")
    if (
        int(progress.get("attempts_completed_before") or -1) != attempts_completed - 1
        or int(progress.get("attempts_completed_after") or -1) != attempts_completed
        or int(progress.get("attempt_advance") or 0) != 1
        or int(progress.get("max_attempts") or 0) != max_attempts
        or int(progress.get("attempts_remaining_after") or -1)
        != max_attempts - attempts_completed
    ):
        raise ValueError("progress_attempt_counts_mismatch")

    direct_rsync = [
        process
        for process in snapshot.get("relevant_processes") or []
        if process.get("role") == "rsync_descendant"
        and int(process.get("ppid") or 0) == worker_pid
        and not str(process.get("state") or "").startswith("Z")
    ]
    progress_pids = progress.get("active_direct_rsync_child_pids")
    if (
        len(direct_rsync) != 1
        or int(progress.get("active_direct_rsync_child_count") or 0) != 1
        or progress_pids != [int(direct_rsync[0].get("pid") or 0)]
    ):
        raise ValueError("active_direct_rsync_identity_mismatch")
    active_rsync_pid = int(direct_rsync[0]["pid"])

    events = parse_transfer_log(transfer_log_path)
    if len(events) != expected_timeout_count + 1:
        raise ValueError("transfer_log_attempt_count_mismatch")
    expected_attempts = list(range(1, expected_timeout_count + 2))
    if [event["attempt"] for event in events] != expected_attempts:
        raise ValueError("transfer_log_attempt_numbers_not_consecutive")
    if any(event["maximum"] != max_attempts for event in events):
        raise ValueError("transfer_log_retry_budget_mismatch")
    timeout_events = events[:-1]
    if any(event["timeout_rsync_pid"] is None for event in timeout_events):
        raise ValueError("transfer_log_missing_timeout")
    if events[-1]["timeout_rsync_pid"] is not None:
        raise ValueError("active_attempt_already_timed_out")
    timeout_pids = [int(event["timeout_rsync_pid"]) for event in timeout_events]
    if len(set(timeout_pids)) != expected_timeout_count or active_rsync_pid in timeout_pids:
        raise ValueError("transfer_log_rsync_pid_sequence_invalid")
    if parse_timestamp(job.get("started_at"), "job_started_at") != events[0]["started_at"]:
        raise ValueError("job_start_does_not_match_first_attempt")
    snapshot_time = parse_timestamp(snapshot.get("captured_at"), "snapshot")
    if events[-1]["started_at"] >= snapshot_time:
        raise ValueError("active_attempt_not_started_before_snapshot")

    timing_rows = []
    for index, event in enumerate(timeout_events):
        retry_delay = min(initial_retry_sec * (2**index), max_retry_sec)
        start_interval = (events[index + 1]["started_at"] - event["started_at"]).total_seconds()
        estimated_runtime = start_interval - retry_delay
        if not timeout_sec <= estimated_runtime <= timeout_sec + max_runtime_overhead_sec:
            raise ValueError(f"attempt_{event['attempt']}_runtime_outside_timeout_bound")
        timing_rows.append(
            {
                "attempt": event["attempt"],
                "started_at": event["started_at"].isoformat(),
                "timeout_rsync_pid": event["timeout_rsync_pid"],
                "next_attempt_started_at": events[index + 1]["started_at"].isoformat(),
                "start_to_start_interval_sec": start_interval,
                "retry_delay_sec": retry_delay,
                "estimated_active_runtime_sec": estimated_runtime,
                "configured_timeout_sec": timeout_sec,
                "runtime_overhead_sec": estimated_runtime - timeout_sec,
            }
        )

    if transport.get("audit_version") != TRANSPORT_VERSION:
        raise ValueError("transport_version_mismatch")
    if (
        transport.get("status")
        != "verified_established_idle_wait_upstream_of_omac_payload_write"
    ):
        raise ValueError("transport_status_mismatch")
    require_zero_hours(transport, "transport")
    sampled_attempt = int(transport.get("active_attempt_number") or 0)
    if (
        sampled_attempt != expected_timeout_count
        or int(transport.get("attempts_completed") or -1) != sampled_attempt - 1
        or int(transport.get("max_attempts") or 0) != max_attempts
        or int(transport.get("worker_pid") or 0) != worker_pid
        or int(transport.get("rsync_pid") or 0)
        != int(timeout_events[sampled_attempt - 1]["timeout_rsync_pid"])
    ):
        raise ValueError("transport_timeout_identity_mismatch")
    if (
        transport.get("root_cause_status") != "not_identified"
        or transport.get("transfer_completion_verified") is not False
        or transport.get("remote_state_changed_by_audit") is not False
        or int(transport.get("socket_receive_queue_bytes") or 0) != 0
        or int(transport.get("socket_send_queue_bytes") or 0) != 0
        or int(transport.get("open_destination_payload_regular_file_count") or 0) != 0
    ):
        raise ValueError("transport_fail_closed_contract_mismatch")
    transport_before = parse_timestamp(
        (transport.get("before_probe") or {}).get("captured_at"), "transport_before"
    )
    transport_after = parse_timestamp(
        (transport.get("after_probe") or {}).get("captured_at"), "transport_after"
    )
    sampled_start = events[sampled_attempt - 1]["started_at"]
    sampled_next_start = events[sampled_attempt]["started_at"]
    if not sampled_start < transport_before < transport_after < sampled_next_start:
        raise ValueError("transport_probe_not_within_sampled_attempt")

    if availability.get("audit_version") != AVAILABILITY_VERSION:
        raise ValueError("availability_version_mismatch")
    if (
        availability.get("status") != "verified_long_running_host_availability"
        or availability.get("week_scale_job_ready") is not True
        or availability.get("guard_spans_lookback") is not True
        or availability.get("sleep_log_lookback_coverage_verified") is not True
        or int(availability.get("recent_ac_sleep_event_count") or 0) != 0
        or int(availability.get("recent_ac_sleep_duration_sec") or 0) != 0
        or availability.get("operator_intervention_required_now") is not False
        or availability.get("remote_state_changed_by_audit") is not False
    ):
        raise ValueError("availability_fail_closed_contract_mismatch")
    require_zero_hours(availability, "availability")
    if (
        availability.get("guard_controller_id") != controller_id
        or int(availability.get("guard_controller_pid") or 0) != controller_pid
    ):
        raise ValueError("availability_controller_identity_mismatch")
    guard_started = parse_timestamp(availability.get("guard_captured_at"), "guard")
    availability_time = parse_timestamp(availability.get("captured_at"), "availability")
    lookback_start = availability_time - timedelta(
        hours=float(availability.get("lookback_hours") or 0.0)
    )
    if (
        guard_started > events[0]["started_at"]
        or lookback_start > events[0]["started_at"]
        or availability_time < snapshot_time
    ):
        raise ValueError("availability_window_does_not_cover_timeout_series")

    result = {
        "audit_version": AUDIT_VERSION,
        "status": "verified_three_consecutive_guarded_rsync_poll_timeouts",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "inputs": {
            "transfer_log": source_record(transfer_log_path),
            "snapshot": source_record(snapshot_path),
            "progress_audit": source_record(progress_path),
            "transport_audit": source_record(transport_path),
            "availability_audit": source_record(availability_path),
        },
        "host": snapshot.get("host"),
        "controller_id": controller_id,
        "controller_pid": controller_pid,
        "current_transfer_job_id": job_id,
        "current_transfer_pid": worker_pid,
        "configured_rsync_timeout_sec": timeout_sec,
        "timeout_event_count": expected_timeout_count,
        "timeout_attempts": timing_rows,
        "active_attempt_number": expected_timeout_count + 1,
        "active_attempt_started_at": events[-1]["started_at"].isoformat(),
        "active_direct_rsync_pid": active_rsync_pid,
        "attempts_completed": attempts_completed,
        "max_attempts": max_attempts,
        "attempts_remaining": max_attempts - attempts_completed,
        "retry_delay_sequence_sec": [row["retry_delay_sec"] for row in timing_rows],
        "estimated_active_runtime_sequence_sec": [
            row["estimated_active_runtime_sec"] for row in timing_rows
        ],
        "system_sleep_event_observed_during_series": False,
        "guard_covers_full_timeout_series": True,
        "transport_localized_attempt_number": sampled_attempt,
        "transport_localization": transport.get("localized_wait"),
        "root_cause_status": "not_identified",
        "root_cause_not_distinguished_between": transport.get(
            "root_cause_not_distinguished_between"
        ),
        "diagnosis": (
            "Three consecutive rsync attempts ended with poll timeouts after bounded inferred "
            "active runtimes near the configured inactivity timeout. The controller-bound guard "
            "and no-sleep lookback cover the full series. A bounded attempt-3 transport probe "
            "localized that observed wait before OMAC payload writing, but the evidence does not "
            "distinguish k2 sender/source-storage responsiveness from network-path responsiveness."
        ),
        "transfer_completion_verified": False,
        "operator_intervention_required_now": False,
        "safe_next_action": "continue_existing_transfer_without_parallel_launch",
        "remote_state_changed_by_audit": False,
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.tmp")
    temporary.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(output)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--transfer-log", type=Path, required=True)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--progress-audit", type=Path, required=True)
    parser.add_argument("--transport-audit", type=Path, required=True)
    parser.add_argument("--availability-audit", type=Path, required=True)
    parser.add_argument("--expected-timeout-count", type=int, default=3)
    parser.add_argument("--max-runtime-overhead-sec", type=int, default=30)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(
        args.transfer_log,
        args.snapshot,
        args.progress_audit,
        args.transport_audit,
        args.availability_audit,
        args.output,
        args.expected_timeout_count,
        args.max_runtime_overhead_sec,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
