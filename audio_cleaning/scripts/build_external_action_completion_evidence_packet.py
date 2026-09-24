#!/usr/bin/env python3
"""Build an atomic packet of external-action completion evidence records."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
sys.path.insert(0, str(SCRIPT_DIR.parent))

import build_external_action_completion_evidence as completion_builder  # noqa: E402
from host_safety import require_heavy_worker  # noqa: E402


BUILDER_VERSION = "external_action_completion_evidence_packet_builder_v1"
INPUT_VERSION = "external_action_completion_evidence_packet_construction_input_v1"
PACKET_VERSION = "external_action_completion_evidence_packet_v1"
SOURCE_PINS_VERSION = (
    "external_action_completion_evidence_packet_builder_source_pins_v1"
)
BUILDER_SOURCE_PATH = Path(__file__).resolve()
SOURCE_PATHS = {
    **completion_builder.SOURCE_PATHS,
    "external_action_completion_evidence_packet_builder": BUILDER_SOURCE_PATH,
}
PACKET_ID_PATTERN = re.compile(
    r"^external-action-completion-evidence-packet-[a-z0-9][a-z0-9._-]{0,95}$"
)
INPUT_MANIFEST_KEYS = {
    "version",
    "packet_id",
    "queue",
    "construction_inputs",
    "counted_hours",
    "final_accepted_hours",
}
INPUT_RECORD_KEYS = {"action_id", "path", "sha256"}
PACKET_RECORD_KEYS = {"action_id", "construction_input", "completion_record"}
PACKET_MANIFEST_KEYS = {
    "version",
    "builder_version",
    "packet_id",
    "generated_at",
    "output_root",
    "input_manifest",
    "queue",
    "source_pins",
    "sources",
    "construction_input_count",
    "action_ids",
    "completion_record_count",
    "records",
    "completion_records_independently_validated",
    "ready_for_independent_audit",
    "ready_for_owner_queue_revision",
    "external_actions_automatically_closed",
    "substantive_external_facts_machine_verified",
    "sensitive_payload_included",
    "candidate_audio_hours",
    "counted_hours",
    "final_accepted_hours",
    "production_host_policy",
}


sha256_file = completion_builder.sha256_file
require_sha256 = completion_builder.require_sha256
verify_hash = completion_builder.verify_hash
evidence = completion_builder.completion_auditor.evidence


def read_source_pins(path: Path, expected_sha256: str) -> tuple[dict[str, str], str]:
    pins_hash = verify_hash(
        path, expected_sha256, "completion evidence packet builder source pins"
    )
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or set(value) != {"version", "sources"}:
        raise ValueError("completion evidence packet builder source pins keys mismatch")
    if value.get("version") != SOURCE_PINS_VERSION:
        raise ValueError("completion evidence packet builder source pins version mismatch")
    sources = value.get("sources")
    if not isinstance(sources, dict) or set(sources) != set(SOURCE_PATHS):
        raise ValueError("completion evidence packet builder source keys mismatch")
    result = {}
    for label, record in sources.items():
        if not isinstance(record, dict) or set(record) != {"sha256"}:
            raise ValueError(
                f"completion evidence packet builder source pin {label} mismatch"
            )
        result[label] = require_sha256(
            record.get("sha256"),
            f"completion evidence packet builder source pin {label}",
        )
    return result, pins_hash


def verify_sources(pins: dict[str, str]) -> dict[str, str]:
    return {
        label: verify_hash(path, pins[label], f"{label} source")
        for label, path in SOURCE_PATHS.items()
    }


def require_packet_id(value: Any) -> str:
    packet_id = str(value or "").strip()
    if PACKET_ID_PATTERN.fullmatch(packet_id) is None:
        raise ValueError("completion evidence packet ID mismatch")
    return packet_id


def read_input_manifest(
    path: Path,
    expected_sha256: str,
    queue_path: Path,
    queue_hash: str,
    queue: dict[str, Any],
) -> tuple[dict[str, Any], str, list[tuple[str, Path, str]]]:
    manifest_hash = verify_hash(
        path, expected_sha256, "completion evidence packet construction input"
    )
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or set(value) != INPUT_MANIFEST_KEYS:
        raise ValueError("completion evidence packet construction input keys mismatch")
    if value.get("version") != INPUT_VERSION:
        raise ValueError("completion evidence packet construction input version mismatch")
    require_packet_id(value.get("packet_id"))
    if completion_builder.completion_auditor.queue_auditor.find_forbidden_keys(value):
        raise ValueError("completion evidence packet construction input has a sensitive key")
    if completion_builder.completion_auditor.find_sensitive_values(value):
        raise ValueError(
            "completion evidence packet construction input has a credential-like value"
        )
    completion_builder.completion_auditor.read_evidence_record(
        value.get("queue"), queue_path, queue_hash, "construction input queue"
    )
    for field in ("counted_hours", "final_accepted_hours"):
        if value.get(field) != 0 or isinstance(value.get(field), bool):
            raise ValueError(
                f"completion evidence packet construction {field} must be exactly zero"
            )

    rows = value.get("construction_inputs")
    if not isinstance(rows, list) or not rows:
        raise ValueError("completion evidence packet requires at least one construction input")
    queue_order = [action["action_id"] for action in queue["actions"]]
    action_ids: list[str] = []
    input_paths: set[Path] = set()
    input_records: list[tuple[str, Path, str]] = []
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict) or set(row) != INPUT_RECORD_KEYS:
            raise ValueError(f"construction input record {index} keys mismatch")
        action_id = str(row.get("action_id") or "")
        if action_id in action_ids:
            raise ValueError("construction input action IDs must be unique")
        input_path = Path(str(row.get("path") or ""))
        if not input_path.is_absolute() or input_path.resolve() != input_path:
            raise ValueError("construction input paths must be canonical and absolute")
        if input_path in input_paths:
            raise ValueError("construction input paths must be unique")
        input_hash = verify_hash(
            input_path, row.get("sha256"), f"construction input {action_id}"
        )
        construction_input, verified_hash = completion_builder.read_construction_input(
            input_path, input_hash, queue_path, queue_hash
        )
        if verified_hash != input_hash or construction_input.get("action_id") != action_id:
            raise ValueError("construction input action identity mismatch")
        action_ids.append(action_id)
        input_paths.add(input_path)
        input_records.append((f"construction_input_{action_id}", input_path, input_hash))
    expected_order = [action_id for action_id in queue_order if action_id in set(action_ids)]
    if action_ids != expected_order:
        raise ValueError("construction input action IDs must preserve queue order")
    return value, manifest_hash, input_records


def require_output_location(output_root_value: Path, protected_files: list[Path]) -> Path:
    output_root = output_root_value.resolve()
    if any(output_root == path.resolve() for path in protected_files):
        raise ValueError("completion evidence packet output overlaps a protected input")
    if os.path.lexists(output_root):
        raise ValueError(f"completion evidence packet output already exists: {output_root}")
    return output_root


def verify_closing_state(
    records: list[tuple[str, Path, str]],
    queue_path: Path,
    repo_root: Path,
    expected_queue_report: dict[str, Any],
) -> None:
    for label, path, digest in records:
        if not path.is_file() or path.is_symlink() or sha256_file(path) != digest:
            raise ValueError(f"{label} changed before completion evidence packet publication")
    current_report = completion_builder.completion_auditor.queue_auditor.audit(
        queue_path, repo_root
    )
    for field, expected in expected_queue_report.items():
        if field != "generated_at" and current_report.get(field) != expected:
            raise ValueError("external action queue audit changed before packet publication")


def build_record(
    construction_input: dict[str, Any], action: dict[str, Any]
) -> dict[str, Any]:
    return {
        "version": completion_builder.completion_auditor.COMPLETION_VERSION,
        "completion_id": construction_input["completion_id"],
        "created_at": construction_input["created_at"],
        "queue": construction_input["queue"],
        "action_id": action["action_id"],
        "owner_role": action["owner_role"],
        "action_class": action["action_class"],
        "prior_status": action["status"],
        "completion_evidence": construction_input["completion_evidence"],
        "custody_artifacts": construction_input["custody_artifacts"],
        "independent_review": construction_input["independent_review"],
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
    }


def verify_packet(
    packet_root: Path,
    manifest: dict[str, Any],
    queue_path: Path,
    queue_hash: str,
    queue: dict[str, Any],
) -> None:
    if not isinstance(manifest, dict) or set(manifest) != PACKET_MANIFEST_KEYS:
        raise ValueError("completion evidence packet manifest keys mismatch")
    if (
        manifest.get("version") != PACKET_VERSION
        or manifest.get("builder_version") != BUILDER_VERSION
    ):
        raise ValueError("completion evidence packet version mismatch")
    require_packet_id(manifest.get("packet_id"))
    generated_at = completion_builder.parse_timestamp(
        manifest.get("generated_at"), "completion evidence packet generation"
    )
    if generated_at > datetime.now(timezone.utc):
        raise ValueError("completion evidence packet generation is in the future")
    output_root = Path(str(manifest.get("output_root") or ""))
    if not output_root.is_absolute() or output_root.resolve() != output_root:
        raise ValueError("completion evidence packet output root must be canonical and absolute")
    completion_builder.completion_auditor.read_evidence_record(
        manifest.get("queue"), queue_path, queue_hash, "packet queue"
    )
    input_manifest_record = manifest.get("input_manifest")
    if (
        not isinstance(input_manifest_record, dict)
        or set(input_manifest_record) != {"path", "sha256"}
    ):
        raise ValueError("completion evidence packet input manifest record mismatch")
    input_manifest_path = Path(str(input_manifest_record.get("path") or ""))
    if (
        not input_manifest_path.is_absolute()
        or input_manifest_path.resolve() != input_manifest_path
    ):
        raise ValueError("completion evidence packet input manifest path mismatch")
    input_manifest, _, _ = read_input_manifest(
        input_manifest_path,
        input_manifest_record.get("sha256"),
        queue_path,
        queue_hash,
        queue,
    )
    source_pins_record = manifest.get("source_pins")
    if (
        not isinstance(source_pins_record, dict)
        or set(source_pins_record) != {"path", "sha256"}
    ):
        raise ValueError("completion evidence packet source pins record mismatch")
    source_pins_path = Path(str(source_pins_record.get("path") or ""))
    if (
        not source_pins_path.is_absolute()
        or source_pins_path.resolve() != source_pins_path
    ):
        raise ValueError("completion evidence packet source pins path mismatch")
    pins, _ = read_source_pins(source_pins_path, source_pins_record.get("sha256"))
    source_hashes = verify_sources(pins)
    source_records = manifest.get("sources")
    if not isinstance(source_records, dict) or set(source_records) != set(SOURCE_PATHS):
        raise ValueError("completion evidence packet source inventory mismatch")
    for label, source_path in SOURCE_PATHS.items():
        completion_builder.completion_auditor.read_evidence_record(
            source_records[label],
            source_path,
            source_hashes[label],
            f"packet source {label}",
        )
    records = manifest.get("records")
    if (
        not isinstance(records, list)
        or len(records) != manifest.get("construction_input_count")
        or len(records) != manifest.get("completion_record_count")
        or len(records) < 1
    ):
        raise ValueError("completion evidence packet record inventory mismatch")
    if any(
        not isinstance(row, dict) or set(row) != PACKET_RECORD_KEYS for row in records
    ):
        raise ValueError("completion evidence packet record keys mismatch")
    expected_ids = [action["action_id"] for action in queue["actions"]]
    selected_ids = [
        action_id
        for action_id in expected_ids
        if action_id in {str(row.get("action_id") or "") for row in records}
    ]
    if manifest.get("action_ids") != selected_ids:
        raise ValueError("completion evidence packet action inventory mismatch")
    if (
        input_manifest.get("packet_id") != manifest.get("packet_id")
        or [row["action_id"] for row in input_manifest["construction_inputs"]]
        != selected_ids
    ):
        raise ValueError("completion evidence packet input manifest identity mismatch")
    if any(
        manifest.get(field) is not expected
        for field, expected in (
            ("completion_records_independently_validated", True),
            ("ready_for_independent_audit", True),
            ("ready_for_owner_queue_revision", False),
            ("external_actions_automatically_closed", False),
            ("substantive_external_facts_machine_verified", False),
            ("sensitive_payload_included", False),
        )
    ) or any(
        manifest.get(field) != 0 or isinstance(manifest.get(field), bool)
        for field in ("candidate_audio_hours", "counted_hours", "final_accepted_hours")
    ) or manifest.get("production_host_policy") != (
        "remote_worker_only_not_orchestration_mac"
    ):
        raise ValueError("completion evidence packet safety state mismatch")

    actual_files = {
        path.relative_to(packet_root).as_posix()
        for path in packet_root.rglob("*")
        if path.is_file() and not path.is_symlink()
    }
    expected_files = {"manifest.json"}
    seen_ids: set[str] = set()
    actions = {action["action_id"]: action for action in queue["actions"]}
    expected_inputs = {
        row["action_id"]: {"path": row["path"], "sha256": row["sha256"]}
        for row in input_manifest["construction_inputs"]
    }
    for row in records:
        action_id = str(row.get("action_id") or "")
        if action_id in seen_ids or action_id not in actions:
            raise ValueError("completion evidence packet action identity mismatch")
        seen_ids.add(action_id)
        input_record = row.get("construction_input")
        completion_record = row.get("completion_record")
        if (
            not isinstance(input_record, dict)
            or set(input_record) != {"path", "sha256"}
            or not isinstance(completion_record, dict)
            or set(completion_record) != {"path", "sha256"}
        ):
            raise ValueError("completion evidence packet evidence record keys mismatch")
        if input_record != expected_inputs[action_id]:
            raise ValueError("completion evidence packet input inventory binding mismatch")
        input_path = Path(str(input_record["path"]))
        input_hash = verify_hash(
            input_path, input_record["sha256"], f"construction input {action_id}"
        )
        construction_input, verified_input_hash = completion_builder.read_construction_input(
            input_path, input_hash, queue_path, queue_hash
        )
        if (
            verified_input_hash != input_hash
            or construction_input.get("action_id") != action_id
        ):
            raise ValueError("completion evidence packet construction input mismatch")
        relative_path = f"records/{action_id}.completion.json"
        expected_files.add(relative_path)
        expected_final_path = output_root / relative_path
        if completion_record.get("path") != str(expected_final_path):
            raise ValueError("completion evidence packet completion path mismatch")
        completion_path = packet_root / relative_path
        record, action, record_hash = completion_builder.completion_auditor.read_completion_record(
            completion_path,
            completion_record.get("sha256"),
            queue_path,
            queue_hash,
            queue,
        )
        if (
            record_hash != completion_record.get("sha256")
            or action != actions[action_id]
            or record != build_record(construction_input, action)
        ):
            raise ValueError("completion evidence packet record derivation mismatch")
    if [row["action_id"] for row in records] != selected_ids:
        raise ValueError("completion evidence packet records must preserve queue order")
    if actual_files != expected_files:
        raise ValueError("completion evidence packet file inventory mismatch")


def build(
    input_manifest_path: Path,
    input_manifest_sha256: str,
    queue_path: Path,
    queue_sha256: str,
    repo_root_value: Path,
    source_pins_path: Path,
    source_pins_sha256: str,
    output_root_value: Path,
) -> dict[str, Any]:
    require_heavy_worker("production external action completion evidence packet construction")
    repo_root = completion_builder.completion_auditor.require_repo_root(repo_root_value)
    pins, source_pins_hash = read_source_pins(source_pins_path, source_pins_sha256)
    source_hashes = verify_sources(pins)
    queue, queue_report, queue_hash, queue_records = (
        completion_builder.completion_auditor.read_queue(
            queue_path, queue_sha256, repo_root
        )
    )
    input_manifest, input_manifest_hash, input_records = read_input_manifest(
        input_manifest_path,
        input_manifest_sha256,
        queue_path,
        queue_hash,
        queue,
    )
    protected_files = [
        input_manifest_path,
        queue_path,
        source_pins_path,
        *SOURCE_PATHS.values(),
        *[path for _, path, _ in input_records],
    ]
    output_root = require_output_location(output_root_value, protected_files)
    closing_records = [
        ("input_manifest", input_manifest_path.resolve(), input_manifest_hash),
        ("source_pins", source_pins_path.resolve(), source_pins_hash),
        *[
            (f"source_{label}", SOURCE_PATHS[label], source_hashes[label])
            for label in sorted(SOURCE_PATHS)
        ],
        *input_records,
        *queue_records,
    ]
    verify_closing_state(closing_records, queue_path, repo_root, queue_report)

    output_root.parent.mkdir(parents=True, exist_ok=True)
    lock_path = output_root.parent / f".{output_root.name}.completion-evidence-packet.lock"
    try:
        lock_path.mkdir()
    except FileExistsError as exc:
        raise ValueError(f"completion evidence packet lock already exists: {lock_path}") from exc
    staging_root: Path | None = None
    detached_candidate: Path | None = None
    try:
        staging_root = Path(
            tempfile.mkdtemp(prefix=f".{output_root.name}.staging-", dir=output_root.parent)
        )
        records_root = staging_root / "records"
        records_root.mkdir()
        actions = {action["action_id"]: action for action in queue["actions"]}
        packet_records = []
        action_ids = []
        for row in input_manifest["construction_inputs"]:
            action_id = row["action_id"]
            input_path = Path(row["path"])
            construction_input, input_hash = completion_builder.read_construction_input(
                input_path, row["sha256"], queue_path, queue_hash
            )
            action = actions[action_id]
            record = build_record(construction_input, action)
            completion_path = records_root / f"{action_id}.completion.json"
            completion_path.write_text(
                json.dumps(record, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            completion_hash = sha256_file(completion_path)
            verified, verified_action, verified_hash = (
                completion_builder.completion_auditor.read_completion_record(
                    completion_path,
                    completion_hash,
                    queue_path,
                    queue_hash,
                    queue,
                )
            )
            if (
                verified != record
                or verified_action != action
                or verified_hash != completion_hash
            ):
                raise ValueError("independent completion validation changed a packet record")
            action_ids.append(action_id)
            packet_records.append(
                {
                    "action_id": action_id,
                    "construction_input": evidence(input_path, input_hash),
                    "completion_record": {
                        "path": str(
                            output_root / "records" / f"{action_id}.completion.json"
                        ),
                        "sha256": completion_hash,
                    },
                }
            )
        manifest = {
            "version": PACKET_VERSION,
            "builder_version": BUILDER_VERSION,
            "packet_id": input_manifest["packet_id"],
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "output_root": str(output_root),
            "input_manifest": evidence(input_manifest_path, input_manifest_hash),
            "queue": evidence(queue_path, queue_hash),
            "source_pins": evidence(source_pins_path, source_pins_hash),
            "sources": {
                label: evidence(SOURCE_PATHS[label], source_hashes[label])
                for label in sorted(SOURCE_PATHS)
            },
            "construction_input_count": len(packet_records),
            "action_ids": action_ids,
            "completion_record_count": len(packet_records),
            "records": packet_records,
            "completion_records_independently_validated": True,
            "ready_for_independent_audit": True,
            "ready_for_owner_queue_revision": False,
            "external_actions_automatically_closed": False,
            "substantive_external_facts_machine_verified": False,
            "sensitive_payload_included": False,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
            "production_host_policy": "remote_worker_only_not_orchestration_mac",
        }
        (staging_root / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        verify_packet(staging_root, manifest, queue_path, queue_hash, queue)
        verify_closing_state(closing_records, queue_path, repo_root, queue_report)
        detached_candidate = output_root.parent / (
            f".{output_root.name}.candidate-{staging_root.name}"
        )
        os.rename(staging_root, detached_candidate)
        staging_root = None
        verify_packet(detached_candidate, manifest, queue_path, queue_hash, queue)
        verify_closing_state(closing_records, queue_path, repo_root, queue_report)
        os.rename(detached_candidate, output_root)
        detached_candidate = None
        return manifest
    except BaseException:
        if staging_root is not None:
            shutil.rmtree(staging_root, ignore_errors=True)
        if detached_candidate is not None:
            shutil.rmtree(detached_candidate, ignore_errors=True)
        raise
    finally:
        lock_path.rmdir()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--construction-input", required=True, type=Path)
    parser.add_argument("--construction-input-sha256", required=True)
    parser.add_argument("--queue", required=True, type=Path)
    parser.add_argument("--queue-sha256", required=True)
    parser.add_argument("--repo-root", required=True, type=Path)
    parser.add_argument("--source-pins", required=True, type=Path)
    parser.add_argument("--source-pins-sha256", required=True)
    parser.add_argument("--output-root", required=True, type=Path)
    args = parser.parse_args()
    result = build(
        args.construction_input,
        args.construction_input_sha256,
        args.queue,
        args.queue_sha256,
        args.repo_root,
        args.source_pins,
        args.source_pins_sha256,
        args.output_root,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
