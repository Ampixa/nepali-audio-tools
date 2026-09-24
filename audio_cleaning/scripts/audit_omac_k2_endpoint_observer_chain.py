#!/usr/bin/env python3
"""Audit the live local capture, pair-audit, and series-audit observer chain."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable


AUDIT_VERSION = "omac_k2_endpoint_observer_chain_audit_v1"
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
LAUNCH_CONTRACTS = {
    "endpoint": (
        "launch_version",
        "omac_k2_active_endpoint_progress_observer_launch_v1",
        "launched_bounded_read_only_endpoint_progress_observer",
        "observer",
        "state",
        "observer_source",
    ),
    "pair": (
        "receipt_version",
        "omac_k2_endpoint_progress_audit_companion_launch_v1",
        "launched_bounded_local_progress_audit_companion",
        "launch",
        "mutable_state",
        "companion_source",
    ),
    "series": (
        "receipt_version",
        "omac_k2_endpoint_progress_series_companion_launch_v1",
        "launched_bounded_local_progress_series_companion",
        "launch",
        "mutable_state",
        "companion_source",
    ),
}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def object_hash(value: dict[str, Any]) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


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


def positive_int(value: Any, label: str, *, allow_zero: bool = False) -> int:
    minimum = 0 if allow_zero else 1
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


def validate_artifact(value: Any, label: str) -> dict[str, str]:
    if not isinstance(value, dict):
        raise ValueError(f"{label}_artifact_not_object")
    path = Path(str(value.get("path", ""))).resolve()
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"{label}_artifact_path_invalid")
    digest = sha256_file(path)
    if value.get("sha256") != digest:
        raise ValueError(f"{label}_artifact_hash_mismatch")
    return {"path": str(path), "sha256": digest}


def validate_artifact_map(value: Any, label: str) -> dict[str, dict[str, str]]:
    if not isinstance(value, dict) or not value:
        raise ValueError(f"{label}_artifacts_invalid")
    return {
        name: validate_artifact(artifact, f"{label}_{name}")
        for name, artifact in value.items()
    }


def probe_process(pid: int) -> dict[str, Any]:
    result = subprocess.run(
        ["ps", "-p", str(pid), "-o", "ppid=,ni=,rss=,stat=,command="],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0 or not result.stdout.strip():
        return {"live": False, "pid": pid}
    fields = result.stdout.strip().split(None, 4)
    if len(fields) != 5:
        raise ValueError("process_probe_output_invalid")
    return {
        "command": fields[4],
        "live": True,
        "nice": int(fields[1]),
        "pid": pid,
        "ppid": int(fields[0]),
        "rss_kib": int(fields[2]),
        "state": fields[3],
    }


def validate_launch(
    stage: str,
    path: Path,
    state_path: Path,
    process_checker: Callable[[int], dict[str, Any]],
) -> dict[str, Any]:
    value = load_object(path, f"{stage}_launch")
    require_zero_hours(value, f"{stage}_launch")
    (
        version_field,
        expected_version,
        expected_status,
        launch_field,
        state_field,
        source_artifact,
    ) = LAUNCH_CONTRACTS[stage]
    launch = value.get(launch_field)
    artifacts = validate_artifact_map(value.get("artifacts"), f"{stage}_launch")
    if (
        value.get(version_field) != expected_version
        or value.get("status") != expected_status
        or not isinstance(launch, dict)
        or Path(str(launch.get(state_field, ""))).resolve() != state_path.resolve()
        or launch.get("nice") != 20
        or source_artifact not in artifacts
    ):
        raise ValueError(f"{stage}_launch_contract_mismatch")
    pid = positive_int(launch.get("pid"), f"{stage}_launch_pid")
    process = process_checker(pid)
    source_name = Path(artifacts[source_artifact]["path"]).name
    if (
        not isinstance(process, dict)
        or process.get("live") is not True
        or process.get("nice") != 20
        or source_name not in str(process.get("command", ""))
    ):
        raise ValueError(f"{stage}_process_contract_mismatch")
    deadline = parse_time(launch.get("deadline_at"), f"{stage}_launch_deadline")
    return {
        "artifacts": artifacts,
        "configuration_sha256": launch.get("configuration_sha256"),
        "deadline": deadline,
        "pid": pid,
        "process": process,
        "receipt": {
            "path": str(path.resolve()),
            "sha256": sha256_file(path.resolve()),
        },
        "source_name": source_name,
        "value": value,
    }


def validate_state(
    stage: str,
    path: Path,
    launch: dict[str, Any],
    now: datetime,
    max_state_age_sec: float,
) -> dict[str, Any]:
    value = load_object(path, f"{stage}_state")
    require_zero_hours(value, f"{stage}_state")
    updated = parse_time(value.get("updated_at"), f"{stage}_state_updated")
    age = (now - updated).total_seconds()
    deadline = parse_time(value.get("deadline_at"), f"{stage}_state_deadline")
    if (
        value.get("observer_version", value.get("companion_version"))
        != VERSIONS[stage]
        or value.get("status") != WAITING_STATUSES[stage]
        or value.get("operator_intervention_required_now") is not False
        or (
            launch["configuration_sha256"] is not None
            and value.get("configuration_sha256")
            != launch["configuration_sha256"]
        )
        or deadline != launch["deadline"]
        or age < -5.0
        or age > max_state_age_sec
        or deadline <= now
    ):
        raise ValueError(f"{stage}_state_contract_mismatch")
    error_fields = {
        "endpoint": ("capture_errors_observed", "ssh_errors_observed"),
        "pair": ("audit_errors_observed",),
        "series": ("series_errors_observed",),
    }[stage]
    if any(value.get(field) != 0 for field in error_fields):
        raise ValueError(f"{stage}_state_error_counter_nonzero")
    positive_int(value.get("polls_completed"), f"{stage}_polls_completed")
    return {
        "age_seconds": age,
        "canonical_sha256": object_hash(value),
        "deadline": deadline,
        "path": str(path.resolve()),
        "updated_at": updated,
        "value": value,
    }


def validate_current_immutable_artifacts(
    endpoint: dict[str, Any],
    pair: dict[str, Any],
    series: dict[str, Any],
) -> dict[str, dict[str, str]]:
    endpoint_value = endpoint["value"]
    pair_value = pair["value"]
    series_value = series["value"]
    capture_id = str(endpoint_value.get("last_capture_id", ""))
    capture_suffix(capture_id)
    capture_receipt = Path(str(endpoint_value.get("last_capture_receipt", ""))).resolve()
    if (
        not capture_receipt.is_file()
        or capture_receipt.is_symlink()
        or endpoint_value.get("last_capture_receipt_sha256")
        != sha256_file(capture_receipt)
    ):
        raise ValueError("endpoint_capture_receipt_binding_mismatch")
    capture = load_object(capture_receipt, "endpoint_capture_receipt")
    require_zero_hours(capture, "endpoint_capture_receipt")
    if capture.get("capture_id") != capture_id:
        raise ValueError("endpoint_capture_id_binding_mismatch")
    validate_artifact_map(capture.get("artifacts"), "endpoint_capture_receipt")

    pair_id = str(pair_value.get("last_audited_capture_id", ""))
    capture_suffix(pair_id)
    pair_audit = Path(str(pair_value.get("last_audit", ""))).resolve()
    if (
        not pair_audit.is_file()
        or pair_audit.is_symlink()
        or pair_value.get("last_audit_sha256") != sha256_file(pair_audit)
    ):
        raise ValueError("pair_audit_binding_mismatch")
    pair_audit_value = load_object(pair_audit, "pair_audit")
    require_zero_hours(pair_audit_value, "pair_audit")
    if (
        pair_audit_value.get("current_capture", {}).get("capture_id") != pair_id
        or pair_audit_value.get("transfer_completion_verified") is not False
    ):
        raise ValueError("pair_audit_capture_binding_mismatch")
    validate_artifact_map(pair_audit_value.get("artifacts"), "pair_audit")

    series_id = str(series_value.get("last_series_capture_id", ""))
    capture_suffix(series_id)
    series_audit = Path(str(series_value.get("last_series", ""))).resolve()
    if (
        not series_audit.is_file()
        or series_audit.is_symlink()
        or series_value.get("last_series_sha256") != sha256_file(series_audit)
    ):
        raise ValueError("series_audit_binding_mismatch")
    series_audit_value = load_object(series_audit, "series_audit")
    require_zero_hours(series_audit_value, "series_audit")
    chain = series_audit_value.get("capture_chain")
    if (
        not isinstance(chain, dict)
        or chain.get("last_capture_id") != series_id
        or chain.get("pair_audit_count") != series_value.get("last_pair_audit_count")
        or chain.get("capture_count") != series_value.get("last_pair_audit_count") + 1
        or series_audit_value.get("transfer_completion_verified") is not False
    ):
        raise ValueError("series_audit_chain_binding_mismatch")
    validate_artifact_map(series_audit_value.get("artifacts"), "series_audit")
    return {
        "endpoint_capture_receipt": {
            "path": str(capture_receipt),
            "sha256": sha256_file(capture_receipt),
        },
        "pair_audit": {
            "path": str(pair_audit),
            "sha256": sha256_file(pair_audit),
        },
        "series_audit": {
            "path": str(series_audit),
            "sha256": sha256_file(series_audit),
        },
    }


def audit_chain(
    *,
    endpoint_state_path: Path,
    pair_state_path: Path,
    series_state_path: Path,
    endpoint_launch_path: Path,
    pair_launch_path: Path,
    series_launch_path: Path,
    max_state_age_sec: float,
    process_checker: Callable[[int], dict[str, Any]] = probe_process,
    now: datetime | None = None,
) -> dict[str, Any]:
    if max_state_age_sec <= 0:
        raise ValueError("max_state_age_sec_must_be_positive")
    now = now or utc_now()
    state_paths = {
        "endpoint": endpoint_state_path.resolve(),
        "pair": pair_state_path.resolve(),
        "series": series_state_path.resolve(),
    }
    launch_paths = {
        "endpoint": endpoint_launch_path.resolve(),
        "pair": pair_launch_path.resolve(),
        "series": series_launch_path.resolve(),
    }
    launches = {
        stage: validate_launch(
            stage, launch_paths[stage], state_paths[stage], process_checker
        )
        for stage in STAGES
    }
    states = {
        stage: validate_state(
            stage, state_paths[stage], launches[stage], now, max_state_age_sec
        )
        for stage in STAGES
    }
    endpoint = states["endpoint"]["value"]
    pair = states["pair"]["value"]
    series = states["series"]["value"]
    if (
        Path(str(pair.get("configuration", {}).get("endpoint_observer_state", ""))).resolve()
        != state_paths["endpoint"]
        or Path(str(series.get("configuration", {}).get("audit_companion_state", ""))).resolve()
        != state_paths["pair"]
    ):
        raise ValueError("observer_chain_state_path_binding_mismatch")

    endpoint_count = positive_int(
        endpoint.get("captures_completed"), "endpoint_capture_count"
    )
    pair_completed = positive_int(
        pair.get("audits_completed"), "pair_audits_completed", allow_zero=True
    )
    series_completed = positive_int(
        series.get("series_completed"), "series_completed", allow_zero=True
    )
    pair_seed_count = positive_int(
        launches["pair"]["value"].get("initial_state", {}).get(
            "source_observer_captures_completed"
        ),
        "pair_seed_capture_count",
        allow_zero=True,
    )
    series_seed_count = positive_int(
        launches["series"]["value"].get("seed", {}).get("pair_audit_count"),
        "series_seed_pair_count",
    )
    pair_counter = pair_seed_count + pair_completed
    series_counter = positive_int(
        series.get("last_pair_audit_count"), "series_pair_audit_count"
    )
    if series_counter != series_seed_count + series_completed:
        raise ValueError("series_counter_seed_mismatch")

    endpoint_id = str(endpoint.get("last_capture_id", ""))
    pair_id = str(pair.get("last_audited_capture_id", ""))
    series_id = str(series.get("last_series_capture_id", ""))
    endpoint_suffix = capture_suffix(endpoint_id)
    pair_suffix = capture_suffix(pair_id)
    series_suffix = capture_suffix(series_id)
    if pair_suffix > endpoint_suffix or series_suffix > pair_suffix:
        raise ValueError("downstream_capture_id_ahead_of_upstream")
    if endpoint_id == pair_id == series_id:
        chain_status = "verified_synchronized_live_observer_chain"
        if not endpoint_count == pair_counter == series_counter:
            raise ValueError("synchronized_counter_mismatch")
    elif endpoint_suffix > pair_suffix and pair_id == series_id:
        chain_status = "verified_live_observer_chain_with_pair_lag"
        if not endpoint_count == pair_counter + 1 == series_counter + 1:
            raise ValueError("pair_lag_counter_mismatch")
    elif endpoint_id == pair_id and pair_suffix > series_suffix:
        chain_status = "verified_live_observer_chain_with_series_lag"
        if not endpoint_count == pair_counter == series_counter + 1:
            raise ValueError("series_lag_counter_mismatch")
    else:
        raise ValueError("observer_chain_capture_gap_exceeds_one_stage")

    immutable = validate_current_immutable_artifacts(
        states["endpoint"], states["pair"], states["series"]
    )
    deadlines = [states[stage]["deadline"] for stage in STAGES]
    if deadlines != sorted(deadlines) or len(set(deadlines)) != len(deadlines):
        raise ValueError("observer_deadline_order_invalid")
    artifacts = {
        "auditor_source": {
            "path": str(Path(__file__).resolve()),
            "sha256": sha256_file(Path(__file__).resolve()),
        },
        **{
            f"{stage}_launch": launches[stage]["receipt"] for stage in STAGES
        },
        **immutable,
    }
    return {
        "artifacts": artifacts,
        "audit_version": AUDIT_VERSION,
        "candidate_audio_hours": 0.0,
        "chain": {
            "endpoint_capture_count": endpoint_count,
            "endpoint_capture_id": endpoint_id,
            "pair_audits_completed": pair_completed,
            "pair_capture_counter": pair_counter,
            "pair_capture_id": pair_id,
            "series_completed": series_completed,
            "series_pair_audit_count": series_counter,
            "series_capture_id": series_id,
            "stage_capture_lag": {
                "endpoint_minus_pair": endpoint_count - pair_counter,
                "pair_minus_series": pair_counter - series_counter,
            },
        },
        "counted_hours": 0.0,
        "counting_rule": (
            "Observer-chain health proves local orchestration and bounded transport "
            "liveness only. It does not verify transfer completion or accepted hours."
        ),
        "deadline_order": {
            stage: states[stage]["deadline"].isoformat() for stage in STAGES
        },
        "final_accepted_hours": 0.0,
        "generated_at": now.isoformat(),
        "operator_intervention_required_now": False,
        "processes": {
            stage: launches[stage]["process"] for stage in STAGES
        },
        "safe_next_action": (
            "continue_the_serialized_observer_chain_until_the_exact_rollover_receipt"
        ),
        "state_snapshots": {
            stage: {
                "age_seconds": states[stage]["age_seconds"],
                "canonical_sha256": states[stage]["canonical_sha256"],
                "path": states[stage]["path"],
                "updated_at": states[stage]["updated_at"].isoformat(),
                "value": states[stage]["value"],
            }
            for stage in STAGES
        },
        "status": chain_status,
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
    parser.add_argument("--endpoint-state", type=Path, required=True)
    parser.add_argument("--pair-state", type=Path, required=True)
    parser.add_argument("--series-state", type=Path, required=True)
    parser.add_argument("--endpoint-launch", type=Path, required=True)
    parser.add_argument("--pair-launch", type=Path, required=True)
    parser.add_argument("--series-launch", type=Path, required=True)
    parser.add_argument("--max-state-age-sec", type=float, default=180.0)
    parser.add_argument("--output", type=Path, required=True)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    result = audit_chain(
        endpoint_state_path=args.endpoint_state,
        pair_state_path=args.pair_state,
        series_state_path=args.series_state,
        endpoint_launch_path=args.endpoint_launch,
        pair_launch_path=args.pair_launch,
        series_launch_path=args.series_launch,
        max_state_age_sec=args.max_state_age_sec,
    )
    write_json_atomic_create(args.output, result)
    print(f"observer_chain_audit={args.output.resolve()}")
    print(f"status={result['status']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
