#!/usr/bin/env python3
"""Retrieve only revision-pinned metadata files from an audited HF config."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import socket
import sys
import time
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Callable

from huggingface_hub import hf_hub_download


RETRIEVAL_VERSION = "hf_metadata_retrieval_v1"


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


def git_blob_sha1(path: Path) -> str:
    digest = hashlib.sha1()
    size = path.stat().st_size
    digest.update(f"blob {size}\0".encode("ascii"))
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_metadata_path(value: str) -> PurePosixPath:
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or path.suffix.lower() != ".tsv":
        raise ValueError(f"unsafe or non-TSV metadata path: {value}")
    return path


def write_jsonl_atomic(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as output:
        for row in rows:
            output.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    temporary.replace(path)


def verify_download(path: Path, expected: dict[str, Any]) -> dict[str, Any]:
    expected_size = int(expected["size"])
    actual_size = path.stat().st_size
    if actual_size != expected_size:
        raise ValueError(
            f"size mismatch for {expected['path']}: {actual_size} != {expected_size}"
        )
    actual_blob_id = git_blob_sha1(path)
    if actual_blob_id != expected["blob_id"]:
        raise ValueError(
            f"Git blob mismatch for {expected['path']}: {actual_blob_id} != {expected['blob_id']}"
        )
    return {
        "source_path": expected["path"],
        "local_path": str(path.resolve()),
        "bytes": actual_size,
        "sha256": sha256_file(path),
        "git_blob_sha1": actual_blob_id,
        "expected_git_blob_sha1": expected["blob_id"],
        "status": "verified",
        "counted_hours": 0.0,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--summary", type=Path, required=True)
    parser.add_argument("--job", type=Path, required=True)
    parser.add_argument("--attempts", type=int, default=8)
    parser.add_argument("--initial-delay-sec", type=float, default=15.0)
    parser.add_argument("--max-delay-sec", type=float, default=300.0)
    args = parser.parse_args()

    inventory = json.loads(args.inventory.read_text(encoding="utf-8"))
    if inventory.get("status") != "verified":
        raise ValueError("canonical config inventory is not verified")
    metadata = inventory.get("collections", {}).get("raw_metadata") or []
    if not metadata:
        raise ValueError("canonical config inventory has no raw metadata files")
    for row in metadata:
        validate_metadata_path(str(row["path"]))

    started_at = now()
    job = {
        "job_id": args.job.stem,
        "kind": "hf_revision_pinned_metadata_retrieval",
        "status": "running",
        "host": socket.gethostname(),
        "pid": os.getpid(),
        "command": sys.argv,
        "repo_id": inventory["repo_id"],
        "revision": inventory["resolved_revision"],
        "config": inventory["config"],
        "inventory": str(args.inventory.resolve()),
        "inventory_sha256": sha256_file(args.inventory),
        "output_root": str(args.output_root.resolve()),
        "manifest": str(args.manifest.resolve()),
        "summary": str(args.summary.resolve()),
        "started_at": started_at,
        "updated_at": started_at,
        "counted_hours": 0.0,
    }
    write_json_atomic(args.job, job)
    try:
        rows = []
        retry_counts: dict[str, int] = {}
        for expected in metadata:
            filename = str(expected["path"])
            downloaded, attempts_used = retry_call(
                lambda filename=filename: hf_hub_download(
                    repo_id=inventory["repo_id"],
                    filename=filename,
                    repo_type="dataset",
                    revision=inventory["resolved_revision"],
                    local_dir=args.output_root,
                    token=False,
                ),
                args.attempts,
                args.initial_delay_sec,
                args.max_delay_sec,
            )
            retry_counts[filename] = attempts_used
            row = verify_download(Path(downloaded), expected)
            row.update(
                repo_id=inventory["repo_id"],
                revision=inventory["resolved_revision"],
                config=inventory["config"],
                retrieval_id=(
                    f"hf:{inventory['repo_id']}@{inventory['resolved_revision']}:{filename}"
                ),
            )
            rows.append(row)

        rows.sort(key=lambda row: row["source_path"])
        write_jsonl_atomic(args.manifest, rows)
        summary = {
            "status": "verified",
            "retrieval_version": RETRIEVAL_VERSION,
            "generated_at": now(),
            "repo_id": inventory["repo_id"],
            "revision": inventory["resolved_revision"],
            "config": inventory["config"],
            "inventory": str(args.inventory.resolve()),
            "inventory_sha256": sha256_file(args.inventory),
            "manifest": str(args.manifest.resolve()),
            "manifest_sha256": sha256_file(args.manifest),
            "files": len(rows),
            "bytes": sum(int(row["bytes"]) for row in rows),
            "retry_counts": retry_counts,
            "counted_hours": 0.0,
            "counting_rule": "Verified metadata retrieval does not imply audio retrieval, overlap closure, quality, or acceptance.",
        }
        write_json_atomic(args.summary, summary)
        job.update(
            status="complete",
            updated_at=now(),
            finished_at=now(),
            files=summary["files"],
            bytes=summary["bytes"],
            retry_counts=retry_counts,
            manifest_sha256=summary["manifest_sha256"],
            summary_sha256=sha256_file(args.summary),
        )
        write_json_atomic(args.job, job)
        print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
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
