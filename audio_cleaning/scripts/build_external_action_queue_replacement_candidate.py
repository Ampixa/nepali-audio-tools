#!/usr/bin/env python3
"""Build an audited, non-applying external-action queue replacement packet."""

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


BUILDER_VERSION = "external_action_queue_replacement_candidate_builder_v1"
PACKET_VERSION = "external_action_queue_replacement_candidate_packet_v1"
SOURCE_PINS_VERSION = (
    "external_action_queue_replacement_candidate_builder_source_pins_v1"
)
BUILDER_SOURCE_PATH = Path(__file__).resolve()
SOURCE_PATHS = {
    **revision_auditor.SOURCE_PATHS,
    "external_action_queue_replacement_candidate_builder": BUILDER_SOURCE_PATH,
}
REVISION_AUDIT_SOURCE_LABELS = set(revision_auditor.SOURCE_PATHS)
REVISION_AUDIT_INPUT_KEYS = {"revision", "prior_queue", "source_pins"}
REVISION_AUDIT_REPORT_KEYS = {
    "generated_at",
    "status",
    "auditor_version",
    "host",
    "worker_memory_bytes",
    "output",
    "revision_id",
    "prior_open_action_count",
    "completed_action_count",
    "completed_action_ids",
    "revised_open_action_count",
    "revised_open_action_ids",
    "owner_authorization_reference",
    "inputs",
    "sources",
    "exact_prior_action_partition_verified",
    "only_audited_completed_dependencies_removed",
    "ready_for_manual_queue_replacement",
    "queue_automatically_replaced",
    "actions_automatically_closed",
    "substantive_external_facts_machine_verified",
    "sensitive_payload_included",
    "candidate_audio_hours",
    "counted_hours",
    "final_accepted_hours",
    "ready_for_counting",
    "production_host_policy",
    "counting_rule",
}
PACKET_MANIFEST_KEYS = {
    "version",
    "builder_version",
    "generated_at",
    "output_root",
    "revision_audit",
    "revision",
    "prior_queue",
    "source_pins",
    "sources",
    "replacement_queue",
    "revision_id",
    "owner_authorization_reference",
    "prior_open_action_count",
    "completed_action_count",
    "completed_action_ids",
    "replacement_open_action_count",
    "replacement_open_action_ids",
    "revision_audit_replayed",
    "replacement_queue_independently_audited",
    "ready_for_manual_exact_queue_replacement",
    "queue_automatically_replaced",
    "actions_automatically_closed",
    "substantive_external_facts_machine_verified",
    "sensitive_payload_included",
    "candidate_audio_hours",
    "counted_hours",
    "final_accepted_hours",
    "ready_for_counting",
    "production_host_policy",
    "counting_rule",
}


completion_auditor = revision_auditor.completion_auditor
queue_auditor = completion_auditor.queue_auditor
sha256_file = revision_auditor.sha256_file
require_sha256 = revision_auditor.require_sha256
verify_hash = revision_auditor.verify_hash
evidence = revision_auditor.evidence
parse_timestamp = revision_auditor.parse_timestamp


def read_source_pins(path: Path, expected_sha256: str) -> tuple[dict[str, str], str]:
    pins_hash = verify_hash(
        path, expected_sha256, "queue replacement candidate builder source pins"
    )
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or set(value) != {"version", "sources"}:
        raise ValueError("queue replacement candidate source pins keys mismatch")
    if value.get("version") != SOURCE_PINS_VERSION:
        raise ValueError("queue replacement candidate source pins version mismatch")
    sources = value.get("sources")
    if not isinstance(sources, dict) or set(sources) != set(SOURCE_PATHS):
        raise ValueError("queue replacement candidate source pin inventory mismatch")
    result: dict[str, str] = {}
    for label, record in sources.items():
        if not isinstance(record, dict) or set(record) != {"sha256"}:
            raise ValueError(f"queue replacement candidate source pin {label} mismatch")
        result[label] = require_sha256(
            record.get("sha256"), f"queue replacement candidate source pin {label}"
        )
    return result, pins_hash


def verify_sources(pins: dict[str, str]) -> dict[str, str]:
    return {
        label: verify_hash(path, pins[label], f"{label} source")
        for label, path in SOURCE_PATHS.items()
    }


