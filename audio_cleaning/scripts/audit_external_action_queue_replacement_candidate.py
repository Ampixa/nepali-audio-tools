#!/usr/bin/env python3
"""Audit a non-applying external-action queue replacement candidate packet."""

from __future__ import annotations

import argparse
import json
import os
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

import build_external_action_queue_replacement_candidate as candidate_builder  # noqa: E402
from host_safety import require_heavy_worker  # noqa: E402


AUDITOR_VERSION = "external_action_queue_replacement_candidate_auditor_v1"
SOURCE_PINS_VERSION = (
    "external_action_queue_replacement_candidate_auditor_source_pins_v1"
)
AUDITOR_SOURCE_PATH = Path(__file__).resolve()
SOURCE_PATHS = {
    **candidate_builder.SOURCE_PATHS,
    "external_action_queue_replacement_candidate_auditor": AUDITOR_SOURCE_PATH,
}
CANDIDATE_SOURCE_LABELS = set(candidate_builder.SOURCE_PATHS)
REPORT_INPUT_KEYS = {"candidate_manifest", "prior_queue", "source_pins"}
REPORT_KEYS = {
    "generated_at",
    "status",
    "auditor_version",
    "host",
    "worker_memory_bytes",
    "output",
    "revision_id",
    "owner_authorization_reference",
    "prior_open_action_count",
    "completed_action_count",
    "completed_action_ids",
    "replacement_open_action_count",
    "replacement_open_action_ids",
    "replacement_queue",
    "inputs",
    "sources",
    "candidate_packet_replayed",
    "revision_audit_replayed",
    "replacement_queue_independently_audited",
    "ready_for_controlled_manual_queue_replacement",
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


completion_auditor = candidate_builder.completion_auditor
revision_auditor = candidate_builder.revision_auditor
queue_auditor = candidate_builder.queue_auditor
sha256_file = candidate_builder.sha256_file
require_sha256 = candidate_builder.require_sha256
verify_hash = candidate_builder.verify_hash
evidence = candidate_builder.evidence
parse_timestamp = candidate_builder.parse_timestamp


def read_source_pins(path: Path, expected_sha256: str) -> tuple[dict[str, str], str]:
    pins_hash = verify_hash(
        path, expected_sha256, "queue replacement candidate auditor source pins"
    )
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or set(value) != {"version", "sources"}:
        raise ValueError(
            "queue replacement candidate auditor source pins keys mismatch"
        )
    if value.get("version") != SOURCE_PINS_VERSION:
        raise ValueError(
            "queue replacement candidate auditor source pins version mismatch"
        )
    sources = value.get("sources")
    if not isinstance(sources, dict) or set(sources) != set(SOURCE_PATHS):
        raise ValueError(
            "queue replacement candidate auditor source inventory mismatch"
        )
    result: dict[str, str] = {}
    for label, record in sources.items():
        if not isinstance(record, dict) or set(record) != {"sha256"}:
            raise ValueError(
                f"queue replacement candidate auditor source pin {label} mismatch"
            )
        result[label] = require_sha256(
            record.get("sha256"),
            f"queue replacement candidate auditor source pin {label}",
        )
    return result, pins_hash


def verify_sources(pins: dict[str, str]) -> dict[str, str]:
    return {
        label: verify_hash(path, pins[label], f"{label} source")
        for label, path in SOURCE_PATHS.items()
    }


def read_candidate_packet(
    manifest_path: Path,
    expected_manifest_sha256: str,
    queue_path: Path,
    queue_hash: str,
    queue: dict[str, Any],
    repo_root: Path,
    source_hashes: dict[str, str],
) -> tuple[
    dict[str, Any],
    Path,
    str,
    Path,
    str,
    list[tuple[str, Path, str]],
]:
    manifest_hash = verify_hash(
        manifest_path,
        expected_manifest_sha256,
        "queue replacement candidate manifest",
    )
    if manifest_path.name != "manifest.json":
        raise ValueError("queue replacement candidate manifest filename mismatch")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    packet_root = manifest_path.resolve().parent
    if manifest.get("output_root") != str(packet_root):
        raise ValueError("queue replacement candidate packet root identity mismatch")

    candidate_pins_path, candidate_pins_hash = revision_auditor.parse_evidence_record(
        manifest.get("source_pins"), "queue replacement candidate builder source pins"
    )
    candidate_pins, verified_candidate_pins_hash = candidate_builder.read_source_pins(
        candidate_pins_path, candidate_pins_hash
    )
    expected_candidate_pins = {
        label: source_hashes[label] for label in CANDIDATE_SOURCE_LABELS
    }
    if (
        verified_candidate_pins_hash != candidate_pins_hash
        or candidate_pins != expected_candidate_pins
    ):
        raise ValueError("queue replacement candidate builder source pins mismatch")

    revision_audit_path, revision_audit_hash = revision_auditor.parse_evidence_record(
        manifest.get("revision_audit"), "candidate revision audit"
    )
    revision_path, revision_hash = revision_auditor.parse_evidence_record(
        manifest.get("revision"), "candidate revision"
    )
    report, _, revision, _, audit_records = candidate_builder.read_revision_audit(
        revision_audit_path,
        revision_audit_hash,
        revision_path,
        revision_hash,
        queue_path,
        queue_hash,
        queue,
        repo_root,
        expected_candidate_pins,
    )
    candidate_builder.verify_packet(
        packet_root,
        manifest,
        revision_audit_path,
        revision_audit_hash,
        revision_path,
        revision_hash,
        queue_path,
        queue_hash,
        queue,
        repo_root,
        published=True,
    )
    replacement_path, replacement_hash = revision_auditor.parse_evidence_record(
        manifest.get("replacement_queue"), "candidate replacement queue"
    )
    if replacement_path != packet_root / "replacement_queue.json":
        raise ValueError("queue replacement candidate replacement path mismatch")
    replacement = json.loads(replacement_path.read_text(encoding="utf-8"))
    if replacement != candidate_builder.replacement_queue(queue, revision):
        raise ValueError("queue replacement candidate queue derivation mismatch")
    replacement_audit = queue_auditor.audit(replacement_path, repo_root)
    if (
        replacement_audit.get("status") != "passed"
        or replacement_audit.get("queue_sha256") != replacement_hash
        or replacement_audit.get("issue_count") != 0
        or replacement_audit.get("ready_as_fail_closed_action_queue") is not True
    ):
        raise ValueError("queue replacement candidate final queue audit failed")
    if report.get("revision_id") != manifest.get("revision_id") or report.get(
        "owner_authorization_reference"
    ) != manifest.get("owner_authorization_reference"):
        raise ValueError("queue replacement candidate revision audit identity mismatch")
    records = [
        ("candidate_manifest", manifest_path.resolve(), manifest_hash),
        ("candidate_replacement_queue", replacement_path, replacement_hash),
        ("candidate_source_pins", candidate_pins_path, candidate_pins_hash),
        *audit_records,
    ]
    return (
        manifest,
        packet_root,
        manifest_hash,
        replacement_path,
        replacement_hash,
        records,
    )


def require_output_location(
    output_path_value: Path,
    protected_files: list[Path],
    protected_roots: list[Path],
) -> Path:
    output_path = output_path_value.resolve()
    if any(output_path == path.resolve() for path in protected_files):
        raise ValueError("queue replacement candidate audit overlaps a protected input")
    if any(
        output_path == root.resolve() or root.resolve() in output_path.parents
        for root in protected_roots
    ):
        raise ValueError("queue replacement candidate audit overlaps a protected root")
    if os.path.lexists(output_path):
        raise ValueError(
            f"queue replacement candidate audit output already exists: {output_path}"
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
                f"{label} changed before queue replacement candidate audit publication"
            )
    current_report = queue_auditor.audit(queue_path, repo_root)
    for field, expected in expected_queue_report.items():
        if field != "generated_at" and current_report.get(field) != expected:
            raise ValueError(
                "external action queue audit changed before candidate audit publication"
            )


def expected_report(
    report: dict[str, Any],
    output_path: Path,
    candidate_manifest_path: Path,
    candidate_manifest_hash: str,
    candidate: dict[str, Any],
    replacement_path: Path,
    replacement_hash: str,
    queue_path: Path,
    queue_hash: str,
    source_pins_path: Path,
    source_pins_hash: str,
    source_hashes: dict[str, str],
) -> dict[str, Any]:
    return {
        "generated_at": report["generated_at"],
        "status": "passed",
        "auditor_version": AUDITOR_VERSION,
        "host": report["host"],
        "worker_memory_bytes": report["worker_memory_bytes"],
        "output": str(output_path),
        "revision_id": candidate["revision_id"],
        "owner_authorization_reference": candidate["owner_authorization_reference"],
        "prior_open_action_count": candidate["prior_open_action_count"],
        "completed_action_count": candidate["completed_action_count"],
        "completed_action_ids": candidate["completed_action_ids"],
        "replacement_open_action_count": candidate["replacement_open_action_count"],
        "replacement_open_action_ids": candidate["replacement_open_action_ids"],
        "replacement_queue": evidence(replacement_path, replacement_hash),
        "inputs": {
            "candidate_manifest": evidence(
                candidate_manifest_path, candidate_manifest_hash
            ),
            "prior_queue": evidence(queue_path, queue_hash),
            "source_pins": evidence(source_pins_path, source_pins_hash),
        },
        "sources": {
            label: evidence(SOURCE_PATHS[label], source_hashes[label])
            for label in sorted(SOURCE_PATHS)
        },
        "candidate_packet_replayed": True,
        "revision_audit_replayed": True,
        "replacement_queue_independently_audited": True,
        "ready_for_controlled_manual_queue_replacement": True,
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
            "A passing report replays an owner-authorized replacement candidate "
            "packet and independently audits its exact replacement queue. It does "
            "not replace the authoritative queue, automatically close actions, "
            "verify restricted external facts, or count corpus hours."
        ),
    }


