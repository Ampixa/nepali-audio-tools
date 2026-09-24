#!/usr/bin/env python3
"""Audit a pinned HF repository containing only .gitattributes."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDIT_VERSION = "hf_empty_repository_audit_v1"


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
    readme_job_path: Path,
    repo_id: str,
    revision: str,
    output: Path,
) -> dict[str, Any]:
    discovery = load_discovery_row(discovery_path, repo_id)
    if discovery.get("revision") != revision:
        raise ValueError("discovery revision mismatch")
    if discovery.get("declared_license") is not None:
        raise ValueError("discovery unexpectedly declares a license")
    repository_files = int(discovery.get("repository_files") or 0)
    repository_bytes = int(discovery.get("repository_bytes") or 0)
    if repository_files != 1 or repository_bytes <= 0:
        raise ValueError("discovery does not describe a one-file repository")

    repository_info = load_json(repository_info_path)
    if repository_info.get("id") != repo_id:
        raise ValueError("repository metadata repo ID mismatch")
    if repository_info.get("sha") != revision:
        raise ValueError("repository metadata revision mismatch")
    if repository_info.get("private") is not False or repository_info.get("gated") is not False:
        raise ValueError("repository metadata is not public and ungated")
    tags = [str(tag) for tag in repository_info.get("tags") or []]
    if any(tag.startswith("license:") for tag in tags):
        raise ValueError("repository metadata unexpectedly declares a license")
    card_data = repository_info.get("cardData")
    if isinstance(card_data, dict) and card_data.get("license") is not None:
        raise ValueError("repository card data unexpectedly declares a license")
    siblings = repository_info.get("siblings")
    if not isinstance(siblings, list) or len(siblings) != 1 or not isinstance(siblings[0], dict):
        raise ValueError("repository metadata does not contain exactly one file")
    only_file = siblings[0]
    if only_file.get("rfilename") != ".gitattributes":
        raise ValueError("repository contains an unexpected corpus or support file")
    if int(only_file.get("size") or 0) != repository_bytes:
        raise ValueError("repository .gitattributes byte count mismatch")
    blob_id = str(only_file.get("blobId") or "")
    if len(blob_id) != 40 or any(character not in "0123456789abcdef" for character in blob_id):
        raise ValueError("repository .gitattributes Git blob is missing")
    if only_file.get("lfs") is not None:
        raise ValueError("repository .gitattributes unexpectedly uses LFS")

    readme_job = load_json(readme_job_path)
    if readme_job.get("status") != "failed" or "HTTP Error 404" not in str(
        readme_job.get("error") or ""
    ):
        raise ValueError("README retrieval does not record a 404")
    if readme_job.get("repo_id") != repo_id or readme_job.get("revision") != revision:
        raise ValueError("README retrieval identity mismatch")
    if readme_job.get("source_path") != "README.md":
        raise ValueError("README retrieval source path mismatch")
    if readme_job.get("credential_mode") != "public_unauthenticated":
        raise ValueError("README retrieval was not public unauthenticated")
    if readme_job.get("credential_value_recorded") is not False:
        raise ValueError("README retrieval records a credential value")

    result = {
        "status": "blocked_empty_repository_no_card_manifest_or_payload",
        "audit_version": AUDIT_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "repo_id": repo_id,
        "revision": revision,
        "repository_files": repository_files,
        "repository_bytes": repository_bytes,
        "repository_only_file": ".gitattributes",
        "repository_only_file_bytes": repository_bytes,
        "repository_only_file_git_blob_sha1": blob_id,
        "repository_audio_files": 0,
        "repository_audio_bytes": 0,
        "repository_manifest_files": 0,
        "repository_support_files": 0,
        "repository_license_status": "absent",
        "repository_readme_status": "verified_absent_404_and_inventory",
        "discovery": str(discovery_path.resolve()),
        "discovery_sha256": sha256_file(discovery_path),
        "repository_info": str(repository_info_path.resolve()),
        "repository_info_sha256": sha256_file(repository_info_path),
        "readme_job": str(readme_job_path.resolve()),
        "readme_job_sha256": sha256_file(readme_job_path),
        "original_recording_source_status": "absent",
        "original_recording_rights_status": "absent",
        "speaker_provenance_status": "absent",
        "upstream_overlap_status": "not_applicable_no_corpus_payload",
        "payload_audio_retrieved": False,
        "candidate_audio_hours": 0.0,
        "prior_disjoint_additive_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "A repository name is not corpus evidence. The pinned repository contains only "
            ".gitattributes and has no card, manifest, audio, license, recording provenance, "
            "speaker metadata, duration, overlap, quality, or listening evidence. All "
            "corpus-hour totals remain zero."
        ),
    }
    write_json_atomic(output, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--discovery", type=Path, required=True)
    parser.add_argument("--repository-info", type=Path, required=True)
    parser.add_argument("--readme-job", type=Path, required=True)
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(
        args.discovery,
        args.repository_info,
        args.readme_job,
        args.repo_id,
        args.revision,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
