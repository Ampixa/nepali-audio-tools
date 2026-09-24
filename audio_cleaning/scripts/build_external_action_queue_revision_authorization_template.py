#!/usr/bin/env python3
"""Build a draft-only owner authorization template for a queue revision."""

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

import audit_external_action_completion_evidence_packet as packet_auditor  # noqa: E402
import build_external_action_queue_revision as revision_builder  # noqa: E402
from host_safety import require_heavy_worker  # noqa: E402


BUILDER_VERSION = "external_action_queue_revision_authorization_template_builder_v1"
TEMPLATE_VERSION = "external_action_queue_revision_authorization_template_v1"
SOURCE_PINS_VERSION = (
    "external_action_queue_revision_authorization_template_builder_source_pins_v1"
)
BUILDER_SOURCE_PATH = Path(__file__).resolve()
SOURCE_PATHS = {
    **packet_auditor.SOURCE_PATHS,
    "external_action_queue_revision_builder": Path(revision_builder.__file__).resolve(),
    "external_action_queue_revision_authorization_template_builder": (
        BUILDER_SOURCE_PATH
    ),
}
OWNER_FIELDS_REQUIRED = [
    "revision_id",
    "revision_created_at",
    "owner_authorization.authorized_at",
    "owner_authorization.authorization_reference",
    "owner_authorization.queue_replacement_authorized",
    "owner_authorization.sensitive_payload_reviewed_absent",
]
TEMPLATE_KEYS = {
    "version",
    "builder_version",
    "generated_at",
    "output",
    "audit_packet_manifest",
    "queue",
    "source_pins",
    "sources",
    "completed_action_count",
    "completed_action_ids",
    "owner_fields_required",
    "construction_authorization_skeleton",
    "completion_audits_passed",
    "ready_for_owner_authorization",
    "owner_authorization_supplied",
    "queue_revision_authorized",
    "ready_for_queue_revision_builder",
    "automatic_queue_replacement_authorized",
    "actions_automatically_closed",
    "candidate_audio_hours",
    "counted_hours",
    "final_accepted_hours",
    "production_host_policy",
    "counting_rule",
}


completion_auditor = packet_auditor.completion_auditor
sha256_file = completion_auditor.sha256_file
require_sha256 = completion_auditor.require_sha256
verify_hash = completion_auditor.verify_hash
evidence = completion_auditor.evidence
parse_timestamp = completion_auditor.parse_timestamp


def read_source_pins(path: Path, expected_sha256: str) -> tuple[dict[str, str], str]:
    pins_hash = verify_hash(
        path, expected_sha256, "queue revision authorization template source pins"
    )
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or set(value) != {"version", "sources"}:
        raise ValueError("queue revision authorization template source pins keys mismatch")
    if value.get("version") != SOURCE_PINS_VERSION:
        raise ValueError("queue revision authorization template source pins version mismatch")
    sources = value.get("sources")
    if not isinstance(sources, dict) or set(sources) != set(SOURCE_PATHS):
        raise ValueError("queue revision authorization template source keys mismatch")
    result = {}
    for label, record in sources.items():
        if not isinstance(record, dict) or set(record) != {"sha256"}:
            raise ValueError(
                f"queue revision authorization template source pin {label} mismatch"
            )
        result[label] = require_sha256(
            record.get("sha256"),
            f"queue revision authorization template source pin {label}",
        )
    return result, pins_hash


def verify_sources(pins: dict[str, str]) -> dict[str, str]:
    return {
        label: verify_hash(path, pins[label], f"{label} source")
        for label, path in SOURCE_PATHS.items()
    }


def read_audit_packet(
    manifest_path: Path,
    expected_sha256: str,
    queue_path: Path,
    queue_hash: str,
    queue: dict[str, Any],
    repo_root: Path,
) -> tuple[dict[str, Any], Path, str]:
    manifest_hash = verify_hash(
        manifest_path, expected_sha256, "completion evidence audit packet manifest"
    )
    if manifest_path.name != "manifest.json":
        raise ValueError("completion evidence audit packet manifest filename mismatch")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    packet_root = manifest_path.resolve().parent
    if manifest.get("output_root") != str(packet_root):
        raise ValueError("completion evidence audit packet root identity mismatch")
    packet_auditor.verify_packet(
        packet_root,
        manifest,
        queue_path,
        queue_hash,
        queue,
        repo_root,
        published=True,
    )
    return manifest, packet_root, manifest_hash


