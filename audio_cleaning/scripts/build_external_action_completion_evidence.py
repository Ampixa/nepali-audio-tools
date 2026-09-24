#!/usr/bin/env python3
"""Build an external-action completion record for independent audit."""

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

import audit_external_action_completion_evidence as completion_auditor  # noqa: E402
from host_safety import require_heavy_worker  # noqa: E402


BUILDER_VERSION = "external_action_completion_evidence_builder_v1"
INPUT_VERSION = "external_action_completion_evidence_construction_input_v1"
SOURCE_PINS_VERSION = "external_action_completion_evidence_builder_source_pins_v1"
BUILDER_SOURCE_PATH = Path(__file__).resolve()
SOURCE_PATHS = {
    **completion_auditor.SOURCE_PATHS,
    "external_action_completion_evidence_builder": BUILDER_SOURCE_PATH,
}
INPUT_KEYS = {
    "version",
    "completion_id",
    "created_at",
    "queue",
    "action_id",
    "completion_evidence",
    "custody_artifacts",
    "independent_review",
    "counted_hours",
    "final_accepted_hours",
}


sha256_file = completion_auditor.sha256_file
require_sha256 = completion_auditor.require_sha256
verify_hash = completion_auditor.verify_hash
parse_timestamp = completion_auditor.parse_timestamp


def read_source_pins(path: Path, expected_sha256: str) -> tuple[dict[str, str], str]:
    pins_hash = verify_hash(
        path, expected_sha256, "completion evidence builder source pins"
    )
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or set(value) != {"version", "sources"}:
        raise ValueError("completion evidence builder source pins keys mismatch")
    if value.get("version") != SOURCE_PINS_VERSION:
        raise ValueError("completion evidence builder source pins version mismatch")
    sources = value.get("sources")
    if not isinstance(sources, dict) or set(sources) != set(SOURCE_PATHS):
        raise ValueError("completion evidence builder source pins source keys mismatch")
    result = {}
    for label, record in sources.items():
        if not isinstance(record, dict) or set(record) != {"sha256"}:
            raise ValueError(f"completion evidence builder source pin {label} mismatch")
        result[label] = require_sha256(
            record.get("sha256"), f"completion evidence builder source pin {label}"
        )
    return result, pins_hash


def verify_sources(pins: dict[str, str]) -> dict[str, str]:
    return {
        label: verify_hash(path, pins[label], f"{label} source")
        for label, path in SOURCE_PATHS.items()
    }


def read_construction_input(
    path: Path,
    expected_sha256: str,
    queue_path: Path,
    queue_hash: str,
) -> tuple[dict[str, Any], str]:
    input_hash = verify_hash(
        path, expected_sha256, "completion evidence construction input"
    )
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or set(value) != INPUT_KEYS:
        raise ValueError("completion evidence construction input keys mismatch")
    if value.get("version") != INPUT_VERSION:
        raise ValueError("completion evidence construction input version mismatch")
    if completion_auditor.queue_auditor.find_forbidden_keys(value):
        raise ValueError("completion evidence construction input has a sensitive key")
    if completion_auditor.find_sensitive_values(value):
        raise ValueError("completion evidence construction input has a credential-like value")
    completion_id = str(value.get("completion_id") or "")
    if completion_auditor.COMPLETION_ID_PATTERN.fullmatch(completion_id) is None:
        raise ValueError("completion evidence construction input ID mismatch")
    created_at = parse_timestamp(
        value.get("created_at"), "completion evidence construction input creation"
    )
    if created_at > datetime.now(timezone.utc):
        raise ValueError("completion evidence construction input creation is in the future")
    completion_auditor.read_evidence_record(
        value.get("queue"), queue_path, queue_hash, "construction input queue"
    )
    for field in ("counted_hours", "final_accepted_hours"):
        if value.get(field) != 0 or isinstance(value.get(field), bool):
            raise ValueError(f"completion evidence construction {field} must be exactly zero")
    return value, input_hash


def require_output_location(output_path_value: Path, protected_files: list[Path]) -> Path:
    output_path = output_path_value.resolve()
    if any(output_path == path.resolve() for path in protected_files):
        raise ValueError("completion evidence builder output overlaps a protected input")
    if os.path.lexists(output_path):
        raise ValueError(f"completion evidence builder output already exists: {output_path}")
    return output_path


def verify_closing_state(
    records: list[tuple[str, Path, str]],
    queue_path: Path,
    repo_root: Path,
    expected_queue_report: dict[str, Any],
) -> None:
    for label, path, digest in records:
        if not path.is_file() or path.is_symlink() or sha256_file(path) != digest:
            raise ValueError(f"{label} changed before completion record build completion")
    current_report = completion_auditor.queue_auditor.audit(queue_path, repo_root)
    for field, expected in expected_queue_report.items():
        if field != "generated_at" and current_report.get(field) != expected:
            raise ValueError("external action queue audit changed before build completion")


