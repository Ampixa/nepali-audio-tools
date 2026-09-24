#!/usr/bin/env python3
"""Audit a revision-pinned sparse vendor claim card with no repository payload."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


AUDIT_VERSION = "hf_sparse_vendor_claim_card_audit_v1"
EXPECTED_HEADINGS = [
    "ID",
    "Language",
    "Duration",
    "Speakers",
    "Parameters",
    "Recording Device",
    "URL",
]
RIGHTS_TERMS = re.compile(r"\b(?:license|consent|release|rights|provenance)\b", re.IGNORECASE)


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


def parse_heading_values(text: str) -> dict[str, str]:
    values: dict[str, list[str]] = {}
    current: str | None = None
    for line_number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if stripped.startswith("# "):
            current = stripped[2:].strip()
            if not current or current in values:
                raise ValueError(f"source card line {line_number} has a duplicate or empty heading")
            values[current] = []
        elif stripped:
            if current is None:
                raise ValueError(f"source card line {line_number} has content before a heading")
            values[current].append(stripped)
    if list(values) != EXPECTED_HEADINGS:
        raise ValueError("source card headings do not match the sparse vendor claim contract")
    if any(len(lines) != 1 for lines in values.values()):
        raise ValueError("source card headings must each contain exactly one value")
    return {heading: lines[0] for heading, lines in values.items()}


def parse_integer_claim(value: str, suffix: str, context: str) -> int:
    match = re.fullmatch(rf"(\d+)\s+{re.escape(suffix)}", value, flags=re.IGNORECASE)
    if not match:
        raise ValueError(f"source card {context} claim is malformed")
    return int(match.group(1))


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
    repo_id: str,
    revision: str,
    expected_dataset_id: str,
    expected_language: str,
    expected_hours: int,
    expected_speakers: int,
    expected_sample_rate: int,
    expected_bit_depth: int,
    expected_device: str,
    expected_vendor_url: str,
    output: Path,
) -> dict[str, Any]:
    if min(expected_hours, expected_speakers, expected_sample_rate, expected_bit_depth) <= 0:
        raise ValueError("expected numeric claims must be positive")
    discovery = load_discovery_row(discovery_path, repo_id)
    if discovery.get("revision") != revision:
        raise ValueError("discovery revision mismatch")
    if discovery.get("declared_license") is not None:
        raise ValueError("discovery unexpectedly declares a license")
    repository_files = int(discovery.get("repository_files") or 0)
    repository_bytes = int(discovery.get("repository_bytes") or 0)

    repository_info = load_json(repository_info_path)
    if repository_info.get("sha") != revision:
        raise ValueError("repository metadata revision mismatch")
    if repository_info.get("private") is not False or repository_info.get("gated") is not False:
        raise ValueError("repository metadata is not public and ungated")
    tags = [str(tag) for tag in repository_info.get("tags") or []]
    if any(tag.startswith("license:") for tag in tags):
        raise ValueError("repository metadata unexpectedly declares a license")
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
    if set(by_path) != {".gitattributes", "README.md"}:
        raise ValueError("repository contains an unexpected payload or support file")
    readme_metadata = by_path["README.md"]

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

    card_text = source_card_path.read_text(encoding="utf-8")
    if RIGHTS_TERMS.search(card_text):
        raise ValueError("source card contains rights evidence requiring a separate audit")
    values = parse_heading_values(card_text)
    claimed_hours = parse_integer_claim(values["Duration"], "hours", "duration")
    claimed_speakers = parse_integer_claim(values["Speakers"], "People", "speaker")
    parameters = re.fullmatch(r"(\d+)kHz,\s*(\d+)bits", values["Parameters"], re.IGNORECASE)
    if not parameters:
        raise ValueError("source card recording parameters are malformed")
    claimed_sample_rate = int(parameters.group(1)) * 1000
    claimed_bit_depth = int(parameters.group(2))
    if values["ID"] != expected_dataset_id:
        raise ValueError("source card dataset ID claim mismatch")
    if values["Language"] != expected_language:
        raise ValueError("source card language claim mismatch")
    if claimed_hours != expected_hours:
        raise ValueError("source card duration claim mismatch")
    if claimed_speakers != expected_speakers:
        raise ValueError("source card speaker claim mismatch")
    if claimed_sample_rate != expected_sample_rate or claimed_bit_depth != expected_bit_depth:
        raise ValueError("source card recording-parameter claim mismatch")
    if values["Recording Device"] != expected_device:
        raise ValueError("source card recording-device claim mismatch")
    if values["URL"] != expected_vendor_url:
        raise ValueError("source card vendor URL claim mismatch")
    parsed_url = urlparse(values["URL"])
    if parsed_url.scheme != "https" or not parsed_url.netloc or parsed_url.username:
        raise ValueError("source card vendor URL is not a public HTTPS URL")

    result = {
        "status": "blocked_vendor_claim_no_payload_license_or_recording_rights",
        "audit_version": AUDIT_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "repo_id": repo_id,
        "revision": revision,
        "repository_files": repository_files,
        "repository_bytes": repository_bytes,
        "repository_audio_files": 0,
        "repository_audio_bytes": 0,
        "repository_payload_files": 0,
        "repository_license_status": "absent",
        "discovery": str(discovery_path.resolve()),
        "discovery_sha256": sha256_file(discovery_path),
        "repository_info": str(repository_info_path.resolve()),
        "repository_info_sha256": sha256_file(repository_info_path),
        "retrieval_summary": str(retrieval_summary_path.resolve()),
        "retrieval_summary_sha256": sha256_file(retrieval_summary_path),
        "source_card": str(source_card_path.resolve()),
        "source_card_sha256": card_sha256,
        "source_card_git_blob_sha1": card_blob_sha1,
        "source_card_dataset_id": values["ID"],
        "source_card_language_claim": values["Language"],
        "source_card_claimed_hours": float(claimed_hours),
        "source_card_claimed_speakers": claimed_speakers,
        "source_card_claimed_sample_rate": claimed_sample_rate,
        "source_card_claimed_bit_depth": claimed_bit_depth,
        "source_card_claimed_recording_device": values["Recording Device"],
        "source_card_vendor_url": values["URL"],
        "source_card_vendor_host": parsed_url.netloc.casefold(),
        "claim_verification_status": "metadata_claim_only_not_payload_verified",
        "duration_status": "claimed_not_decoded",
        "original_recording_source_status": "aggregate_mobile_recording_claim_only",
        "original_recording_rights_status": "absent",
        "speaker_provenance_status": "aggregate_count_only_no_row_mapping",
        "vendor_access_status": "external_vendor_url_no_delivery_or_terms_evidence",
        "upstream_overlap_status": "unknown",
        "payload_audio_retrieved": False,
        "claimed_hours": float(claimed_hours),
        "candidate_audio_hours": 0.0,
        "prior_disjoint_additive_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "A vendor card's aggregate duration, speaker, and recording-format claims are not "
            "decoded corpus evidence. This repository contains no audio, transcript manifest, "
            "license, consent, delivery terms, speaker mapping, overlap result, quality result, "
            "or listening review. Claimed hours remain separate and all corpus-hour totals are zero."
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
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--expected-dataset-id", required=True)
    parser.add_argument("--expected-language", required=True)
    parser.add_argument("--expected-hours", type=int, required=True)
    parser.add_argument("--expected-speakers", type=int, required=True)
    parser.add_argument("--expected-sample-rate", type=int, required=True)
    parser.add_argument("--expected-bit-depth", type=int, required=True)
    parser.add_argument("--expected-device", required=True)
    parser.add_argument("--expected-vendor-url", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(
        args.discovery,
        args.repository_info,
        args.retrieval_summary,
        args.source_card,
        args.repo_id,
        args.revision,
        args.expected_dataset_id,
        args.expected_language,
        args.expected_hours,
        args.expected_speakers,
        args.expected_sample_rate,
        args.expected_bit_depth,
        args.expected_device,
        args.expected_vendor_url,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
