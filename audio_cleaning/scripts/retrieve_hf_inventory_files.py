#!/usr/bin/env python3
"""Retrieve a bounded file collection from a verified Hugging Face inventory."""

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


RETRIEVAL_VERSION = "hf_inventory_file_retrieval_v1"


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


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


def git_blob_sha1_bytes(value: bytes) -> str:
    digest = hashlib.sha1()
    digest.update(f"blob {len(value)}\0".encode("ascii"))
    digest.update(value)
    return digest.hexdigest()


def lfs_pointer_git_blob_sha1(sha256: str, size: int) -> str:
    pointer = (
        "version https://git-lfs.github.com/spec/v1\n"
        f"oid sha256:{sha256}\n"
        f"size {size}\n"
    ).encode("ascii")
    return git_blob_sha1_bytes(pointer)


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def write_jsonl_atomic(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as output:
        for row in rows:
            output.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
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
        except Exception as exc:
            if attempt == attempts:
                raise
            status_code = getattr(getattr(exc, "response", None), "status_code", None)
            if status_code in {400, 401, 403, 404}:
                raise
            sleep_fn(delay)
            delay = min(max_delay_sec, delay * 2)
    raise AssertionError("unreachable")


def validate_source_path(value: str) -> PurePosixPath:
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or not path.name:
        raise ValueError(f"unsafe inventory file path: {value}")
    return path


def collection_rows(inventory: dict[str, Any], collection: str) -> list[dict[str, Any]]:
    value = inventory.get(collection)
    if value is None:
        value = (inventory.get("collections") or {}).get(collection)
    if not isinstance(value, list) or not value:
        raise ValueError(f"verified inventory has no nonempty {collection} collection")
    rows = []
    for row in value:
        if not isinstance(row, dict):
            raise ValueError(f"inventory collection {collection} contains a non-object")
        validate_source_path(str(row.get("path") or ""))
        rows.append(row)
    return rows


def validate_inventory_status(
    inventory: dict[str, Any], allowed_problems: list[str]
) -> list[str]:
    if len(allowed_problems) != len(set(allowed_problems)):
        raise ValueError("duplicate --allow-inventory-problem value")
    actual = sorted(set(str(value) for value in (inventory.get("problems") or [])))
    if inventory.get("status") == "verified":
        if actual:
            raise ValueError("verified inventory unexpectedly contains problems")
        return actual
    if inventory.get("status") != "blocked":
        raise ValueError("inventory is neither verified nor blocked")
    unexpected = sorted(set(actual) - set(allowed_problems))
    if not actual or unexpected:
        detail = ", ".join(unexpected or ["blocked_without_recorded_problems"])
        raise ValueError(f"inventory has unapproved problems: {detail}")
    return actual


def select_rows(
    rows: list[dict[str, Any]],
    source_paths: list[str],
    max_total_bytes: int | None,
) -> list[dict[str, Any]]:
    if max_total_bytes is not None and max_total_bytes <= 0:
        raise ValueError("--max-total-bytes must be positive")
    if source_paths:
        if len(source_paths) != len(set(source_paths)):
            raise ValueError("duplicate --source-path value")
        by_path = {str(row["path"]): row for row in rows}
        missing = sorted(set(source_paths) - set(by_path))
        if missing:
            raise ValueError(
                "requested source path is absent from verified inventory collection: "
                + ", ".join(missing)
            )
        selected = [by_path[path] for path in source_paths]
    else:
        selected = rows
    total_bytes = sum(int(row["size"]) for row in selected)
    if max_total_bytes is not None and total_bytes > max_total_bytes:
        raise ValueError(
            f"selected inventory files require {total_bytes} bytes, exceeding "
            f"--max-total-bytes={max_total_bytes}"
        )
    return selected


def verify_download(path: Path, expected: dict[str, Any]) -> dict[str, Any]:
    expected_size = int(expected["size"])
    if path.stat().st_size != expected_size:
        raise ValueError(f"size mismatch for {expected['path']}")
    actual_blob = git_blob_sha1(path)
    actual_sha256 = sha256_file(path)
    expected_lfs_sha256 = expected.get("lfs_sha256")
    pointer_blob = None
    if expected_lfs_sha256:
        pointer_blob = lfs_pointer_git_blob_sha1(expected_lfs_sha256, expected_size)
        if pointer_blob != expected["blob_id"]:
            raise ValueError(f"LFS pointer Git blob mismatch for {expected['path']}")
        if actual_sha256 != expected_lfs_sha256:
            raise ValueError(f"LFS SHA-256 mismatch for {expected['path']}")
        verification_mode = "canonical_lfs_pointer_and_content_sha256"
    else:
        if actual_blob != expected["blob_id"]:
            raise ValueError(f"Git blob mismatch for {expected['path']}")
        verification_mode = "direct_git_blob"
    return {
        "source_path": expected["path"],
        "local_path": str(path.resolve()),
        "bytes": expected_size,
        "sha256": actual_sha256,
        "git_blob_sha1": actual_blob,
        "expected_git_blob_sha1": expected["blob_id"],
        "expected_lfs_sha256": expected_lfs_sha256,
        "lfs_pointer_git_blob_sha1": pointer_blob,
        "inventory_git_blob_verification_mode": verification_mode,
        "status": "verified",
        "counted_hours": 0.0,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--collection", required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--summary", type=Path, required=True)
    parser.add_argument("--job", type=Path, required=True)
    parser.add_argument("--use-cached-token", action="store_true")
    parser.add_argument(
        "--allow-inventory-problem",
        action="append",
        default=[],
        help=(
            "Permit retrieval from a blocked inventory only when every recorded problem "
            "is explicitly named; repeatable."
        ),
    )
    parser.add_argument(
        "--source-path",
        action="append",
        default=[],
        help="Retrieve only this exact path from the selected inventory collection; repeatable.",
    )
    parser.add_argument(
        "--max-total-bytes",
        type=int,
        help="Fail before retrieval when the selected inventory scope exceeds this size.",
    )
    parser.add_argument("--attempts", type=int, default=8)
    parser.add_argument("--initial-delay-sec", type=float, default=15.0)
    parser.add_argument("--max-delay-sec", type=float, default=300.0)
    args = parser.parse_args()

    inventory = json.loads(args.inventory.read_text(encoding="utf-8"))
    inventory_problems = validate_inventory_status(
        inventory, args.allow_inventory_problem
    )
    expected_rows = select_rows(
        collection_rows(inventory, args.collection),
        args.source_path,
        args.max_total_bytes,
    )
    revision = str(inventory["resolved_revision"])
    repo_id = str(inventory["repo_id"])
    credential_mode = "cached_token" if args.use_cached_token else "public_unauthenticated"
    started_at = now()
    job = {
        "job_id": args.job.stem,
        "kind": "hf_inventory_file_retrieval",
        "status": "running",
        "host": socket.gethostname(),
        "pid": os.getpid(),
        "command": sys.argv,
        "repo_id": repo_id,
        "revision": revision,
        "collection": args.collection,
        "selected_source_paths": [str(row["path"]) for row in expected_rows],
        "selected_bytes": sum(int(row["size"]) for row in expected_rows),
        "max_total_bytes": args.max_total_bytes,
        "credential_mode": credential_mode,
        "credential_value_recorded": False,
        "inventory": str(args.inventory.resolve()),
        "inventory_sha256": sha256_file(args.inventory),
        "allowed_inventory_problems": sorted(set(args.allow_inventory_problem)),
        "inventory_problems": inventory_problems,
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
        for expected in expected_rows:
            filename = str(expected["path"])
            downloaded, attempts_used = retry_call(
                lambda filename=filename: hf_hub_download(
                    repo_id=repo_id,
                    filename=filename,
                    repo_type="dataset",
                    revision=revision,
                    local_dir=args.output_root,
                    token=None if args.use_cached_token else False,
                ),
                args.attempts,
                args.initial_delay_sec,
                args.max_delay_sec,
            )
            retry_counts[filename] = attempts_used
            row = verify_download(Path(downloaded), expected)
            row.update(
                repo_id=repo_id,
                revision=revision,
                collection=args.collection,
                credential_mode=credential_mode,
                credential_value_recorded=False,
                retrieval_id=f"hf:{repo_id}@{revision}:{filename}",
            )
            rows.append(row)
        rows.sort(key=lambda row: row["source_path"])
        write_jsonl_atomic(args.manifest, rows)
        summary = {
            "status": "verified",
            "retrieval_version": RETRIEVAL_VERSION,
            "generated_at": now(),
            "repo_id": repo_id,
            "revision": revision,
            "collection": args.collection,
            "selected_source_paths": [str(row["path"]) for row in expected_rows],
            "max_total_bytes": args.max_total_bytes,
            "credential_mode": credential_mode,
            "credential_value_recorded": False,
            "inventory": str(args.inventory.resolve()),
            "inventory_sha256": sha256_file(args.inventory),
            "allowed_inventory_problems": sorted(set(args.allow_inventory_problem)),
            "inventory_problems": inventory_problems,
            "manifest": str(args.manifest.resolve()),
            "manifest_sha256": sha256_file(args.manifest),
            "files": len(rows),
            "bytes": sum(int(row["bytes"]) for row in rows),
            "retry_counts": retry_counts,
            "counted_hours": 0.0,
            "counting_rule": (
                "Verified file retrieval does not imply duration verification, dedupe, "
                "quality, rights approval, or acceptance."
            ),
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
