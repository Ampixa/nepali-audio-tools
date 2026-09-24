#!/usr/bin/env python3
"""Audit an owner-authorized revision of the external action queue."""

from __future__ import annotations

import argparse
import json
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

import audit_external_action_completion_evidence as completion_auditor  # noqa: E402
from host_safety import require_heavy_worker  # noqa: E402


AUDITOR_VERSION = "external_action_queue_revision_auditor_v1"
REVISION_VERSION = "external_action_queue_revision_v1"
SOURCE_PINS_VERSION = "external_action_queue_revision_auditor_source_pins_v1"
AUDITOR_SOURCE_PATH = Path(__file__).resolve()
SOURCE_PATHS = {
    **completion_auditor.SOURCE_PATHS,
    "external_action_queue_revision_auditor": AUDITOR_SOURCE_PATH,
}
COMPLETION_SOURCE_LABELS = set(completion_auditor.SOURCE_PATHS)
REVISION_ID_PATTERN = re.compile(
    r"^external-action-queue-revision-[a-z0-9][a-z0-9._-]{0,95}$"
)
REVISION_KEYS = {
    "version",
    "revision_id",
    "created_at",
    "prior_queue",
    "completed_actions",
    "open_actions",
    "open_action_count",
    "owner_authorization",
    "automatic_replacement_authorized",
    "counted_hours",
    "final_accepted_hours",
}
COMPLETED_ACTION_KEYS = {"action_id", "completion_audit"}
OWNER_AUTHORIZATION_KEYS = {
    "authorized_at",
    "owner_role",
    "authorization_reference",
    "queue_replacement_authorized",
    "sensitive_payload_reviewed_absent",
}
COMPLETION_REPORT_KEYS = {
    "generated_at",
    "status",
    "auditor_version",
    "host",
    "worker_memory_bytes",
    "output",
    "completion_id",
    "action_id",
    "action_class",
    "owner_role",
    "prior_status",
    "completion_contract_status",
    "inputs",
    "sources",
    "custody_artifact_count",
    "dependency_count",
    "ready_for_owner_queue_revision",
    "external_action_automatically_closed",
    "substantive_external_facts_machine_verified",
    "sensitive_payload_included",
    "candidate_audio_hours",
    "counted_hours",
    "final_accepted_hours",
    "ready_for_counting",
    "production_host_policy",
    "counting_rule",
}
COMPLETION_INPUT_KEYS = {"completion_record", "queue", "source_pins"}


sha256_file = completion_auditor.sha256_file
require_sha256 = completion_auditor.require_sha256
verify_hash = completion_auditor.verify_hash
evidence = completion_auditor.evidence
parse_timestamp = completion_auditor.parse_timestamp


def read_source_pins(path: Path, expected_sha256: str) -> tuple[dict[str, str], str]:
    pins_hash = verify_hash(path, expected_sha256, "queue revision auditor source pins")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or set(value) != {"version", "sources"}:
        raise ValueError("queue revision auditor source pins keys mismatch")
    if value.get("version") != SOURCE_PINS_VERSION:
        raise ValueError("queue revision auditor source pins version mismatch")
    sources = value.get("sources")
    if not isinstance(sources, dict) or set(sources) != set(SOURCE_PATHS):
        raise ValueError("queue revision auditor source pins source keys mismatch")
    result = {}
    for label, record in sources.items():
        if not isinstance(record, dict) or set(record) != {"sha256"}:
            raise ValueError(f"queue revision source pin {label} keys mismatch")
        result[label] = require_sha256(record.get("sha256"), f"source pin {label}")
    return result, pins_hash


def verify_sources(pins: dict[str, str]) -> dict[str, str]:
    return {
        label: verify_hash(path, pins[label], f"{label} source")
        for label, path in SOURCE_PATHS.items()
    }


def parse_evidence_record(value: Any, label: str) -> tuple[Path, str]:
    if not isinstance(value, dict) or set(value) != completion_auditor.EVIDENCE_RECORD_KEYS:
        raise ValueError(f"{label} evidence keys mismatch")
    path = Path(str(value.get("path") or ""))
    if not path.is_absolute() or path.resolve() != path:
        raise ValueError(f"{label} evidence path must be canonical and absolute")
    digest = verify_hash(path, value.get("sha256"), label)
    return path, digest


