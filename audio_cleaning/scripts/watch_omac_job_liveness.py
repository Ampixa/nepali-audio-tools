#!/usr/bin/env python3
"""Retry the bounded read-only OMAC liveness capture without overlapping runs."""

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


WATCH_VERSION = "omac_job_liveness_watch_v1"
TRANSIENT_EXIT_CODE = 75
LOCKED_EXIT_CODE = 73
OUTPUT_LIMIT = 4096
ZERO_HOUR_FIELDS = ("candidate_audio_hours", "counted_hours", "final_accepted_hours")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def format_time(value: datetime | None = None) -> str:
    return (value or utc_now()).isoformat()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def configuration_hash(value: dict[str, Any]) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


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


def load_json_object(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path}: expected a JSON object")
    return value


def require_zero_hours(value: dict[str, Any], label: str) -> None:
    for field in ZERO_HOUR_FIELDS:
        if float(value.get(field) or 0.0) != 0.0:
            raise ValueError(f"{label}: {field} must remain zero")


def validate_snapshot(path: Path, catalog: Path) -> dict[str, Any]:
    resolved = path.resolve(strict=True)
    catalog_resolved = catalog.resolve(strict=True)
    if not resolved.is_relative_to(catalog_resolved):
        raise ValueError("capture snapshot is outside the configured catalog")
    if resolved.name != "snapshot.json" or not resolved.parent.name.startswith(
        "omac_job_liveness_"
    ):
        raise ValueError("capture snapshot path does not match the atomic observer layout")
    value = load_json_object(resolved)
    if value.get("snapshot_version") != "remote_job_liveness_snapshot_v1":
        raise ValueError("capture snapshot version mismatch")
    if value.get("status") != "captured_read_only_job_liveness":
        raise ValueError("capture snapshot status mismatch")
    if "omac" not in str(value.get("host") or "").casefold():
        raise ValueError("capture snapshot host is not OMAC")
    require_zero_hours(value, "capture snapshot")
    return {
        "path": str(resolved),
        "sha256": sha256_file(resolved),
        "captured_at": value.get("captured_at"),
        "host": value.get("host"),
    }


def snapshot_from_stdout(stdout: str, catalog: Path) -> dict[str, Any]:
    lines = [line.strip() for line in stdout.splitlines() if line.strip()]
    if len(lines) != 1 or not lines[0].startswith("snapshot="):
        raise ValueError("capture output must contain exactly one snapshot path")
    raw_path = lines[0].removeprefix("snapshot=")
    if not raw_path:
        raise ValueError("capture output snapshot path is empty")
    return validate_snapshot(Path(raw_path), catalog)


def base_state(configuration: dict[str, Any], config_sha256: str) -> dict[str, Any]:
    now = format_time()
    return {
        "watch_version": WATCH_VERSION,
        "status": "ready",
        "started_at": now,
        "updated_at": now,
        "configuration": configuration,
        "configuration_sha256": config_sha256,
        "attempts_completed": 0,
        "last_exit_code": None,
        "operator_intervention_required_now": False,
        "safe_next_action": "run_bounded_read_only_capture",
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "Observation attempts and captured process metadata do not verify transfer "
            "completion or establish accepted corpus hours."
        ),
    }


def validate_existing_state(
    value: dict[str, Any], configuration: dict[str, Any], config_sha256: str
) -> None:
    if value.get("watch_version") != WATCH_VERSION:
        raise ValueError("watch state version mismatch")
    require_zero_hours(value, "watch state")
    if value.get("configuration") != configuration:
        raise ValueError("watch configuration changed; use a new state path")
    if value.get("configuration_sha256") != config_sha256:
        raise ValueError("watch configuration hash mismatch")
    attempts = value.get("attempts_completed")
    if isinstance(attempts, bool) or not isinstance(attempts, int) or attempts < 0:
        raise ValueError("watch attempts_completed is invalid")
    if attempts > int(configuration["max_attempts"]):
        raise ValueError("watch attempts_completed exceeds configured maximum")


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


def bounded_text(value: str) -> str:
    return value[-OUTPUT_LIMIT:]


