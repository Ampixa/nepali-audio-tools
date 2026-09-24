#!/usr/bin/env python3
"""Audit non-sensitive completion evidence for one external owner action."""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import socket
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
sys.path.insert(0, str(SCRIPT_DIR.parent))

import audit_external_action_queue as queue_auditor  # noqa: E402
from host_safety import require_heavy_worker  # noqa: E402


AUDITOR_VERSION = "external_action_completion_evidence_auditor_v1"
COMPLETION_VERSION = "external_action_completion_evidence_v1"
SOURCE_PINS_VERSION = "external_action_completion_evidence_auditor_source_pins_v1"
AUDITOR_SOURCE_PATH = Path(__file__).resolve()
SOURCE_PATHS = {
    "external_action_queue_auditor": Path(queue_auditor.__file__).resolve(),
    "external_action_completion_evidence_auditor": AUDITOR_SOURCE_PATH,
}
COMPLETION_ID_PATTERN = re.compile(
    r"^external-action-completion-[a-z0-9][a-z0-9._-]{0,95}$"
)
OPAQUE_ID_PATTERN = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._:-]{0,159}$")
SENSITIVE_VALUE_PATTERNS = (
    re.compile(r"\bhf_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\b(?:sk|ghp|github_pat)-?[A-Za-z0-9_]{20,}\b"),
    re.compile(r"-----BEGIN [A-Z ]*(?:PRIVATE KEY|CERTIFICATE)-----"),
)
COMPLETION_KEYS = {
    "version",
    "completion_id",
    "created_at",
    "queue",
    "action_id",
    "owner_role",
    "action_class",
    "prior_status",
    "completion_evidence",
    "custody_artifacts",
    "independent_review",
    "counted_hours",
    "final_accepted_hours",
}
EVIDENCE_RECORD_KEYS = {"path", "sha256"}
ARTIFACT_KEYS = {
    "artifact_id",
    "custody_reference",
    "sha256",
    "captured_at",
    "access_control_class",
    "payload_in_repository",
}
REVIEW_KEYS = {
    "reviewed_at",
    "reviewer_role",
    "review_reference",
    "evidence_fields_verified",
    "artifact_hashes_verified",
    "sensitive_material_excluded_from_record",
}
ACCESS_CONTROL_CLASSES = {
    "credential_authorization": "restricted_security",
    "procurement": "restricted_procurement",
    "legal_review": "restricted_legal",
    "budget_approval": "restricted_budget",
    "contracting": "restricted_contracting",
    "staffing": "restricted_staffing",
}
DEADLINE_FIELDS = {"response_due_timestamp", "pilot_delivery_due_timestamp"}
LIST_FIELDS = {"approved_stage_ids"}
BOOLEAN_FIELDS = {"credential_handling_confirmation"}
NUMBER_FIELDS = {
    "reviewer_capacity_hours",
    "maximum_assigned_playback_hours",
    "actual_assigned_playback_hours",
}


sha256_file = queue_auditor.sha256_file


def require_sha256(value: Any, label: str) -> str:
    text = str(value or "").strip()
    if not queue_auditor.is_sha256(text):
        raise ValueError(f"{label} is not a lowercase SHA-256")
    return text


def verify_hash(path: Path, expected: Any, label: str) -> str:
    digest = require_sha256(expected, f"expected {label} hash")
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"{label} is not a regular non-symlink file: {path}")
    actual = sha256_file(path)
    if actual != digest:
        raise ValueError(
            f"sha256 mismatch for {label} {path}: expected {digest}, got {actual}"
        )
    return actual


def evidence(path: Path, digest: str | None = None) -> dict[str, str]:
    return {
        "path": str(path.resolve()),
        "sha256": digest if digest is not None else sha256_file(path),
    }


def parse_timestamp(value: Any, label: str) -> datetime:
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"{label} timestamp is empty")
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{label} timestamp is invalid") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{label} timestamp must include an explicit timezone")
    return parsed.astimezone(timezone.utc)


def require_opaque_text(value: Any, label: str, *, identifier: bool = False) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{label} must be a string")
    text = value.strip()
    if not text or text != value or "\n" in text or "\r" in text or len(text) > 256:
        raise ValueError(f"{label} must be a nonempty bounded single-line string")
    if identifier and OPAQUE_ID_PATTERN.fullmatch(text) is None:
        raise ValueError(f"{label} must be an opaque identifier")
    return text


