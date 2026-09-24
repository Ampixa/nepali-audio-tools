#!/usr/bin/env python3
"""Build a draft-only completion construction-input template for an open action."""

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


BUILDER_VERSION = "external_action_completion_input_template_builder_v1"
TEMPLATE_VERSION = "external_action_completion_input_template_v1"
SOURCE_PINS_VERSION = (
    "external_action_completion_input_template_builder_source_pins_v1"
)
BUILDER_SOURCE_PATH = Path(__file__).resolve()
SOURCE_PATHS = {
    **completion_auditor.SOURCE_PATHS,
    "external_action_completion_input_template_builder": BUILDER_SOURCE_PATH,
}
TIMESTAMP_FIELDS = {
    "approved_timestamp",
    "authorization_timestamp",
    "effective_timestamp",
    "reviewed_timestamp",
    "sent_timestamp",
    "staffing_approved_timestamp",
}
FIELD_CONSTRAINTS = {
    "authorization_scope": "must_equal_action_blocking_scope",
    "credential_handling_confirmation": "must_be_true",
    "response_due_timestamp": "must_follow_sent_timestamp",
    "pilot_delivery_due_timestamp": "must_follow_effective_timestamp",
    "reviewer_capacity_hours": "must_be_at_least_actual_assigned_playback_hours",
    "maximum_assigned_playback_hours": "must_be_at_most_20",
    "actual_assigned_playback_hours": "must_be_at_most_maximum_and_20",
}


sha256_file = completion_auditor.sha256_file
require_sha256 = completion_auditor.require_sha256
verify_hash = completion_auditor.verify_hash
evidence = completion_auditor.evidence


def read_source_pins(path: Path, expected_sha256: str) -> tuple[dict[str, str], str]:
    pins_hash = verify_hash(
        path, expected_sha256, "completion input template builder source pins"
    )
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or set(value) != {"version", "sources"}:
        raise ValueError("completion input template builder source pins keys mismatch")
    if value.get("version") != SOURCE_PINS_VERSION:
        raise ValueError("completion input template builder source pins version mismatch")
    sources = value.get("sources")
    if not isinstance(sources, dict) or set(sources) != set(SOURCE_PATHS):
        raise ValueError("completion input template builder source keys mismatch")
    result = {}
    for label, record in sources.items():
        if not isinstance(record, dict) or set(record) != {"sha256"}:
            raise ValueError(f"completion input template builder source pin {label} mismatch")
        result[label] = require_sha256(
            record.get("sha256"),
            f"completion input template builder source pin {label}",
        )
    return result, pins_hash


def verify_sources(pins: dict[str, str]) -> dict[str, str]:
    return {
        label: verify_hash(path, pins[label], f"{label} source")
        for label, path in SOURCE_PATHS.items()
    }


def field_value_type(field: str) -> str:
    if field in completion_auditor.BOOLEAN_FIELDS:
        return "boolean"
    if field in completion_auditor.LIST_FIELDS:
        return "array_of_nonempty_opaque_identifiers"
    if field in completion_auditor.NUMBER_FIELDS:
        return "nonnegative_number"
    if field in completion_auditor.DEADLINE_FIELDS or field in TIMESTAMP_FIELDS:
        return "timezone_aware_timestamp"
    if field.endswith("_sha256"):
        return "lowercase_sha256"
    return "nonempty_opaque_identifier"


def field_constraint(field: str) -> str:
    if field in FIELD_CONSTRAINTS:
        return FIELD_CONSTRAINTS[field]
    if field.endswith("_sha256"):
        return "must_match_a_custody_artifact_sha256"
    if field in TIMESTAMP_FIELDS:
        return "must_not_follow_completion_record_created_at"
    return "must_match_action_specific_completion_contract"


