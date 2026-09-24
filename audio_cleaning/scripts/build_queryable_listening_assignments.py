#!/usr/bin/env python3
"""Build deterministic full-coverage listening assignments from a verified package."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import socket
import sqlite3
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

import pyarrow.parquet as pq


SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
sys.path.insert(0, str(SCRIPT_DIR.parent))

import run_queryable_counting_receipt as package_reader  # noqa: E402
from host_safety import require_heavy_worker  # noqa: E402


BUILDER_VERSION = "queryable_listening_assignment_builder_v2"
ROSTER_VERSION = "queryable_listening_reviewer_roster_v1"
SOURCE_PINS_VERSION = "queryable_listening_assignment_builder_source_pins_v1"
BUILDER_SOURCE_PATH = Path(__file__).resolve()
SOURCE_PATHS = {
    "builder": BUILDER_SOURCE_PATH,
    "packaging_summary_reader": Path(package_reader.__file__).resolve(),
}
SEGMENT_COLUMNS = {
    "id",
    "final_accepted",
    "audio_resolved_ref",
    "text",
    "duration_sec",
    "speaker_global_id",
    "source",
}
OBJECT_LEDGER_KEYS = {
    "audio_resolved_ref",
    "retrieval_id",
    "audio_fingerprint",
    "object_path",
    "object_sha256",
    "size_bytes",
    "sample_rate",
    "channels",
}
ASSIGNMENT_FIELDS = (
    "assignment_id",
    "pass_index",
    "segment_id",
    "reviewer_id",
    "audio_resolved_ref",
    "audio_file",
    "object_sha256",
    "size_bytes",
    "text",
    "duration_sec",
    "speaker_global_id",
    "source",
    "review_protocol_version",
    "review_protocol_sha256",
)
SHEET_FIELDS = (
    "review_index",
    "assignment_id",
    "pass_index",
    "id",
    "audio_file",
    "text",
    "duration_sec",
    "speaker_global_id",
    "source",
    "review_protocol_version",
    "review_protocol_sha256",
    "label_audio_clean",
    "label_text_match",
    "label_single_speaker",
    "notes",
)
REVIEWER_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def require_sha256(value: Any, label: str) -> str:
    text = str(value or "").strip()
    if len(text) != 64 or any(char not in "0123456789abcdef" for char in text):
        raise ValueError(f"{label} is not a lowercase SHA-256")
    return text


def verify_hash(path: Path, expected: str, label: str) -> str:
    expected = require_sha256(expected, f"expected {label} hash")
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"{label} is not a regular non-symlink file: {path}")
    actual = sha256_file(path)
    if actual != expected:
        raise ValueError(
            f"sha256 mismatch for {label} {path}: expected {expected}, got {actual}"
        )
    return actual


def read_json(path: Path, expected_sha256: str, label: str) -> tuple[dict[str, Any], str]:
    digest = verify_hash(path, expected_sha256, label)
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be a JSON object")
    return value, digest


def read_source_pins(path: Path, expected_sha256: str) -> tuple[dict[str, str], str]:
    value, pins_hash = read_json(path, expected_sha256, "source pins")
    if value.get("version") != SOURCE_PINS_VERSION:
        raise ValueError("source pins version mismatch")
    sources = value.get("sources")
    if not isinstance(sources, dict) or set(sources) != set(SOURCE_PATHS):
        raise ValueError("source pins keys mismatch")
    pins = {}
    for label, record in sources.items():
        if not isinstance(record, dict) or set(record) != {"sha256"}:
            raise ValueError(f"source pin {label} must contain only sha256")
        pins[label] = require_sha256(record.get("sha256"), f"source pin {label}")
    return pins, pins_hash


def verify_sources(pins: dict[str, str]) -> dict[str, str]:
    return {
        label: verify_hash(path, pins[label], f"{label} source")
        for label, path in SOURCE_PATHS.items()
    }


def evidence(path: Path, digest: str | None = None) -> dict[str, str]:
    return {
        "path": str(path.resolve()),
        "sha256": digest if digest is not None else sha256_file(path),
    }


def read_roster(
    path: Path, expected_sha256: str, minimum_passes: int
) -> tuple[list[str], str]:
    value, roster_hash = read_json(path, expected_sha256, "reviewer roster")
    if set(value) != {"version", "reviewers"} or value.get("version") != ROSTER_VERSION:
        raise ValueError("reviewer roster contract mismatch")
    records = value.get("reviewers")
    if not isinstance(records, list) or not records:
        raise ValueError("reviewer roster must contain reviewers")
    active_reviewers = []
    seen = set()
    for index, record in enumerate(records, 1):
        if not isinstance(record, dict) or set(record) != {"reviewer_id", "active"}:
            raise ValueError(f"reviewer roster row {index} keys mismatch")
        reviewer_id = str(record.get("reviewer_id") or "").strip()
        if REVIEWER_ID_PATTERN.fullmatch(reviewer_id) is None:
            raise ValueError(f"reviewer roster row {index} has invalid reviewer_id")
        if reviewer_id in seen:
            raise ValueError(f"duplicate reviewer_id: {reviewer_id}")
        seen.add(reviewer_id)
        if not isinstance(record.get("active"), bool):
            raise ValueError(f"reviewer roster row {index} active must be boolean")
        if record["active"]:
            active_reviewers.append(reviewer_id)
    active_reviewers.sort()
    if len(active_reviewers) < minimum_passes:
        raise ValueError(
            "active reviewer count is smaller than required independent passes"
        )
    return active_reviewers, roster_hash


def read_protocol(path: Path, expected_sha256: str) -> tuple[str, str]:
    value, protocol_hash = read_json(path, expected_sha256, "review protocol")
    version = str(value.get("version") or "").strip()
    if not version:
        raise ValueError("review protocol version is empty")
    return version, protocol_hash


def canonical_relative_path(value: Any, label: str) -> str:
    text = str(value or "").strip()
    path = PurePosixPath(text)
    if (
        not text
        or path.is_absolute()
        or "\\" in text
        or any(part in ("", ".", "..") for part in path.parts)
        or path.as_posix() != text
    ):
        raise ValueError(f"{label} is not a canonical safe relative path")
    return text


def create_database(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA synchronous=FULL")
    connection.executescript(
        """
        CREATE TABLE objects (
            audio_ref TEXT PRIMARY KEY,
            object_path TEXT NOT NULL,
            object_sha256 TEXT NOT NULL,
            size_bytes INTEGER NOT NULL
        );
        CREATE TABLE assignments (
            assignment_id TEXT PRIMARY KEY,
            pass_index INTEGER NOT NULL,
            segment_id TEXT NOT NULL,
            reviewer_id TEXT NOT NULL,
            audio_ref TEXT NOT NULL,
            audio_file TEXT NOT NULL,
            object_sha256 TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            text_value TEXT NOT NULL,
            duration_sec REAL NOT NULL,
            speaker_id TEXT NOT NULL,
            source_value TEXT NOT NULL,
            protocol_version TEXT NOT NULL,
            protocol_sha256 TEXT NOT NULL,
            UNIQUE(segment_id, reviewer_id),
            UNIQUE(segment_id, pass_index)
        );
        CREATE INDEX assignments_reviewer_idx
            ON assignments(reviewer_id, segment_id, pass_index);
        """
    )
    return connection


def index_object_ledger(
    connection: sqlite3.Connection, path: Path, commit_interval: int
) -> int:
    rows = 0
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            value = json.loads(line)
            if not isinstance(value, dict) or set(value) != OBJECT_LEDGER_KEYS:
                raise ValueError(f"{path}:{line_number}: object ledger keys mismatch")
            audio_ref = str(value.get("audio_resolved_ref") or "").strip()
            object_path = canonical_relative_path(
                value.get("object_path"), f"{path}:{line_number}: object_path"
            )
            object_sha256 = require_sha256(
                value.get("object_sha256"), f"{path}:{line_number}: object_sha256"
            )
            size_bytes = value.get("size_bytes")
            if (
                not audio_ref
                or isinstance(size_bytes, bool)
                or not isinstance(size_bytes, int)
                or size_bytes < 0
            ):
                raise ValueError(f"{path}:{line_number}: invalid object ledger row")
            try:
                connection.execute(
                    "INSERT INTO objects VALUES (?, ?, ?, ?)",
                    (audio_ref, object_path, object_sha256, size_bytes),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError(f"duplicate object-ledger audio reference: {audio_ref}") from exc
            rows += 1
            if rows % commit_interval == 0:
                connection.commit()
    connection.commit()
    return rows


def selected_reviewers(
    segment_id: str, reviewers: list[str], minimum_passes: int, seed: str
) -> list[str]:
    ranked = sorted(
        reviewers,
        key=lambda reviewer: hashlib.sha256(
            f"{seed}\0{segment_id}\0{reviewer}".encode()
        ).digest(),
    )
    return ranked[:minimum_passes]


def assignment_id(
    segment_id: str,
    reviewer_id: str,
    pass_index: int,
    segments_sha256: str,
    packaging_summary_sha256: str,
    roster_sha256: str,
    protocol_sha256: str,
    seed: str,
) -> str:
    identity = {
        "segment_id": segment_id,
        "reviewer_id": reviewer_id,
        "pass_index": pass_index,
        "segments_sha256": segments_sha256,
        "packaging_summary_sha256": packaging_summary_sha256,
        "roster_sha256": roster_sha256,
        "protocol_sha256": protocol_sha256,
        "seed": seed,
    }
    canonical = json.dumps(identity, sort_keys=True, separators=(",", ":"))
    return "assignment_" + hashlib.sha256(canonical.encode()).hexdigest()


def build_assignments(
    connection: sqlite3.Connection,
    segments_path: Path,
    audio_root: Path,
    reviewers: list[str],
    minimum_passes: int,
    seed: str,
    segments_sha256: str,
    packaging_summary_sha256: str,
    roster_sha256: str,
    protocol_version: str,
    protocol_sha256: str,
    batch_size: int,
    commit_interval: int,
) -> tuple[int, int]:
    parquet = pq.ParquetFile(segments_path)
    missing = sorted(SEGMENT_COLUMNS - set(parquet.schema_arrow.names))
    if missing:
        raise ValueError(f"segment index is missing required columns: {missing}")
    final_rows = 0
    assignment_rows = 0
    audio_root = audio_root.resolve()
    for batch in parquet.iter_batches(
        batch_size=batch_size, columns=sorted(SEGMENT_COLUMNS)
    ):
        for row in batch.to_pylist():
            if row.get("final_accepted") is not True:
                continue
            segment_id = str(row.get("id") or "").strip()
            audio_ref = str(row.get("audio_resolved_ref") or "").strip()
            text_value = str(row.get("text") or "").strip()
            speaker_id = str(row.get("speaker_global_id") or "").strip()
            source = str(row.get("source") or "").strip()
            duration_sec = row.get("duration_sec")
            if (
                not segment_id
                or not audio_ref
                or not text_value
                or not speaker_id
                or not source
                or isinstance(duration_sec, bool)
                or not isinstance(duration_sec, (int, float))
                or float(duration_sec) <= 0
            ):
                raise ValueError(f"invalid final segment row: {segment_id or '<empty>'}")
            object_row = connection.execute(
                "SELECT object_path, object_sha256, size_bytes FROM objects "
                "WHERE audio_ref = ?",
                (audio_ref,),
            ).fetchone()
            if object_row is None:
                raise ValueError(f"missing object-ledger reference: {audio_ref}")
            object_path, object_sha256, size_bytes = object_row
            audio_file = (audio_root / object_path).resolve()
            try:
                audio_file.relative_to(audio_root)
            except ValueError as exc:
                raise ValueError(f"object path escapes audio root: {object_path}") from exc
            if (
                not audio_file.is_file()
                or audio_file.is_symlink()
                or audio_file.stat().st_size != size_bytes
            ):
                raise ValueError(f"staged audio object is unavailable: {object_path}")
            for pass_index, reviewer_id in enumerate(
                selected_reviewers(segment_id, reviewers, minimum_passes, seed), 1
            ):
                identifier = assignment_id(
                    segment_id,
                    reviewer_id,
                    pass_index,
                    segments_sha256,
                    packaging_summary_sha256,
                    roster_sha256,
                    protocol_sha256,
                    seed,
                )
                connection.execute(
                    "INSERT INTO assignments VALUES "
                    "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        identifier,
                        pass_index,
                        segment_id,
                        reviewer_id,
                        audio_ref,
                        str(audio_file),
                        object_sha256,
                        size_bytes,
                        text_value,
                        float(duration_sec),
                        speaker_id,
                        source,
                        protocol_version,
                        protocol_sha256,
                    ),
                )
                assignment_rows += 1
                if assignment_rows % commit_interval == 0:
                    connection.commit()
            final_rows += 1
    connection.commit()
    return final_rows, assignment_rows


def assignment_record(row: tuple[Any, ...]) -> dict[str, Any]:
    return dict(zip(ASSIGNMENT_FIELDS, row, strict=True))


def write_outputs(
    connection: sqlite3.Connection,
    staging_root: Path,
    output_root: Path,
    reviewers: list[str],
) -> tuple[Path, dict[str, dict[str, str]], dict[str, int]]:
    assignments_path = staging_root / "assignments.jsonl"
    with assignments_path.open("x", encoding="utf-8") as handle:
        for row in connection.execute(
            "SELECT assignment_id, pass_index, segment_id, reviewer_id, audio_ref, "
            "audio_file, object_sha256, size_bytes, text_value, duration_sec, "
            "speaker_id, source_value, protocol_version, protocol_sha256 "
            "FROM assignments ORDER BY segment_id, pass_index"
        ):
            handle.write(json.dumps(assignment_record(row), sort_keys=True) + "\n")

    shards_root = staging_root / "reviewer_sheets"
    shards_root.mkdir()
    shard_evidence = {}
    reviewer_counts = {}
    for reviewer_id in reviewers:
        rows = connection.execute(
            "SELECT assignment_id, pass_index, segment_id, audio_file, text_value, "
            "duration_sec, speaker_id, source_value, protocol_version, protocol_sha256 "
            "FROM assignments WHERE reviewer_id = ? "
            "ORDER BY segment_id, pass_index",
            (reviewer_id,),
        ).fetchall()
        reviewer_counts[reviewer_id] = len(rows)
        path = shards_root / f"{reviewer_id}.tsv"
        with path.open("x", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=SHEET_FIELDS, delimiter="\t")
            writer.writeheader()
            for review_index, row in enumerate(rows, 1):
                writer.writerow(
                    {
                        "review_index": review_index,
                        "assignment_id": row[0],
                        "pass_index": row[1],
                        "id": row[2],
                        "audio_file": row[3],
                        "text": row[4],
                        "duration_sec": row[5],
                        "speaker_global_id": row[6],
                        "source": row[7],
                        "review_protocol_version": row[8],
                        "review_protocol_sha256": row[9],
                        "label_audio_clean": "",
                        "label_text_match": "",
                        "label_single_speaker": "",
                        "notes": "",
                    }
                )
        final_path = output_root / "reviewer_sheets" / path.name
        shard_evidence[reviewer_id] = {
            "path": str(final_path),
            "sha256": sha256_file(path),
        }
    return assignments_path, shard_evidence, reviewer_counts


def build(
    packaging_summary_path: Path,
    packaging_summary_sha256: str,
    roster_path: Path,
    roster_sha256: str,
    protocol_path: Path,
    protocol_sha256: str,
    source_pins_path: Path,
    source_pins_sha256: str,
    output_root_path: Path,
    minimum_passes: int = 1,
    assignment_seed: str = "queryable-listening-v1",
    batch_size: int = 65_536,
    commit_interval: int = 10_000,
) -> dict[str, Any]:
    worker_memory_bytes = require_heavy_worker(
        "production queryable listening assignment construction"
    )
    if minimum_passes <= 0 or batch_size <= 0 or commit_interval <= 0:
        raise ValueError("passes, batch size, and commit interval must be positive")
    assignment_seed = assignment_seed.strip()
    if not assignment_seed:
        raise ValueError("assignment seed must not be empty")

    source_pins, source_pins_hash = read_source_pins(
        source_pins_path, source_pins_sha256
    )
    source_hashes = verify_sources(source_pins)
    reviewers, roster_hash = read_roster(
        roster_path, roster_sha256, minimum_passes
    )
    protocol_version, protocol_hash = read_protocol(
        protocol_path, protocol_sha256
    )
    (
        packaging_summary,
        packaging_summary_hash,
        artifacts,
        _,
    ) = package_reader.read_packaging_summary(
        packaging_summary_path, packaging_summary_sha256
    )
    segments_path, segments_hash = artifacts["segments"]
    object_ledger_path, _ = artifacts["object_ledger"]
    object_summary_path, object_summary_hash = artifacts["object_ledger_summary"]
    object_summary, _ = read_json(
        object_summary_path, object_summary_hash, "object ledger summary"
    )
    audio_root = Path(str(object_summary.get("audio_root") or ""))
    if not audio_root.is_absolute() or not audio_root.is_dir():
        raise ValueError("object ledger summary audio root is unavailable")
    if Path(str(object_summary.get("ledger") or "")).resolve() != (
        object_ledger_path.resolve()
    ):
        raise ValueError("object ledger summary path mismatch")

    output_root = output_root_path.absolute()
    output_parent = output_root.parent
    output_parent.mkdir(parents=True, exist_ok=True)
    if output_root.exists() or output_root.is_symlink():
        raise ValueError(f"output root already exists: {output_root}")
    lock_path = output_parent / f".{output_root.name}.listening-assignments.lock"
    try:
        lock_path.mkdir()
    except FileExistsError as exc:
        raise ValueError(f"listening assignment lock already exists: {lock_path}") from exc

    staging_root: Path | None = None
    connection: sqlite3.Connection | None = None
    try:
        staging_root = Path(
            tempfile.mkdtemp(prefix=f".{output_root.name}.tmp-", dir=output_parent)
        )
        database_path = staging_root / "assignments.sqlite3"
        connection = create_database(database_path)
        object_rows = index_object_ledger(
            connection, object_ledger_path, commit_interval
        )
        final_rows, assignment_rows = build_assignments(
            connection,
            segments_path,
            audio_root,
            reviewers,
            minimum_passes,
            assignment_seed,
            segments_hash,
            packaging_summary_hash,
            roster_hash,
            protocol_version,
            protocol_hash,
            batch_size,
            commit_interval,
        )
        expected_final_rows = packaging_summary["final_rows"]
        if final_rows != expected_final_rows or object_rows != expected_final_rows:
            raise ValueError("assignment coverage does not match packaging final rows")
        if assignment_rows != final_rows * minimum_passes:
            raise ValueError("assignment row count does not match required passes")
        assignments_path, shards, reviewer_counts = write_outputs(
            connection, staging_root, output_root, reviewers
        )
        connection.close()
        connection = None
        database_path.unlink()
        for suffix in ("-shm", "-wal"):
            database_path.with_name(database_path.name + suffix).unlink(missing_ok=True)

        inputs = {
            "packaging_summary": evidence(
                packaging_summary_path, packaging_summary_hash
            ),
            "reviewer_roster": evidence(roster_path, roster_hash),
            "review_protocol": evidence(protocol_path, protocol_hash),
            "source_pins": evidence(source_pins_path, source_pins_hash),
        }
        sources = {
            label: evidence(SOURCE_PATHS[label], source_hashes[label])
            for label in sorted(SOURCE_PATHS)
        }
        for label, record in {**inputs, **sources}.items():
            if sha256_file(Path(record["path"])) != record["sha256"]:
                raise ValueError(f"{label} changed before builder completion")
        assignments_final = output_root / assignments_path.name
        counts = list(reviewer_counts.values())
        summary = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "status": "complete",
            "builder_version": BUILDER_VERSION,
            "host": socket.gethostname(),
            "worker_memory_bytes": worker_memory_bytes,
            "output_root": str(output_root),
            "assignment_seed": assignment_seed,
            "minimum_passes": minimum_passes,
            "active_reviewers": reviewers,
            "active_reviewer_count": len(reviewers),
            "final_segments": final_rows,
            "assignment_rows": assignment_rows,
            "minimum_assignments_per_reviewer": min(counts, default=0),
            "maximum_assignments_per_reviewer": max(counts, default=0),
            "assignments": {
                "path": str(assignments_final),
                "sha256": sha256_file(assignments_path),
            },
            "reviewer_sheets": shards,
            "inputs": inputs,
            "sources": sources,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
            "ready_for_human_review": True,
            "production_host_policy": "remote_worker_only_not_orchestration_mac",
            "counting_rule": (
                "Assignment construction is zero-hour operational evidence. "
                "Completed human reviews must still pass the listening audit and v4 receipt."
            ),
        }
        summary_path = staging_root / "summary.json"
        summary_path.write_text(
            json.dumps(summary, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        os.rename(staging_root, output_root)
        staging_root = None
        return summary
    except BaseException:
        if connection is not None:
            connection.close()
        if staging_root is not None:
            shutil.rmtree(staging_root, ignore_errors=True)
        raise
    finally:
        lock_path.rmdir()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--packaging-summary", type=Path, required=True)
    parser.add_argument("--packaging-summary-sha256", required=True)
    parser.add_argument("--reviewer-roster", type=Path, required=True)
    parser.add_argument("--reviewer-roster-sha256", required=True)
    parser.add_argument("--review-protocol", type=Path, required=True)
    parser.add_argument("--review-protocol-sha256", required=True)
    parser.add_argument("--source-pins", type=Path, required=True)
    parser.add_argument("--source-pins-sha256", required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--minimum-passes", type=int, default=1)
    parser.add_argument("--assignment-seed", default="queryable-listening-v1")
    parser.add_argument("--batch-size", type=int, default=65_536)
    parser.add_argument("--commit-interval", type=int, default=10_000)
    args = parser.parse_args()
    summary = build(
        args.packaging_summary,
        args.packaging_summary_sha256,
        args.reviewer_roster,
        args.reviewer_roster_sha256,
        args.review_protocol,
        args.review_protocol_sha256,
        args.source_pins,
        args.source_pins_sha256,
        args.output_root,
        args.minimum_passes,
        args.assignment_seed,
        args.batch_size,
        args.commit_interval,
    )
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
