#!/usr/bin/env python3
"""Build a hash-pinned stager source map from final quality evidence."""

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


BUILDER_VERSION = "queryable_audio_source_map_builder_v1"
BUILDER_SOURCE_PATH = Path(__file__).resolve()
QUALITY_POLICY_VERSION = "tts_final_quality_v1"
FINAL_COLUMNS = (
    "id",
    "final_accepted",
    "audio_resolved_ref",
    "sample_rate",
    "channels",
    "quality_cleanliness",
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


def positive_json_int(value: Any, label: str) -> int:
    if type(value) is not int or value <= 0:
        raise ValueError(f"{label} must be a positive JSON integer")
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
            audio_ref TEXT NOT NULL UNIQUE,
            sample_rate INTEGER NOT NULL,
            channels INTEGER NOT NULL,
            source_path TEXT,
            source_sha256 TEXT,
            size_bytes INTEGER
        );
        CREATE INDEX final_rows_source_path_idx ON final_rows(source_path);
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
            sample_rate = positive_json_int(
                row.get("sample_rate"), f"final segment {segment_id} sample_rate"
            )
            channels = positive_json_int(
                row.get("channels"), f"final segment {segment_id} channels"
            )
            if str(row.get("quality_cleanliness") or "").strip() != "clean":
                raise ValueError(f"final segment {segment_id} is not quality-clean")
            try:
                connection.execute(
                    """
                    INSERT INTO final_rows(
                        row_order, segment_id, audio_ref, sample_rate, channels
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (final_rows, segment_id, audio_ref, sample_rate, channels),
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


def relative_source_path(value: Any, source_root: Path, label: str) -> str:
    text = require_text(value, label)
    path = Path(text)
    if not path.is_absolute() or path.as_posix() != text or ".." in path.parts:
        raise ValueError(f"{label} is not a canonical absolute path: {text}")
    try:
        relative = path.relative_to(source_root)
    except ValueError as exc:
        raise ValueError(f"{label} is outside source root: {text}") from exc
    relative_text = relative.as_posix()
    if relative_text in {"", "."}:
        raise ValueError(f"{label} does not identify a source file")
    return relative_text


def bind_quality_ledger(
    connection: sqlite3.Connection,
    quality_ledger_path: Path,
    source_root: Path,
    commit_interval: int,
) -> tuple[int, int]:
    ledger_rows = 0
    matched_rows = 0
    for line_number, row in jsonl_rows(quality_ledger_path):
        row_id = require_text(row.get("id"), f"{quality_ledger_path}:{line_number}: id")
        final = connection.execute(
            """
            SELECT sample_rate, channels, source_path
            FROM final_rows WHERE segment_id = ?
            """,
            (row_id,),
        ).fetchone()
        ledger_rows += 1
        if final is None:
            continue
        if final[2] is not None:
            raise ValueError(
                f"duplicate quality-ledger row for final segment: {row_id}"
            )
        if row.get("quality_pass") is not True:
            raise ValueError(f"final segment {row_id} lacks quality_pass evidence")
        if (
            str(row.get("quality_policy_version") or "").strip()
            != QUALITY_POLICY_VERSION
        ):
            raise ValueError(f"final segment {row_id} quality policy version mismatch")
        if str(row.get("quality_cleanliness") or "").strip() != "clean":
            raise ValueError(f"final segment {row_id} quality ledger is not clean")
        quality_sample_rate = positive_json_int(
            row.get("sample_rate"),
            f"quality-ledger row {row_id} sample_rate",
        )
        quality_channels = positive_json_int(
            row.get("channels"), f"quality-ledger row {row_id} channels"
        )
        if quality_sample_rate != final[0] or quality_channels != final[1]:
            raise ValueError(f"final segment {row_id} format metadata mismatch")
        source_path = relative_source_path(
            row.get("resolved_audio_path"),
            source_root,
            f"quality-ledger row {row_id} resolved_audio_path",
        )
        source_sha256 = require_sha256(
            row.get("audio_sha256"), f"quality-ledger row {row_id} audio_sha256"
        )
        size_bytes = positive_json_int(
            row.get("audio_bytes"), f"quality-ledger row {row_id} audio_bytes"
        )
        connection.execute(
            """
            UPDATE final_rows
            SET source_path = ?, source_sha256 = ?, size_bytes = ?
            WHERE segment_id = ?
            """,
            (source_path, source_sha256, size_bytes, row_id),
        )
        matched_rows += 1
        if ledger_rows % commit_interval == 0:
            connection.commit()
    connection.commit()
    return ledger_rows, matched_rows


def validate_bindings(connection: sqlite3.Connection) -> None:
    missing = connection.execute(
        "SELECT segment_id FROM final_rows WHERE source_path IS NULL LIMIT 1"
    ).fetchone()
    if missing:
        raise ValueError(f"final segment is absent from quality ledger: {missing[0]}")
    inconsistent = connection.execute(
        """
        SELECT source_path FROM final_rows GROUP BY source_path
        HAVING MIN(source_sha256) != MAX(source_sha256)
            OR MIN(size_bytes) != MAX(size_bytes)
        LIMIT 1
        """
    ).fetchone()
    if inconsistent:
        raise ValueError(
            f"shared source path has inconsistent hash or size evidence: {inconsistent[0]}"
        )


def temporary_path(parent: Path, prefix: str) -> Path:
    descriptor, name = tempfile.mkstemp(prefix=prefix, dir=parent)
    os.close(descriptor)
    return Path(name)


def publish_no_replace(temporary: Path, destination: Path) -> None:
    try:
        os.link(temporary, destination)
    except FileExistsError as exc:
        raise ValueError(f"output already exists: {destination}") from exc
    temporary.unlink()


def write_source_map(connection: sqlite3.Connection, path: Path) -> int:
    rows = 0
    with path.open("w", encoding="utf-8") as handle:
        for audio_ref, source_path, source_sha256, size_bytes in connection.execute(
            """
            SELECT audio_ref, source_path, source_sha256, size_bytes
            FROM final_rows ORDER BY row_order
            """
        ):
            handle.write(
                json.dumps(
                    {
                        "audio_resolved_ref": audio_ref,
                        "source_path": source_path,
                        "source_sha256": source_sha256,
                        "size_bytes": size_bytes,
                    },
                    sort_keys=True,
                )
                + "\n"
            )
            rows += 1
        handle.flush()
        os.fsync(handle.fileno())
    return rows


def build(
    segments_path: Path,
    expected_segments_sha256: str,
    quality_ledger_path: Path,
    expected_quality_ledger_sha256: str,
    source_root_path: Path,
    output_source_map_path: Path,
    output_summary_path: Path,
    batch_size: int = 65_536,
    commit_interval: int = 10_000,
) -> dict[str, Any]:
    if batch_size <= 0 or commit_interval <= 0:
        raise ValueError("batch size and commit interval must be positive")
    output_source_map_path.parent.mkdir(parents=True, exist_ok=True)
    output_summary_path.parent.mkdir(parents=True, exist_ok=True)
    if output_source_map_path.exists() or output_summary_path.exists():
        raise ValueError("output source map and summary paths must not already exist")
    if output_source_map_path.resolve() == output_summary_path.resolve():
        raise ValueError("output source map and summary paths must be different")
    if output_source_map_path.parent.resolve() != output_summary_path.parent.resolve():
        raise ValueError("source map and summary must share one output directory")

    segments_hash = verify_hash(segments_path, expected_segments_sha256, "segments")
    quality_ledger_hash = verify_hash(
        quality_ledger_path,
        expected_quality_ledger_sha256,
        "quality ledger",
    )
    builder_source_hash = sha256_file(BUILDER_SOURCE_PATH)
    source_root = source_root_path.resolve()
    if not source_root.is_dir():
        raise ValueError(f"source root is not a directory: {source_root_path}")

    output_parent = output_source_map_path.parent.resolve()
    lock_path = output_parent / f".{output_source_map_path.name}.lock"
    database_path: Path | None = None
    source_map_temp: Path | None = None
    summary_temp: Path | None = None
    try:
        lock_path.mkdir()
    except FileExistsError as exc:
        raise ValueError(f"another source-map builder holds {lock_path}") from exc
    try:
        database_path = temporary_path(output_parent, ".source-map-index.")
        source_map_temp = temporary_path(output_parent, ".source-map.")
        summary_temp = temporary_path(output_parent, ".source-map-summary.")
        connection = sqlite3.connect(database_path)
        try:
            initialize_database(connection)
            final_rows = load_final_rows(
                connection, segments_path, batch_size, commit_interval
            )
            quality_rows, matched_rows = bind_quality_ledger(
                connection,
                quality_ledger_path,
                source_root,
                commit_interval,
            )
            validate_bindings(connection)
            source_map_rows = write_source_map(connection, source_map_temp)
        finally:
            connection.close()
        if source_map_rows != final_rows or matched_rows != final_rows:
            raise ValueError(
                "final-row, matched-quality, and source-map counts do not reconcile"
            )
        if sha256_file(segments_path) != segments_hash:
            raise ValueError("segments changed while building source map")
        if sha256_file(quality_ledger_path) != quality_ledger_hash:
            raise ValueError("quality ledger changed while building source map")
        if sha256_file(BUILDER_SOURCE_PATH) != builder_source_hash:
            raise ValueError("source-map builder changed while running")

        source_map_hash = sha256_file(source_map_temp)
        summary = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "status": "complete",
            "builder_version": BUILDER_VERSION,
            "builder_source": str(BUILDER_SOURCE_PATH),
            "builder_source_sha256": builder_source_hash,
            "segments": str(segments_path.resolve()),
            "segments_sha256": segments_hash,
            "quality_ledger": str(quality_ledger_path.resolve()),
            "quality_ledger_sha256": quality_ledger_hash,
            "quality_policy_version": QUALITY_POLICY_VERSION,
            "source_root": str(source_root),
            "quality_ledger_rows": quality_rows,
            "matched_quality_rows": matched_rows,
            "final_rows": final_rows,
            "source_map": str(output_source_map_path.resolve()),
            "source_map_sha256": source_map_hash,
            "source_map_rows": source_map_rows,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
            "ready_for_remote_object_staging": True,
            "production_host_policy": "remote_worker_only_not_orchestration_mac",
            "counting_rule": (
                "Source-map construction is zero-hour provenance evidence. "
                "Remote staging, ledger construction, independent audits, and "
                "an aggregate counting receipt remain required."
            ),
        }
        with summary_temp.open("w", encoding="utf-8") as handle:
            json.dump(summary, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        publish_no_replace(source_map_temp, output_source_map_path)
        source_map_temp = None
        publish_no_replace(summary_temp, output_summary_path)
        summary_temp = None
        return summary
    finally:
        for path in (database_path, source_map_temp, summary_temp):
            if path is not None:
                path.unlink(missing_ok=True)
        lock_path.rmdir()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--segments", type=Path, required=True)
    parser.add_argument("--segments-sha256", required=True)
    parser.add_argument("--quality-ledger", type=Path, required=True)
    parser.add_argument("--quality-ledger-sha256", required=True)
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--output-source-map", type=Path, required=True)
    parser.add_argument("--output-summary", type=Path, required=True)
    parser.add_argument("--batch-size", type=int, default=65_536)
    parser.add_argument("--commit-interval", type=int, default=10_000)
    args = parser.parse_args()
    summary = build(
        args.segments,
        args.segments_sha256,
        args.quality_ledger,
        args.quality_ledger_sha256,
        args.source_root,
        args.output_source_map,
        args.output_summary,
        args.batch_size,
        args.commit_interval,
    )
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