def read_completion_audit(
    path: Path,
    expected_sha256: str,
    expected_action_id: str,
    queue_path: Path,
    queue_hash: str,
    queue: dict[str, Any],
    repo_root: Path,
    source_hashes: dict[str, str],
) -> tuple[dict[str, Any], dict[str, Any], str, list[tuple[str, Path, str]]]:
    audit_hash = verify_hash(path, expected_sha256, "completion evidence audit")
    report = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(report, dict) or set(report) != COMPLETION_REPORT_KEYS:
        raise ValueError("completion evidence audit keys mismatch")
    if (
        report.get("status") != "passed"
        or report.get("auditor_version") != completion_auditor.AUDITOR_VERSION
        or report.get("output") != str(path.resolve())
        or report.get("action_id") != expected_action_id
        or not str(report.get("host") or "").strip()
        or type(report.get("worker_memory_bytes")) is not int
        or report["worker_memory_bytes"] <= 0
        or report.get("completion_contract_status")
        != "verified_non_sensitive_evidence_package"
        or report.get("dependency_count") != 0
        or report.get("ready_for_owner_queue_revision") is not True
        or report.get("external_action_automatically_closed") is not False
        or report.get("substantive_external_facts_machine_verified") is not False
        or report.get("sensitive_payload_included") is not False
        or report.get("ready_for_counting") is not False
        or report.get("production_host_policy")
        != "remote_worker_only_not_orchestration_mac"
        or not str(report.get("counting_rule") or "").strip()
    ):
        raise ValueError("completion evidence audit identity mismatch")
    parse_timestamp(report.get("generated_at"), "completion audit generated_at")
    for field in ("candidate_audio_hours", "counted_hours", "final_accepted_hours"):
        if report.get(field) != 0 or isinstance(report.get(field), bool):
            raise ValueError(f"completion evidence audit {field} must be exactly zero")
    if type(report.get("custody_artifact_count")) is not int or report[
        "custody_artifact_count"
    ] < 1:
        raise ValueError("completion evidence audit custody count mismatch")

    inputs = report.get("inputs")
    if not isinstance(inputs, dict) or set(inputs) != COMPLETION_INPUT_KEYS:
        raise ValueError("completion evidence audit input keys mismatch")
    completion_path, completion_hash = parse_evidence_record(
        inputs["completion_record"], "completion record"
    )
    input_queue_path, input_queue_hash = parse_evidence_record(
        inputs["queue"], "completion audit queue"
    )
    if input_queue_path != queue_path.resolve() or input_queue_hash != queue_hash:
        raise ValueError("completion evidence audit queue identity mismatch")
    completion_pins_path, completion_pins_hash = parse_evidence_record(
        inputs["source_pins"], "completion auditor source pins"
    )
    completion_pins, verified_pins_hash = completion_auditor.read_source_pins(
        completion_pins_path, completion_pins_hash
    )
    if verified_pins_hash != completion_pins_hash or completion_pins != {
        label: source_hashes[label] for label in COMPLETION_SOURCE_LABELS
    }:
        raise ValueError("completion auditor source pins mismatch")
    report_sources = report.get("sources")
    if not isinstance(report_sources, dict) or set(report_sources) != COMPLETION_SOURCE_LABELS:
        raise ValueError("completion evidence audit source keys mismatch")
    records = [
        ("completion_audit", path.resolve(), audit_hash),
        ("completion_record", completion_path, completion_hash),
        ("completion_source_pins", completion_pins_path, completion_pins_hash),
    ]
    for label in sorted(COMPLETION_SOURCE_LABELS):
        source_path, source_hash = parse_evidence_record(
            report_sources[label], f"completion source {label}"
        )
        if (
            source_path != completion_auditor.SOURCE_PATHS[label]
            or source_hash != source_hashes[label]
        ):
            raise ValueError(f"completion evidence source identity mismatch: {label}")
        records.append((f"completion_source_{label}", source_path, source_hash))

    completion_record, action, verified_completion_hash = (
        completion_auditor.read_completion_record(
            completion_path,
            completion_hash,
            queue_path,
            queue_hash,
            queue,
        )
    )
    if verified_completion_hash != completion_hash:
        raise ValueError("completion record hash mismatch")
    if (
        action["action_id"] != expected_action_id
        or report.get("completion_id") != completion_record["completion_id"]
        or report.get("action_class") != action["action_class"]
        or report.get("owner_role") != action["owner_role"]
        or report.get("prior_status") != action["status"]
        or report.get("custody_artifact_count")
        != len(completion_record["custody_artifacts"])
    ):
        raise ValueError("completion evidence audit does not match replayed evidence")
    return report, action, audit_hash, records


