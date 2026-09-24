#!/usr/bin/env python3
"""Periodically capture live OMAC/k2 endpoints until rollover is observed."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Callable


OBSERVER_VERSION = "omac_k2_active_endpoint_progress_observer_v1"
CAPTURE_VERSION = "omac_k2_active_endpoint_capture_v1"
CAPTURER_FILENAME = "capture_omac_k2_active_endpoints.py"
CAPTURER_SHA256 = (
    "0c4c6d625f813f01474a480f57e786f708430ee8e8a694f10de573d7b3d7f350"
)
ROLLOVER_ID = "omac_manifest_normalized_rollover_20260724T020820Z"
ROLLOVER_CONTROLLER_ID = "k2_to_omac_controller_manifest_normalized_20260724T020820Z"
RECEIPT_ABSENT_EXIT_CODE = 44
OUTPUT_LIMIT = 4096
SAFE_HOST = re.compile(r"^[A-Za-z0-9_.@-]+$")
SAFE_REMOTE_PATH = re.compile(r"^/[A-Za-z0-9_./+-]+$")
SUCCESSFUL_ROLLOVER_STATUSES = {
    "launched_normalized_manifest_same_version_receiver_with_guarded_downstream_chain",
    "launched_normalized_manifest_openrsync_fallback_with_guarded_downstream_chain",
}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def format_time(value: datetime | None = None) -> str:
    return (value or utc_now()).isoformat()


def parse_time(value: Any, label: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label}_timestamp_invalid") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{label}_timestamp_missing_timezone")
    return parsed.astimezone(timezone.utc)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def object_hash(value: dict[str, Any]) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def bounded(value: str) -> str:
    return value[-OUTPUT_LIMIT:]


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(value, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def require_zero_hours(value: dict[str, Any], label: str) -> None:
    for field in ("candidate_audio_hours", "counted_hours", "final_accepted_hours"):
        observed = value.get(field)
        if (
            isinstance(observed, bool)
            or not isinstance(observed, (int, float))
            or float(observed) != 0.0
        ):
            raise ValueError(f"{label}_{field}_not_zero")


def validate_host(value: str) -> str:
    if value.startswith("-") or not SAFE_HOST.fullmatch(value):
        raise ValueError("unsafe_omac_host")
    return value


def validate_remote_receipt_path(value: str) -> PurePosixPath:
    if not SAFE_REMOTE_PATH.fullmatch(value):
        raise ValueError("unsafe_remote_receipt_path")
    path = PurePosixPath(value)
    if ".." in path.parts:
        raise ValueError("unsafe_remote_receipt_path")
    return path


def validate_rollover_receipt(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("rollover_receipt_not_object")
    if (
        value.get("receipt_version")
        != "omac_manifest_normalized_serialized_rollover_v1"
        or value.get("status") not in SUCCESSFUL_ROLLOVER_STATUSES
        or value.get("controller_id") != ROLLOVER_CONTROLLER_ID
    ):
        raise ValueError("rollover_receipt_contract_mismatch")
    require_zero_hours(value, "rollover_receipt")
    return value


def build_receipt_probe_command(
    args: argparse.Namespace, remote_receipt: PurePosixPath
) -> list[str]:
    quoted_receipt = shlex.quote(str(remote_receipt))
    remote_command = (
        f"/bin/test -e {quoted_receipt} || exit {RECEIPT_ABSENT_EXIT_CODE}; "
        f"/bin/cat -- {quoted_receipt}"
    )
    return [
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
        args.omac_host,
        remote_command,
    ]


def poll_remote_receipt(
    args: argparse.Namespace, remote_receipt: PurePosixPath
) -> dict[str, Any]:
    try:
        result = subprocess.run(
            build_receipt_probe_command(args, remote_receipt),
            capture_output=True,
            text=True,
            timeout=args.ssh_timeout_sec,
        )
    except subprocess.TimeoutExpired as exc:
        return {
            "kind": "ssh_error",
            "returncode": 124,
            "stdout_tail": bounded(str(exc.stdout or "")),
            "stderr_tail": bounded(str(exc.stderr or "receipt probe timed out")),
        }
    common = {
        "returncode": result.returncode,
        "stdout_tail": bounded(result.stdout),
        "stderr_tail": bounded(result.stderr),
    }
    if result.returncode == RECEIPT_ABSENT_EXIT_CODE:
        return {**common, "kind": "absent"}
    if result.returncode != 0:
        return {**common, "kind": "ssh_error"}
    try:
        receipt = validate_rollover_receipt(json.loads(result.stdout))
    except json.JSONDecodeError as exc:
        raise ValueError("rollover_receipt_invalid_json") from exc
    return {**common, "kind": "present", "receipt": receipt}


def build_capture_command(
    args: argparse.Namespace, capture_id: str, output_dir: Path
) -> list[str]:
    return [
        sys.executable,
        str(args.capturer),
        "--output-dir",
        str(output_dir),
        "--capture-id",
        capture_id,
        "--omac-host",
        args.omac_host,
        "--k2-host",
        args.k2_host,
        "--ssh-bin",
        args.ssh_bin,
        "--ssh-timeout-sec",
        str(args.ssh_timeout_sec),
        "--max-cross-host-skew-sec",
        str(args.max_cross_host_skew_sec),
        "--max-capture-attempts",
        str(args.max_capture_attempts),
        "--retry-delay-sec",
        str(args.capture_probe_retry_delay_sec),
        "--omac-transfer-pid",
        str(args.omac_transfer_pid),
        "--omac-receiver-parent-pid",
        str(args.omac_receiver_parent_pid),
        "--omac-ssh-client-pid",
        str(args.omac_ssh_client_pid),
        "--omac-receiver-child-pid",
        str(args.omac_receiver_child_pid),
        "--k2-sender-parent-pid",
        str(args.k2_sender_parent_pid),
        "--k2-sender-pid",
        str(args.k2_sender_pid),
        "--destination-root",
        args.destination_root,
        "--source-root",
        args.source_root,
    ]


def invoke_capture(command: list[str], timeout_sec: float) -> dict[str, Any]:
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=timeout_sec
        )
    except subprocess.TimeoutExpired as exc:
        return {
            "returncode": 124,
            "stdout_tail": bounded(str(exc.stdout or "")),
            "stderr_tail": bounded(str(exc.stderr or "endpoint capture timed out")),
        }
    return {
        "returncode": result.returncode,
        "stdout_tail": bounded(result.stdout),
        "stderr_tail": bounded(result.stderr),
    }


def validate_capture_receipt(
    receipt_path: Path, capture_id: str, output_dir: Path
) -> dict[str, Any]:
    value = json.loads(receipt_path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("capture_receipt_not_object")
    if (
        value.get("capture_version") != CAPTURE_VERSION
        or value.get("status") != "captured_live_cross_endpoint_binding"
        or value.get("capture_id") != capture_id
        or value.get("transfer_completion_verified") is not False
    ):
        raise ValueError("capture_receipt_contract_mismatch")
    require_zero_hours(value, "capture_receipt")
    artifacts = value.get("artifacts")
    if not isinstance(artifacts, dict) or set(artifacts) != {
        "omac_receiver_endpoint",
        "k2_sender_endpoint",
    }:
        raise ValueError("capture_receipt_artifacts_mismatch")
    for artifact in artifacts.values():
        path = Path(str(artifact.get("path", ""))).resolve()
        if path.parent != output_dir.resolve() or not path.is_file():
            raise ValueError("capture_receipt_artifact_path_mismatch")
        if sha256_file(path) != artifact.get("sha256"):
            raise ValueError("capture_receipt_artifact_hash_mismatch")
    return value


def configuration(args: argparse.Namespace, capturer_sha256: str) -> dict[str, Any]:
    return {
        "capture_interval_sec": args.capture_interval_sec,
        "capture_probe_retry_delay_sec": args.capture_probe_retry_delay_sec,
        "capture_retry_sec": args.capture_retry_sec,
        "capturer": str(args.capturer.resolve()),
        "capturer_sha256": capturer_sha256,
        "catalog": str(args.catalog.resolve()),
        "destination_root": args.destination_root,
        "initial_delay_sec": args.initial_delay_sec,
        "k2_host": args.k2_host,
        "k2_sender_parent_pid": args.k2_sender_parent_pid,
        "k2_sender_pid": args.k2_sender_pid,
        "max_capture_attempts": args.max_capture_attempts,
        "max_cross_host_skew_sec": args.max_cross_host_skew_sec,
        "max_wait_sec": args.max_wait_sec,
        "omac_host": args.omac_host,
        "omac_receiver_child_pid": args.omac_receiver_child_pid,
        "omac_receiver_parent_pid": args.omac_receiver_parent_pid,
        "omac_ssh_client_pid": args.omac_ssh_client_pid,
        "omac_transfer_pid": args.omac_transfer_pid,
        "poll_interval_sec": args.poll_interval_sec,
        "remote_rollover_receipt": args.remote_rollover_receipt,
        "source_root": args.source_root,
        "ssh_bin": args.ssh_bin,
        "ssh_timeout_sec": args.ssh_timeout_sec,
    }


def base_state(
    config: dict[str, Any], config_sha256: str, started: datetime
) -> dict[str, Any]:
    return {
        "candidate_audio_hours": 0.0,
        "captures_completed": 0,
        "capture_errors_observed": 0,
        "configuration": config,
        "configuration_sha256": config_sha256,
        "counted_hours": 0.0,
        "counting_rule": (
            "Periodic endpoint captures prove transport liveness only and count no "
            "accepted corpus hours."
        ),
        "deadline_at": format_time(
            started + timedelta(seconds=float(config["max_wait_sec"]))
        ),
        "final_accepted_hours": 0.0,
        "next_capture_at": format_time(
            started + timedelta(seconds=float(config["initial_delay_sec"]))
        ),
        "observer_version": OBSERVER_VERSION,
        "operator_intervention_required_now": False,
        "polls_completed": 0,
        "safe_next_action": "continue_bounded_endpoint_observation",
        "ssh_errors_observed": 0,
        "started_at": format_time(started),
        "status": "waiting_for_capture_interval_or_rollover",
        "updated_at": format_time(started),
    }


def update_state(state: dict[str, Any], **changes: Any) -> dict[str, Any]:
    result = dict(state)
    result.update(changes)
    result["updated_at"] = format_time()
    return result


def validate_existing_state(
    state: dict[str, Any], config: dict[str, Any], config_sha256: str
) -> None:
    if state.get("observer_version") != OBSERVER_VERSION:
        raise ValueError("observer_state_version_mismatch")
    if state.get("configuration") != config:
        raise ValueError("observer_configuration_changed")
    if state.get("configuration_sha256") != config_sha256:
        raise ValueError("observer_configuration_hash_mismatch")
    require_zero_hours(state, "observer_state")
    parse_time(state.get("deadline_at"), "observer_deadline")
    parse_time(state.get("next_capture_at"), "next_capture")


def run_observer(
    args: argparse.Namespace,
    receipt_probe: Callable[
        [argparse.Namespace, PurePosixPath], dict[str, Any]
    ] = poll_remote_receipt,
    capture_invoker: Callable[[list[str], float], dict[str, Any]] = invoke_capture,
    sleeper: Callable[[float], None] = time.sleep,
) -> int:
    args.catalog = Path(args.catalog)
    args.state = Path(args.state)
    args.capturer = Path(args.capturer)
    validate_host(args.omac_host)
    validate_host(args.k2_host)
    remote_receipt = validate_remote_receipt_path(args.remote_rollover_receipt)
    for label, value in (
        ("poll_interval_sec", args.poll_interval_sec),
        ("capture_interval_sec", args.capture_interval_sec),
        ("max_wait_sec", args.max_wait_sec),
        ("capture_timeout_sec", args.capture_timeout_sec),
    ):
        if value <= 0:
            raise ValueError(f"{label}_must_be_positive")
    if args.initial_delay_sec < 0 or args.capture_retry_sec <= 0:
        raise ValueError("observer_delay_contract_invalid")
    if not args.capturer.is_file():
        raise ValueError("capturer_missing")
    capturer_sha256 = sha256_file(args.capturer)
    if capturer_sha256 != CAPTURER_SHA256:
        raise ValueError("capturer_hash_mismatch")

    config = configuration(args, capturer_sha256)
    config_sha256 = object_hash(config)
    lock_path = Path(f"{args.state}.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+", encoding="utf-8") as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 73
        if args.state.exists():
            state = json.loads(args.state.read_text(encoding="utf-8"))
            validate_existing_state(state, config, config_sha256)
            if state.get("status") == "rollover_receipt_observed":
                return 0
        else:
            state = base_state(config, config_sha256, utc_now())
            write_json_atomic(args.state, state)

        deadline = parse_time(state["deadline_at"], "observer_deadline")
        while True:
            now = utc_now()
            if now >= deadline:
                state = update_state(
                    state,
                    status="wait_deadline_exhausted",
                    operator_intervention_required_now=True,
                    safe_next_action="review_transfer_and_rollover_state",
                )
                write_json_atomic(args.state, state)
                return 75
            try:
                probe = receipt_probe(args, remote_receipt)
                state = update_state(
                    state,
                    polls_completed=int(state["polls_completed"]) + 1,
                    last_poll_at=format_time(now),
                    last_ssh_exit_code=probe["returncode"],
                    last_ssh_stdout_tail=probe["stdout_tail"],
                    last_ssh_stderr_tail=probe["stderr_tail"],
                )
                if probe["kind"] == "present":
                    state = update_state(
                        state,
                        status="rollover_receipt_observed",
                        rollover_receipt_observed_at=format_time(now),
                        rollover_receipt=probe["receipt"],
                        operator_intervention_required_now=False,
                        safe_next_action="allow_post_rollover_capture_chain_to_continue",
                    )
                    write_json_atomic(args.state, state)
                    return 0
                if probe["kind"] == "ssh_error":
                    state = update_state(
                        state,
                        status="waiting_after_ssh_error",
                        ssh_errors_observed=int(state["ssh_errors_observed"]) + 1,
                    )
            except Exception as exc:
                state = update_state(
                    state,
                    status="fatal_observer_failure",
                    failure=str(exc),
                    operator_intervention_required_now=True,
                    safe_next_action="review_observer_failure",
                )
                write_json_atomic(args.state, state)
                return 2

            next_capture = parse_time(state["next_capture_at"], "next_capture")
            if probe["kind"] == "absent" and now >= next_capture:
                capture_id = (
                    "omac_k2_active_endpoint_capture_"
                    + now.strftime("%Y%m%dT%H%M%SZ")
                )
                output_dir = args.catalog / capture_id
                try:
                    if sha256_file(args.capturer) != capturer_sha256:
                        raise ValueError("capturer_changed_before_execution")
                    if output_dir.exists():
                        raise ValueError("capture_output_already_exists")
                    command = build_capture_command(args, capture_id, output_dir)
                    capture_result = capture_invoker(command, args.capture_timeout_sec)
                    if capture_result["returncode"] != 0:
                        raise RuntimeError(
                            "endpoint_capture_failed: "
                            + capture_result["stderr_tail"]
                        )
                    receipt_path = output_dir / "capture_receipt.json"
                    receipt = validate_capture_receipt(
                        receipt_path, capture_id, output_dir
                    )
                    state = update_state(
                        state,
                        status="waiting_for_capture_interval_or_rollover",
                        captures_completed=int(state["captures_completed"]) + 1,
                        last_capture_at=receipt["captured_at"],
                        last_capture_id=capture_id,
                        last_capture_receipt=str(receipt_path.resolve()),
                        last_capture_receipt_sha256=sha256_file(receipt_path),
                        last_destination_audio_hex_prefix=receipt[
                            "endpoint_binding"
                        ]["destination_audio_hex_prefix"],
                        last_source_audio_hex_prefix=receipt["endpoint_binding"][
                            "source_audio_hex_prefix"
                        ],
                        next_capture_at=format_time(
                            now
                            + timedelta(seconds=float(args.capture_interval_sec))
                        ),
                    )
                except Exception as exc:
                    state = update_state(
                        state,
                        status="waiting_after_capture_error",
                        capture_errors_observed=int(
                            state["capture_errors_observed"]
                        )
                        + 1,
                        last_capture_error=str(exc),
                        next_capture_at=format_time(
                            now + timedelta(seconds=float(args.capture_retry_sec))
                        ),
                    )
            write_json_atomic(args.state, state)
            try:
                sleeper(args.poll_interval_sec)
            except KeyboardInterrupt:
                state = update_state(
                    state,
                    status="interrupted",
                    safe_next_action="resume_observer_with_same_configuration",
                )
                write_json_atomic(args.state, state)
                return 130


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    default_capturer = Path(__file__).with_name(CAPTURER_FILENAME)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--capturer", type=Path, default=default_capturer)
    parser.add_argument("--omac-host", default="omac")
    parser.add_argument("--k2-host", default="k2")
    parser.add_argument("--ssh-bin", default="ssh")
    parser.add_argument("--ssh-timeout-sec", type=float, default=45.0)
    parser.add_argument(
        "--remote-rollover-receipt",
        default=(
            "/Users/omac/nepali_tts_10000h/checkpoints/"
            f"{ROLLOVER_ID}.json"
        ),
    )
    parser.add_argument("--poll-interval-sec", type=float, default=60.0)
    parser.add_argument("--initial-delay-sec", type=float, default=1800.0)
    parser.add_argument("--capture-interval-sec", type=float, default=1800.0)
    parser.add_argument("--capture-retry-sec", type=float, default=300.0)
    parser.add_argument("--capture-timeout-sec", type=float, default=180.0)
    parser.add_argument("--max-wait-sec", type=float, default=86400.0)
    parser.add_argument("--max-cross-host-skew-sec", type=float, default=15.0)
    parser.add_argument("--max-capture-attempts", type=int, default=5)
    parser.add_argument(
        "--capture-probe-retry-delay-sec", type=float, default=1.0
    )
    parser.add_argument("--omac-transfer-pid", type=int, required=True)
    parser.add_argument("--omac-receiver-parent-pid", type=int, required=True)
    parser.add_argument("--omac-ssh-client-pid", type=int, required=True)
    parser.add_argument("--omac-receiver-child-pid", type=int, required=True)
    parser.add_argument("--k2-sender-parent-pid", type=int, required=True)
    parser.add_argument("--k2-sender-pid", type=int, required=True)
    parser.add_argument(
        "--destination-root",
        default="/Users/omac/nepali_tts_10000h/k2_mirror/asr_work",
    )
    parser.add_argument("--source-root", default="/Volumes/T9/asr_work")
    return parser.parse_args()


def main() -> int:
    return run_observer(parse_args())


if __name__ == "__main__":
    raise SystemExit(main())
