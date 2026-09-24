#!/usr/bin/env python3
"""Audit the local observer chain for the resumed OMAC transfer controller."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDIT_VERSION = "omac_resume_observer_launch_audit_v1"
LAUNCH_VERSION = "omac_resume_controller_liveness_followers_launch_v1"
ZERO_HOUR_FIELDS = ("candidate_audio_hours", "counted_hours", "final_accepted_hours")
SHA256_RE = re.compile(r"[0-9a-f]{64}")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def object_hash(value: dict[str, Any]) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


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
    os.replace(temporary, path)


def require_zero_hours(value: dict[str, Any], label: str) -> None:
    for field in ZERO_HOUR_FIELDS:
        if field not in value or float(value[field]) != 0.0:
            raise ValueError(f"{label} {field} must be present and zero")


def require_current_state(
    value: dict[str, Any],
    label: str,
    version_field: str,
    expected_version: str,
    allowed_statuses: set[str],
) -> dict[str, Any]:
    if value.get(version_field) != expected_version:
        raise ValueError(f"{label} version mismatch")
    require_zero_hours(value, label)
    if value.get("status") not in allowed_statuses:
        raise ValueError(f"{label} is not in a nonterminal observer state")
    if value.get("operator_intervention_required_now") is not False:
        raise ValueError(f"{label} unexpectedly requires intervention")
    if value.get("checkpoint_promotion_authorized", False) is not False:
        raise ValueError(f"{label} unexpectedly authorizes checkpoint promotion")
    configuration = value.get("configuration")
    if not isinstance(configuration, dict):
        raise ValueError(f"{label} configuration is missing")
    if object_hash(configuration) != value.get("configuration_sha256"):
        raise ValueError(f"{label} configuration hash mismatch")
    return configuration


def require_path(actual: Any, expected: Path, label: str) -> None:
    if Path(str(actual or "")).resolve() != expected.resolve():
        raise ValueError(f"{label} path mismatch")


def parse_time(value: Any, label: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError) as error:
        raise ValueError(f"{label} timestamp is invalid") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{label} timestamp is not timezone-aware")
    return parsed


def audit(
    launch_path: Path,
    watch_state_path: Path,
    classification_state_path: Path,
    strict_state_path: Path,
    cycle_state_path: Path,
    expected_controller_id: str,
    output: Path,
) -> dict[str, Any]:
    launch = load_json(launch_path)
    watch = load_json(watch_state_path)
    classification = load_json(classification_state_path)
    strict = load_json(strict_state_path)
    cycle = load_json(cycle_state_path)

    if launch.get("audit_version") != LAUNCH_VERSION:
        raise ValueError("launch version mismatch")
    if launch.get("status") != "verified_local_resume_controller_observer_chain_live":
        raise ValueError("launch status mismatch")
    require_zero_hours(launch, "launch")
    if launch.get("expected_controller_id") != expected_controller_id:
        raise ValueError("launch controller ID mismatch")
    if (
        launch.get("active_remote_chain_modified") is not False
        or launch.get("remote_state_changed_by_launch") is not False
        or launch.get("checkpoint_promotion_authorized") is not False
        or launch.get("additional_ssh_capture_watchers_started") != 0
        or launch.get("local_follower_count") != 3
    ):
        raise ValueError("launch mutation or single-watcher contract mismatch")

    launch_watch = launch.get("shared_watch") or {}
    if launch_watch.get("configuration_sha256") != watch.get("configuration_sha256"):
        raise ValueError("launch and current watch configurations differ")
    require_path(launch_watch.get("state"), watch_state_path, "launch watch state")
    require_current_state(
        watch,
        "watch state",
        "watch_version",
        "omac_job_liveness_watch_v1",
        {"ready", "capture_in_progress", "waiting_to_retry", "interrupted", "capture_succeeded"},
    )
    attempts_completed = watch.get("attempts_completed")
    if (
        isinstance(attempts_completed, bool)
        or not isinstance(attempts_completed, int)
        or attempts_completed < 0
    ):
        raise ValueError("watch attempts_completed is invalid")
    watch_observation = {
        "status": watch.get("status"),
        "attempts_completed": attempts_completed,
        "last_attempt_started_at": watch.get("last_attempt_started_at"),
        "last_attempt_finished_at": watch.get("last_attempt_finished_at"),
        "last_exit_code": watch.get("last_exit_code"),
        "next_attempt_not_before": watch.get("next_attempt_not_before"),
        "snapshot_created": isinstance(watch.get("snapshot"), dict),
    }
    if watch.get("status") == "waiting_to_retry":
        started = parse_time(watch.get("last_attempt_started_at"), "watch attempt start")
        finished = parse_time(watch.get("last_attempt_finished_at"), "watch attempt finish")
        next_attempt = parse_time(
            watch.get("next_attempt_not_before"), "watch next attempt"
        )
        if not (started <= finished < next_attempt):
            raise ValueError("watch retry timestamps are not monotonic")
        if watch.get("last_exit_code") != 75 or watch.get("snapshot") is not None:
            raise ValueError("watch transient retry state is inconsistent")

    classification_config = require_current_state(
        classification,
        "classification follower",
        "follower_version",
        "omac_liveness_watch_follower_v1",
        {"waiting_for_watch", "classification_in_progress", "classification_succeeded", "interrupted"},
    )
    strict_config = require_current_state(
        strict,
        "strict follower",
        "runner_version",
        "omac_liveness_strict_audit_follower_v1",
        {"waiting_for_classification", "strict_audit_in_progress", "strict_audit_succeeded", "interrupted"},
    )
    cycle_config = require_current_state(
        cycle,
        "cycle follower",
        "follower_version",
        "omac_liveness_cycle_receipt_follower_v1",
        {"waiting_for_cycle_completion", "cycle_receipt_sealed", "interrupted"},
    )

    launch_records = {
        "classification_follower": (classification_state_path, classification),
        "strict_follower": (strict_state_path, strict),
        "cycle_follower": (cycle_state_path, cycle),
    }
    for label, (state_path, state) in launch_records.items():
        record = launch.get(label) or {}
        require_path(record.get("state"), state_path, f"launch {label}")
        if record.get("configuration_sha256") != state.get("configuration_sha256"):
            raise ValueError(f"launch {label} configuration mismatch")
        if not SHA256_RE.fullmatch(str(record.get("state_sha256_at_capture") or "")):
            raise ValueError(f"launch {label} capture hash is invalid")
        source = Path(str(record.get("source") or "")).resolve(strict=True)
        if sha256_file(source) != record.get("source_sha256"):
            raise ValueError(f"launch {label} source hash mismatch")

    before_snapshot = Path(str(launch.get("before_snapshot") or "")).resolve(strict=True)
    if sha256_file(before_snapshot) != launch.get("before_snapshot_sha256"):
        raise ValueError("launch before-snapshot hash mismatch")
    require_path(classification_config.get("before_snapshot"), before_snapshot, "classification before snapshot")
    if classification_config.get("expected_before_sha256") != launch.get("before_snapshot_sha256"):
        raise ValueError("classification before-snapshot hash mismatch")
    if classification_config.get("expected_controller_id") != expected_controller_id:
        raise ValueError("classification controller ID mismatch")
    require_path(classification_config.get("watch_state"), watch_state_path, "classification watch state")
    if classification_config.get("expected_watch_configuration_sha256") != watch.get("configuration_sha256"):
        raise ValueError("classification watch configuration mismatch")

    policy = launch.get("policy") or {}
    policy_path = Path(str(policy.get("path") or "")).resolve(strict=True)
    if sha256_file(policy_path) != policy.get("sha256"):
        raise ValueError("launch policy hash mismatch")
    require_path(strict_config.get("classification_follower_state"), classification_state_path, "strict upstream")
    if strict_config.get("expected_classification_follower_configuration_sha256") != classification.get("configuration_sha256"):
        raise ValueError("strict follower upstream configuration mismatch")
    require_path(strict_config.get("policy"), policy_path, "strict policy")
    if strict_config.get("expected_policy_sha256") != policy.get("sha256"):
        raise ValueError("strict follower policy hash mismatch")

    require_path(cycle_config.get("watch_state"), watch_state_path, "cycle watch state")
    require_path(cycle_config.get("classifier_follower_state"), classification_state_path, "cycle classifier state")
    require_path(cycle_config.get("strict_follower_state"), strict_state_path, "cycle strict state")
    expected_cycle_hashes = {
        "expected_watch_configuration_sha256": watch.get("configuration_sha256"),
        "expected_classifier_configuration_sha256": classification.get("configuration_sha256"),
        "expected_strict_configuration_sha256": strict.get("configuration_sha256"),
        "expected_policy_sha256": policy.get("sha256"),
    }
    for field, expected in expected_cycle_hashes.items():
        if cycle_config.get(field) != expected:
            raise ValueError(f"cycle {field} mismatch")

    result = {
        "audit_version": AUDIT_VERSION,
        "status": "verified_resume_controller_observer_chain_configured",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "launch": str(launch_path.resolve()),
        "launch_sha256": sha256_file(launch_path),
        "expected_controller_id": expected_controller_id,
        "shared_watch_state": str(watch_state_path.resolve()),
        "shared_watch_configuration_sha256": watch.get("configuration_sha256"),
        "watch_observation": watch_observation,
        "additional_ssh_capture_watchers_started": 0,
        "local_follower_count": 3,
        "current_states": {
            "watch": {"status": watch.get("status"), "sha256": sha256_file(watch_state_path)},
            "classification": {"status": classification.get("status"), "sha256": sha256_file(classification_state_path)},
            "strict": {"status": strict.get("status"), "sha256": sha256_file(strict_state_path)},
            "cycle": {"status": cycle.get("status"), "sha256": sha256_file(cycle_state_path)},
        },
        "active_remote_chain_modified": False,
        "remote_state_changed_by_audit": False,
        "checkpoint_promotion_authorized": False,
        "operator_intervention_required_now": False,
        "safe_next_action": "wait_for_single_bounded_capture_watcher",
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "Observer configuration and hash validation do not verify transfer completion, "
            "authorize promotion, or count accepted corpus hours."
        ),
    }
    write_json_atomic(output, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--launch", type=Path, required=True)
    parser.add_argument("--watch-state", type=Path, required=True)
    parser.add_argument("--classification-state", type=Path, required=True)
    parser.add_argument("--strict-state", type=Path, required=True)
    parser.add_argument("--cycle-state", type=Path, required=True)
    parser.add_argument("--expected-controller-id", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(
        args.launch,
        args.watch_state,
        args.classification_state,
        args.strict_state,
        args.cycle_state,
        args.expected_controller_id,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
