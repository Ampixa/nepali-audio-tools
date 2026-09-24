#!/usr/bin/env python3
"""Follow a local OMAC watch state and classify one successful capture."""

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


FOLLOWER_VERSION = "omac_liveness_watch_follower_v1"
WATCH_VERSION = "omac_job_liveness_watch_v1"
CLASSIFICATION_VERSION = "remote_job_liveness_transition_classification_v1"
LOCKED_EXIT_CODE = 73
TRANSIENT_EXIT_CODE = 75
OUTPUT_LIMIT = 4096
ZERO_HOUR_FIELDS = ("candidate_audio_hours", "counted_hours", "final_accepted_hours")
WAITING_WATCH_STATUSES = {
    "ready",
    "capture_in_progress",
    "waiting_to_retry",
    "interrupted",
}
TERMINAL_WATCH_STATUSES = {
    "attempts_exhausted",
    "fatal_capture_failure",
    "capture_timeout",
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


def base_state(configuration: dict[str, Any], config_sha256: str) -> dict[str, Any]:
    started = utc_now()
    return {
        "follower_version": FOLLOWER_VERSION,
        "status": "waiting_for_watch",
        "started_at": format_time(started),
        "deadline_at": format_time(
            started + timedelta(seconds=float(configuration["max_wait_sec"]))
        ),
        "updated_at": format_time(started),
        "configuration": configuration,
        "configuration_sha256": config_sha256,
        "operator_intervention_required_now": False,
        "safe_next_action": "wait_for_local_watch_state",
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "Following local state and classifying a snapshot do not verify a remote "
            "transition, authorize checkpoint promotion, or count accepted hours."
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
    if state.get("follower_version") != FOLLOWER_VERSION:
        raise ValueError("follower state version mismatch")
    require_zero_hours(state, "follower state")
    if state.get("configuration") != configuration:
        raise ValueError("follower configuration changed; use a new state path")
    if state.get("configuration_sha256") != config_sha256:
        raise ValueError("follower configuration hash mismatch")
    parse_time(state.get("deadline_at"), "follower deadline")


def validate_watch_state(
    value: dict[str, Any], expected_configuration_sha256: str
) -> str:
    if value.get("watch_version") != WATCH_VERSION:
        raise ValueError("watch state version mismatch")
    require_zero_hours(value, "watch state")
    if value.get("configuration_sha256") != expected_configuration_sha256:
        raise ValueError("watch configuration hash mismatch")
    status = str(value.get("status") or "")
    if status not in WAITING_WATCH_STATUSES | TERMINAL_WATCH_STATUSES | {
        "capture_succeeded"
    }:
        raise ValueError("watch state status is unknown")
    attempts = value.get("attempts_completed")
    if isinstance(attempts, bool) or not isinstance(attempts, int) or attempts < 0:
        raise ValueError("watch attempts_completed is invalid")
    return status


def validate_snapshot_from_watch(value: dict[str, Any]) -> dict[str, Any]:
    snapshot_record = value.get("snapshot")
    if not isinstance(snapshot_record, dict):
        raise ValueError("successful watch state has no snapshot record")
    path = Path(str(snapshot_record.get("path") or "")).resolve(strict=True)
    if path.name != "snapshot.json" or not path.parent.name.startswith(
        "omac_job_liveness_"
    ):
        raise ValueError("watch snapshot path does not use the atomic capture layout")
    digest = sha256_file(path)
    if digest != snapshot_record.get("sha256"):
        raise ValueError("watch snapshot hash mismatch")
    snapshot = load_json_object(path)
    if snapshot.get("snapshot_version") != "remote_job_liveness_snapshot_v1":
        raise ValueError("watch snapshot version mismatch")
    if snapshot.get("status") != "captured_read_only_job_liveness":
        raise ValueError("watch snapshot status mismatch")
    if "omac" not in str(snapshot.get("host") or "").casefold():
        raise ValueError("watch snapshot host is not OMAC")
    require_zero_hours(snapshot, "watch snapshot")
    return {"path": path, "sha256": digest}


def validate_classification(
    path: Path,
    before_snapshot: Path,
    expected_before_sha256: str,
    after_snapshot: Path,
    expected_after_sha256: str,
) -> dict[str, Any]:
    value = load_json_object(path)
    if value.get("classification_version") != CLASSIFICATION_VERSION:
        raise ValueError("classification version mismatch")
    if value.get("status") != "classified_transition_candidate_strict_audit_required":
        raise ValueError("classification status mismatch")
    if value.get("strict_audit_required") is not True:
        raise ValueError("classification does not require strict audit")
    if value.get("checkpoint_promotion_authorized") is not False:
        raise ValueError("classification incorrectly authorizes checkpoint promotion")
    require_zero_hours(value, "classification")
    expected = {
        "before_snapshot": str(before_snapshot.resolve()),
        "before_snapshot_sha256": expected_before_sha256,
        "after_snapshot": str(after_snapshot.resolve()),
        "after_snapshot_sha256": expected_after_sha256,
    }
    for field, expected_value in expected.items():
        if value.get(field) != expected_value:
            raise ValueError(f"classification {field} mismatch")
    if not value.get("transition_kind") or not value.get("recommended_auditor"):
        raise ValueError("classification routing fields are missing")
    return value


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


def run_classifier(
    classifier: Path,
    before_snapshot: Path,
    after_snapshot: Path,
    expected_controller_id: str,
    output: Path,
    timeout_sec: float,
    controller: SignalController,
) -> tuple[int, str, str, bool]:
    if controller.signum is not None:
        return -controller.signum, "", "", False
    child = subprocess.Popen(
        [
            str(classifier),
            "--before-snapshot",
            str(before_snapshot),
            "--after-snapshot",
            str(after_snapshot),
            "--expected-controller-id",
            expected_controller_id,
            "--output",
            str(output),
        ],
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


def bounded(value: str) -> str:
    return value[-OUTPUT_LIMIT:]


def terminal_return_code(state: dict[str, Any]) -> int | None:
    status = state.get("status")
    if status == "classification_succeeded":
        classification = state.get("classification") or {}
        path = Path(str(classification.get("path") or "")).resolve(strict=True)
        if sha256_file(path) != classification.get("sha256"):
            raise ValueError("successful classification hash changed")
        print(f"classification={path}")
        return 0
    if status in {"watch_terminal_without_capture", "wait_deadline_exhausted"}:
        return int(state.get("last_exit_code") or TRANSIENT_EXIT_CODE)
    if status in {"fatal_follower_failure", "classifier_timeout"}:
        code = int(state.get("last_exit_code") or 1)
        return code if 0 < code < 128 else 1
    return None


def run(args: argparse.Namespace) -> int:
    watch_state_path = args.watch_state.resolve()
    before_snapshot = args.before_snapshot.resolve(strict=True)
    classifier = args.classifier_command.resolve(strict=True)
    output = args.output.resolve()
    follower_state_path = args.follower_state.resolve()
    if not classifier.is_file() or not os.access(classifier, os.X_OK):
        raise ValueError("classifier command must be an executable file")
    if sha256_file(classifier) != args.expected_classifier_sha256:
        raise ValueError("classifier source hash mismatch")
    if sha256_file(before_snapshot) != args.expected_before_sha256:
        raise ValueError("before snapshot hash mismatch")
    if args.poll_interval_sec <= 0 or args.max_wait_sec <= 0 or args.classifier_timeout_sec <= 0:
        raise ValueError("poll interval, max wait, and classifier timeout must be positive")
    if output == follower_state_path:
        raise ValueError("classification output and follower state must differ")

    configuration = {
        "watch_state": str(watch_state_path),
        "expected_watch_configuration_sha256": args.expected_watch_configuration_sha256,
        "before_snapshot": str(before_snapshot),
        "expected_before_sha256": args.expected_before_sha256,
        "classifier_command": str(classifier),
        "expected_classifier_sha256": args.expected_classifier_sha256,
        "expected_controller_id": args.expected_controller_id,
        "output": str(output),
        "poll_interval_sec": args.poll_interval_sec,
        "max_wait_sec": args.max_wait_sec,
        "classifier_timeout_sec": args.classifier_timeout_sec,
    }
    config_sha256 = object_hash(configuration)
    follower_state_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = follower_state_path.with_suffix(follower_state_path.suffix + ".lock")
    lock_handle = lock_path.open("a+", encoding="utf-8")
    try:
        try:
            fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(f"follower state is already locked: {follower_state_path}", file=sys.stderr)
            return LOCKED_EXIT_CODE

        if follower_state_path.exists():
            state = load_json_object(follower_state_path)
            validate_existing_state(state, configuration, config_sha256)
        else:
            state = base_state(configuration, config_sha256)
            write_json_atomic(follower_state_path, state)
        terminal = terminal_return_code(state)
        if terminal is not None:
            return terminal
        if output.exists():
            state = update_state(
                state,
                status="fatal_follower_failure",
                last_exit_code=2,
                failure="classification output already exists",
                operator_intervention_required_now=True,
                safe_next_action="inspect_existing_classification_output",
            )
            write_json_atomic(follower_state_path, state)
            return 2

        deadline = parse_time(state["deadline_at"], "follower deadline")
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
                        safe_next_action="resume_same_follower_state",
                    )
                    write_json_atomic(follower_state_path, state)
                    return 128 + controller.signum
                if utc_now() >= deadline:
                    state = update_state(
                        state,
                        status="wait_deadline_exhausted",
                        last_exit_code=TRANSIENT_EXIT_CODE,
                        operator_intervention_required_now=True,
                        safe_next_action="inspect_watch_state_then_start_a_new_follower_state",
                    )
                    write_json_atomic(follower_state_path, state)
                    return TRANSIENT_EXIT_CODE
                try:
                    watch = load_json_object(watch_state_path)
                    watch_status = validate_watch_state(
                        watch, args.expected_watch_configuration_sha256
                    )
                except (OSError, ValueError, json.JSONDecodeError) as error:
                    state = update_state(
                        state,
                        status="fatal_follower_failure",
                        last_exit_code=2,
                        failure=str(error),
                        operator_intervention_required_now=True,
                        safe_next_action="inspect_invalid_watch_state",
                    )
                    write_json_atomic(follower_state_path, state)
                    return 2

                state = update_state(
                    state,
                    status="waiting_for_watch",
                    observed_watch_status=watch_status,
                    observed_watch_attempts=watch.get("attempts_completed"),
                    observed_watch_updated_at=watch.get("updated_at"),
                    operator_intervention_required_now=False,
                    safe_next_action="wait_for_local_watch_state",
                )
                write_json_atomic(follower_state_path, state)
                if watch_status in TERMINAL_WATCH_STATUSES:
                    code = int(watch.get("last_exit_code") or TRANSIENT_EXIT_CODE)
                    state = update_state(
                        state,
                        status="watch_terminal_without_capture",
                        last_exit_code=code,
                        operator_intervention_required_now=True,
                        safe_next_action="inspect_terminal_watch_state",
                    )
                    write_json_atomic(follower_state_path, state)
                    return code if 0 < code < 128 else 1
                if watch_status != "capture_succeeded":
                    controller.event.wait(args.poll_interval_sec)
                    continue

                try:
                    snapshot = validate_snapshot_from_watch(watch)
                except (OSError, ValueError, json.JSONDecodeError) as error:
                    state = update_state(
                        state,
                        status="fatal_follower_failure",
                        last_exit_code=2,
                        failure=str(error),
                        operator_intervention_required_now=True,
                        safe_next_action="inspect_invalid_successful_watch_snapshot",
                    )
                    write_json_atomic(follower_state_path, state)
                    return 2

                if sha256_file(classifier) != args.expected_classifier_sha256:
                    state = update_state(
                        state,
                        status="fatal_follower_failure",
                        last_exit_code=2,
                        failure="classifier source hash changed before execution",
                        operator_intervention_required_now=True,
                        safe_next_action="restore_the_pinned_classifier_or_start_a_new_follower_state",
                    )
                    write_json_atomic(follower_state_path, state)
                    return 2

                state = update_state(
                    state,
                    status="classification_in_progress",
                    after_snapshot=str(snapshot["path"]),
                    after_snapshot_sha256=snapshot["sha256"],
                    operator_intervention_required_now=False,
                    safe_next_action="wait_for_local_transition_classification",
                )
                write_json_atomic(follower_state_path, state)
                returncode, stdout, stderr, timed_out = run_classifier(
                    classifier,
                    before_snapshot,
                    snapshot["path"],
                    args.expected_controller_id,
                    output,
                    args.classifier_timeout_sec,
                    controller,
                )
                common = {
                    "classifier_exit_code": returncode,
                    "classifier_stdout_tail": bounded(stdout),
                    "classifier_stderr_tail": bounded(stderr),
                }
                if controller.signum is not None:
                    output.unlink(missing_ok=True)
                    state = update_state(
                        state,
                        **common,
                        status="interrupted",
                        interruption_signal=controller.signum,
                        operator_intervention_required_now=False,
                        safe_next_action="resume_same_follower_state",
                    )
                    write_json_atomic(follower_state_path, state)
                    return 128 + controller.signum
                if timed_out:
                    output.unlink(missing_ok=True)
                    state = update_state(
                        state,
                        **common,
                        status="classifier_timeout",
                        last_exit_code=124,
                        operator_intervention_required_now=True,
                        safe_next_action="inspect_local_classifier_supervision",
                    )
                    write_json_atomic(follower_state_path, state)
                    return 124
                if returncode != 0:
                    output.unlink(missing_ok=True)
                    state = update_state(
                        state,
                        **common,
                        status="fatal_follower_failure",
                        last_exit_code=returncode if 0 < returncode < 128 else 1,
                        operator_intervention_required_now=True,
                        safe_next_action="inspect_classifier_failure",
                    )
                    write_json_atomic(follower_state_path, state)
                    return returncode if 0 < returncode < 128 else 1
                try:
                    classification = validate_classification(
                        output,
                        before_snapshot,
                        args.expected_before_sha256,
                        snapshot["path"],
                        snapshot["sha256"],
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
                        safe_next_action="inspect_invalid_classification",
                    )
                    write_json_atomic(follower_state_path, state)
                    return 2
                state = update_state(
                    state,
                    **common,
                    status="classification_succeeded",
                    classification={
                        "path": str(output),
                        "sha256": sha256_file(output),
                        "transition_kind": classification["transition_kind"],
                        "recommended_auditor": classification["recommended_auditor"],
                        "strict_audit_required": True,
                        "checkpoint_promotion_authorized": False,
                    },
                    operator_intervention_required_now=False,
                    safe_next_action="run_recommended_strict_auditor_with_policy_ceilings",
                )
                write_json_atomic(follower_state_path, state)
                print(f"classification={output}")
                return 0
        finally:
            for signum, handler in previous_handlers.items():
                signal.signal(signum, handler)
    finally:
        lock_handle.close()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--watch-state", type=Path, required=True)
    parser.add_argument("--expected-watch-configuration-sha256", required=True)
    parser.add_argument("--before-snapshot", type=Path, required=True)
    parser.add_argument("--expected-before-sha256", required=True)
    parser.add_argument(
        "--classifier-command",
        type=Path,
        default=Path(__file__).with_name("classify_remote_job_liveness_transition.py"),
    )
    parser.add_argument("--expected-classifier-sha256", required=True)
    parser.add_argument("--expected-controller-id", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--follower-state", type=Path, required=True)
    parser.add_argument("--poll-interval-sec", type=float, default=60.0)
    parser.add_argument("--max-wait-sec", type=float, default=691200.0)
    parser.add_argument("--classifier-timeout-sec", type=float, default=30.0)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    try:
        return run(parse_args(argv))
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"OMAC liveness follower failed: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
