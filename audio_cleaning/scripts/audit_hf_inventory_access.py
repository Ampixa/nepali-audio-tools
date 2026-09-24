#!/usr/bin/env python3
"""Probe access to one revision-pinned Hugging Face file without downloading it."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import socket
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from huggingface_hub import hf_hub_download


AUDIT_VERSION = "hf_inventory_access_probe_v1"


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


def http_status(exc: Exception) -> int | None:
    return getattr(getattr(exc, "response", None), "status_code", None)


def audit_access(
    inventory_path: Path,
    source_path: str,
    credential_mode: str,
    probe: Callable[[str, str, str], Any],
) -> dict[str, Any]:
    inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
    if inventory.get("status") != "verified":
        raise ValueError("inventory is not verified")
    matches = [row for row in inventory.get("files") or [] if row.get("path") == source_path]
    if len(matches) != 1:
        raise ValueError("source path is absent or duplicated in verified inventory")
    expected = matches[0]
    try:
        probe(inventory["repo_id"], inventory["resolved_revision"], source_path)
    except Exception as exc:
        status_code = http_status(exc)
        if status_code in {401, 403}:
            access_status = "credential_not_authorized"
        elif status_code == 404:
            access_status = "revision_pinned_file_not_found"
        else:
            raise
        error_type = type(exc).__name__
    else:
        status_code = 200
        access_status = "authorized_dry_run"
        error_type = None

    return {
        "status": "verified",
        "audit_version": AUDIT_VERSION,
        "generated_at": now(),
        "repo_id": inventory["repo_id"],
        "revision": inventory["resolved_revision"],
        "gated": inventory.get("gated"),
        "source_path": source_path,
        "source_bytes": int(expected["size"]),
        "source_blob_id": expected.get("blob_id"),
        "source_lfs_sha256": expected.get("lfs_sha256"),
        "credential_mode": credential_mode,
        "credential_value_recorded": False,
        "probe_mode": "huggingface_hub_dry_run_no_payload",
        "access_status": access_status,
        "http_status": status_code,
        "error_type": error_type,
        "payload_retrieved": False,
        "inventory": str(inventory_path.resolve()),
        "inventory_sha256": sha256_file(inventory_path),
        "counted_hours": 0.0,
        "counting_rule": (
            "A dry-run authorization result does not retrieve payload or satisfy "
            "rights, provenance, duration, dedupe, quality, or acceptance gates."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--source-path", required=True)
    parser.add_argument("--use-cached-token", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--job", type=Path, required=True)
    args = parser.parse_args()

    credential_mode = "cached_token" if args.use_cached_token else "public_unauthenticated"
    started_at = now()
    job = {
        "job_id": args.job.stem,
        "kind": "hf_inventory_access_probe",
        "status": "running",
        "host": socket.gethostname(),
        "pid": os.getpid(),
        "command": sys.argv,
        "inventory": str(args.inventory.resolve()),
        "source_path": args.source_path,
        "credential_mode": credential_mode,
        "credential_value_recorded": False,
        "output": str(args.output.resolve()),
        "started_at": started_at,
        "updated_at": started_at,
        "counted_hours": 0.0,
    }
    write_json_atomic(args.job, job)

    def probe(repo_id: str, revision: str, source_path: str) -> Any:
        return hf_hub_download(
            repo_id=repo_id,
            repo_type="dataset",
            filename=source_path,
            revision=revision,
            token=None if args.use_cached_token else False,
            dry_run=True,
        )

    try:
        summary = audit_access(
            args.inventory,
            args.source_path,
            credential_mode,
            probe,
        )
        write_json_atomic(args.output, summary)
    except Exception as exc:
        job.update(
            status="failed",
            updated_at=now(),
            finished_at=now(),
            error_type=type(exc).__name__,
            http_status=http_status(exc),
        )
        write_json_atomic(args.job, job)
        raise
    job.update(
        status="complete",
        updated_at=now(),
        finished_at=now(),
        access_status=summary["access_status"],
        http_status=summary["http_status"],
        output_sha256=sha256_file(args.output),
    )
    write_json_atomic(args.job, job)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
