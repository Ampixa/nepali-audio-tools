#!/usr/bin/env python3
"""Run the accepted-audio packaging chain on a checked remote worker."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import socket
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
sys.path.insert(0, str(SCRIPT_DIR.parent))

import audit_queryable_audio_objects as object_auditor  # noqa: E402
import audit_queryable_audio_packaging_chain as packaging_auditor  # noqa: E402
import build_queryable_audio_object_ledger as object_ledger_builder  # noqa: E402
import build_queryable_audio_source_map as source_map_builder  # noqa: E402
import stage_queryable_audio_objects as stager  # noqa: E402
from host_safety import require_heavy_worker  # noqa: E402


RUNNER_VERSION = "queryable_audio_packaging_runner_v1"
SOURCE_PINS_VERSION = "queryable_audio_packaging_runner_source_pins_v1"
RUNNER_SOURCE_PATH = Path(__file__).resolve()
SOURCE_PATHS = {
    "runner": RUNNER_SOURCE_PATH,
    "source_map_builder": source_map_builder.BUILDER_SOURCE_PATH,
    "stager": stager.STAGER_SOURCE_PATH,
    "object_ledger_builder": object_ledger_builder.BUILDER_SOURCE_PATH,
    "object_auditor": object_auditor.AUDITOR_SOURCE_PATH
    if hasattr(object_auditor, "AUDITOR_SOURCE_PATH")
    else SCRIPT_DIR / "audit_queryable_audio_objects.py",
    "packaging_auditor": packaging_auditor.AUDITOR_SOURCE_PATH,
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


def read_source_pins(path: Path, expected_sha256: str) -> tuple[dict[str, str], str]:
    pins_hash = verify_hash(path, expected_sha256, "source pins")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or value.get("version") != SOURCE_PINS_VERSION:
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


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    temporary = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        with temporary.open("x", encoding="utf-8") as handle:
            json.dump(value, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.rename(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def evidence(path: Path, digest: str | None = None) -> dict[str, str]:
    return {
        "path": str(path.resolve()),
        "sha256": digest if digest is not None else sha256_file(path),
    }


def run(
    segments_path: Path,
    segments_sha256: str,
    quality_ledger_path: Path,
    quality_ledger_sha256: str,
    source_root_path: Path,
    source_pins_path: Path,
    source_pins_sha256: str,
    output_root_path: Path,
    batch_size: int = 65_536,
    commit_interval: int = 10_000,
) -> dict[str, Any]:
    worker_memory_bytes = require_heavy_worker(
        "production queryable accepted-audio packaging"
    )
    if batch_size <= 0 or commit_interval <= 0:
        raise ValueError("batch size and commit interval must be positive")

    source_pins, source_pins_hash = read_source_pins(
        source_pins_path, source_pins_sha256
    )
    source_hashes = verify_sources(source_pins)
    segments_hash = verify_hash(segments_path, segments_sha256, "segments")
    quality_ledger_hash = verify_hash(
        quality_ledger_path, quality_ledger_sha256, "quality ledger"
    )

    output_root = output_root_path.absolute()
    output_parent = output_root.parent
    output_parent.mkdir(parents=True, exist_ok=True)
    if output_root.exists() or output_root.is_symlink():
        raise ValueError(f"output root already exists: {output_root}")
    lock_path = output_parent / f".{output_root.name}.packaging-runner.lock"
    try:
        lock_path.mkdir()
    except FileExistsError as exc:
        raise ValueError(f"packaging runner lock already exists: {lock_path}") from exc

    output_created = False
    try:
        output_root.mkdir()
        output_created = True
        source_output = output_root / "source_map"
        source_map = source_output / "final_audio_source_map.jsonl"
        source_map_summary = source_output / "summary.json"
        source_map_builder.build(
            segments_path,
            segments_hash,
            quality_ledger_path,
            quality_ledger_hash,
            source_root_path,
            source_map,
            source_map_summary,
            batch_size,
            commit_interval,
        )

        staged_package = output_root / "staged_package"
        stager.stage(
            segments_path,
            segments_hash,
            source_map,
            sha256_file(source_map),
            source_root_path,
            staged_package,
            batch_size,
            commit_interval,
        )
        stager_summary = staged_package / "summary.json"
        object_map = staged_package / "final_audio_object_map.jsonl"
        audio_root = staged_package / "audio"

        ledger_output = output_root / "object_ledger"
        object_ledger = ledger_output / "accepted_audio_objects.jsonl"
        object_ledger_summary = ledger_output / "summary.json"
        object_ledger_builder.build(
            segments_path,
            segments_hash,
            object_map,
            sha256_file(object_map),
            audio_root,
            object_ledger,
            object_ledger_summary,
            batch_size,
            commit_interval,
        )

        object_audit_path = output_root / "object_audit.json"
        object_audit = object_auditor.audit(
            segments_path,
            object_ledger,
            audio_root,
            expected_segments_sha256=segments_hash,
            expected_ledger_sha256=sha256_file(object_ledger),
            verify_content_hashes=True,
            batch_size=batch_size,
        )
        if object_audit.get("ready_for_counting") is not True:
            raise ValueError("independent object audit did not pass")
        write_json_atomic(object_audit_path, object_audit)

        packaging_audit_path = output_root / "packaging_chain_audit.json"
        packaging_audit = packaging_auditor.audit(
            segments_path,
            segments_hash,
            quality_ledger_path,
            quality_ledger_hash,
            source_map_summary,
            sha256_file(source_map_summary),
            source_map,
            sha256_file(source_map),
            stager_summary,
            sha256_file(stager_summary),
            object_map,
            sha256_file(object_map),
            object_ledger_summary,
            sha256_file(object_ledger_summary),
            object_ledger,
            sha256_file(object_ledger),
            object_audit_path,
            sha256_file(object_audit_path),
            SOURCE_PATHS["source_map_builder"],
            source_hashes["source_map_builder"],
            SOURCE_PATHS["stager"],
            source_hashes["stager"],
            SOURCE_PATHS["object_ledger_builder"],
            source_hashes["object_ledger_builder"],
            SOURCE_PATHS["object_auditor"],
            source_hashes["object_auditor"],
        )
        write_json_atomic(packaging_audit_path, packaging_audit)

        artifacts = {
            "segments": evidence(segments_path, segments_hash),
            "quality_ledger": evidence(quality_ledger_path, quality_ledger_hash),
            "source_pins": evidence(source_pins_path, source_pins_hash),
            "source_map_summary": evidence(source_map_summary),
            "source_map": evidence(source_map),
            "stager_summary": evidence(stager_summary),
            "object_map": evidence(object_map),
            "object_ledger_summary": evidence(object_ledger_summary),
            "object_ledger": evidence(object_ledger),
            "object_audit": evidence(object_audit_path),
            "packaging_chain_audit": evidence(packaging_audit_path),
        }
        sources = {
            label: evidence(SOURCE_PATHS[label], source_hashes[label])
            for label in sorted(SOURCE_PATHS)
        }
        for label, record in {**artifacts, **sources}.items():
            if sha256_file(Path(record["path"])) != record["sha256"]:
                raise ValueError(f"{label} changed before runner completion")

        summary = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "status": "complete",
            "runner_version": RUNNER_VERSION,
            "host": socket.gethostname(),
            "worker_memory_bytes": worker_memory_bytes,
            "output_root": str(output_root),
            "final_rows": packaging_audit["final_rows"],
            "unique_objects": packaging_audit["unique_objects"],
            "unique_object_bytes": packaging_audit["unique_object_bytes"],
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
            "artifacts": artifacts,
            "sources": sources,
            "ready_for_listening_and_counting_receipt": True,
            "production_host_policy": "remote_worker_only_not_orchestration_mac",
            "counting_rule": (
                "Packaging-runner completion is zero-hour provenance evidence. "
                "A passed listening audit and v3 aggregate receipt remain required."
            ),
        }
        write_json_atomic(output_root / "summary.json", summary)
        return summary
    except BaseException:
        if output_created:
            shutil.rmtree(output_root, ignore_errors=True)
        raise
    finally:
        lock_path.rmdir()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--segments", type=Path, required=True)
    parser.add_argument("--segments-sha256", required=True)
    parser.add_argument("--quality-ledger", type=Path, required=True)
    parser.add_argument("--quality-ledger-sha256", required=True)
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--source-pins", type=Path, required=True)
    parser.add_argument("--source-pins-sha256", required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--batch-size", type=int, default=65_536)
    parser.add_argument("--commit-interval", type=int, default=10_000)
    args = parser.parse_args()
    summary = run(
        args.segments,
        args.segments_sha256,
        args.quality_ledger,
        args.quality_ledger_sha256,
        args.source_root,
        args.source_pins,
        args.source_pins_sha256,
        args.output_root,
        args.batch_size,
        args.commit_interval,
    )
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