def read_revision_audit(
    audit_path: Path,
    expected_audit_sha256: str,
    revision_path: Path,
    expected_revision_sha256: str,
    queue_path: Path,
    queue_hash: str,
    queue: dict[str, Any],
    repo_root: Path,
    source_hashes: dict[str, str],
) -> tuple[
    dict[str, Any],
    str,
    dict[str, Any],
    str,
    list[tuple[str, Path, str]],
]:
    audit_hash = verify_hash(audit_path, expected_audit_sha256, "queue revision audit")
    report = json.loads(audit_path.read_text(encoding="utf-8"))
    if not isinstance(report, dict) or set(report) != REVISION_AUDIT_REPORT_KEYS:
        raise ValueError("queue revision audit report keys mismatch")
    generated_at = parse_timestamp(report.get("generated_at"), "queue revision audit")
    if generated_at > datetime.now(timezone.utc):
        raise ValueError("queue revision audit generation is in the future")
    if (
        report.get("status") != "passed"
        or report.get("auditor_version") != revision_auditor.AUDITOR_VERSION
        or report.get("output") != str(audit_path.resolve())
        or not str(report.get("host") or "").strip()
        or type(report.get("worker_memory_bytes")) is not int
        or report["worker_memory_bytes"] <= 0
        or not str(report.get("owner_authorization_reference") or "").strip()
        or not str(report.get("counting_rule") or "").strip()
    ):
        raise ValueError("queue revision audit report identity mismatch")
    if (
        any(
            report.get(field) is not expected
            for field, expected in (
                ("exact_prior_action_partition_verified", True),
                ("only_audited_completed_dependencies_removed", True),
                ("ready_for_manual_queue_replacement", True),
                ("queue_automatically_replaced", False),
                ("actions_automatically_closed", False),
                ("substantive_external_facts_machine_verified", False),
                ("sensitive_payload_included", False),
                ("ready_for_counting", False),
            )
        )
        or any(
            report.get(field) != 0 or isinstance(report.get(field), bool)
            for field in (
                "candidate_audio_hours",
                "counted_hours",
                "final_accepted_hours",
            )
        )
        or report.get("production_host_policy")
        != ("remote_worker_only_not_orchestration_mac")
    ):
        raise ValueError("queue revision audit safety state mismatch")

    inputs = report.get("inputs")
    if not isinstance(inputs, dict) or set(inputs) != REVISION_AUDIT_INPUT_KEYS:
        raise ValueError("queue revision audit input keys mismatch")
    report_revision_path, report_revision_hash = revision_auditor.parse_evidence_record(
        inputs["revision"], "queue revision audit revision"
    )
    expected_revision_hash = require_sha256(
        expected_revision_sha256, "expected queue revision"
    )
    if (
        report_revision_path != revision_path.resolve()
        or report_revision_hash != expected_revision_hash
    ):
        raise ValueError("queue revision audit revision identity mismatch")
    report_queue_path, report_queue_hash = revision_auditor.parse_evidence_record(
        inputs["prior_queue"], "queue revision audit prior queue"
    )
    if report_queue_path != queue_path.resolve() or report_queue_hash != queue_hash:
        raise ValueError("queue revision audit prior queue identity mismatch")
    audit_pins_path, audit_pins_hash = revision_auditor.parse_evidence_record(
        inputs["source_pins"], "queue revision auditor source pins"
    )
    audit_pins, verified_audit_pins_hash = revision_auditor.read_source_pins(
        audit_pins_path, audit_pins_hash
    )
    expected_audit_pins = {
        label: source_hashes[label] for label in REVISION_AUDIT_SOURCE_LABELS
    }
    if verified_audit_pins_hash != audit_pins_hash or audit_pins != expected_audit_pins:
        raise ValueError("queue revision auditor source pins mismatch")

    report_sources = report.get("sources")
    if (
        not isinstance(report_sources, dict)
        or set(report_sources) != REVISION_AUDIT_SOURCE_LABELS
    ):
        raise ValueError("queue revision audit source inventory mismatch")
    records: list[tuple[str, Path, str]] = [
        ("revision_audit", audit_path.resolve(), audit_hash),
        ("revision_auditor_source_pins", audit_pins_path, audit_pins_hash),
    ]
    for label in sorted(REVISION_AUDIT_SOURCE_LABELS):
        source_path, source_hash = revision_auditor.parse_evidence_record(
            report_sources[label], f"queue revision audit source {label}"
        )
        if (
            source_path != revision_auditor.SOURCE_PATHS[label]
            or source_hash != source_hashes[label]
        ):
            raise ValueError(f"queue revision audit source identity mismatch: {label}")
        records.append((f"revision_audit_source_{label}", source_path, source_hash))

    revision, revision_hash, revision_records = revision_auditor.read_revision(
        revision_path,
        expected_revision_hash,
        queue_path,
        queue_hash,
        queue,
        repo_root,
        expected_audit_pins,
    )
    completed_ids = [row["action_id"] for row in revision["completed_actions"]]
    open_ids = [row["action_id"] for row in revision["open_actions"]]
    if (
        revision_hash != expected_revision_hash
        or report.get("revision_id") != revision["revision_id"]
        or report.get("owner_authorization_reference")
        != revision["owner_authorization"]["authorization_reference"]
        or report.get("prior_open_action_count") != len(queue["actions"])
        or report.get("completed_action_count") != len(completed_ids)
        or report.get("completed_action_ids") != completed_ids
        or report.get("revised_open_action_count") != len(open_ids)
        or report.get("revised_open_action_ids") != open_ids
    ):
        raise ValueError("queue revision audit does not match replayed revision")
    return (
        report,
        audit_hash,
        revision,
        revision_hash,
        [*records, *revision_records],
    )


