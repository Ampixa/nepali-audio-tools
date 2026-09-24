#!/usr/bin/env python3
"""Build a checksummed object ledger for final queryable audio rows."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

import pyarrow.compute as pc
import pyarrow.parquet as pq


BUILDER_VERSION = "queryable_audio_object_ledger_builder_v1"
BUILDER_SOURCE_PATH = Path(__file__).resolve()
FINAL_COLUMNS = (
    "id",
    "final_accepted",
    "audio_resolved_ref",
    "retrieval_id",
    "audio_fingerprint",
    "sample_rate",
    "channels",
)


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
    actual = sha256_file(path)
    if actual != expected:
        raise ValueError(
            f"sha256 mismatch for {label} {path}: expected {expected}, got {actual}"
        )
    return actual


def require_text(value: Any, label: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"{label} is empty")
    return text


def canonical_relative_path(value: Any, label: str) -> str:
    text = require_text(value, label)
    relative = Path(text)
    if relative.is_absolute() or ".." in relative.parts or relative.as_posix() != text:
        raise ValueError(f"{label} is not a canonical safe relative path: {text}")
    if text in {".", ""}:
        raise ValueError(f"{label} is not a file path")
    return text


def jsonl_rows(path: Path) -> Iterator[tuple[int, dict[str, Any]]]:
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            value = json.loads(line)
            if not isinstance(value, dict):
                raise ValueError(f"{path}:{line_number}: expected a JSON object")
            yield line_number, value


def initialize_database(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        PRAGMA journal_mode = DELETE;
        PRAGMA synchronous = FULL;
        CREATE TABLE object_map (
            audio_ref TEXT PRIMARY KEY,
            object_path TEXT NOT NULL,
            object_sha256 TEXT NOT NULL,
            size_bytes INTEGER NOT NULL
        );
        CREATE INDEX object_map_path_idx ON object_map(object_path);
        CREATE TABLE final_rows (
            row_order INTEGER PRIMARY KEY,
            segment_id TEXT NOT NULL UNIQUE,
            audio_ref TEXT NOT NULL UNIQUE,
            retrieval_id TEXT NOT NULL,
            audio_fingerprint TEXT NOT NULL,
            sample_rate INTEGER NOT NULL,
            channels INTEGER NOT NULL
        );
        CREATE TABLE disk_files (object_path TEXT PRIMARY KEY);
        CREATE TABLE object_claims (
            object_path TEXT PRIMARY KEY,
            object_sha256 TEXT NOT NULL,
            size_bytes INTEGER NOT NULL
        );
        """
    )