def read_revision(
    path: Path,
    expected_sha256: str,
    queue_path: Path,
    queue_hash: str,
    queue: dict[str, Any],
    repo_root: Path,
    source_hashes: dict[str, str],
) -> tuple[dict[str, Any], str, list[tuple[str, Path, str]]]:
    revision_hash = verify_hash(path, expected_sha256, "queue revision")
    revision = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(revision, dict) or set(revision) != REVISION_KEYS:
        raise ValueError("queue revision keys mismatch")
    if revision.get("version") != REVISION_VERSION:
        raise ValueError("queue revision version mismatch")
    revision_id = str(revision.get("revision_id") or "")
    if REVISION_ID_PATTERN.fullmatch(revision_id) is None:
        raise ValueError("queue revision ID mismatch")
    if completion_auditor.queue_auditor.find_forbidden_keys(revision):
        raise ValueError("queue revision contains a forbidden sensitive key")
    if completion_auditor.find_sensitive_values(revision):
        raise ValueError("queue revision contains a credential-like value")
    created_at = parse_timestamp(revision.get("created_at"), "queue revision created_at")
    now = datetime.now(timezone.utc)
    if created_at > now:
        raise ValueError("queue revision creation time is in the future")
    completion_auditor.read_evidence_record(
        revision.get("prior_queue"), queue_path, queue_hash, "prior queue"
    )
    for field in ("counted_hours", "final_accepted_hours"):
        if revision.get(field) != 0 or isinstance(revision.get(field), bool):
            raise ValueError(f"queue revision {field} must be exactly zero")
    if revision.get("automatic_replacement_authorized") is not False:
        raise ValueError("automatic queue replacement must remain disabled")

    completed = revision.get("completed_actions")
    if not isinstance(completed, list) or not completed:
        raise ValueError("queue revision completed actions must be a nonempty array")
    completed_ids = []
    audit_paths: set[Path] = set()
    records: list[tuple[str, Path, str]] = [("queue_revision", path.resolve(), revision_hash)]
    for index, row in enumerate(completed, 1):
        if not isinstance(row, dict) or set(row) != COMPLETED_ACTION_KEYS:
            raise ValueError(f"completed action {index} keys mismatch")
        action_id = str(row.get("action_id") or "")
        audit_path, audit_hash = parse_evidence_record(
            row.get("completion_audit"), f"completed action {action_id} audit"
        )
        if audit_path in audit_paths:
            raise ValueError("completion audit paths must be unique")
        audit_paths.add(audit_path)
        report, _, _, audit_records = read_completion_audit(
            audit_path,
            audit_hash,
            action_id,
            queue_path,
            queue_hash,
            queue,
            repo_root,
            source_hashes,
        )
        if parse_timestamp(report["generated_at"], "completion audit generated_at") > created_at:
            raise ValueError("queue revision predates a completion audit")
        completed_ids.append(action_id)
        records.extend(audit_records)
    if completed_ids != sorted(set(completed_ids)):
        raise ValueError("completed action IDs must be unique and sorted")

    prior_actions = queue["actions"]
    completed_id_set = set(completed_ids)
    expected_open_actions = [
        {
            **action,
            "dependencies": [
                dependency
                for dependency in action["dependencies"]
                if dependency not in completed_id_set
            ],
        }
        for action in prior_actions
        if action["action_id"] not in completed_id_set
    ]
    if revision.get("open_actions") != expected_open_actions:
        raise ValueError("queue revision open actions do not preserve the exact partition")
    if revision.get("open_action_count") != len(expected_open_actions):
        raise ValueError("queue revision open action count mismatch")
    prior_ids = {action["action_id"] for action in prior_actions}
    if not set(completed_ids) <= prior_ids:
        raise ValueError("queue revision completed action is not in the prior queue")

    authorization = revision.get("owner_authorization")
    if not isinstance(authorization, dict) or set(authorization) != OWNER_AUTHORIZATION_KEYS:
        raise ValueError("queue revision owner authorization keys mismatch")
    authorized_at = parse_timestamp(
        authorization.get("authorized_at"), "queue revision owner authorization"
    )
    if authorized_at < created_at:
        raise ValueError("queue revision owner authorization predates the revision")
    if authorized_at > now:
        raise ValueError("queue revision owner authorization time is in the future")
    if authorization.get("owner_role") != "program_operations_owner":
        raise ValueError("queue revision owner role mismatch")
    completion_auditor.require_opaque_text(
        authorization.get("authorization_reference"),
        "queue revision authorization reference",
        identifier=True,
    )
    for field in ("queue_replacement_authorized", "sensitive_payload_reviewed_absent"):
        if authorization.get(field) is not True:
            raise ValueError(f"queue revision owner authorization {field} must be true")
    return revision, revision_hash, records


def require_output_location(output_path_value: Path, protected_files: list[Path]) -> Path:
    output_path = output_path_value.resolve()
    if any(output_path == path.resolve() for path in protected_files):
        raise ValueError("queue revision audit output overlaps a protected input")
    if os.path.lexists(output_path):
        raise ValueError(f"queue revision audit output already exists: {output_path}")
    return output_path


