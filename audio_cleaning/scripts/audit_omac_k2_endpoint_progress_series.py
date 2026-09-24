#!/usr/bin/env python3
"""Validate a contiguous series of zero-hour OMAC/k2 endpoint progress audits."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SERIES_VERSION = "omac_k2_endpoint_progress_series_audit_v1"
PAIR_AUDIT_VERSION = "omac_k2_endpoint_progress_audit_v1"
PAIR_AUDIT_PREFIX = "omac_k2_endpoint_progress_audit_"
CAPTURE_PREFIX = "omac_k2_active_endpoint_capture_"
PAIR_STATUSES = {
    "validated_same_process_endpoint_change",
    "validated_same_process_endpoint_observation_without_path_change",
}
PAIR_ARTIFACT_NAMES = {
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
PROCESS_FIELDS = {
    "k2_sender_parent_pid",
    "k2_sender_pid",
    "omac_receiver_child_pid",
    "omac_receiver_parent_pid",
    "omac_ssh_client_pid",
    "omac_transfer_pid",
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


def validate_artifacts(
    audit: dict[str, Any], label: str
) -> dict[str, dict[str, str]]:
    artifacts = audit.get("artifacts")
    if not isinstance(artifacts, dict) or set(artifacts) != PAIR_ARTIFACT_NAMES:
        raise ValueError(f"{label}_artifact_set_mismatch")
    validated: dict[str, dict[str, str]] = {}
    for name, artifact in artifacts.items():
        if not isinstance(artifact, dict):
            raise ValueError(f"{label}_{name}_artifact_not_object")
        path = Path(str(artifact.get("path", ""))).resolve()
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"{label}_{name}_artifact_path_invalid")
        digest = sha256_file(path)
        if artifact.get("sha256") != digest:
            raise ValueError(f"{label}_{name}_artifact_hash_mismatch")
        validated[name] = {"path": str(path), "sha256": digest}
    return validated


def validate_capture_summary(
    value: Any, label: str
) -> tuple[dict[str, Any], datetime]:
    if not isinstance(value, dict):
        raise ValueError(f"{label}_capture_not_object")
    required_strings = {
        "capture_id",
        "destination_audio_hex_prefix",
        "destination_path",
        "receipt_sha256",
        "source_audio_hex_prefix",
        "source_path",
    }
    if any(not isinstance(value.get(field), str) or not value[field] for field in required_strings):
        raise ValueError(f"{label}_capture_field_invalid")
    if not value["capture_id"].startswith(CAPTURE_PREFIX):
        raise ValueError(f"{label}_capture_id_invalid")
    if (
        isinstance(value.get("capture_attempt"), bool)
        or not isinstance(value.get("capture_attempt"), int)
        or value["capture_attempt"] < 1
    ):
        raise ValueError(f"{label}_capture_attempt_invalid")
    return value, parse_time(value.get("captured_at"), f"{label}_capture")


def validate_cursor(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{label}_cursor_not_object")
    if (
        not isinstance(value.get("data_entry_count"), int)
        or value["data_entry_count"] <= 0
        or not isinstance(value.get("data_entry_ordinal"), int)
        or not 1 <= value["data_entry_ordinal"] <= value["data_entry_count"]
        or value.get("matching_member_count") != 1
        or value.get("source_path_is_within_matching_member") is not True
        or not isinstance(value.get("matching_top_level_member"), str)
        or not value["matching_top_level_member"].endswith("/")
    ):
        raise ValueError(f"{label}_cursor_contract_mismatch")
    return value


def validate_socket(value: Any, label: str) -> dict[str, str]:
    if not isinstance(value, dict) or set(value) != {"k2_endpoint", "omac_endpoint"}:
        raise ValueError(f"{label}_socket_identity_mismatch")
    k2 = str(value["k2_endpoint"])
    omac = str(value["omac_endpoint"])
    if "->" not in k2 or "->" not in omac:
        raise ValueError(f"{label}_socket_format_invalid")
    k2_local, k2_remote = k2.split("->", 1)
    omac_local, omac_remote = omac.split("->", 1)
    if k2_local != omac_remote or k2_remote != omac_local:
        raise ValueError(f"{label}_socket_not_exact_reverse")
    return {"k2_endpoint": k2, "omac_endpoint": omac}


def validate_pair(path: Path, index: int) -> dict[str, Any]:
    path = path.resolve()
    label = f"pair_{index:03d}"
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"{label}_audit_path_invalid")
    audit = load_object(path, label)
    if (
        audit.get("audit_version") != PAIR_AUDIT_VERSION
        or audit.get("status") not in PAIR_STATUSES
        or audit.get("transfer_completion_verified") is not False
    ):
        raise ValueError(f"{label}_audit_contract_mismatch")
    require_zero_hours(audit, label)
    artifacts = validate_artifacts(audit, label)
    prior, prior_time = validate_capture_summary(audit.get("prior_capture"), f"{label}_prior")
    current, current_time = validate_capture_summary(
        audit.get("current_capture"), f"{label}_current"
    )
    if current_time <= prior_time:
        raise ValueError(f"{label}_capture_order_invalid")
    expected_filename = (
        PAIR_AUDIT_PREFIX + current["capture_id"][len(CAPTURE_PREFIX) :] + ".json"
    )
    if path.name != expected_filename:
        raise ValueError(f"{label}_audit_filename_mismatch")
    if (
        prior["receipt_sha256"] != artifacts["prior_receipt"]["sha256"]
        or current["receipt_sha256"] != artifacts["current_receipt"]["sha256"]
    ):
        raise ValueError(f"{label}_receipt_hash_binding_mismatch")

    continuity = audit.get("observed_continuity")
    if not isinstance(continuity, dict):
        raise ValueError(f"{label}_continuity_missing")
    interval = continuity.get("capture_interval_seconds")
    expected_interval = (current_time - prior_time).total_seconds()
    if (
        isinstance(interval, bool)
        or not isinstance(interval, (int, float))
        or abs(float(interval) - expected_interval) > 0.000001
        or continuity.get("same_transfer_process_ids_observed") is not True
        or continuity.get("same_exact_reverse_socket_observed") is not True
    ):
        raise ValueError(f"{label}_continuity_contract_mismatch")
    process_identity = continuity.get("process_identity")
    if (
        not isinstance(process_identity, dict)
        or set(process_identity) != PROCESS_FIELDS
        or any(
            isinstance(value, bool) or not isinstance(value, int) or value <= 0
            for value in process_identity.values()
        )
    ):
        raise ValueError(f"{label}_process_identity_mismatch")
    socket_identity = validate_socket(continuity.get("socket_identity"), label)

    manifest = audit.get("manifest_cursor")
    if not isinstance(manifest, dict):
        raise ValueError(f"{label}_manifest_cursor_missing")
    prior_cursor = validate_cursor(manifest.get("prior"), f"{label}_prior")
    current_cursor = validate_cursor(manifest.get("current"), f"{label}_current")
    member_changed = (
        prior_cursor["matching_top_level_member"]
        != current_cursor["matching_top_level_member"]
    )
    if manifest.get("member_changed") is not member_changed:
        raise ValueError(f"{label}_manifest_member_change_mismatch")

    heartbeat = audit.get("observer_heartbeat")
    if (
        not isinstance(heartbeat, dict)
        or not isinstance(heartbeat.get("captures_completed"), int)
        or heartbeat["captures_completed"] <= 0
        or heartbeat.get("capture_errors_observed") != 0
        or heartbeat.get("ssh_errors_observed") != 0
        or heartbeat.get("operator_intervention_required_now") is not False
    ):
        raise ValueError(f"{label}_observer_heartbeat_contract_mismatch")
    return {
        "artifacts": artifacts,
        "audit_path": path,
        "audit_sha256": sha256_file(path),
        "auditor_source": artifacts["auditor_source"],
        "current": current,
        "current_cursor": current_cursor,
        "current_time": current_time,
        "interval_seconds": expected_interval,
        "manifest": artifacts["manifest"],
        "observer_capture_counter": heartbeat["captures_completed"],
        "prior": prior,
        "prior_cursor": prior_cursor,
        "prior_time": prior_time,
        "process_identity": process_identity,
        "socket_identity": socket_identity,
        "status": audit["status"],
    }


def build_series(audit_paths: list[Path]) -> dict[str, Any]:
    if not audit_paths:
        raise ValueError("at_least_one_pair_audit_required")
    resolved = [path.resolve() for path in audit_paths]
    if len(set(resolved)) != len(resolved):
        raise ValueError("duplicate_pair_audit_path")
    pairs = [validate_pair(path, index) for index, path in enumerate(resolved, 1)]
    baseline_process = pairs[0]["process_identity"]
    baseline_socket = pairs[0]["socket_identity"]
    baseline_auditor = pairs[0]["auditor_source"]
    baseline_manifest = pairs[0]["manifest"]
    for index, pair in enumerate(pairs, 1):
        if pair["process_identity"] != baseline_process:
            raise ValueError(f"pair_{index:03d}_process_identity_changed")
        if pair["socket_identity"] != baseline_socket:
            raise ValueError(f"pair_{index:03d}_socket_identity_changed")
        if pair["auditor_source"] != baseline_auditor:
            raise ValueError(f"pair_{index:03d}_auditor_source_changed")
        if pair["manifest"] != baseline_manifest:
            raise ValueError(f"pair_{index:03d}_manifest_changed")
        if pair["observer_capture_counter"] != index:
            raise ValueError(f"pair_{index:03d}_observer_capture_counter_not_contiguous")
        if index > 1:
            previous = pairs[index - 2]
            if pair["prior"] != previous["current"]:
                raise ValueError(f"pair_{index:03d}_capture_chain_gap")
            if pair["prior_cursor"] != previous["current_cursor"]:
                raise ValueError(f"pair_{index:03d}_manifest_cursor_chain_gap")

    captures = [pairs[0]["prior"]] + [pair["current"] for pair in pairs]
    capture_times = [pairs[0]["prior_time"]] + [
        pair["current_time"] for pair in pairs
    ]
    total_elapsed = (capture_times[-1] - capture_times[0]).total_seconds()
    summed_intervals = sum(pair["interval_seconds"] for pair in pairs)
    if abs(total_elapsed - summed_intervals) > 0.000001:
        raise ValueError("series_interval_sum_mismatch")
    member_sequence = [pairs[0]["prior_cursor"]["matching_top_level_member"]] + [
        pair["current_cursor"]["matching_top_level_member"] for pair in pairs
    ]

    artifacts: dict[str, dict[str, str]] = {
        "series_auditor_source": {
            "path": str(Path(__file__).resolve()),
            "sha256": sha256_file(Path(__file__).resolve()),
        }
    }
    for index, pair in enumerate(pairs, 1):
        artifacts[f"pair_audit_{index:03d}"] = {
            "path": str(pair["audit_path"]),
            "sha256": pair["audit_sha256"],
        }
    return {
        "artifacts": artifacts,
        "audit_version": SERIES_VERSION,
        "candidate_audio_hours": 0.0,
        "capture_chain": {
            "capture_count": len(captures),
            "capture_ids": [capture["capture_id"] for capture in captures],
            "capture_receipt_sha256s": [
                capture["receipt_sha256"] for capture in captures
            ],
            "destination_audio_hex_prefixes": [
                capture["destination_audio_hex_prefix"] for capture in captures
            ],
            "first_capture_at": capture_times[0].isoformat(),
            "first_capture_id": captures[0]["capture_id"],
            "last_capture_at": capture_times[-1].isoformat(),
            "last_capture_id": captures[-1]["capture_id"],
            "pair_audit_count": len(pairs),
            "process_identity": baseline_process,
            "same_exact_reverse_socket_across_series": True,
            "same_transfer_process_ids_across_series": True,
            "socket_identity": baseline_socket,
            "source_audio_hex_prefixes": [
                capture["source_audio_hex_prefix"] for capture in captures
            ],
            "source_observer_capture_counters": [
                pair["observer_capture_counter"] for pair in pairs
            ],
            "source_observer_capture_counters_contiguous_from_one": True,
            "summed_pair_intervals_seconds": summed_intervals,
            "total_elapsed_seconds": total_elapsed,
        },
        "counted_hours": 0.0,
        "counting_rule": (
            "A contiguous endpoint-audit series proves bounded transport liveness "
            "only. It does not establish copied bytes, files, completion, corpus "
            "eligibility, or accepted audio hours."
        ),
        "final_accepted_hours": 0.0,
        "generated_at": utc_now().isoformat(),
        "interpretation_limits": {
            "broad_destination_scan_used": False,
            "current_member_completion_inferred": False,
            "hex_prefix_sequence_is_byte_progress": False,
            "hex_prefix_sequence_is_completion_percentage": False,
            "hex_prefix_sequence_is_file_progress": False,
            "manifest_ordinal_is_completion_percentage": False,
            "remaining_duration_inferred": False,
            "transfer_completion_inferred": False,
        },
        "manifest_series": {
            "current_data_entry_count": pairs[-1]["current_cursor"][
                "data_entry_count"
            ],
            "current_data_entry_ordinal": pairs[-1]["current_cursor"][
                "data_entry_ordinal"
            ],
            "current_top_level_member": member_sequence[-1],
            "member_sequence": member_sequence,
            "top_level_member_transition_count": sum(
                left != right
                for left, right in zip(member_sequence, member_sequence[1:])
            ),
        },
        "operator_intervention_required_now": False,
        "pair_audits": [
            {
                "audit_path": str(pair["audit_path"]),
                "audit_sha256": pair["audit_sha256"],
                "current_capture_id": pair["current"]["capture_id"],
                "interval_seconds": pair["interval_seconds"],
                "observer_capture_counter": pair["observer_capture_counter"],
                "prior_capture_id": pair["prior"]["capture_id"],
                "status": pair["status"],
            }
            for pair in pairs
        ],
        "safe_next_action": (
            "continue_bounded_unattended_capture_and_audit_cycles_until_the_"
            "exact_rollover_receipt_appears"
        ),
        "status": "validated_contiguous_same_process_endpoint_progress_series",
        "transfer_completion_verified": False,
    }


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


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--audit", action="append", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    series = build_series(args.audit)
    write_json_atomic_create(args.output, series)
    print(f"series_audit={args.output.resolve()}")
    print(f"capture_count={series['capture_chain']['capture_count']}")
    print(f"pair_audit_count={series['capture_chain']['pair_audit_count']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
