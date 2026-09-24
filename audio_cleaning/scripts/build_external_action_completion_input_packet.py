#!/usr/bin/env python3
"""Build an immutable draft-only completion-input packet for all open actions."""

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

import build_external_action_completion_input_template as template_builder  # noqa: E402
from host_safety import require_heavy_worker  # noqa: E402


BUILDER_VERSION = "external_action_completion_input_packet_builder_v1"
PACKET_VERSION = "external_action_completion_input_packet_v1"
SOURCE_PINS_VERSION = (
    "external_action_completion_input_packet_builder_source_pins_v1"
)
BUILDER_SOURCE_PATH = Path(__file__).resolve()
SOURCE_PATHS = {
    **template_builder.SOURCE_PATHS,
    "external_action_completion_input_packet_builder": BUILDER_SOURCE_PATH,
}
PACKET_ID_PATTERN = re.compile(
    r"^external-action-completion-input-packet-[a-z0-9][a-z0-9._-]{0,95}$"
)
TEMPLATE_RECORD_KEYS = {"action_id", "dependency_status", "path", "sha256"}


sha256_file = template_builder.sha256_file
require_sha256 = template_builder.require_sha256
verify_hash = template_builder.verify_hash
evidence = template_builder.evidence


def read_source_pins(path: Path, expected_sha256: str) -> tuple[dict[str, str], str]:
    pins_hash = verify_hash(
        path, expected_sha256, "completion input packet builder source pins"
    )
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or set(value) != {"version", "sources"}:
        raise ValueError("completion input packet builder source pins keys mismatch")
    if value.get("version") != SOURCE_PINS_VERSION:
        raise ValueError("completion input packet builder source pins version mismatch")
    sources = value.get("sources")
    if not isinstance(sources, dict) or set(sources) != set(SOURCE_PATHS):
        raise ValueError("completion input packet builder source keys mismatch")
    result = {}
    for label, record in sources.items():
        if not isinstance(record, dict) or set(record) != {"sha256"}:
            raise ValueError(f"completion input packet builder source pin {label} mismatch")
        result[label] = require_sha256(
            record.get("sha256"),
            f"completion input packet builder source pin {label}",
        )
    return result, pins_hash


def verify_sources(pins: dict[str, str]) -> dict[str, str]:
    return {
        label: verify_hash(path, pins[label], f"{label} source")
        for label, path in SOURCE_PATHS.items()
    }


def require_packet_id(value: str) -> str:
    packet_id = str(value or "").strip()
    if PACKET_ID_PATTERN.fullmatch(packet_id) is None:
        raise ValueError("completion input packet ID mismatch")
    return packet_id


def require_output_location(output_root_value: Path, protected_files: list[Path]) -> Path:
    output_root = output_root_value.resolve()
    if any(output_root == path.resolve() for path in protected_files):
        raise ValueError("completion input packet output overlaps a protected input")
    if os.path.lexists(output_root):
        raise ValueError(f"completion input packet output already exists: {output_root}")
    return output_root


def verify_closing_state(
    records: list[tuple[str, Path, str]],
    queue_path: Path,
    repo_root: Path,
    expected_queue_report: dict[str, Any],
) -> None:
    for label, path, digest in records:
        if not path.is_file() or path.is_symlink() or sha256_file(path) != digest:
            raise ValueError(f"{label} changed before completion input packet publication")
    current_report = template_builder.completion_auditor.queue_auditor.audit(
        queue_path, repo_root
    )
    for field, expected in expected_queue_report.items():
        if field != "generated_at" and current_report.get(field) != expected:
            raise ValueError("external action queue audit changed before packet publication")


def verify_packet(packet_root: Path, manifest: dict[str, Any]) -> None:
    records = manifest.get("templates")
    if not isinstance(records, list) or len(records) != manifest.get("template_count"):
        raise ValueError("completion input packet template inventory mismatch")
    eligible_ids: list[str] = []
    blocked_ids: list[str] = []
    seen_ids: set[str] = set()
    for record in records:
        if not isinstance(record, dict) or set(record) != TEMPLATE_RECORD_KEYS:
            raise ValueError("completion input packet template record keys mismatch")
        action_id = str(record.get("action_id") or "")
        if action_id in seen_ids:
            raise ValueError("completion input packet action IDs must be unique")
        seen_ids.add(action_id)
        expected_final_path = Path(record["path"])
        if not expected_final_path.is_absolute():
            raise ValueError("completion input packet template path must be absolute")
        template_path = packet_root / "templates" / f"{action_id}.template.json"
        if not template_path.is_file() or template_path.is_symlink():
            raise ValueError("completion input packet template file is missing")
        if sha256_file(template_path) != record.get("sha256"):
            raise ValueError("completion input packet template hash mismatch")
        template = json.loads(template_path.read_text(encoding="utf-8"))
        if (
            template.get("action_id") != action_id
            or template.get("output") != str(expected_final_path)
            or template.get("dependency_status") != record.get("dependency_status")
            or template.get("completion_claimed") is not False
            or template.get("external_action_performed") is not False
            or template.get("ready_for_completion_builder") is not False
            or template.get("automatic_action_closure_authorized") is not False
            or template.get("candidate_audio_hours") != 0.0
            or template.get("counted_hours") != 0.0
            or template.get("final_accepted_hours") != 0.0
        ):
            raise ValueError("completion input packet template safety identity mismatch")
        if any(
            requirement.get("supplied_value") is not None
            for requirement in template.get("completion_evidence_requirements", [])
        ):
            raise ValueError("completion input packet template contains a supplied value")
        skeleton = template.get("construction_input_skeleton")
        if (
            not isinstance(skeleton, dict)
            or skeleton.get("created_at") is not None
            or skeleton.get("custody_artifacts") != []
            or skeleton.get("independent_review") is not None
            or any(value is not None for value in skeleton["completion_evidence"].values())
        ):
            raise ValueError("completion input packet skeleton contains external values")
        if record["dependency_status"] == "eligible_for_external_evidence_intake":
            eligible_ids.append(action_id)
        else:
            blocked_ids.append(action_id)
    if (
        eligible_ids != manifest.get("eligible_action_ids")
        or blocked_ids != manifest.get("blocked_action_ids")
        or len(eligible_ids) != manifest.get("eligible_action_count")
        or len(blocked_ids) != manifest.get("blocked_action_count")
    ):
        raise ValueError("completion input packet eligibility inventory mismatch")


