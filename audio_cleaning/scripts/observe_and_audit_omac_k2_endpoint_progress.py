#!/usr/bin/env python3
"""Audit each new local endpoint capture until rollover or a bounded deadline."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable


COMPANION_VERSION = "omac_k2_endpoint_progress_audit_companion_v1"
SOURCE_OBSERVER_VERSION = "omac_k2_active_endpoint_progress_observer_v1"
AUDIT_VERSION = "omac_k2_endpoint_progress_audit_v1"
AUDITOR_FILENAME = "audit_omac_k2_endpoint_progress.py"
AUDITOR_SHA256 = (
    "c16c8d272455836084eefbebd91fc341c2d381fe194411d7f3d51a471fda05c3"
)
CAPTURE_PREFIX = "omac_k2_active_endpoint_capture_"
HEARTBEAT_PREFIX = "omac_k2_active_endpoint_progress_observer_heartbeat_for_capture_"
AUDIT_PREFIX = "omac_k2_endpoint_progress_audit_"
WAITING_SOURCE_STATUSES = {"waiting_for_capture_interval_or_rollover"}
ROLLOVER_SOURCE_STATUS = "rollover_receipt_observed"
AUDIT_STATUSES = {
    "validated_same_process_endpoint_change",
    "validated_same_process_endpoint_observation_without_path_change",
}
AUDIT_ARTIFACT_NAMES = {
    "auditor_source",
    "current_k2_sender_endpoint",
    "current_omac_receiver_endpoint",
    "current_receipt",
    "manifest",
    "observer_heartbeat",
    "prior_k2_sender_endpoint",
    "prior_omac_receiver_endpoint",
    "prior_receipt",
}
CAPTURE_SUFFIX_RE = re.compile(r"^\d{8}T\d{6}Z$")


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


def load_object_bytes(path: Path, label: str) -> tuple[dict[str, Any], bytes]:
    try:
        payload = path.read_bytes()
    except OSError as exc:
        raise ValueError(f"{label}_unreadable") from exc
    try:
        value = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{label}_invalid_json") from exc
    if not isinstance(value, dict):
        raise ValueError(f"{label}_not_object")
    return value, payload


def require_zero_hours(value: dict[str, Any], label: str) -> None:
    for field in ("candidate_audio_hours", "counted_hours", "final_accepted_hours"):
        observed = value.get(field)
        if (
            isinstance(observed, bool)
            or not isinstance(observed, (int, float))
            or float(observed) != 0.0
        ):
            raise ValueError(f"{label}_{field}_not_zero")


def write_bytes_atomic_create(path: Path, payload: bytes) -> None:
    path = path.resolve()
    if path.exists():
        raise FileExistsError(f"output already exists: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path = path.resolve()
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


def capture_suffix(capture_id: str) -> str:
    if not capture_id.startswith(CAPTURE_PREFIX):
        raise ValueError("capture_id_prefix_mismatch")
    suffix = capture_id[len(CAPTURE_PREFIX) :]
    if not CAPTURE_SUFFIX_RE.fullmatch(suffix):
        raise ValueError("capture_id_timestamp_invalid")
    try:
        datetime.strptime(suffix, "%Y%m%dT%H%M%SZ")
    except ValueError as exc:
        raise ValueError("capture_id_timestamp_invalid") from exc
    return suffix


def validate_seed(args: argparse.Namespace) -> dict[str, Any]:
    seed_capture_dir = (args.catalog / args.seed_capture_id).resolve()
    seed_receipt = seed_capture_dir / "capture_receipt.json"
    seed_audit = args.seed_audit.resolve()
    if (
        capture_suffix(args.seed_capture_id) == ""
        or not seed_capture_dir.is_dir()
        or not seed_receipt.is_file()
        or not seed_audit.is_file()
    ):
        raise ValueError("seed_artifact_missing")
    audit, _ = load_object_bytes(seed_audit, "seed_audit")
    if (
        audit.get("audit_version") != AUDIT_VERSION
        or audit.get("status") not in AUDIT_STATUSES
        or audit.get("current_capture", {}).get("capture_id")
        != args.seed_capture_id
        or audit.get("transfer_completion_verified") is not False
    ):
        raise ValueError("seed_audit_contract_mismatch")
    require_zero_hours(audit, "seed_audit")
    receipt_hash = sha256_file(seed_receipt)
    if audit["current_capture"].get("receipt_sha256") != receipt_hash:
        raise ValueError("seed_audit_receipt_hash_mismatch")
    artifacts = audit.get("artifacts")
    if not isinstance(artifacts, dict) or set(artifacts) != AUDIT_ARTIFACT_NAMES:
        raise ValueError("seed_audit_artifact_set_mismatch")
    for artifact in artifacts.values():
        if not isinstance(artifact, dict):
            raise ValueError("seed_audit_artifact_not_object")
        path = Path(str(artifact.get("path", ""))).resolve()
        if (
            not path.is_file()
            or path.is_symlink()
            or artifact.get("sha256") != sha256_file(path)
        ):
            raise ValueError("seed_audit_artifact_hash_mismatch")
    if (
        Path(str(artifacts["auditor_source"].get("path", ""))).resolve()
        != args.auditor.resolve()
        or artifacts["auditor_source"].get("sha256") != AUDITOR_SHA256
    ):
        raise ValueError("seed_audit_auditor_binding_mismatch")
    return {
        "audit_path": str(seed_audit),
        "audit_sha256": sha256_file(seed_audit),
        "capture_id": args.seed_capture_id,
        "capture_receipt": str(seed_receipt),
        "capture_receipt_sha256": receipt_hash,
    }


def configuration(
    args: argparse.Namespace,
    auditor_sha256: str,
    companion_sha256: str,
    seed: dict[str, Any],
) -> dict[str, Any]:
    return {
        "auditor": str(args.auditor.resolve()),
        "auditor_sha256": auditor_sha256,
        "catalog": str(args.catalog.resolve()),
        "companion_source": str(Path(__file__).resolve()),
        "companion_source_sha256": companion_sha256,
        "endpoint_observer_state": str(args.endpoint_observer_state.resolve()),
        "manifest": str(args.manifest.resolve()),
        "manifest_sha256": sha256_file(args.manifest),
        "max_wait_sec": args.max_wait_sec,
        "poll_interval_sec": args.poll_interval_sec,
        "seed_audit": seed["audit_path"],
        "seed_audit_sha256": seed["audit_sha256"],
        "seed_capture_id": seed["capture_id"],
        "seed_capture_receipt_sha256": seed["capture_receipt_sha256"],
        "source_root": args.source_root,
    }


def base_state(
    config: dict[str, Any], config_sha256: str, seed: dict[str, Any], started: datetime
) -> dict[str, Any]:
    return {
        "audits_completed": 0,
        "audit_errors_observed": 0,
        "candidate_audio_hours": 0.0,
        "companion_version": COMPANION_VERSION,
        "configuration": config,
        "configuration_sha256": config_sha256,
        "counted_hours": 0.0,
        "counting_rule": (
            "Automatic endpoint progress audits prove bounded transport liveness only "
            "and count no accepted corpus hours."
        ),
        "deadline_at": format_time(
            started + timedelta(seconds=float(config["max_wait_sec"]))
        ),
        "final_accepted_hours": 0.0,
        "last_audit": seed["audit_path"],
        "last_audit_sha256": seed["audit_sha256"],
        "last_audited_capture_id": seed["capture_id"],
        "last_audited_capture_receipt_sha256": seed["capture_receipt_sha256"],
        "operator_intervention_required_now": False,
        "polls_completed": 0,
        "safe_next_action": "wait_for_new_endpoint_capture_or_rollover",
        "started_at": format_time(started),
        "status": "waiting_for_new_endpoint_capture_or_rollover",
        "updated_at": format_time(started),
    }


def validate_existing_state(
    state: dict[str, Any], config: dict[str, Any], config_sha256: str
) -> None:
    if state.get("companion_version") != COMPANION_VERSION:
        raise ValueError("companion_state_version_mismatch")
    if state.get("configuration") != config:
        raise ValueError("companion_configuration_changed")
    if state.get("configuration_sha256") != config_sha256:
        raise ValueError("companion_configuration_hash_mismatch")
    require_zero_hours(state, "companion_state")
    parse_time(state.get("deadline_at"), "companion_deadline")


def validate_source_state(
    value: dict[str, Any], catalog: Path
) -> dict[str, Any]:
    if value.get("observer_version") != SOURCE_OBSERVER_VERSION:
        raise ValueError("source_observer_version_mismatch")
    require_zero_hours(value, "source_observer")
    status = value.get("status")
    if status not in WAITING_SOURCE_STATUSES | {ROLLOVER_SOURCE_STATUS}:
        raise ValueError("source_observer_status_not_auditable")
    if value.get("operator_intervention_required_now") is not False:
        raise ValueError("source_observer_requires_intervention")
    for field in (
        "captures_completed",
        "capture_errors_observed",
        "polls_completed",
        "ssh_errors_observed",
    ):
        if (
            isinstance(value.get(field), bool)
            or not isinstance(value.get(field), int)
            or value[field] < 0
        ):
            raise ValueError(f"source_observer_{field}_invalid")
    if value["capture_errors_observed"] != 0 or value["ssh_errors_observed"] != 0:
        raise ValueError("source_observer_error_counter_nonzero")
    if status == ROLLOVER_SOURCE_STATUS:
        return {"status": status}

    capture_id = str(value.get("last_capture_id", ""))
    capture_suffix(capture_id)
    capture_dir = (catalog / capture_id).resolve()
    receipt = capture_dir / "capture_receipt.json"
    if (
        not capture_dir.is_dir()
        or not receipt.is_file()
        or Path(str(value.get("last_capture_receipt", ""))).resolve() != receipt
        or value.get("last_capture_receipt_sha256") != sha256_file(receipt)
    ):
        raise ValueError("source_observer_capture_binding_mismatch")
    return {
        "capture_dir": capture_dir,
        "capture_id": capture_id,
        "capture_receipt_sha256": value["last_capture_receipt_sha256"],
        "captures_completed": value["captures_completed"],
        "status": status,
    }


def build_audit_command(
    args: argparse.Namespace,
    prior_capture_id: str,
    current_capture_id: str,
    heartbeat: Path,
    output: Path,
) -> list[str]:
    return [
        sys.executable,
        str(args.auditor.resolve()),
        "--prior-capture-dir",
        str((args.catalog / prior_capture_id).resolve()),
        "--current-capture-dir",
        str((args.catalog / current_capture_id).resolve()),
        "--observer-heartbeat",
        str(heartbeat.resolve()),
        "--manifest",
        str(args.manifest.resolve()),
        "--source-root",
        args.source_root,
        "--output",
        str(output.resolve()),
    ]


def invoke_auditor(command: list[str], timeout_sec: float) -> dict[str, Any]:
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=timeout_sec
        )
    except subprocess.TimeoutExpired as exc:
        return {
            "returncode": 124,
            "stderr": str(exc.stderr or "auditor timed out")[-4096:],
            "stdout": str(exc.stdout or "")[-4096:],
        }
    return {
        "returncode": result.returncode,
        "stderr": result.stderr[-4096:],
        "stdout": result.stdout[-4096:],
    }


def validate_audit_output(
    audit_path: Path,
    prior_capture_id: str,
    current_capture_id: str,
    heartbeat_path: Path,
    auditor_path: Path,
    catalog: Path,
    manifest_path: Path,
) -> dict[str, Any]:
    audit_path = audit_path.resolve()
    audit, _ = load_object_bytes(audit_path, "progress_audit")
    if (
        audit.get("audit_version") != AUDIT_VERSION
        or audit.get("status") not in AUDIT_STATUSES
        or audit.get("prior_capture", {}).get("capture_id") != prior_capture_id
        or audit.get("current_capture", {}).get("capture_id") != current_capture_id
        or audit.get("transfer_completion_verified") is not False
    ):
        raise ValueError("progress_audit_contract_mismatch")
    require_zero_hours(audit, "progress_audit")
    artifacts = audit.get("artifacts")
    if not isinstance(artifacts, dict) or set(artifacts) != AUDIT_ARTIFACT_NAMES:
        raise ValueError("progress_audit_artifact_set_mismatch")
    expected_bindings = {
        "auditor_source": auditor_path.resolve(),
        "current_k2_sender_endpoint": (
            catalog / current_capture_id / "k2_sender_endpoint.json"
        ).resolve(),
        "current_omac_receiver_endpoint": (
            catalog / current_capture_id / "omac_receiver_endpoint.json"
        ).resolve(),
        "current_receipt": (
            catalog / current_capture_id / "capture_receipt.json"
        ).resolve(),
        "manifest": manifest_path.resolve(),
        "observer_heartbeat": heartbeat_path.resolve(),
        "prior_k2_sender_endpoint": (
            catalog / prior_capture_id / "k2_sender_endpoint.json"
        ).resolve(),
        "prior_omac_receiver_endpoint": (
            catalog / prior_capture_id / "omac_receiver_endpoint.json"
        ).resolve(),
        "prior_receipt": (
            catalog / prior_capture_id / "capture_receipt.json"
        ).resolve(),
    }
    for name, expected_path in expected_bindings.items():
        artifact = artifacts.get(name)
        if (
            not isinstance(artifact, dict)
            or Path(str(artifact.get("path", ""))).resolve() != expected_path
            or artifact.get("sha256") != sha256_file(expected_path)
        ):
            raise ValueError(f"progress_audit_{name}_binding_mismatch")
    if (
        audit["prior_capture"].get("receipt_sha256")
        != artifacts["prior_receipt"]["sha256"]
        or audit["current_capture"].get("receipt_sha256")
        != artifacts["current_receipt"]["sha256"]
    ):
        raise ValueError("progress_audit_receipt_hash_binding_mismatch")
    for artifact in artifacts.values():
        if not isinstance(artifact, dict):
            raise ValueError("progress_audit_artifact_not_object")
        path = Path(str(artifact.get("path", ""))).resolve()
        if (
            not path.is_file()
            or path.is_symlink()
            or artifact.get("sha256") != sha256_file(path)
        ):
            raise ValueError("progress_audit_artifact_hash_mismatch")
    return audit


def updated(state: dict[str, Any], **changes: Any) -> dict[str, Any]:
    result = dict(state)
    result.update(changes)
    result["updated_at"] = format_time()
    return result


def run_companion(
    args: argparse.Namespace,
    audit_invoker: Callable[[list[str], float], dict[str, Any]] = invoke_auditor,
    sleeper: Callable[[float], None] = time.sleep,
) -> int:
    args.catalog = args.catalog.resolve()
    args.state = args.state.resolve()
    args.auditor = args.auditor.resolve()
    args.endpoint_observer_state = args.endpoint_observer_state.resolve()
    args.manifest = args.manifest.resolve()
    args.seed_audit = args.seed_audit.resolve()
    for label, value in (
        ("poll_interval_sec", args.poll_interval_sec),
        ("max_wait_sec", args.max_wait_sec),
        ("audit_timeout_sec", args.audit_timeout_sec),
    ):
        if value <= 0:
            raise ValueError(f"{label}_must_be_positive")
    for path, label in (
        (args.catalog, "catalog"),
        (args.auditor, "auditor"),
        (args.endpoint_observer_state, "endpoint_observer_state"),
        (args.manifest, "manifest"),
    ):
        if not path.exists() or path.is_symlink():
            raise ValueError(f"{label}_missing_or_symlink")
    auditor_sha256 = sha256_file(args.auditor)
    if auditor_sha256 != AUDITOR_SHA256:
        raise ValueError("auditor_hash_mismatch")
    companion_source = Path(__file__).resolve()
    companion_sha256 = sha256_file(companion_source)
    seed = validate_seed(args)
    config = configuration(args, auditor_sha256, companion_sha256, seed)
    config_sha256 = object_hash(config)

    lock_path = Path(f"{args.state}.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+", encoding="utf-8") as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 73
        if args.state.exists():
            state, _ = load_object_bytes(args.state, "companion_state")
            validate_existing_state(state, config, config_sha256)
            if state.get("status") == "source_rollover_observed":
                return 0
        else:
            state = base_state(config, config_sha256, seed, utc_now())
            write_json_atomic(args.state, state)

        deadline = parse_time(state["deadline_at"], "companion_deadline")
        while True:
            now = utc_now()
            if now >= deadline:
                state = updated(
                    state,
                    status="wait_deadline_exhausted",
                    operator_intervention_required_now=True,
                    safe_next_action="review_endpoint_observer_and_rollover_state",
                )
                write_json_atomic(args.state, state)
                return 75
            try:
                if sha256_file(args.auditor) != auditor_sha256:
                    raise ValueError("auditor_changed_before_execution")
                if sha256_file(companion_source) != companion_sha256:
                    raise ValueError("companion_changed_before_execution")
                if sha256_file(args.manifest) != config["manifest_sha256"]:
                    raise ValueError("manifest_changed_before_execution")
                source, source_payload = load_object_bytes(
                    args.endpoint_observer_state, "source_observer"
                )
                observed = validate_source_state(source, args.catalog)
                state = updated(
                    state,
                    polls_completed=int(state["polls_completed"]) + 1,
                    last_poll_at=format_time(now),
                    source_observer_status=observed["status"],
                    source_observer_updated_at=source.get("updated_at"),
                    source_observer_polls_completed=source.get("polls_completed"),
                    source_observer_captures_completed=source.get(
                        "captures_completed"
                    ),
                )
                if observed["status"] == ROLLOVER_SOURCE_STATUS:
                    state = updated(
                        state,
                        status="source_rollover_observed",
                        operator_intervention_required_now=False,
                        safe_next_action="allow_post_rollover_audit_chain_to_continue",
                    )
                    write_json_atomic(args.state, state)
                    return 0

                current_capture_id = observed["capture_id"]
                prior_capture_id = str(state["last_audited_capture_id"])
                if current_capture_id != prior_capture_id:
                    current_suffix = capture_suffix(current_capture_id)
                    prior_suffix = capture_suffix(prior_capture_id)
                    if current_suffix <= prior_suffix:
                        raise ValueError("source_capture_id_not_newer")
                    heartbeat = (
                        args.catalog / f"{HEARTBEAT_PREFIX}{current_suffix}.json"
                    )
                    audit_output = args.catalog / f"{AUDIT_PREFIX}{current_suffix}.json"
                    write_bytes_atomic_create(heartbeat, source_payload)
                    command = build_audit_command(
                        args,
                        prior_capture_id,
                        current_capture_id,
                        heartbeat,
                        audit_output,
                    )
                    result = audit_invoker(command, args.audit_timeout_sec)
                    if result.get("returncode") != 0:
                        raise RuntimeError(
                            "endpoint_progress_auditor_failed: "
                            + str(result.get("stderr", ""))[-2048:]
                        )
                    audit = validate_audit_output(
                        audit_output,
                        prior_capture_id,
                        current_capture_id,
                        heartbeat,
                        args.auditor,
                        args.catalog,
                        args.manifest,
                    )
                    state = updated(
                        state,
                        audits_completed=int(state["audits_completed"]) + 1,
                        last_audit=str(audit_output.resolve()),
                        last_audit_sha256=sha256_file(audit_output),
                        last_audit_status=audit["status"],
                        last_audited_at=audit["generated_at"],
                        last_audited_capture_id=current_capture_id,
                        last_audited_capture_receipt_sha256=observed[
                            "capture_receipt_sha256"
                        ],
                        last_observer_heartbeat=str(heartbeat.resolve()),
                        last_observer_heartbeat_sha256=sha256_file(heartbeat),
                        status="waiting_for_new_endpoint_capture_or_rollover",
                    )
            except Exception as exc:
                state = updated(
                    state,
                    audit_errors_observed=int(state["audit_errors_observed"]) + 1,
                    failure=str(exc),
                    operator_intervention_required_now=True,
                    safe_next_action="review_automatic_endpoint_progress_audit_failure",
                    status="fatal_audit_companion_failure",
                )
                write_json_atomic(args.state, state)
                return 2
            write_json_atomic(args.state, state)
            try:
                sleeper(args.poll_interval_sec)
            except KeyboardInterrupt:
                state = updated(
                    state,
                    status="interrupted",
                    safe_next_action="resume_companion_with_same_configuration",
                )
                write_json_atomic(args.state, state)
                return 130


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    default_auditor = Path(__file__).with_name(AUDITOR_FILENAME)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--endpoint-observer-state", type=Path, required=True)
    parser.add_argument("--auditor", type=Path, default=default_auditor)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--source-root", default="/Volumes/T9/asr_work")
    parser.add_argument("--seed-capture-id", required=True)
    parser.add_argument("--seed-audit", type=Path, required=True)
    parser.add_argument("--poll-interval-sec", type=float, default=60.0)
    parser.add_argument("--max-wait-sec", type=float, default=86400.0)
    parser.add_argument("--audit-timeout-sec", type=float, default=60.0)
    return parser.parse_args()


def main() -> int:
    return run_companion(parse_args())


if __name__ == "__main__":
    raise SystemExit(main())
