#!/usr/bin/env python3
"""Prove exact audio-object identity between two pinned Hugging Face inventories."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import socket
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDIT_VERSION = "hf_inventory_audio_identity_v1"
AUDIO_SUFFIXES = {".flac", ".m4a", ".mp3", ".ogg", ".opus", ".wav"}


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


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


def load_inventory(
    path: Path,
    *,
    expected_repo: str,
    expected_revision: str,
    expected_audio_files: int,
) -> tuple[dict[str, Any], dict[str, tuple[str, int]]]:
    inventory = json.loads(path.read_text(encoding="utf-8"))
    if inventory.get("status") != "verified":
        raise ValueError(f"inventory is not verified: {path}")
    if inventory.get("repo_id") != expected_repo:
        raise ValueError(f"unexpected repository in inventory: {path}")
    if inventory.get("resolved_revision") != expected_revision:
        raise ValueError(f"unexpected revision in inventory: {path}")
    if inventory.get("payload_retrieval_status") != "not_retrieved":
        raise ValueError(f"inventory payload retrieval state changed: {path}")
    if inventory.get("credential_value_recorded") is not False:
        raise ValueError(f"inventory credential-value contract failed: {path}")
    if inventory.get("audio_file_count") != expected_audio_files:
        raise ValueError(f"unexpected audio file count in inventory: {path}")

    audio_rows = inventory.get("audio_files")
    if not isinstance(audio_rows, list) or len(audio_rows) != expected_audio_files:
        raise ValueError(f"audio inventory length mismatch: {path}")
    by_path: dict[str, tuple[str, int]] = {}
    for row in audio_rows:
        source_path = str(row.get("path") or "")
        if Path(source_path).suffix.lower() not in AUDIO_SUFFIXES:
            raise ValueError(f"unexpected audio suffix in inventory: {source_path}")
        lfs_sha256 = str(row.get("lfs_sha256") or "")
        if len(lfs_sha256) != 64 or any(char not in "0123456789abcdef" for char in lfs_sha256):
            raise ValueError(f"audio object lacks a valid LFS SHA-256: {source_path}")
        size = row.get("size")
        if not isinstance(size, int) or size <= 0:
            raise ValueError(f"audio object has invalid size: {source_path}")
        if source_path in by_path:
            raise ValueError(f"duplicate audio path in inventory: {source_path}")
        by_path[source_path] = (lfs_sha256, size)
    return inventory, by_path


def audit(
    left_inventory_path: Path,
    right_inventory_path: Path,
    *,
    left_repo_id: str,
    left_revision: str,
    right_repo_id: str,
    right_revision: str,
    expected_audio_files: int,
    output: Path,
) -> dict[str, Any]:
    left, left_by_path = load_inventory(
        left_inventory_path,
        expected_repo=left_repo_id,
        expected_revision=left_revision,
        expected_audio_files=expected_audio_files,
    )
    right, right_by_path = load_inventory(
        right_inventory_path,
        expected_repo=right_repo_id,
        expected_revision=right_revision,
        expected_audio_files=expected_audio_files,
    )

    if left_by_path != right_by_path:
        left_paths = set(left_by_path)
        right_paths = set(right_by_path)
        changed = sorted(
            path
            for path in left_paths & right_paths
            if left_by_path[path] != right_by_path[path]
        )
        raise ValueError(
            "audio inventories are not exact path/hash/size matches: "
            f"left_only={len(left_paths - right_paths)} "
            f"right_only={len(right_paths - left_paths)} changed={len(changed)}"
        )

    left_hash_counts = Counter(value[0] for value in left_by_path.values())
    right_hash_counts = Counter(value[0] for value in right_by_path.values())
    if left_hash_counts != right_hash_counts:
        raise ValueError("audio LFS SHA-256 multisets differ")

    audio_bytes = sum(value[1] for value in left_by_path.values())
    unique_audio_objects = len(left_hash_counts)
    summary = {
        "status": "verified_exact_audio_lfs_identity",
        "audit_version": AUDIT_VERSION,
        "generated_at": now(),
        "left_repo_id": left_repo_id,
        "left_revision": left_revision,
        "left_inventory": str(left_inventory_path.resolve()),
        "left_inventory_sha256": sha256_file(left_inventory_path),
        "right_repo_id": right_repo_id,
        "right_revision": right_revision,
        "right_inventory": str(right_inventory_path.resolve()),
        "right_inventory_sha256": sha256_file(right_inventory_path),
        "audio_file_count": expected_audio_files,
        "audio_bytes": audio_bytes,
        "unique_audio_lfs_sha256_count": unique_audio_objects,
        "internally_repeated_audio_object_count": expected_audio_files - unique_audio_objects,
        "path_hash_size_match_count": expected_audio_files,
        "audio_identity_status": "exact_path_lfs_sha256_and_size_match",
        "payload_retrieval_status": "not_retrieved_not_required_for_lfs_identity",
        "right_prior_disjoint_additive_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "Hugging Face LFS object IDs are content SHA-256 values. Complete equality of "
            "the pinned audio path, LFS SHA-256, and size maps proves that the right "
            "repository adds no audio objects relative to the left. This does not establish "
            "source rights, language, duration, quality, speaker identity, or final acceptance."
        ),
        "left_repository_bytes": left["repository_bytes"],
        "right_repository_bytes": right["repository_bytes"],
    }
    write_json_atomic(output, summary)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--left-inventory", type=Path, required=True)
    parser.add_argument("--left-repo-id", required=True)
    parser.add_argument("--left-revision", required=True)
    parser.add_argument("--right-inventory", type=Path, required=True)
    parser.add_argument("--right-repo-id", required=True)
    parser.add_argument("--right-revision", required=True)
    parser.add_argument("--expected-audio-files", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--job", type=Path, required=True)
    args = parser.parse_args()

    started_at = now()
    job = {
        "job_id": args.job.stem,
        "kind": "hf_inventory_audio_identity",
        "status": "running",
        "host": socket.gethostname(),
        "pid": os.getpid(),
        "command": sys.argv,
        "output": str(args.output.resolve()),
        "started_at": started_at,
        "updated_at": started_at,
        "counted_hours": 0.0,
    }
    write_json_atomic(args.job, job)
    try:
        summary = audit(
            args.left_inventory,
            args.right_inventory,
            left_repo_id=args.left_repo_id,
            left_revision=args.left_revision,
            right_repo_id=args.right_repo_id,
            right_revision=args.right_revision,
            expected_audio_files=args.expected_audio_files,
            output=args.output,
        )
    except Exception as exc:
        job.update(
            status="failed",
            updated_at=now(),
            finished_at=now(),
            error=f"{type(exc).__name__}: {exc}"[:1000],
        )
        write_json_atomic(args.job, job)
        raise
    job.update(
        status="complete",
        updated_at=now(),
        finished_at=now(),
        output_sha256=sha256_file(args.output),
        final_accepted_hours=0.0,
    )
    write_json_atomic(args.job, job)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
