#!/usr/bin/env python3
"""Audit a pinned HF child card against a rights-blocked parent source."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDIT_VERSION = "hf_declared_child_source_audit_v1"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def git_blob_sha1(path: Path) -> str:
    digest = hashlib.sha1()
    size = path.stat().st_size
    digest.update(f"blob {size}\0".encode("ascii"))
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path}: expected a JSON object")
    return value


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    for line_number, line in enumerate(
        path.read_text(encoding="utf-8").splitlines(), 1
    ):
        if not line.strip():
            continue
        value = json.loads(line)
        if not isinstance(value, dict):
            raise ValueError(f"{path}:{line_number}: expected a JSON object")
        rows.append(value)
    return rows


def require_zero(value: dict[str, Any], fields: tuple[str, ...], label: str) -> None:
    for field in fields:
        if field not in value or float(value[field]) != 0.0:
            raise ValueError(f"{label} must remain zero-hour: {field}")


def audit(
    inventory_path: Path,
    retrieval_manifest_path: Path,
    retrieval_summary_path: Path,
    source_card_path: Path,
    parent_registry_path: Path,
    parent_audit_path: Path,
    repo_id: str,
    revision: str,
    parent_repo_id: str,
    declared_rows: int,
    declared_hours: float,
    expected_license: str,
    required_card_text: list[str],
) -> dict[str, Any]:
    if repo_id == parent_repo_id:
        raise ValueError("child and parent repository IDs must differ")
    if declared_rows <= 0 or declared_hours <= 0.0:
        raise ValueError("declared rows and hours must be positive")
    if not required_card_text or any(not text for text in required_card_text):
        raise ValueError("required card text must be nonempty")

    inventory = load_json(inventory_path)
    retrieval = load_json(retrieval_summary_path)
    retrieval_rows = load_jsonl(retrieval_manifest_path)
    registry = load_json(parent_registry_path)
    parent_audit = load_json(parent_audit_path)
    card_text = source_card_path.read_text(encoding="utf-8")

    if inventory.get("status") != "verified":
        raise ValueError("child repository inventory is not verified")
    if inventory.get("repo_id") != repo_id:
        raise ValueError("child repository inventory ID mismatch")
    if (
        inventory.get("requested_revision") != revision
        or inventory.get("resolved_revision") != revision
    ):
        raise ValueError("child repository inventory revision mismatch")
    if inventory.get("payload_retrieval_status") != "not_retrieved":
        raise ValueError("child inventory unexpectedly reports payload retrieval")
    if expected_license not in (inventory.get("license_tags") or []):
        raise ValueError("child repository expected license tag is missing")
    support_files = inventory.get("support_files")
    if not isinstance(support_files, list) or len(support_files) != 1:
        raise ValueError("child inventory must contain one support file")
    support = support_files[0]
    if support.get("path") != "README.md":
        raise ValueError("child support file is not README.md")

    if retrieval.get("status") != "verified":
        raise ValueError("child support retrieval is not verified")
    if retrieval.get("repo_id") != repo_id or retrieval.get("revision") != revision:
        raise ValueError("child support retrieval identity mismatch")
    if (
        retrieval.get("credential_mode") != "public_unauthenticated"
        or retrieval.get("credential_value_recorded") is not False
    ):
        raise ValueError("child support retrieval credential contract mismatch")
    if retrieval.get("inventory_sha256") != sha256_file(inventory_path):
        raise ValueError("child support retrieval inventory hash mismatch")
    if retrieval.get("manifest_sha256") != sha256_file(retrieval_manifest_path):
        raise ValueError("child support retrieval manifest hash mismatch")
    if retrieval.get("files") != 1 or len(retrieval_rows) != 1:
        raise ValueError("child support retrieval must contain one file")
    retrieval_row = retrieval_rows[0]
    if (
        retrieval_row.get("source_path") != "README.md"
        or retrieval_row.get("status") != "verified"
    ):
        raise ValueError("child README retrieval row is not verified")
    card_blob = git_blob_sha1(source_card_path)
    card_sha256 = sha256_file(source_card_path)
    if source_card_path.stat().st_size != int(support.get("size") or -1):
        raise ValueError("child source card size mismatch")
    if card_blob != support.get("blob_id") or card_blob != retrieval_row.get(
        "expected_git_blob_sha1"
    ):
        raise ValueError("child source card Git blob mismatch")
    if card_sha256 != retrieval_row.get("sha256"):
        raise ValueError("child source card SHA-256 mismatch")
    missing_text = [text for text in required_card_text if text not in card_text]
    if missing_text:
        raise ValueError(f"child source card is missing declarations: {missing_text}")
    if parent_repo_id not in card_text:
        raise ValueError("child source card does not name the parent repository")

    if registry.get("status") != "verified_revision_bound_zero_hour_registry":
        raise ValueError("parent registry is not verified")
    require_zero(
        registry,
        ("candidate_audio_hours", "counted_hours", "final_accepted_hours"),
        "parent registry",
    )
    registry_sources = registry.get("sources")
    if not isinstance(registry_sources, list):
        raise ValueError("parent registry sources are missing")
    parent_rows = [
        row for row in registry_sources if row.get("repo_id") == parent_repo_id
    ]
    if len(parent_rows) != 1:
        raise ValueError("parent repository does not resolve uniquely in registry")
    parent = parent_rows[0]
    if parent.get("rights_status") != "unknown_do_not_train":
        raise ValueError("parent registry rights state is not fail closed")
    if parent.get("member_audit_sha256") != sha256_file(parent_audit_path):
        raise ValueError("parent registry does not bind the supplied parent audit")

    if parent_audit.get("status") != "blocked_original_recording_provenance_missing":
        raise ValueError("parent source audit status changed")
    if parent_audit.get("repo_id") != parent_repo_id or parent_audit.get(
        "revision"
    ) != parent.get("revision"):
        raise ValueError("parent source audit identity mismatch")
    if (
        parent_audit.get("original_recording_source_status") != "absent"
        or parent_audit.get("original_recording_rights_status") != "absent"
        or parent_audit.get("payload_retrieval_status") != "not_retrieved"
    ):
        raise ValueError("parent provenance or rights evidence is not fail closed")
    require_zero(
        parent_audit,
        ("candidate_audio_hours", "counted_hours", "final_accepted_hours"),
        "parent source audit",
    )

    return {
        "audit_version": AUDIT_VERSION,
        "status": "blocked_declared_child_of_rights_unresolved_parent",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "repo_id": repo_id,
        "revision": revision,
        "repository_inventory": str(inventory_path.resolve()),
        "repository_inventory_sha256": sha256_file(inventory_path),
        "repository_files": inventory.get("repository_files"),
        "repository_bytes": inventory.get("repository_bytes"),
        "source_card": str(source_card_path.resolve()),
        "source_card_sha256": card_sha256,
        "source_card_git_blob_sha1": card_blob,
        "source_card_declared_license": expected_license,
        "source_card_declared_rows": declared_rows,
        "source_card_declared_hours": declared_hours,
        "source_card_required_declarations": required_card_text,
        "declared_parent_repo_id": parent_repo_id,
        "declared_parent_revision": parent.get("revision"),
        "declared_parent_relationship_status": "card_declared_not_payload_verified",
        "parent_registry": str(parent_registry_path.resolve()),
        "parent_registry_sha256": sha256_file(parent_registry_path),
        "parent_decision_status": parent.get("decision_status"),
        "parent_rights_status": parent.get("rights_status"),
        "parent_source_audit": str(parent_audit_path.resolve()),
        "parent_source_audit_sha256": sha256_file(parent_audit_path),
        "parent_original_recording_source_status": "absent",
        "parent_original_recording_rights_status": "absent",
        "child_license_scope_status": "declared_tag_does_not_cure_parent_rights_gap",
        "payload_retrieval_status": "not_retrieved",
        "payload_identity_status": "not_compared",
        "prior_disjoint_status": "not_established",
        "payload_download_decision": "hold_pending_parent_provenance_rights_and_overlap",
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "A child card declaration does not prove payload identity or grant rights that "
            "are absent from its named parent. The child remains zero-hour until parent "
            "provenance, rights, overlap, quality, and review gates are independently closed."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--retrieval-manifest", type=Path, required=True)
    parser.add_argument("--retrieval-summary", type=Path, required=True)
    parser.add_argument("--source-card", type=Path, required=True)
    parser.add_argument("--parent-registry", type=Path, required=True)
    parser.add_argument("--parent-audit", type=Path, required=True)
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--parent-repo-id", required=True)
    parser.add_argument("--declared-rows", type=int, required=True)
    parser.add_argument("--declared-hours", type=float, required=True)
    parser.add_argument("--expected-license", required=True)
    parser.add_argument("--required-card-text", action="append", default=[])
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(
        args.inventory,
        args.retrieval_manifest,
        args.retrieval_summary,
        args.source_card,
        args.parent_registry,
        args.parent_audit,
        args.repo_id,
        args.revision,
        args.parent_repo_id,
        args.declared_rows,
        args.declared_hours,
        args.expected_license,
        args.required_card_text,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
