#!/usr/bin/env python3
"""Record immutable audits when the local endpoint observer chain changes state."""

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


COMPANION_VERSION = "omac_k2_endpoint_observer_chain_companion_v1"
AUDIT_VERSION = "omac_k2_endpoint_observer_chain_audit_v1"
CHAIN_AUDITOR_SHA256 = (
    "f8cd29b71cb9c73e19113ff412354b62b4379015162b579d619e262b6c849728"
)
CAPTURE_PREFIX = "omac_k2_active_endpoint_capture_"
CAPTURE_SUFFIX_RE = re.compile(r"^\d{8}T\d{6}Z$")
STAGES = ("endpoint", "pair", "series")
VERSIONS = {
    "endpoint": "omac_k2_active_endpoint_progress_observer_v1",
    "pair": "omac_k2_endpoint_progress_audit_companion_v1",
    "series": "omac_k2_endpoint_progress_series_companion_v1",
}
WAITING_STATUSES = {
    "endpoint": "waiting_for_capture_interval_or_rollover",
    "pair": "waiting_for_new_endpoint_capture_or_rollover",
    "series": "waiting_for_new_pair_audit_or_rollover",
}
ROLLOVER_STATUSES = {
    "endpoint": "rollover_receipt_observed",
    "pair": "source_rollover_observed",
    "series": "source_rollover_observed",
}
STATUS_SLUGS = {
    "verified_synchronized_live_observer_chain": "synchronized",
    "verified_live_observer_chain_with_pair_lag": "pair_lag",
    "verified_live_observer_chain_with_series_lag": "series_lag",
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


def load_object(path: Path, label: str) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"{label}_unreadable") from exc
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


def nonnegative_int(value: Any, label: str, *, positive: bool = False) -> int:
    minimum = 1 if positive else 0
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"{label}_invalid")
    return value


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


def classify_position(position: dict[str, Any]) -> str:
    endpoint_id = str(position["endpoint_capture_id"])
    pair_id = str(position["pair_capture_id"])
    series_id = str(position["series_capture_id"])
    endpoint_suffix = capture_suffix(endpoint_id)
    pair_suffix = capture_suffix(pair_id)
    series_suffix = capture_suffix(series_id)
    if pair_suffix > endpoint_suffix or series_suffix > pair_suffix:
        raise ValueError("downstream_capture_id_ahead_of_upstream")
    if endpoint_id == pair_id == series_id:
        return "verified_synchronized_live_observer_chain"
    if endpoint_suffix > pair_suffix and pair_id == series_id:
        return "verified_live_observer_chain_with_pair_lag"
    if endpoint_id == pair_id and pair_suffix > series_suffix:
        return "verified_live_observer_chain_with_series_lag"
    raise ValueError("observer_chain_capture_gap_exceeds_one_stage")


def observe_position(args: argparse.Namespace) -> dict[str, Any]:
    paths = {
        "endpoint": args.endpoint_state,
        "pair": args.pair_state,
        "series": args.series_state,
    }
    values = {stage: load_object(paths[stage], f"{stage}_state") for stage in STAGES}
    for stage, value in values.items():
        require_zero_hours(value, f"{stage}_state")
        version = value.get("observer_version", value.get("companion_version"))
        if version != VERSIONS[stage]:
            raise ValueError(f"{stage}_state_version_mismatch")
    statuses = {stage: values[stage].get("status") for stage in STAGES}
    rollover_stages = [
        stage for stage in STAGES if statuses[stage] == ROLLOVER_STATUSES[stage]
    ]
    if rollover_stages:
        return {
            "rollover": True,
            "rollover_stages": rollover_stages,
            "statuses": statuses,
        }
    if any(statuses[stage] != WAITING_STATUSES[stage] for stage in STAGES):
        raise ValueError("observer_chain_source_status_not_auditable")

    endpoint = values["endpoint"]
    pair = values["pair"]
    series = values["series"]
    position = {
        "endpoint_capture_count": nonnegative_int(
            endpoint.get("captures_completed"),
            "endpoint_capture_count",
            positive=True,
        ),
        "endpoint_capture_id": str(endpoint.get("last_capture_id", "")),
        "pair_audits_completed": nonnegative_int(
            pair.get("audits_completed"), "pair_audits_completed"
        ),
        "pair_capture_id": str(pair.get("last_audited_capture_id", "")),
        "series_completed": nonnegative_int(
            series.get("series_completed"), "series_completed"
        ),
        "series_pair_audit_count": nonnegative_int(
            series.get("last_pair_audit_count"),
            "series_pair_audit_count",
            positive=True,
        ),
        "series_capture_id": str(series.get("last_series_capture_id", "")),
    }
    position["expected_status"] = classify_position(position)
    position["observation_key"] = object_hash(position)
    position["rollover"] = False
    return position