def run_capture(
    command: Path,
    catalog: Path,
    timeout_sec: float,
    controller: SignalController,
) -> tuple[int, str, str, bool]:
    if controller.signum is not None:
        return -controller.signum, "", "", False
    environment = os.environ.copy()
    environment["OMAC_LIVENESS_CATALOG"] = str(catalog)
    child = subprocess.Popen(
        [str(command)],
        env=environment,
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


def update_state(state: dict[str, Any], **changes: Any) -> dict[str, Any]:
    result = dict(state)
    result.update(changes)
    result["updated_at"] = format_time()
    return result


def terminal_return_code(state: dict[str, Any], catalog: Path) -> int | None:
    status = state.get("status")
    if status == "capture_succeeded":
        snapshot = state.get("snapshot") or {}
        verified = validate_snapshot(Path(str(snapshot.get("path") or "")), catalog)
        if verified.get("sha256") != snapshot.get("sha256"):
            raise ValueError("successful watch snapshot hash changed")
        print(f"snapshot={verified['path']}")
        return 0
    if status == "attempts_exhausted":
        return TRANSIENT_EXIT_CODE
    if status in {"fatal_capture_failure", "capture_timeout"}:
        code = int(state.get("last_exit_code") or 1)
        return code if 0 < code < 128 else 1
    return None


def run(args: argparse.Namespace) -> int:
    catalog = args.catalog.resolve()
    catalog.mkdir(parents=True, exist_ok=True)
    command = args.capture_command.resolve(strict=True)
    if not command.is_file() or not os.access(command, os.X_OK):
        raise ValueError("capture command must be an executable file")
    if args.max_attempts <= 0:
        raise ValueError("max attempts must be positive")
    if args.interval_sec < 0:
        raise ValueError("retry interval cannot be negative")
    if args.capture_timeout_sec <= 0:
        raise ValueError("capture timeout must be positive")

    state_path = (args.state or catalog / "omac_job_liveness_watch_v1.json").resolve()
    state_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = state_path.with_suffix(state_path.suffix + ".lock")
    lock_handle = lock_path.open("a+", encoding="utf-8")
    try:
        try:
            fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(f"watch state is already locked: {state_path}", file=sys.stderr)
            return LOCKED_EXIT_CODE

        configuration = {
            "capture_command": str(command),
            "capture_command_sha256": sha256_file(command),
            "catalog": str(catalog),
            "max_attempts": args.max_attempts,
            "interval_sec": args.interval_sec,
            "capture_timeout_sec": args.capture_timeout_sec,
            "transient_exit_code": TRANSIENT_EXIT_CODE,
        }
        config_sha256 = configuration_hash(configuration)
        if state_path.exists():
            state = load_json_object(state_path)
            validate_existing_state(state, configuration, config_sha256)
        else:
            state = base_state(configuration, config_sha256)
            write_json_atomic(state_path, state)

        terminal = terminal_return_code(state, catalog)
        if terminal is not None:
            return terminal
        if int(state["attempts_completed"]) >= args.max_attempts:
            state = update_state(
                state,
                status="attempts_exhausted",
                operator_intervention_required_now=True,
                safe_next_action="restore_omac_route_then_start_a_new_watch_state",
            )
            write_json_atomic(state_path, state)
            return TRANSIENT_EXIT_CODE

        controller = SignalController()
        previous_handlers = {}
        for signum in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
            previous_handlers[signum] = signal.signal(signum, controller.handle)
        try:
            while int(state["attempts_completed"]) < args.max_attempts:
                if controller.signum is not None:
                    state = update_state(
                        state,
                        status="interrupted",
                        interruption_signal=controller.signum,
                        operator_intervention_required_now=False,
                        safe_next_action="resume_same_watch_state",
                    )
                    write_json_atomic(state_path, state)
                    return 128 + controller.signum

                if sha256_file(command) != configuration["capture_command_sha256"]:
                    state = update_state(
                        state,
                        status="fatal_capture_failure",
                        last_exit_code=2,
                        validation_error="capture command hash changed before attempt",
                        operator_intervention_required_now=True,
                        safe_next_action="restore_pinned_capture_command_then_start_new_state",
                    )
                    write_json_atomic(state_path, state)
                    return 2

                attempt = int(state["attempts_completed"]) + 1
                state = update_state(
                    state,
                    status="capture_in_progress",
                    attempts_completed=attempt,
                    last_attempt_started_at=format_time(),
                    last_exit_code=None,
                    operator_intervention_required_now=False,
                    safe_next_action="wait_for_bounded_capture_result",
                )
                write_json_atomic(state_path, state)
                returncode, stdout, stderr, timed_out = run_capture(
                    command, catalog, args.capture_timeout_sec, controller
                )
                common = {
                    "last_exit_code": returncode,
                    "last_stdout_tail": bounded_text(stdout),
                    "last_stderr_tail": bounded_text(stderr),
                    "last_attempt_finished_at": format_time(),
                }

                if controller.signum is not None:
                    state = update_state(
                        state,
                        **common,
                        status="interrupted",
                        interruption_signal=controller.signum,
                        operator_intervention_required_now=False,
                        safe_next_action="resume_same_watch_state",
                    )
                    write_json_atomic(state_path, state)
                    return 128 + controller.signum

                if timed_out:
                    common["last_exit_code"] = 124
                    state = update_state(
                        state,
                        **common,
                        status="capture_timeout",
                        operator_intervention_required_now=True,
                        safe_next_action="inspect_local_capture_supervision",
                    )
                    write_json_atomic(state_path, state)
                    return 124

                if returncode == 0:
                    try:
                        snapshot = snapshot_from_stdout(stdout, catalog)
                    except (OSError, ValueError, json.JSONDecodeError) as error:
                        common["last_exit_code"] = 1
                        state = update_state(
                            state,
                            **common,
                            status="fatal_capture_failure",
                            validation_error=str(error),
                            operator_intervention_required_now=True,
                            safe_next_action="inspect_invalid_capture_output",
                        )
                        write_json_atomic(state_path, state)
                        return 1
                    state = update_state(
                        state,
                        **common,
                        status="capture_succeeded",
                        snapshot=snapshot,
                        operator_intervention_required_now=False,
                        safe_next_action="audit_snapshot_before_checkpoint_promotion",
                    )
                    write_json_atomic(state_path, state)
                    print(f"snapshot={snapshot['path']}")
                    return 0

                if returncode != TRANSIENT_EXIT_CODE:
                    state = update_state(
                        state,
                        **common,
                        status="fatal_capture_failure",
                        operator_intervention_required_now=True,
                        safe_next_action="inspect_nontransient_capture_failure",
                    )
                    write_json_atomic(state_path, state)
                    return returncode if 0 < returncode < 128 else 1

                if attempt >= args.max_attempts:
                    state = update_state(
                        state,
                        **common,
                        status="attempts_exhausted",
                        operator_intervention_required_now=True,
                        safe_next_action="restore_omac_route_then_start_a_new_watch_state",
                    )
                    write_json_atomic(state_path, state)
                    return TRANSIENT_EXIT_CODE

                next_attempt = utc_now() + timedelta(seconds=args.interval_sec)
                state = update_state(
                    state,
                    **common,
                    status="waiting_to_retry",
                    next_attempt_not_before=format_time(next_attempt),
                    operator_intervention_required_now=False,
                    safe_next_action="retry_bounded_read_only_capture",
                )
                write_json_atomic(state_path, state)
                controller.event.wait(args.interval_sec)

            raise AssertionError("watch loop exhausted without terminal state")
        finally:
            for signum, handler in previous_handlers.items():
                signal.signal(signum, handler)
    finally:
        lock_handle.close()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    repo_root = Path(__file__).resolve().parents[2]
    default_catalog = repo_root.parent / "audio_cleaning" / "catalog"
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--capture-command",
        type=Path,
        default=Path(__file__).with_name("capture_omac_job_liveness.sh"),
    )
    parser.add_argument("--catalog", type=Path, default=default_catalog)
    parser.add_argument("--state", type=Path)
    parser.add_argument("--max-attempts", type=int, default=168)
    parser.add_argument("--interval-sec", type=float, default=3600.0)
    parser.add_argument("--capture-timeout-sec", type=float, default=90.0)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    try:
        return run(parse_args(argv))
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"OMAC liveness watch failed: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
