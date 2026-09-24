#!/usr/bin/env python3
"""Aggregate a complete family of pinned, provenance-blocked HF card audits."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDIT_VERSION = "hf_minimal_card_family_auditor_v1"
EXPECTED_STATUS = "blocked_original_recording_provenance_missing"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def audit(
    audit_paths: list[Path],
    expected_repo_ids: list[str],
    output: Path,
) -> dict[str, Any]:
    if len(audit_paths) < 2:
        raise ValueError("at least two family audits are required")
    if len(expected_repo_ids) != len(set(expected_repo_ids)):
        raise ValueError("expected repository IDs are not unique")
    if len(audit_paths) != len(expected_repo_ids):
        raise ValueError("audit and expected repository counts differ")

    members: list[dict[str, Any]] = []
    seen_repo_ids: set[str] = set()
    for path in audit_paths:
        value = json.loads(path.read_text(encoding="utf-8"))
        repo_id = str(value.get("repo_id") or "")
        if not repo_id or repo_id in seen_repo_ids:
            raise ValueError(f"missing or duplicate repository ID: {path}")
        seen_repo_ids.add(repo_id)
        if value.get("status") != EXPECTED_STATUS:
            raise ValueError(f"member is not provenance-blocked: {repo_id}")
        if value.get("source_card_body_nonwhitespace_bytes") != 0:
            raise ValueError(f"member source card has an unreviewed body: {repo_id}")
        if value.get("payload_retrieval_status") != "not_retrieved":
            raise ValueError(f"member payload retrieval state changed: {repo_id}")
        if value.get("original_recording_source_status") != "absent":
            raise ValueError(f"member source provenance state changed: {repo_id}")
        if value.get("original_recording_rights_status") != "absent":
            raise ValueError(f"member recording rights state changed: {repo_id}")
        for field in (
            "candidate_audio_hours",
            "prior_disjoint_additive_hours",
            "counted_hours",
            "final_accepted_hours",
        ):
            if value.get(field) != 0.0:
                raise ValueError(f"member {field} is not zero: {repo_id}")
        members.append(
            {
                "repo_id": repo_id,
                "revision": value.get("revision"),
                "repository_bytes": int(value.get("repository_bytes") or 0),
                "repository_files": int(value.get("repository_files") or 0),
                "declared_rows": int(value.get("source_card_declared_rows") or 0),
                "audit": str(path.resolve()),
                "audit_sha256": sha256_file(path),
                "inventory_sha256": value.get("repository_inventory_sha256"),
                "source_card_sha256": value.get("source_card_sha256"),
            }
        )

    expected = set(expected_repo_ids)
    if seen_repo_ids != expected:
        raise ValueError(
            "family repository set mismatch: "
            f"missing={sorted(expected - seen_repo_ids)} "
            f"unexpected={sorted(seen_repo_ids - expected)}"
        )
    members.sort(key=lambda row: row["repo_id"])
    result = {
        "status": "verified_family_provenance_blocked",
        "audit_version": AUDIT_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "member_count": len(members),
        "members": members,
        "repository_bytes": sum(row["repository_bytes"] for row in members),
        "repository_files": sum(row["repository_files"] for row in members),
        "declared_rows": sum(row["declared_rows"] for row in members),
        "payload_retrieval_status": "not_retrieved",
        "prior_disjoint_additive_hours": 0.0,
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "Every expected family member has a pinned schema-only card with no original "
            "recording source or rights evidence. Repository names are not provenance. "
            "The family remains at zero hours and no payload is requested."
        ),
    }
    write_json_atomic(output, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--audit", type=Path, action="append", required=True)
    parser.add_argument("--expected-repo-id", action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(args.audit, args.expected_repo_id, args.output)
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