def build_auditor_command(
    args: argparse.Namespace, output: Path
) -> list[str]:
    return [
        sys.executable,
        str(args.auditor),
        "--endpoint-state",
        str(args.endpoint_state),
        "--pair-state",
        str(args.pair_state),
        "--series-state",
        str(args.series_state),
        "--endpoint-launch",
        str(args.endpoint_launch),
        "--pair-launch",
        str(args.pair_launch),
        "--series-launch",
        str(args.series_launch),
        "--max-state-age-sec",
        str(args.max_state_age_sec),
        "--output",
        str(output),
    ]


def invoke_auditor(command: list[str], timeout_sec: float) -> dict[str, Any]:
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=timeout_sec
        )
    except subprocess.TimeoutExpired as exc:
        return {
            "returncode": 124,
            "stderr": str(exc.stderr or "observer-chain auditor timed out")[-4096:],
            "stdout": str(exc.stdout or "")[-4096:],
        }
    return {
        "returncode": result.returncode,
        "stderr": result.stderr[-4096:],
        "stdout": result.stdout[-4096:],
    }


def validate_audit(
    path: Path,
    args: argparse.Namespace,
    position: dict[str, Any],
    auditor_sha256: str,
) -> dict[str, Any]:
    path = path.resolve()
    if not path.is_file() or path.is_symlink():
        raise ValueError("observer_chain_audit_missing_or_symlink")
    value = load_object(path, "observer_chain_audit")
    require_zero_hours(value, "observer_chain_audit")
    chain = value.get("chain")
    snapshots = value.get("state_snapshots")
    artifacts = value.get("artifacts")
    if (
        value.get("audit_version") != AUDIT_VERSION
        or value.get("status") != position["expected_status"]
        or value.get("transfer_completion_verified") is not False
        or value.get("operator_intervention_required_now") is not False
        or not isinstance(chain, dict)
        or not isinstance(snapshots, dict)
        or not isinstance(artifacts, dict)
    ):
        raise ValueError("observer_chain_audit_contract_mismatch")
    expected_chain = {
        "endpoint_capture_count": position["endpoint_capture_count"],
        "endpoint_capture_id": position["endpoint_capture_id"],
        "pair_audits_completed": position["pair_audits_completed"],
        "pair_capture_id": position["pair_capture_id"],
        "series_completed": position["series_completed"],
        "series_pair_audit_count": position["series_pair_audit_count"],
        "series_capture_id": position["series_capture_id"],
    }
    if any(chain.get(field) != observed for field, observed in expected_chain.items()):
        raise ValueError("observer_chain_audit_position_mismatch")
    state_paths = {
        "endpoint": args.endpoint_state,
        "pair": args.pair_state,
        "series": args.series_state,
    }
    if any(
        Path(str(snapshots.get(stage, {}).get("path", ""))).resolve()
        != state_paths[stage]
        for stage in STAGES
    ):
        raise ValueError("observer_chain_audit_state_path_mismatch")
    auditor_artifact = artifacts.get("auditor_source")
    if (
        not isinstance(auditor_artifact, dict)
        or Path(str(auditor_artifact.get("path", ""))).resolve() != args.auditor
        or auditor_artifact.get("sha256") != auditor_sha256
    ):
        raise ValueError("observer_chain_auditor_artifact_mismatch")
    return {
        "path": str(path),
        "sha256": sha256_file(path),
        "status": value["status"],
    }