def find_sensitive_values(value: Any, prefix: str = "") -> list[str]:
    matches: list[str] = []
    if isinstance(value, dict):
        for key, child in value.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            matches.extend(find_sensitive_values(child, path))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            matches.extend(find_sensitive_values(child, f"{prefix}[{index}]"))
    elif isinstance(value, str):
        if any(pattern.search(value) for pattern in SENSITIVE_VALUE_PATTERNS):
            matches.append(prefix)
    return matches


def read_source_pins(path: Path, expected_sha256: str) -> tuple[dict[str, str], str]:
    pins_hash = verify_hash(path, expected_sha256, "completion auditor source pins")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or set(value) != {"version", "sources"}:
        raise ValueError("completion auditor source pins keys mismatch")
    if value.get("version") != SOURCE_PINS_VERSION:
        raise ValueError("completion auditor source pins version mismatch")
    sources = value.get("sources")
    if not isinstance(sources, dict) or set(sources) != set(SOURCE_PATHS):
        raise ValueError("completion auditor source pins source keys mismatch")
    result = {}
    for label, record in sources.items():
        if not isinstance(record, dict) or set(record) != {"sha256"}:
            raise ValueError(f"completion source pin {label} keys mismatch")
        result[label] = require_sha256(record.get("sha256"), f"source pin {label}")
    return result, pins_hash


def verify_sources(pins: dict[str, str]) -> dict[str, str]:
    return {
        label: verify_hash(path, pins[label], f"{label} source")
        for label, path in SOURCE_PATHS.items()
    }


def require_repo_root(path_value: Path) -> Path:
    path = path_value.resolve()
    if not path_value.is_dir() or path_value.is_symlink():
        raise ValueError("repository root is not a non-symlink directory")
    return path


def read_queue(
    path: Path, expected_sha256: str, repo_root: Path
) -> tuple[dict[str, Any], dict[str, Any], str, list[tuple[str, Path, str]]]:
    queue_hash = verify_hash(path, expected_sha256, "external action queue")
    queue = json.loads(path.read_text(encoding="utf-8"))
    report = queue_auditor.audit(path, repo_root)
    if (
        report.get("status") != "passed"
        or report.get("auditor_version") != queue_auditor.AUDITOR_VERSION
        or report.get("queue") != str(path.resolve())
        or report.get("queue_sha256") != queue_hash
        or report.get("repo_root") != str(repo_root)
        or report.get("issue_count") != 0
        or report.get("ready_as_fail_closed_action_queue") is not True
        or report.get("all_external_actions_complete") is not False
        or report.get("candidate_audio_hours") != 0.0
        or report.get("final_accepted_hours") != 0.0
    ):
        raise ValueError("external action queue audit did not pass exactly")
    records = [("queue", path.resolve(), queue_hash)]
    for row in queue["evidence"]:
        evidence_path = queue_auditor.safe_repo_path(repo_root, row["path"])
        if evidence_path is None:
            raise ValueError("queue evidence path became unsafe")
        records.append(
            (f"queue_evidence_{row['evidence_id']}", evidence_path, row["sha256"])
        )
    return queue, report, queue_hash, records


def read_evidence_record(
    value: Any, expected_path: Path, expected_hash: str, label: str
) -> None:
    if not isinstance(value, dict) or set(value) != EVIDENCE_RECORD_KEYS:
        raise ValueError(f"{label} evidence keys mismatch")
    path = Path(str(value.get("path") or ""))
    if (
        not path.is_absolute()
        or path.resolve() != path
        or path != expected_path.resolve()
        or value.get("sha256") != expected_hash
    ):
        raise ValueError(f"{label} evidence identity mismatch")


