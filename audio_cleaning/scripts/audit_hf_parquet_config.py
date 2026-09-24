#!/usr/bin/env python3
"""Pin one Parquet-backed Hugging Face config, including every LFS object hash."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import socket
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from huggingface_hub import HfApi


AUDIT_VERSION = "hf_parquet_config_inventory_v1"
SHARD_PATTERN = re.compile(
    r"^(?P<split>[A-Za-z0-9_]+)-(?P<index>[0-9]{5})-of-(?P<total>[0-9]{5})\.parquet$"
)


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


def parse_split_count(value: str) -> tuple[str, int]:
    split, separator, count = value.partition("=")
    if not separator or not split.strip():
        raise argparse.ArgumentTypeError("split count must be SPLIT=COUNT")
    try:
        parsed_count = int(count)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("split shard count must be an integer") from exc
    if parsed_count <= 0:
        raise argparse.ArgumentTypeError("split shard count must be positive")
    return split.strip(), parsed_count


def audit_inventory(
    info: Any,
    repo_id: str,
    revision: str,
    config_prefix: str,
    expected_license: str,
    expected_split_counts: dict[str, int],
    support_files: list[str],
    api_attempts: int,
    credential_mode: str,
) -> dict[str, Any]:
    prefix = config_prefix.strip("/") + "/"
    siblings = list(info.siblings or [])
    parquet = sorted(
        (
            file_record(item)
            for item in siblings
            if str(item.rfilename).startswith(prefix)
            and str(item.rfilename).endswith(".parquet")
        ),
        key=lambda row: row["path"],
    )
    support_by_path = {str(item.rfilename): item for item in siblings}
    support = [
        file_record(support_by_path[path])
        for path in support_files
        if path in support_by_path
    ]

    problems: list[str] = []
    if str(info.sha) != revision:
        problems.append("resolved_revision_mismatch")
    license_tags = sorted(
        str(tag).removeprefix("license:")
        for tag in (info.tags or [])
        if str(tag).startswith("license:")
    )
    if expected_license not in license_tags:
        problems.append("expected_license_tag_missing")
    if len(support) != len(support_files):
        problems.append("support_file_missing")
    if any(row["size"] <= 0 or not row["blob_id"] for row in support):
        problems.append("support_file_metadata_incomplete")
    if not parquet:
        problems.append("config_parquet_missing")
    if any(
        row["size"] <= 0
        or not row["blob_id"]
        or len(str(row["lfs_sha256"] or "")) != 64
        for row in parquet
    ):
        problems.append("parquet_file_metadata_incomplete")

    indices_by_split: dict[str, set[int]] = defaultdict(set)
    totals_by_split: dict[str, set[int]] = defaultdict(set)
    bytes_by_split: Counter[str] = Counter()
    for row in parquet:
        match = SHARD_PATTERN.fullmatch(Path(row["path"]).name)
        if match is None:
            problems.append("parquet_shard_name_invalid")
            continue
        split = match.group("split")
        indices_by_split[split].add(int(match.group("index")))
        totals_by_split[split].add(int(match.group("total")))
        bytes_by_split[split] += int(row["size"])

    actual_split_counts = {split: len(indices) for split, indices in indices_by_split.items()}
    if actual_split_counts != expected_split_counts:
        problems.append("split_shard_count_mismatch")
    for split, expected_count in expected_split_counts.items():
        if totals_by_split.get(split) != {expected_count}:
            problems.append(f"{split}_declared_shard_total_mismatch")
        if indices_by_split.get(split) != set(range(expected_count)):
            problems.append(f"{split}_shard_index_coverage_mismatch")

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
        "config_prefix": prefix,
        "private": bool(info.private),
        "gated": str(info.gated),
        "credential_mode": credential_mode,
        "credential_value_recorded": False,
        "license_tags": license_tags,
        "expected_license": expected_license,
        "repository_files": len(siblings),
        "repository_bytes": sum(int(item.size or 0) for item in siblings),
        "api_attempts": api_attempts,
        "support_files": support,
        "parquet_files": parquet,
        "parquet_file_count": len(parquet),
        "parquet_bytes": sum(int(row["size"]) for row in parquet),
        "split_shard_counts": actual_split_counts,
        "split_bytes": dict(sorted(bytes_by_split.items())),
        "problems": sorted(set(problems)),
        "counted_hours": 0.0,
        "counting_rule": (
            "A revision-pinned gated repository inventory does not imply retrieval, "
            "rights approval, duration verification, dedupe, quality, or acceptance."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--config-prefix", required=True)
    parser.add_argument("--expected-license", required=True)
    parser.add_argument("--expected-split-count", type=parse_split_count, action="append", required=True)
    parser.add_argument("--support-file", action="append", default=[])
    parser.add_argument("--use-cached-token", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--job", type=Path, required=True)
    parser.add_argument("--attempts", type=int, default=8)
    parser.add_argument("--initial-delay-sec", type=float, default=15.0)
    parser.add_argument("--max-delay-sec", type=float, default=300.0)
    args = parser.parse_args()

    split_counts = dict(args.expected_split_count)
    if len(split_counts) != len(args.expected_split_count):
        raise ValueError("duplicate expected split count")
    credential_mode = "cached_token" if args.use_cached_token else "public_unauthenticated"
    started_at = now()
    job = {
        "job_id": args.job.stem,
        "kind": "hf_parquet_config_inventory",
        "status": "running",
        "host": socket.gethostname(),
        "pid": os.getpid(),
        "command": sys.argv,
        "repo_id": args.repo_id,
        "revision": args.revision,
        "config_prefix": args.config_prefix,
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
            args.config_prefix,
            args.expected_license,
            split_counts,
            args.support_file,
            api_attempts,
            credential_mode,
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
