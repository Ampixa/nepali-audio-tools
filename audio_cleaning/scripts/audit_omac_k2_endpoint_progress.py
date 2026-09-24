#!/usr/bin/env python3
"""Compare two atomic OMAC/k2 endpoint captures without inferring completion."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any


AUDIT_VERSION = "omac_k2_endpoint_progress_audit_v1"
CAPTURE_VERSION = "omac_k2_active_endpoint_capture_v1"
OMAC_OBSERVATION_VERSION = "omac_receiver_endpoint_observation_v1"
K2_OBSERVATION_VERSION = "k2_sender_endpoint_observation_v1"
OBSERVER_VERSION = "omac_k2_active_endpoint_progress_observer_v1"
CAPTURE_FILENAMES = {
    "capture_receipt.json",
    "k2_sender_endpoint.json",
    "omac_receiver_endpoint.json",
}
ALLOWED_OBSERVER_STATUSES = {
    "waiting_for_capture_interval_or_rollover",
    "rollover_receipt_observed",
}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_time(value: Any, label: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label}_timestamp_invalid") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{label}_timestamp_missing_timezone")
    return parsed.astimezone(timezone.utc)


def load_object(path: Path, label: str) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{label}_invalid_json") from exc
    if not isinstance(value, dict):
        raise ValueError(f"{label}_not_object")
    return value


def require_zero_hours(value: dict[str, Any], label: str) -> None:
    for field in ("candidate_audio_hours", "counted_hours", "final_accepted_hours"):
        observed = value.get(field)
        if (
            isinstance(observed, bool)
            or not isinstance(observed, (int, float))
            or float(observed) != 0.0
        ):
            raise ValueError(f"{label}_{field}_not_zero")


def require_live_process(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{label}_process_missing")
    if (
        not isinstance(value.get("pid"), int)
        or not isinstance(value.get("ppid"), int)
        or value.get("live") is not True
        or str(value.get("state", "")).startswith("Z")
    ):
        raise ValueError(f"{label}_process_not_live")
    return value


def validate_artifact(
    artifact: Any, expected_path: Path, label: str
) -> dict[str, str]:
    if not isinstance(artifact, dict):
        raise ValueError(f"{label}_artifact_missing")
    path = Path(str(artifact.get("path", ""))).resolve()
    if path != expected_path.resolve() or not path.is_file() or path.is_symlink():
        raise ValueError(f"{label}_artifact_path_mismatch")
    digest = sha256_file(path)
    if artifact.get("sha256") != digest:
        raise ValueError(f"{label}_artifact_hash_mismatch")
    return {"path": str(path), "sha256": digest}


def validate_capture(capture_dir: Path, label: str) -> dict[str, Any]:
    capture_dir = capture_dir.resolve()
    if not capture_dir.is_dir() or capture_dir.is_symlink():
        raise ValueError(f"{label}_capture_directory_invalid")
    entries = list(capture_dir.iterdir())
    if (
        {entry.name for entry in entries} != CAPTURE_FILENAMES
        or any(not entry.is_file() or entry.is_symlink() for entry in entries)
    ):
        raise ValueError(f"{label}_capture_file_set_mismatch")

    receipt_path = capture_dir / "capture_receipt.json"
    omac_path = capture_dir / "omac_receiver_endpoint.json"
    k2_path = capture_dir / "k2_sender_endpoint.json"
    receipt = load_object(receipt_path, f"{label}_receipt")
    omac = load_object(omac_path, f"{label}_omac")
    k2 = load_object(k2_path, f"{label}_k2")

    capture_id = capture_dir.name
    if (
        receipt.get("capture_version") != CAPTURE_VERSION
        or receipt.get("status") != "captured_live_cross_endpoint_binding"
        or receipt.get("capture_id") != capture_id
        or receipt.get("remote_action")
        != "read_only_process_socket_and_open_file_observation"
        or receipt.get("transfer_completion_verified") is not False
    ):
        raise ValueError(f"{label}_receipt_contract_mismatch")
    require_zero_hours(receipt, f"{label}_receipt")
    if (
        isinstance(receipt.get("capture_attempt"), bool)
        or not isinstance(receipt.get("capture_attempt"), int)
        or receipt["capture_attempt"] < 1
    ):
        raise ValueError(f"{label}_capture_attempt_invalid")

    artifacts = receipt.get("artifacts")
    if not isinstance(artifacts, dict) or set(artifacts) != {
        "omac_receiver_endpoint",
        "k2_sender_endpoint",
    }:
        raise ValueError(f"{label}_receipt_artifact_set_mismatch")
    artifact_refs = {
        "receipt": {"path": str(receipt_path), "sha256": sha256_file(receipt_path)},
        "omac_receiver_endpoint": validate_artifact(
            artifacts["omac_receiver_endpoint"], omac_path, f"{label}_omac"
        ),
        "k2_sender_endpoint": validate_artifact(
            artifacts["k2_sender_endpoint"], k2_path, f"{label}_k2"
        ),
    }

    if (
        omac.get("observation_version") != OMAC_OBSERVATION_VERSION
        or omac.get("status") != "captured_live_omac_receiver_endpoint"
        or omac.get("remote_action")
        != "read_only_process_socket_and_open_file_observation"
        or omac.get("file_probe_exit_code") != 0
        or omac.get("socket_probe_exit_code") != 0
        or omac.get("transfer_completion_verified") is not False
    ):
        raise ValueError(f"{label}_omac_contract_mismatch")
    if (
        k2.get("observation_version") != K2_OBSERVATION_VERSION
        or k2.get("status") != "captured_live_k2_sender_endpoint"
        or k2.get("remote_action")
        != "read_only_process_socket_and_open_file_observation"
        or k2.get("file_probe_exit_code") != 0
        or k2.get("socket_probe_exit_code") != 0
        or k2.get("transfer_completion_verified") is not False
    ):
        raise ValueError(f"{label}_k2_contract_mismatch")
    require_zero_hours(omac, f"{label}_omac")
    require_zero_hours(k2, f"{label}_k2")

    omac_processes = omac.get("processes")
    k2_processes = k2.get("processes")
    if not isinstance(omac_processes, dict) or not isinstance(k2_processes, dict):
        raise ValueError(f"{label}_process_set_missing")
    receiver_parent = require_live_process(
        omac_processes.get("receiver_parent"), f"{label}_receiver_parent"
    )
    receiver_child = require_live_process(
        omac_processes.get("receiver_child"), f"{label}_receiver_child"
    )
    ssh_client = require_live_process(
        omac_processes.get("ssh_client"), f"{label}_ssh_client"
    )
    sender_parent = require_live_process(
        k2_processes.get("sender_parent"), f"{label}_sender_parent"
    )
    sender = require_live_process(k2_processes.get("sender"), f"{label}_sender")
    if (
        receiver_child["ppid"] != receiver_parent["pid"]
        or ssh_client["ppid"] != receiver_parent["pid"]
        or sender["ppid"] != sender_parent["pid"]
    ):
        raise ValueError(f"{label}_process_chain_mismatch")
    process_identity = {
        "omac_transfer_pid": receiver_parent["ppid"],
        "omac_receiver_parent_pid": receiver_parent["pid"],
        "omac_receiver_child_pid": receiver_child["pid"],
        "omac_ssh_client_pid": ssh_client["pid"],
        "k2_sender_parent_pid": sender_parent["pid"],
        "k2_sender_pid": sender["pid"],
    }

    destination_files = omac.get("active_destination_files")
    source_files = k2.get("active_source_files")
    if not isinstance(destination_files, list) or len(destination_files) != 1:
        raise ValueError(f"{label}_destination_file_count_mismatch")
    if not isinstance(source_files, list) or len(source_files) != 1:
        raise ValueError(f"{label}_source_file_count_mismatch")
    destination_file = destination_files[0]
    source_file = source_files[0]
    if (
        not isinstance(destination_file, dict)
        or not str(destination_file.get("fd", "")).endswith(("u", "w"))
        or not isinstance(source_file, dict)
        or not str(source_file.get("fd", "")).endswith("r")
    ):
        raise ValueError(f"{label}_file_access_contract_mismatch")
    for file_value, file_label in (
        (destination_file, "destination"),
        (source_file, "source"),
    ):
        file_path = PurePosixPath(str(file_value.get("path", "")))
        if (
            not file_path.is_absolute()
            or ".." in file_path.parts
            or file_path.parent.name != file_value.get("audio_hex_prefix")
        ):
            raise ValueError(f"{label}_{file_label}_path_prefix_mismatch")

    omac_socket = omac.get("socket")
    k2_socket = k2.get("socket")
    if (
        not isinstance(omac_socket, dict)
        or not isinstance(k2_socket, dict)
        or omac_socket.get("state") != "ESTABLISHED"
        or k2_socket.get("state") != "ESTABLISHED"
        or omac_socket.get("local") != k2_socket.get("remote")
        or omac_socket.get("remote") != k2_socket.get("local")
    ):
        raise ValueError(f"{label}_cross_endpoint_socket_mismatch")
    socket_identity = {
        "k2_endpoint": f"{k2_socket['local']}->{k2_socket['remote']}",
        "omac_endpoint": f"{omac_socket['local']}->{omac_socket['remote']}",
    }

    binding = receipt.get("endpoint_binding")
    if not isinstance(binding, dict):
        raise ValueError(f"{label}_endpoint_binding_missing")
    expected_binding = {
        "destination_audio_hex_prefix": destination_file.get("audio_hex_prefix"),
        "destination_path": destination_file.get("path"),
        "k2_endpoint": socket_identity["k2_endpoint"],
        "omac_endpoint": socket_identity["omac_endpoint"],
        "source_audio_hex_prefix": source_file.get("audio_hex_prefix"),
        "source_path": source_file.get("path"),
    }
    for field, expected in expected_binding.items():
        if binding.get(field) != expected:
            raise ValueError(f"{label}_endpoint_binding_{field}_mismatch")
    omac_time = parse_time(omac.get("captured_at"), f"{label}_omac")
    k2_time = parse_time(k2.get("captured_at"), f"{label}_k2")
    observed_skew = abs((k2_time - omac_time).total_seconds())
    supplied_skew = binding.get("capture_separation_seconds")
    if (
        isinstance(supplied_skew, bool)
        or not isinstance(supplied_skew, (int, float))
        or abs(float(supplied_skew) - observed_skew) > 0.000001
    ):
        raise ValueError(f"{label}_capture_separation_mismatch")
    receipt_time = parse_time(receipt.get("captured_at"), f"{label}_receipt")
    latest_endpoint_time = max(omac_time, k2_time)
    receipt_lag_seconds = (receipt_time - latest_endpoint_time).total_seconds()
    if receipt_lag_seconds < 0 or receipt_lag_seconds > 60:
        raise ValueError(f"{label}_receipt_timestamp_order_mismatch")

    return {
        "artifact_refs": artifact_refs,
        "binding": binding,
        "capture_attempt": receipt["capture_attempt"],
        "capture_id": capture_id,
        "captured_at": receipt_time,
        "process_identity": process_identity,
        "receipt_sha256": artifact_refs["receipt"]["sha256"],
        "socket_identity": socket_identity,
    }


def map_manifest_member(
    source_path: Any, source_root: str, manifest_path: Path, label: str
) -> dict[str, Any]:
    root = source_root.rstrip("/")
    source = str(source_path)
    if not root.startswith("/") or not source.startswith(root + "/"):
        raise ValueError(f"{label}_source_path_outside_root")
    relative_text = source[len(root) + 1 :]
    relative = PurePosixPath(relative_text)
    if not relative.parts or ".." in relative.parts or relative.is_absolute():
        raise ValueError(f"{label}_relative_source_path_invalid")
    member = relative.parts[0] + "/"

    raw_lines = manifest_path.read_text(encoding="utf-8").splitlines()
    data_entries: list[tuple[int, str]] = []
    for line_number, line in enumerate(raw_lines, start=1):
        if not line or line.startswith("#"):
            continue
        if line != line.strip():
            raise ValueError("manifest_entry_has_surrounding_whitespace")
        data_entries.append((line_number, line))
    matches = [
        (ordinal, line_number)
        for ordinal, (line_number, entry) in enumerate(data_entries, start=1)
        if entry == member
    ]
    if len(matches) != 1:
        raise ValueError(f"{label}_manifest_member_match_count_{len(matches)}")
    ordinal, line_number = matches[0]
    return {
        "data_entry_count": len(data_entries),
        "data_entry_ordinal": ordinal,
        "matching_member_count": 1,
        "matching_top_level_member": member,
        "raw_manifest_line_number": line_number,
        "relative_source_path": relative_text,
        "source_path_is_within_matching_member": True,
    }


def validate_observer(
    heartbeat_path: Path, current: dict[str, Any], expected_source_root: str
) -> tuple[dict[str, Any], dict[str, str]]:
    heartbeat_path = heartbeat_path.resolve()
    if not heartbeat_path.is_file() or heartbeat_path.is_symlink():
        raise ValueError("observer_heartbeat_invalid")
    heartbeat = load_object(heartbeat_path, "observer_heartbeat")
    if (
        heartbeat.get("observer_version") != OBSERVER_VERSION
        or heartbeat.get("status") not in ALLOWED_OBSERVER_STATUSES
        or heartbeat.get("operator_intervention_required_now") is not False
    ):
        raise ValueError("observer_heartbeat_contract_mismatch")
    require_zero_hours(heartbeat, "observer_heartbeat")
    if (
        heartbeat.get("last_capture_id") != current["capture_id"]
        or Path(str(heartbeat.get("last_capture_receipt", ""))).resolve()
        != Path(current["artifact_refs"]["receipt"]["path"])
        or heartbeat.get("last_capture_receipt_sha256")
        != current["receipt_sha256"]
        or heartbeat.get("last_source_audio_hex_prefix")
        != current["binding"]["source_audio_hex_prefix"]
        or heartbeat.get("last_destination_audio_hex_prefix")
        != current["binding"]["destination_audio_hex_prefix"]
    ):
        raise ValueError("observer_current_capture_binding_mismatch")
    if (
        not isinstance(heartbeat.get("captures_completed"), int)
        or heartbeat["captures_completed"] < 1
        or heartbeat.get("capture_errors_observed") != 0
        or heartbeat.get("ssh_errors_observed") != 0
    ):
        raise ValueError("observer_error_or_count_contract_mismatch")
    configuration = heartbeat.get("configuration")
    if not isinstance(configuration, dict):
        raise ValueError("observer_configuration_missing")
    source_root = str(configuration.get("source_root", "")).rstrip("/")
    destination_root = str(configuration.get("destination_root", "")).rstrip("/")
    if (
        source_root != expected_source_root.rstrip("/")
        or not current["binding"]["source_path"].startswith(source_root + "/")
        or not destination_root.startswith("/")
        or not current["binding"]["destination_path"].startswith(
            destination_root + "/"
        )
    ):
        raise ValueError("observer_configuration_path_root_mismatch")
    for field, expected in current["process_identity"].items():
        if configuration.get(field) != expected:
            raise ValueError(f"observer_configuration_{field}_mismatch")
    if parse_time(
        heartbeat.get("updated_at"), "observer_heartbeat"
    ) < current["captured_at"]:
        raise ValueError("observer_heartbeat_predates_current_capture")
    return heartbeat, {
        "path": str(heartbeat_path),
        "sha256": sha256_file(heartbeat_path),
    }


def artifact_entry(path: Path) -> dict[str, str]:
    path = path.resolve()
    return {"path": str(path), "sha256": sha256_file(path)}


def write_json_atomic_create(path: Path, value: dict[str, Any]) -> None:
    path = path.resolve()
    if path.exists():
        raise FileExistsError(f"output already exists: {path}")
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
        os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def build_audit(args: argparse.Namespace) -> dict[str, Any]:
    prior = validate_capture(Path(args.prior_capture_dir), "prior")
    current = validate_capture(Path(args.current_capture_dir), "current")
    interval_seconds = (current["captured_at"] - prior["captured_at"]).total_seconds()
    if interval_seconds <= 0:
        raise ValueError("capture_order_not_strictly_increasing")
    if prior["process_identity"] != current["process_identity"]:
        raise ValueError("capture_process_identity_changed")
    if prior["socket_identity"] != current["socket_identity"]:
        raise ValueError("capture_socket_identity_changed")

    manifest_path = Path(args.manifest).resolve()
    if not manifest_path.is_file() or manifest_path.is_symlink():
        raise ValueError("manifest_invalid")
    prior_cursor = map_manifest_member(
        prior["binding"]["source_path"],
        args.source_root,
        manifest_path,
        "prior",
    )
    current_cursor = map_manifest_member(
        current["binding"]["source_path"],
        args.source_root,
        manifest_path,
        "current",
    )
    observer, observer_ref = validate_observer(
        Path(args.observer_heartbeat), current, args.source_root
    )
    source_changed = (
        prior["binding"]["source_path"] != current["binding"]["source_path"]
    )
    destination_changed = (
        prior["binding"]["destination_path"]
        != current["binding"]["destination_path"]
    )
    status = (
        "validated_same_process_endpoint_change"
        if source_changed or destination_changed
        else "validated_same_process_endpoint_observation_without_path_change"
    )

    artifacts: dict[str, dict[str, str]] = {
        "auditor_source": artifact_entry(Path(__file__)),
        "manifest": artifact_entry(manifest_path),
        "observer_heartbeat": observer_ref,
    }
    for prefix, capture in (("prior", prior), ("current", current)):
        for name, reference in capture["artifact_refs"].items():
            artifacts[f"{prefix}_{name}"] = reference

    return {
        "artifacts": artifacts,
        "audit_version": AUDIT_VERSION,
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "counting_rule": (
            "Endpoint comparisons prove bounded transport liveness only. They do not "
            "establish transferred bytes, files, completion, corpus eligibility, or "
            "accepted audio hours."
        ),
        "current_capture": {
            "capture_attempt": current["capture_attempt"],
            "capture_id": current["capture_id"],
            "captured_at": current["captured_at"].isoformat(),
            "destination_audio_hex_prefix": current["binding"][
                "destination_audio_hex_prefix"
            ],
            "destination_path": current["binding"]["destination_path"],
            "receipt_sha256": current["receipt_sha256"],
            "source_audio_hex_prefix": current["binding"]["source_audio_hex_prefix"],
            "source_path": current["binding"]["source_path"],
        },
        "final_accepted_hours": 0.0,
        "generated_at": utc_now().isoformat(),
        "interpretation_limits": {
            "broad_destination_scan_used": False,
            "current_member_completion_inferred": False,
            "hex_prefix_change_is_byte_progress": False,
            "hex_prefix_change_is_completion_percentage": False,
            "hex_prefix_change_is_file_progress": False,
            "manifest_ordinal_is_completion_percentage": False,
            "remaining_duration_inferred": False,
            "transfer_completion_inferred": False,
        },
        "manifest_cursor": {
            "current": current_cursor,
            "member_changed": (
                prior_cursor["matching_top_level_member"]
                != current_cursor["matching_top_level_member"]
            ),
            "prior": prior_cursor,
        },
        "observed_continuity": {
            "capture_interval_seconds": interval_seconds,
            "destination_audio_hex_prefix_changed": (
                prior["binding"]["destination_audio_hex_prefix"]
                != current["binding"]["destination_audio_hex_prefix"]
            ),
            "destination_path_changed": destination_changed,
            "process_identity": current["process_identity"],
            "same_exact_reverse_socket_observed": True,
            "same_transfer_process_ids_observed": True,
            "socket_identity": current["socket_identity"],
            "source_audio_hex_prefix_changed": (
                prior["binding"]["source_audio_hex_prefix"]
                != current["binding"]["source_audio_hex_prefix"]
            ),
            "source_path_changed": source_changed,
        },
        "observer_heartbeat": {
            "capture_errors_observed": observer["capture_errors_observed"],
            "captures_completed": observer["captures_completed"],
            "operator_intervention_required_now": False,
            "polls_completed": observer["polls_completed"],
            "ssh_errors_observed": observer["ssh_errors_observed"],
            "status": observer["status"],
            "updated_at": observer["updated_at"],
        },
        "operator_intervention_required_now": False,
        "prior_capture": {
            "capture_attempt": prior["capture_attempt"],
            "capture_id": prior["capture_id"],
            "captured_at": prior["captured_at"].isoformat(),
            "destination_audio_hex_prefix": prior["binding"][
                "destination_audio_hex_prefix"
            ],
            "destination_path": prior["binding"]["destination_path"],
            "receipt_sha256": prior["receipt_sha256"],
            "source_audio_hex_prefix": prior["binding"]["source_audio_hex_prefix"],
            "source_path": prior["binding"]["source_path"],
        },
        "safe_next_action": (
            "continue_bounded_endpoint_observation_until_the_exact_normalized_"
            "rollover_receipt_appears"
        ),
        "status": status,
        "transfer_completion_verified": False,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--prior-capture-dir", type=Path, required=True)
    parser.add_argument("--current-capture-dir", type=Path, required=True)
    parser.add_argument("--observer-heartbeat", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--source-root", default="/Volumes/T9/asr_work")
    parser.add_argument("--output", type=Path, required=True)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    audit = build_audit(args)
    write_json_atomic_create(args.output, audit)
    print(f"audit={args.output.resolve()}")
    print(f"status={audit['status']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
