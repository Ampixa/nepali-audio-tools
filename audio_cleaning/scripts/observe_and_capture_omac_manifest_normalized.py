#!/usr/bin/env python3
"""Wait for the exact OMAC rollover receipt, then run one pinned local audit."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Callable


OBSERVER_VERSION = "omac_manifest_normalized_capture_observer_v1"
RUNNER_VERSION = "omac_manifest_normalized_capture_and_audit_v1"
ROLLOVER_ID = "omac_manifest_normalized_rollover_20260724T020820Z"
CONTROLLER_ID = "k2_to_omac_controller_manifest_normalized_20260724T020820Z"
RUNNER_FILENAME = "capture_and_audit_omac_manifest_normalized.py"
RUNNER_SHA256 = (
    "18c8d559bb1a655ef6fdd0c79ed45b0d59dd037e5517ab5a34b6e868e0576c5c"
)
LOCKED_EXIT_CODE = 73
TRANSIENT_EXIT_CODE = 75
RECEIPT_ABSENT_EXIT_CODE = 44
OUTPUT_LIMIT = 4096
ZERO_HOUR_FIELDS = ("candidate_audio_hours", "counted_hours", "final_accepted_hours")
SAFE_HOST = re.compile(r"^[A-Za-z0-9_.@-]+$")
SAFE_REMOTE_ROOT = re.compile(r"^/[A-Za-z0-9_./+-]+$")
SUCCESSFUL_ROLLOVER_STATUSES = {
    "launched_normalized_manifest_same_version_receiver_with_guarded_downstream_chain",
    "launched_normalized_manifest_openrsync_fallback_with_guarded_downstream_chain",
}
RESUMABLE_STATUSES = {
    "waiting_for_rollover_receipt",
    "waiting_after_ssh_error",
    "interrupted_before_capture",
}
TERMINAL_FAILURE_STATUSES = {
    "wait_deadline_exhausted",
    "fatal_observer_failure",
    "fatal_runner_failure",
    "runner_timeout",
    "capture_outcome_unknown",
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


def bounded(value: str) -> str:
    return value[-OUTPUT_LIMIT:]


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
        observed = value.get(field)
        if (
            isinstance(observed, bool)
            or not isinstance(observed, (int, float))
            or float(observed) != 0.0
        ):
            raise ValueError(f"{label} {field} must be present and zero")


def validate_host(value: str, label: str) -> str:
    if not SAFE_HOST.fullmatch(value) or value.startswith("-"):
        raise ValueError(f"unsafe {label}: {value!r}")
    return value


def validate_remote_root(value: str) -> PurePosixPath:
    if not SAFE_REMOTE_ROOT.fullmatch(value):
        raise ValueError(f"unsafe OMAC root: {value!r}")
    path = PurePosixPath(value)
    if ".." in path.parts:
        raise ValueError(f"unsafe OMAC root: {value!r}")
    return path


def validate_rollover_receipt(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("rollover receipt must be a JSON object")
    if (
        value.get("receipt_version")
        != "omac_manifest_normalized_serialized_rollover_v1"
    ):
        raise ValueError("rollover receipt version mismatch")
    if value.get("status") not in SUCCESSFUL_ROLLOVER_STATUSES:
        raise ValueError("manifest-normalized rollover is not complete")
    if value.get("controller_id") != CONTROLLER_ID:
        raise ValueError("rollover receipt controller ID mismatch")
    require_zero_hours(value, "rollover receipt")
    return value


def validate_runner_receipt(path: Path, capture_id: str) -> dict[str, Any]:
    value = load_json_object(path)
    if value.get("runner_version") != RUNNER_VERSION:
        raise ValueError("capture runner receipt version mismatch")
    if value.get("status") != "verified_post_rollover_snapshot_captured_and_audited":
        raise ValueError("capture runner did not report verified success")
    if value.get("capture_id") != capture_id:
        raise ValueError("capture runner receipt capture ID mismatch")
    if value.get("downstream_compute_started") is not False:
        raise ValueError("capture runner receipt reports downstream compute")
    if value.get("checkpoint_promotion_authorized") is not False:
        raise ValueError("capture runner receipt authorizes checkpoint promotion")
    require_zero_hours(value, "capture runner receipt")
    return value


def base_state(
    configuration: dict[str, Any], configuration_sha256: str
) -> dict[str, Any]:
    started = utc_now()
    return {
        "observer_version": OBSERVER_VERSION,
        "status": "waiting_for_rollover_receipt",
        "started_at": format_time(started),
        "deadline_at": format_time(
            started + timedelta(seconds=float(configuration["max_wait_sec"]))
        ),
        "updated_at": format_time(started),
        "configuration": configuration,
        "configuration_sha256": configuration_sha256,
        "polls_completed": 0,
        "ssh_errors_observed": 0,
        "operator_intervention_required_now": False,
        "safe_next_action": "wait_for_exact_remote_rollover_receipt",
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "Receipt polling and a read-only liveness audit do not verify corpus "
            "promotion or count accepted audio hours."
        ),
    }


def update_state(state: dict[str, Any], **changes: Any) -> dict[str, Any]:
    result = dict(state)
    result.update(changes)
    result["updated_at"] = format_time()
    return result


def validate_existing_state(
    state: dict[str, Any],
    configuration: dict[str, Any],
    configuration_sha256: str,
) -> None:
    if state.get("observer_version") != OBSERVER_VERSION:
        raise ValueError("observer state version mismatch")
    require_zero_hours(state, "observer state")
    if state.get("configuration") != configuration:
        raise ValueError("observer configuration changed; use a new state path")
    if state.get("configuration_sha256") != configuration_sha256:
        raise ValueError("observer configuration hash mismatch")
    parse_time(state.get("deadline_at"), "observer deadline")
    polls = state.get("polls_completed")
    if isinstance(polls, bool) or not isinstance(polls, int) or polls < 0:
        raise ValueError("observer polls_completed is invalid")
    ssh_errors = state.get("ssh_errors_observed")
    if (
        isinstance(ssh_errors, bool)
        or not isinstance(ssh_errors, int)
        or ssh_errors < 0
    ):
        raise ValueError("observer ssh_errors_observed is invalid")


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


def build_ssh_command(
    args: argparse.Namespace, remote_receipt: PurePosixPath
) -> list[str]:
    command = [
        args.ssh_bin,
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "ConnectTimeout=12",
        "-o",
        "ServerAliveInterval=12",
        "-o",
        "ServerAliveCountMax=2",
    ]
    if args.omac_ssh_host_name:
        command.extend(["-o", f"HostName={args.omac_ssh_host_name}"])
    if args.omac_ssh_host_key_alias:
        command.extend(["-o", f"HostKeyAlias={args.omac_ssh_host_key_alias}"])
    quoted_receipt = shlex.quote(str(remote_receipt))
    remote_command = (
        f"/bin/test -e {quoted_receipt} || exit {RECEIPT_ABSENT_EXIT_CODE}; "
        f"/bin/cat -- {quoted_receipt}"
    )
    command.extend([args.omac_host, remote_command])
    return command


def poll_remote_receipt(
    args: argparse.Namespace, remote_receipt: PurePosixPath
) -> dict[str, Any]:
    try:
        process = subprocess.run(
            build_ssh_command(args, remote_receipt),
            text=True,
            capture_output=True,
            timeout=args.ssh_timeout_sec,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        return {
            "kind": "ssh_error",
            "returncode": 124,
            "stdout_tail": bounded(str(error.stdout or "")),
            "stderr_tail": bounded(str(error.stderr or "SSH receipt poll timed out")),
        }
    common = {
        "returncode": process.returncode,
        "stdout_tail": bounded(process.stdout),
        "stderr_tail": bounded(process.stderr),
    }
    if process.returncode == 0:
        try:
            receipt = validate_rollover_receipt(json.loads(process.stdout))
        except json.JSONDecodeError as error:
            raise ValueError("remote rollover receipt is not valid JSON") from error
        return {**common, "kind": "present", "receipt": receipt}
    if process.returncode == RECEIPT_ABSENT_EXIT_CODE:
        return {**common, "kind": "absent"}
    return {**common, "kind": "ssh_error"}


def invoke_runner(
    command: list[str],
    timeout_sec: float,
    controller: SignalController,
) -> dict[str, Any]:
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
    return {
        "returncode": child.returncode,
        "stdout_tail": bounded(stdout),
        "stderr_tail": bounded(stderr),
        "timed_out": timed_out,
    }


def terminal_return_code(state: dict[str, Any]) -> int | None:
    status = state.get("status")
    if status == "capture_succeeded":
        capture = state.get("capture")
        if not isinstance(capture, dict):
            raise ValueError("successful observer state has no capture record")
        receipt_path = Path(
            str(capture.get("runner_receipt") or "")
        ).resolve(strict=True)
        if sha256_file(receipt_path) != capture.get("runner_receipt_sha256"):
            raise ValueError("successful capture runner receipt hash changed")
        validate_runner_receipt(receipt_path, str(capture.get("capture_id") or ""))
        print(f"runner_receipt={receipt_path}")
        return 0
    if status == "wait_deadline_exhausted":
        return TRANSIENT_EXIT_CODE
    if status in TERMINAL_FAILURE_STATUSES:
        code = int(state.get("last_exit_code") or 2)
        return code if 0 < code < 128 else 2
    return None


def run_observer(
    args: argparse.Namespace,
    *,
    receipt_probe: Callable[
        [argparse.Namespace, PurePosixPath], dict[str, Any]
    ] = poll_remote_receipt,
    runner_invoker: Callable[
        [list[str], float, SignalController], dict[str, Any]
    ] = invoke_runner,
) -> int:
    validate_host(args.omac_host, "OMAC SSH host")
    if args.omac_ssh_host_name:
        validate_host(args.omac_ssh_host_name, "OMAC SSH HostName")
    if args.omac_ssh_host_key_alias:
        validate_host(args.omac_ssh_host_key_alias, "OMAC SSH HostKeyAlias")
    remote_root = validate_remote_root(args.omac_root)
    if (
        args.poll_interval_sec <= 0
        or args.max_wait_sec <= 0
        or args.ssh_timeout_sec <= 0
        or args.runner_timeout_sec <= 0
    ):
        raise ValueError("poll, wait, SSH timeout, and runner timeout must be positive")

    runner = args.runner_command.resolve(strict=True)
    if not runner.is_file():
        raise ValueError("capture runner must be a file")
    if sha256_file(runner) != RUNNER_SHA256:
        raise ValueError("capture runner source hash mismatch")
    catalog = args.catalog.resolve()
    state_path = args.state.resolve()
    catalog.mkdir(parents=True, exist_ok=True)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    remote_receipt = remote_root / "checkpoints" / f"{ROLLOVER_ID}.json"
    configuration = {
        "catalog": str(catalog),
        "runner_command": str(runner),
        "expected_runner_sha256": RUNNER_SHA256,
        "omac_host": args.omac_host,
        "omac_root": str(remote_root),
        "remote_rollover_receipt": str(remote_receipt),
        "ssh_bin": args.ssh_bin,
        "omac_ssh_host_name": args.omac_ssh_host_name,
        "omac_ssh_host_key_alias": args.omac_ssh_host_key_alias,
        "poll_interval_sec": args.poll_interval_sec,
        "max_wait_sec": args.max_wait_sec,
        "ssh_timeout_sec": args.ssh_timeout_sec,
        "runner_timeout_sec": args.runner_timeout_sec,
    }
    configuration_sha256 = object_hash(configuration)
    lock_path = state_path.with_suffix(state_path.suffix + ".lock")
    lock_handle = lock_path.open("a+", encoding="utf-8")
    try:
        try:
            fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(f"observer state is already locked: {state_path}", file=sys.stderr)
            return LOCKED_EXIT_CODE

        if state_path.exists():
            state = load_json_object(state_path)
            validate_existing_state(state, configuration, configuration_sha256)
        else:
            state = base_state(configuration, configuration_sha256)
            write_json_atomic(state_path, state)
        if state.get("status") == "capture_in_progress":
            state = update_state(
                state,
                status="capture_outcome_unknown",
                last_exit_code=2,
                operator_intervention_required_now=True,
                safe_next_action=(
                    "inspect_partial_capture_outputs_without_automatic_retry"
                ),
            )
            write_json_atomic(state_path, state)
        terminal = terminal_return_code(state)
        if terminal is not None:
            return terminal
        if state.get("status") not in RESUMABLE_STATUSES:
            raise ValueError(
                f"observer state status is not resumable: {state.get('status')}"
            )

        deadline = parse_time(state["deadline_at"], "observer deadline")
        controller = SignalController()
        previous_handlers = {}
        for signum in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
            previous_handlers[signum] = signal.signal(signum, controller.handle)
        try:
            while True:
                if controller.signum is not None:
                    state = update_state(
                        state,
                        status="interrupted_before_capture",
                        interruption_signal=controller.signum,
                        operator_intervention_required_now=False,
                        safe_next_action="resume_same_observer_state",
                    )
                    write_json_atomic(state_path, state)
                    return 128 + controller.signum
                if utc_now() >= deadline:
                    state = update_state(
                        state,
                        status="wait_deadline_exhausted",
                        last_exit_code=TRANSIENT_EXIT_CODE,
                        operator_intervention_required_now=True,
                        safe_next_action=(
                            "inspect_rollover_state_then_arm_a_new_observer"
                        ),
                    )
                    write_json_atomic(state_path, state)
                    return TRANSIENT_EXIT_CODE
                if sha256_file(runner) != RUNNER_SHA256:
                    state = update_state(
                        state,
                        status="fatal_observer_failure",
                        last_exit_code=2,
                        failure="capture runner source hash changed while waiting",
                        operator_intervention_required_now=True,
                        safe_next_action="audit_runner_change_then_arm_a_new_observer",
                    )
                    write_json_atomic(state_path, state)
                    return 2
                try:
                    probe = receipt_probe(args, remote_receipt)
                except (OSError, ValueError, json.JSONDecodeError) as error:
                    state = update_state(
                        state,
                        status="fatal_observer_failure",
                        last_exit_code=2,
                        failure=str(error),
                        operator_intervention_required_now=True,
                        safe_next_action="inspect_invalid_remote_rollover_receipt",
                    )
                    write_json_atomic(state_path, state)
                    return 2
                polls_completed = int(state["polls_completed"]) + 1
                common = {
                    "polls_completed": polls_completed,
                    "last_poll_at": format_time(),
                    "last_ssh_exit_code": probe.get("returncode"),
                    "last_ssh_stdout_tail": probe.get("stdout_tail", ""),
                    "last_ssh_stderr_tail": probe.get("stderr_tail", ""),
                }
                if probe.get("kind") == "absent":
                    state = update_state(
                        state,
                        **common,
                        status="waiting_for_rollover_receipt",
                        operator_intervention_required_now=False,
                        safe_next_action="wait_for_exact_remote_rollover_receipt",
                    )
                    write_json_atomic(state_path, state)
                    controller.event.wait(args.poll_interval_sec)
                    continue
                if probe.get("kind") == "ssh_error":
                    state = update_state(
                        state,
                        **common,
                        status="waiting_after_ssh_error",
                        ssh_errors_observed=int(state["ssh_errors_observed"]) + 1,
                        operator_intervention_required_now=False,
                        safe_next_action="retry_read_only_receipt_poll",
                    )
                    write_json_atomic(state_path, state)
                    controller.event.wait(args.poll_interval_sec)
                    continue
                if probe.get("kind") != "present":
                    state = update_state(
                        state,
                        **common,
                        status="fatal_observer_failure",
                        last_exit_code=2,
                        failure="receipt probe returned an unknown result kind",
                        operator_intervention_required_now=True,
                        safe_next_action="inspect_local_receipt_probe",
                    )
                    write_json_atomic(state_path, state)
                    return 2

                receipt = validate_rollover_receipt(probe.get("receipt"))
                capture_id = utc_now().strftime("%Y%m%dT%H%M%SZ")
                capture_dir = catalog / f"omac_job_liveness_{capture_id}"
                local_receipt = (
                    catalog
                    / f"omac_manifest_normalized_rollover_receipt_{capture_id}.json"
                )
                bundle_dir = (
                    catalog / f"omac_manifest_normalized_snapshot_bundle_{capture_id}"
                )
                existing = [
                    str(path)
                    for path in (capture_dir, local_receipt, bundle_dir)
                    if path.exists()
                ]
                if existing:
                    state = update_state(
                        state,
                        **common,
                        status="fatal_observer_failure",
                        last_exit_code=2,
                        failure=f"capture output already exists: {existing[0]}",
                        operator_intervention_required_now=True,
                        safe_next_action="inspect_existing_capture_outputs",
                    )
                    write_json_atomic(state_path, state)
                    return 2
                if sha256_file(runner) != RUNNER_SHA256:
                    state = update_state(
                        state,
                        **common,
                        status="fatal_observer_failure",
                        last_exit_code=2,
                        failure="capture runner source hash changed before execution",
                        operator_intervention_required_now=True,
                        safe_next_action="audit_runner_change_then_arm_a_new_observer",
                    )
                    write_json_atomic(state_path, state)
                    return 2

                receipt_sha256 = hashlib.sha256(
                    json.dumps(
                        receipt, sort_keys=True, separators=(",", ":")
                    ).encode("utf-8")
                ).hexdigest()
                command = [
                    sys.executable,
                    str(runner),
                    "--capture-id",
                    capture_id,
                    "--catalog",
                    str(catalog),
                    "--omac-host",
                    args.omac_host,
                    "--omac-root",
                    str(remote_root),
                    "--ssh-bin",
                    args.ssh_bin,
                ]
                if args.omac_ssh_host_name:
                    command.extend(["--omac-ssh-host-name", args.omac_ssh_host_name])
                if args.omac_ssh_host_key_alias:
                    command.extend(
                        ["--omac-ssh-host-key-alias", args.omac_ssh_host_key_alias]
                    )
                state = update_state(
                    state,
                    **common,
                    status="capture_in_progress",
                    capture_id=capture_id,
                    observed_rollover_receipt_object_sha256=receipt_sha256,
                    runner_started_at=format_time(),
                    runner_command=command,
                    operator_intervention_required_now=False,
                    safe_next_action="wait_for_pinned_local_capture_and_audit_runner",
                )
                write_json_atomic(state_path, state)
                result = runner_invoker(command, args.runner_timeout_sec, controller)
                result_fields = {
                    "runner_exit_code": result.get("returncode"),
                    "runner_stdout_tail": result.get("stdout_tail", ""),
                    "runner_stderr_tail": result.get("stderr_tail", ""),
                }
                if controller.signum is not None:
                    state = update_state(
                        state,
                        **result_fields,
                        status="capture_outcome_unknown",
                        last_exit_code=2,
                        interruption_signal=controller.signum,
                        operator_intervention_required_now=True,
                        safe_next_action=(
                            "inspect_partial_capture_outputs_without_automatic_retry"
                        ),
                    )
                    write_json_atomic(state_path, state)
                    return 128 + controller.signum
                if result.get("timed_out"):
                    state = update_state(
                        state,
                        **result_fields,
                        status="runner_timeout",
                        last_exit_code=124,
                        operator_intervention_required_now=True,
                        safe_next_action=(
                            "inspect_partial_capture_outputs_without_automatic_retry"
                        ),
                    )
                    write_json_atomic(state_path, state)
                    return 124
                returncode = int(result.get("returncode") or 0)
                if returncode != 0:
                    state = update_state(
                        state,
                        **result_fields,
                        status="fatal_runner_failure",
                        last_exit_code=returncode if 0 < returncode < 128 else 2,
                        operator_intervention_required_now=True,
                        safe_next_action=(
                            "inspect_runner_failure_without_automatic_retry"
                        ),
                    )
                    write_json_atomic(state_path, state)
                    return returncode if 0 < returncode < 128 else 2
                runner_receipt = bundle_dir / "capture_runner_receipt.json"
                try:
                    validate_runner_receipt(runner_receipt, capture_id)
                except (OSError, ValueError, json.JSONDecodeError) as error:
                    state = update_state(
                        state,
                        **result_fields,
                        status="fatal_runner_failure",
                        last_exit_code=2,
                        failure=str(error),
                        operator_intervention_required_now=True,
                        safe_next_action=(
                            "inspect_invalid_runner_outputs_without_automatic_retry"
                        ),
                    )
                    write_json_atomic(state_path, state)
                    return 2
                state = update_state(
                    state,
                    **result_fields,
                    status="capture_succeeded",
                    capture={
                        "capture_id": capture_id,
                        "runner_receipt": str(runner_receipt.resolve()),
                        "runner_receipt_sha256": sha256_file(runner_receipt),
                        "capture_dir": str(capture_dir.resolve()),
                        "local_rollover_receipt": str(local_receipt.resolve()),
                        "bundle_dir": str(bundle_dir.resolve()),
                    },
                    operator_intervention_required_now=False,
                    safe_next_action="audit_and_pin_post_rollover_capture_evidence",
                )
                write_json_atomic(state_path, state)
                print(f"runner_receipt={runner_receipt.resolve()}")
                return 0
        finally:
            for signum, handler in previous_handlers.items():
                signal.signal(signum, handler)
    finally:
        lock_handle.close()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument(
        "--runner-command",
        type=Path,
        default=Path(__file__).with_name(RUNNER_FILENAME),
    )
    parser.add_argument("--omac-host", default=os.environ.get("OMAC_HOST", "omac"))
    parser.add_argument(
        "--omac-root",
        default=os.environ.get(
            "OMAC_NEPALI_TTS_ROOT", "/Users/omac/nepali_tts_10000h"
        ),
    )
    parser.add_argument("--ssh-bin", default=os.environ.get("SSH_BIN", "ssh"))
    parser.add_argument(
        "--omac-ssh-host-name",
        default=os.environ.get("OMAC_SSH_HOST_NAME", ""),
    )
    parser.add_argument(
        "--omac-ssh-host-key-alias",
        default=os.environ.get("OMAC_SSH_HOST_KEY_ALIAS", ""),
    )
    parser.add_argument("--poll-interval-sec", type=float, default=60.0)
    parser.add_argument("--max-wait-sec", type=float, default=43200.0)
    parser.add_argument("--ssh-timeout-sec", type=float, default=45.0)
    parser.add_argument("--runner-timeout-sec", type=float, default=300.0)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    try:
        return run_observer(parse_args(argv))
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(
            f"OMAC manifest-normalized capture observer failed: {error}",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
