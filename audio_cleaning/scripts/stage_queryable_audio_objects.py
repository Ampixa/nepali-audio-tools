#!/usr/bin/env python3
"""Stage hash-pinned final audio objects for queryable corpus packaging."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import stat
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, BinaryIO, Iterator

import pyarrow.compute as pc
import pyarrow.parquet as pq


STAGER_VERSION = "queryable_audio_object_stager_v1"
STAGER_SOURCE_PATH = Path(__file__).resolve()
FINAL_COLUMNS = ("id", "final_accepted", "audio_resolved_ref")
SOURCE_MAP_KEYS = {
    "audio_resolved_ref",
    "source_path",
    "source_sha256",
    "size_bytes",
}
SUPPORTED_AUDIO_SUFFIXES = {
    ".aac",
    ".flac",
    ".m4a",
    ".mp3",
    ".mp4",
    ".ogg",
    ".opus",
    ".wav",
    ".wave",
    ".webm",
}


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
    if (
        relative.is_absolute()
        or ".." in relative.parts
        or relative.as_posix() != text
        or text == "."
    ):
        raise ValueError(f"{label} is not a canonical safe relative path: {text}")
    return text


def canonical_nonnegative_int(value: Any, label: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{label} must be a nonnegative JSON integer")
    return value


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
        CREATE TABLE final_rows (
            row_order INTEGER PRIMARY KEY,
            segment_id TEXT NOT NULL UNIQUE,
            audio_ref TEXT NOT NULL UNIQUE
        );
        CREATE TABLE source_map (
            audio_ref TEXT PRIMARY KEY,
            source_path TEXT NOT NULL,
            source_sha256 TEXT NOT NULL,
            size_bytes INTEGER NOT NULL
        );
        CREATE INDEX source_map_path_idx ON source_map(source_path);
        CREATE TABLE staged_sources (
            source_path TEXT PRIMARY KEY,
            object_path TEXT NOT NULL,
            object_sha256 TEXT NOT NULL,
            size_bytes INTEGER NOT NULL
        );
        """
    )