def require_output_location(
    output_path_value: Path,
    protected_files: list[Path],
    protected_roots: list[Path],
) -> Path:
    output_path = output_path_value.resolve()
    if any(output_path == path.resolve() for path in protected_files):
        raise ValueError("queue revision authorization template overlaps a protected input")
    if any(
        output_path == root.resolve() or root.resolve() in output_path.parents
        for root in protected_roots
    ):
        raise ValueError("queue revision authorization template overlaps a protected root")
    if os.path.lexists(output_path):
        raise ValueError(
            f"queue revision authorization template already exists: {output_path}"
        )
    return output_path


def verify_closing_state(
    records: list[tuple[str, Path, str]],
    queue_path: Path,
    repo_root: Path,
    expected_queue_report: dict[str, Any],
) -> None:
    for label, path, digest in records:
        if not path.is_file() or path.is_symlink() or sha256_file(path) != digest:
            raise ValueError(
                f"{label} changed before queue revision authorization template publication"
            )
    current_report = completion_auditor.queue_auditor.audit(queue_path, repo_root)
    for field, expected in expected_queue_report.items():
        if field != "generated_at" and current_report.get(field) != expected:
            raise ValueError("external action queue audit changed before template publication")


def sorted_completed_actions(audit_packet: dict[str, Any]) -> list[dict[str, Any]]:
    return sorted(
        [
            {
                "action_id": row["action_id"],
                "completion_audit": row["completion_audit"],
            }
            for row in audit_packet["audits"]
        ],
        key=lambda row: row["action_id"],
    )


def build_skeleton(
    audit_packet: dict[str, Any], queue_path: Path, queue_hash: str
) -> dict[str, Any]:
    return {
        "version": revision_builder.AUTHORIZATION_VERSION,
        "revision_id": None,
        "revision_created_at": None,
        "prior_queue": evidence(queue_path, queue_hash),
        "completed_actions": sorted_completed_actions(audit_packet),
        "owner_authorization": {
            "authorized_at": None,
            "owner_role": "program_operations_owner",
            "authorization_reference": None,
            "queue_replacement_authorized": False,
            "sensitive_payload_reviewed_absent": False,
        },
        "automatic_replacement_authorized": False,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
    }


