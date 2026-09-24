#!/usr/bin/env python3
"""Audit a gated HF repository whose public card contains schema only."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDIT_VERSION = "hf_gated_schema_card_audit_v1"
EXPECTED_FEATURES = ["path", "audio", "age", "gender", "accent", "speaker_id", "text"]
LICENSE_RE = re.compile(r"^\s*license:\s*\S+\s*$", re.IGNORECASE)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def git_blob_sha1(path: Path) -> str:
    digest = hashlib.sha1()
    digest.update(f"blob {path.stat().st_size}\0".encode("ascii"))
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


def split_front_matter(text: str) -> tuple[list[str], str]:
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        raise ValueError("source card has no YAML front matter")
    for index, line in enumerate(lines[1:], 1):
        if line.strip() == "---":
            return [value.rstrip("\r\n") for value in lines[1:index]], "".join(lines[index + 1 :])
    raise ValueError("source card front matter is not closed")


def scalar_ints(lines: list[str], key: str) -> list[int]:
    pattern = re.compile(rf"^\s*{re.escape(key)}:\s*(\d+)\s*$")
    return [int(match.group(1)) for line in lines if (match := pattern.match(line))]


def feature_names(lines: list[str]) -> list[str]:
    try:
        start = next(index for index, line in enumerate(lines) if line.strip() == "features:")
        end = next(
            index for index, line in enumerate(lines[start + 1 :], start + 1) if line.strip() == "splits:"
        )
    except StopIteration as error:
        raise ValueError("source card schema has no bounded features block") from error
    pattern = re.compile(r"^\s*-\s+name:\s*([A-Za-z_][A-Za-z0-9_]*)\s*$")
    return [match.group(1) for line in lines[start + 1 : end] if (match := pattern.match(line))]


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
    retrieval_summary_path: Path,
    source_card_path: Path,
    payload_access_job_path: Path,
    repo_id: str,
    revision: str,
    expected_rows: int,
    expected_sample_rate: int,
    expected_payload_path: str,
    expected_payload_bytes: int,
    expected_access_probe_max_bytes: int,
    output: Path,
) -> dict[str, Any]:
    if min(
        expected_rows,
        expected_sample_rate,
        expected_payload_bytes,
        expected_access_probe_max_bytes,
    ) <= 0:
        raise ValueError("expected counts and bounds must be positive")
    if expected_access_probe_max_bytes >= expected_payload_bytes:
        raise ValueError("payload access probe must be bounded below payload size")

    discovery = load_discovery_row(discovery_path, repo_id)
    if discovery.get("revision") != revision:
        raise ValueError("discovery revision mismatch")
    if discovery.get("declared_license") is not None:
        raise ValueError("discovery unexpectedly declares a license")
    if discovery.get("gated") != "manual":
        raise ValueError("discovery does not record a manual gate")
    repository_files = int(discovery.get("repository_files") or 0)
    repository_bytes = int(discovery.get("repository_bytes") or 0)

    repository_info = load_json(repository_info_path)
    if repository_info.get("id") != repo_id:
        raise ValueError("repository metadata repo ID mismatch")
    if repository_info.get("sha") != revision:
        raise ValueError("repository metadata revision mismatch")
    if repository_info.get("private") is not False or repository_info.get("gated") != "manual":
        raise ValueError("repository metadata does not confirm a public manual gate")
    tags = [str(tag) for tag in repository_info.get("tags") or []]
    if any(tag.startswith("license:") for tag in tags):
        raise ValueError("repository metadata unexpectedly declares a license")
    card_data = repository_info.get("cardData")
    if isinstance(card_data, dict) and card_data.get("license") is not None:
        raise ValueError("repository card data unexpectedly declares a license")
    siblings = repository_info.get("siblings")
    if not isinstance(siblings, list) or not all(isinstance(row, dict) for row in siblings):
        raise ValueError("repository sibling metadata is malformed")
    if len(siblings) != repository_files:
        raise ValueError("repository file count does not match discovery")
    if sum(int(row.get("size") or 0) for row in siblings) != repository_bytes:
        raise ValueError("repository byte count does not match discovery")
    if any(int(row.get("size") or 0) <= 0 or not row.get("blobId") for row in siblings):
        raise ValueError("repository file metadata is incomplete")
    by_path = {str(row.get("rfilename") or ""): row for row in siblings}
    if set(by_path) != {".gitattributes", "README.md", expected_payload_path}:
        raise ValueError("repository file paths do not match the gated schema-only contract")
    readme_metadata = by_path["README.md"]
    payload_metadata = by_path[expected_payload_path]
    payload_lfs = payload_metadata.get("lfs") or {}
    if int(payload_metadata.get("size") or 0) != expected_payload_bytes:
        raise ValueError("repository payload byte count mismatch")
    payload_sha256 = str(payload_lfs.get("sha256") or "")
    if len(payload_sha256) != 64:
        raise ValueError("repository payload LFS SHA-256 is missing")

    retrieval = load_json(retrieval_summary_path)
    if retrieval.get("status") != "verified_revision_bound_retrieval":
        raise ValueError("source-card retrieval is not verified")
    if retrieval.get("repo_id") != repo_id or retrieval.get("revision") != revision:
        raise ValueError("source-card retrieval identity mismatch")
    if retrieval.get("source_path") != "README.md":
        raise ValueError("retrieved file is not README.md")
    if retrieval.get("credential_mode") != "public_unauthenticated":
        raise ValueError("source-card retrieval was not public unauthenticated")
    if retrieval.get("credential_value_recorded") is not False:
        raise ValueError("source-card retrieval records a credential value")
    if int(retrieval.get("bytes") or 0) != source_card_path.stat().st_size:
        raise ValueError("source-card retrieval byte count mismatch")
    if int(readme_metadata.get("size") or 0) != source_card_path.stat().st_size:
        raise ValueError("source-card repository byte count mismatch")
    card_sha256 = sha256_file(source_card_path)
    card_blob_sha1 = git_blob_sha1(source_card_path)
    if retrieval.get("sha256") != card_sha256:
        raise ValueError("source-card SHA-256 mismatch")
    if readme_metadata.get("blobId") != card_blob_sha1:
        raise ValueError("source-card Git blob mismatch")
    headers = retrieval.get("response_headers") or {}
    if headers.get("x_repo_commit") != revision:
        raise ValueError("source-card response does not confirm the requested revision")
    if str(headers.get("etag") or "").strip('"') != card_blob_sha1:
        raise ValueError("source-card response ETag does not match its Git blob")

    front_matter, body = split_front_matter(source_card_path.read_text(encoding="utf-8"))
    if body.strip():
        raise ValueError("source card has a nonempty provenance body requiring a separate audit")
    if any(LICENSE_RE.match(line) for line in front_matter):
        raise ValueError("source card contains license evidence requiring a separate audit")
    features = feature_names(front_matter)
    if features != EXPECTED_FEATURES:
        raise ValueError("source card feature schema mismatch")
    example_counts = scalar_ints(front_matter, "num_examples")
    if example_counts != [expected_rows]:
        raise ValueError("source card declared row count mismatch")
    sample_rates = scalar_ints(front_matter, "sampling_rate")
    if sample_rates != [expected_sample_rate]:
        raise ValueError("source card declared sample rate mismatch")
    download_sizes = scalar_ints(front_matter, "download_size")
    if download_sizes != [expected_payload_bytes]:
        raise ValueError("source card download size mismatch")
    if not any(line.strip() == "path: data/train-*" for line in front_matter):
        raise ValueError("source card data-file pattern mismatch")

    access_job = load_json(payload_access_job_path)
    if access_job.get("status") != "failed" or "HTTP Error 401" not in str(
        access_job.get("error") or ""
    ):
        raise ValueError("payload access probe does not record an HTTP 401")
    if access_job.get("repo_id") != repo_id or access_job.get("revision") != revision:
        raise ValueError("payload access probe identity mismatch")
    if access_job.get("source_path") != expected_payload_path:
        raise ValueError("payload access probe source path mismatch")
    if int(access_job.get("max_bytes") or 0) != expected_access_probe_max_bytes:
        raise ValueError("payload access probe bound mismatch")
    if access_job.get("credential_mode") != "public_unauthenticated":
        raise ValueError("payload access probe was not public unauthenticated")
    if access_job.get("credential_value_recorded") is not False:
        raise ValueError("payload access probe records a credential value")

    result = {
        "status": "blocked_gated_schema_only_missing_access_license_and_provenance",
        "audit_version": AUDIT_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "repo_id": repo_id,
        "revision": revision,
        "repository_files": repository_files,
        "repository_bytes": repository_bytes,
        "repository_parquet_files": 1,
        "repository_parquet_bytes": expected_payload_bytes,
        "repository_parquet_lfs_sha256": payload_sha256,
        "repository_license_status": "absent",
        "repository_access_status": "manual_gate_public_probe_http_401",
        "discovery": str(discovery_path.resolve()),
        "discovery_sha256": sha256_file(discovery_path),
        "repository_info": str(repository_info_path.resolve()),
        "repository_info_sha256": sha256_file(repository_info_path),
        "retrieval_summary": str(retrieval_summary_path.resolve()),
        "retrieval_summary_sha256": sha256_file(retrieval_summary_path),
        "source_card": str(source_card_path.resolve()),
        "source_card_sha256": card_sha256,
        "source_card_git_blob_sha1": card_blob_sha1,
        "payload_access_job": str(payload_access_job_path.resolve()),
        "payload_access_job_sha256": sha256_file(payload_access_job_path),
        "payload_access_probe_max_bytes": expected_access_probe_max_bytes,
        "source_card_declared_rows": expected_rows,
        "source_card_declared_sample_rate": expected_sample_rate,
        "source_card_features": features,
        "source_card_privacy_fields": ["age", "gender", "accent"],
        "privacy_review_status": "required_demographic_fields_declared",
        "duration_status": "unknown_payload_not_retrieved",
        "original_recording_source_status": "absent",
        "original_recording_rights_status": "absent",
        "speaker_provenance_status": "speaker_id_field_declared_rows_unavailable",
        "upstream_overlap_status": "unknown",
        "payload_audio_retrieved": False,
        "candidate_audio_hours": 0.0,
        "prior_disjoint_additive_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "A gated schema and row count do not establish payload access, decoded duration, "
            "recording provenance, license, consent, speaker identity, privacy clearance, "
            "overlap, quality, listening results, or acceptance. The bounded public probe "
            "retrieved no payload and all corpus-hour totals remain zero."
        ),
    }
    write_json_atomic(output, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--discovery", type=Path, required=True)
    parser.add_argument("--repository-info", type=Path, required=True)
    parser.add_argument("--retrieval-summary", type=Path, required=True)
    parser.add_argument("--source-card", type=Path, required=True)
    parser.add_argument("--payload-access-job", type=Path, required=True)
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--expected-rows", type=int, required=True)
    parser.add_argument("--expected-sample-rate", type=int, required=True)
    parser.add_argument("--expected-payload-path", required=True)
    parser.add_argument("--expected-payload-bytes", type=int, required=True)
    parser.add_argument("--expected-access-probe-max-bytes", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(
        args.discovery,
        args.repository_info,
        args.retrieval_summary,
        args.source_card,
        args.payload_access_job,
        args.repo_id,
        args.revision,
        args.expected_rows,
        args.expected_sample_rate,
        args.expected_payload_path,
        args.expected_payload_bytes,
        args.expected_access_probe_max_bytes,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
