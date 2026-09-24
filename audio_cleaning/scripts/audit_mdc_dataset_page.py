#!/usr/bin/env python3
"""Audit an official Mozilla Data Collective dataset page without downloading data."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import socket
import sys
import time
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable
from urllib.request import Request, urlopen


AUDIT_VERSION = "mdc_dataset_page_inventory_v1"
USER_AGENT = "nepali-tts-provenance-audit/1"


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_bytes_atomic(path: Path, value: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(value)
    temporary.replace(path)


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


class DatasetPageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._in_script = False
        self._script_type: str | None = None
        self._script_buffer: list[str] = []
        self.json_ld: list[dict[str, Any]] = []
        self.visible_text: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "script":
            self._in_script = True
            self._script_type = attributes.get("type")
            self._script_buffer = []
            self._skip_depth += 1
        elif tag == "style":
            self._skip_depth += 1

    def handle_data(self, data: str) -> None:
        if self._in_script:
            self._script_buffer.append(data)
        elif self._skip_depth == 0 and data.strip():
            self.visible_text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._in_script:
            if self._script_type == "application/ld+json":
                value = json.loads("".join(self._script_buffer))
                if isinstance(value, dict):
                    self.json_ld.append(value)
            self._in_script = False
            self._script_type = None
            self._script_buffer = []
            self._skip_depth -= 1
        elif tag == "style" and self._skip_depth:
            self._skip_depth -= 1


def normalized_text(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def audit_document(
    raw_html: bytes,
    dataset_id: str,
    expected_name: str,
    expected_language: str,
    expected_license_url: str,
    expected_citation_slug: str,
    expected_content_bytes: int,
    expected_archive_filename: str,
    expected_release: str,
    expected_clips: int,
    expected_recorded_hours: float,
    expected_validated_hours: float,
    expected_speakers: int,
    expected_validated_clips: int,
    expected_invalidated_clips: int,
    expected_unresolved_clips: int,
    expected_average_clip_seconds: float,
    forbidden_phrases: list[str],
) -> dict[str, Any]:
    parser = DatasetPageParser()
    parser.feed(raw_html.decode("utf-8"))
    page_url = f"https://mozilladatacollective.com/datasets/{dataset_id}"
    datasets = [
        item
        for item in parser.json_ld
        if item.get("@id") == page_url and str(item.get("@type", "")).endswith("Dataset")
    ]
    problems: list[str] = []
    if len(datasets) != 1:
        problems.append("canonical_json_ld_dataset_count_mismatch")
        dataset: dict[str, Any] = {}
    else:
        dataset = datasets[0]

    expected_json_ld = {
        "@id": page_url,
        "name": expected_name,
        "inLanguage": expected_language,
        "license": expected_license_url,
        "citeAs": expected_citation_slug,
        "contentSize": str(expected_content_bytes),
    }
    for field, expected in expected_json_ld.items():
        if dataset.get(field) != expected:
            problems.append(f"json_ld_{field}_mismatch")

    visible = normalized_text(" ".join(parser.visible_text))
    required_text = [
        expected_name,
        dataset_id,
        expected_archive_filename,
        expected_release,
        (
            f"The dataset contains {expected_clips} clips representing "
            f"{expected_recorded_hours:g} hours of recorded speech "
            f"({expected_validated_hours:g} hours validated) from "
            f"{expected_speakers} speakers"
        ),
        (
            f"The dataset contains {expected_validated_clips} validated, "
            f"{expected_invalidated_clips} invalidated, and "
            f"{expected_unresolved_clips} unresolved clips. The average clip "
            f"duration is {expected_average_clip_seconds:g} seconds."
        ),
        *forbidden_phrases,
    ]
    for index, text in enumerate(required_text):
        if normalized_text(text) not in visible:
            problems.append(f"required_visible_text_{index}_missing")

    return {
        "status": "verified" if not problems else "blocked",
        "audit_version": AUDIT_VERSION,
        "dataset_id": dataset_id,
        "page_url": page_url,
        "name": expected_name,
        "release": expected_release,
        "language": expected_language,
        "license": "CC0-1.0",
        "license_url": expected_license_url,
        "citation_slug": expected_citation_slug,
        "archive_filename": expected_archive_filename,
        "archive_bytes": expected_content_bytes,
        "archive_retrieval_status": "not_retrieved",
        "clips": expected_clips,
        "recorded_hours": expected_recorded_hours,
        "validated_hours": expected_validated_hours,
        "speakers": expected_speakers,
        "validated_clips": expected_validated_clips,
        "invalidated_clips": expected_invalidated_clips,
        "unresolved_clips": expected_unresolved_clips,
        "average_clip_seconds": expected_average_clip_seconds,
        "forbidden_usage": forbidden_phrases,
        "problems": problems,
        "counted_hours": 0.0,
        "counting_rule": (
            "An official page inventory does not imply terms acceptance, archive "
            "retrieval, prior-disjoint audio, quality, speaker eligibility, or acceptance."
        ),
    }


def fetch(url: str, timeout: float) -> bytes:
    request = Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(request, timeout=timeout) as response:
        if response.status != 200:
            raise ValueError(f"unexpected MDC page status {response.status}")
        return response.read()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset-id", required=True)
    parser.add_argument("--expected-name", required=True)
    parser.add_argument("--expected-language", required=True)
    parser.add_argument("--expected-license-url", required=True)
    parser.add_argument("--expected-citation-slug", required=True)
    parser.add_argument("--expected-content-bytes", type=int, required=True)
    parser.add_argument("--expected-archive-filename", required=True)
    parser.add_argument("--expected-release", required=True)
    parser.add_argument("--expected-clips", type=int, required=True)
    parser.add_argument("--expected-recorded-hours", type=float, required=True)
    parser.add_argument("--expected-validated-hours", type=float, required=True)
    parser.add_argument("--expected-speakers", type=int, required=True)
    parser.add_argument("--expected-validated-clips", type=int, required=True)
    parser.add_argument("--expected-invalidated-clips", type=int, required=True)
    parser.add_argument("--expected-unresolved-clips", type=int, required=True)
    parser.add_argument("--expected-average-clip-seconds", type=float, required=True)
    parser.add_argument("--forbidden-phrase", action="append", required=True)
    parser.add_argument("--html", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--job", type=Path, required=True)
    parser.add_argument("--attempts", type=int, default=8)
    parser.add_argument("--initial-delay-sec", type=float, default=15.0)
    parser.add_argument("--max-delay-sec", type=float, default=300.0)
    parser.add_argument("--timeout-sec", type=float, default=30.0)
    args = parser.parse_args()

    page_url = f"https://mozilladatacollective.com/datasets/{args.dataset_id}"
    started_at = now()
    job = {
        "job_id": args.job.stem,
        "kind": "mdc_dataset_page_inventory",
        "status": "running",
        "host": socket.gethostname(),
        "pid": os.getpid(),
        "command": sys.argv,
        "dataset_id": args.dataset_id,
        "page_url": page_url,
        "html": str(args.html.resolve()),
        "output": str(args.output.resolve()),
        "started_at": started_at,
        "updated_at": started_at,
        "counted_hours": 0.0,
    }
    write_json_atomic(args.job, job)
    try:
        raw_html, attempts_used = retry_call(
            lambda: fetch(page_url, args.timeout_sec),
            args.attempts,
            args.initial_delay_sec,
            args.max_delay_sec,
        )
        write_bytes_atomic(args.html, raw_html)
        summary = audit_document(
            raw_html,
            args.dataset_id,
            args.expected_name,
            args.expected_language,
            args.expected_license_url,
            args.expected_citation_slug,
            args.expected_content_bytes,
            args.expected_archive_filename,
            args.expected_release,
            args.expected_clips,
            args.expected_recorded_hours,
            args.expected_validated_hours,
            args.expected_speakers,
            args.expected_validated_clips,
            args.expected_invalidated_clips,
            args.expected_unresolved_clips,
            args.expected_average_clip_seconds,
            args.forbidden_phrase,
        )
        summary.update(
            generated_at=now(),
            page_retrieval_attempts=attempts_used,
            html=str(args.html.resolve()),
            html_bytes=len(raw_html),
            html_sha256=sha256_bytes(raw_html),
        )
        write_json_atomic(args.output, summary)
        job.update(
            status="complete" if summary["status"] == "verified" else "blocked",
            updated_at=now(),
            finished_at=now(),
            page_retrieval_attempts=attempts_used,
            inventory_status=summary["status"],
            html_sha256=summary["html_sha256"],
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
