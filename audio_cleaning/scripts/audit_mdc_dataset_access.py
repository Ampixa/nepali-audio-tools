#!/usr/bin/env python3
"""Record Mozilla Data Collective API access state without exposing credentials."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import socket
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen


AUDIT_VERSION = "mdc_dataset_access_v1"
API_BASE = "https://mozilladatacollective.com/api"
API_DOCS = "https://mozilladatacollective.com/api-reference"
USER_AGENT = "nepali-tts-access-audit/1"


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


def decode_payload(body: bytes) -> dict[str, Any] | None:
    try:
        value = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(value, dict):
        return None
    # Preserve only a bounded error label; never echo credentials or headers.
    error = str(value.get("error") or "")[:200]
    return {"error": error} if error else None


def unauthenticated_probe(url: str, timeout_sec: float) -> dict[str, Any]:
    request = Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urlopen(request, timeout=timeout_sec) as response:
            body = response.read(4096)
            return {
                "status_code": response.status,
                "content_type": response.headers.get("Content-Type"),
                "body_prefix_sha256": hashlib.sha256(body).hexdigest(),
                "payload": decode_payload(body),
            }
    except HTTPError as exc:
        body = exc.read(4096)
        return {
            "status_code": exc.code,
            "content_type": exc.headers.get("Content-Type"),
            "body_prefix_sha256": hashlib.sha256(body).hexdigest(),
            "payload": decode_payload(body),
        }


def summarize(dataset_id: str, api_key_present: bool, probe: dict[str, Any]) -> dict[str, Any]:
    status_code = probe.get("status_code")
    if status_code == 401 and not api_key_present:
        status = "credential_required"
    elif api_key_present:
        status = "credential_available_not_used"
    else:
        status = "unexpected_unauthenticated_response"
    return {
        "status": status,
        "audit_version": AUDIT_VERSION,
        "dataset_id": dataset_id,
        "api_docs": API_DOCS,
        "metadata_endpoint": f"{API_BASE}/datasets/{dataset_id}",
        "api_key_environment_variable": "MDC_API_KEY",
        "api_key_present": api_key_present,
        "api_key_value_recorded": False,
        "unauthenticated_metadata_probe": probe,
        "dataset_terms_accepted": False,
        "archive_retrieved": False,
        "counted_hours": 0.0,
        "counting_rule": (
            "API reachability or credential presence does not imply terms acceptance, "
            "archive retrieval, rights eligibility, or acceptance."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset-id", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--job", type=Path, required=True)
    parser.add_argument("--timeout-sec", type=float, default=30.0)
    args = parser.parse_args()

    started_at = now()
    job = {
        "job_id": args.job.stem,
        "kind": "mdc_dataset_access_audit",
        "status": "running",
        "host": socket.gethostname(),
        "pid": os.getpid(),
        "command": sys.argv,
        "dataset_id": args.dataset_id,
        "output": str(args.output.resolve()),
        "started_at": started_at,
        "updated_at": started_at,
        "counted_hours": 0.0,
    }
    write_json_atomic(args.job, job)
    try:
        endpoint = f"{API_BASE}/datasets/{args.dataset_id}"
        probe = unauthenticated_probe(endpoint, args.timeout_sec)
        summary = summarize(
            args.dataset_id,
            bool(os.environ.get("MDC_API_KEY")),
            probe,
        )
        summary["generated_at"] = now()
        write_json_atomic(args.output, summary)
        job.update(
            status="complete",
            updated_at=now(),
            finished_at=now(),
            access_status=summary["status"],
            api_key_present=summary["api_key_present"],
            output_sha256=sha256_file(args.output),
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
