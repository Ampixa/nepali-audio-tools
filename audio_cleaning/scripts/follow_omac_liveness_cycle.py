#!/usr/bin/env python3
"""Seal one completed local OMAC liveness observation cycle into a receipt."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import signal
import sys
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


FOLLOWER_VERSION = "omac_liveness_cycle_receipt_follower_v1"
RECEIPT_VERSION = "omac_liveness_cycle_receipt_v1"
WATCH_VERSION = "omac_job_liveness_watch_v1"
CLASSIFIER_FOLLOWER_VERSION = "omac_liveness_watch_follower_v1"
STRICT_FOLLOWER_VERSION = "omac_liveness_strict_audit_follower_v1"
CLASSIFICATION_VERSION = "remote_job_liveness_transition_classification_v1"
POLICY_VERSION = "omac_liveness_strict_audit_policy_v1"
LOCKED_EXIT_CODE = 73
TRANSIENT_EXIT_CODE = 75
ZERO_HOUR_FIELDS = ("candidate_audio_hours", "counted_hours", "final_accepted_hours")
WATCH_WAITING = {"ready", "capture_in_progress", "waiting_to_retry", "interrupted"}
WATCH_TERMINAL = {"attempts_exhausted", "fatal_capture_failure", "capture_timeout"}
CLASSIFIER_WAITING = {"waiting_for_watch", "classification_in_progress", "interrupted"}
CLASSIFIER_TERMINAL = {
    "watch_terminal_without_capture",
    "wait_deadline_exhausted",
    "fatal_follower_failure",
    "classifier_timeout",
}
STRICT_WAITING = {
    "waiting_for_classification",
    "strict_audit_in_progress",
    "interrupted",
}
STRICT_TERMINAL = {
    "upstream_terminal_without_classification",
    "wait_deadline_exhausted",
    "fatal_follower_failure",
    "strict_auditor_timeout",
}
TRANSITION_KINDS = {
    "same_worker_attempt_progress",
    "same_worker_same_attempt_continuity",
    "same_worker_point_liveness",
    "same_phase_retry_rollover",
    "phase_transition",
    "terminal_transfer_completion",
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


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def object_hash(value: dict[str, Any]) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def require_sha256(value: Any, label: str) -> str:
    text = str(value or "")
    if len(text) != 64 or any(character not in "0123456789abcdef" for character in text):
        raise ValueError(f"{label} must be a lowercase SHA-256")
    return text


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
        if field not in value or float(value[field]) != 0.0:
            raise ValueError(f"{label} {field} must be present and zero")


def validate_policy(path: Path, expected_sha256: str) -> dict[str, Any]:
    if sha256_file(path) != expected_sha256:
        raise ValueError("strict-audit policy hash mismatch")
    policy = load_json_object(path)
    if policy.get("policy_version") != POLICY_VERSION:
        raise ValueError("strict-audit policy version mismatch")
    require_zero_hours(policy, "strict-audit policy")
    if policy.get("checkpoint_promotion_authorized") is not False:
        raise ValueError("strict-audit policy authorizes checkpoint promotion")
    auditors = policy.get("auditors") or {}
    if set(auditors) != TRANSITION_KINDS:
        raise ValueError("strict-audit policy transition set mismatch")
    for kind, record in auditors.items():
        if not record.get("audit_version") or not record.get("success_status"):
            raise ValueError(f"strict-audit policy metadata missing for {kind}")
        require_sha256(record.get("sha256"), f"{kind} auditor hash")
    return policy


def validate_state_header(
    value: dict[str, Any],
    *,
    version_field: str,
    expected_version: str,
    expected_configuration_sha256: str,
    label: str,
) -> str:
    if value.get(version_field) != expected_version:
        raise ValueError(f"{label} version mismatch")
    require_zero_hours(value, label)
    if value.get("configuration_sha256") != expected_configuration_sha256:
        raise ValueError(f"{label} configuration hash mismatch")
    return str(value.get("status") or "")


def validate_snapshot_record(watch: dict[str, Any]) -> tuple[Path, dict[str, Any]]:
    record = watch.get("snapshot") or {}
    path = Path(str(record.get("path") or "")).resolve(strict=True)
    if path.name != "snapshot.json" or not path.parent.name.startswith(
        "omac_job_liveness_"
    ):
        raise ValueError("watch snapshot path has invalid layout")
    digest = sha256_file(path)
    if digest != record.get("sha256"):
        raise ValueError("watch snapshot hash mismatch")
    snapshot = load_json_object(path)
    if snapshot.get("snapshot_version") != "remote_job_liveness_snapshot_v1":
        raise ValueError("watch snapshot version mismatch")
    if snapshot.get("status") != "captured_read_only_job_liveness":
        raise ValueError("watch snapshot status mismatch")
    if "omac" not in str(snapshot.get("host") or "").casefold():
        raise ValueError("watch snapshot host is not OMAC")
    require_zero_hours(snapshot, "watch snapshot")
    return path, snapshot


def validate_classification(
    classifier_state: dict[str, Any], snapshot_path: Path
) -> tuple[Path, dict[str, Any], Path, Path]:
    record = classifier_state.get("classification") or {}
    path = Path(str(record.get("path") or "")).resolve(strict=True)
    digest = sha256_file(path)
    if digest != record.get("sha256"):
        raise ValueError("classification hash mismatch")
    classification = load_json_object(path)
    if classification.get("classification_version") != CLASSIFICATION_VERSION:
        raise ValueError("classification version mismatch")
    if classification.get("status") != "classified_transition_candidate_strict_audit_required":
        raise ValueError("classification status mismatch")
    if classification.get("strict_audit_required") is not True:
        raise ValueError("classification does not require strict audit")
    if classification.get("checkpoint_promotion_authorized") is not False:
        raise ValueError("classification authorizes checkpoint promotion")
    require_zero_hours(classification, "classification")
    transition_kind = str(classification.get("transition_kind") or "")
    if transition_kind not in TRANSITION_KINDS:
        raise ValueError("classification transition kind is unsupported")
    if record.get("transition_kind") != transition_kind:
        raise ValueError("classifier state transition kind mismatch")
    if record.get("checkpoint_promotion_authorized") is not False:
        raise ValueError("classifier state authorizes checkpoint promotion")
    before = Path(str(classification.get("before_snapshot") or "")).resolve(strict=True)
    after = Path(str(classification.get("after_snapshot") or "")).resolve(strict=True)
    if after != snapshot_path:
        raise ValueError("classification after snapshot differs from watch snapshot")
    for candidate, hash_field in (
        (before, "before_snapshot_sha256"),
        (after, "after_snapshot_sha256"),
    ):
        if sha256_file(candidate) != classification.get(hash_field):
            raise ValueError(f"classification {hash_field} mismatch")
    return path, classification, before, after


def validate_strict_audit(
    strict_state: dict[str, Any],
    classification_path: Path,
    classification: dict[str, Any],
    before: Path,
    after: Path,
    policy: dict[str, Any],
) -> tuple[Path, dict[str, Any], bool]:
    classification_digest = sha256_file(classification_path)
    if (
        strict_state.get("classification_path") != str(classification_path)
        or strict_state.get("classification_sha256") != classification_digest
    ):
        raise ValueError("strict follower classification binding mismatch")
    transition_kind = str(classification["transition_kind"])
    if strict_state.get("transition_kind") != transition_kind:
        raise ValueError("strict follower transition kind mismatch")
    record = strict_state.get("strict_audit") or {}
    path = Path(str(record.get("path") or "")).resolve(strict=True)
    digest = sha256_file(path)
    if digest != record.get("sha256"):
        raise ValueError("strict audit hash mismatch")
    if record.get("transition_kind") != transition_kind:
        raise ValueError("strict audit record transition kind mismatch")
    if record.get("checkpoint_promotion_authorized") is not False:
        raise ValueError("strict audit record authorizes checkpoint promotion")
    audit = load_json_object(path)
    expected = policy["auditors"][transition_kind]
    if audit.get("audit_version") != expected.get("audit_version"):
        raise ValueError("strict audit version differs from policy")
    if audit.get("status") != expected.get("success_status"):
        raise ValueError("strict audit status differs from policy")
    require_zero_hours(audit, "strict audit")
    promotion = audit.get("checkpoint_promotion_authorized")
    if promotion is not None and promotion is not False:
        raise ValueError("strict audit authorizes checkpoint promotion")
    if audit.get("controller_id") != classification.get("controller_id"):
        raise ValueError("strict audit controller ID mismatch")
    if transition_kind == "same_worker_point_liveness":
        expected_inputs = {
            "snapshot": str(after),
            "snapshot_sha256": classification.get("after_snapshot_sha256"),
        }
    else:
        expected_inputs = {
            "before_snapshot": str(before),
            "before_snapshot_sha256": classification.get("before_snapshot_sha256"),
            "after_snapshot": str(after),
            "after_snapshot_sha256": classification.get("after_snapshot_sha256"),
        }
    for field, value in expected_inputs.items():
        if audit.get(field) != value:
            raise ValueError(f"strict audit {field} mismatch")
    completion = transition_kind == "terminal_transfer_completion"
    if bool(audit.get("full_transfer_completion_verified")) != completion:
        raise ValueError("strict audit completion flag mismatch")
    if bool(record.get("full_transfer_completion_verified")) != completion:
        raise ValueError("strict audit record completion flag mismatch")
    return path, audit, completion


def base_state(configuration: dict[str, Any], config_sha256: str) -> dict[str, Any]:
    started = utc_now()
    return {
        "follower_version": FOLLOWER_VERSION,
        "status": "waiting_for_cycle_completion",
        "started_at": format_time(started),
        "deadline_at": format_time(
            started + timedelta(seconds=float(configuration["max_wait_sec"]))
        ),
        "updated_at": format_time(started),
        "configuration": configuration,
        "configuration_sha256": config_sha256,
        "operator_intervention_required_now": False,
        "safe_next_action": "wait_for_local_liveness_cycle",
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "checkpoint_promotion_authorized": False,
        "counting_rule": (
            "Sealing local observation artifacts does not refresh a checkpoint, "
            "establish corpus eligibility, or count accepted hours."
        ),
    }


def update_state(state: dict[str, Any], **changes: Any) -> dict[str, Any]:
    result = dict(state)
    result.update(changes)
    result["updated_at"] = format_time()
    return result


def validate_existing_state(
    state: dict[str, Any], configuration: dict[str, Any], config_sha256: str
) -> None:
    if state.get("follower_version") != FOLLOWER_VERSION:
        raise ValueError("cycle receipt follower state version mismatch")
    require_zero_hours(state, "cycle receipt follower state")
    if state.get("checkpoint_promotion_authorized") is not False:
        raise ValueError("cycle receipt follower state authorizes checkpoint promotion")
    if state.get("configuration") != configuration:
        raise ValueError("cycle receipt follower configuration changed; use a new state path")
    if state.get("configuration_sha256") != config_sha256:
        raise ValueError("cycle receipt follower configuration hash mismatch")
    parse_time(state.get("deadline_at"), "cycle receipt follower deadline")


class SignalController:
    def __init__(self) -> None:
        self.signum: int | None = None
        self.event = threading.Event()

    def handle(self, signum: int, _frame: Any) -> None:
        if self.signum is None:
            self.signum = signum
        self.event.set()


def terminal_return_code(state: dict[str, Any]) -> int | None:
    status = state.get("status")
    if status == "cycle_receipt_sealed":
        record = state.get("receipt") or {}
        path = Path(str(record.get("path") or "")).resolve(strict=True)
        if sha256_file(path) != record.get("sha256"):
            raise ValueError("sealed cycle receipt hash changed")
        print(f"receipt={path}")
        return 0
    if status in {"upstream_terminal_without_receipt", "wait_deadline_exhausted"}:
        return int(state.get("last_exit_code") or TRANSIENT_EXIT_CODE)
    if status == "fatal_follower_failure":
        code = int(state.get("last_exit_code") or 1)
        return code if 0 < code < 128 else 1
    return None


def run(args: argparse.Namespace) -> int:
    watch_path = args.watch_state.resolve()
    classifier_path = args.classifier_follower_state.resolve()
    strict_path = args.strict_follower_state.resolve()
    policy_path = args.policy.resolve(strict=True)
    receipt_path = args.receipt.resolve()
    state_path = args.state.resolve()
    if args.poll_interval_sec <= 0 or args.max_wait_sec <= 0:
        raise ValueError("poll interval and max wait must be positive")
    if len({watch_path, classifier_path, strict_path, receipt_path, state_path}) != 5:
        raise ValueError("cycle state and output paths must be distinct")
    expected_policy_sha256 = require_sha256(
        args.expected_policy_sha256, "expected policy hash"
    )
    validate_policy(policy_path, expected_policy_sha256)
    configuration = {
        "watch_state": str(watch_path),
        "expected_watch_configuration_sha256": args.expected_watch_configuration_sha256,
        "classifier_follower_state": str(classifier_path),
        "expected_classifier_configuration_sha256": (
            args.expected_classifier_configuration_sha256
        ),
        "strict_follower_state": str(strict_path),
        "expected_strict_configuration_sha256": args.expected_strict_configuration_sha256,
        "policy": str(policy_path),
        "expected_policy_sha256": expected_policy_sha256,
        "receipt": str(receipt_path),
        "poll_interval_sec": args.poll_interval_sec,
        "max_wait_sec": args.max_wait_sec,
    }
    config_sha256 = object_hash(configuration)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = state_path.with_suffix(state_path.suffix + ".lock")
    lock_handle = lock_path.open("a+", encoding="utf-8")
    try:
        try:
            fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(f"cycle receipt follower state is already locked: {state_path}", file=sys.stderr)
            return LOCKED_EXIT_CODE
        if state_path.exists():
            state = load_json_object(state_path)
            validate_existing_state(state, configuration, config_sha256)
        else:
            state = base_state(configuration, config_sha256)
            write_json_atomic(state_path, state)
        terminal = terminal_return_code(state)
        if terminal is not None:
            return terminal
        if receipt_path.exists():
            state = update_state(
                state,
                status="fatal_follower_failure",
                last_exit_code=2,
                failure="cycle receipt already exists",
                operator_intervention_required_now=True,
                safe_next_action="inspect_existing_cycle_receipt",
            )
            write_json_atomic(state_path, state)
            return 2

        deadline = parse_time(state["deadline_at"], "cycle receipt follower deadline")
        controller = SignalController()
        previous_handlers = {}
        for signum in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
            previous_handlers[signum] = signal.signal(signum, controller.handle)
        try:
            while True:
                if controller.signum is not None:
                    state = update_state(
                        state,
                        status="interrupted",
                        interruption_signal=controller.signum,
                        operator_intervention_required_now=False,
                        safe_next_action="resume_same_cycle_receipt_follower_state",
                    )
                    write_json_atomic(state_path, state)
                    return 128 + controller.signum
                if utc_now() >= deadline:
                    state = update_state(
                        state,
                        status="wait_deadline_exhausted",
                        last_exit_code=TRANSIENT_EXIT_CODE,
                        operator_intervention_required_now=True,
                        safe_next_action="inspect_liveness_cycle_then_start_a_new_receipt_state",
                    )
                    write_json_atomic(state_path, state)
                    return TRANSIENT_EXIT_CODE
                try:
                    watch = load_json_object(watch_path)
                    classifier = load_json_object(classifier_path)
                    strict = load_json_object(strict_path)
                    watch_status = validate_state_header(
                        watch,
                        version_field="watch_version",
                        expected_version=WATCH_VERSION,
                        expected_configuration_sha256=args.expected_watch_configuration_sha256,
                        label="watch state",
                    )
                    classifier_status = validate_state_header(
                        classifier,
                        version_field="follower_version",
                        expected_version=CLASSIFIER_FOLLOWER_VERSION,
                        expected_configuration_sha256=args.expected_classifier_configuration_sha256,
                        label="classifier follower state",
                    )
                    strict_status = validate_state_header(
                        strict,
                        version_field="runner_version",
                        expected_version=STRICT_FOLLOWER_VERSION,
                        expected_configuration_sha256=args.expected_strict_configuration_sha256,
                        label="strict follower state",
                    )
                    if strict.get("checkpoint_promotion_authorized") is not False:
                        raise ValueError("strict follower state authorizes checkpoint promotion")
                    if watch_status not in WATCH_WAITING | WATCH_TERMINAL | {"capture_succeeded"}:
                        raise ValueError("watch state status is unknown")
                    if classifier_status not in CLASSIFIER_WAITING | CLASSIFIER_TERMINAL | {
                        "classification_succeeded"
                    }:
                        raise ValueError("classifier follower status is unknown")
                    if strict_status not in STRICT_WAITING | STRICT_TERMINAL | {
                        "strict_audit_succeeded"
                    }:
                        raise ValueError("strict follower status is unknown")
                    if classifier_status == "classification_succeeded" and watch_status != "capture_succeeded":
                        raise ValueError("classifier succeeded before watch capture")
                    if strict_status == "strict_audit_succeeded" and classifier_status != "classification_succeeded":
                        raise ValueError("strict audit succeeded before classification")
                except (OSError, ValueError, json.JSONDecodeError) as error:
                    state = update_state(
                        state,
                        status="fatal_follower_failure",
                        last_exit_code=2,
                        failure=str(error),
                        operator_intervention_required_now=True,
                        safe_next_action="inspect_invalid_liveness_cycle_state",
                    )
                    write_json_atomic(state_path, state)
                    return 2
                state = update_state(
                    state,
                    status="waiting_for_cycle_completion",
                    observed_watch_status=watch_status,
                    observed_classifier_status=classifier_status,
                    observed_strict_status=strict_status,
                    operator_intervention_required_now=False,
                    safe_next_action="wait_for_local_liveness_cycle",
                )
                write_json_atomic(state_path, state)
                terminal_status = next(
                    (
                        status
                        for status, terminal_set in (
                            (watch_status, WATCH_TERMINAL),
                            (classifier_status, CLASSIFIER_TERMINAL),
                            (strict_status, STRICT_TERMINAL),
                        )
                        if status in terminal_set
                    ),
                    None,
                )
                if terminal_status is not None:
                    source = (
                        watch
                        if terminal_status == watch_status
                        else classifier
                        if terminal_status == classifier_status
                        else strict
                    )
                    code = int(source.get("last_exit_code") or TRANSIENT_EXIT_CODE)
                    state = update_state(
                        state,
                        status="upstream_terminal_without_receipt",
                        upstream_terminal_status=terminal_status,
                        last_exit_code=code,
                        operator_intervention_required_now=True,
                        safe_next_action="inspect_terminal_liveness_cycle_state",
                    )
                    write_json_atomic(state_path, state)
                    return code if 0 < code < 128 else 1
                if (
                    watch_status != "capture_succeeded"
                    or classifier_status != "classification_succeeded"
                    or strict_status != "strict_audit_succeeded"
                ):
                    controller.event.wait(args.poll_interval_sec)
                    continue

                try:
                    policy = validate_policy(policy_path, expected_policy_sha256)
                    snapshot_path, snapshot = validate_snapshot_record(watch)
                    classification_path, classification, before, after = (
                        validate_classification(classifier, snapshot_path)
                    )
                    strict_audit_path, strict_audit, completion = validate_strict_audit(
                        strict,
                        classification_path,
                        classification,
                        before,
                        after,
                        policy,
                    )
                except (OSError, ValueError, json.JSONDecodeError) as error:
                    state = update_state(
                        state,
                        status="fatal_follower_failure",
                        last_exit_code=2,
                        failure=str(error),
                        operator_intervention_required_now=True,
                        safe_next_action="inspect_cross_binding_failure_before_receipt",
                    )
                    write_json_atomic(state_path, state)
                    return 2
                transition_kind = str(classification["transition_kind"])
                receipt = {
                    "receipt_version": RECEIPT_VERSION,
                    "status": (
                        "sealed_terminal_transfer_completion_candidate_review_required"
                        if completion
                        else "sealed_nonterminal_liveness_cycle_review_required"
                    ),
                    "generated_at": format_time(),
                    "watch_state": str(watch_path),
                    "watch_state_sha256_at_seal": sha256_file(watch_path),
                    "snapshot": str(snapshot_path),
                    "snapshot_sha256": sha256_file(snapshot_path),
                    "snapshot_host": snapshot.get("host"),
                    "classification_follower_state": str(classifier_path),
                    "classification_follower_state_sha256_at_seal": sha256_file(
                        classifier_path
                    ),
                    "classification": str(classification_path),
                    "classification_sha256": sha256_file(classification_path),
                    "strict_follower_state": str(strict_path),
                    "strict_follower_state_sha256_at_seal": sha256_file(strict_path),
                    "strict_audit": str(strict_audit_path),
                    "strict_audit_sha256": sha256_file(strict_audit_path),
                    "strict_audit_version": strict_audit.get("audit_version"),
                    "strict_audit_status": strict_audit.get("status"),
                    "strict_audit_verified": True,
                    "policy": str(policy_path),
                    "policy_sha256": expected_policy_sha256,
                    "controller_id": classification.get("controller_id"),
                    "transition_kind": transition_kind,
                    "full_transfer_completion_verified": completion,
                    "checkpoint_promotion_authorized": False,
                    "operator_intervention_required_now": False,
                    "safe_next_action": (
                        "review_completion_receipt_before_checkpoint_refresh"
                        if completion
                        else "review_receipt_then_start_new_cycle_from_sealed_snapshot"
                    ),
                    "candidate_audio_hours": 0.0,
                    "counted_hours": 0.0,
                    "final_accepted_hours": 0.0,
                    "counting_rule": (
                        "This receipt proves only local cross-binding of one observation, "
                        "classification, and strict audit. It does not refresh a checkpoint, "
                        "establish corpus eligibility, or count accepted hours."
                    ),
                }
                write_json_atomic(receipt_path, receipt)
                state = update_state(
                    state,
                    status="cycle_receipt_sealed",
                    receipt={
                        "path": str(receipt_path),
                        "sha256": sha256_file(receipt_path),
                        "transition_kind": transition_kind,
                        "full_transfer_completion_verified": completion,
                        "checkpoint_promotion_authorized": False,
                    },
                    operator_intervention_required_now=False,
                    safe_next_action=receipt["safe_next_action"],
                )
                write_json_atomic(state_path, state)
                print(f"receipt={receipt_path}")
                return 0
        finally:
            for signum, handler in previous_handlers.items():
                signal.signal(signum, handler)
    finally:
        lock_handle.close()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    repo_root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser()
    parser.add_argument("--watch-state", type=Path, required=True)
    parser.add_argument("--expected-watch-configuration-sha256", required=True)
    parser.add_argument("--classifier-follower-state", type=Path, required=True)
    parser.add_argument("--expected-classifier-configuration-sha256", required=True)
    parser.add_argument("--strict-follower-state", type=Path, required=True)
    parser.add_argument("--expected-strict-configuration-sha256", required=True)
    parser.add_argument(
        "--policy",
        type=Path,
        default=repo_root
        / "audio_cleaning"
        / "sources"
        / "omac_liveness_strict_audit_policy_v1.json",
    )
    parser.add_argument("--expected-policy-sha256", required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--poll-interval-sec", type=float, default=60.0)
    parser.add_argument("--max-wait-sec", type=float, default=691200.0)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    try:
        return run(parse_args(argv))
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"OMAC liveness cycle follower failed: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
