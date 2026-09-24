#!/usr/bin/env python3
"""Audit a revision-pinned HF cardless audiofolder Parquet manifest."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any


AUDIT_VERSION = "hf_cardless_parquet_manifest_audit_v1"
AUDIO_SUFFIXES = {".flac", ".m4a", ".mp3", ".ogg", ".opus", ".wav"}
EXPECTED_COLUMNS = ["audio_id", "sentence", "audio_path"]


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
    retrieval_summary_path: Path,
    manifest_path: Path,
    repo_id: str,
    revision: str,
    expected_rows: int,
    expected_audio_files: int,
    output: Path,
) -> dict[str, Any]:
    import pyarrow.parquet as pq

    if expected_rows <= 0 or expected_audio_files <= 0:
        raise ValueError("expected row and audio-file counts must be positive")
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
    if len(by_path) != len(siblings):
        raise ValueError("repository paths are missing or duplicated")
    if "README.md" in by_path:
        raise ValueError("repository unexpectedly contains README.md")

    readme_job = load_json(readme_job_path)
    if readme_job.get("status") != "failed" or "HTTP Error 404" not in str(
        readme_job.get("error") or ""
    ):
        raise ValueError("README retrieval does not record a 404")
    if readme_job.get("repo_id") != repo_id or readme_job.get("revision") != revision:
        raise ValueError("README retrieval identity mismatch")

    manifest_metadata = by_path.get("metadata_with_paths.parquet")
    if manifest_metadata is None:
        raise ValueError("repository has no metadata_with_paths.parquet")
    manifest_lfs = manifest_metadata.get("lfs") or {}
    if len(str(manifest_lfs.get("sha256") or "")) != 64:
        raise ValueError("manifest LFS SHA-256 is missing")
    audio_metadata = {
        path: row
        for path, row in by_path.items()
        if PurePosixPath(path).suffix.lower() in AUDIO_SUFFIXES
    }
    if len(audio_metadata) != expected_audio_files:
        raise ValueError("repository audio-file count mismatch")
    if any(
        len(str((row.get("lfs") or {}).get("sha256") or "")) != 64
        for row in audio_metadata.values()
    ):
        raise ValueError("repository audio LFS hashes are incomplete")

    retrieval = load_json(retrieval_summary_path)
    if retrieval.get("status") != "verified_revision_bound_retrieval":
        raise ValueError("manifest retrieval is not verified")
    if retrieval.get("repo_id") != repo_id or retrieval.get("revision") != revision:
        raise ValueError("manifest retrieval identity mismatch")
    if retrieval.get("source_path") != "metadata_with_paths.parquet":
        raise ValueError("retrieved file is not metadata_with_paths.parquet")
    if retrieval.get("credential_mode") != "public_unauthenticated":
        raise ValueError("manifest retrieval is not public unauthenticated")
    if retrieval.get("credential_value_recorded") is not False:
        raise ValueError("manifest retrieval records a credential value")
    if int(retrieval.get("bytes") or 0) != manifest_path.stat().st_size:
        raise ValueError("manifest byte count mismatch")
    manifest_sha256 = sha256_file(manifest_path)
    if retrieval.get("sha256") != manifest_sha256 or manifest_lfs.get("sha256") != manifest_sha256:
        raise ValueError("manifest SHA-256 mismatch")
    if int(manifest_metadata.get("size") or 0) != manifest_path.stat().st_size:
        raise ValueError("manifest size does not match repository metadata")
    headers = retrieval.get("response_headers") or {}
    response_etag = str(headers.get("etag") or "").strip('"')
    if not response_etag:
        raise ValueError("manifest response ETag is missing")

    table = pq.read_table(manifest_path)
    if table.column_names != EXPECTED_COLUMNS:
        raise ValueError("manifest schema mismatch")
    if table.num_rows != expected_rows:
        raise ValueError("manifest row count mismatch")
    rows = table.to_pylist()
    for row_number, row in enumerate(rows, 1):
        if any(not isinstance(row.get(column), str) or not row[column].strip() for column in EXPECTED_COLUMNS):
            raise ValueError(f"manifest row {row_number} contains an empty value")
    audio_ids = [row["audio_id"] for row in rows]
    audio_paths = [row["audio_path"] for row in rows]
    if len(set(audio_ids)) != len(audio_ids) or len(set(audio_paths)) != len(audio_paths):
        raise ValueError("manifest IDs or audio paths are duplicated")
    if set(audio_paths) != set(audio_metadata):
        raise ValueError("manifest audio references do not match repository audio files")
    if any(PurePosixPath(path).stem != audio_id for audio_id, path in zip(audio_ids, audio_paths)):
        raise ValueError("manifest audio IDs do not match filename stems")
    devanagari_rows = sum(
        any("\u0900" <= character <= "\u097f" for character in row["sentence"])
        for row in rows
    )
    if devanagari_rows != expected_rows:
        raise ValueError("manifest contains a sentence without Devanagari text")

    result = {
        "status": "blocked_cardless_manifest_provenance_missing",
        "audit_version": AUDIT_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "repo_id": repo_id,
        "revision": revision,
        "repository_files": repository_files,
        "repository_bytes": repository_bytes,
        "repository_audio_files": len(audio_metadata),
        "repository_audio_bytes": sum(int(row["size"]) for row in audio_metadata.values()),
        "repository_license_status": "absent",
        "repository_readme_status": "verified_absent_404_and_inventory",
        "discovery": str(discovery_path.resolve()),
        "discovery_sha256": sha256_file(discovery_path),
        "repository_info": str(repository_info_path.resolve()),
        "repository_info_sha256": sha256_file(repository_info_path),
        "readme_job": str(readme_job_path.resolve()),
        "readme_job_sha256": sha256_file(readme_job_path),
        "retrieval_summary": str(retrieval_summary_path.resolve()),
        "retrieval_summary_sha256": sha256_file(retrieval_summary_path),
        "manifest": str(manifest_path.resolve()),
        "manifest_sha256": manifest_sha256,
        "manifest_response_etag": response_etag,
        "manifest_response_etag_role": "transport_identifier_not_file_digest",
        "manifest_rows": len(rows),
        "manifest_columns": table.column_names,
        "manifest_unique_audio_ids": len(set(audio_ids)),
        "manifest_unique_audio_paths": len(set(audio_paths)),
        "manifest_devanagari_rows": devanagari_rows,
        "manifest_provenance_fields": [],
        "original_recording_source_status": "absent",
        "original_recording_rights_status": "absent",
        "speaker_provenance_status": "absent",
        "upstream_overlap_status": "unknown",
        "payload_audio_retrieved": False,
        "candidate_audio_hours": 0.0,
        "prior_disjoint_additive_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "A cardless audiofolder manifest with paths and transcripts does not establish "
            "recording source, license, consent, ownership, speaker identity, duration, overlap, "
            "quality, listening results, or acceptance. No audio payload was retrieved and all "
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
    parser.add_argument("--retrieval-summary", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--expected-rows", type=int, required=True)
    parser.add_argument("--expected-audio-files", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(
        args.discovery,
        args.repository_info,
        args.readme_job,
        args.retrieval_summary,
        args.manifest,
        args.repo_id,
        args.revision,
        args.expected_rows,
        args.expected_audio_files,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