def verify_report(
    report_path: Path,
    report: dict[str, Any],
    candidate_manifest_path: Path,
    candidate_manifest_hash: str,
    queue_path: Path,
    queue_hash: str,
    queue: dict[str, Any],
    repo_root: Path,
    *,
    published: bool,
) -> None:
    if not report_path.is_file() or report_path.is_symlink():
        raise ValueError("queue replacement candidate audit is not a regular file")
    persisted = json.loads(report_path.read_text(encoding="utf-8"))
    if persisted != report:
        raise ValueError("queue replacement candidate audit content mismatch")
    if not isinstance(report, dict) or set(report) != REPORT_KEYS:
        raise ValueError("queue replacement candidate audit keys mismatch")
    generated_at = parse_timestamp(
        report.get("generated_at"), "queue replacement candidate audit generation"
    )
    if generated_at > datetime.now(timezone.utc):
        raise ValueError(
            "queue replacement candidate audit generation is in the future"
        )
    output_value = report.get("output")
    if (
        not isinstance(output_value, str)
        or not output_value
        or str(Path(output_value).resolve()) != output_value
        or (published and output_value != str(report_path.resolve()))
    ):
        raise ValueError("queue replacement candidate audit output identity mismatch")
    if (
        report.get("status") != "passed"
        or report.get("auditor_version") != AUDITOR_VERSION
        or not str(report.get("host") or "").strip()
        or type(report.get("worker_memory_bytes")) is not int
        or report["worker_memory_bytes"] <= 0
    ):
        raise ValueError("queue replacement candidate audit identity mismatch")

    inputs = report.get("inputs")
    if not isinstance(inputs, dict) or set(inputs) != REPORT_INPUT_KEYS:
        raise ValueError("queue replacement candidate audit input keys mismatch")
    completion_auditor.read_evidence_record(
        inputs["candidate_manifest"],
        candidate_manifest_path,
        candidate_manifest_hash,
        "candidate audit packet manifest",
    )
    completion_auditor.read_evidence_record(
        inputs["prior_queue"], queue_path, queue_hash, "candidate audit prior queue"
    )
    source_pins_path, source_pins_hash = revision_auditor.parse_evidence_record(
        inputs["source_pins"], "candidate auditor source pins"
    )
    pins, verified_source_pins_hash = read_source_pins(
        source_pins_path, source_pins_hash
    )
    if verified_source_pins_hash != source_pins_hash:
        raise ValueError(
            "queue replacement candidate auditor source pins hash mismatch"
        )
    source_hashes = verify_sources(pins)
    source_records = report.get("sources")
    if not isinstance(source_records, dict) or set(source_records) != set(SOURCE_PATHS):
        raise ValueError("queue replacement candidate audit source inventory mismatch")
    for label, source_path in SOURCE_PATHS.items():
        completion_auditor.read_evidence_record(
            source_records[label],
            source_path,
            source_hashes[label],
            f"candidate audit source {label}",
        )

    (
        candidate,
        _,
        _,
        replacement_path,
        replacement_hash,
        _,
    ) = read_candidate_packet(
        candidate_manifest_path,
        candidate_manifest_hash,
        queue_path,
        queue_hash,
        queue,
        repo_root,
        source_hashes,
    )
    expected = expected_report(
        report,
        Path(output_value),
        candidate_manifest_path,
        candidate_manifest_hash,
        candidate,
        replacement_path,
        replacement_hash,
        queue_path,
        queue_hash,
        source_pins_path,
        source_pins_hash,
        source_hashes,
    )
    if report != expected:
        raise ValueError("queue replacement candidate audit derivation mismatch")
    if queue_auditor.find_forbidden_keys(report):
        raise ValueError("queue replacement candidate audit contains a sensitive key")
    if completion_auditor.find_sensitive_values(report):
        raise ValueError(
            "queue replacement candidate audit contains a credential-like value"
        )