def configuration(
    args: argparse.Namespace,
    companion_sha256: str,
    auditor_sha256: str,
) -> dict[str, Any]:
    return {
        "auditor": str(args.auditor),
        "auditor_sha256": auditor_sha256,
        "auditor_timeout_sec": args.auditor_timeout_sec,
        "catalog": str(args.catalog),
        "companion_source": str(Path(__file__).resolve()),
        "companion_source_sha256": companion_sha256,
        "endpoint_launch": str(args.endpoint_launch),
        "endpoint_state": str(args.endpoint_state),
        "max_state_age_sec": args.max_state_age_sec,
        "max_wait_sec": args.max_wait_sec,
        "pair_launch": str(args.pair_launch),
        "pair_state": str(args.pair_state),
        "poll_interval_sec": args.poll_interval_sec,
        "series_launch": str(args.series_launch),
        "series_state": str(args.series_state),
    }


def base_state(
    config: dict[str, Any], config_sha256: str, started: datetime
) -> dict[str, Any]:
    return {
        "audits_completed": 0,
        "candidate_audio_hours": 0.0,
        "companion_version": COMPANION_VERSION,
        "configuration": config,
        "configuration_sha256": config_sha256,
        "counted_hours": 0.0,
        "counting_rule": (
            "Automatic observer-chain audits prove bounded local orchestration and "
            "transport liveness only and count no accepted corpus hours."
        ),
        "deadline_at": format_time(
            started + timedelta(seconds=float(config["max_wait_sec"]))
        ),
        "final_accepted_hours": 0.0,
        "last_observation_key": None,
        "operator_intervention_required_now": False,
        "polls_completed": 0,
        "safe_next_action": "audit_the_current_chain_position",
        "started_at": format_time(started),
        "status": "starting",
        "transition_counts": {
            "pair_lag": 0,
            "series_lag": 0,
            "synchronized": 0,
        },
        "audit_errors_observed": 0,
        "updated_at": format_time(started),
    }


def validate_existing_state(
    state: dict[str, Any], config: dict[str, Any], config_sha256: str
) -> None:
    if (
        state.get("companion_version") != COMPANION_VERSION
        or state.get("configuration") != config
        or state.get("configuration_sha256") != config_sha256
    ):
        raise ValueError("observer_chain_companion_state_contract_mismatch")
    require_zero_hours(state, "observer_chain_companion_state")
    parse_time(state.get("deadline_at"), "observer_chain_companion_deadline")


def updated(state: dict[str, Any], **changes: Any) -> dict[str, Any]:
    result = dict(state)
    result.update(changes)
    result["updated_at"] = format_time()
    return result


