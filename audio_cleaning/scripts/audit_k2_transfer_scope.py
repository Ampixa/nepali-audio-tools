#!/usr/bin/env python3
"""Verify that k2 top-level source state is covered by transfer manifests."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shlex
import subprocess
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any


AUDIT_VERSION = "k2_transfer_scope_v2"
REMOTE_ENTRY_TYPES = {"d", "f", "o"}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    try:
        temporary.write_text(
            json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def read_manifest(path: Path) -> tuple[list[str], list[str]]:
    directories: list[str] = []
    files: list[str] = []
    for line_number, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        value = raw_line.strip()
        if not value or value.startswith("#"):
            continue
        is_directory = value.endswith("/")
        normalized = value.rstrip("/")
        parsed = PurePosixPath(normalized)
        if parsed.is_absolute() or len(parsed.parts) != 1 or normalized in {".", ".."}:
            raise ValueError(f"{path}:{line_number}: expected one top-level relative path")
        (directories if is_directory else files).append(normalized)
    return directories, files


def parse_remote_scope(
    payload: bytes,
    source_root: str,
) -> tuple[set[str], set[str], set[str]]:
    root = PurePosixPath(source_root)
    if not root.is_absolute() or str(root) == "/":
        raise ValueError("source root must be an absolute path below /")
    fields = payload.split(b"\0")
    if fields and fields[-1] == b"":
        fields.pop()
    if len(fields) % 2:
        raise ValueError("remote scope output has an incomplete type/path record")

    entry_types: dict[str, str] = {}
    for offset in range(0, len(fields), 2):
        try:
            entry_type = fields[offset].decode("ascii")
            raw_path = fields[offset + 1].decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError("remote scope output is not valid UTF-8") from exc
        if entry_type not in REMOTE_ENTRY_TYPES:
            raise ValueError(f"remote scope output has unknown entry type {entry_type!r}")
        path = PurePosixPath(raw_path)
        if path.parent != root or not path.name:
            raise ValueError(f"remote scope output is outside the source root: {raw_path!r}")
        if path.name in entry_types:
            raise ValueError(f"remote scope output repeats top-level entry {path.name!r}")
        entry_types[path.name] = entry_type

    listed_all = set(entry_types)
    listed_directories = {
        name for name, entry_type in entry_types.items() if entry_type == "d"
    }
    listed_files = {name for name, entry_type in entry_types.items() if entry_type == "f"}
    return listed_all, listed_directories, listed_files


def build_remote_find_command(source_root: str) -> list[str]:
    return [
        "find",
        source_root,
        "-mindepth",
        "1",
        "-maxdepth",
        "1",
        "(",
        "-type",
        "d",
        "-exec",
        "printf",
        r"d\000%s\000",
        "{}",
        "+",
        "-o",
        "-type",
        "f",
        "-exec",
        "printf",
        r"f\000%s\000",
        "{}",
        "+",
        "-o",
        "-exec",
        "printf",
        r"o\000%s\000",
        "{}",
        "+",
        ")",
    ]


def capture_remote_scope(
    ssh_host: str,
    source_root: str,
    ssh_identity: Path | None = None,
    timeout_sec: int = 120,
) -> tuple[set[str], set[str], set[str]]:
    if not ssh_host or ssh_host.startswith("-") or any(
        ord(character) < 32 for character in ssh_host
    ):
        raise ValueError("SSH host is empty or contains unsafe characters")
    if timeout_sec <= 0:
        raise ValueError("SSH timeout must be positive")
    root = PurePosixPath(source_root)
    if not root.is_absolute() or str(root) == "/":
        raise ValueError("source root must be an absolute path below /")

    command = [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=15",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "ServerAliveInterval=30",
        "-o",
        "ServerAliveCountMax=3",
    ]
    if ssh_identity is not None:
        command.extend(["-i", str(ssh_identity), "-o", "IdentitiesOnly=yes"])
    find_command = build_remote_find_command(source_root)
    command.extend([ssh_host, shlex.join(find_command)])
    result = subprocess.run(
        command,
        check=True,
        capture_output=True,
        timeout=timeout_sec,
    )
    return parse_remote_scope(result.stdout, source_root)


def build_audit(
    manifest_paths: list[Path],
    listed_directories: set[str],
    listed_files: set[str],
    listed_all: set[str],
    excluded_directories: set[str],
    ssh_host: str,
    source_root: str,
) -> dict[str, Any]:
    manifest_directories: list[str] = []
    manifest_files: list[str] = []
    manifest_records = []
    for path in manifest_paths:
        directories, files = read_manifest(path)
        manifest_directories.extend(directories)
        manifest_files.extend(files)
        manifest_records.append(
            {
                "path": str(path.resolve()),
                "sha256": sha256_file(path),
                "directory_entries": len(directories),
                "file_entries": len(files),
            }
        )

    directory_counts = Counter(manifest_directories)
    file_counts = Counter(manifest_files)
    duplicate_entries = sorted(
        name
        for name, count in (directory_counts + file_counts).items()
        if count > 1
    )
    included_directories = set(manifest_directories)
    included_files = set(manifest_files)
    special_entries = listed_all - listed_directories - listed_files
    missing_directories = included_directories - listed_directories
    missing_files = included_files - listed_files
    unexpected_directories = listed_directories - included_directories - excluded_directories
    unexpected_files = listed_files - included_files
    stale_exclusions = excluded_directories - listed_directories
    type_conflicts = (included_directories & listed_files) | (included_files & listed_directories)
    differences = {
        "duplicate_manifest_entries": duplicate_entries,
        "missing_directories": sorted(missing_directories),
        "missing_files": sorted(missing_files),
        "unexpected_directories": sorted(unexpected_directories),
        "unexpected_files": sorted(unexpected_files),
        "stale_excluded_directories": sorted(stale_exclusions),
        "special_top_level_entries": sorted(special_entries),
        "type_conflicts": sorted(type_conflicts),
    }
    verified = not any(differences.values())
    return {
        "status": "verified" if verified else "differences_found",
        "audit_version": AUDIT_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_host": ssh_host,
        "source_root": source_root,
        "manifests": manifest_records,
        "counts": {
            "listed_directories": len(listed_directories),
            "listed_files": len(listed_files),
            "included_directories": len(included_directories),
            "included_files": len(included_files),
            "excluded_directories": len(excluded_directories),
        },
        "included_directories": sorted(included_directories),
        "included_files": sorted(included_files),
        "excluded_directories": sorted(excluded_directories),
        "differences": differences,
        "candidate_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": "Transfer coverage is preservation evidence and does not imply corpus acceptance.",
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ssh-host", required=True)
    parser.add_argument("--ssh-identity", type=Path)
    parser.add_argument("--source-root", required=True)
    parser.add_argument("--manifest", type=Path, action="append", required=True)
    parser.add_argument("--exclude-dir", action="append", default=[])
    parser.add_argument("--ssh-timeout-sec", type=int, default=120)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    listed_all, listed_directories, listed_files = capture_remote_scope(
        args.ssh_host,
        args.source_root,
        args.ssh_identity,
        args.ssh_timeout_sec,
    )
    audit = build_audit(
        args.manifest,
        listed_directories,
        listed_files,
        listed_all,
        set(args.exclude_dir),
        args.ssh_host,
        args.source_root,
    )
    write_json_atomic(args.output, audit)
    print(json.dumps(audit, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if audit["status"] == "verified" else 2


if __name__ == "__main__":
    raise SystemExit(main())
