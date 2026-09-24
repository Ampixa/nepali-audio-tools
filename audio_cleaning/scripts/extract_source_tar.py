#!/usr/bin/env python3
"""Safely inspect and atomically extract a pinned source tar archive."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import socket
import tarfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any


EXTRACTOR_VERSION = "source_tar_extractor_v1"


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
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


def validate_members(
    archive: tarfile.TarFile, max_members: int, max_uncompressed_bytes: int
) -> tuple[list[tarfile.TarInfo], list[dict[str, Any]], int]:
    members = archive.getmembers()
    if len(members) > max_members:
        raise ValueError(f"archive has {len(members)} members; limit is {max_members}")

    rows: list[dict[str, Any]] = []
    total_bytes = 0
    for member in members:
        path = PurePosixPath(member.name)
        if path.is_absolute() or ".." in path.parts:
            raise ValueError(f"unsafe archive path: {member.name}")
        if not member.name or member.name == ".":
            continue
        if member.issym() or member.islnk():
            raise ValueError(f"archive links are not allowed: {member.name}")
        if not (member.isfile() or member.isdir()):
            raise ValueError(f"unsupported archive member type: {member.name}")
        if member.isfile():
            total_bytes += int(member.size)
            rows.append(
                {
                    "path": member.name,
                    "size_bytes": int(member.size),
                    "suffix": path.suffix.lower(),
                }
            )
    if total_bytes > max_uncompressed_bytes:
        raise ValueError(
            f"archive expands to {total_bytes} bytes; limit is {max_uncompressed_bytes}"
        )
    return members, rows, total_bytes


def extract(
    archive_path: Path,
    expected_sha256: str,
    output_dir: Path,
    file_manifest: Path,
    summary_path: Path,
    job_path: Path,
    max_members: int,
    max_uncompressed_bytes: int,
) -> dict[str, Any]:
    started_at = now()
    job = {
        "job_id": job_path.stem,
        "kind": "safe_source_archive_extraction",
        "status": "running",
        "host": socket.gethostname(),
        "pid": os.getpid(),
        "extractor_version": EXTRACTOR_VERSION,
        "archive": str(archive_path.resolve()),
        "expected_archive_sha256": expected_sha256,
        "output_dir": str(output_dir.resolve()),
        "file_manifest": str(file_manifest.resolve()),
        "summary": str(summary_path.resolve()),
        "started_at": started_at,
        "updated_at": started_at,
        "counted_hours": 0.0,
        "counting_rule": "Safe extraction and byte inventory do not imply corpus acceptance.",
    }
    write_json_atomic(job_path, job)

    temporary = output_dir.with_name(f".{output_dir.name}.tmp-{os.getpid()}")
    try:
        actual_sha256 = sha256_file(archive_path)
        if actual_sha256 != expected_sha256:
            raise ValueError(
                f"archive SHA-256 mismatch: expected {expected_sha256}, got {actual_sha256}"
            )
        if output_dir.exists():
            raise FileExistsError(f"output directory already exists: {output_dir}")
        if temporary.exists():
            shutil.rmtree(temporary)

        with tarfile.open(archive_path, "r:*") as archive:
            members, rows, total_bytes = validate_members(
                archive, max_members, max_uncompressed_bytes
            )
            temporary.mkdir(parents=True)
            archive.extractall(temporary, members=members, filter="data")

        output_dir.parent.mkdir(parents=True, exist_ok=True)
        temporary.replace(output_dir)
        file_manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest_temp = file_manifest.with_suffix(file_manifest.suffix + ".tmp")
        with manifest_temp.open("w", encoding="utf-8") as output:
            for row in sorted(rows, key=lambda value: value["path"]):
                output.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
        manifest_temp.replace(file_manifest)

        suffix_counts = Counter(row["suffix"] or "<none>" for row in rows)
        summary = {
            "status": "complete",
            "extractor_version": EXTRACTOR_VERSION,
            "generated_at": now(),
            "archive": str(archive_path.resolve()),
            "archive_sha256": actual_sha256,
            "archive_bytes": archive_path.stat().st_size,
            "output_dir": str(output_dir.resolve()),
            "file_manifest": str(file_manifest.resolve()),
            "file_manifest_sha256": sha256_file(file_manifest),
            "members": len(members),
            "files": len(rows),
            "uncompressed_file_bytes": total_bytes,
            "suffix_counts": dict(sorted(suffix_counts.items())),
            "safety": {
                "relative_paths_only": True,
                "links_rejected": True,
                "special_files_rejected": True,
                "atomic_output": True,
            },
            "counted_hours": 0.0,
            "counting_rule": "Extraction and byte inventory do not imply corpus acceptance.",
        }
        write_json_atomic(summary_path, summary)
        job.update(
            status="complete",
            updated_at=now(),
            finished_at=now(),
            archive_sha256=actual_sha256,
            output_summary_sha256=sha256_file(summary_path),
            output_file_manifest_sha256=sha256_file(file_manifest),
            files=len(rows),
            uncompressed_file_bytes=total_bytes,
        )
        write_json_atomic(job_path, job)
        return summary
    except Exception as exc:
        if temporary.exists():
            shutil.rmtree(temporary)
        job.update(
            status="failed",
            updated_at=now(),
            finished_at=now(),
            error=f"{type(exc).__name__}: {exc}"[:1000],
        )
        write_json_atomic(job_path, job)
        raise


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--archive-sha256", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--file-manifest", type=Path, required=True)
    parser.add_argument("--summary", type=Path, required=True)
    parser.add_argument("--job", type=Path, required=True)
    parser.add_argument("--max-members", type=int, default=1_000_000)
    parser.add_argument("--max-uncompressed-bytes", type=int, default=10_000_000_000)
    args = parser.parse_args()
    summary = extract(
        args.archive,
        args.archive_sha256,
        args.output_dir,
        args.file_manifest,
        args.summary,
        args.job,
        args.max_members,
        args.max_uncompressed_bytes,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