def load_final_rows(
    connection: sqlite3.Connection,
    segments_path: Path,
    batch_size: int,
    commit_interval: int,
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
            try:
                connection.execute(
                    """
                    INSERT INTO final_rows(row_order, segment_id, audio_ref)
                    VALUES (?, ?, ?)
                    """,
                    (final_rows, segment_id, audio_ref),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError(
                    f"duplicate final segment ID or audio reference: "
                    f"{segment_id} / {audio_ref}"
                ) from exc
            final_rows += 1
            if final_rows % commit_interval == 0:
                connection.commit()
    connection.commit()
    return final_rows


def load_source_map(
    connection: sqlite3.Connection,
    source_map_path: Path,
    commit_interval: int,
) -> int:
    rows = 0
    for line_number, row in jsonl_rows(source_map_path):
        if set(row) != SOURCE_MAP_KEYS:
            missing = sorted(SOURCE_MAP_KEYS - set(row))
            extra = sorted(set(row) - SOURCE_MAP_KEYS)
            raise ValueError(
                f"{source_map_path}:{line_number}: source-map keys do not match; "
                f"missing={missing}, extra={extra}"
            )
        audio_ref = require_text(
            row.get("audio_resolved_ref"),
            f"{source_map_path}:{line_number}: audio_resolved_ref",
        )
        source_path = canonical_relative_path(
            row.get("source_path"),
            f"{source_map_path}:{line_number}: source_path",
        )
        source_sha256 = require_sha256(
            row.get("source_sha256"),
            f"{source_map_path}:{line_number}: source_sha256",
        )
        size_bytes = canonical_nonnegative_int(
            row.get("size_bytes"),
            f"{source_map_path}:{line_number}: size_bytes",
        )
        try:
            connection.execute(
                """
                INSERT INTO source_map(
                    audio_ref, source_path, source_sha256, size_bytes
                ) VALUES (?, ?, ?, ?)
                """,
                (audio_ref, source_path, source_sha256, size_bytes),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError(
                f"duplicate source-map audio reference: {audio_ref}"
            ) from exc
        rows += 1
        if rows % commit_interval == 0:
            connection.commit()
    connection.commit()
    return rows


def validate_coverage(connection: sqlite3.Connection) -> None:
    missing = connection.execute(
        """
        SELECT final_rows.audio_ref
        FROM final_rows LEFT JOIN source_map USING(audio_ref)
        WHERE source_map.audio_ref IS NULL LIMIT 1
        """
    ).fetchone()
    if missing:
        raise ValueError(
            f"final audio reference is absent from source map: {missing[0]}"
        )
    orphan = connection.execute(
        """
        SELECT source_map.audio_ref
        FROM source_map LEFT JOIN final_rows USING(audio_ref)
        WHERE final_rows.audio_ref IS NULL LIMIT 1
        """
    ).fetchone()
    if orphan:
        raise ValueError(f"source-map reference is not final: {orphan[0]}")
    inconsistent = connection.execute(
        """
        SELECT source_path FROM source_map GROUP BY source_path
        HAVING MIN(source_sha256) != MAX(source_sha256)
            OR MIN(size_bytes) != MAX(size_bytes)
        LIMIT 1
        """
    ).fetchone()
    if inconsistent:
        raise ValueError(
            f"shared source path has inconsistent hash or size claims: {inconsistent[0]}"
        )


def require_regular_source(source_root: Path, relative_text: str) -> Path:
    current = source_root
    for part in Path(relative_text).parts:
        current = current / part
        if current.is_symlink():
            raise ValueError(f"source path traverses a symlink: {relative_text}")
    try:
        metadata = current.stat(follow_symlinks=False)
    except FileNotFoundError as exc:
        raise ValueError(f"source object is missing: {relative_text}") from exc
    if not stat.S_ISREG(metadata.st_mode):
        raise ValueError(f"source object is not a regular file: {relative_text}")
    resolved = current.resolve()
    try:
        resolved.relative_to(source_root)
    except ValueError as exc:
        raise ValueError(f"source path escapes source root: {relative_text}") from exc
    return current


def object_relative_path(source_path: str, source_sha256: str) -> str:
    suffix = Path(source_path).suffix.lower()
    if suffix not in SUPPORTED_AUDIO_SUFFIXES:
        raise ValueError(f"source object has unsupported audio suffix: {source_path}")
    return f"{source_sha256[:2]}/{source_sha256}{suffix}"


def stream_and_hash(
    source: Path,
    destination: BinaryIO | None,
    expected_sha256: str,
    expected_size: int,
) -> None:
    before = source.stat(follow_symlinks=False)
    if not stat.S_ISREG(before.st_mode):
        raise ValueError(f"source object is not a regular file: {source}")
    if before.st_size != expected_size:
        raise ValueError(
            f"source object size mismatch for {source}: "
            f"expected {expected_size}, got {before.st_size}"
        )
    digest = hashlib.sha256()
    copied_bytes = 0
    with source.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
            copied_bytes += len(chunk)
            if destination is not None:
                destination.write(chunk)
    after = source.stat(follow_symlinks=False)
    identity_before = (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
    identity_after = (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)
    if identity_before != identity_after:
        raise ValueError(f"source object changed while staging: {source}")
    if copied_bytes != expected_size:
        raise ValueError(
            f"source object byte count mismatch for {source}: "
            f"expected {expected_size}, got {copied_bytes}"
        )
    actual_sha256 = digest.hexdigest()
    if actual_sha256 != expected_sha256:
        raise ValueError(
            f"source object sha256 mismatch for {source}: "
            f"expected {expected_sha256}, got {actual_sha256}"
        )


def stage_one_source(
    source_root: Path,
    audio_root: Path,
    source_path: str,
    source_sha256: str,
    size_bytes: int,
) -> str:
    source = require_regular_source(source_root, source_path)
    object_path = object_relative_path(source_path, source_sha256)
    destination = audio_root / object_path
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        if destination.is_symlink() or not destination.is_file():
            raise ValueError(f"staged object path is not a regular file: {object_path}")
        stream_and_hash(source, None, source_sha256, size_bytes)
        if destination.stat().st_size != size_bytes:
            raise ValueError(f"staged shared object has wrong size: {object_path}")
        if sha256_file(destination) != source_sha256:
            raise ValueError(f"staged shared object has wrong hash: {object_path}")
        return object_path

    file_descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{destination.name}.tmp-", dir=destination.parent
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(file_descriptor, "wb") as output:
            stream_and_hash(source, output, source_sha256, size_bytes)
            output.flush()
            os.fsync(output.fileno())
        os.chmod(temporary, 0o444)
        os.link(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return object_path


def stage_sources(
    connection: sqlite3.Connection,
    source_root: Path,
    audio_root: Path,
    commit_interval: int,
) -> tuple[int, int, int]:
    staged_sources = 0
    for source_path, source_sha256, size_bytes in connection.execute(
        """
        SELECT source_path, MIN(source_sha256), MIN(size_bytes)
        FROM source_map GROUP BY source_path ORDER BY source_path
        """
    ):
        object_path = stage_one_source(
            source_root,
            audio_root,
            source_path,
            source_sha256,
            size_bytes,
        )
        connection.execute(
            """
            INSERT INTO staged_sources(
                source_path, object_path, object_sha256, size_bytes
            ) VALUES (?, ?, ?, ?)
            """,
            (source_path, object_path, source_sha256, size_bytes),
        )
        staged_sources += 1
        if staged_sources % commit_interval == 0:
            connection.commit()
    connection.commit()
    unique_objects, unique_bytes = connection.execute(
        """
        SELECT COUNT(*), COALESCE(SUM(size_bytes), 0)
        FROM (
            SELECT object_path, MIN(size_bytes) AS size_bytes
            FROM staged_sources GROUP BY object_path
        )
        """
    ).fetchone()
    return staged_sources, int(unique_objects), int(unique_bytes)


def write_object_map(connection: sqlite3.Connection, path: Path) -> int:
    rows = 0
    with path.open("x", encoding="utf-8") as handle:
        for audio_ref, object_path, object_sha256, size_bytes in connection.execute(
            """
            SELECT final_rows.audio_ref, staged_sources.object_path,
                   staged_sources.object_sha256, staged_sources.size_bytes
            FROM final_rows
            JOIN source_map USING(audio_ref)
            JOIN staged_sources USING(source_path)
            ORDER BY final_rows.row_order
            """
        ):
            handle.write(
                json.dumps(
                    {
                        "audio_resolved_ref": audio_ref,
                        "object_path": object_path,
                        "object_sha256": object_sha256,
                        "size_bytes": size_bytes,
                    },
                    sort_keys=True,
                )
                + "\n"
            )
            rows += 1
        handle.flush()
        os.fsync(handle.fileno())
    os.chmod(path, 0o444)
    return rows


def write_summary(path: Path, summary: dict[str, Any]) -> None:
    with path.open("x", encoding="utf-8") as handle:
        json.dump(summary, handle, indent=2, sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.chmod(path, 0o444)


def stage(
    segments_path: Path,
    expected_segments_sha256: str,
    source_map_path: Path,
    expected_source_map_sha256: str,
    source_root_path: Path,
    output_package_path: Path,
    batch_size: int = 65_536,
    commit_interval: int = 10_000,
) -> dict[str, Any]:
    if batch_size <= 0 or commit_interval <= 0:
        raise ValueError("batch size and commit interval must be positive")
    segments_hash = verify_hash(segments_path, expected_segments_sha256, "segments")
    source_map_hash = verify_hash(
        source_map_path, expected_source_map_sha256, "source map"
    )
    source_hash = sha256_file(STAGER_SOURCE_PATH)
    source_root = source_root_path.resolve()
    if not source_root.is_dir():
        raise ValueError(f"source root is not a directory: {source_root_path}")

    output_package = output_package_path.absolute()
    output_parent = output_package.parent
    if not output_parent.is_dir():
        raise ValueError(f"output parent is not a directory: {output_parent}")
    lock_path = output_parent / f".{output_package.name}.lock"
    try:
        lock_fd = os.open(lock_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError as exc:
        raise ValueError(f"output package lock already exists: {lock_path}") from exc

    staging_root: Path | None = None
    database_path: Path | None = None
    try:
        os.close(lock_fd)
        if output_package.exists() or output_package.is_symlink():
            raise ValueError(f"output package already exists: {output_package}")
        staging_root = Path(
            tempfile.mkdtemp(prefix=f".{output_package.name}.tmp-", dir=output_parent)
        )
        audio_root = staging_root / "audio"
        audio_root.mkdir()
        database_file = tempfile.NamedTemporaryFile(
            prefix="queryable-audio-stager-",
            suffix=".sqlite",
            dir=output_parent,
            delete=False,
        )
        database_path = Path(database_file.name)
        database_file.close()
        connection = sqlite3.connect(database_path)
        try:
            initialize_database(connection)
            final_rows = load_final_rows(
                connection, segments_path, batch_size, commit_interval
            )
            source_map_rows = load_source_map(
                connection, source_map_path, commit_interval
            )
            validate_coverage(connection)
            staged_source_files, unique_objects, unique_bytes = stage_sources(
                connection, source_root, audio_root, commit_interval
            )
            object_map_path = staging_root / "final_audio_object_map.jsonl"
            object_map_rows = write_object_map(connection, object_map_path)
        finally:
            connection.close()
        if final_rows != source_map_rows or final_rows != object_map_rows:
            raise ValueError(
                "final-row, source-map, and object-map counts do not reconcile"
            )
        if sha256_file(segments_path) != segments_hash:
            raise ValueError("segments changed while staging audio objects")
        if sha256_file(source_map_path) != source_map_hash:
            raise ValueError("source map changed while staging audio objects")
        if sha256_file(STAGER_SOURCE_PATH) != source_hash:
            raise ValueError("stager source changed while staging audio objects")

        object_map_hash = sha256_file(object_map_path)
        summary = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "status": "passed",
            "stager_version": STAGER_VERSION,
            "stager_source": str(STAGER_SOURCE_PATH),
            "stager_source_sha256": source_hash,
            "segments": str(segments_path.resolve()),
            "segments_sha256": segments_hash,
            "source_map": str(source_map_path.resolve()),
            "source_map_sha256": source_map_hash,
            "source_root": str(source_root),
            "output_package": str(output_package),
            "audio_root_relative": "audio",
            "object_map_relative": "final_audio_object_map.jsonl",
            "object_map_sha256": object_map_hash,
            "final_rows": final_rows,
            "source_map_rows": source_map_rows,
            "object_map_rows": object_map_rows,
            "unique_source_files": staged_source_files,
            "unique_objects": unique_objects,
            "unique_object_bytes": unique_bytes,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
            "production_host_policy": "remote_worker_only_not_orchestration_mac",
            "counting_rule": (
                "Staging encoded objects is zero-hour packaging evidence. "
                "The ledger builder, independent audits, and aggregate counting "
                "receipt remain required."
            ),
        }
        write_summary(staging_root / "summary.json", summary)
        os.rename(staging_root, output_package)
        staging_root = None
        return summary
    finally:
        if staging_root is not None:
            shutil.rmtree(staging_root, ignore_errors=True)
        if database_path is not None:
            database_path.unlink(missing_ok=True)
        lock_path.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--segments", type=Path, required=True)
    parser.add_argument("--segments-sha256", required=True)
    parser.add_argument("--source-map", type=Path, required=True)
    parser.add_argument("--source-map-sha256", required=True)
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--output-package", type=Path, required=True)
    parser.add_argument("--batch-size", type=int, default=65_536)
    parser.add_argument("--commit-interval", type=int, default=10_000)
    args = parser.parse_args()
    summary = stage(
        args.segments,
        args.segments_sha256,
        args.source_map,
        args.source_map_sha256,
        args.source_root,
        args.output_package,
        args.batch_size,
        args.commit_interval,
    )
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