def verify_template(
    template_path: Path,
    template: dict[str, Any],
    queue_path: Path,
    queue_hash: str,
    queue: dict[str, Any],
    repo_root: Path,
    *,
    published: bool,
) -> None:
    if not template_path.is_file() or template_path.is_symlink():
        raise ValueError("queue revision authorization template is not a regular file")
    persisted = json.loads(template_path.read_text(encoding="utf-8"))
    if persisted != template:
        raise ValueError("queue revision authorization template content mismatch")
    if not isinstance(template, dict) or set(template) != TEMPLATE_KEYS:
        raise ValueError("queue revision authorization template keys mismatch")
    if (
        template.get("version") != TEMPLATE_VERSION
        or template.get("builder_version") != BUILDER_VERSION
    ):
        raise ValueError("queue revision authorization template version mismatch")
    generated_at = parse_timestamp(
        template.get("generated_at"), "queue revision authorization template generation"
    )
    if generated_at > datetime.now(timezone.utc):
        raise ValueError("queue revision authorization template generation is in the future")
    output_value = template.get("output")
    if (
        not isinstance(output_value, str)
        or not output_value
        or str(Path(output_value).resolve()) != output_value
        or (published and output_value != str(template_path.resolve()))
    ):
        raise ValueError("queue revision authorization template output identity mismatch")
    completion_auditor.read_evidence_record(
        template.get("queue"), queue_path, queue_hash, "authorization template queue"
    )

    audit_manifest_path, audit_manifest_hash = packet_auditor.revision_auditor.parse_evidence_record(
        template.get("audit_packet_manifest"), "authorization template audit packet"
    )
    audit_packet, _, _ = read_audit_packet(
        audit_manifest_path,
        audit_manifest_hash,
        queue_path,
        queue_hash,
        queue,
        repo_root,
    )
    source_pins_path, source_pins_hash = packet_auditor.revision_auditor.parse_evidence_record(
        template.get("source_pins"), "authorization template source pins"
    )
    pins, verified_pins_hash = read_source_pins(source_pins_path, source_pins_hash)
    if verified_pins_hash != source_pins_hash:
        raise ValueError("queue revision authorization template source pins hash mismatch")
    source_hashes = verify_sources(pins)
    source_records = template.get("sources")
    if not isinstance(source_records, dict) or set(source_records) != set(SOURCE_PATHS):
        raise ValueError("queue revision authorization template source inventory mismatch")
    for label, source_path in SOURCE_PATHS.items():
        completion_auditor.read_evidence_record(
            source_records[label],
            source_path,
            source_hashes[label],
            f"authorization template source {label}",
        )

    expected_actions = sorted_completed_actions(audit_packet)
    expected_ids = [row["action_id"] for row in expected_actions]
    if (
        template.get("completed_action_count") != len(expected_actions)
        or template.get("completed_action_ids") != expected_ids
        or template.get("owner_fields_required") != OWNER_FIELDS_REQUIRED
        or template.get("construction_authorization_skeleton")
        != build_skeleton(audit_packet, queue_path, queue_hash)
    ):
        raise ValueError("queue revision authorization template derivation mismatch")
    if completion_auditor.queue_auditor.find_forbidden_keys(template):
        raise ValueError("queue revision authorization template contains a sensitive key")
    if completion_auditor.find_sensitive_values(template):
        raise ValueError("queue revision authorization template contains a credential-like value")
    if any(
        template.get(field) is not expected
        for field, expected in (
            ("completion_audits_passed", True),
            ("ready_for_owner_authorization", True),
            ("owner_authorization_supplied", False),
            ("queue_revision_authorized", False),
            ("ready_for_queue_revision_builder", False),
            ("automatic_queue_replacement_authorized", False),
            ("actions_automatically_closed", False),
        )
    ) or any(
        template.get(field) != 0 or isinstance(template.get(field), bool)
        for field in ("candidate_audio_hours", "counted_hours", "final_accepted_hours")
    ) or template.get("production_host_policy") != (
        "remote_worker_only_not_orchestration_mac"
    ) or not str(template.get("counting_rule") or "").strip():
        raise ValueError("queue revision authorization template safety state mismatch")