def build(
    construction_input_path: Path,
    construction_input_sha256: str,
    queue_path: Path,
    queue_sha256: str,
    repo_root_value: Path,
    source_pins_path: Path,
    source_pins_sha256: str,
    output_path_value: Path,
) -> dict[str, Any]:
    require_heavy_worker("production external action completion evidence construction")
    repo_root = completion_auditor.require_repo_root(repo_root_value)
    pins, source_pins_hash = read_source_pins(source_pins_path, source_pins_sha256)
    source_hashes = verify_sources(pins)
    queue, queue_report, queue_hash, queue_records = completion_auditor.read_queue(
        queue_path, queue_sha256, repo_root
    )
    construction_input, input_hash = read_construction_input(
        construction_input_path,
        construction_input_sha256,
        queue_path,
        queue_hash,
    )
    actions = {row["action_id"]: row for row in queue["actions"]}
    action_id = str(construction_input.get("action_id") or "")
    if action_id not in actions:
        raise ValueError("completion construction action is not open in the bound queue")
    action = actions[action_id]
    record = {
        "version": completion_auditor.COMPLETION_VERSION,
        "completion_id": construction_input["completion_id"],
        "created_at": construction_input["created_at"],
        "queue": construction_input["queue"],
        "action_id": action_id,
        "owner_role": action["owner_role"],
        "action_class": action["action_class"],
        "prior_status": action["status"],
        "completion_evidence": construction_input["completion_evidence"],
        "custody_artifacts": construction_input["custody_artifacts"],
        "independent_review": construction_input["independent_review"],
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
    }
    output_path = require_output_location(
        output_path_value,
        [
            construction_input_path,
            queue_path,
            source_pins_path,
            *SOURCE_PATHS.values(),
        ],
    )
    closing_records = [
        ("construction_input", construction_input_path.resolve(), input_hash),
        ("source_pins", source_pins_path.resolve(), source_pins_hash),
        *[
            (f"source_{label}", SOURCE_PATHS[label], source_hashes[label])
            for label in sorted(SOURCE_PATHS)
        ],
        *queue_records,
    ]
    verify_closing_state(closing_records, queue_path, repo_root, queue_report)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = output_path.parent / f".{output_path.name}.completion-builder.lock"
    try:
        lock_path.mkdir()
    except FileExistsError as exc:
        raise ValueError(f"completion evidence builder lock already exists: {lock_path}") from exc
    staging_root: Path | None = None
    detached_candidate: Path | None = None
    try:
        staging_root = Path(
            tempfile.mkdtemp(prefix=f".{output_path.name}.staging-", dir=output_path.parent)
        )
        candidate_path = staging_root / output_path.name
        candidate_path.write_text(
            json.dumps(record, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        candidate_hash = sha256_file(candidate_path)
        verified, verified_action, verified_hash = completion_auditor.read_completion_record(
            candidate_path,
            candidate_hash,
            queue_path,
            queue_hash,
            queue,
        )
        if verified != record or verified_action != action or verified_hash != candidate_hash:
            raise ValueError("independent completion validation changed the candidate")
        verify_closing_state(closing_records, queue_path, repo_root, queue_report)

        detached_candidate = output_path.parent / (
            f".{output_path.name}.candidate-{staging_root.name}"
        )
        os.rename(candidate_path, detached_candidate)
        shutil.rmtree(staging_root)
        staging_root = None
        verified, verified_action, verified_hash = completion_auditor.read_completion_record(
            detached_candidate,
            candidate_hash,
            queue_path,
            queue_hash,
            queue,
        )
        if verified != record or verified_action != action or verified_hash != candidate_hash:
            raise ValueError("detached completion evidence candidate changed")
        verify_closing_state(closing_records, queue_path, repo_root, queue_report)
        os.rename(detached_candidate, output_path)
        detached_candidate = None
        if sha256_file(output_path) != candidate_hash:
            raise ValueError("published completion evidence record changed")
        return record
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
    parser.add_argument("--construction-input", required=True, type=Path)
    parser.add_argument("--construction-input-sha256", required=True)
    parser.add_argument("--queue", required=True, type=Path)
    parser.add_argument("--queue-sha256", required=True)
    parser.add_argument("--repo-root", required=True, type=Path)
    parser.add_argument("--source-pins", required=True, type=Path)
    parser.add_argument("--source-pins-sha256", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = build(
        args.construction_input,
        args.construction_input_sha256,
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
