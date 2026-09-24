#!/usr/bin/env python3
"""Build a deterministic manifest for a validated review-progress history."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
sys.path.insert(0, str(SCRIPT_DIR.parent))

import audit_queryable_listening_review_progress_chain as chain_auditor  # noqa: E402
from host_safety import require_heavy_worker  # noqa: E402


MANIFEST_BUILDER_VERSION = (
    "queryable_listening_review_progress_chain_manifest_builder_v1"
)
SOURCE_PINS_VERSION = (
    "queryable_listening_review_progress_chain_manifest_builder_source_pins_v1"
)
MANIFEST_BUILDER_SOURCE_PATH = Path(__file__).resolve()
SOURCE_PATHS = {
    **chain_auditor.SOURCE_PATHS,
    "manifest_builder": MANIFEST_BUILDER_SOURCE_PATH,
}
MANIFEST_FILENAME = "chain_manifest.json"
SUMMARY_FILENAME = "summary.json"
PROGRESS_PATTERN = re.compile(r"^progress-(?P<sequence>[0-9]{6})\.json$")
CONTINUITY_PATTERN = re.compile(
    r"^continuity-(?P<before>[0-9]{6})-(?P<after>[0-9]{6})\.json$"
)


sha256_file = chain_auditor.sha256_file
require_sha256 = chain_auditor.require_sha256
verify_hash = chain_auditor.verify_hash
evidence = chain_auditor.evidence


def read_source_pins(path: Path, expected_sha256: str) -> tuple[dict[str, str], str]:
    pins_hash = verify_hash(path, expected_sha256, "source pins")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or set(value) != {"version", "sources"}:
        raise ValueError("source pins keys mismatch")
    if value.get("version") != SOURCE_PINS_VERSION:
        raise ValueError("source pins version mismatch")
    sources = value.get("sources")
    if not isinstance(sources, dict) or set(sources) != set(SOURCE_PATHS):
        raise ValueError("source pins source keys mismatch")
    result = {}
    for label, record in sources.items():
        if not isinstance(record, dict) or set(record) != {"sha256"}:
            raise ValueError(f"source pin {label} must contain only sha256")
        result[label] = require_sha256(record.get("sha256"), f"source pin {label}")
    return result, pins_hash


def verify_sources(pins: dict[str, str]) -> dict[str, str]:
    return {
        label: verify_hash(path, pins[label], f"{label} source")
        for label, path in SOURCE_PATHS.items()
    }


def discover_history(
    history_root: Path,
) -> tuple[list[Path], list[Path], list[str]]:
    entries = sorted(history_root.iterdir(), key=lambda path: path.name)
    if not entries:
        raise ValueError("progress history root is empty")
    for path in entries:
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"progress history entry is not a regular file: {path.name}")

    progress_by_sequence: dict[int, Path] = {}
    continuity_by_link: dict[tuple[int, int], Path] = {}
    for path in entries:
        progress_match = PROGRESS_PATTERN.fullmatch(path.name)
        if progress_match is not None:
            sequence = int(progress_match.group("sequence"))
            if sequence < 1:
                raise ValueError("progress history sequences must start at one")
            progress_by_sequence[sequence] = path.resolve()
            continue
        continuity_match = CONTINUITY_PATTERN.fullmatch(path.name)
        if continuity_match is not None:
            before = int(continuity_match.group("before"))
            after = int(continuity_match.group("after"))
            if before < 1 or after != before + 1:
                raise ValueError(f"invalid continuity history link: {path.name}")
            continuity_by_link[(before, after)] = path.resolve()
            continue
        raise ValueError(f"unexpected progress history entry: {path.name}")

    if not progress_by_sequence:
        raise ValueError("progress history contains no progress reports")
    cycle_count = max(progress_by_sequence)
    expected_sequences = set(range(1, cycle_count + 1))
    actual_sequences = set(progress_by_sequence)
    if actual_sequences != expected_sequences:
        raise ValueError(
            "progress history sequence gap: "
            f"missing={sorted(expected_sequences - actual_sequences)}"
        )
    expected_links = {(sequence - 1, sequence) for sequence in range(2, cycle_count + 1)}
    actual_links = set(continuity_by_link)
    if actual_links != expected_links:
        raise ValueError(
            "progress history continuity coverage mismatch: "
            f"missing={sorted(expected_links - actual_links)}, "
            f"unexpected={sorted(actual_links - expected_links)}"
        )
    progress_paths = [progress_by_sequence[index] for index in range(1, cycle_count + 1)]
    continuity_paths = [
        continuity_by_link[(index - 1, index)] for index in range(2, cycle_count + 1)
    ]
    return progress_paths, continuity_paths, [path.name for path in entries]


def validate_history(
    progress_paths: list[Path],
    continuity_paths: list[Path],
    source_hashes: dict[str, str],
) -> tuple[
    list[dict[str, Any]],
    list[tuple[dict[str, Any], str]],
    list[tuple[str, Path, str]],
]:
    progress_reports = []
    closing_records: list[tuple[str, Path, str]] = []
    for sequence, path in enumerate(progress_paths, 1):
        digest = sha256_file(path)
        report = chain_auditor.continuity_auditor.read_progress_report(
            path,
            digest,
            source_hashes,
            f"cycle {sequence}",
        )
        progress_reports.append(report)
        closing_records.append((f"progress_report_{sequence:06d}", path, digest))
        closing_records.extend(
            (f"progress_{sequence:06d}_{name}", record_path, record_hash)
            for name, record_path, record_hash in report["evidence_records"]
        )

    continuity_reports = []
    continuity_source_pins: tuple[str, str] | None = None
    for index, path in enumerate(continuity_paths, 1):
        before = progress_reports[index - 1]
        after = progress_reports[index]
        comparison = chain_auditor.continuity_auditor.compare_reports(before, after)
        digest = sha256_file(path)
        report, report_hash, records = chain_auditor.validate_continuity_report(
            path,
            digest,
            before,
            after,
            comparison,
            source_hashes,
            f"cycle {index + 1}",
        )
        current_pins = (
            report["inputs"]["source_pins"]["path"],
            report["inputs"]["source_pins"]["sha256"],
        )
        if continuity_source_pins is None:
            continuity_source_pins = current_pins
        elif current_pins != continuity_source_pins:
            raise ValueError("continuity source pins changed within progress history")
        continuity_reports.append((report, report_hash))
        closing_records.append((f"continuity_report_{index:06d}", path, report_hash))
        closing_records.extend(
            (f"continuity_{index:06d}_{name}", record_path, record_hash)
            for name, record_path, record_hash in records
        )
    return progress_reports, continuity_reports, closing_records


def build(
    history_root_value: Path,
    source_pins_path: Path,
    source_pins_sha256: str,
    output_root_value: Path,
) -> dict[str, Any]:
    worker_memory_bytes = require_heavy_worker(
        "production queryable listening review progress chain manifest construction"
    )
    source_pins, source_pins_hash = read_source_pins(
        source_pins_path, source_pins_sha256
    )
    source_hashes = verify_sources(source_pins)
    history_root = chain_auditor.require_history_root(history_root_value)
    progress_paths, continuity_paths, initial_names = discover_history(history_root)
    progress_reports, continuity_reports, history_closing_records = validate_history(
        progress_paths, continuity_paths, source_hashes
    )

    output_root = output_root_value.resolve()
    if output_root == history_root or output_root.is_relative_to(history_root):
        raise ValueError("manifest output root must be outside the history root")
    output_parent = output_root.parent
    output_parent.mkdir(parents=True, exist_ok=True)
    if os.path.lexists(output_root):
        raise ValueError(f"output root already exists: {output_root}")
    lock_path = output_parent / f".{output_root.name}.progress-chain-manifest.lock"
    try:
        lock_path.mkdir()
    except FileExistsError as exc:
        raise ValueError(f"progress chain manifest lock already exists: {lock_path}") from exc

    staging_root: Path | None = None
    try:
        staging_root = Path(
            tempfile.mkdtemp(prefix=f".{output_root.name}.staging-", dir=output_parent)
        )
        cycles = []
        history = []
        for sequence, (path, progress) in enumerate(
            zip(progress_paths, progress_reports, strict=True), 1
        ):
            progress_hash = progress["sha256"]
            continuity_path = None if sequence == 1 else continuity_paths[sequence - 2]
            continuity_hash = (
                None if sequence == 1 else continuity_reports[sequence - 2][1]
            )
            cycles.append(
                {
                    "sequence": sequence,
                    "progress_report": str(path),
                    "progress_report_sha256": progress_hash,
                    "continuity_from_previous": (
                        None if continuity_path is None else str(continuity_path)
                    ),
                    "continuity_from_previous_sha256": continuity_hash,
                }
            )
            history.append(
                {
                    "sequence": sequence,
                    "progress_report": evidence(path, progress_hash),
                    "continuity_from_previous": (
                        None
                        if continuity_path is None
                        else evidence(continuity_path, continuity_hash)
                    ),
                    "progress_status": progress["report"]["review_progress_status"],
                }
            )

        manifest = {
            "version": chain_auditor.MANIFEST_VERSION,
            "history_root": str(history_root),
            "cycles": cycles,
        }
        manifest_path = staging_root / MANIFEST_FILENAME
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        manifest_hash = sha256_file(manifest_path)
        inputs = {
            "history_root": {"path": str(history_root)},
            "source_pins": evidence(source_pins_path, source_pins_hash),
        }
        sources = {
            label: evidence(SOURCE_PATHS[label], source_hashes[label])
            for label in sorted(SOURCE_PATHS)
        }
        closing_records = [
            ("source_pins", source_pins_path.resolve(), source_pins_hash),
            *[
                (f"source_{label}", SOURCE_PATHS[label], source_hashes[label])
                for label in sorted(SOURCE_PATHS)
            ],
            *history_closing_records,
        ]
        for label, path, digest in closing_records:
            if not path.is_file() or path.is_symlink() or sha256_file(path) != digest:
                raise ValueError(f"{label} changed before manifest completion")
        closing_names = sorted(path.name for path in history_root.iterdir())
        if closing_names != initial_names:
            raise ValueError("progress history root changed before manifest completion")
        for path in history_root.iterdir():
            if not path.is_file() or path.is_symlink():
                raise ValueError(
                    f"progress history entry changed before manifest completion: {path.name}"
                )

        result = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "status": "complete",
            "manifest_builder_version": MANIFEST_BUILDER_VERSION,
            "host": socket.gethostname(),
            "worker_memory_bytes": worker_memory_bytes,
            "output_root": str(output_root),
            "history_root": str(history_root),
            "cycle_count": len(progress_paths),
            "continuity_link_count": len(continuity_paths),
            "chain_manifest": {
                "path": str(output_root / MANIFEST_FILENAME),
                "sha256": manifest_hash,
            },
            "history": history,
            "inputs": inputs,
            "sources": sources,
            "evidence_file_count": len({str(path) for _, path, _ in closing_records}),
            "exact_history_directory_coverage": True,
            "source_reports_validated": True,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
            "ready_for_progress_chain_audit": True,
            "production_host_policy": "remote_worker_only_not_orchestration_mac",
            "counting_rule": (
                "The deterministic chain manifest binds validated progress history "
                "only. It counts zero corpus hours and must pass the independent "
                "progress-chain audit before any downstream use."
            ),
        }
        (staging_root / SUMMARY_FILENAME).write_text(
            json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        os.rename(staging_root, output_root)
        staging_root = None
        return result
    except BaseException:
        if staging_root is not None:
            shutil.rmtree(staging_root, ignore_errors=True)
        raise
    finally:
        lock_path.rmdir()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--history-root", required=True, type=Path)
    parser.add_argument("--source-pins", required=True, type=Path)
    parser.add_argument("--source-pins-sha256", required=True)
    parser.add_argument("--output-root", required=True, type=Path)
    args = parser.parse_args()
    result = build(
        args.history_root,
        args.source_pins,
        args.source_pins_sha256,
        args.output_root,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
