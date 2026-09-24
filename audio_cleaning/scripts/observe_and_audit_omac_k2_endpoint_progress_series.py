#!/usr/bin/env python3
"""Extend the endpoint progress series after each automatic pair audit."""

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


COMPANION_VERSION = "omac_k2_endpoint_progress_series_companion_v1"
SOURCE_COMPANION_VERSION = "omac_k2_endpoint_progress_audit_companion_v1"
SERIES_VERSION = "omac_k2_endpoint_progress_series_audit_v1"
SERIES_STATUS = "validated_contiguous_same_process_endpoint_progress_series"
SOURCE_WAITING_STATUS = "waiting_for_new_endpoint_capture_or_rollover"
SOURCE_ROLLOVER_STATUS = "source_rollover_observed"
SERIES_AUDITOR_SHA256 = (
    "668ecc21bf21cfe56c1524648d38d9c35672420852467d34422dbc6111929c8d"
)
CAPTURE_PREFIX = "omac_k2_active_endpoint_capture_"
AUDIT_PREFIX = "omac_k2_endpoint_progress_audit_"
SERIES_PREFIX = "omac_k2_endpoint_progress_series_"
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


def validate_artifact(
    value: Any, expected_path: Path, label: str
) -> dict[str, str]:
    if not isinstance(value, dict):
        raise ValueError(f"{label}_artifact_not_object")
    path = Path(str(value.get("path", ""))).resolve()
    expected_path = expected_path.resolve()
    if path != expected_path or not path.is_file() or path.is_symlink():
        raise ValueError(f"{label}_artifact_path_mismatch")
    digest = sha256_file(path)
    if value.get("sha256") != digest:
        raise ValueError(f"{label}_artifact_hash_mismatch")
    return {"path": str(path), "sha256": digest}


def validate_series(
    path: Path,
    expected_sha256: str,
    series_auditor: Path,
    expected_last_capture_id: str | None = None,
) -> dict[str, Any]:
    path = path.resolve()
    if (
        not path.is_file()
        or path.is_symlink()
        or sha256_file(path) != expected_sha256
    ):
        raise ValueError("series_file_hash_mismatch")
    value = load_object(path, "series")
    require_zero_hours(value, "series")
    chain = value.get("capture_chain")
    pair_audits = value.get("pair_audits")
    artifacts = value.get("artifacts")
    if (
        value.get("audit_version") != SERIES_VERSION
        or value.get("status") != SERIES_STATUS
        or value.get("transfer_completion_verified") is not False
        or value.get("operator_intervention_required_now") is not False
        or not isinstance(chain, dict)
        or not isinstance(pair_audits, list)
        or not pair_audits
        or not isinstance(artifacts, dict)
    ):
        raise ValueError("series_contract_mismatch")
    last_capture_id = str(chain.get("last_capture_id", ""))
    suffix = capture_suffix(last_capture_id)
    if (
        path.name != f"{SERIES_PREFIX}{suffix}.json"
        or (expected_last_capture_id is not None and last_capture_id != expected_last_capture_id)
        or chain.get("pair_audit_count") != len(pair_audits)
        or chain.get("capture_count") != len(pair_audits) + 1
        or chain.get("source_observer_capture_counters_contiguous_from_one") is not True
    ):
        raise ValueError("series_chain_contract_mismatch")
    expected_names = {"series_auditor_source"} | {
        f"pair_audit_{index:03d}" for index in range(1, len(pair_audits) + 1)
    }
    if set(artifacts) != expected_names:
        raise ValueError("series_artifact_set_mismatch")
    validate_artifact(
        artifacts["series_auditor_source"], series_auditor, "series_auditor"
    )
    audit_paths: list[Path] = []
    for index, pair in enumerate(pair_audits, 1):
        if not isinstance(pair, dict):
            raise ValueError("series_pair_not_object")
        audit_path = Path(str(pair.get("audit_path", ""))).resolve()
        expected_suffix = capture_suffix(str(pair.get("current_capture_id", "")))
        if (
            audit_path.name != f"{AUDIT_PREFIX}{expected_suffix}.json"
            or pair.get("audit_sha256") != sha256_file(audit_path)
        ):
            raise ValueError("series_pair_audit_binding_mismatch")
        artifact = validate_artifact(
            artifacts[f"pair_audit_{index:03d}"],
            audit_path,
            f"series_pair_{index:03d}",
        )
        if artifact["sha256"] != pair["audit_sha256"]:
            raise ValueError("series_pair_artifact_hash_mismatch")
        audit_paths.append(audit_path)
    if pair_audits[-1].get("current_capture_id") != last_capture_id:
        raise ValueError("series_last_pair_capture_mismatch")
    return {
        "audit_paths": audit_paths,
        "last_capture_id": last_capture_id,
        "pair_audit_count": len(pair_audits),
    }