def replacement_queue(
    queue: dict[str, Any], revision: dict[str, Any]
) -> dict[str, Any]:
    return {
        **queue,
        "actions": revision["open_actions"],
        "open_action_count": revision["open_action_count"],
    }


def require_output_location(
    output_root_value: Path, protected_files: list[Path]
) -> Path:
    output_root = output_root_value.resolve()
    if any(output_root == path.resolve() for path in protected_files):
        raise ValueError(
            "queue replacement candidate output overlaps a protected input"
        )
    if os.path.lexists(output_root):
        raise ValueError(
            f"queue replacement candidate output already exists: {output_root}"
        )
    return output_root


def verify_closing_state(
    records: list[tuple[str, Path, str]],
    queue_path: Path,
    repo_root: Path,
    expected_queue_report: dict[str, Any],
) -> None:
    for label, path, digest in records:
        if not path.is_file() or path.is_symlink() or sha256_file(path) != digest:
            raise ValueError(
                f"{label} changed before queue replacement candidate publication"
            )
    current_report = queue_auditor.audit(queue_path, repo_root)
    for field, expected in expected_queue_report.items():
        if field != "generated_at" and current_report.get(field) != expected:
            raise ValueError(
                "external action queue audit changed before candidate publication"
            )


def verify_packet(
    packet_root: Path,
    manifest: dict[str, Any],
    revision_audit_path: Path,
    revision_audit_hash: str,
    revision_path: Path,
    revision_hash: str,
    queue_path: Path,
    queue_hash: str,
    queue: dict[str, Any],
    repo_root: Path,
    *,
    published: bool,
) -> None:
    if not packet_root.is_dir() or packet_root.is_symlink():
        raise ValueError(
            "queue replacement candidate packet is not a regular directory"
        )
    manifest_path = packet_root / "manifest.json"
    if not manifest_path.is_file() or manifest_path.is_symlink():
        raise ValueError("queue replacement candidate manifest is not a regular file")
    persisted = json.loads(manifest_path.read_text(encoding="utf-8"))
    if persisted != manifest:
        raise ValueError("queue replacement candidate manifest content mismatch")
    if not isinstance(manifest, dict) or set(manifest) != PACKET_MANIFEST_KEYS:
        raise ValueError("queue replacement candidate manifest keys mismatch")
    if (
        manifest.get("version") != PACKET_VERSION
        or manifest.get("builder_version") != BUILDER_VERSION
    ):
        raise ValueError("queue replacement candidate packet version mismatch")
    generated_at = parse_timestamp(
        manifest.get("generated_at"), "queue replacement candidate generation"
    )
    if generated_at > datetime.now(timezone.utc):
        raise ValueError("queue replacement candidate generation is in the future")
    output_root = Path(str(manifest.get("output_root") or ""))
    if (
        not output_root.is_absolute()
        or output_root.resolve() != output_root
        or (published and output_root != packet_root.resolve())
    ):
        raise ValueError("queue replacement candidate output root identity mismatch")

    completion_auditor.read_evidence_record(
        manifest.get("revision_audit"),
        revision_audit_path,
        revision_audit_hash,
        "candidate revision audit",
    )
    completion_auditor.read_evidence_record(
        manifest.get("revision"),
        revision_path,
        revision_hash,
        "candidate revision",
    )
    completion_auditor.read_evidence_record(
        manifest.get("prior_queue"), queue_path, queue_hash, "candidate prior queue"
    )
    source_pins_path, source_pins_hash = revision_auditor.parse_evidence_record(
        manifest.get("source_pins"), "candidate builder source pins"
    )
    pins, verified_source_pins_hash = read_source_pins(
        source_pins_path, source_pins_hash
    )
    if verified_source_pins_hash != source_pins_hash:
        raise ValueError("queue replacement candidate source pins hash mismatch")
    source_hashes = verify_sources(pins)
    source_records = manifest.get("sources")
    if not isinstance(source_records, dict) or set(source_records) != set(SOURCE_PATHS):
        raise ValueError("queue replacement candidate source inventory mismatch")
    for label, source_path in SOURCE_PATHS.items():
        completion_auditor.read_evidence_record(
            source_records[label],
            source_path,
            source_hashes[label],
            f"candidate source {label}",
        )

    report, _, revision, _, _ = read_revision_audit(
        revision_audit_path,
        revision_audit_hash,
        revision_path,
        revision_hash,
        queue_path,
        queue_hash,
        queue,
        repo_root,
        source_hashes,
    )
    expected_queue = replacement_queue(queue, revision)
    replacement_record = manifest.get("replacement_queue")
    replacement_path = packet_root / "replacement_queue.json"
    expected_final_path = output_root / "replacement_queue.json"
    if (
        not isinstance(replacement_record, dict)
        or set(replacement_record) != completion_auditor.EVIDENCE_RECORD_KEYS
        or replacement_record.get("path") != str(expected_final_path)
    ):
        raise ValueError("queue replacement candidate queue evidence mismatch")
    replacement_hash = verify_hash(
        replacement_path,
        replacement_record.get("sha256"),
        "candidate replacement queue",
    )
    persisted_queue = json.loads(replacement_path.read_text(encoding="utf-8"))
    if persisted_queue != expected_queue:
        raise ValueError("queue replacement candidate derivation mismatch")
    replacement_audit = queue_auditor.audit(replacement_path, repo_root)
    if (
        replacement_audit.get("status") != "passed"
        or replacement_audit.get("queue_sha256") != replacement_hash
        or replacement_audit.get("open_action_count") != revision["open_action_count"]
        or replacement_audit.get("issue_count") != 0
        or replacement_audit.get("ready_as_fail_closed_action_queue") is not True
        or replacement_audit.get("candidate_audio_hours") != 0
        or replacement_audit.get("final_accepted_hours") != 0
    ):
        raise ValueError("queue replacement candidate independent audit failed")

    completed_ids = [row["action_id"] for row in revision["completed_actions"]]
    open_ids = [row["action_id"] for row in revision["open_actions"]]
    if (
        manifest.get("revision_id") != revision["revision_id"]
        or manifest.get("owner_authorization_reference")
        != report["owner_authorization_reference"]
        or manifest.get("prior_open_action_count") != len(queue["actions"])
        or manifest.get("completed_action_count") != len(completed_ids)
        or manifest.get("completed_action_ids") != completed_ids
        or manifest.get("replacement_open_action_count") != len(open_ids)
        or manifest.get("replacement_open_action_ids") != open_ids
    ):
        raise ValueError("queue replacement candidate inventory mismatch")
    if (
        any(
            manifest.get(field) is not expected
            for field, expected in (
                ("revision_audit_replayed", True),
                ("replacement_queue_independently_audited", True),
                ("ready_for_manual_exact_queue_replacement", True),
                ("queue_automatically_replaced", False),
                ("actions_automatically_closed", False),
                ("substantive_external_facts_machine_verified", False),
                ("sensitive_payload_included", False),
                ("ready_for_counting", False),
            )
        )
        or any(
            manifest.get(field) != 0 or isinstance(manifest.get(field), bool)
            for field in (
                "candidate_audio_hours",
                "counted_hours",
                "final_accepted_hours",
            )
        )
        or manifest.get("production_host_policy")
        != ("remote_worker_only_not_orchestration_mac")
        or not str(manifest.get("counting_rule") or "").strip()
    ):
        raise ValueError("queue replacement candidate safety state mismatch")
    if queue_auditor.find_forbidden_keys(manifest):
        raise ValueError("queue replacement candidate contains a sensitive key")
    if completion_auditor.find_sensitive_values(manifest):
        raise ValueError("queue replacement candidate contains a credential-like value")

    paths = list(packet_root.rglob("*"))
    if any(path.is_symlink() for path in paths):
        raise ValueError("queue replacement candidate contains a symlink")
    actual_files = {
        path.relative_to(packet_root).as_posix() for path in paths if path.is_file()
    }
    if actual_files != {"manifest.json", "replacement_queue.json"}:
        raise ValueError("queue replacement candidate file inventory mismatch")