def validate_artifacts(
    value: Any,
    action_class: str,
    created_at: datetime,
) -> tuple[list[dict[str, Any]], set[str]]:
    if not isinstance(value, list) or not value:
        raise ValueError("completion custody artifacts must be a nonempty array")
    artifacts: list[dict[str, Any]] = []
    artifact_ids: set[str] = set()
    hashes: set[str] = set()
    expected_class = ACCESS_CONTROL_CLASSES[action_class]
    for index, artifact in enumerate(value, 1):
        if not isinstance(artifact, dict) or set(artifact) != ARTIFACT_KEYS:
            raise ValueError(f"custody artifact {index} keys mismatch")
        artifact_id = require_opaque_text(
            artifact.get("artifact_id"), f"custody artifact {index} ID", identifier=True
        )
        custody_reference = require_opaque_text(
            artifact.get("custody_reference"),
            f"custody artifact {index} reference",
            identifier=True,
        )
        digest = require_sha256(
            artifact.get("sha256"), f"custody artifact {index} hash"
        )
        captured_at = parse_timestamp(
            artifact.get("captured_at"), f"custody artifact {index} captured_at"
        )
        if captured_at > created_at:
            raise ValueError("custody artifact capture time follows completion record")
        if artifact.get("access_control_class") != expected_class:
            raise ValueError("custody artifact access-control class mismatch")
        if artifact.get("payload_in_repository") is not False:
            raise ValueError("custody artifact payload_in_repository must be false")
        if artifact_id in artifact_ids or digest in hashes:
            raise ValueError("custody artifact IDs and hashes must be unique")
        artifact_ids.add(artifact_id)
        hashes.add(digest)
        artifacts.append(
            {
                **artifact,
                "artifact_id": artifact_id,
                "custody_reference": custody_reference,
                "sha256": digest,
            }
        )
    return artifacts, hashes


def validate_completion_fields(
    value: Any,
    expected_fields: list[str],
    action: dict[str, Any],
    queue: dict[str, Any],
    artifact_hashes: set[str],
    created_at: datetime,
) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != set(expected_fields):
        raise ValueError("completion evidence fields do not exactly match the queue")
    queue_evidence_hashes = {
        row["sha256"]
        for row in queue["evidence"]
        if row["evidence_id"] in action["evidence_ids"]
    }
    allowed_hashes = artifact_hashes | queue_evidence_hashes
    parsed_timestamps: dict[str, datetime] = {}
    for field in expected_fields:
        field_value = value[field]
        if field in BOOLEAN_FIELDS:
            if field_value is not True:
                raise ValueError(f"completion evidence {field} must be true")
        elif field in NUMBER_FIELDS:
            if isinstance(field_value, bool) or not isinstance(field_value, (int, float)):
                raise ValueError(f"completion evidence {field} must be numeric")
            number = float(field_value)
            if not math.isfinite(number) or number <= 0:
                raise ValueError(f"completion evidence {field} must be positive and finite")
        elif field in LIST_FIELDS:
            if (
                not isinstance(field_value, list)
                or not field_value
                or len(field_value) != len(set(field_value))
            ):
                raise ValueError(f"completion evidence {field} must be unique nonempty IDs")
            for index, item in enumerate(field_value, 1):
                require_opaque_text(item, f"completion evidence {field} item {index}", identifier=True)
        elif field.endswith("_timestamp"):
            timestamp = parse_timestamp(field_value, f"completion evidence {field}")
            parsed_timestamps[field] = timestamp
            if field not in DEADLINE_FIELDS and timestamp > created_at:
                raise ValueError(f"completion evidence {field} follows record creation")
        elif field.endswith("_sha256"):
            digest = require_sha256(field_value, f"completion evidence {field}")
            if digest not in allowed_hashes:
                raise ValueError(f"completion evidence {field} is not custody-bound")
        else:
            require_opaque_text(field_value, f"completion evidence {field}")

    if "authorization_scope" in value and value["authorization_scope"] != action["blocking_scope"]:
        raise ValueError("authorization scope does not match the blocked scope")
    if {"sent_timestamp", "response_due_timestamp"} <= set(parsed_timestamps):
        if parsed_timestamps["response_due_timestamp"] <= parsed_timestamps["sent_timestamp"]:
            raise ValueError("response due time must follow the sent time")
    if {"effective_timestamp", "pilot_delivery_due_timestamp"} <= set(parsed_timestamps):
        if parsed_timestamps["pilot_delivery_due_timestamp"] <= parsed_timestamps["effective_timestamp"]:
            raise ValueError("pilot delivery due time must follow the effective time")
    if {"maximum_assigned_playback_hours", "actual_assigned_playback_hours"} <= set(value):
        maximum = float(value["maximum_assigned_playback_hours"])
        actual = float(value["actual_assigned_playback_hours"])
        capacity = float(value["reviewer_capacity_hours"])
        if maximum > 20.0 or actual > maximum or actual > capacity:
            raise ValueError("staffing playback hours exceed the approved limits")
    return value