def validate_source_state(value: dict[str, Any]) -> dict[str, Any]:
    if value.get("companion_version") != SOURCE_COMPANION_VERSION:
        raise ValueError("source_companion_version_mismatch")
    require_zero_hours(value, "source_companion")
    status = value.get("status")
    if status not in {SOURCE_WAITING_STATUS, SOURCE_ROLLOVER_STATUS}:
        raise ValueError("source_companion_status_not_auditable")
    if (
        value.get("operator_intervention_required_now") is not False
        or value.get("audit_errors_observed") != 0
        or isinstance(value.get("audits_completed"), bool)
        or not isinstance(value.get("audits_completed"), int)
        or value["audits_completed"] < 0
    ):
        raise ValueError("source_companion_error_contract_mismatch")
    if status == SOURCE_ROLLOVER_STATUS:
        return {"status": status}
    capture_id = str(value.get("last_audited_capture_id", ""))
    suffix = capture_suffix(capture_id)
    audit = Path(str(value.get("last_audit", ""))).resolve()
    if (
        audit.name != f"{AUDIT_PREFIX}{suffix}.json"
        or not audit.is_file()
        or audit.is_symlink()
        or value.get("last_audit_sha256") != sha256_file(audit)
    ):
        raise ValueError("source_companion_audit_binding_mismatch")
    return {
        "audit": audit,
        "audit_sha256": value["last_audit_sha256"],
        "audits_completed": value["audits_completed"],
        "capture_id": capture_id,
        "status": status,
    }


def configuration(
    args: argparse.Namespace,
    companion_sha256: str,
    series_auditor_sha256: str,
    seed_sha256: str,
) -> dict[str, Any]:
    return {
        "audit_companion_state": str(args.audit_companion_state.resolve()),
        "catalog": str(args.catalog.resolve()),
        "companion_source": str(Path(__file__).resolve()),
        "companion_source_sha256": companion_sha256,
        "max_wait_sec": args.max_wait_sec,
        "poll_interval_sec": args.poll_interval_sec,
        "seed_series": str(args.seed_series.resolve()),
        "seed_series_sha256": seed_sha256,
        "series_auditor": str(args.series_auditor.resolve()),
        "series_auditor_sha256": series_auditor_sha256,
    }


