#!/usr/bin/env python3
"""Audit a pinned HF card containing only an unresolved license placeholder."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDITOR_VERSION = "hf_empty_source_card_auditor_v1"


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
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        value = json.loads(line)
        if not isinstance(value, dict):
            raise ValueError(f"{path}:{line_number}: expected a JSON object")
        rows.append(value)
    return rows


def split_front_matter(text: str) -> tuple[list[str], str]:
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        raise ValueError("source card has no YAML front matter")
    for index, line in enumerate(lines[1:], 1):
        if line.strip() == "---":
            front_matter = [value.strip() for value in lines[1:index] if value.strip()]
            return front_matter, "".join(lines[index + 1 :])
    raise ValueError("source card front matter is not closed")


def audit(
    inventory_path: Path,
    retrieval_manifest_path: Path,
    retrieval_summary_path: Path,
    source_card_path: Path,
    repo_id: str,
    revision: str,
    expected_license: str,
    output: Path,
) -> dict[str, Any]:
    if not expected_license or any(char.isspace() for char in expected_license):
        raise ValueError("expected license must be a nonempty scalar")
    inventory = load_json(inventory_path)
    retrieval_summary = load_json(retrieval_summary_path)
    retrieval_rows = load_jsonl(retrieval_manifest_path)

    if inventory.get("status") != "verified":
        raise ValueError("repository inventory is not verified")
    if inventory.get("repo_id") != repo_id:
        raise ValueError("repository inventory repo ID mismatch")
    if inventory.get("requested_revision") != revision or inventory.get(
        "resolved_revision"
    ) != revision:
        raise ValueError("repository inventory revision mismatch")
    if inventory.get("payload_retrieval_status") != "not_retrieved":
        raise ValueError("repository inventory unexpectedly reports payload retrieval")
    if inventory.get("license_tags") != [expected_license]:
        raise ValueError("repository license tag mismatch")
    support_files = inventory.get("support_files")
    if not isinstance(support_files, list) or len(support_files) != 1:
        raise ValueError("inventory must contain exactly one support file")
    support = support_files[0]
    if support.get("path") != "README.md":
        raise ValueError("inventory support file is not README.md")

    if retrieval_summary.get("status") != "verified":
        raise ValueError("support retrieval summary is not verified")
    if retrieval_summary.get("repo_id") != repo_id or retrieval_summary.get(
        "revision"
    ) != revision:
        raise ValueError("support retrieval identity mismatch")
    if retrieval_summary.get("credential_mode") != "public_unauthenticated" or retrieval_summary.get(
        "credential_value_recorded"
    ) is not False:
        raise ValueError("support retrieval credential contract mismatch")
    if retrieval_summary.get("inventory_sha256") != sha256_file(inventory_path):
        raise ValueError("support retrieval does not pin the supplied inventory")
    if retrieval_summary.get("manifest_sha256") != sha256_file(retrieval_manifest_path):
        raise ValueError("support retrieval summary manifest hash mismatch")
    if retrieval_summary.get("files") != 1 or len(retrieval_rows) != 1:
        raise ValueError("support retrieval must contain exactly one file")

    retrieval = retrieval_rows[0]
    if retrieval.get("source_path") != "README.md" or retrieval.get("status") != "verified":
        raise ValueError("support retrieval row is not a verified README.md")
    card_sha256 = sha256_file(source_card_path)
    card_blob = git_blob_sha1(source_card_path)
    if source_card_path.stat().st_size != int(support.get("size") or -1):
        raise ValueError("source card byte size does not match inventory")
    if card_blob != support.get("blob_id") or card_blob != retrieval.get(
        "expected_git_blob_sha1"
    ):
        raise ValueError("source card Git blob does not match inventory and retrieval")
    if card_sha256 != retrieval.get("sha256"):
        raise ValueError("source card SHA-256 does not match retrieval")

    front_matter, body = split_front_matter(source_card_path.read_text(encoding="utf-8"))
    if front_matter != [f"license: {expected_license}"]:
        raise ValueError("source card contains metadata beyond the expected license placeholder")
    if body.strip():
        raise ValueError("source card has a nonempty provenance body")

    result = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "blocked_original_recording_provenance_missing",
        "auditor_version": AUDITOR_VERSION,
        "repo_id": repo_id,
        "revision": revision,
        "repository_inventory": str(inventory_path.resolve()),
        "repository_inventory_sha256": sha256_file(inventory_path),
        "repository_files": inventory.get("repository_files"),
        "repository_bytes": inventory.get("repository_bytes"),
        "payload_retrieval_status": "not_retrieved",
        "support_retrieval_manifest": str(retrieval_manifest_path.resolve()),
        "support_retrieval_manifest_sha256": sha256_file(retrieval_manifest_path),
        "support_retrieval_summary": str(retrieval_summary_path.resolve()),
        "support_retrieval_summary_sha256": sha256_file(retrieval_summary_path),
        "source_card": str(source_card_path.resolve()),
        "source_card_sha256": card_sha256,
        "source_card_git_blob_sha1": card_blob,
        "source_card_body_nonwhitespace_bytes": 0,
        "repository_license_tag": expected_license,
        "source_card_license": expected_license,
        "license_evidence_status": "unresolved_placeholder",
        "original_recording_source_status": "absent",
        "original_recording_rights_status": "absent",
        "speaker_provenance_status": "absent",
        "upstream_overlap_status": "unknown",
        "payload_download_decision": "hold_pending_source_and_rights_evidence",
        "candidate_audio_hours": 0.0,
        "prior_disjoint_additive_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "An unresolved license placeholder does not establish source provenance, "
            "original-recording rights, duration, speaker identity, overlap, quality, or "
            "acceptance. The payload remains unrequested and all corpus-hour totals remain zero."
        ),
    }
    write_json_atomic(output, result)
    return result


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--retrieval-manifest", type=Path, required=True)
    parser.add_argument("--retrieval-summary", type=Path, required=True)
    parser.add_argument("--source-card", type=Path, required=True)
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--expected-license", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(
        args.inventory,
        args.retrieval_manifest,
        args.retrieval_summary,
        args.source_card,
        args.repo_id,
        args.revision,
        args.expected_license,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