def load_object_map(
    connection: sqlite3.Connection, object_map_path: Path, commit_interval: int
) -> int:
    rows = 0
    for line_number, row in jsonl_rows(object_map_path):
        audio_ref = require_text(
            row.get("audio_resolved_ref"),
            f"{object_map_path}:{line_number}: audio_resolved_ref",
        )
        object_path = canonical_relative_path(
            row.get("object_path"), f"{object_map_path}:{line_number}: object_path"
        )
        object_sha256 = require_sha256(
            row.get("object_sha256"),
            f"{object_map_path}:{line_number}: object_sha256",
        )
        raw_size = row.get("size_bytes")
        try:
            size_bytes = int(raw_size)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"{object_map_path}:{line_number}: size_bytes is not an integer"
            ) from exc
        if size_bytes < 0 or isinstance(raw_size, bool) or size_bytes != raw_size:
            raise ValueError(
                f"{object_map_path}:{line_number}: size_bytes must be a nonnegative JSON integer"
            )
        try:
            connection.execute(
                """
                INSERT INTO object_map(
                    audio_ref, object_path, object_sha256, size_bytes
                ) VALUES (?, ?, ?, ?)
                """,
                (audio_ref, object_path, object_sha256, size_bytes),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError(
                f"duplicate object-map audio reference: {audio_ref}"
            ) from exc
        rows += 1
        if rows % commit_interval == 0:
            connection.commit()
    connection.commit()
    return rows


def load_final_rows(
    connection: sqlite3.Connection, segments_path: Path, batch_size: int
) -> int:
    parquet = pq.ParquetFile(segments_path)
    missing = sorted(set(FINAL_COLUMNS) - set(parquet.schema_arrow.names))
    if missing:
        raise ValueError(f"segments are missing required columns: {missing}")
    final_rows = 0
    for batch in parquet.iter_batches(
        batch_size=batch_size, columns=list(FINAL_COLUMNS)
    ):
        selected = batch.filter(pc.equal(batch["final_accepted"], True))
        for row in selected.to_pylist():
            segment_id = require_text(row.get("id"), "final segment id")
            audio_ref = require_text(
                row.get("audio_resolved_ref"),
                f"final segment {segment_id} audio_resolved_ref",
            )
            retrieval_id = require_text(
                row.get("retrieval_id"), f"final segment {segment_id} retrieval_id"
            )
            fingerprint = require_text(
                row.get("audio_fingerprint"),
                f"final segment {segment_id} audio_fingerprint",
            )
            try:
                sample_rate = int(row.get("sample_rate"))
                channels = int(row.get("channels"))
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"final segment {segment_id} has non-integer format metadata"
                ) from exc
            if sample_rate <= 0 or channels <= 0:
                raise ValueError(
                    f"final segment {segment_id} has non-positive format metadata"
                )
            try:
                connection.execute(
                    """
                    INSERT INTO final_rows(
                        row_order, segment_id, audio_ref, retrieval_id,
                        audio_fingerprint, sample_rate, channels
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        final_rows,
                        segment_id,
                        audio_ref,
                        retrieval_id,
                        fingerprint,
                        sample_rate,
                        channels,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError(
                    f"duplicate final segment ID or audio reference: {segment_id} / {audio_ref}"
                ) from exc
            final_rows += 1
        connection.commit()
    return final_rows


def first_value(connection: sqlite3.Connection, query: str) -> str | None:
    row = connection.execute(query).fetchone()
    return None if row is None else str(row[0])


def reconcile_map(connection: sqlite3.Connection) -> None:
    missing = first_value(
        connection,
        """
        SELECT final_rows.audio_ref
        FROM final_rows LEFT JOIN object_map USING(audio_ref)
        WHERE object_map.audio_ref IS NULL LIMIT 1
        """,
    )
    if missing is not None:
        raise ValueError(f"final audio reference is absent from object map: {missing}")
    orphan = first_value(
        connection,
        """
        SELECT object_map.audio_ref
        FROM object_map LEFT JOIN final_rows USING(audio_ref)
        WHERE final_rows.audio_ref IS NULL LIMIT 1
        """,
    )
    if orphan is not None:
        raise ValueError(f"object-map reference is not final: {orphan}")
    inconsistent_object = first_value(
        connection,
        """
        SELECT object_path FROM object_map
        GROUP BY object_path
        HAVING MIN(object_sha256) != MAX(object_sha256)
           OR MIN(size_bytes) != MAX(size_bytes)
        LIMIT 1
        """,
    )
    if inconsistent_object is not None:
        raise ValueError(
            f"shared object has inconsistent hash or size claims: {inconsistent_object}"
        )


def index_audio_root(connection: sqlite3.Connection, audio_root: Path) -> int:
    if not audio_root.is_dir():
        raise ValueError(f"audio root is not a directory: {audio_root}")
    root = audio_root.resolve()
    files = 0
    for path in root.rglob("*"):
        relative = path.relative_to(root).as_posix()
        if path.is_symlink():
            raise ValueError(f"audio root contains a symlink: {relative}")
        if path.is_dir():
            continue
        if not path.is_file():
            raise ValueError(f"audio root contains a non-regular entry: {relative}")
        connection.execute(
            "INSERT INTO disk_files(object_path) VALUES (?)", (relative,)
        )
        files += 1
        if files % 10_000 == 0:
            connection.commit()
    connection.commit()
    return files


def reconcile_disk(connection: sqlite3.Connection) -> None:
    missing = first_value(
        connection,
        """
        SELECT mapped.object_path
        FROM (SELECT DISTINCT object_path FROM object_map) AS mapped
        LEFT JOIN disk_files USING(object_path)
        WHERE disk_files.object_path IS NULL LIMIT 1
        """,
    )
    if missing is not None:
        raise ValueError(f"mapped audio object is missing from disk: {missing}")
    orphan = first_value(
        connection,
        """
        SELECT disk_files.object_path
        FROM disk_files
        LEFT JOIN (SELECT DISTINCT object_path FROM object_map) AS mapped
          USING(object_path)
        WHERE mapped.object_path IS NULL LIMIT 1
        """,
    )
    if orphan is not None:
        raise ValueError(f"audio-root file is absent from object map: {orphan}")


def hash_objects(connection: sqlite3.Connection, audio_root: Path) -> tuple[int, int]:
    root = audio_root.resolve()
    objects = 0
    total_bytes = 0
    cursor = connection.execute(
        """
        SELECT object_path, MIN(object_sha256), MIN(size_bytes)
        FROM object_map GROUP BY object_path ORDER BY object_path
        """
    )
    for relative, expected_sha256, expected_size in cursor:
        path = root / str(relative)
        before = path.stat()
        if before.st_size != int(expected_size):
            raise ValueError(
                f"audio object size does not match object map: {relative}: "
                f"expected {expected_size}, got {before.st_size}"
            )
        digest = sha256_file(path)
        after = path.stat()
        before_identity = (
            before.st_dev,
            before.st_ino,
            before.st_size,
            before.st_mtime_ns,
        )
        after_identity = (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)
        if before_identity != after_identity:
            raise ValueError(f"audio object changed while hashing: {relative}")
        if digest != expected_sha256:
            raise ValueError(
                f"audio object hash does not match object map: {relative}: "
                f"expected {expected_sha256}, got {digest}"
            )
        connection.execute(
            "INSERT INTO object_claims(object_path, object_sha256, size_bytes) VALUES (?, ?, ?)",
            (relative, digest, after.st_size),
        )
        objects += 1
        total_bytes += after.st_size
        if objects % 1_000 == 0:
            connection.commit()
    connection.commit()
    return objects, total_bytes


def temporary_path(parent: Path, prefix: str) -> Path:
    descriptor, raw_path = tempfile.mkstemp(prefix=prefix, dir=parent)
    os.close(descriptor)
    return Path(raw_path)


def publish_no_replace(temp_path: Path, output_path: Path) -> None:
    os.link(temp_path, output_path)
    temp_path.unlink()


def write_ledger(connection: sqlite3.Connection, temp_path: Path) -> tuple[int, int]:
    rows = 0
    with temp_path.open("w", encoding="utf-8") as handle:
        cursor = connection.execute(
            """
            SELECT
              final_rows.audio_ref,
              final_rows.retrieval_id,
              final_rows.audio_fingerprint,
              object_map.object_path,
              object_claims.object_sha256,
              object_claims.size_bytes,
              final_rows.sample_rate,
              final_rows.channels
            FROM final_rows
            JOIN object_map USING(audio_ref)
            JOIN object_claims USING(object_path)
            ORDER BY final_rows.row_order
            """
        )
        for row in cursor:
            value = {
                "audio_resolved_ref": row[0],
                "retrieval_id": row[1],
                "audio_fingerprint": row[2],
                "object_path": row[3],
                "object_sha256": row[4],
                "size_bytes": row[5],
                "sample_rate": row[6],
                "channels": row[7],
            }
            handle.write(json.dumps(value, ensure_ascii=False, sort_keys=True) + "\n")
            rows += 1
        handle.flush()
        os.fsync(handle.fileno())
    return rows, temp_path.stat().st_size


def build(
    segments_path: Path,
    expected_segments_sha256: str,
    object_map_path: Path,
    expected_object_map_sha256: str,
    audio_root: Path,
    output_ledger_path: Path,
    output_summary_path: Path,
    batch_size: int = 65_536,
    commit_interval: int = 10_000,
) -> dict[str, Any]:
    if batch_size <= 0 or commit_interval <= 0:
        raise ValueError("batch size and commit interval must be positive")
    output_ledger_path.parent.mkdir(parents=True, exist_ok=True)
    output_summary_path.parent.mkdir(parents=True, exist_ok=True)
    if output_ledger_path.exists() or output_summary_path.exists():
        raise ValueError("output ledger and summary paths must not already exist")
    if output_ledger_path.resolve() == output_summary_path.resolve():
        raise ValueError("output ledger and summary paths must be different")
    if output_ledger_path.parent.resolve() != output_summary_path.parent.resolve():
        raise ValueError("ledger and summary must share one output directory")

    segments_hash = verify_hash(segments_path, expected_segments_sha256, "segments")
    object_map_hash = verify_hash(
        object_map_path, expected_object_map_sha256, "object map"
    )
    builder_source_hash = sha256_file(BUILDER_SOURCE_PATH)
    output_parent = output_ledger_path.parent.resolve()
    lock_path = output_parent / f".{output_ledger_path.name}.lock"
    database_path: Path | None = None
    ledger_temp: Path | None = None
    summary_temp: Path | None = None
    try:
        lock_path.mkdir()
    except FileExistsError as exc:
        raise ValueError(f"another ledger builder holds {lock_path}") from exc
    try:
        database_path = temporary_path(output_parent, ".object-ledger-index.")
        ledger_temp = temporary_path(output_parent, ".object-ledger.")
        summary_temp = temporary_path(output_parent, ".object-ledger-summary.")
        connection = sqlite3.connect(database_path)
        try:
            initialize_database(connection)
            map_rows = load_object_map(connection, object_map_path, commit_interval)
            final_rows = load_final_rows(connection, segments_path, batch_size)
            reconcile_map(connection)
            disk_files = index_audio_root(connection, audio_root)
            reconcile_disk(connection)
            unique_objects, unique_object_bytes = hash_objects(connection, audio_root)
            ledger_rows, ledger_bytes = write_ledger(connection, ledger_temp)
        finally:
            connection.close()

        if map_rows != final_rows or ledger_rows != final_rows:
            raise ValueError(
                "object-map, final-row, and ledger counts do not reconcile"
            )
        if sha256_file(segments_path) != segments_hash:
            raise ValueError("segments changed while building object ledger")
        if sha256_file(object_map_path) != object_map_hash:
            raise ValueError("object map changed while building object ledger")
        if sha256_file(BUILDER_SOURCE_PATH) != builder_source_hash:
            raise ValueError("builder source changed while building object ledger")
        ledger_hash = sha256_file(ledger_temp)
        summary = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "status": "complete",
            "builder_version": BUILDER_VERSION,
            "builder_source": str(BUILDER_SOURCE_PATH),
            "builder_source_sha256": builder_source_hash,
            "segments": str(segments_path.resolve()),
            "segments_sha256": segments_hash,
            "object_map": str(object_map_path.resolve()),
            "object_map_sha256": object_map_hash,
            "audio_root": str(audio_root.resolve()),
            "object_map_rows": map_rows,
            "final_rows": final_rows,
            "unique_final_audio_refs": final_rows,
            "disk_files": disk_files,
            "unique_objects": unique_objects,
            "unique_object_bytes": unique_object_bytes,
            "ledger": str(output_ledger_path.resolve()),
            "ledger_sha256": ledger_hash,
            "ledger_bytes": ledger_bytes,
            "ledger_rows": ledger_rows,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
            "ready_for_independent_object_audit": True,
            "counting_rule": (
                "Object-ledger construction counts zero hours. Full independent object, "
                "contract, listening, and counting-receipt audits remain required."
            ),
        }
        with summary_temp.open("w", encoding="utf-8") as handle:
            json.dump(summary, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        publish_no_replace(ledger_temp, output_ledger_path)
        ledger_temp = None
        publish_no_replace(summary_temp, output_summary_path)
        summary_temp = None
        return summary
    finally:
        for path in (database_path, ledger_temp, summary_temp):
            if path is not None:
                path.unlink(missing_ok=True)
        lock_path.rmdir()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--segments", type=Path, required=True)
    parser.add_argument("--segments-sha256", required=True)
    parser.add_argument("--object-map", type=Path, required=True)
    parser.add_argument("--object-map-sha256", required=True)
    parser.add_argument("--audio-root", type=Path, required=True)
    parser.add_argument("--output-ledger", type=Path, required=True)
    parser.add_argument("--output-summary", type=Path, required=True)
    parser.add_argument("--batch-size", type=int, default=65_536)
    parser.add_argument("--commit-interval", type=int, default=10_000)
    args = parser.parse_args()
    summary = build(
        args.segments,
        args.segments_sha256,
        args.object_map,
        args.object_map_sha256,
        args.audio_root,
        args.output_ledger,
        args.output_summary,
        args.batch_size,
        args.commit_interval,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
