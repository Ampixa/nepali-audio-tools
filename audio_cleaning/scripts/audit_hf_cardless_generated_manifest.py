#!/usr/bin/env python3
"""Audit a revision-pinned, cardless HF generated-audio manifest."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any


AUDIT_VERSION = "hf_cardless_generated_manifest_audit_v1"
AUDIO_SUFFIXES = {".flac", ".m4a", ".mp3", ".ogg", ".opus", ".wav"}
MANIFEST_FIELDS = {"audio", "category", "language", "text"}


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


def load_discovery_row(path: Path, repo_id: str) -> dict[str, Any]:
    matches = [
        row
        for row in load_jsonl(path)
        if str(row.get("repo_id") or "").casefold() == repo_id.casefold()
    ]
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
    retrieval_summary_path: Path,
    manifest_path: Path,
    repo_id: str,
    revision: str,
    expected_rows: int,
    expected_audio_files: int,
    output: Path,
) -> dict[str, Any]:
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
    manifest_metadata = by_path.get("tts.jsonl")
    if manifest_metadata is None:
        raise ValueError("repository has no tts.jsonl manifest")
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
    if retrieval.get("source_path") != "tts.jsonl":
        raise ValueError("retrieved file is not tts.jsonl")
    if retrieval.get("credential_mode") != "public_unauthenticated":
        raise ValueError("manifest retrieval is not public unauthenticated")
    if retrieval.get("credential_value_recorded") is not False:
        raise ValueError("manifest retrieval records a credential value")
    if int(retrieval.get("bytes") or 0) != manifest_path.stat().st_size:
        raise ValueError("manifest byte count mismatch")
    manifest_sha256 = sha256_file(manifest_path)
    if retrieval.get("sha256") != manifest_sha256:
        raise ValueError("manifest SHA-256 mismatch")
    headers = retrieval.get("response_headers") or {}
    if headers.get("x_repo_commit") != revision:
        raise ValueError("manifest response does not confirm the requested commit")
    if str(headers.get("etag") or "").strip('"') != manifest_metadata.get("blobId"):
        raise ValueError("manifest response ETag does not match repository metadata")
    if int(manifest_metadata.get("size") or 0) != manifest_path.stat().st_size:
        raise ValueError("manifest size does not match repository metadata")

    rows = load_jsonl(manifest_path)
    if len(rows) != expected_rows:
        raise ValueError("manifest row count mismatch")
    for line_number, row in enumerate(rows, 1):
        if set(row) != MANIFEST_FIELDS:
            raise ValueError(f"manifest row {line_number} has an unexpected schema")
        if any(not isinstance(row[field], str) or not row[field].strip() for field in MANIFEST_FIELDS):
            raise ValueError(f"manifest row {line_number} contains an empty value")
    audio_paths = [row["audio"] for row in rows]
    if len(set(audio_paths)) != len(audio_paths):
        raise ValueError("manifest audio paths are duplicated")
    if set(audio_paths) != set(audio_metadata):
        raise ValueError("manifest audio references do not match repository audio files")
    if any(PurePosixPath(path).parts[0] != "generated_audio" for path in audio_paths):
        raise ValueError("manifest contains audio outside generated_audio")

    result = {
        "status": "verified_manifest_declared_generated_audio_excluded",
        "audit_version": AUDIT_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "repo_id": repo_id,
        "revision": revision,
        "repository_files": repository_files,
        "repository_bytes": repository_bytes,
        "repository_audio_files": len(audio_metadata),
        "repository_audio_bytes": sum(int(row["size"]) for row in audio_metadata.values()),
        "repository_license_status": "absent",
        "repository_readme_status": "absent",
        "discovery": str(discovery_path.resolve()),
        "discovery_sha256": sha256_file(discovery_path),
        "repository_info": str(repository_info_path.resolve()),
        "repository_info_sha256": sha256_file(repository_info_path),
        "retrieval_summary": str(retrieval_summary_path.resolve()),
        "retrieval_summary_sha256": sha256_file(retrieval_summary_path),
        "manifest": str(manifest_path.resolve()),
        "manifest_sha256": manifest_sha256,
        "manifest_rows": len(rows),
        "manifest_unique_audio_paths": len(set(audio_paths)),
        "manifest_audio_root": "generated_audio",
        "manifest_language_counts": dict(sorted(Counter(row["language"] for row in rows).items())),
        "manifest_category_counts": dict(sorted(Counter(row["category"] for row in rows).items())),
        "manifest_original_recording_provenance_fields": [],
        "original_recording_source_status": "absent",
        "original_recording_rights_status": "absent",
        "speaker_provenance_status": "absent",
        "upstream_overlap_status": "not_applicable_generated_audio_excluded",
        "payload_audio_retrieved": False,
        "candidate_audio_hours": 0.0,
        "prior_disjoint_additive_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "Every manifest row points to an object under generated_audio, so this lane is "
            "excluded from the clean human-recording corpus. The cardless repository also "
            "provides no license, original-recording rights, source, speaker, duration, "
            "overlap, listening, or quality evidence. No audio payload was retrieved and all "
            "corpus-hour totals remain zero."
        ),
    }
    write_json_atomic(output, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--discovery", type=Path, required=True)
    parser.add_argument("--repository-info", type=Path, required=True)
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