def base_state(
    config: dict[str, Any],
    config_sha256: str,
    seed: dict[str, Any],
    seed_path: Path,
    seed_sha256: str,
    started: datetime,
) -> dict[str, Any]:
    return {
        "candidate_audio_hours": 0.0,
        "companion_version": COMPANION_VERSION,
        "configuration": config,
        "configuration_sha256": config_sha256,
        "counted_hours": 0.0,
        "counting_rule": (
            "Automatic series audits prove contiguous transport liveness only and "
            "count no accepted corpus hours."
        ),
        "deadline_at": format_time(
            started + timedelta(seconds=float(config["max_wait_sec"]))
        ),
        "final_accepted_hours": 0.0,
        "last_pair_audit_count": seed["pair_audit_count"],
        "last_series": str(seed_path.resolve()),
        "last_series_capture_id": seed["last_capture_id"],
        "last_series_sha256": seed_sha256,
        "operator_intervention_required_now": False,
        "polls_completed": 0,
        "safe_next_action": "wait_for_new_pair_audit_or_rollover",
        "series_completed": 0,
        "series_errors_observed": 0,
        "started_at": format_time(started),
        "status": "waiting_for_new_pair_audit_or_rollover",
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
        raise ValueError("series_companion_state_contract_mismatch")
    require_zero_hours(state, "series_companion_state")
    parse_time(state.get("deadline_at"), "series_companion_deadline")


def build_series_command(
    args: argparse.Namespace, audit_paths: list[Path], output: Path
) -> list[str]:
    command = [sys.executable, str(args.series_auditor.resolve())]
    for audit in audit_paths:
        command.extend(["--audit", str(audit.resolve())])
    command.extend(["--output", str(output.resolve())])
    return command


def invoke_series(command: list[str], timeout_sec: float) -> dict[str, Any]:
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=timeout_sec
        )
    except subprocess.TimeoutExpired as exc:
        return {
            "returncode": 124,
            "stderr": str(exc.stderr or "series auditor timed out")[-4096:],
            "stdout": str(exc.stdout or "")[-4096:],
        }
    return {
        "returncode": result.returncode,
        "stderr": result.stderr[-4096:],
        "stdout": result.stdout[-4096:],
    }


def updated(state: dict[str, Any], **changes: Any) -> dict[str, Any]:
    result = dict(state)
    result.update(changes)
    result["updated_at"] = format_time()
    return result