def validate_review(
    value: Any,
    owner_role: str,
    created_at: datetime,
) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != REVIEW_KEYS:
        raise ValueError("independent review keys mismatch")
    reviewed_at = parse_timestamp(value.get("reviewed_at"), "independent review")
    if reviewed_at < created_at:
        raise ValueError("independent review predates completion record")
    if reviewed_at > datetime.now(timezone.utc):
        raise ValueError("independent review time is in the future")
    reviewer_role = require_opaque_text(
        value.get("reviewer_role"), "independent reviewer role", identifier=True
    )
    if reviewer_role == owner_role:
        raise ValueError("independent reviewer role must differ from the action owner")
    require_opaque_text(
        value.get("review_reference"), "independent review reference", identifier=True
    )
    for field in (
        "evidence_fields_verified",
        "artifact_hashes_verified",
        "sensitive_material_excluded_from_record",
    ):
        if value.get(field) is not True:
            raise ValueError(f"independent review {field} must be true")
    return value


def read_completion_record(
    path: Path,
    expected_sha256: str,
    queue_path: Path,
    queue_hash: str,
    queue: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], str]:
    completion_hash = verify_hash(path, expected_sha256, "completion record")
    record = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(record, dict) or set(record) != COMPLETION_KEYS:
        raise ValueError("completion record keys mismatch")
    if record.get("version") != COMPLETION_VERSION:
        raise ValueError("completion record version mismatch")
    completion_id = str(record.get("completion_id") or "")
    if COMPLETION_ID_PATTERN.fullmatch(completion_id) is None:
        raise ValueError("completion record ID mismatch")
    if queue_auditor.find_forbidden_keys(record):
        raise ValueError("completion record contains a forbidden sensitive key")
    if find_sensitive_values(record):
        raise ValueError("completion record contains a credential-like value")
    created_at = parse_timestamp(record.get("created_at"), "completion record created_at")
    if created_at > datetime.now(timezone.utc):
        raise ValueError("completion record creation time is in the future")
    read_evidence_record(record.get("queue"), queue_path, queue_hash, "queue")
    actions = {row["action_id"]: row for row in queue["actions"]}
    action_id = str(record.get("action_id") or "")
    if action_id not in actions:
        raise ValueError("completion action is not open in the bound queue")
    action = actions[action_id]
    expected_completion_id = f"external-action-completion-{action_id}"
    if completion_id != expected_completion_id and not completion_id.startswith(
        f"{expected_completion_id}-"
    ):
        raise ValueError("completion record ID does not match the action")
    if action["dependencies"]:
        raise ValueError("dependent action requires a later prerequisite-bound queue revision")
    if (
        record.get("owner_role") != action["owner_role"]
        or record.get("action_class") != action["action_class"]
        or record.get("prior_status") != action["status"]
    ):
        raise ValueError("completion action identity does not match the queue")
    for field in ("counted_hours", "final_accepted_hours"):
        if record.get(field) != 0 or isinstance(record.get(field), bool):
            raise ValueError(f"completion record {field} must be exactly zero")
    artifacts, artifact_hashes = validate_artifacts(
        record.get("custody_artifacts"), action["action_class"], created_at
    )
    validate_completion_fields(
        record.get("completion_evidence"),
        action["completion_evidence_fields"],
        action,
        queue,
        artifact_hashes,
        created_at,
    )
    validate_review(record.get("independent_review"), action["owner_role"], created_at)
    return record, action, completion_hash


def require_output_location(output_path_value: Path, protected_files: list[Path]) -> Path:
    output_path = output_path_value.resolve()
    if any(output_path == path.resolve() for path in protected_files):
        raise ValueError("completion audit output overlaps a protected input")
    if os.path.lexists(output_path):
        raise ValueError(f"completion audit output already exists: {output_path}")
    return output_path


def verify_closing_state(
    records: list[tuple[str, Path, str]],
    queue_path: Path,
    repo_root: Path,
    expected_queue_report: dict[str, Any],
) -> None:
    for label, path, digest in records:
        if not path.is_file() or path.is_symlink() or sha256_file(path) != digest:
            raise ValueError(f"{label} changed before completion audit publication")
    current_report = queue_auditor.audit(queue_path, repo_root)
    for field, expected in expected_queue_report.items():
        if field != "generated_at" and current_report.get(field) != expected:
            raise ValueError("external action queue audit changed before publication")