def build_template(
    action: dict[str, Any],
    queue_path: Path,
    queue_hash: str,
    output_path: Path,
) -> dict[str, Any]:
    action_id = action["action_id"]
    completion_id = f"external-action-completion-{action_id}"
    dependencies = list(action["dependencies"])
    return {
        "version": TEMPLATE_VERSION,
        "template_id": f"external-action-completion-template-{action_id}",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "output": str(output_path),
        "queue": evidence(queue_path, queue_hash),
        "action_id": action_id,
        "owner_role": action["owner_role"],
        "action_class": action["action_class"],
        "prior_status": action["status"],
        "blocking_scope": action["blocking_scope"],
        "dependency_ids": dependencies,
        "dependency_status": (
            "blocked_pending_prerequisite_bound_queue_revision"
            if dependencies
            else "eligible_for_external_evidence_intake"
        ),
        "completion_evidence_requirements": [
            {
                "field_name": field,
                "value_type": field_value_type(field),
                "constraint": field_constraint(field),
                "supplied_value": None,
            }
            for field in action["completion_evidence_fields"]
        ],
        "custody_artifact_requirements": {
            "minimum_item_count": 1,
            "required_fields": sorted(completion_auditor.ARTIFACT_KEYS),
            "required_access_control_class": completion_auditor.ACCESS_CONTROL_CLASSES[
                action["action_class"]
            ],
            "payload_in_repository_required_value": False,
            "artifact_values_supplied": False,
        },
        "independent_review_requirements": {
            "required_fields": sorted(completion_auditor.REVIEW_KEYS),
            "reviewer_role_must_differ_from": action["owner_role"],
            "reviewed_at_not_before_record_created_at": True,
            "reviewed_at_not_in_future": True,
            "required_true_attestations": [
                "artifact_hashes_verified",
                "evidence_fields_verified",
                "sensitive_material_excluded_from_record",
            ],
            "review_values_supplied": False,
        },
        "construction_input_skeleton": {
            "version": "external_action_completion_evidence_construction_input_v1",
            "completion_id": completion_id,
            "created_at": None,
            "queue": evidence(queue_path, queue_hash),
            "action_id": action_id,
            "completion_evidence": {
                field: None for field in action["completion_evidence_fields"]
            },
            "custody_artifacts": [],
            "independent_review": None,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        },
        "completion_claimed": False,
        "external_action_performed": False,
        "ready_for_completion_builder": False,
        "automatic_action_closure_authorized": False,
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "production_host_policy": "remote_worker_only_not_orchestration_mac",
    }


def require_output_location(output_path_value: Path, protected_files: list[Path]) -> Path:
    output_path = output_path_value.resolve()
    if any(output_path == path.resolve() for path in protected_files):
        raise ValueError("completion input template output overlaps a protected input")
    if os.path.lexists(output_path):
        raise ValueError(f"completion input template output already exists: {output_path}")
    return output_path


def verify_closing_state(
    records: list[tuple[str, Path, str]],
    queue_path: Path,
    repo_root: Path,
    expected_queue_report: dict[str, Any],
) -> None:
    for label, path, digest in records:
        if not path.is_file() or path.is_symlink() or sha256_file(path) != digest:
            raise ValueError(f"{label} changed before completion input template publication")
    current_report = completion_auditor.queue_auditor.audit(queue_path, repo_root)
    for field, expected in expected_queue_report.items():
        if field != "generated_at" and current_report.get(field) != expected:
            raise ValueError("external action queue audit changed before template publication")


def build(
    action_id_value: str,
    queue_path: Path,
    queue_sha256: str,
    repo_root_value: Path,
    source_pins_path: Path,
    source_pins_sha256: str,
    output_path_value: Path,
) -> dict[str, Any]:
    require_heavy_worker("production external action completion input template construction")
    repo_root = completion_auditor.require_repo_root(repo_root_value)
    pins, source_pins_hash = read_source_pins(source_pins_path, source_pins_sha256)
    source_hashes = verify_sources(pins)
    queue, queue_report, queue_hash, queue_records = completion_auditor.read_queue(
        queue_path, queue_sha256, repo_root
    )
    action_id = str(action_id_value or "").strip()
    actions = {row["action_id"]: row for row in queue["actions"]}
    if action_id not in actions:
        raise ValueError("completion input template action is not open in the bound queue")
    output_path = require_output_location(
        output_path_value,
        [queue_path, source_pins_path, *SOURCE_PATHS.values()],
    )
    result = build_template(actions[action_id], queue_path, queue_hash, output_path)
    closing_records = [
        ("source_pins", source_pins_path.resolve(), source_pins_hash),
        *[
            (f"source_{label}", SOURCE_PATHS[label], source_hashes[label])
            for label in sorted(SOURCE_PATHS)
        ],
        *queue_records,
    ]
    verify_closing_state(closing_records, queue_path, repo_root, queue_report)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = output_path.parent / f".{output_path.name}.completion-template.lock"
    try:
        lock_path.mkdir()
    except FileExistsError as exc:
        raise ValueError(f"completion input template lock already exists: {lock_path}") from exc
    staging_root: Path | None = None
    detached_candidate: Path | None = None
    try:
        staging_root = Path(
            tempfile.mkdtemp(prefix=f".{output_path.name}.staging-", dir=output_path.parent)
        )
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
    parser.add_argument("--action-id", required=True)
    parser.add_argument("--queue", required=True, type=Path)
    parser.add_argument("--queue-sha256", required=True)
    parser.add_argument("--repo-root", required=True, type=Path)
    parser.add_argument("--source-pins", required=True, type=Path)
    parser.add_argument("--source-pins-sha256", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = build(
        args.action_id,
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