def audit(
    candidate_manifest_path: Path,
    candidate_manifest_sha256: str,
    queue_path: Path,
    queue_sha256: str,
    repo_root_value: Path,
    source_pins_path: Path,
    source_pins_sha256: str,
    output_path_value: Path,
) -> dict[str, Any]:
    worker_memory_bytes = require_heavy_worker(
        "production external action queue replacement candidate audit"
    )
    repo_root = completion_auditor.require_repo_root(repo_root_value)
    pins, source_pins_hash = read_source_pins(source_pins_path, source_pins_sha256)
    source_hashes = verify_sources(pins)
    queue, queue_report, queue_hash, queue_records = completion_auditor.read_queue(
        queue_path, queue_sha256, repo_root
    )
    (
        candidate,
        candidate_root,
        candidate_hash,
        replacement_path,
        replacement_hash,
        candidate_records,
    ) = read_candidate_packet(
        candidate_manifest_path,
        candidate_manifest_sha256,
        queue_path,
        queue_hash,
        queue,
        repo_root,
        source_hashes,
    )
    output_path = require_output_location(
        output_path_value,
        [
            candidate_manifest_path,
            replacement_path,
            queue_path,
            source_pins_path,
            *SOURCE_PATHS.values(),
            *[path for _, path, _ in candidate_records],
        ],
        [candidate_root],
    )
    closing_records = [
        ("candidate_manifest", candidate_manifest_path.resolve(), candidate_hash),
        ("candidate_replacement_queue", replacement_path, replacement_hash),
        ("source_pins", source_pins_path.resolve(), source_pins_hash),
        *[
            (f"source_{label}", SOURCE_PATHS[label], source_hashes[label])
            for label in sorted(SOURCE_PATHS)
        ],
        *candidate_records,
        *queue_records,
    ]
    verify_closing_state(closing_records, queue_path, repo_root, queue_report)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = (
        output_path.parent / f".{output_path.name}.replacement-candidate-audit.lock"
    )
    try:
        lock_path.mkdir()
    except FileExistsError as exc:
        raise ValueError(
            f"queue replacement candidate audit lock already exists: {lock_path}"
        ) from exc
    staging_root: Path | None = None
    detached_candidate: Path | None = None
    published = False
    try:
        staging_root = Path(
            tempfile.mkdtemp(
                prefix=f".{output_path.name}.staging-", dir=output_path.parent
            )
        )
        candidate_path = staging_root / output_path.name
        report = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "host": socket.gethostname(),
            "worker_memory_bytes": worker_memory_bytes,
        }
        report = expected_report(
            report,
            output_path,
            candidate_manifest_path,
            candidate_hash,
            candidate,
            replacement_path,
            replacement_hash,
            queue_path,
            queue_hash,
            source_pins_path,
            source_pins_hash,
            source_hashes,
        )
        candidate_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        report_hash = sha256_file(candidate_path)
        verify_report(
            candidate_path,
            report,
            candidate_manifest_path,
            candidate_hash,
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
        verify_report(
            detached_candidate,
            report,
            candidate_manifest_path,
            candidate_hash,
            queue_path,
            queue_hash,
            queue,
            repo_root,
            published=False,
        )
        verify_closing_state(closing_records, queue_path, repo_root, queue_report)
        if os.path.lexists(output_path):
            raise ValueError(
                "queue replacement candidate audit output appeared during publication"
            )
        os.rename(detached_candidate, output_path)
        detached_candidate = None
        published = True
        verify_report(
            output_path,
            report,
            candidate_manifest_path,
            candidate_hash,
            queue_path,
            queue_hash,
            queue,
            repo_root,
            published=True,
        )
        verify_closing_state(closing_records, queue_path, repo_root, queue_report)
        if sha256_file(output_path) != report_hash:
            raise ValueError("published queue replacement candidate audit changed")
        return report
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
    parser.add_argument("--candidate-manifest", required=True, type=Path)
    parser.add_argument("--candidate-manifest-sha256", required=True)
    parser.add_argument("--prior-queue", required=True, type=Path)
    parser.add_argument("--prior-queue-sha256", required=True)
    parser.add_argument("--repo-root", required=True, type=Path)
    parser.add_argument("--source-pins", required=True, type=Path)
    parser.add_argument("--source-pins-sha256", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = audit(
        args.candidate_manifest,
        args.candidate_manifest_sha256,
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