def verify_closing_state(
    records: list[tuple[str, Path, str]],
    queue_path: Path,
    repo_root: Path,
    expected_queue_report: dict[str, Any],
) -> None:
    for label, path, digest in records:
        if not path.is_file() or path.is_symlink() or sha256_file(path) != digest:
            raise ValueError(f"{label} changed before queue revision audit publication")
    current_report = completion_auditor.queue_auditor.audit(queue_path, repo_root)
    for field, expected in expected_queue_report.items():
        if field != "generated_at" and current_report.get(field) != expected:
            raise ValueError("external action queue audit changed before publication")


def build(
    revision_path: Path,
    revision_sha256: str,
    queue_path: Path,
    queue_sha256: str,
    repo_root_value: Path,
    source_pins_path: Path,
    source_pins_sha256: str,
    output_path_value: Path,
) -> dict[str, Any]:
    worker_memory_bytes = require_heavy_worker(
        "production external action queue revision audit"
    )
    repo_root = completion_auditor.require_repo_root(repo_root_value)
    pins, source_pins_hash = read_source_pins(source_pins_path, source_pins_sha256)
    source_hashes = verify_sources(pins)
    queue, queue_report, queue_hash, queue_records = completion_auditor.read_queue(
        queue_path, queue_sha256, repo_root
    )
    revision, revision_hash, revision_records = read_revision(
        revision_path,
        revision_sha256,
        queue_path,
        queue_hash,
        queue,
        repo_root,
        source_hashes,
    )
    protected_files = [
        revision_path,
        queue_path,
        source_pins_path,
        *SOURCE_PATHS.values(),
        *[
            Path(row["completion_audit"]["path"])
            for row in revision["completed_actions"]
        ],
    ]
    output_path = require_output_location(output_path_value, protected_files)
    closing_records = [
        ("source_pins", source_pins_path.resolve(), source_pins_hash),
        *[(f"source_{label}", SOURCE_PATHS[label], source_hashes[label]) for label in sorted(SOURCE_PATHS)],
        *queue_records,
        *revision_records,
    ]
    verify_closing_state(closing_records, queue_path, repo_root, queue_report)

    completed_ids = [row["action_id"] for row in revision["completed_actions"]]
    open_ids = [row["action_id"] for row in revision["open_actions"]]
    output_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = output_path.parent / f".{output_path.name}.queue-revision-audit.lock"
    try:
        lock_path.mkdir()
    except FileExistsError as exc:
        raise ValueError(f"queue revision audit lock already exists: {lock_path}") from exc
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
            "revision_id": revision["revision_id"],
            "prior_open_action_count": len(queue["actions"]),
            "completed_action_count": len(completed_ids),
            "completed_action_ids": completed_ids,
            "revised_open_action_count": len(open_ids),
            "revised_open_action_ids": open_ids,
            "owner_authorization_reference": revision["owner_authorization"][
                "authorization_reference"
            ],
            "inputs": {
                "revision": evidence(revision_path, revision_hash),
                "prior_queue": evidence(queue_path, queue_hash),
                "source_pins": evidence(source_pins_path, source_pins_hash),
            },
            "sources": {
                label: evidence(SOURCE_PATHS[label], source_hashes[label])
                for label in sorted(SOURCE_PATHS)
            },
            "exact_prior_action_partition_verified": True,
            "only_audited_completed_dependencies_removed": True,
            "ready_for_manual_queue_replacement": True,
            "queue_automatically_replaced": False,
            "actions_automatically_closed": False,
            "substantive_external_facts_machine_verified": False,
            "sensitive_payload_included": False,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
            "ready_for_counting": False,
            "production_host_policy": "remote_worker_only_not_orchestration_mac",
            "counting_rule": (
                "A passing report validates an owner-authorized exact queue partition "
                "and removes only audited completed IDs from remaining dependency lists. "
                "It does not replace the queue, automatically close actions, verify "
                "external facts by machine, or count corpus hours."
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
    parser.add_argument("--revision", required=True, type=Path)
    parser.add_argument("--revision-sha256", required=True)
    parser.add_argument("--prior-queue", required=True, type=Path)
    parser.add_argument("--prior-queue-sha256", required=True)
    parser.add_argument("--repo-root", required=True, type=Path)
    parser.add_argument("--source-pins", required=True, type=Path)
    parser.add_argument("--source-pins-sha256", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = build(
        args.revision,
        args.revision_sha256,
        args.prior_queue,
        args.prior_queue_sha256,
        args.repo_root,
        args.source_pins,
        args.source_pins_sha256,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
