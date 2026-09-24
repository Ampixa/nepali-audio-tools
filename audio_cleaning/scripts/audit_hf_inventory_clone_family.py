#!/usr/bin/env python3
"""Verify exact LFS payload identity across provenance-blocked HF repositories."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDIT_VERSION = "hf_inventory_clone_family_auditor_v1"
MEMBER_STATUS = "blocked_original_recording_provenance_missing"
ZERO_HOUR_FIELDS = (
    "candidate_audio_hours",
    "prior_disjoint_additive_hours",
    "counted_hours",
    "final_accepted_hours",
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path}: expected a JSON object")
    return value


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def payload_signature(inventory: dict[str, Any], repo_id: str) -> list[tuple[str, int, str]]:
    files = inventory.get("files")
    if not isinstance(files, list):
        raise ValueError(f"inventory files are missing: {repo_id}")
    signature: list[tuple[str, int, str]] = []
    for entry in files:
        if not isinstance(entry, dict):
            raise ValueError(f"inventory file entry is invalid: {repo_id}")
        lfs_sha256 = entry.get("lfs_sha256")
        if lfs_sha256 is None:
            continue
        path = str(entry.get("path") or "")
        size = int(entry.get("size") or 0)
        if not path or size <= 0:
            raise ValueError(f"LFS payload path or size is invalid: {repo_id}")
        if (
            not isinstance(lfs_sha256, str)
            or len(lfs_sha256) != 64
            or any(character not in "0123456789abcdef" for character in lfs_sha256)
        ):
            raise ValueError(f"LFS payload digest is invalid: {repo_id}")
        signature.append((path, size, lfs_sha256))
    if not signature:
        raise ValueError(f"inventory has no LFS payload: {repo_id}")
    if len(signature) != len({row[0] for row in signature}):
        raise ValueError(f"inventory has duplicate LFS payload paths: {repo_id}")
    return sorted(signature)


def audit(
    inventory_paths: list[Path],
    member_audit_paths: list[Path],
    expected_repo_ids: list[str],
    output: Path,
) -> dict[str, Any]:
    if len(expected_repo_ids) < 2:
        raise ValueError("at least two expected repositories are required")
    if len(expected_repo_ids) != len(set(expected_repo_ids)):
        raise ValueError("expected repository IDs are not unique")
    if len(inventory_paths) != len(expected_repo_ids):
        raise ValueError("inventory and expected repository counts differ")
    if len(member_audit_paths) != len(expected_repo_ids):
        raise ValueError("member audit and expected repository counts differ")

    expected = set(expected_repo_ids)
    inventories: dict[str, tuple[Path, dict[str, Any], list[tuple[str, int, str]]]] = {}
    for path in inventory_paths:
        value = load_json(path)
        repo_id = str(value.get("repo_id") or "")
        if repo_id not in expected or repo_id in inventories:
            raise ValueError(f"unexpected or duplicate inventory repository ID: {repo_id}")
        if value.get("status") != "verified":
            raise ValueError(f"inventory is not verified: {repo_id}")
        revision = value.get("resolved_revision")
        if not revision or value.get("requested_revision") != revision:
            raise ValueError(f"inventory revision is not pinned: {repo_id}")
        if value.get("payload_retrieval_status") != "not_retrieved":
            raise ValueError(f"inventory payload retrieval state changed: {repo_id}")
        inventories[repo_id] = (path, value, payload_signature(value, repo_id))
    if set(inventories) != expected:
        raise ValueError("inventory repository set mismatch")

    audits: dict[str, tuple[Path, dict[str, Any]]] = {}
    for path in member_audit_paths:
        value = load_json(path)
        repo_id = str(value.get("repo_id") or "")
        if repo_id not in expected or repo_id in audits:
            raise ValueError(f"unexpected or duplicate member audit repository ID: {repo_id}")
        if value.get("status") != MEMBER_STATUS:
            raise ValueError(f"member is not provenance-blocked: {repo_id}")
        if value.get("payload_retrieval_status") != "not_retrieved":
            raise ValueError(f"member payload retrieval state changed: {repo_id}")
        if value.get("original_recording_source_status") != "absent":
            raise ValueError(f"member source provenance state changed: {repo_id}")
        if value.get("original_recording_rights_status") != "absent":
            raise ValueError(f"member recording rights state changed: {repo_id}")
        for field in ZERO_HOUR_FIELDS:
            if value.get(field) != 0.0:
                raise ValueError(f"member {field} is not zero: {repo_id}")
        inventory_path, inventory, _ = inventories[repo_id]
        if value.get("revision") != inventory.get("resolved_revision"):
            raise ValueError(f"member audit revision does not match inventory: {repo_id}")
        if value.get("repository_inventory_sha256") != sha256_file(inventory_path):
            raise ValueError(f"member audit does not bind inventory: {repo_id}")
        audits[repo_id] = (path, value)
    if set(audits) != expected:
        raise ValueError("member audit repository set mismatch")

    first_repo = expected_repo_ids[0]
    canonical_signature = inventories[first_repo][2]
    for repo_id in expected_repo_ids[1:]:
        if inventories[repo_id][2] != canonical_signature:
            raise ValueError(f"LFS payload signature differs: {repo_id}")

    payload_bytes = sum(row[1] for row in canonical_signature)
    members = []
    for repo_id in sorted(expected):
        inventory_path, inventory, _ = inventories[repo_id]
        audit_path, member_audit = audits[repo_id]
        members.append(
            {
                "repo_id": repo_id,
                "revision": inventory["resolved_revision"],
                "repository_bytes": inventory.get("repository_bytes"),
                "repository_files": inventory.get("repository_files"),
                "inventory": str(inventory_path.resolve()),
                "inventory_sha256": sha256_file(inventory_path),
                "member_audit": str(audit_path.resolve()),
                "member_audit_sha256": sha256_file(audit_path),
                "source_card_sha256": member_audit.get("source_card_sha256"),
            }
        )

    result = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "verified_exact_lfs_payload_clone_provenance_blocked",
        "audit_version": AUDIT_VERSION,
        "member_count": len(members),
        "members": members,
        "payload_file_count_per_member": len(canonical_signature),
        "exact_unique_payload_bytes": payload_bytes,
        "summed_member_payload_bytes": payload_bytes * len(members),
        "duplicate_payload_bytes_if_summed": payload_bytes * (len(members) - 1),
        "source_cards_exactly_identical": len(
            {member["source_card_sha256"] for member in members}
        )
        == 1,
        "payload_retrieval_status": "not_retrieved",
        "candidate_audio_hours": 0.0,
        "prior_disjoint_additive_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "Exact path, size, and LFS SHA-256 identity proves that the repositories "
            "contain the same payload, not additive corpora. Their pinned cards also lack "
            "original recording source and rights evidence, so no payload is requested and "
            "all corpus-hour totals remain zero."
        ),
    }
    write_json_atomic(output, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--inventory", type=Path, action="append", required=True)
    parser.add_argument("--member-audit", type=Path, action="append", required=True)
    parser.add_argument("--expected-repo-id", action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(
        args.inventory,
        args.member_audit,
        args.expected_repo_id,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
