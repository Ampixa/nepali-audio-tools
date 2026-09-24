#!/usr/bin/env python3
"""Extract JSONL manifest rows whose selected field fully matches a regex."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import socket
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


FILTER_VERSION = "manifest_regex_filter_v1"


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


def duration_value(row: dict[str, Any]) -> float:
    for field in ("duration_sec", "duration", "audio_duration", "header_duration_sec"):
        value = row.get(field)
        if value in (None, ""):
            continue
        try:
            return float(value)
        except (TypeError, ValueError):
            continue
    return 0.0


def filter_manifest(
    input_manifest: Path,
    field: str,
    pattern: str,
    output_manifest: Path,
    summary_path: Path,
) -> dict[str, Any]:
    expression = re.compile(pattern)
    input_rows = 0
    selected_rows = 0
    selected_seconds = 0.0
    selected_values: set[str] = set()
    duplicate_selected_values = 0
    blank_values = 0
    output_manifest.parent.mkdir(parents=True, exist_ok=True)
    temporary = output_manifest.with_suffix(output_manifest.suffix + ".tmp")
    with input_manifest.open(encoding="utf-8") as source, temporary.open(
        "w", encoding="utf-8"
    ) as output:
        for line_number, line in enumerate(source, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError(f"{input_manifest}:{line_number}: expected object")
            row_id = str(row.get("id") or "").strip()
            if not row_id:
                raise ValueError(f"{input_manifest}:{line_number}: missing id")
            input_rows += 1
            value = str(row.get(field) or "").strip()
            if not value:
                blank_values += 1
                continue
            if expression.fullmatch(value) is None:
                continue
            if value in selected_values:
                duplicate_selected_values += 1
            selected_values.add(value)
            selected_rows += 1
            selected_seconds += duration_value(row)
            output.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    temporary.replace(output_manifest)

    summary = {
        "status": "complete",
        "filter_version": FILTER_VERSION,
        "generated_at": now(),
        "input_manifest": str(input_manifest.resolve()),
        "input_manifest_sha256": sha256_file(input_manifest),
        "field": field,
        "fullmatch_regex": pattern,
        "input_rows": input_rows,
        "blank_field_rows": blank_values,
        "selected_rows": selected_rows,
        "selected_hours": round(selected_seconds / 3600.0, 6),
        "unique_selected_values": len(selected_values),
        "duplicate_selected_values": duplicate_selected_values,
        "output_manifest": str(output_manifest.resolve()),
        "output_manifest_sha256": sha256_file(output_manifest),
        "counted_hours": 0.0,
        "counting_rule": (
            "A filename-pattern subset is reference evidence only and does not prove "
            "canonical source identity, release completeness, or acceptance."
        ),
    }
    write_json_atomic(summary_path, summary)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-manifest", type=Path, required=True)
    parser.add_argument("--field", required=True)
    parser.add_argument("--fullmatch-regex", required=True)
    parser.add_argument("--output-manifest", type=Path, required=True)
    parser.add_argument("--summary", type=Path, required=True)
    parser.add_argument("--job", type=Path, required=True)
    args = parser.parse_args()

    started_at = now()
    job = {
        "job_id": args.job.stem,
        "kind": "manifest_regex_filter",
        "status": "running",
        "host": socket.gethostname(),
        "pid": os.getpid(),
        "command": sys.argv,
        "input_manifest": str(args.input_manifest.resolve()),
        "field": args.field,
        "fullmatch_regex": args.fullmatch_regex,
        "output_manifest": str(args.output_manifest.resolve()),
        "summary": str(args.summary.resolve()),
        "started_at": started_at,
        "updated_at": started_at,
        "counted_hours": 0.0,
    }
    write_json_atomic(args.job, job)
    try:
        summary = filter_manifest(
            args.input_manifest,
            args.field,
            args.fullmatch_regex,
            args.output_manifest,
            args.summary,
        )
    except Exception as exc:
        job.update(
            status="failed",
            updated_at=now(),
            finished_at=now(),
            error=f"{type(exc).__name__}: {exc}"[:1000],
        )
        write_json_atomic(args.job, job)
        raise
    job.update(
        status="complete",
        updated_at=now(),
        finished_at=now(),
        selected_rows=summary["selected_rows"],
        selected_hours=summary["selected_hours"],
        output_manifest_sha256=summary["output_manifest_sha256"],
        summary_sha256=sha256_file(args.summary),
    )
    write_json_atomic(args.job, job)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