def build(
    revision_audit_path: Path,
    revision_audit_sha256: str,
    revision_path: Path,
    revision_sha256: str,
    queue_path: Path,
    queue_sha256: str,
    repo_root_value: Path,
    source_pins_path: Path,
    source_pins_sha256: str,
    output_root_value: Path,
) -> dict[str, Any]:
    require_heavy_worker(
        "production external action queue replacement candidate construction"
    )
    repo_root = completion_auditor.require_repo_root(repo_root_value)
    pins, source_pins_hash = read_source_pins(source_pins_path, source_pins_sha256)
    source_hashes = verify_sources(pins)
    queue, queue_report, queue_hash, queue_records = completion_auditor.read_queue(
        queue_path, queue_sha256, repo_root
    )
    report, audit_hash, revision, revision_hash, audit_records = read_revision_audit(
        revision_audit_path,
        revision_audit_sha256,
        revision_path,
        revision_sha256,
        queue_path,
        queue_hash,
        queue,
        repo_root,
        source_hashes,
    )
    protected_files = [
        revision_audit_path,
        revision_path,
        queue_path,
        source_pins_path,
        *SOURCE_PATHS.values(),
        *[path for _, path, _ in audit_records],
    ]
    output_root = require_output_location(output_root_value, protected_files)
    closing_records = [
        ("revision_audit", revision_audit_path.resolve(), audit_hash),
        ("revision", revision_path.resolve(), revision_hash),
        ("source_pins", source_pins_path.resolve(), source_pins_hash),
        *[
            (f"source_{label}", SOURCE_PATHS[label], source_hashes[label])
            for label in sorted(SOURCE_PATHS)
        ],
        *audit_records,
        *queue_records,
    ]
    verify_closing_state(closing_records, queue_path, repo_root, queue_report)

    output_root.parent.mkdir(parents=True, exist_ok=True)
    lock_path = output_root.parent / f".{output_root.name}.replacement-candidate.lock"
    try:
        lock_path.mkdir()
    except FileExistsError as exc:
        raise ValueError(
            f"queue replacement candidate lock already exists: {lock_path}"
        ) from exc
    staging_root: Path | None = None
    detached_candidate: Path | None = None
    published = False
    try:
        staging_root = Path(
            tempfile.mkdtemp(
                prefix=f".{output_root.name}.staging-", dir=output_root.parent
            )
        )
        replacement = replacement_queue(queue, revision)
        replacement_path = staging_root / "replacement_queue.json"
        replacement_path.write_text(
            json.dumps(replacement, ensure_ascii=False, indent=2, sort_keys=True)
            + "\n",
            encoding="utf-8",
        )
        replacement_hash = sha256_file(replacement_path)
        replacement_audit = queue_auditor.audit(replacement_path, repo_root)
        if (
            replacement_audit.get("status") != "passed"
            or replacement_audit.get("issue_count") != 0
            or replacement_audit.get("ready_as_fail_closed_action_queue") is not True
        ):
            raise ValueError("derived replacement queue failed independent audit")
        completed_ids = [row["action_id"] for row in revision["completed_actions"]]
        open_ids = [row["action_id"] for row in revision["open_actions"]]
        manifest = {
            "version": PACKET_VERSION,
            "builder_version": BUILDER_VERSION,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "output_root": str(output_root),
            "revision_audit": evidence(revision_audit_path, audit_hash),
            "revision": evidence(revision_path, revision_hash),
            "prior_queue": evidence(queue_path, queue_hash),
            "source_pins": evidence(source_pins_path, source_pins_hash),
            "sources": {
                label: evidence(SOURCE_PATHS[label], source_hashes[label])
                for label in sorted(SOURCE_PATHS)
            },
            "replacement_queue": {
                "path": str(output_root / "replacement_queue.json"),
                "sha256": replacement_hash,
            },
            "revision_id": revision["revision_id"],
            "owner_authorization_reference": report["owner_authorization_reference"],
            "prior_open_action_count": len(queue["actions"]),
            "completed_action_count": len(completed_ids),
            "completed_action_ids": completed_ids,
            "replacement_open_action_count": len(open_ids),
            "replacement_open_action_ids": open_ids,
            "revision_audit_replayed": True,
            "replacement_queue_independently_audited": True,
            "ready_for_manual_exact_queue_replacement": True,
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
                "This packet derives an independently audited replacement queue from a "
                "passing owner-authorized revision audit. It does not replace the "
                "authoritative queue, automatically close actions, verify restricted "
                "external facts, or count corpus hours."
            ),
        }
        (staging_root / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        verify_packet(
            staging_root,
            manifest,
            revision_audit_path,
            audit_hash,
            revision_path,
            revision_hash,
            queue_path,
            queue_hash,
            queue,
            repo_root,
            published=False,
        )
        verify_closing_state(closing_records, queue_path, repo_root, queue_report)
        detached_candidate = output_root.parent / (
            f".{output_root.name}.candidate-{staging_root.name}"
        )
        os.rename(staging_root, detached_candidate)
        staging_root = None
        verify_packet(
            detached_candidate,
            manifest,
            revision_audit_path,
            audit_hash,
            revision_path,
            revision_hash,
            queue_path,
            queue_hash,
            queue,
            repo_root,
            published=False,
        )
        verify_closing_state(closing_records, queue_path, repo_root, queue_report)
        if os.path.lexists(output_root):
            raise ValueError(
                "queue replacement candidate output appeared during publication"
            )
        os.rename(detached_candidate, output_root)
        detached_candidate = None
        published = True
        verify_packet(
            output_root,
            manifest,
            revision_audit_path,
            audit_hash,
            revision_path,
            revision_hash,
            queue_path,
            queue_hash,
            queue,
            repo_root,
            published=True,
        )
        verify_closing_state(closing_records, queue_path, repo_root, queue_report)
        return manifest
    except BaseException:
        if staging_root is not None:
            shutil.rmtree(staging_root, ignore_errors=True)
        if detached_candidate is not None:
            shutil.rmtree(detached_candidate, ignore_errors=True)
        if published:
            shutil.rmtree(output_root, ignore_errors=True)
        raise
    finally:
        lock_path.rmdir()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision-audit", required=True, type=Path)
    parser.add_argument("--revision-audit-sha256", required=True)
    parser.add_argument("--revision", required=True, type=Path)
    parser.add_argument("--revision-sha256", required=True)
    parser.add_argument("--prior-queue", required=True, type=Path)
    parser.add_argument("--prior-queue-sha256", required=True)
    parser.add_argument("--repo-root", required=True, type=Path)
    parser.add_argument("--source-pins", required=True, type=Path)
    parser.add_argument("--source-pins-sha256", required=True)
    parser.add_argument("--output-root", required=True, type=Path)
    args = parser.parse_args()
    result = build(
        args.revision_audit,
        args.revision_audit_sha256,
        args.revision,
        args.revision_sha256,
        args.prior_queue,
        args.prior_queue_sha256,
        args.repo_root,
        args.source_pins,
        args.source_pins_sha256,
        args.output_root,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
