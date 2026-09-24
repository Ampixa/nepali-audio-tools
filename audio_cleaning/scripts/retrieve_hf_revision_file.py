#!/usr/bin/env python3
"""Retrieve one bounded public Hugging Face file at an exact revision."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import socket
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Callable
from urllib.parse import quote


RETRIEVAL_VERSION = "hf_revision_file_retrieval_v1"


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def write_bytes_atomic(path: Path, value: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(value)
    temporary.replace(path)


def validate_revision(value: str) -> str:
    if len(value) != 40 or any(char not in "0123456789abcdef" for char in value):
        raise ValueError("revision must be a 40-character lowercase Git SHA")
    return value


def validate_repo_id(value: str) -> str:
    parts = value.split("/")
    if len(parts) != 2 or not all(parts) or any(part in {".", ".."} for part in parts):
        raise ValueError("repository ID must have owner/name form")
    return value


def validate_source_path(value: str) -> str:
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or not path.name:
        raise ValueError("unsafe source path")
    return value


def source_url(repo_id: str, revision: str, source_path: str) -> str:
    return (
        "https://huggingface.co/datasets/"
        f"{quote(repo_id, safe='/')}/resolve/{revision}/{quote(source_path, safe='/')}"
    )


def is_permanent_http_error(exc: Exception) -> bool:
    return isinstance(exc, urllib.error.HTTPError) and exc.code in {400, 401, 403, 404}


def retrieve(
    url: str,
    max_bytes: int,
    timeout_sec: float,
    attempts: int,
    initial_delay_sec: float,
    max_delay_sec: float,
    opener: Callable[..., Any] = urllib.request.urlopen,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[bytes, dict[str, str | None], int]:
    if max_bytes <= 0 or timeout_sec <= 0 or attempts <= 0:
        raise ValueError("retrieval bounds must be positive")
    delay = initial_delay_sec
    for attempt in range(1, attempts + 1):
        try:
            request = urllib.request.Request(
                url,
                headers={"User-Agent": "nepali-tts-metadata-audit/1.0"},
            )
            with opener(request, timeout=timeout_sec) as response:
                content_length = response.headers.get("Content-Length")
                if content_length and int(content_length) > max_bytes:
                    raise ValueError(
                        f"declared response size {content_length} exceeds max bytes {max_bytes}"
                    )
                payload = response.read(max_bytes + 1)
                if len(payload) > max_bytes:
                    raise ValueError(f"response exceeds max bytes {max_bytes}")
                headers = {
                    "etag": response.headers.get("ETag"),
                    "x_repo_commit": response.headers.get("X-Repo-Commit"),
                    "content_type": response.headers.get("Content-Type"),
                    "content_length": content_length,
                }
                return payload, headers, attempt
        except Exception as exc:
            if attempt == attempts or is_permanent_http_error(exc) or isinstance(exc, ValueError):
                raise
            sleep_fn(delay)
            delay = min(max_delay_sec, delay * 2)
    raise AssertionError("unreachable")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--source-path", required=True)
    parser.add_argument("--max-bytes", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--summary", type=Path, required=True)
    parser.add_argument("--job", type=Path, required=True)
    parser.add_argument("--timeout-sec", type=float, default=60.0)
    parser.add_argument("--attempts", type=int, default=8)
    parser.add_argument("--initial-delay-sec", type=float, default=15.0)
    parser.add_argument("--max-delay-sec", type=float, default=120.0)
    args = parser.parse_args()

    repo_id = validate_repo_id(args.repo_id)
    revision = validate_revision(args.revision)
    source_path_value = validate_source_path(args.source_path)
    url = source_url(repo_id, revision, source_path_value)
    started_at = now()
    job = {
        "job_id": args.job.stem,
        "kind": "hf_revision_file_retrieval",
        "status": "running",
        "host": socket.gethostname(),
        "pid": os.getpid(),
        "command": sys.argv,
        "repo_id": repo_id,
        "revision": revision,
        "source_path": source_path_value,
        "source_url": url,
        "max_bytes": args.max_bytes,
        "credential_mode": "public_unauthenticated",
        "credential_value_recorded": False,
        "output": str(args.output.resolve()),
        "summary": str(args.summary.resolve()),
        "started_at": started_at,
        "updated_at": started_at,
        "counted_hours": 0.0,
    }
    write_json_atomic(args.job, job)
    try:
        payload, headers, attempts_used = retrieve(
            url,
            args.max_bytes,
            args.timeout_sec,
            args.attempts,
            args.initial_delay_sec,
            args.max_delay_sec,
        )
        write_bytes_atomic(args.output, payload)
        summary = {
            "status": "verified_revision_bound_retrieval",
            "retrieval_version": RETRIEVAL_VERSION,
            "generated_at": now(),
            "repo_id": repo_id,
            "revision": revision,
            "source_path": source_path_value,
            "source_url": url,
            "credential_mode": "public_unauthenticated",
            "credential_value_recorded": False,
            "max_bytes": args.max_bytes,
            "bytes": len(payload),
            "sha256": sha256_bytes(payload),
            "response_headers": headers,
            "attempts_used": attempts_used,
            "output": str(args.output.resolve()),
            "counted_hours": 0.0,
            "counting_rule": (
                "A bounded revision-pinned file retrieval does not establish source rights, "
                "payload identity, corpus duration, quality, overlap, or acceptance."
            ),
        }
        write_json_atomic(args.summary, summary)
        job.update(
            status="complete",
            updated_at=now(),
            finished_at=now(),
            attempts_used=attempts_used,
            bytes=len(payload),
            sha256=summary["sha256"],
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