def run_companion(
    args: argparse.Namespace,
    series_invoker: Callable[[list[str], float], dict[str, Any]] = invoke_series,
    sleeper: Callable[[float], None] = time.sleep,
) -> int:
    args.catalog = args.catalog.resolve()
    args.state = args.state.resolve()
    args.audit_companion_state = args.audit_companion_state.resolve()
    args.series_auditor = args.series_auditor.resolve()
    args.seed_series = args.seed_series.resolve()
    for label, value in (
        ("poll_interval_sec", args.poll_interval_sec),
        ("max_wait_sec", args.max_wait_sec),
        ("series_timeout_sec", args.series_timeout_sec),
    ):
        if value <= 0:
            raise ValueError(f"{label}_must_be_positive")
    for path, label in (
        (args.catalog, "catalog"),
        (args.audit_companion_state, "audit_companion_state"),
        (args.series_auditor, "series_auditor"),
        (args.seed_series, "seed_series"),
    ):
        if not path.exists() or path.is_symlink():
            raise ValueError(f"{label}_missing_or_symlink")
    series_auditor_sha256 = sha256_file(args.series_auditor)
    if series_auditor_sha256 != SERIES_AUDITOR_SHA256:
        raise ValueError("series_auditor_hash_mismatch")
    companion_source = Path(__file__).resolve()
    companion_sha256 = sha256_file(companion_source)
    seed_sha256 = sha256_file(args.seed_series)
    seed = validate_series(
        args.seed_series, seed_sha256, args.series_auditor
    )
    config = configuration(
        args, companion_sha256, series_auditor_sha256, seed_sha256
    )
    config_sha256 = object_hash(config)

    lock_path = Path(f"{args.state}.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+", encoding="utf-8") as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 73
        if args.state.exists():
            state = load_object(args.state, "series_companion_state")
            validate_existing_state(state, config, config_sha256)
            if state.get("status") == "source_rollover_observed":
                return 0
        else:
            state = base_state(
                config, config_sha256, seed, args.seed_series, seed_sha256, utc_now()
            )
            write_json_atomic(args.state, state)

        deadline = parse_time(state["deadline_at"], "series_companion_deadline")
        while True:
            now = utc_now()
            if now >= deadline:
                state = updated(
                    state,
                    status="wait_deadline_exhausted",
                    operator_intervention_required_now=True,
                    safe_next_action="review_pair_audit_companion_and_rollover_state",
                )
                write_json_atomic(args.state, state)
                return 75
            try:
                if sha256_file(args.series_auditor) != series_auditor_sha256:
                    raise ValueError("series_auditor_changed_before_execution")
                if sha256_file(companion_source) != companion_sha256:
                    raise ValueError("series_companion_changed_before_execution")
                current_series_path = Path(str(state["last_series"])).resolve()
                current_series = validate_series(
                    current_series_path,
                    str(state["last_series_sha256"]),
                    args.series_auditor,
                    str(state["last_series_capture_id"]),
                )
                source = load_object(
                    args.audit_companion_state, "source_audit_companion"
                )
                observed = validate_source_state(source)
                state = updated(
                    state,
                    polls_completed=int(state["polls_completed"]) + 1,
                    last_poll_at=format_time(now),
                    source_companion_status=observed["status"],
                    source_companion_updated_at=source.get("updated_at"),
                    source_companion_polls_completed=source.get("polls_completed"),
                    source_companion_audits_completed=source.get("audits_completed"),
                )
                if observed["status"] == SOURCE_ROLLOVER_STATUS:
                    state = updated(
                        state,
                        status="source_rollover_observed",
                        operator_intervention_required_now=False,
                        safe_next_action="allow_post_rollover_audit_chain_to_continue",
                    )
                    write_json_atomic(args.state, state)
                    return 0

                current_capture_id = observed["capture_id"]
                prior_capture_id = str(state["last_series_capture_id"])
                if current_capture_id != prior_capture_id:
                    current_suffix = capture_suffix(current_capture_id)
                    prior_suffix = capture_suffix(prior_capture_id)
                    if current_suffix <= prior_suffix:
                        raise ValueError("source_audit_capture_id_not_newer")
                    if observed["audit"] in current_series["audit_paths"]:
                        raise ValueError("source_pair_audit_already_in_series")
                    output = args.catalog / f"{SERIES_PREFIX}{current_suffix}.json"
                    audit_paths = current_series["audit_paths"] + [observed["audit"]]
                    result = series_invoker(
                        build_series_command(args, audit_paths, output),
                        args.series_timeout_sec,
                    )
                    if result.get("returncode") != 0:
                        raise RuntimeError(
                            "endpoint_progress_series_auditor_failed: "
                            + str(result.get("stderr", ""))[-2048:]
                        )
                    output_sha256 = sha256_file(output)
                    series = validate_series(
                        output,
                        output_sha256,
                        args.series_auditor,
                        current_capture_id,
                    )
                    if (
                        series["pair_audit_count"]
                        != current_series["pair_audit_count"] + 1
                        or series["audit_paths"] != audit_paths
                    ):
                        raise ValueError("extended_series_not_single_contiguous_append")
                    state = updated(
                        state,
                        last_pair_audit_count=series["pair_audit_count"],
                        last_series=str(output.resolve()),
                        last_series_capture_id=current_capture_id,
                        last_series_sha256=output_sha256,
                        last_series_at=format_time(now),
                        series_completed=int(state["series_completed"]) + 1,
                        status="waiting_for_new_pair_audit_or_rollover",
                    )
            except Exception as exc:
                state = updated(
                    state,
                    failure=str(exc),
                    operator_intervention_required_now=True,
                    safe_next_action="review_automatic_endpoint_progress_series_failure",
                    series_errors_observed=int(state["series_errors_observed"]) + 1,
                    status="fatal_series_companion_failure",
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
                    safe_next_action="resume_series_companion_with_same_configuration",
                )
                write_json_atomic(args.state, state)
                return 130


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--audit-companion-state", type=Path, required=True)
    parser.add_argument("--series-auditor", type=Path, required=True)
    parser.add_argument("--seed-series", type=Path, required=True)
    parser.add_argument("--poll-interval-sec", type=float, default=60.0)
    parser.add_argument("--max-wait-sec", type=float, default=86400.0)
    parser.add_argument("--series-timeout-sec", type=float, default=60.0)
    return parser.parse_args()


def main() -> int:
    return run_companion(parse_args())


if __name__ == "__main__":
    raise SystemExit(main())