def build(
    completion_path: Path,
    completion_sha256: str,
    queue_path: Path,
    queue_sha256: str,
    repo_root_value: Path,
    source_pins_path: Path,
    source_pins_sha256: str,
    output_path_value: Path,
) -> dict[str, Any]:
    worker_memory_bytes = require_heavy_worker(
        "production external action completion evidence audit"
    )
    repo_root = require_repo_root(repo_root_value)
    pins, source_pins_hash = read_source_pins(source_pins_path, source_pins_sha256)
    source_hashes = verify_sources(pins)
    queue, queue_report, queue_hash, queue_records = read_queue(
        queue_path, queue_sha256, repo_root
    )
    record, action, completion_hash = read_completion_record(
        completion_path, completion_sha256, queue_path, queue_hash, queue
    )
    output_path = require_output_location(
        output_path_value, [completion_path, queue_path, source_pins_path, *SOURCE_PATHS.values()]
    )
    closing_records = [
        ("completion_record", completion_path.resolve(), completion_hash),
        ("source_pins", source_pins_path.resolve(), source_pins_hash),
        *[(f"source_{label}", SOURCE_PATHS[label], source_hashes[label]) for label in sorted(SOURCE_PATHS)],
        *queue_records,
    ]
    verify_closing_state(closing_records, queue_path, repo_root, queue_report)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = output_path.parent / f".{output_path.name}.completion-audit.lock"
    try:
        lock_path.mkdir()
    except FileExistsError as exc:
        raise ValueError(f"completion audit lock already exists: {lock_path}") from exc
    staging_root: Path | None = None
    detached_candidate: Path | None = None
    try:
        staging_root = Path(
            tempfile.mkdtemp(prefix=f".{output_path.name}.staging-", dir=output_path.parent)
        )
        result = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "status": "passed",
            "auditor_version": AUDITOR_VERSION,
            "host": socket.gethostname(),
            "worker_memory_bytes": worker_memory_bytes,
            "output": str(output_path),
            "completion_id": record["completion_id"],
            "action_id": action["action_id"],
            "action_class": action["action_class"],
            "owner_role": action["owner_role"],
            "prior_status": action["status"],
            "completion_contract_status": "verified_non_sensitive_evidence_package",
            "inputs": {
                "completion_record": evidence(completion_path, completion_hash),
                "queue": evidence(queue_path, queue_hash),
                "source_pins": evidence(source_pins_path, source_pins_hash),
            },
            "sources": {
                label: evidence(SOURCE_PATHS[label], source_hashes[label])
                for label in sorted(SOURCE_PATHS)
            },
            "custody_artifact_count": len(record["custody_artifacts"]),
            "dependency_count": 0,
            "ready_for_owner_queue_revision": True,
            "external_action_automatically_closed": False,
            "substantive_external_facts_machine_verified": False,
            "sensitive_payload_included": False,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
            "ready_for_counting": False,
            "production_host_policy": "remote_worker_only_not_orchestration_mac",
            "counting_rule": (
                "A passing report validates a non-sensitive completion evidence package "
                "for owner-controlled queue revision. It does not close the action, verify "
                "the external facts by machine, or count corpus hours."
            ),
        }
        candidate_path = staging_root / output_path.name
        candidate_path.write_text(
            json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        detached_candidate = output_path.parent / (
            f".{output_path.name}.candidate-{staging_root.name}"
        )
        os.rename(candidate_path, detached_candidate)
        shutil.rmtree(staging_root)
        staging_root = None
        verify_closing_state(closing_records, queue_path, repo_root, queue_report)
        os.rename(detached_candidate, output_path)
        detached_candidate = None
        return result
    except BaseException:
        if staging_root is not None:
            shutil.rmtree(staging_root, ignore_errors=True)
        if detached_candidate is not None:
            detached_candidate.unlink(missing_ok=True)
        raise
    finally:
        lock_path.rmdir()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--completion-record", required=True, type=Path)
    parser.add_argument("--completion-record-sha256", required=True)
    parser.add_argument("--queue", required=True, type=Path)
    parser.add_argument("--queue-sha256", required=True)
    parser.add_argument("--repo-root", required=True, type=Path)
    parser.add_argument("--source-pins", required=True, type=Path)
    parser.add_argument("--source-pins-sha256", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = build(
        args.completion_record,
        args.completion_record_sha256,
        args.queue,
        args.queue_sha256,
        args.repo_root,
        args.source_pins,
        args.source_pins_sha256,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
