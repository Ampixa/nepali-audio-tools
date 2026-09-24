#!/usr/bin/env python3
"""Inventory public Hugging Face Nepali audio leads with pinned metadata."""

from __future__ import annotations

import argparse
import json
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from huggingface_hub import HfApi


DEFAULT_QUERIES = ("Nepali speech", "Nepali TTS", "Nepali ASR", "Nepali audio")


def iso(value: Any) -> str | None:
    if value is None:
        return None
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def declared_license(tags: list[str]) -> str | None:
    values = sorted(
        tag.removeprefix("license:") for tag in tags if tag.startswith("license:")
    )
    return ",".join(values) if values else None


def conservative_rights_status(license_value: str | None) -> str:
    return "license_declared_policy_review" if license_value else "unknown_do_not_train"


def repository_bytes(info: Any) -> int | None:
    sizes = [getattr(item, "size", None) for item in (info.siblings or [])]
    known = [int(size) for size in sizes if size is not None]
    return sum(known) if known else None


def fetch_dataset_info(
    api: HfApi,
    repo_id: str,
    *,
    timeout_sec: float,
    max_attempts: int,
    initial_retry_delay_sec: float,
    max_retry_delay_sec: float,
    sleep: Any = time.sleep,
) -> tuple[Any | None, int, list[dict[str, Any]]]:
    retry_events: list[dict[str, Any]] = []
    delay_sec = initial_retry_delay_sec
    for attempt in range(1, max_attempts + 1):
        try:
            return (
                api.dataset_info(
                    repo_id,
                    files_metadata=True,
                    timeout=timeout_sec,
                ),
                attempt,
                retry_events,
            )
        except Exception as exc:  # noqa: BLE001 - retain bounded retry evidence
            retry_events.append(
                {
                    "repo_id": repo_id,
                    "attempt": attempt,
                    "error_type": type(exc).__name__,
                    "error": str(exc),
                }
            )
            if attempt == max_attempts:
                break
            sleep(delay_sec)
            delay_sec = min(max_retry_delay_sec, delay_sec * 2)
    return None, max_attempts, retry_events


def discover(
    queries: list[str],
    per_query: int,
    *,
    metadata_timeout_sec: float = 30.0,
    metadata_attempts: int = 3,
    initial_retry_delay_sec: float = 1.0,
    max_retry_delay_sec: float = 8.0,
    api: HfApi | None = None,
    sleep: Any = time.sleep,
) -> tuple[list[dict[str, Any]], list[str], list[dict[str, Any]]]:
    if per_query <= 0:
        raise ValueError("per-query limit must be positive")
    if metadata_timeout_sec <= 0 or metadata_attempts <= 0:
        raise ValueError("metadata timeout and attempts must be positive")
    if initial_retry_delay_sec < 0 or max_retry_delay_sec < initial_retry_delay_sec:
        raise ValueError("metadata retry delays are invalid")
    api = api or HfApi()
    matches: dict[str, set[str]] = defaultdict(set)
    errors: list[str] = []
    retry_events: list[dict[str, Any]] = []
    for query in queries:
        try:
            for item in api.list_datasets(search=query, limit=per_query, full=False):
                matches[str(item.id)].add(query)
        except Exception as exc:  # noqa: BLE001 - retain per-query failure evidence
            errors.append(f"search:{query}:{type(exc).__name__}:{exc}")

    rows = []
    for repo_id in sorted(matches):
        info, metadata_attempt_count, repo_retry_events = fetch_dataset_info(
            api,
            repo_id,
            timeout_sec=metadata_timeout_sec,
            max_attempts=metadata_attempts,
            initial_retry_delay_sec=initial_retry_delay_sec,
            max_retry_delay_sec=max_retry_delay_sec,
            sleep=sleep,
        )
        retry_events.extend(repo_retry_events)
        if info is None:
            final_event = repo_retry_events[-1]
            errors.append(
                f"info:{repo_id}:{final_event['error_type']}:{final_event['error']}"
            )
            continue
        tags = sorted(str(tag) for tag in (info.tags or []))
        license_value = declared_license(tags)
        rows.append(
            {
                "repo_id": repo_id,
                "source_url": f"https://huggingface.co/datasets/{repo_id}",
                "revision": str(info.sha),
                "last_modified": iso(info.last_modified),
                "created_at": iso(info.created_at),
                "private": bool(info.private),
                "gated": str(info.gated),
                "disabled": bool(info.disabled),
                "downloads": int(info.downloads or 0),
                "likes": int(info.likes or 0),
                "declared_license": license_value,
                "rights_status": conservative_rights_status(license_value),
                "tags": tags,
                "repository_files": len(info.siblings or []),
                "repository_bytes": repository_bytes(info),
                "matched_queries": sorted(matches[repo_id]),
                "metadata_attempts": metadata_attempt_count,
                "verification_status": "metadata_only_unreviewed",
                "counted_hours": 0.0,
            }
        )
    return rows, errors, retry_events


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--query", action="append", default=[])
    parser.add_argument("--per-query", type=int, default=30)
    parser.add_argument("--metadata-timeout-sec", type=float, default=30.0)
    parser.add_argument("--metadata-attempts", type=int, default=3)
    parser.add_argument("--initial-retry-delay-sec", type=float, default=1.0)
    parser.add_argument("--max-retry-delay-sec", type=float, default=8.0)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--summary", type=Path, required=True)
    args = parser.parse_args()
    queries = args.query or list(DEFAULT_QUERIES)
    rows, errors, retry_events = discover(
        queries,
        args.per_query,
        metadata_timeout_sec=args.metadata_timeout_sec,
        metadata_attempts=args.metadata_attempts,
        initial_retry_delay_sec=args.initial_retry_delay_sec,
        max_retry_delay_sec=args.max_retry_delay_sec,
    )
    generated_at = datetime.now(timezone.utc).isoformat()

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")

    rights = Counter(str(row["rights_status"]) for row in rows)
    licenses = Counter(str(row["declared_license"] or "missing") for row in rows)
    summary = {
        "status": "complete" if not errors else "complete_with_errors",
        "generated_at": generated_at,
        "queries": queries,
        "per_query": args.per_query,
        "metadata_timeout_sec": args.metadata_timeout_sec,
        "metadata_max_attempts": args.metadata_attempts,
        "initial_retry_delay_sec": args.initial_retry_delay_sec,
        "max_retry_delay_sec": args.max_retry_delay_sec,
        "metadata_retry_event_count": len(retry_events),
        "metadata_retry_events": retry_events,
        "sources": len(rows),
        "by_rights_status": dict(sorted(rights.items())),
        "by_declared_license": dict(sorted(licenses.items())),
        "errors": errors,
        "output": str(args.output.resolve()),
        "counted_hours": 0.0,
        "counting_rule": "Search and declared licenses are leads, not accepted corpus evidence.",
    }
    args.summary.parent.mkdir(parents=True, exist_ok=True)
    args.summary.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
