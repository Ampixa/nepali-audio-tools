#!/usr/bin/env python3
"""Pin a Hugging Face dataset repository without downloading payload files."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import socket
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from huggingface_hub import HfApi


AUDIT_VERSION = "hf_repository_inventory_v1"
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


def retry_call(
    call: Callable[[], Any],
    attempts: int,
    initial_delay_sec: float,
    max_delay_sec: float,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[Any, int]:
    delay = initial_delay_sec
    for attempt in range(1, attempts + 1):
        try:
            return call(), attempt
        except Exception:
            if attempt == attempts:
                raise
            sleep_fn(delay)
            delay = min(max_delay_sec, delay * 2)
    raise AssertionError("unreachable")


def lfs_sha256(item: Any) -> str | None:
    value = getattr(item, "lfs", None)
    if isinstance(value, dict):
        return value.get("sha256") or value.get("oid")
    return getattr(value, "sha256", None) or getattr(value, "oid", None)


def file_record(item: Any) -> dict[str, Any]:
    return {
        "path": str(item.rfilename),
        "size": int(item.size or 0),
        "blob_id": str(item.blob_id or ""),
        "lfs_sha256": lfs_sha256(item),
    }


def audit_inventory(
    info: Any,
    repo_id: str,
    revision: str,
    expected_license: str | None,
    expected_file_count: int,
    expected_audio_file_count: int,
    credential_mode: str,
    api_attempts: int,
) -> dict[str, Any]:
    files = sorted((file_record(item) for item in (info.siblings or [])), key=lambda row: row["path"])
    audio_files = [row for row in files if Path(row["path"]).suffix.lower() in AUDIO_SUFFIXES]
    support_files = [row for row in files if row["path"] == "README.md"]
    license_tags = sorted(
        str(tag).removeprefix("license:")
        for tag in (info.tags or [])
        if str(tag).startswith("license:")
    )
    problems: list[str] = []
    if str(info.sha) != revision:
        problems.append("resolved_revision_mismatch")
    if expected_license is None:
        if license_tags:
            problems.append("unexpected_declared_license_tag")
    elif expected_license not in license_tags:
        problems.append("expected_license_tag_missing")
    if len(files) != expected_file_count:
        problems.append("repository_file_count_mismatch")
    if len(audio_files) != expected_audio_file_count:
        problems.append("audio_file_count_mismatch")
    if len(support_files) != 1:
        problems.append("readme_missing_or_duplicated")
    if any(row["size"] <= 0 or not row["blob_id"] for row in files):
        problems.append("file_metadata_incomplete")
    if any(len(str(row["lfs_sha256"] or "")) != 64 for row in audio_files):
        problems.append("audio_lfs_sha256_incomplete")

    return {
        "status": "verified" if not problems else "blocked",
        "audit_version": AUDIT_VERSION,
        "generated_at": now(),
        "repo_id": repo_id,
        "requested_revision": revision,
        "resolved_revision": str(info.sha),
        "last_modified": (
            info.last_modified.isoformat()
            if hasattr(info.last_modified, "isoformat")
            else str(info.last_modified or "")
        ),
        "private": bool(info.private),
        "gated": str(info.gated),
        "credential_mode": credential_mode,
        "credential_value_recorded": False,
        "license_tags": license_tags,
        "expected_license": expected_license,
        "license_expectation": "missing" if expected_license is None else "declared",
        "repository_files": len(files),
        "repository_bytes": sum(int(row["size"]) for row in files),
        "files": files,
        "audio_files": audio_files,
        "audio_file_count": len(audio_files),
        "audio_bytes": sum(int(row["size"]) for row in audio_files),
        "support_files": support_files,
        "api_attempts": api_attempts,
        "payload_retrieval_status": "not_retrieved",
        "problems": sorted(set(problems)),
        "counted_hours": 0.0,
        "counting_rule": (
            "Repository metadata and sample-file inventory do not prove that a "
            "vendor's full claimed corpus is available, licensed, deduplicated, "
            "quality-audited, or accepted."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--revision", required=True)
    license_group = parser.add_mutually_exclusive_group(required=True)
    license_group.add_argument("--expected-license")
    license_group.add_argument("--expect-no-license", action="store_true")
    parser.add_argument("--expected-file-count", type=int, required=True)
    parser.add_argument("--expected-audio-file-count", type=int, required=True)
    parser.add_argument("--use-cached-token", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--job", type=Path, required=True)
    parser.add_argument("--attempts", type=int, default=8)
    parser.add_argument("--initial-delay-sec", type=float, default=15.0)
    parser.add_argument("--max-delay-sec", type=float, default=300.0)
    args = parser.parse_args()

    credential_mode = "cached_token" if args.use_cached_token else "public_unauthenticated"
    started_at = now()
    job = {
        "job_id": args.job.stem,
        "kind": "hf_repository_inventory",
        "status": "running",
        "host": socket.gethostname(),
        "pid": os.getpid(),
        "command": sys.argv,
        "repo_id": args.repo_id,
        "revision": args.revision,
        "credential_mode": credential_mode,
        "credential_value_recorded": False,
        "output": str(args.output.resolve()),
        "started_at": started_at,
        "updated_at": started_at,
        "counted_hours": 0.0,
    }
    write_json_atomic(args.job, job)
    try:
        api = HfApi() if args.use_cached_token else HfApi(token=False)
        info, api_attempts = retry_call(
            lambda: api.dataset_info(
                args.repo_id,
                revision=args.revision,
                files_metadata=True,
                timeout=30,
                token=None if args.use_cached_token else False,
            ),
            args.attempts,
            args.initial_delay_sec,
            args.max_delay_sec,
        )
        summary = audit_inventory(
            info,
            args.repo_id,
            args.revision,
            None if args.expect_no_license else args.expected_license,
            args.expected_file_count,
            args.expected_audio_file_count,
            credential_mode,
            api_attempts,
        )
        write_json_atomic(args.output, summary)
        job.update(
            status="complete" if summary["status"] == "verified" else "blocked",
            updated_at=now(),
            finished_at=now(),
            api_attempts=api_attempts,
            inventory_status=summary["status"],
            output_sha256=sha256_file(args.output),
            problems=summary["problems"],
        )
        write_json_atomic(args.job, job)
        print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
        return 0 if summary["status"] == "verified" else 2
    except Exception as exc:
        job.update(
            status="failed",
            updated_at=now(),
            finished_at=now(),
            error=f"{type(exc).__name__}: {exc}"[:1000],
        )
        write_json_atomic(args.job, job)
        raise


if __name__ == "__main__":
    raise SystemExit(main())
