#!/usr/bin/env python3
"""Materialize current job JSON objects from a remote liveness snapshot."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
from typing import Any


MATERIALIZER_VERSION = "remote_job_snapshot_materializer_v1"
SNAPSHOT_VERSION = "remote_job_liveness_snapshot_v1"
SAFE_FILENAME = re.compile(r"^[A-Za-z0-9_.-]+[.]json$")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path}: expected a JSON object")
    return value


def encoded_json(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        temporary.write_text(encoded_json(value), encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def require_zero_hours(value: dict[str, Any], label: str) -> None:
    candidate_fields = [
        field
        for field in ("candidate_hours", "candidate_audio_hours")
        if field in value
    ]
    if not candidate_fields:
        raise ValueError(f"{label} must contain a recognized candidate-hours field")
    for field in (*candidate_fields, "counted_hours", "final_accepted_hours"):
        observed = value.get(field)
        if (
            isinstance(observed, bool)
            or not isinstance(observed, (int, float))
            or float(observed) != 0.0
        ):
            raise ValueError(f"{label}.{field} must remain numeric zero")


def record_filename(record: dict[str, Any], label: str) -> str:
    path = PurePosixPath(str(record.get("path") or ""))
    filename = path.name
    if not SAFE_FILENAME.fullmatch(filename):
        raise ValueError(f"{label} has an unsafe record filename: {filename!r}")
    if path.suffix != ".json":
        raise ValueError(f"{label} record path must end in .json")
    return filename


def current_records(snapshot: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    if snapshot.get("snapshot_version") != SNAPSHOT_VERSION:
        raise ValueError("snapshot version mismatch")
    if snapshot.get("status") != "captured_read_only_job_liveness":
        raise ValueError("snapshot status mismatch")
    require_zero_hours(snapshot, "snapshot")

    controller = snapshot.get("controller")
    if not isinstance(controller, dict):
        raise ValueError("snapshot controller record is missing")
    controller_job = controller.get("job")
    if not isinstance(controller_job, dict):
        raise ValueError("snapshot controller job is missing")
    current_path = str(controller_job.get("current_job") or "")
    if not current_path:
        raise ValueError("controller current transfer path is missing")

    transfer_matches = [
        record
        for record in snapshot.get("transfer_records") or []
        if isinstance(record, dict) and str(record.get("path") or "") == current_path
    ]
    if len(transfer_matches) != 1:
        raise ValueError("current transfer record is missing or duplicated")
    dependent_records = snapshot.get("dependent_records")
    if not isinstance(dependent_records, list) or not dependent_records:
        raise ValueError("dependent record set is empty")
    if not all(isinstance(record, dict) for record in dependent_records):
        raise ValueError("dependent record set contains a non-object")

    records = [
        ("controller", controller),
        ("current_transfer", transfer_matches[0]),
        *[
            (f"dependent:{index}", record)
            for index, record in enumerate(dependent_records)
        ],
    ]
    filenames: set[str] = set()
    materialized: list[tuple[str, dict[str, Any]]] = []
    for label, record in records:
        filename = record_filename(record, label)
        if filename in filenames:
            raise ValueError(f"duplicate materialized filename: {filename}")
        filenames.add(filename)
        job = record.get("job")
        if not isinstance(job, dict):
            raise ValueError(f"{label} job is missing")
        expected_id = (
            job.get("controller_id") if label == "controller" else job.get("job_id")
        )
        if not isinstance(expected_id, str) or filename != f"{expected_id}.json":
            raise ValueError(f"{label} job identity does not match its record path")
        if label.startswith("dependent:"):
            require_zero_hours(job, label)
        materialized.append((filename, job))
    return materialized


def materialize(snapshot_path: Path, output_dir: Path) -> dict[str, Any]:
    snapshot_path = snapshot_path.resolve()
    output_dir = output_dir.resolve()
    snapshot = load_json(snapshot_path)
    records = current_records(snapshot)
    output_dir.mkdir(parents=True, exist_ok=True)
    receipt_path = output_dir / "materialization_receipt.json"
    if receipt_path.exists():
        raise ValueError(f"materialization receipt already exists: {receipt_path}")

    existing_count = 0
    for filename, job in records:
        destination = output_dir / filename
        if destination.exists():
            if not destination.is_file() or load_json(destination) != job:
                raise ValueError(
                    f"existing materialized record does not match snapshot: {destination}"
                )
            existing_count += 1

    for filename, job in records:
        destination = output_dir / filename
        if not destination.exists():
            write_json_atomic(destination, job)

    outputs = []
    for filename, _ in records:
        destination = output_dir / filename
        outputs.append(
            {
                "path": str(destination),
                "sha256": sha256_file(destination),
            }
        )
    result = {
        "materializer_version": MATERIALIZER_VERSION,
        "status": "materialized_current_remote_job_records",
        "snapshot": str(snapshot_path),
        "snapshot_sha256": sha256_file(snapshot_path),
        "snapshot_captured_at": snapshot.get("captured_at"),
        "output_dir": str(output_dir),
        "materialized_record_count": len(outputs),
        "new_record_count": len(outputs) - existing_count,
        "reused_exact_record_count": existing_count,
        "outputs": outputs,
        "checkpoint_promotion_authorized": False,
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "Structured materialization preserves current orchestration records only "
            "and grants no transfer completion, corpus promotion, or accepted hours."
        ),
    }
    write_json_atomic(receipt_path, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    result = materialize(args.snapshot, args.output_dir)
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