def build(
    packet_id_value: str,
    queue_path: Path,
    queue_sha256: str,
    repo_root_value: Path,
    source_pins_path: Path,
    source_pins_sha256: str,
    output_root_value: Path,
) -> dict[str, Any]:
    require_heavy_worker("production external action completion input packet construction")
    packet_id = require_packet_id(packet_id_value)
    repo_root = template_builder.completion_auditor.require_repo_root(repo_root_value)
    pins, source_pins_hash = read_source_pins(source_pins_path, source_pins_sha256)
    source_hashes = verify_sources(pins)
    queue, queue_report, queue_hash, queue_records = (
        template_builder.completion_auditor.read_queue(
            queue_path, queue_sha256, repo_root
        )
    )
    output_root = require_output_location(
        output_root_value,
        [queue_path, source_pins_path, *SOURCE_PATHS.values()],
    )
    closing_records = [
        ("source_pins", source_pins_path.resolve(), source_pins_hash),
        *[
            (f"source_{label}", SOURCE_PATHS[label], source_hashes[label])
            for label in sorted(SOURCE_PATHS)
        ],
        *queue_records,
    ]
    verify_closing_state(closing_records, queue_path, repo_root, queue_report)

    output_root.parent.mkdir(parents=True, exist_ok=True)
    lock_path = output_root.parent / f".{output_root.name}.completion-input-packet.lock"
    try:
        lock_path.mkdir()
    except FileExistsError as exc:
        raise ValueError(f"completion input packet lock already exists: {lock_path}") from exc
    staging_root: Path | None = None
    detached_candidate: Path | None = None
    try:
        staging_root = Path(
            tempfile.mkdtemp(prefix=f".{output_root.name}.staging-", dir=output_root.parent)
        )
        template_root = staging_root / "templates"
        template_root.mkdir()
        template_records = []
        eligible_ids = []
        blocked_ids = []
        for action in queue["actions"]:
            action_id = action["action_id"]
            final_template_path = output_root / "templates" / f"{action_id}.template.json"
            template = template_builder.build_template(
                action, queue_path, queue_hash, final_template_path
            )
            template_path = template_root / f"{action_id}.template.json"
            template_path.write_text(
                json.dumps(template, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            status = template["dependency_status"]
            template_records.append(
                {
                    "action_id": action_id,
                    "dependency_status": status,
                    "path": str(final_template_path),
                    "sha256": sha256_file(template_path),
                }
            )
            if status == "eligible_for_external_evidence_intake":
                eligible_ids.append(action_id)
            else:
                blocked_ids.append(action_id)
        manifest = {
            "version": PACKET_VERSION,
            "packet_id": packet_id,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "output_root": str(output_root),
            "queue": evidence(queue_path, queue_hash),
            "source_pins": evidence(source_pins_path, source_pins_hash),
            "sources": {
                label: evidence(SOURCE_PATHS[label], source_hashes[label])
                for label in sorted(SOURCE_PATHS)
            },
            "template_count": len(template_records),
            "eligible_action_count": len(eligible_ids),
            "eligible_action_ids": eligible_ids,
            "blocked_action_count": len(blocked_ids),
            "blocked_action_ids": blocked_ids,
            "templates": template_records,
            "completion_claimed": False,
            "external_action_performed": False,
            "automatic_action_closure_authorized": False,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
            "production_host_policy": "remote_worker_only_not_orchestration_mac",
        }
        (staging_root / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        verify_packet(staging_root, manifest)
        verify_closing_state(closing_records, queue_path, repo_root, queue_report)
        detached_candidate = output_root.parent / (
            f".{output_root.name}.candidate-{staging_root.name}"
        )
        os.rename(staging_root, detached_candidate)
        staging_root = None
        verify_packet(detached_candidate, manifest)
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
    parser.add_argument("--packet-id", required=True)
    parser.add_argument("--queue", required=True, type=Path)
    parser.add_argument("--queue-sha256", required=True)
    parser.add_argument("--repo-root", required=True, type=Path)
    parser.add_argument("--source-pins", required=True, type=Path)
    parser.add_argument("--source-pins-sha256", required=True)
    parser.add_argument("--output-root", required=True, type=Path)
    args = parser.parse_args()
    result = build(
        args.packet_id,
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
