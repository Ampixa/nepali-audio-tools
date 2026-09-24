#!/usr/bin/env python3
"""Audit every record in an external-action completion evidence packet."""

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

import audit_external_action_queue_revision as revision_auditor  # noqa: E402
import build_external_action_completion_evidence_packet as packet_builder  # noqa: E402
from host_safety import require_heavy_worker  # noqa: E402


AUDITOR_VERSION = "external_action_completion_evidence_packet_auditor_v1"
PACKET_VERSION = "external_action_completion_evidence_audit_packet_v1"
SOURCE_PINS_VERSION = (
    "external_action_completion_evidence_packet_auditor_source_pins_v1"
)
AUDITOR_SOURCE_PATH = Path(__file__).resolve()
SOURCE_PATHS = {
    **packet_builder.SOURCE_PATHS,
    "external_action_queue_revision_auditor": Path(
        revision_auditor.__file__
    ).resolve(),
    "external_action_completion_evidence_packet_auditor": AUDITOR_SOURCE_PATH,
}
AUDIT_PACKET_ID_PATTERN = re.compile(
    r"^external-action-completion-evidence-audit-packet-"
    r"[a-z0-9][a-z0-9._-]{0,95}$"
)
AUDIT_RECORD_KEYS = {"action_id", "completion_record", "completion_audit"}
MANIFEST_KEYS = {
    "version",
    "auditor_version",
    "packet_id",
    "generated_at",
    "host",
    "worker_memory_bytes",
    "output_root",
    "completion_packet_manifest",
    "queue",
    "completion_auditor_source_pins",
    "source_pins",
    "sources",
    "action_count",
    "action_ids",
    "audits",
    "all_completion_audits_passed",
    "ready_for_owner_queue_revision",
    "queue_revision_authorized",
    "external_actions_automatically_closed",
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
sha256_file = completion_auditor.sha256_file
require_sha256 = completion_auditor.require_sha256
verify_hash = completion_auditor.verify_hash
evidence = completion_auditor.evidence
parse_timestamp = completion_auditor.parse_timestamp


def read_source_pins(path: Path, expected_sha256: str) -> tuple[dict[str, str], str]:
    pins_hash = verify_hash(
        path, expected_sha256, "completion evidence packet auditor source pins"
    )
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or set(value) != {"version", "sources"}:
        raise ValueError("completion evidence packet auditor source pins keys mismatch")
    if value.get("version") != SOURCE_PINS_VERSION:
        raise ValueError("completion evidence packet auditor source pins version mismatch")
    sources = value.get("sources")
    if not isinstance(sources, dict) or set(sources) != set(SOURCE_PATHS):
        raise ValueError("completion evidence packet auditor source keys mismatch")
    result = {}
    for label, record in sources.items():
        if not isinstance(record, dict) or set(record) != {"sha256"}:
            raise ValueError(
                f"completion evidence packet auditor source pin {label} mismatch"
            )
        result[label] = require_sha256(
            record.get("sha256"),
            f"completion evidence packet auditor source pin {label}",
        )
    return result, pins_hash


def verify_sources(pins: dict[str, str]) -> dict[str, str]:
    return {
        label: verify_hash(path, pins[label], f"{label} source")
        for label, path in SOURCE_PATHS.items()
    }


def require_audit_packet_id(completion_packet_id: Any) -> str:
    completion_packet_id = packet_builder.require_packet_id(completion_packet_id)
    prefix = "external-action-completion-evidence-packet-"
    packet_id = (
        "external-action-completion-evidence-audit-packet-"
        + completion_packet_id.removeprefix(prefix)
    )
    if AUDIT_PACKET_ID_PATTERN.fullmatch(packet_id) is None:
        raise ValueError("completion evidence audit packet ID mismatch")
    return packet_id


def read_completion_packet(
    manifest_path: Path,
    expected_sha256: str,
    queue_path: Path,
    queue_hash: str,
    queue: dict[str, Any],
) -> tuple[dict[str, Any], Path, str]:
    manifest_hash = verify_hash(
        manifest_path, expected_sha256, "completion evidence packet manifest"
    )
    if manifest_path.name != "manifest.json":
        raise ValueError("completion evidence packet manifest filename mismatch")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    packet_root = manifest_path.resolve().parent
    if manifest.get("output_root") != str(packet_root):
        raise ValueError("completion evidence packet root identity mismatch")
    packet_builder.verify_packet(packet_root, manifest, queue_path, queue_hash, queue)
    return manifest, packet_root, manifest_hash


def read_completion_auditor_source_pins(
    path: Path,
    expected_sha256: str,
    source_hashes: dict[str, str],
) -> str:
    pins, pins_hash = completion_auditor.read_source_pins(path, expected_sha256)
    expected = {
        label: source_hashes[label] for label in revision_auditor.COMPLETION_SOURCE_LABELS
    }
    if pins != expected:
        raise ValueError("completion auditor source pins do not match packet sources")
    return pins_hash


def require_output_location(
    output_root_value: Path,
    protected_files: list[Path],
    protected_roots: list[Path],
) -> Path:
    output_root = output_root_value.resolve()
    if any(output_root == path.resolve() for path in protected_files):
        raise ValueError("completion evidence audit packet output overlaps a protected input")
    if any(
        output_root == root.resolve() or root.resolve() in output_root.parents
        for root in protected_roots
    ):
        raise ValueError("completion evidence audit packet output overlaps a protected root")
    if os.path.lexists(output_root):
        raise ValueError(
            f"completion evidence audit packet output already exists: {output_root}"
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
                f"{label} changed before completion evidence audit packet publication"
            )
    current_report = completion_auditor.queue_auditor.audit(queue_path, repo_root)
    for field, expected in expected_queue_report.items():
        if field != "generated_at" and current_report.get(field) != expected:
            raise ValueError("external action queue audit changed before packet publication")


def build_completion_audit_report(
    completion_path: Path,
    completion_hash: str,
    record: dict[str, Any],
    action: dict[str, Any],
    queue_path: Path,
    queue_hash: str,
    completion_source_pins_path: Path,
    completion_source_pins_hash: str,
    source_hashes: dict[str, str],
    output_path: Path,
    generated_at: str,
    host: str,
    worker_memory_bytes: int,
) -> dict[str, Any]:
    return {
        "generated_at": generated_at,
        "status": "passed",
        "auditor_version": completion_auditor.AUDITOR_VERSION,
        "host": host,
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
            "source_pins": evidence(
                completion_source_pins_path, completion_source_pins_hash
            ),
        },
        "sources": {
            label: evidence(completion_auditor.SOURCE_PATHS[label], source_hashes[label])
            for label in sorted(revision_auditor.COMPLETION_SOURCE_LABELS)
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


def verify_staged_audit(
    path: Path,
    expected_sha256: str,
    expected_output_path: Path,
    completion_path: Path,
    completion_hash: str,
    queue_path: Path,
    queue_hash: str,
    queue: dict[str, Any],
    completion_source_pins_path: Path,
    completion_source_pins_hash: str,
    source_hashes: dict[str, str],
) -> tuple[dict[str, Any], dict[str, Any], str]:
    audit_hash = verify_hash(path, expected_sha256, "staged completion evidence audit")
    report = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(report, dict) or set(report) != revision_auditor.COMPLETION_REPORT_KEYS:
        raise ValueError("staged completion evidence audit keys mismatch")
    generated_at = parse_timestamp(report.get("generated_at"), "completion audit generated_at")
    if generated_at > datetime.now(timezone.utc):
        raise ValueError("completion audit generation is in the future")
    record, action, verified_completion_hash = completion_auditor.read_completion_record(
        completion_path, completion_hash, queue_path, queue_hash, queue
    )
    if verified_completion_hash != completion_hash:
        raise ValueError("completion audit record hash mismatch")
    expected = build_completion_audit_report(
        completion_path,
        completion_hash,
        record,
        action,
        queue_path,
        queue_hash,
        completion_source_pins_path,
        completion_source_pins_hash,
        source_hashes,
        expected_output_path,
        report["generated_at"],
        report["host"],
        report["worker_memory_bytes"],
    )
    if report != expected:
        raise ValueError("staged completion evidence audit report mismatch")
    return report, action, audit_hash


def verify_packet(
    packet_root: Path,
    manifest: dict[str, Any],
    queue_path: Path,
    queue_hash: str,
    queue: dict[str, Any],
    repo_root: Path,
    *,
    published: bool,
) -> None:
    if not isinstance(manifest, dict) or set(manifest) != MANIFEST_KEYS:
        raise ValueError("completion evidence audit packet manifest keys mismatch")
    if (
        manifest.get("version") != PACKET_VERSION
        or manifest.get("auditor_version") != AUDITOR_VERSION
    ):
        raise ValueError("completion evidence audit packet version mismatch")
    generated_at = parse_timestamp(
        manifest.get("generated_at"), "completion evidence audit packet generation"
    )
    if generated_at > datetime.now(timezone.utc):
        raise ValueError("completion evidence audit packet generation is in the future")
    if not str(manifest.get("host") or "").strip():
        raise ValueError("completion evidence audit packet host is empty")
    if (
        type(manifest.get("worker_memory_bytes")) is not int
        or manifest["worker_memory_bytes"] <= 0
    ):
        raise ValueError("completion evidence audit packet worker memory mismatch")
    output_root = Path(str(manifest.get("output_root") or ""))
    if not output_root.is_absolute() or output_root.resolve() != output_root:
        raise ValueError("completion evidence audit packet output root mismatch")
    completion_auditor.read_evidence_record(
        manifest.get("queue"), queue_path, queue_hash, "audit packet queue"
    )

    completion_packet_record = manifest.get("completion_packet_manifest")
    completion_packet_path, completion_packet_hash = revision_auditor.parse_evidence_record(
        completion_packet_record, "completion packet manifest"
    )
    completion_packet, _, _ = read_completion_packet(
        completion_packet_path,
        completion_packet_hash,
        queue_path,
        queue_hash,
        queue,
    )
    expected_packet_id = require_audit_packet_id(completion_packet["packet_id"])
    if manifest.get("packet_id") != expected_packet_id:
        raise ValueError("completion evidence audit packet ID mismatch")

    source_pins_path, source_pins_hash = revision_auditor.parse_evidence_record(
        manifest.get("source_pins"), "audit packet source pins"
    )
    pins, verified_source_pins_hash = read_source_pins(
        source_pins_path, source_pins_hash
    )
    if verified_source_pins_hash != source_pins_hash:
        raise ValueError("completion evidence audit packet source pins hash mismatch")
    source_hashes = verify_sources(pins)
    source_records = manifest.get("sources")
    if not isinstance(source_records, dict) or set(source_records) != set(SOURCE_PATHS):
        raise ValueError("completion evidence audit packet source inventory mismatch")
    for label, source_path in SOURCE_PATHS.items():
        completion_auditor.read_evidence_record(
            source_records[label],
            source_path,
            source_hashes[label],
            f"audit packet source {label}",
        )

    completion_source_pins_path, completion_source_pins_hash = (
        revision_auditor.parse_evidence_record(
            manifest.get("completion_auditor_source_pins"),
            "completion auditor source pins",
        )
    )
    verified_completion_pins_hash = read_completion_auditor_source_pins(
        completion_source_pins_path,
        completion_source_pins_hash,
        source_hashes,
    )
    if verified_completion_pins_hash != completion_source_pins_hash:
        raise ValueError("completion auditor source pins hash mismatch")

    audits = manifest.get("audits")
    action_ids = completion_packet["action_ids"]
    if (
        not isinstance(audits, list)
        or len(audits) != manifest.get("action_count")
        or len(audits) != len(action_ids)
        or manifest.get("action_ids") != action_ids
    ):
        raise ValueError("completion evidence audit packet action inventory mismatch")
    if any(
        not isinstance(row, dict) or set(row) != AUDIT_RECORD_KEYS for row in audits
    ):
        raise ValueError("completion evidence audit packet audit record keys mismatch")
    if any(
        manifest.get(field) is not expected
        for field, expected in (
            ("all_completion_audits_passed", True),
            ("ready_for_owner_queue_revision", True),
            ("queue_revision_authorized", False),
            ("external_actions_automatically_closed", False),
            ("substantive_external_facts_machine_verified", False),
            ("sensitive_payload_included", False),
            ("ready_for_counting", False),
        )
    ) or any(
        manifest.get(field) != 0 or isinstance(manifest.get(field), bool)
        for field in ("candidate_audio_hours", "counted_hours", "final_accepted_hours")
    ) or manifest.get("production_host_policy") != (
        "remote_worker_only_not_orchestration_mac"
    ) or not str(manifest.get("counting_rule") or "").strip():
        raise ValueError("completion evidence audit packet safety state mismatch")

    completion_records = {
        row["action_id"]: row["completion_record"]
        for row in completion_packet["records"]
    }
    actual_files = {
        path.relative_to(packet_root).as_posix()
        for path in packet_root.rglob("*")
        if path.is_file() and not path.is_symlink()
    }
    expected_files = {"manifest.json"}
    seen_ids: set[str] = set()
    for row in audits:
        action_id = str(row.get("action_id") or "")
        if action_id in seen_ids or action_id not in completion_records:
            raise ValueError("completion evidence audit packet action identity mismatch")
        seen_ids.add(action_id)
        if row.get("completion_record") != completion_records[action_id]:
            raise ValueError("completion evidence audit packet completion binding mismatch")
        completion_path, completion_hash = revision_auditor.parse_evidence_record(
            row["completion_record"], f"completion record {action_id}"
        )
        audit_record = row.get("completion_audit")
        if not isinstance(audit_record, dict) or set(audit_record) != {"path", "sha256"}:
            raise ValueError("completion evidence audit packet audit evidence mismatch")
        relative_path = f"audits/{action_id}.audit.json"
        expected_files.add(relative_path)
        expected_output_path = output_root / relative_path
        if audit_record.get("path") != str(expected_output_path):
            raise ValueError("completion evidence audit packet output path mismatch")
        audit_path = packet_root / relative_path
        report, action, audit_hash = verify_staged_audit(
            audit_path,
            audit_record.get("sha256"),
            expected_output_path,
            completion_path,
            completion_hash,
            queue_path,
            queue_hash,
            queue,
            completion_source_pins_path,
            completion_source_pins_hash,
            source_hashes,
        )
        if (
            report["action_id"] != action_id
            or action["action_id"] != action_id
            or audit_hash != audit_record.get("sha256")
        ):
            raise ValueError("completion evidence audit packet report identity mismatch")
        if published:
            published_report, published_action, published_hash, _ = (
                revision_auditor.read_completion_audit(
                    audit_path,
                    audit_hash,
                    action_id,
                    queue_path,
                    queue_hash,
                    queue,
                    repo_root,
                    source_hashes,
                )
            )
            if (
                published_report != report
                or published_action != action
                or published_hash != audit_hash
            ):
                raise ValueError("published completion audit replay mismatch")
    if [row["action_id"] for row in audits] != action_ids:
        raise ValueError("completion evidence audit packet order mismatch")
    if actual_files != expected_files:
        raise ValueError("completion evidence audit packet file inventory mismatch")


def audit(
    completion_packet_manifest_path: Path,
    completion_packet_manifest_sha256: str,
    queue_path: Path,
    queue_sha256: str,
    repo_root_value: Path,
    completion_source_pins_path: Path,
    completion_source_pins_sha256: str,
    source_pins_path: Path,
    source_pins_sha256: str,
    output_root_value: Path,
) -> dict[str, Any]:
    worker_memory_bytes = require_heavy_worker(
        "production external action completion evidence packet audit"
    )
    repo_root = completion_auditor.require_repo_root(repo_root_value)
    pins, source_pins_hash = read_source_pins(source_pins_path, source_pins_sha256)
    source_hashes = verify_sources(pins)
    completion_source_pins_hash = read_completion_auditor_source_pins(
        completion_source_pins_path,
        completion_source_pins_sha256,
        source_hashes,
    )
    queue, queue_report, queue_hash, queue_records = completion_auditor.read_queue(
        queue_path, queue_sha256, repo_root
    )
    completion_packet, completion_packet_root, completion_packet_hash = (
        read_completion_packet(
            completion_packet_manifest_path,
            completion_packet_manifest_sha256,
            queue_path,
            queue_hash,
            queue,
        )
    )
    output_root = require_output_location(
        output_root_value,
        [
            completion_packet_manifest_path,
            queue_path,
            completion_source_pins_path,
            source_pins_path,
            *SOURCE_PATHS.values(),
        ],
        [completion_packet_root],
    )
    closing_records = [
        (
            "completion_packet_manifest",
            completion_packet_manifest_path.resolve(),
            completion_packet_hash,
        ),
        (
            "completion_auditor_source_pins",
            completion_source_pins_path.resolve(),
            completion_source_pins_hash,
        ),
        ("source_pins", source_pins_path.resolve(), source_pins_hash),
        *[
            (f"source_{label}", SOURCE_PATHS[label], source_hashes[label])
            for label in sorted(SOURCE_PATHS)
        ],
        *queue_records,
    ]
    verify_closing_state(closing_records, queue_path, repo_root, queue_report)

    output_root.parent.mkdir(parents=True, exist_ok=True)
    lock_path = output_root.parent / f".{output_root.name}.completion-audit-packet.lock"
    try:
        lock_path.mkdir()
    except FileExistsError as exc:
        raise ValueError(
            f"completion evidence audit packet lock already exists: {lock_path}"
        ) from exc
    staging_root: Path | None = None
    detached_candidate: Path | None = None
    published = False
    try:
        staging_root = Path(
            tempfile.mkdtemp(prefix=f".{output_root.name}.staging-", dir=output_root.parent)
        )
        audits_root = staging_root / "audits"
        audits_root.mkdir()
        generated_at = datetime.now(timezone.utc).isoformat()
        host = socket.gethostname()
        audit_records = []
        for packet_record in completion_packet["records"]:
            action_id = packet_record["action_id"]
            completion_path, completion_hash = revision_auditor.parse_evidence_record(
                packet_record["completion_record"], f"completion record {action_id}"
            )
            record, action, verified_hash = completion_auditor.read_completion_record(
                completion_path,
                completion_hash,
                queue_path,
                queue_hash,
                queue,
            )
            if verified_hash != completion_hash or action["action_id"] != action_id:
                raise ValueError("completion packet record changed before audit")
            final_audit_path = output_root / "audits" / f"{action_id}.audit.json"
            report = build_completion_audit_report(
                completion_path,
                completion_hash,
                record,
                action,
                queue_path,
                queue_hash,
                completion_source_pins_path,
                completion_source_pins_hash,
                source_hashes,
                final_audit_path,
                generated_at,
                host,
                worker_memory_bytes,
            )
            audit_path = audits_root / f"{action_id}.audit.json"
            audit_path.write_text(
                json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            audit_hash = sha256_file(audit_path)
            verified_report, verified_action, verified_audit_hash = verify_staged_audit(
                audit_path,
                audit_hash,
                final_audit_path,
                completion_path,
                completion_hash,
                queue_path,
                queue_hash,
                queue,
                completion_source_pins_path,
                completion_source_pins_hash,
                source_hashes,
            )
            if (
                verified_report != report
                or verified_action != action
                or verified_audit_hash != audit_hash
            ):
                raise ValueError("staged completion audit validation changed the report")
            audit_records.append(
                {
                    "action_id": action_id,
                    "completion_record": packet_record["completion_record"],
                    "completion_audit": {
                        "path": str(final_audit_path),
                        "sha256": audit_hash,
                    },
                }
            )
        manifest = {
            "version": PACKET_VERSION,
            "auditor_version": AUDITOR_VERSION,
            "packet_id": require_audit_packet_id(completion_packet["packet_id"]),
            "generated_at": generated_at,
            "host": host,
            "worker_memory_bytes": worker_memory_bytes,
            "output_root": str(output_root),
            "completion_packet_manifest": evidence(
                completion_packet_manifest_path, completion_packet_hash
            ),
            "queue": evidence(queue_path, queue_hash),
            "completion_auditor_source_pins": evidence(
                completion_source_pins_path, completion_source_pins_hash
            ),
            "source_pins": evidence(source_pins_path, source_pins_hash),
            "sources": {
                label: evidence(SOURCE_PATHS[label], source_hashes[label])
                for label in sorted(SOURCE_PATHS)
            },
            "action_count": len(audit_records),
            "action_ids": completion_packet["action_ids"],
            "audits": audit_records,
            "all_completion_audits_passed": True,
            "ready_for_owner_queue_revision": True,
            "queue_revision_authorized": False,
            "external_actions_automatically_closed": False,
            "substantive_external_facts_machine_verified": False,
            "sensitive_payload_included": False,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
            "ready_for_counting": False,
            "production_host_policy": "remote_worker_only_not_orchestration_mac",
            "counting_rule": (
                "A passing packet contains standard completion audits ready for an "
                "owner-controlled queue revision. It does not authorize a revision, "
                "close actions, verify restricted external facts, or count corpus hours."
            ),
        }
        (staging_root / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        verify_packet(
            staging_root,
            manifest,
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
            queue_path,
            queue_hash,
            queue,
            repo_root,
            published=False,
        )
        verify_closing_state(closing_records, queue_path, repo_root, queue_report)
        os.rename(detached_candidate, output_root)
        detached_candidate = None
        published = True
        verify_packet(
            output_root,
            manifest,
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
    parser.add_argument("--completion-packet-manifest", required=True, type=Path)
    parser.add_argument("--completion-packet-manifest-sha256", required=True)
    parser.add_argument("--queue", required=True, type=Path)
    parser.add_argument("--queue-sha256", required=True)
    parser.add_argument("--repo-root", required=True, type=Path)
    parser.add_argument("--completion-auditor-source-pins", required=True, type=Path)
    parser.add_argument("--completion-auditor-source-pins-sha256", required=True)
    parser.add_argument("--source-pins", required=True, type=Path)
    parser.add_argument("--source-pins-sha256", required=True)
    parser.add_argument("--output-root", required=True, type=Path)
    args = parser.parse_args()
    result = audit(
        args.completion_packet_manifest,
        args.completion_packet_manifest_sha256,
        args.queue,
        args.queue_sha256,
        args.repo_root,
        args.completion_auditor_source_pins,
        args.completion_auditor_source_pins_sha256,
        args.source_pins,
        args.source_pins_sha256,
        args.output_root,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
