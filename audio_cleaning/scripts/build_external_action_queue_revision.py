#!/usr/bin/env python3
"""Build an owner-authorized external action queue revision for audit."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
sys.path.insert(0, str(SCRIPT_DIR.parent))

import audit_external_action_queue_revision as revision_auditor  # noqa: E402
from host_safety import require_heavy_worker  # noqa: E402


BUILDER_VERSION = "external_action_queue_revision_builder_v1"
AUTHORIZATION_VERSION = (
    "external_action_queue_revision_construction_authorization_v1"
)
SOURCE_PINS_VERSION = "external_action_queue_revision_builder_source_pins_v1"
BUILDER_SOURCE_PATH = Path(__file__).resolve()
SOURCE_PATHS = {
    **revision_auditor.SOURCE_PATHS,
    "external_action_queue_revision_builder": BUILDER_SOURCE_PATH,
}
AUTHORIZATION_KEYS = {
    "version",
    "revision_id",
    "revision_created_at",
    "prior_queue",
    "completed_actions",
    "owner_authorization",
    "automatic_replacement_authorized",
    "counted_hours",
    "final_accepted_hours",
}


sha256_file = revision_auditor.sha256_file
require_sha256 = revision_auditor.require_sha256
verify_hash = revision_auditor.verify_hash
parse_timestamp = revision_auditor.parse_timestamp


def read_source_pins(path: Path, expected_sha256: str) -> tuple[dict[str, str], str]:
    pins_hash = verify_hash(path, expected_sha256, "queue revision builder source pins")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or set(value) != {"version", "sources"}:
        raise ValueError("queue revision builder source pins keys mismatch")
    if value.get("version") != SOURCE_PINS_VERSION:
        raise ValueError("queue revision builder source pins version mismatch")
    sources = value.get("sources")
    if not isinstance(sources, dict) or set(sources) != set(SOURCE_PATHS):
        raise ValueError("queue revision builder source pins source keys mismatch")
    result = {}
    for label, record in sources.items():
        if not isinstance(record, dict) or set(record) != {"sha256"}:
            raise ValueError(f"queue revision builder source pin {label} mismatch")
        result[label] = require_sha256(
            record.get("sha256"), f"queue revision builder source pin {label}"
        )
    return result, pins_hash


def verify_sources(pins: dict[str, str]) -> dict[str, str]:
    return {
        label: verify_hash(path, pins[label], f"{label} source")
        for label, path in SOURCE_PATHS.items()
    }


def read_authorization(
    path: Path,
    expected_sha256: str,
    queue_path: Path,
    queue_hash: str,
) -> tuple[dict[str, Any], str]:
    authorization_hash = verify_hash(
        path, expected_sha256, "queue revision construction authorization"
    )
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or set(value) != AUTHORIZATION_KEYS:
        raise ValueError("queue revision construction authorization keys mismatch")
    if value.get("version") != AUTHORIZATION_VERSION:
        raise ValueError("queue revision construction authorization version mismatch")
    if revision_auditor.completion_auditor.queue_auditor.find_forbidden_keys(value):
        raise ValueError("queue revision construction authorization has a sensitive key")
    if revision_auditor.completion_auditor.find_sensitive_values(value):
        raise ValueError(
            "queue revision construction authorization has a credential-like value"
        )
    revision_id = str(value.get("revision_id") or "")
    if revision_auditor.REVISION_ID_PATTERN.fullmatch(revision_id) is None:
        raise ValueError("queue revision construction authorization ID mismatch")
    created_at = parse_timestamp(
        value.get("revision_created_at"), "authorized queue revision creation"
    )
    now = datetime.now(timezone.utc)
    if created_at > now:
        raise ValueError("authorized queue revision creation time is in the future")
    revision_auditor.completion_auditor.read_evidence_record(
        value.get("prior_queue"), queue_path, queue_hash, "authorized prior queue"
    )
    for field in ("counted_hours", "final_accepted_hours"):
        if value.get(field) != 0 or isinstance(value.get(field), bool):
            raise ValueError(f"queue revision construction {field} must be exactly zero")
    if value.get("automatic_replacement_authorized") is not False:
        raise ValueError("automatic queue replacement must remain disabled")

    completed = value.get("completed_actions")
    if not isinstance(completed, list) or not completed:
        raise ValueError("authorized completed actions must be a nonempty array")
    completed_ids: list[str] = []
    audit_paths: set[Path] = set()
    for index, row in enumerate(completed, 1):
        if not isinstance(row, dict) or set(row) != revision_auditor.COMPLETED_ACTION_KEYS:
            raise ValueError(f"authorized completed action {index} keys mismatch")
        action_id = str(row.get("action_id") or "")
        audit_path, _ = revision_auditor.parse_evidence_record(
            row.get("completion_audit"), f"authorized completed action {action_id} audit"
        )
        if audit_path in audit_paths:
            raise ValueError("authorized completion audit paths must be unique")
        audit_paths.add(audit_path)
        completed_ids.append(action_id)
    if completed_ids != sorted(set(completed_ids)):
        raise ValueError("authorized completed action IDs must be unique and sorted")

    owner = value.get("owner_authorization")
    if not isinstance(owner, dict) or set(owner) != revision_auditor.OWNER_AUTHORIZATION_KEYS:
        raise ValueError("queue revision construction owner authorization keys mismatch")
    authorized_at = parse_timestamp(
        owner.get("authorized_at"), "queue revision construction owner authorization"
    )
    if authorized_at < created_at:
        raise ValueError("queue revision construction authorization predates the revision")
    if authorized_at > now:
        raise ValueError("queue revision construction authorization time is in the future")
    if owner.get("owner_role") != "program_operations_owner":
        raise ValueError("queue revision construction owner role mismatch")
    revision_auditor.completion_auditor.require_opaque_text(
        owner.get("authorization_reference"),
        "queue revision construction authorization reference",
        identifier=True,
    )
    for field in ("queue_replacement_authorized", "sensitive_payload_reviewed_absent"):
        if owner.get(field) is not True:
            raise ValueError(
                f"queue revision construction owner authorization {field} must be true"
            )
    return value, authorization_hash


def require_output_location(
    output_path_value: Path,
    protected_files: list[Path],
) -> Path:
    output_path = output_path_value.resolve()
    if any(output_path == path.resolve() for path in protected_files):
        raise ValueError("queue revision builder output overlaps a protected input")
    if os.path.lexists(output_path):
        raise ValueError(f"queue revision builder output already exists: {output_path}")
    return output_path


def verify_closing_state(
    records: list[tuple[str, Path, str]],
    queue_path: Path,
    repo_root: Path,
    expected_queue_report: dict[str, Any],
) -> None:
    for label, path, digest in records:
        if not path.is_file() or path.is_symlink() or sha256_file(path) != digest:
            raise ValueError(f"{label} changed before queue revision build completion")
    current_report = revision_auditor.completion_auditor.queue_auditor.audit(
        queue_path, repo_root
    )
    for field, expected in expected_queue_report.items():
        if field != "generated_at" and current_report.get(field) != expected:
            raise ValueError("external action queue audit changed before build completion")


def build(
    authorization_path: Path,
    authorization_sha256: str,
    queue_path: Path,
    queue_sha256: str,
    repo_root_value: Path,
    source_pins_path: Path,
    source_pins_sha256: str,
    output_path_value: Path,
) -> dict[str, Any]:
    require_heavy_worker("production external action queue revision construction")
    repo_root = revision_auditor.completion_auditor.require_repo_root(repo_root_value)
    pins, source_pins_hash = read_source_pins(source_pins_path, source_pins_sha256)
    source_hashes = verify_sources(pins)
    queue, queue_report, queue_hash, queue_records = (
        revision_auditor.completion_auditor.read_queue(
            queue_path, queue_sha256, repo_root
        )
    )
    authorization, authorization_hash = read_authorization(
        authorization_path,
        authorization_sha256,
        queue_path,
        queue_hash,
    )
    completed_ids = [row["action_id"] for row in authorization["completed_actions"]]
    completed_id_set = set(completed_ids)
    revision = {
        "version": revision_auditor.REVISION_VERSION,
        "revision_id": authorization["revision_id"],
        "created_at": authorization["revision_created_at"],
        "prior_queue": authorization["prior_queue"],
        "completed_actions": authorization["completed_actions"],
        "open_actions": [
            {
                **action,
                "dependencies": [
                    dependency
                    for dependency in action["dependencies"]
                    if dependency not in completed_id_set
                ],
            }
            for action in queue["actions"]
            if action["action_id"] not in completed_id_set
        ],
        "open_action_count": len(queue["actions"]) - len(completed_ids),
        "owner_authorization": authorization["owner_authorization"],
        "automatic_replacement_authorized": False,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
    }
    protected_files = [
        authorization_path,
        queue_path,
        source_pins_path,
        *SOURCE_PATHS.values(),
        *[
            Path(row["completion_audit"]["path"])
            for row in authorization["completed_actions"]
        ],
    ]
    output_path = require_output_location(output_path_value, protected_files)
    base_records = [
        ("construction_authorization", authorization_path.resolve(), authorization_hash),
        ("source_pins", source_pins_path.resolve(), source_pins_hash),
        *[
            (f"source_{label}", SOURCE_PATHS[label], source_hashes[label])
            for label in sorted(SOURCE_PATHS)
        ],
        *queue_records,
    ]
    verify_closing_state(base_records, queue_path, repo_root, queue_report)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = output_path.parent / f".{output_path.name}.queue-revision-builder.lock"
    try:
        lock_path.mkdir()
    except FileExistsError as exc:
        raise ValueError(f"queue revision builder lock already exists: {lock_path}") from exc
    staging_root: Path | None = None
    detached_candidate: Path | None = None
    try:
        staging_root = Path(
            tempfile.mkdtemp(prefix=f".{output_path.name}.staging-", dir=output_path.parent)
        )
        candidate_path = staging_root / output_path.name
        candidate_path.write_text(
            json.dumps(revision, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        candidate_hash = sha256_file(candidate_path)
        verified, verified_hash, candidate_records = revision_auditor.read_revision(
            candidate_path,
            candidate_hash,
            queue_path,
            queue_hash,
            queue,
            repo_root,
            source_hashes,
        )
        if verified != revision or verified_hash != candidate_hash:
            raise ValueError("independent queue revision validation changed the candidate")
        input_records = [
            record for record in candidate_records if record[0] != "queue_revision"
        ]
        closing_records = [*base_records, *input_records]
        verify_closing_state(closing_records, queue_path, repo_root, queue_report)

        detached_candidate = output_path.parent / (
            f".{output_path.name}.candidate-{staging_root.name}"
        )
        os.rename(candidate_path, detached_candidate)
        shutil.rmtree(staging_root)
        staging_root = None
        verified, verified_hash, _ = revision_auditor.read_revision(
            detached_candidate,
            candidate_hash,
            queue_path,
            queue_hash,
            queue,
            repo_root,
            source_hashes,
        )
        if verified != revision or verified_hash != candidate_hash:
            raise ValueError("detached queue revision candidate changed")
        verify_closing_state(closing_records, queue_path, repo_root, queue_report)
        os.rename(detached_candidate, output_path)
        detached_candidate = None
        if sha256_file(output_path) != candidate_hash:
            raise ValueError("published queue revision changed")
        return revision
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
    parser.add_argument("--authorization", required=True, type=Path)
    parser.add_argument("--authorization-sha256", required=True)
    parser.add_argument("--prior-queue", required=True, type=Path)
    parser.add_argument("--prior-queue-sha256", required=True)
    parser.add_argument("--repo-root", required=True, type=Path)
    parser.add_argument("--source-pins", required=True, type=Path)
    parser.add_argument("--source-pins-sha256", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = build(
        args.authorization,
        args.authorization_sha256,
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
