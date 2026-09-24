#!/usr/bin/env python3
"""Audit a revision-pinned HF repository with a missing or empty source card."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDIT_VERSION = "hf_missing_or_empty_source_card_auditor_v1"
CREDENTIAL_MODES = {"cached_token", "public_unauthenticated"}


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
    digest.update(path.read_bytes())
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


def validate_empty_card_retrieval(
    inventory_path: Path,
    inventory: dict[str, Any],
    manifest_path: Path,
    summary_path: Path,
    card_path: Path,
    repo_id: str,
    revision: str,
    credential_mode: str,
    expected_problems: list[str],
) -> dict[str, Any]:
    support_files = inventory.get("support_files")
    if not isinstance(support_files, list) or len(support_files) != 1:
        raise ValueError("empty-card inventory must contain one support file")
    support = support_files[0]
    if support.get("path") != "README.md" or support.get("size") != 0:
        raise ValueError("empty-card inventory does not contain a zero-byte README.md")
    summary = load_json(summary_path)
    rows = load_jsonl(manifest_path)
    if summary.get("status") != "verified":
        raise ValueError("empty-card retrieval summary is not verified")
    if summary.get("repo_id") != repo_id or summary.get("revision") != revision:
        raise ValueError("empty-card retrieval identity mismatch")
    if summary.get("credential_mode") != credential_mode or summary.get(
        "credential_value_recorded"
    ) is not False:
        raise ValueError("empty-card retrieval credential contract mismatch")
    if summary.get("inventory_sha256") != sha256_file(inventory_path):
        raise ValueError("empty-card retrieval does not bind inventory")
    if summary.get("manifest_sha256") != sha256_file(manifest_path):
        raise ValueError("empty-card retrieval does not bind manifest")
    if sorted(summary.get("inventory_problems") or []) != sorted(expected_problems):
        raise ValueError("empty-card retrieval inventory problems mismatch")
    if sorted(summary.get("allowed_inventory_problems") or []) != sorted(expected_problems):
        raise ValueError("empty-card retrieval allowed problems mismatch")
    if summary.get("files") != 1 or summary.get("selected_source_paths") != ["README.md"]:
        raise ValueError("empty-card retrieval scope mismatch")
    if len(rows) != 1:
        raise ValueError("empty-card retrieval manifest must contain one row")
    row = rows[0]
    if row.get("source_path") != "README.md" or row.get("status") != "verified":
        raise ValueError("empty-card retrieval row mismatch")
    if row.get("credential_mode") != credential_mode or row.get(
        "credential_value_recorded"
    ) is not False:
        raise ValueError("empty-card retrieval row credential contract mismatch")
    if not card_path.is_file() or card_path.stat().st_size != 0:
        raise ValueError("retrieved source card is not empty")
    card_sha256 = sha256_file(card_path)
    card_blob = git_blob_sha1(card_path)
    if row.get("sha256") != card_sha256:
        raise ValueError("empty-card retrieval SHA-256 mismatch")
    if row.get("expected_git_blob_sha1") != support.get("blob_id") or card_blob != support.get(
        "blob_id"
    ):
        raise ValueError("empty-card Git blob mismatch")
    return {
        "path": str(card_path.resolve()),
        "sha256": card_sha256,
        "manifest_sha256": sha256_file(manifest_path),
        "summary_sha256": sha256_file(summary_path),
    }


def audit(
    inventory_path: Path,
    repo_id: str,
    revision: str,
    card_state: str,
    credential_mode: str,
    expected_problems: list[str],
    retrieval_manifest_path: Path | None = None,
    retrieval_summary_path: Path | None = None,
    source_card_path: Path | None = None,
) -> dict[str, Any]:
    if card_state not in {"missing", "empty"}:
        raise ValueError("unsupported source-card state")
    if credential_mode not in CREDENTIAL_MODES:
        raise ValueError("unsupported credential mode")
    if not expected_problems or len(expected_problems) != len(set(expected_problems)):
        raise ValueError("expected inventory problems must be nonempty and unique")

    inventory = load_json(inventory_path)
    if inventory.get("status") != "blocked":
        raise ValueError("repository inventory is not blocked")
    if inventory.get("repo_id") != repo_id:
        raise ValueError("repository inventory repo ID mismatch")
    if inventory.get("requested_revision") != revision or inventory.get(
        "resolved_revision"
    ) != revision:
        raise ValueError("repository inventory revision mismatch")
    if sorted(inventory.get("problems") or []) != sorted(expected_problems):
        raise ValueError("repository inventory problems mismatch")
    if inventory.get("credential_mode") != credential_mode or inventory.get(
        "credential_value_recorded"
    ) is not False:
        raise ValueError("repository inventory credential contract mismatch")
    if inventory.get("license_tags") != []:
        raise ValueError("repository inventory unexpectedly has license tags")
    if inventory.get("audio_file_count") != 0 or inventory.get("audio_files") != []:
        raise ValueError("repository inventory contains standalone audio files")
    if inventory.get("payload_retrieval_status") != "not_retrieved":
        raise ValueError("repository inventory payload state changed")

    retrieval_values = (retrieval_manifest_path, retrieval_summary_path, source_card_path)
    card_evidence = None
    if card_state == "missing":
        if inventory.get("support_files") != []:
            raise ValueError("missing-card inventory unexpectedly contains a support file")
        if any(value is not None for value in retrieval_values):
            raise ValueError("missing-card audit cannot accept retrieval inputs")
    else:
        if not all(value is not None for value in retrieval_values):
            raise ValueError("empty-card retrieval inputs are required")
        assert retrieval_manifest_path is not None
        assert retrieval_summary_path is not None
        assert source_card_path is not None
        card_evidence = validate_empty_card_retrieval(
            inventory_path,
            inventory,
            retrieval_manifest_path,
            retrieval_summary_path,
            source_card_path,
            repo_id,
            revision,
            credential_mode,
            expected_problems,
        )

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "blocked_source_card_and_recording_provenance_missing",
        "auditor_version": AUDIT_VERSION,
        "repo_id": repo_id,
        "revision": revision,
        "repository_inventory": str(inventory_path.resolve()),
        "repository_inventory_sha256": sha256_file(inventory_path),
        "repository_files": inventory.get("repository_files"),
        "repository_bytes": inventory.get("repository_bytes"),
        "repository_inventory_problems": sorted(expected_problems),
        "credential_mode": credential_mode,
        "credential_value_recorded": False,
        "source_card_state": card_state,
        "source_card_evidence": card_evidence,
        "repository_license_tag_status": "absent",
        "standalone_audio_file_count": 0,
        "payload_retrieval_status": "not_retrieved",
        "original_recording_source_status": "absent",
        "original_recording_rights_status": "absent",
        "speaker_provenance_status": "absent",
        "upstream_overlap_status": "unknown",
        "candidate_audio_hours": 0.0,
        "prior_disjoint_additive_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "A missing or empty pinned source card does not establish recording provenance, "
            "rights, duration, speaker identity, overlap, quality, or acceptance. The payload "
            "remains unrequested and all corpus-hour totals remain zero."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--card-state", choices=("missing", "empty"), required=True)
    parser.add_argument("--credential-mode", choices=tuple(sorted(CREDENTIAL_MODES)), required=True)
    parser.add_argument("--expected-inventory-problem", action="append", default=[])
    parser.add_argument("--retrieval-manifest", type=Path)
    parser.add_argument("--retrieval-summary", type=Path)
    parser.add_argument("--source-card", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = audit(
        args.inventory,
        args.repo_id,
        args.revision,
        args.card_state,
        args.credential_mode,
        args.expected_inventory_problem,
        args.retrieval_manifest,
        args.retrieval_summary,
        args.source_card,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
