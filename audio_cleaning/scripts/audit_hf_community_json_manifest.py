#!/usr/bin/env python3
"""Audit community-contributed HF audio with one JSON record per WAV."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDIT_VERSION = "hf_community_json_manifest_audit_v1"
REQUIRED_METADATA_FIELDS = {
    "id",
    "hf_audio_path",
    "text",
    "gender",
    "age_group",
    "ethnicity",
    "last_name",
    "region",
    "emotion",
    "recording_type",
    "timestamp",
}
SENSITIVE_PROFILE_FIELDS = {"gender", "age_group", "ethnicity", "last_name", "region"}
RIGHTS_FIELD_RE = re.compile(r"consent|release|license|terms", re.IGNORECASE)
VERSIONED_APACHE_RE = re.compile(r"apache(?:[- ]license)?[- ]?2(?:\.0)?", re.IGNORECASE)
UNVERSIONED_APACHE_RE = re.compile(r"\*\*license:\*\*\s*apache\s*$", re.IGNORECASE | re.MULTILINE)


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


def load_discovery_row(path: Path, repo_id: str) -> dict[str, Any]:
    matches = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        value = json.loads(line)
        if not isinstance(value, dict):
            raise ValueError(f"{path}:{line_number}: expected a JSON object")
        if str(value.get("repo_id") or "").casefold() == repo_id.casefold():
            matches.append(value)
    if len(matches) != 1:
        raise ValueError(f"expected exactly one discovery row for {repo_id}")
    return matches[0]


def validate_retrieval(
    summary_path: Path,
    payload_path: Path,
    repo_id: str,
    revision: str,
    source_path: str,
) -> dict[str, Any]:
    summary = load_json(summary_path)
    if summary.get("status") != "verified_revision_bound_retrieval":
        raise ValueError(f"{source_path}: retrieval is not verified")
    if summary.get("repo_id") != repo_id or summary.get("revision") != revision:
        raise ValueError(f"{source_path}: retrieval identity mismatch")
    if summary.get("source_path") != source_path:
        raise ValueError(f"{source_path}: retrieval source path mismatch")
    if summary.get("credential_mode") != "public_unauthenticated":
        raise ValueError(f"{source_path}: retrieval is not public unauthenticated")
    if summary.get("credential_value_recorded") is not False:
        raise ValueError(f"{source_path}: retrieval records a credential value")
    if int(summary.get("bytes") or -1) != payload_path.stat().st_size:
        raise ValueError(f"{source_path}: retrieval byte count mismatch")
    if summary.get("sha256") != sha256_file(payload_path):
        raise ValueError(f"{source_path}: retrieval SHA-256 mismatch")
    headers = summary.get("response_headers") or {}
    if headers.get("x_repo_commit") != revision:
        raise ValueError(f"{source_path}: response does not confirm the requested commit")
    return summary


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def audit(
    discovery_path: Path,
    repository_info_path: Path,
    source_card_summary_path: Path,
    source_card_path: Path,
    metadata_root: Path,
    metadata_summary_root: Path,
    repo_id: str,
    revision: str,
    expected_rows: int,
    output: Path,
) -> dict[str, Any]:
    if expected_rows <= 0:
        raise ValueError("expected rows must be positive")
    discovery = load_discovery_row(discovery_path, repo_id)
    if discovery.get("revision") != revision:
        raise ValueError("discovery revision mismatch")
    if discovery.get("declared_license") is not None:
        raise ValueError("discovery unexpectedly declares a license")

    repository_info = load_json(repository_info_path)
    if repository_info.get("id") != repo_id or repository_info.get("sha") != revision:
        raise ValueError("repository metadata identity or revision mismatch")
    if repository_info.get("private") is not False or repository_info.get("gated") is not False:
        raise ValueError("repository is not public and ungated")
    tags = repository_info.get("tags") or []
    card_data = repository_info.get("cardData") or {}
    if any(str(tag).startswith("license:") for tag in tags) or card_data.get("license"):
        raise ValueError("repository metadata unexpectedly declares a license")

    siblings = repository_info.get("siblings")
    if not isinstance(siblings, list) or not siblings:
        raise ValueError("repository metadata has no file inventory")
    by_path = {str(row.get("rfilename") or ""): row for row in siblings}
    if "" in by_path or len(by_path) != len(siblings):
        raise ValueError("repository file inventory has missing or duplicate paths")
    repository_files = len(siblings)
    repository_bytes = sum(int(row.get("size") or 0) for row in siblings)
    if repository_files != int(discovery.get("repository_files") or 0):
        raise ValueError("repository file count does not match discovery")
    if repository_bytes != int(discovery.get("repository_bytes") or 0):
        raise ValueError("repository byte count does not match discovery")

    audio_entries = {
        Path(path).stem: row for path, row in by_path.items() if path.startswith("audio/") and path.endswith(".wav")
    }
    metadata_entries = {
        Path(path).stem: row
        for path, row in by_path.items()
        if path.startswith("metadata_entries/") and path.endswith(".json")
    }
    if len(audio_entries) != expected_rows or len(metadata_entries) != expected_rows:
        raise ValueError("repository audio or metadata count mismatch")
    if set(audio_entries) != set(metadata_entries):
        raise ValueError("repository audio and metadata stems do not align")
    for row in audio_entries.values():
        lfs = row.get("lfs") or {}
        if int(row.get("size") or 0) <= 0 or len(str(lfs.get("sha256") or "")) != 64:
            raise ValueError("repository WAV metadata is incomplete")

    validate_retrieval(
        source_card_summary_path, source_card_path, repo_id, revision, "README.md"
    )
    readme_inventory = by_path.get("README.md") or {}
    if source_card_path.stat().st_size != int(readme_inventory.get("size") or -1):
        raise ValueError("source card size does not match repository inventory")
    if git_blob_sha1(source_card_path) != readme_inventory.get("blobId"):
        raise ValueError("source card Git blob does not match repository inventory")
    source_card = source_card_path.read_text(encoding="utf-8")
    if not UNVERSIONED_APACHE_RE.search(source_card):
        raise ValueError("source card does not contain the expected unversioned Apache claim")
    if VERSIONED_APACHE_RE.search(source_card):
        raise ValueError("source card contains a versioned Apache license claim requiring separate audit")
    if "https://huggingface.co/spaces/darvilab/Nepali-ASR-Open-Data-Collection" not in source_card:
        raise ValueError("source card does not identify the claimed collection application")

    actual_metadata_files = sorted(metadata_root.glob("*.json"))
    expected_metadata_paths = {
        metadata_root / f"{record_id}.json" for record_id in metadata_entries
    }
    if set(actual_metadata_files) != expected_metadata_paths:
        raise ValueError("retrieved metadata file set does not match repository inventory")

    evidence_rows = []
    recording_types: Counter[str] = Counter()
    sensitive_profile_rows = 0
    rights_field_rows = 0
    for path in actual_metadata_files:
        record_id = path.stem
        source_path = f"metadata_entries/{record_id}.json"
        summary_path = metadata_summary_root / f"metadata_{record_id}_summary.json"
        validate_retrieval(summary_path, path, repo_id, revision, source_path)
        inventory = metadata_entries[record_id]
        if path.stat().st_size != int(inventory.get("size") or -1):
            raise ValueError(f"{source_path}: size does not match repository inventory")
        if git_blob_sha1(path) != inventory.get("blobId"):
            raise ValueError(f"{source_path}: Git blob does not match repository inventory")
        record = load_json(path)
        if not REQUIRED_METADATA_FIELDS.issubset(record):
            raise ValueError(f"{source_path}: required metadata fields are missing")
        if str(record.get("id") or "") != record_id:
            raise ValueError(f"{source_path}: record ID does not match filename")
        expected_audio_path = f"audio/{record_id}.wav"
        if record.get("hf_audio_path") != expected_audio_path:
            raise ValueError(f"{source_path}: audio path does not match record ID")
        text = str(record.get("text") or "")
        timestamp = str(record.get("timestamp") or "")
        recording_type = str(record.get("recording_type") or "")
        if not text.strip() or not timestamp.strip() or not recording_type.strip():
            raise ValueError(f"{source_path}: query-critical metadata is empty")
        if any(str(record.get(field) or "").strip() for field in SENSITIVE_PROFILE_FIELDS):
            sensitive_profile_rows += 1
        rights_fields = [key for key in record if RIGHTS_FIELD_RE.search(str(key))]
        if rights_fields:
            rights_field_rows += 1
        recording_types[recording_type] += 1
        evidence_rows.append(
            {
                "source_path": source_path,
                "sha256": sha256_file(path),
                "id": record_id,
                "audio_path": expected_audio_path,
                "text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            }
        )
    if rights_field_rows != 0:
        raise ValueError("metadata contains contributor-rights fields requiring separate audit")

    evidence_rows.sort(key=lambda row: row["source_path"])
    evidence_digest = hashlib.sha256(
        json.dumps(evidence_rows, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    result = {
        "status": "blocked_unversioned_license_and_contributor_rights_missing",
        "audit_version": AUDIT_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "repo_id": repo_id,
        "revision": revision,
        "discovery": str(discovery_path.resolve()),
        "discovery_sha256": sha256_file(discovery_path),
        "repository_info": str(repository_info_path.resolve()),
        "repository_info_sha256": sha256_file(repository_info_path),
        "repository_files": repository_files,
        "repository_bytes": repository_bytes,
        "repository_audio_files": len(audio_entries),
        "repository_audio_bytes": sum(int(row["size"]) for row in audio_entries.values()),
        "source_card": str(source_card_path.resolve()),
        "source_card_sha256": sha256_file(source_card_path),
        "source_card_collection_claim": "public_gradio_community_contributions",
        "source_card_license_claim": "Apache_unversioned",
        "hub_license_tag_status": "absent",
        "metadata_rows": len(evidence_rows),
        "metadata_unique_ids": len({row["id"] for row in evidence_rows}),
        "metadata_unique_audio_paths": len({row["audio_path"] for row in evidence_rows}),
        "metadata_audio_mapping_status": "verified_exact_one_to_one",
        "metadata_evidence_digest_sha256": evidence_digest,
        "metadata_sensitive_profile_rows": sensitive_profile_rows,
        "metadata_contributor_rights_field_rows": rights_field_rows,
        "metadata_recording_type_counts": dict(sorted(recording_types.items())),
        "privacy_review_status": "required_demographic_and_surname_fields_present",
        "original_recording_source_status": "community_collection_claimed",
        "original_recording_rights_status": "contributor_consent_or_release_absent",
        "speaker_provenance_status": "row_ids_present_stable_speaker_identity_absent",
        "duration_status": "unknown_audio_payload_not_retrieved",
        "upstream_overlap_status": "unknown",
        "payload_audio_retrieved": False,
        "candidate_audio_hours": 0.0,
        "prior_disjoint_additive_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "Exact JSON-to-WAV metadata mapping establishes queryability only. An unversioned "
            "license label does not establish licensing terms, and a public contribution app "
            "does not establish contributor consent, releases, or a relicensing chain. The "
            "demographic and surname fields also require privacy review. No audio payload was "
            "retrieved and all corpus-hour totals remain zero."
        ),
    }
    write_json_atomic(output, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--discovery", type=Path, required=True)
    parser.add_argument("--repository-info", type=Path, required=True)
    parser.add_argument("--source-card-summary", type=Path, required=True)
    parser.add_argument("--source-card", type=Path, required=True)
    parser.add_argument("--metadata-root", type=Path, required=True)
    parser.add_argument("--metadata-summary-root", type=Path, required=True)
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--expected-rows", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(
        args.discovery,
        args.repository_info,
        args.source_card_summary,
        args.source_card,
        args.metadata_root,
        args.metadata_summary_root,
        args.repo_id,
        args.revision,
        args.expected_rows,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