def build(
    audit_packet_manifest_path: Path,
    audit_packet_manifest_sha256: str,
    queue_path: Path,
    queue_sha256: str,
    repo_root_value: Path,
    source_pins_path: Path,
    source_pins_sha256: str,
    output_path_value: Path,
) -> dict[str, Any]:
    require_heavy_worker(
        "production external action queue revision authorization template construction"
    )
    repo_root = completion_auditor.require_repo_root(repo_root_value)
    pins, source_pins_hash = read_source_pins(source_pins_path, source_pins_sha256)
    source_hashes = verify_sources(pins)
    queue, queue_report, queue_hash, queue_records = completion_auditor.read_queue(
        queue_path, queue_sha256, repo_root
    )
    audit_packet, audit_packet_root, audit_packet_hash = read_audit_packet(
        audit_packet_manifest_path,
        audit_packet_manifest_sha256,
        queue_path,
        queue_hash,
        queue,
        repo_root,
    )
    output_path = require_output_location(
        output_path_value,
        [
            audit_packet_manifest_path,
            queue_path,
            source_pins_path,
            *SOURCE_PATHS.values(),
        ],
        [audit_packet_root],
    )
    template = {
        "version": TEMPLATE_VERSION,
        "builder_version": BUILDER_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "output": str(output_path),
        "audit_packet_manifest": evidence(
            audit_packet_manifest_path, audit_packet_hash
        ),
        "queue": evidence(queue_path, queue_hash),
        "source_pins": evidence(source_pins_path, source_pins_hash),
        "sources": {
            label: evidence(SOURCE_PATHS[label], source_hashes[label])
            for label in sorted(SOURCE_PATHS)
        },
        "completed_action_count": len(audit_packet["audits"]),
        "completed_action_ids": sorted(audit_packet["action_ids"]),
        "owner_fields_required": OWNER_FIELDS_REQUIRED,
        "construction_authorization_skeleton": build_skeleton(
            audit_packet, queue_path, queue_hash
        ),
        "completion_audits_passed": True,
        "ready_for_owner_authorization": True,
        "owner_authorization_supplied": False,
        "queue_revision_authorized": False,
        "ready_for_queue_revision_builder": False,
        "automatic_queue_replacement_authorized": False,
        "actions_automatically_closed": False,
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "production_host_policy": "remote_worker_only_not_orchestration_mac",
        "counting_rule": (
            "This draft derives a sorted queue-revision authorization skeleton from "
            "passing completion audits. It supplies no owner authorization, closes no "
            "action, replaces no queue, and counts no corpus hours."
        ),
    }
    closing_records = [
        (
            "audit_packet_manifest",
            audit_packet_manifest_path.resolve(),
            audit_packet_hash,
        ),
        ("source_pins", source_pins_path.resolve(), source_pins_hash),
        *[
            (f"source_{label}", SOURCE_PATHS[label], source_hashes[label])
            for label in sorted(SOURCE_PATHS)
        ],
        *queue_records,
    ]
    verify_closing_state(closing_records, queue_path, repo_root, queue_report)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = output_path.parent / f".{output_path.name}.revision-authorization-template.lock"
    try:
        lock_path.mkdir()
    except FileExistsError as exc:
        raise ValueError(
            f"queue revision authorization template lock already exists: {lock_path}"
        ) from exc
    staging_root: Path | None = None
    detached_candidate: Path | None = None
    published = False
    try:
        staging_root = Path(
            tempfile.mkdtemp(prefix=f".{output_path.name}.staging-", dir=output_path.parent)
        )
        candidate_path = staging_root / output_path.name
        candidate_path.write_text(
            json.dumps(template, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        candidate_hash = sha256_file(candidate_path)
        verify_template(
            candidate_path,
            template,
            queue_path,
            queue_hash,
            queue,
            repo_root,
            published=False,
        )
        verify_closing_state(closing_records, queue_path, repo_root, queue_report)
        detached_candidate = output_path.parent / (
            f".{output_path.name}.candidate-{staging_root.name}"
        )
        os.rename(candidate_path, detached_candidate)
        shutil.rmtree(staging_root)
        staging_root = None
        verify_template(
            detached_candidate,
            template,
            queue_path,
            queue_hash,
            queue,
            repo_root,
            published=False,
        )
        verify_closing_state(closing_records, queue_path, repo_root, queue_report)
        os.rename(detached_candidate, output_path)
        detached_candidate = None
        published = True
        verify_template(
            output_path,
            template,
            queue_path,
            queue_hash,
            queue,
            repo_root,
            published=True,
        )
        verify_closing_state(closing_records, queue_path, repo_root, queue_report)
        if sha256_file(output_path) != candidate_hash:
            raise ValueError("published queue revision authorization template changed")
        return template
    except BaseException:
        if staging_root is not None:
            shutil.rmtree(staging_root, ignore_errors=True)
        if detached_candidate is not None:
            detached_candidate.unlink(missing_ok=True)
        if published:
            output_path.unlink(missing_ok=True)
        raise
    finally:
        lock_path.rmdir()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit-packet-manifest", required=True, type=Path)
    parser.add_argument("--audit-packet-manifest-sha256", required=True)
    parser.add_argument("--queue", required=True, type=Path)
    parser.add_argument("--queue-sha256", required=True)
    parser.add_argument("--repo-root", required=True, type=Path)
    parser.add_argument("--source-pins", required=True, type=Path)
    parser.add_argument("--source-pins-sha256", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = build(
        args.audit_packet_manifest,
        args.audit_packet_manifest_sha256,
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
