#!/usr/bin/env python3
"""Pin one canonical Hugging Face dataset config to an exact repository revision."""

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


AUDIT_VERSION = "hf_canonical_config_inventory_v1"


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


def iso(value: Any) -> str | None:
    if value is None:
        return None
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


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


def split_from_path(path: str, collection: str) -> str:
    name = Path(path).name
    if collection in {"raw_metadata", "raw_audio"}:
        return name.removesuffix(".tsv").removesuffix(".tar.gz")
    return name.split("-", 1)[0]


def audit_inventory(
    info: Any,
    repo_id: str,
    revision: str,
    config: str,
    expected_license: str,
    api_attempts: int,
) -> dict[str, Any]:
    siblings = list(info.siblings or [])
    raw_metadata = sorted(
        (
            file_record(item)
            for item in siblings
            if str(item.rfilename).startswith(f"data/{config}/")
            and str(item.rfilename).endswith(".tsv")
        ),
        key=lambda row: row["path"],
    )
    raw_audio = sorted(
        (
            file_record(item)
            for item in siblings
            if str(item.rfilename).startswith(f"data/{config}/audio/")
            and str(item.rfilename).endswith(".tar.gz")
        ),
        key=lambda row: row["path"],
    )
    parquet = sorted(
        (
            file_record(item)
            for item in siblings
            if str(item.rfilename).startswith(f"{config}/")
            and str(item.rfilename).endswith(".parquet")
        ),
        key=lambda row: row["path"],
    )
    collections = {
        "raw_metadata": raw_metadata,
        "raw_audio": raw_audio,
        "parquet": parquet,
    }
    split_sets = {
        name: sorted(split_from_path(row["path"], name) for row in rows)
        for name, rows in collections.items()
    }
    expected_splits = {
        "raw_metadata": ["dev", "test", "train"],
        "raw_audio": ["dev", "test", "train"],
        "parquet": ["test", "train", "validation"],
    }
    license_tags = sorted(
        str(tag).removeprefix("license:")
        for tag in (info.tags or [])
        if str(tag).startswith("license:")
    )
    problems: list[str] = []
    if str(info.sha) != revision:
        problems.append("resolved_revision_mismatch")
    if expected_license not in license_tags:
        problems.append("expected_license_tag_missing")
    for name, expected in expected_splits.items():
        if split_sets[name] != expected:
            problems.append(f"{name}_split_set_mismatch")
    for name, rows in collections.items():
        if any(row["size"] <= 0 or not row["blob_id"] for row in rows):
            problems.append(f"{name}_file_metadata_incomplete")
    for name in ("raw_audio", "parquet"):
        if any(
            len(str(row["lfs_sha256"] or "")) != 64 for row in collections[name]
        ):
            problems.append(f"{name}_lfs_sha256_incomplete")

    return {
        "status": "verified" if not problems else "blocked",
        "audit_version": AUDIT_VERSION,
        "generated_at": now(),
        "repo_id": repo_id,
        "requested_revision": revision,
        "resolved_revision": str(info.sha),
        "last_modified": iso(info.last_modified),
        "config": config,
        "private": bool(info.private),
        "gated": str(info.gated),
        "license_tags": license_tags,
        "expected_license": expected_license,
        "repository_files": len(siblings),
        "repository_bytes": sum(int(item.size or 0) for item in siblings),
        "api_attempts": api_attempts,
        "collections": collections,
        "split_sets": split_sets,
        "collection_bytes": {
            name: sum(int(row["size"]) for row in rows)
            for name, rows in collections.items()
        },
        "problems": problems,
        "counted_hours": 0.0,
        "counting_rule": "Pinned repository inventory and license evidence do not imply retrieval, dedupe, quality, or acceptance.",
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--expected-license", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--job", type=Path, required=True)
    parser.add_argument("--attempts", type=int, default=8)
    parser.add_argument("--initial-delay-sec", type=float, default=15.0)
    parser.add_argument("--max-delay-sec", type=float, default=300.0)
    args = parser.parse_args()

    started_at = now()
    job = {
        "job_id": args.job.stem,
        "kind": "hf_canonical_config_inventory",
        "status": "running",
        "host": socket.gethostname(),
        "pid": os.getpid(),
        "command": sys.argv,
        "repo_id": args.repo_id,
        "revision": args.revision,
        "config": args.config,
        "output": str(args.output.resolve()),
        "started_at": started_at,
        "updated_at": started_at,
        "counted_hours": 0.0,
    }
    write_json_atomic(args.job, job)
    try:
        api = HfApi(token=False)
        info, api_attempts = retry_call(
            lambda: api.dataset_info(
                args.repo_id,
                revision=args.revision,
                files_metadata=True,
                timeout=30,
                token=False,
            ),
            args.attempts,
            args.initial_delay_sec,
            args.max_delay_sec,
        )
        summary = audit_inventory(
            info,
            args.repo_id,
            args.revision,
            args.config,
            args.expected_license,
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
