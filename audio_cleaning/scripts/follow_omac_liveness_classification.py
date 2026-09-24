#!/usr/bin/env python3
"""Run one hash-pinned strict auditor after local liveness classification."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


RUNNER_VERSION = "omac_liveness_strict_audit_follower_v1"
UPSTREAM_VERSION = "omac_liveness_watch_follower_v1"
CLASSIFICATION_VERSION = "remote_job_liveness_transition_classification_v1"
POLICY_VERSION = "omac_liveness_strict_audit_policy_v1"
LOCKED_EXIT_CODE = 73
TRANSIENT_EXIT_CODE = 75
OUTPUT_LIMIT = 4096
ZERO_HOUR_FIELDS = ("candidate_audio_hours", "counted_hours", "final_accepted_hours")
WAITING_UPSTREAM_STATUSES = {
    "waiting_for_watch",
    "classification_in_progress",
    "interrupted",
}
TERMINAL_UPSTREAM_STATUSES = {
    "watch_terminal_without_capture",
    "wait_deadline_exhausted",
    "fatal_follower_failure",
    "classifier_timeout",
}
EXPECTED_AUDITORS = {
    "same_worker_attempt_progress": {
        "filename": "audit_remote_job_liveness_progress.py",
        "audit_version": "remote_job_liveness_progress_audit_v1",
        "success_status": "verified_retry_progress_with_active_rsync",
    },
    "same_worker_same_attempt_continuity": {
        "filename": "audit_remote_job_liveness_continuity.py",
        "audit_version": "remote_job_liveness_continuity_audit_v1",
        "success_status": "verified_same_attempt_rsync_continuity",
    },
    "same_worker_point_liveness": {
        "filename": "audit_remote_job_liveness.py",
        "audit_version": "remote_job_liveness_audit_v1",
        "success_status": "verified_live_transfer_with_stale_superseded_records",
    },
    "same_phase_retry_rollover": {
        "filename": "audit_remote_job_liveness_rollover.py",
        "audit_version": "remote_job_liveness_rollover_audit_v1",
        "success_status": "verified_serialized_transfer_rollover",
    },
    "phase_transition": {
        "filename": "audit_remote_job_liveness_phase_transition.py",
        "audit_version": "remote_job_liveness_phase_transition_audit_v1",
        "success_status": "verified_serialized_transfer_phase_transition",
    },
    "terminal_transfer_completion": {
        "filename": "audit_remote_job_liveness_completion.py",
        "audit_version": "remote_job_liveness_completion_audit_v1",
        "success_status": "verified_serialized_transfer_completion",
    },
}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def format_time(value: datetime | None = None) -> str:
    return (value or utc_now()).isoformat()


def parse_time(value: Any, label: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError) as error:
        raise ValueError(f"{label} timestamp is invalid") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{label} timestamp is not timezone-aware")
    return parsed


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def object_hash(value: dict[str, Any]) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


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


def require_zero_hours(value: dict[str, Any], label: str) -> None:
    for field in ZERO_HOUR_FIELDS:
        if field not in value or float(value[field]) != 0.0:
            raise ValueError(f"{label} {field} must be present and zero")


def require_sha256(value: Any, label: str) -> str:
    text = str(value or "")
    if len(text) != 64 or any(character not in "0123456789abcdef" for character in text):
        raise ValueError(f"{label} must be a lowercase SHA-256")
    return text


def validate_policy(
    policy_path: Path,
    expected_policy_sha256: str,
    auditor_directory: Path,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    if sha256_file(policy_path) != expected_policy_sha256:
        raise ValueError("strict-audit policy hash mismatch")
    policy = load_json_object(policy_path)
    if policy.get("policy_version") != POLICY_VERSION:
        raise ValueError("strict-audit policy version mismatch")
    require_zero_hours(policy, "strict-audit policy")
    if policy.get("checkpoint_promotion_authorized") is not False:
        raise ValueError("strict-audit policy authorizes checkpoint promotion")
    if not policy.get("expected_controller_id"):
        raise ValueError("strict-audit policy controller ID is missing")
    stale = policy.get("expected_stale_running_records")
    if isinstance(stale, bool) or not isinstance(stale, int) or stale < 0:
        raise ValueError("strict-audit policy stale-record count is invalid")
    minimum_advance = policy.get("minimum_attempt_advance")
    if (
        isinstance(minimum_advance, bool)
        or not isinstance(minimum_advance, int)
        or minimum_advance <= 0
    ):
        raise ValueError("strict-audit policy minimum attempt advance is invalid")
    ceilings = policy.get("time_ceilings_sec") or {}
    for field in (
        "max_observation_gap",
        "max_current_activity_age",
        "max_dependent_heartbeat_age",
    ):
        if float(ceilings.get(field) or 0.0) <= 0:
            raise ValueError(f"strict-audit policy {field} is invalid")

    phase = policy.get("phase_transition") or {}
    completion = policy.get("terminal_completion") or {}
    if phase.get("before_phase") != "v1" or phase.get("after_phase") != "v2":
        raise ValueError("strict-audit policy phase transition is not v1 to v2")
    if completion.get("expected_final_phase") != "v2":
        raise ValueError("strict-audit policy final phase is not v2")
    first_hash = require_sha256(
        completion.get("first_manifest_sha256"), "first manifest hash"
    )
    final_hash = require_sha256(
        completion.get("final_manifest_sha256"), "final manifest hash"
    )
    if first_hash == final_hash:
        raise ValueError("strict-audit policy manifest hashes are not distinct")
    if (
        phase.get("before_manifest_sha256") != first_hash
        or phase.get("after_manifest_sha256") != final_hash
    ):
        raise ValueError("strict-audit policy phase and completion manifests differ")

    configured = policy.get("auditors") or {}
    if set(configured) != set(EXPECTED_AUDITORS):
        raise ValueError("strict-audit policy auditor set mismatch")
    auditor_records: dict[str, dict[str, Any]] = {}
    for transition_kind, expected in EXPECTED_AUDITORS.items():
        record = configured.get(transition_kind) or {}
        for field in ("filename", "audit_version", "success_status"):
            if record.get(field) != expected[field]:
                raise ValueError(
                    f"strict-audit policy {transition_kind} {field} mismatch"
                )
        filename = str(record["filename"])
        if Path(filename).name != filename:
            raise ValueError("strict-audit policy auditor filename is not a basename")
        path = (auditor_directory / filename).resolve(strict=True)
        if not path.is_file():
            raise ValueError(f"strict auditor source is not a file: {filename}")
        expected_hash = require_sha256(
            record.get("sha256"), f"{transition_kind} auditor hash"
        )
        if sha256_file(path) != expected_hash:
            raise ValueError(f"strict auditor source hash mismatch: {filename}")
        auditor_records[transition_kind] = {**record, "path": path}
    return policy, auditor_records


def base_state(configuration: dict[str, Any], config_sha256: str) -> dict[str, Any]:
    started = utc_now()
    return {
        "runner_version": RUNNER_VERSION,
        "status": "waiting_for_classification",
        "started_at": format_time(started),
        "deadline_at": format_time(
            started + timedelta(seconds=float(configuration["max_wait_sec"]))
        ),
        "updated_at": format_time(started),
        "configuration": configuration,
        "configuration_sha256": config_sha256,
        "operator_intervention_required_now": False,
        "safe_next_action": "wait_for_local_classification_state",
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "checkpoint_promotion_authorized": False,
        "counting_rule": (
            "Running one local strict liveness auditor does not refresh a checkpoint, "
            "establish corpus eligibility, or count accepted hours."
        ),
    }


def update_state(state: dict[str, Any], **changes: Any) -> dict[str, Any]:
    result = dict(state)
    result.update(changes)
    result["updated_at"] = format_time()
    return result


def validate_existing_state(
    state: dict[str, Any], configuration: dict[str, Any], config_sha256: str
) -> None:
    if state.get("runner_version") != RUNNER_VERSION:
        raise ValueError("strict-audit follower state version mismatch")
    require_zero_hours(state, "strict-audit follower state")
    if state.get("checkpoint_promotion_authorized") is not False:
        raise ValueError("strict-audit follower state authorizes checkpoint promotion")
    if state.get("configuration") != configuration:
        raise ValueError("strict-audit follower configuration changed; use a new state path")
    if state.get("configuration_sha256") != config_sha256:
        raise ValueError("strict-audit follower configuration hash mismatch")
    parse_time(state.get("deadline_at"), "strict-audit follower deadline")


def validate_upstream_state(
    state: dict[str, Any], expected_configuration_sha256: str
) -> str:
    if state.get("follower_version") != UPSTREAM_VERSION:
        raise ValueError("classification follower version mismatch")
    require_zero_hours(state, "classification follower state")
    if state.get("configuration_sha256") != expected_configuration_sha256:
        raise ValueError("classification follower configuration hash mismatch")
    status = str(state.get("status") or "")
    allowed = WAITING_UPSTREAM_STATUSES | TERMINAL_UPSTREAM_STATUSES | {
        "classification_succeeded"
    }
    if status not in allowed:
        raise ValueError("classification follower status is unknown")
    return status


def validate_classification(
    upstream: dict[str, Any], policy: dict[str, Any]
) -> tuple[dict[str, Any], Path, Path, Path]:
    record = upstream.get("classification") or {}
    classification_path = Path(str(record.get("path") or "")).resolve(strict=True)
    digest = sha256_file(classification_path)
    if digest != record.get("sha256"):
        raise ValueError("classification hash differs from follower state")
    classification = load_json_object(classification_path)
    if classification.get("classification_version") != CLASSIFICATION_VERSION:
        raise ValueError("classification version mismatch")
    if classification.get("status") != "classified_transition_candidate_strict_audit_required":
        raise ValueError("classification status mismatch")
    if classification.get("strict_audit_required") is not True:
        raise ValueError("classification does not require a strict audit")
    if classification.get("checkpoint_promotion_authorized") is not False:
        raise ValueError("classification authorizes checkpoint promotion")
    require_zero_hours(classification, "classification")
    if classification.get("controller_id") != policy.get("expected_controller_id"):
        raise ValueError("classification controller ID mismatch")
    transition_kind = str(classification.get("transition_kind") or "")
    if transition_kind not in EXPECTED_AUDITORS:
        raise ValueError("classification transition kind is unsupported")
    expected_filename = EXPECTED_AUDITORS[transition_kind]["filename"]
    if classification.get("recommended_auditor") != expected_filename:
        raise ValueError("classification recommended auditor mismatch")
    if record.get("transition_kind") != transition_kind:
        raise ValueError("classification transition kind differs from follower state")
    if record.get("recommended_auditor") != expected_filename:
        raise ValueError("classification auditor differs from follower state")
    if record.get("strict_audit_required") is not True:
        raise ValueError("classification follower does not require strict audit")
    if record.get("checkpoint_promotion_authorized") is not False:
        raise ValueError("classification follower authorizes checkpoint promotion")

    ceilings = policy["time_ceilings_sec"]
    gap = float(classification.get("observation_gap_sec") or 0.0)
    if gap <= 0 or gap > float(ceilings["max_observation_gap"]):
        raise ValueError("classification observation gap exceeds policy")
    before = Path(str(classification.get("before_snapshot") or "")).resolve(strict=True)
    after = Path(str(classification.get("after_snapshot") or "")).resolve(strict=True)
    if before == after:
        raise ValueError("classification snapshots are identical")
    for path, field in (
        (before, "before_snapshot_sha256"),
        (after, "after_snapshot_sha256"),
    ):
        if path.name != "snapshot.json" or not path.parent.name.startswith(
            "omac_job_liveness_"
        ):
            raise ValueError("classification snapshot path has invalid layout")
        if sha256_file(path) != classification.get(field):
            raise ValueError(f"classification {field} mismatch")

    details = classification.get("transition_details") or {}
    if transition_kind == "phase_transition":
        phase = policy["phase_transition"]
        if (
            details.get("before_phase") != phase["before_phase"]
            or details.get("after_phase") != phase["after_phase"]
        ):
            raise ValueError("classification phase transition differs from policy")
    if transition_kind == "terminal_transfer_completion":
        completion = policy["terminal_completion"]
        if (
            details.get("before_phase") != completion["expected_final_phase"]
            or details.get("after_phase") != "complete"
        ):
            raise ValueError("classification terminal transition differs from policy")
    return classification, classification_path, before, after


def auditor_command(
    transition_kind: str,
    auditor: Path,
    policy: dict[str, Any],
    before: Path,
    after: Path,
    output: Path,
) -> list[str]:
    controller = str(policy["expected_controller_id"])
    stale = str(policy["expected_stale_running_records"])
    ceilings = policy["time_ceilings_sec"]
    current_age = str(ceilings["max_current_activity_age"])
    heartbeat_age = str(ceilings["max_dependent_heartbeat_age"])
    command = [sys.executable, str(auditor)]
    if transition_kind == "same_worker_point_liveness":
        command.extend(
            [
                "--snapshot",
                str(after),
                "--expected-controller-id",
                controller,
                "--expected-stale-running-records",
                stale,
                "--max-current-activity-age-sec",
                current_age,
                "--max-dependent-heartbeat-age-sec",
                heartbeat_age,
            ]
        )
    else:
        command.extend(
            [
                "--before-snapshot",
                str(before),
                "--after-snapshot",
                str(after),
                "--expected-controller-id",
                controller,
            ]
        )
        if transition_kind == "phase_transition":
            phase = policy["phase_transition"]
            command.extend(
                [
                    "--expected-before-phase",
                    str(phase["before_phase"]),
                    "--expected-after-phase",
                    str(phase["after_phase"]),
                    "--expected-before-manifest-sha256",
                    str(phase["before_manifest_sha256"]),
                    "--expected-after-manifest-sha256",
                    str(phase["after_manifest_sha256"]),
                ]
            )
        elif transition_kind == "terminal_transfer_completion":
            completion = policy["terminal_completion"]
            command.extend(
                [
                    "--expected-final-phase",
                    str(completion["expected_final_phase"]),
                    "--expected-first-manifest-sha256",
                    str(completion["first_manifest_sha256"]),
                    "--expected-final-manifest-sha256",
                    str(completion["final_manifest_sha256"]),
                ]
            )
        command.extend(["--expected-stale-running-records", stale])
        if transition_kind == "same_worker_attempt_progress":
            command.extend(
                ["--minimum-attempt-advance", str(policy["minimum_attempt_advance"])]
            )
        command.extend(
            [
                "--max-observation-gap-sec",
                str(ceilings["max_observation_gap"]),
                "--max-current-activity-age-sec",
                current_age,
                "--max-dependent-heartbeat-age-sec",
                heartbeat_age,
            ]
        )
    command.extend(["--output", str(output)])
    return command


class SignalController:
    def __init__(self) -> None:
        self.signum: int | None = None
        self.child: subprocess.Popen[str] | None = None
        self.event = threading.Event()

    def handle(self, signum: int, _frame: Any) -> None:
        if self.signum is None:
            self.signum = signum
        self.event.set()
        child = self.child
        if child is not None and child.poll() is None:
            try:
                child.send_signal(signum)
            except ProcessLookupError:
                pass


def run_auditor(
    command: list[str], timeout_sec: float, controller: SignalController
) -> tuple[int, str, str, bool]:
    if controller.signum is not None:
        return -controller.signum, "", "", False
    child = subprocess.Popen(
        command,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    controller.child = child
    if controller.signum is not None and child.poll() is None:
        try:
            child.send_signal(controller.signum)
        except ProcessLookupError:
            pass
    timed_out = False
    try:
        try:
            stdout, stderr = child.communicate(timeout=timeout_sec)
        except subprocess.TimeoutExpired:
            timed_out = True
            child.terminate()
            try:
                stdout, stderr = child.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                stdout, stderr = child.communicate()
    finally:
        controller.child = None
    return child.returncode, stdout, stderr, timed_out


def validate_audit_output(
    output: Path,
    transition_kind: str,
    auditor_record: dict[str, Any],
    classification: dict[str, Any],
    before: Path,
    after: Path,
) -> dict[str, Any]:
    audit = load_json_object(output)
    if audit.get("audit_version") != auditor_record.get("audit_version"):
        raise ValueError("strict audit version mismatch")
    if audit.get("status") != auditor_record.get("success_status"):
        raise ValueError("strict audit success status mismatch")
    require_zero_hours(audit, "strict audit")
    promotion = audit.get("checkpoint_promotion_authorized")
    if promotion is not None and promotion is not False:
        raise ValueError("strict audit authorizes checkpoint promotion")
    if audit.get("controller_id") != classification.get("controller_id"):
        raise ValueError("strict audit controller ID mismatch")
    if transition_kind == "same_worker_point_liveness":
        if (
            audit.get("snapshot") != str(after)
            or audit.get("snapshot_sha256") != classification.get("after_snapshot_sha256")
        ):
            raise ValueError("strict point-liveness audit snapshot mismatch")
    else:
        expected = {
            "before_snapshot": str(before),
            "before_snapshot_sha256": classification.get("before_snapshot_sha256"),
            "after_snapshot": str(after),
            "after_snapshot_sha256": classification.get("after_snapshot_sha256"),
        }
        for field, value in expected.items():
            if audit.get(field) != value:
                raise ValueError(f"strict audit {field} mismatch")
    completion = transition_kind == "terminal_transfer_completion"
    if bool(audit.get("full_transfer_completion_verified")) != completion:
        raise ValueError("strict audit completion flag mismatch")
    return audit


def bounded(value: str) -> str:
    return value[-OUTPUT_LIMIT:]


def terminal_return_code(state: dict[str, Any]) -> int | None:
    status = state.get("status")
    if status == "strict_audit_succeeded":
        audit = state.get("strict_audit") or {}
        path = Path(str(audit.get("path") or "")).resolve(strict=True)
        if sha256_file(path) != audit.get("sha256"):
            raise ValueError("successful strict audit hash changed")
        print(f"strict_audit={path}")
        return 0
    if status in {"upstream_terminal_without_classification", "wait_deadline_exhausted"}:
        return int(state.get("last_exit_code") or TRANSIENT_EXIT_CODE)
    if status in {"fatal_follower_failure", "strict_auditor_timeout"}:
        code = int(state.get("last_exit_code") or 1)
        return code if 0 < code < 128 else 1
    return None


def run(args: argparse.Namespace) -> int:
    upstream_state_path = args.classification_follower_state.resolve()
    policy_path = args.policy.resolve(strict=True)
    auditor_directory = args.auditor_directory.resolve(strict=True)
    output = args.output.resolve()
    state_path = args.state.resolve()
    if args.poll_interval_sec <= 0 or args.max_wait_sec <= 0 or args.auditor_timeout_sec <= 0:
        raise ValueError("poll interval, max wait, and auditor timeout must be positive")
    if len({upstream_state_path, output, state_path}) != 3:
        raise ValueError("upstream state, output, and follower state paths must differ")
    expected_policy_hash = require_sha256(
        args.expected_policy_sha256, "expected policy hash"
    )
    validate_policy(policy_path, expected_policy_hash, auditor_directory)
    configuration = {
        "classification_follower_state": str(upstream_state_path),
        "expected_classification_follower_configuration_sha256": (
            args.expected_classification_follower_configuration_sha256
        ),
        "policy": str(policy_path),
        "expected_policy_sha256": expected_policy_hash,
        "auditor_directory": str(auditor_directory),
        "output": str(output),
        "poll_interval_sec": args.poll_interval_sec,
        "max_wait_sec": args.max_wait_sec,
        "auditor_timeout_sec": args.auditor_timeout_sec,
    }
    config_sha256 = object_hash(configuration)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = state_path.with_suffix(state_path.suffix + ".lock")
    lock_handle = lock_path.open("a+", encoding="utf-8")
    try:
        try:
            fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(f"strict-audit follower state is already locked: {state_path}", file=sys.stderr)
            return LOCKED_EXIT_CODE

        if state_path.exists():
            state = load_json_object(state_path)
            validate_existing_state(state, configuration, config_sha256)
        else:
            state = base_state(configuration, config_sha256)
            write_json_atomic(state_path, state)
        terminal = terminal_return_code(state)
        if terminal is not None:
            return terminal
        if output.exists():
            state = update_state(
                state,
                status="fatal_follower_failure",
                last_exit_code=2,
                failure="strict audit output already exists",
                operator_intervention_required_now=True,
                safe_next_action="inspect_existing_strict_audit_output",
            )
            write_json_atomic(state_path, state)
            return 2

        deadline = parse_time(state["deadline_at"], "strict-audit follower deadline")
        controller = SignalController()
        previous_handlers = {}
        for signum in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
            previous_handlers[signum] = signal.signal(signum, controller.handle)
        try:
            while True:
                if controller.signum is not None:
                    output.unlink(missing_ok=True)
                    state = update_state(
                        state,
                        status="interrupted",
                        interruption_signal=controller.signum,
                        operator_intervention_required_now=False,
                        safe_next_action="resume_same_strict_audit_follower_state",
                    )
                    write_json_atomic(state_path, state)
                    return 128 + controller.signum
                if utc_now() >= deadline:
                    state = update_state(
                        state,
                        status="wait_deadline_exhausted",
                        last_exit_code=TRANSIENT_EXIT_CODE,
                        operator_intervention_required_now=True,
                        safe_next_action="inspect_classification_follower_then_start_a_new_state",
                    )
                    write_json_atomic(state_path, state)
                    return TRANSIENT_EXIT_CODE
                try:
                    upstream = load_json_object(upstream_state_path)
                    upstream_status = validate_upstream_state(
                        upstream,
                        args.expected_classification_follower_configuration_sha256,
                    )
                except (OSError, ValueError, json.JSONDecodeError) as error:
                    state = update_state(
                        state,
                        status="fatal_follower_failure",
                        last_exit_code=2,
                        failure=str(error),
                        operator_intervention_required_now=True,
                        safe_next_action="inspect_invalid_classification_follower_state",
                    )
                    write_json_atomic(state_path, state)
                    return 2
                state = update_state(
                    state,
                    status="waiting_for_classification",
                    observed_upstream_status=upstream_status,
                    observed_upstream_updated_at=upstream.get("updated_at"),
                    operator_intervention_required_now=False,
                    safe_next_action="wait_for_local_classification_state",
                )
                write_json_atomic(state_path, state)
                if upstream_status in TERMINAL_UPSTREAM_STATUSES:
                    code = int(upstream.get("last_exit_code") or TRANSIENT_EXIT_CODE)
                    state = update_state(
                        state,
                        status="upstream_terminal_without_classification",
                        last_exit_code=code,
                        operator_intervention_required_now=True,
                        safe_next_action="inspect_terminal_classification_follower_state",
                    )
                    write_json_atomic(state_path, state)
                    return code if 0 < code < 128 else 1
                if upstream_status != "classification_succeeded":
                    controller.event.wait(args.poll_interval_sec)
                    continue

                try:
                    policy, auditors = validate_policy(
                        policy_path, expected_policy_hash, auditor_directory
                    )
                    classification, classification_path, before, after = (
                        validate_classification(upstream, policy)
                    )
                except (OSError, ValueError, json.JSONDecodeError) as error:
                    state = update_state(
                        state,
                        status="fatal_follower_failure",
                        last_exit_code=2,
                        failure=str(error),
                        operator_intervention_required_now=True,
                        safe_next_action="inspect_invalid_classification_or_pinned_policy",
                    )
                    write_json_atomic(state_path, state)
                    return 2
                transition_kind = str(classification["transition_kind"])
                auditor_record = auditors[transition_kind]
                state = update_state(
                    state,
                    status="strict_audit_in_progress",
                    classification_path=str(classification_path),
                    classification_sha256=sha256_file(classification_path),
                    transition_kind=transition_kind,
                    auditor_path=str(auditor_record["path"]),
                    auditor_sha256=auditor_record["sha256"],
                    operator_intervention_required_now=False,
                    safe_next_action="wait_for_bounded_local_strict_audit",
                )
                write_json_atomic(state_path, state)
                try:
                    policy, auditors = validate_policy(
                        policy_path, expected_policy_hash, auditor_directory
                    )
                    auditor_record = auditors[transition_kind]
                    command = auditor_command(
                        transition_kind,
                        auditor_record["path"],
                        policy,
                        before,
                        after,
                        output,
                    )
                except (OSError, ValueError, json.JSONDecodeError) as error:
                    state = update_state(
                        state,
                        status="fatal_follower_failure",
                        last_exit_code=2,
                        failure=str(error),
                        operator_intervention_required_now=True,
                        safe_next_action="restore_pinned_policy_and_auditor_sources",
                    )
                    write_json_atomic(state_path, state)
                    return 2
                returncode, stdout, stderr, timed_out = run_auditor(
                    command, args.auditor_timeout_sec, controller
                )
                common = {
                    "strict_auditor_exit_code": returncode,
                    "strict_auditor_stdout_tail": bounded(stdout),
                    "strict_auditor_stderr_tail": bounded(stderr),
                }
                if controller.signum is not None:
                    output.unlink(missing_ok=True)
                    state = update_state(
                        state,
                        **common,
                        status="interrupted",
                        interruption_signal=controller.signum,
                        operator_intervention_required_now=False,
                        safe_next_action="resume_same_strict_audit_follower_state",
                    )
                    write_json_atomic(state_path, state)
                    return 128 + controller.signum
                if timed_out:
                    output.unlink(missing_ok=True)
                    state = update_state(
                        state,
                        **common,
                        status="strict_auditor_timeout",
                        last_exit_code=124,
                        operator_intervention_required_now=True,
                        safe_next_action="inspect_local_strict_auditor_supervision",
                    )
                    write_json_atomic(state_path, state)
                    return 124
                if returncode != 0:
                    output.unlink(missing_ok=True)
                    code = returncode if 0 < returncode < 128 else 1
                    state = update_state(
                        state,
                        **common,
                        status="fatal_follower_failure",
                        last_exit_code=code,
                        operator_intervention_required_now=True,
                        safe_next_action="inspect_strict_auditor_policy_failure",
                    )
                    write_json_atomic(state_path, state)
                    return code
                try:
                    audit = validate_audit_output(
                        output,
                        transition_kind,
                        auditor_record,
                        classification,
                        before,
                        after,
                    )
                except (OSError, ValueError, json.JSONDecodeError) as error:
                    output.unlink(missing_ok=True)
                    state = update_state(
                        state,
                        **common,
                        status="fatal_follower_failure",
                        last_exit_code=2,
                        failure=str(error),
                        operator_intervention_required_now=True,
                        safe_next_action="inspect_invalid_strict_audit_output",
                    )
                    write_json_atomic(state_path, state)
                    return 2
                completion = transition_kind == "terminal_transfer_completion"
                state = update_state(
                    state,
                    **common,
                    status="strict_audit_succeeded",
                    strict_audit={
                        "path": str(output),
                        "sha256": sha256_file(output),
                        "audit_version": audit["audit_version"],
                        "audit_status": audit["status"],
                        "transition_kind": transition_kind,
                        "full_transfer_completion_verified": completion,
                        "checkpoint_promotion_authorized": False,
                    },
                    operator_intervention_required_now=bool(
                        audit.get("operator_intervention_required_now")
                    ),
                    safe_next_action=(
                        "review_strict_completion_audit_before_checkpoint_refresh"
                        if completion
                        else "review_strict_liveness_audit_then_start_a_new_observation_state"
                    ),
                )
                write_json_atomic(state_path, state)
                print(f"strict_audit={output}")
                return 0
        finally:
            for signum, handler in previous_handlers.items():
                signal.signal(signum, handler)
    finally:
        lock_handle.close()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    repo_root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser()
    parser.add_argument("--classification-follower-state", type=Path, required=True)
    parser.add_argument(
        "--expected-classification-follower-configuration-sha256", required=True
    )
    parser.add_argument(
        "--policy",
        type=Path,
        default=repo_root
        / "audio_cleaning"
        / "sources"
        / "omac_liveness_strict_audit_policy_v1.json",
    )
    parser.add_argument("--expected-policy-sha256", required=True)
    parser.add_argument(
        "--auditor-directory",
        type=Path,
        default=Path(__file__).resolve().parent,
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--poll-interval-sec", type=float, default=60.0)
    parser.add_argument("--max-wait-sec", type=float, default=691200.0)
    parser.add_argument("--auditor-timeout-sec", type=float, default=30.0)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    try:
        return run(parse_args(argv))
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"OMAC strict-audit follower failed: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