def run_companion(
    args: argparse.Namespace,
    auditor_invoker: Callable[[list[str], float], dict[str, Any]] = invoke_auditor,
    sleeper: Callable[[float], None] = time.sleep,
) -> int:
    path_fields = (
        "catalog",
        "state",
        "auditor",
        "endpoint_state",
        "pair_state",
        "series_state",
        "endpoint_launch",
        "pair_launch",
        "series_launch",
    )
    for field in path_fields:
        setattr(args, field, getattr(args, field).resolve())
    for label in (
        "poll_interval_sec",
        "max_wait_sec",
        "auditor_timeout_sec",
        "max_state_age_sec",
    ):
        if getattr(args, label) <= 0:
            raise ValueError(f"{label}_must_be_positive")
    if not args.catalog.is_dir() or args.catalog.is_symlink():
        raise ValueError("catalog_missing_or_symlink")
    for field in path_fields[2:]:
        path = getattr(args, field)
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"{field}_missing_or_symlink")

    auditor_sha256 = sha256_file(args.auditor)
    if auditor_sha256 != CHAIN_AUDITOR_SHA256:
        raise ValueError("observer_chain_auditor_hash_mismatch")
    companion_source = Path(__file__).resolve()
    companion_sha256 = sha256_file(companion_source)
    config = configuration(args, companion_sha256, auditor_sha256)
    config_sha256 = object_hash(config)

    lock_path = Path(f"{args.state}.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+", encoding="utf-8") as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 73
        if args.state.exists():
            state = load_object(args.state, "observer_chain_companion_state")
            validate_existing_state(state, config, config_sha256)
            if state.get("status") == "source_rollover_observed":
                return 0
        else:
            state = base_state(config, config_sha256, utc_now())
            write_json_atomic(args.state, state)

        deadline = parse_time(state["deadline_at"], "observer_chain_companion_deadline")
        while True:
            now = utc_now()
            if now >= deadline:
                state = updated(
                    state,
                    status="wait_deadline_exhausted",
                    operator_intervention_required_now=True,
                    safe_next_action="review_observer_chain_and_rollover_state",
                )
                write_json_atomic(args.state, state)
                return 75
            try:
                if sha256_file(args.auditor) != auditor_sha256:
                    raise ValueError("observer_chain_auditor_changed_before_execution")
                if sha256_file(companion_source) != companion_sha256:
                    raise ValueError(
                        "observer_chain_companion_changed_before_execution"
                    )
                position = observe_position(args)
                state = updated(
                    state,
                    polls_completed=int(state["polls_completed"]) + 1,
                    last_poll_at=format_time(now),
                )
                if position["rollover"]:
                    state = updated(
                        state,
                        status="source_rollover_observed",
                        rollover_stages=position["rollover_stages"],
                        source_statuses=position["statuses"],
                        operator_intervention_required_now=False,
                        safe_next_action="allow_post_rollover_audit_chain_to_continue",
                    )
                    write_json_atomic(args.state, state)
                    return 0

                if position["observation_key"] != state.get("last_observation_key"):
                    suffix = capture_suffix(position["endpoint_capture_id"])
                    slug = STATUS_SLUGS[position["expected_status"]]
                    output = (
                        args.catalog
                        / f"omac_k2_endpoint_observer_chain_automatic_{suffix}_{slug}.json"
                    )
                    if not output.exists():
                        result = auditor_invoker(
                            build_auditor_command(args, output),
                            args.auditor_timeout_sec,
                        )
                        if result.get("returncode") != 0:
                            raise RuntimeError(
                                "observer_chain_auditor_failed: "
                                + str(result.get("stderr", ""))[-2048:]
                            )
                    audit = validate_audit(
                        output, args, position, auditor_sha256
                    )
                    transition_counts = dict(state["transition_counts"])
                    transition_counts[slug] = int(transition_counts[slug]) + 1
                    state = updated(
                        state,
                        audits_completed=int(state["audits_completed"]) + 1,
                        last_audit=audit["path"],
                        last_audit_at=format_time(now),
                        last_audit_sha256=audit["sha256"],
                        last_audit_status=audit["status"],
                        last_capture_id=position["endpoint_capture_id"],
                        last_observation_key=position["observation_key"],
                        safe_next_action=(
                            "wait_for_observer_chain_transition_or_rollover"
                        ),
                        status="waiting_for_observer_chain_transition_or_rollover",
                        transition_counts=transition_counts,
                    )
            except Exception as exc:
                state = updated(
                    state,
                    audit_errors_observed=int(state["audit_errors_observed"]) + 1,
                    failure=str(exc),
                    operator_intervention_required_now=True,
                    safe_next_action="review_automatic_observer_chain_audit_failure",
                    status="fatal_observer_chain_companion_failure",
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
                    safe_next_action=(
                        "resume_observer_chain_companion_with_same_configuration"
                    ),
                )
                write_json_atomic(args.state, state)
                return 130


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--auditor", type=Path, required=True)
    parser.add_argument("--endpoint-state", type=Path, required=True)
    parser.add_argument("--pair-state", type=Path, required=True)
    parser.add_argument("--series-state", type=Path, required=True)
    parser.add_argument("--endpoint-launch", type=Path, required=True)
    parser.add_argument("--pair-launch", type=Path, required=True)
    parser.add_argument("--series-launch", type=Path, required=True)
    parser.add_argument("--poll-interval-sec", type=float, default=5.0)
    parser.add_argument("--max-wait-sec", type=float, default=86400.0)
    parser.add_argument("--auditor-timeout-sec", type=float, default=60.0)
    parser.add_argument("--max-state-age-sec", type=float, default=180.0)
    return parser.parse_args()


def main() -> int:
    return run_companion(parse_args())


if __name__ == "__main__":
    raise SystemExit(main())
