#!/usr/bin/env python3
"""Append and verify one locked queryable listening-review progress cycle."""

from __future__ import annotations

import argparse
import json
import os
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

import audit_queryable_listening_review_progress as progress_auditor  # noqa: E402
import audit_queryable_listening_review_progress_chain as chain_auditor  # noqa: E402
import audit_queryable_listening_review_progress_continuity as continuity_auditor  # noqa: E402
import build_queryable_listening_review_progress_chain_manifest as manifest_builder  # noqa: E402
from host_safety import require_heavy_worker  # noqa: E402


RUNNER_VERSION = "queryable_listening_review_progress_cycle_runner_v1"
SOURCE_PINS_VERSION = (
    "queryable_listening_review_progress_cycle_runner_source_pins_v1"
)
RUNNER_SOURCE_PATH = Path(__file__).resolve()
SOURCE_PATHS = {
    **manifest_builder.SOURCE_PATHS,
    "progress_cycle_runner": RUNNER_SOURCE_PATH,
}
SUMMARY_FILENAME = "cycle_summary.json"
MANIFEST_DIRECTORY = "manifest"
CHAIN_AUDIT_FILENAME = "chain_audit.json"
LOCK_OWNER_VERSION = "queryable_listening_review_progress_cycle_lock_owner_v1"
LOCK_OWNER_FILENAME = "owner.json"
INPUT_SOURCE_PIN_KEYS = {
    "progress_auditor_source_pins",
    "continuity_auditor_source_pins",
    "manifest_builder_source_pins",
    "chain_auditor_source_pins",
    "runner_source_pins",
}


sha256_file = chain_auditor.sha256_file
require_sha256 = chain_auditor.require_sha256
verify_hash = chain_auditor.verify_hash
evidence = chain_auditor.evidence


def read_source_pins(path: Path, expected_sha256: str) -> tuple[dict[str, str], str]:
    pins_hash = verify_hash(path, expected_sha256, "runner source pins")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or set(value) != {"version", "sources"}:
        raise ValueError("runner source pins keys mismatch")
    if value.get("version") != SOURCE_PINS_VERSION:
        raise ValueError("runner source pins version mismatch")
    sources = value.get("sources")
    if not isinstance(sources, dict) or set(sources) != set(SOURCE_PATHS):
        raise ValueError("runner source pins source keys mismatch")
    result = {}
    for label, record in sources.items():
        if not isinstance(record, dict) or set(record) != {"sha256"}:
            raise ValueError(f"runner source pin {label} must contain only sha256")
        result[label] = require_sha256(
            record.get("sha256"), f"runner source pin {label}"
        )
    return result, pins_hash


def verify_sources(pins: dict[str, str]) -> dict[str, str]:
    return {
        label: verify_hash(path, pins[label], f"{label} source")
        for label, path in SOURCE_PATHS.items()
    }


def verify_pin_input(path: Path, expected_sha256: str, label: str) -> tuple[Path, str]:
    resolved = path.resolve()
    digest = verify_hash(path, expected_sha256, label)
    return resolved, digest


def require_history_root(path_value: Path) -> Path:
    path = path_value.resolve()
    if not path_value.is_dir() or path_value.is_symlink():
        raise ValueError("progress history root is not a non-symlink directory")
    return path


def require_output_outside_history(output_root_value: Path, history_root: Path) -> Path:
    output_root = output_root_value.resolve()
    if output_root == history_root or output_root.is_relative_to(history_root):
        raise ValueError("cycle output root must be outside the history root")
    if os.path.lexists(output_root):
        raise ValueError(f"cycle output root already exists: {output_root}")
    return output_root


def verify_records(records: list[tuple[str, Path, str]], context: str) -> None:
    for label, path, digest in records:
        if not path.is_file() or path.is_symlink() or sha256_file(path) != digest:
            raise ValueError(f"{label} changed {context}")


def write_lock_owner(
    lock_path: Path, history_root: Path, output_root: Path
) -> None:
    owner_path = lock_path / LOCK_OWNER_FILENAME
    owner_tmp = lock_path / f".{LOCK_OWNER_FILENAME}.tmp"
    value = {
        "version": LOCK_OWNER_VERSION,
        "runner_version": RUNNER_VERSION,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "host": socket.gethostname(),
        "pid": os.getpid(),
        "history_root": str(history_root),
        "output_root": str(output_root),
    }
    owner_tmp.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.rename(owner_tmp, owner_path)


def run_cycle(
    assignment_summary_path: Path,
    assignment_summary_sha256: str,
    review_handoff_audit_path: Path,
    review_handoff_audit_sha256: str,
    export_root: Path,
    history_root_value: Path,
    progress_source_pins_path: Path,
    progress_source_pins_sha256: str,
    continuity_source_pins_path: Path,
    continuity_source_pins_sha256: str,
    manifest_builder_source_pins_path: Path,
    manifest_builder_source_pins_sha256: str,
    chain_auditor_source_pins_path: Path,
    chain_auditor_source_pins_sha256: str,
    runner_source_pins_path: Path,
    runner_source_pins_sha256: str,
    output_root_value: Path,
) -> dict[str, Any]:
    worker_memory_bytes = require_heavy_worker(
        "production queryable listening review progress cycle"
    )
    runner_pins, runner_pins_hash = read_source_pins(
        runner_source_pins_path, runner_source_pins_sha256
    )
    source_hashes = verify_sources(runner_pins)
    pin_inputs = {
        "progress_auditor_source_pins": verify_pin_input(
            progress_source_pins_path,
            progress_source_pins_sha256,
            "progress auditor source pins",
        ),
        "continuity_auditor_source_pins": verify_pin_input(
            continuity_source_pins_path,
            continuity_source_pins_sha256,
            "continuity auditor source pins",
        ),
        "manifest_builder_source_pins": verify_pin_input(
            manifest_builder_source_pins_path,
            manifest_builder_source_pins_sha256,
            "manifest builder source pins",
        ),
        "chain_auditor_source_pins": verify_pin_input(
            chain_auditor_source_pins_path,
            chain_auditor_source_pins_sha256,
            "chain auditor source pins",
        ),
        "runner_source_pins": (runner_source_pins_path.resolve(), runner_pins_hash),
    }
    if set(pin_inputs) != INPUT_SOURCE_PIN_KEYS:
        raise AssertionError("progress cycle source-pin input registry mismatch")

    history_root = require_history_root(history_root_value)
    output_root = require_output_outside_history(output_root_value, history_root)
    output_parent = output_root.parent
    output_parent.mkdir(parents=True, exist_ok=True)
    lock_path = history_root.parent / f".{history_root.name}.progress-cycle.lock"
    try:
        lock_path.mkdir()
    except FileExistsError as exc:
        raise ValueError(f"progress cycle lock already exists: {lock_path}") from exc

    work_root: Path | None = None
    new_history_paths: list[Path] = []
    prior_records: list[tuple[str, Path, str]] = []
    output_root_owned = False
    lock_owner_path = lock_path / LOCK_OWNER_FILENAME
    lock_owner_tmp = lock_path / f".{LOCK_OWNER_FILENAME}.tmp"
    try:
        write_lock_owner(lock_path, history_root, output_root)
        try:
            output_root.mkdir()
        except FileExistsError as exc:
            raise ValueError(
                f"cycle output root appeared before reservation: {output_root}"
            ) from exc
        output_root_owned = True
        work_root = Path(
            tempfile.mkdtemp(prefix=f".{output_root.name}.cycle-work-", dir=output_parent)
        )
        initial_entries = sorted(history_root.iterdir(), key=lambda path: path.name)
        if initial_entries:
            progress_paths, _, initial_names = manifest_builder.discover_history(
                history_root
            )
            prior_records = [
                (f"prior_history_{path.name}", path.resolve(), sha256_file(path))
                for path in initial_entries
            ]
            preflight_manifest_root = work_root / "preflight-manifest"
            preflight_manifest = manifest_builder.build(
                history_root,
                manifest_builder_source_pins_path,
                manifest_builder_source_pins_sha256,
                preflight_manifest_root,
            )
            chain_auditor.build(
                history_root,
                preflight_manifest_root / manifest_builder.MANIFEST_FILENAME,
                preflight_manifest["chain_manifest"]["sha256"],
                chain_auditor_source_pins_path,
                chain_auditor_source_pins_sha256,
                work_root / "preflight-chain-audit.json",
            )
            previous_chain_validated = True
            sequence = len(progress_paths) + 1
        else:
            initial_names = []
            previous_chain_validated = False
            sequence = 1

        progress_path = history_root / f"progress-{sequence:06d}.json"
        new_history_paths.append(progress_path)
        progress_result = progress_auditor.build(
            assignment_summary_path,
            assignment_summary_sha256,
            review_handoff_audit_path,
            review_handoff_audit_sha256,
            export_root,
            progress_source_pins_path,
            progress_source_pins_sha256,
            progress_path,
        )
        progress_hash = sha256_file(progress_path)

        continuity_path: Path | None = None
        continuity_hash: str | None = None
        if sequence > 1:
            before_path = history_root / f"progress-{sequence - 1:06d}.json"
            continuity_path = history_root / (
                f"continuity-{sequence - 1:06d}-{sequence:06d}.json"
            )
            new_history_paths.append(continuity_path)
            continuity_auditor.build(
                before_path,
                sha256_file(before_path),
                progress_path,
                progress_hash,
                continuity_source_pins_path,
                continuity_source_pins_sha256,
                continuity_path,
            )
            continuity_hash = sha256_file(continuity_path)

        manifest_output_root = output_root / MANIFEST_DIRECTORY
        manifest_result = manifest_builder.build(
            history_root,
            manifest_builder_source_pins_path,
            manifest_builder_source_pins_sha256,
            manifest_output_root,
        )
        chain_audit_path = output_root / CHAIN_AUDIT_FILENAME
        chain_result = chain_auditor.build(
            history_root,
            manifest_output_root / manifest_builder.MANIFEST_FILENAME,
            manifest_result["chain_manifest"]["sha256"],
            chain_auditor_source_pins_path,
            chain_auditor_source_pins_sha256,
            chain_audit_path,
        )

        expected_names = sorted(
            [
                *initial_names,
                progress_path.name,
                *([] if continuity_path is None else [continuity_path.name]),
            ]
        )
        if sorted(path.name for path in history_root.iterdir()) != expected_names:
            raise ValueError("progress history root changed before cycle completion")
        verify_records(prior_records, "before cycle completion")
        closing_records = [
            *prior_records,
            ("new_progress_report", progress_path, progress_hash),
            *(
                []
                if continuity_path is None
                else [("new_continuity_report", continuity_path, continuity_hash)]
            ),
            *[
                (f"input_{label}", path, digest)
                for label, (path, digest) in sorted(pin_inputs.items())
            ],
            *[
                (f"source_{label}", SOURCE_PATHS[label], source_hashes[label])
                for label in sorted(SOURCE_PATHS)
            ],
            (
                "manifest_summary",
                manifest_output_root / manifest_builder.SUMMARY_FILENAME,
                sha256_file(manifest_output_root / manifest_builder.SUMMARY_FILENAME),
            ),
            ("chain_audit", chain_audit_path, sha256_file(chain_audit_path)),
        ]
        verify_records(closing_records, "before cycle completion")

        inputs = {
            "assignment_summary": evidence(
                assignment_summary_path,
                verify_hash(
                    assignment_summary_path,
                    assignment_summary_sha256,
                    "assignment summary",
                ),
            ),
            "review_handoff_audit": evidence(
                review_handoff_audit_path,
                verify_hash(
                    review_handoff_audit_path,
                    review_handoff_audit_sha256,
                    "review handoff audit",
                ),
            ),
            "export_root": {"path": str(export_root.resolve())},
            "history_root": {"path": str(history_root)},
            **{
                label: evidence(path, digest)
                for label, (path, digest) in sorted(pin_inputs.items())
            },
        }
        sources = {
            label: evidence(SOURCE_PATHS[label], source_hashes[label])
            for label in sorted(SOURCE_PATHS)
        }
        result = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "status": "complete",
            "runner_version": RUNNER_VERSION,
            "host": socket.gethostname(),
            "worker_memory_bytes": worker_memory_bytes,
            "output_root": str(output_root),
            "history_root": str(history_root),
            "sequence": sequence,
            "previous_chain_validated": previous_chain_validated,
            "prior_history_file_count": len(prior_records),
            "progress_report": evidence(progress_path, progress_hash),
            "continuity_from_previous": (
                None
                if continuity_path is None
                else evidence(continuity_path, continuity_hash)
            ),
            "chain_manifest": evidence(
                manifest_output_root / manifest_builder.MANIFEST_FILENAME,
                manifest_result["chain_manifest"]["sha256"],
            ),
            "chain_audit": evidence(chain_audit_path),
            "cycle_count": chain_result["cycle_count"],
            "chain_status": chain_result["chain_status"],
            "review_progress_status": progress_result["review_progress_status"],
            "completed_review_rows": progress_result["completed_review_rows"],
            "completed_assigned_audio_hours": progress_result[
                "completed_assigned_audio_hours"
            ],
            "ready_for_full_export_registry": progress_result[
                "ready_for_full_export_registry"
            ],
            "inputs": inputs,
            "sources": sources,
            "prior_history_immutable": True,
            "rollback_on_caught_failure": True,
            "completion_marker_written_last": True,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
            "ready_for_counting": False,
            "production_host_policy": "remote_worker_only_not_orchestration_mac",
            "counting_rule": (
                "A verified progress cycle measures reviewer workload only. It "
                "counts zero corpus hours and does not replace export sealing, "
                "review assembly, independent listening audit, or the v4 "
                "counting receipt."
            ),
        }
        summary_tmp = output_root / f".{SUMMARY_FILENAME}.tmp"
        summary_tmp.write_text(
            json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        os.rename(summary_tmp, output_root / SUMMARY_FILENAME)
        if {path.name for path in output_root.iterdir()} != {
            MANIFEST_DIRECTORY,
            CHAIN_AUDIT_FILENAME,
            SUMMARY_FILENAME,
        }:
            raise ValueError("cycle output root coverage mismatch")
        return result
    except BaseException:
        if output_root_owned:
            shutil.rmtree(output_root, ignore_errors=True)
        for path in reversed(new_history_paths):
            path.unlink(missing_ok=True)
        verify_records(prior_records, "during cycle rollback")
        raise
    finally:
        if work_root is not None:
            shutil.rmtree(work_root, ignore_errors=True)
        lock_owner_tmp.unlink(missing_ok=True)
        lock_owner_path.unlink(missing_ok=True)
        lock_path.rmdir()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assignment-summary", required=True, type=Path)
    parser.add_argument("--assignment-summary-sha256", required=True)
    parser.add_argument("--review-handoff-audit", required=True, type=Path)
    parser.add_argument("--review-handoff-audit-sha256", required=True)
    parser.add_argument("--export-root", required=True, type=Path)
    parser.add_argument("--history-root", required=True, type=Path)
    parser.add_argument("--progress-source-pins", required=True, type=Path)
    parser.add_argument("--progress-source-pins-sha256", required=True)
    parser.add_argument("--continuity-source-pins", required=True, type=Path)
    parser.add_argument("--continuity-source-pins-sha256", required=True)
    parser.add_argument("--manifest-builder-source-pins", required=True, type=Path)
    parser.add_argument("--manifest-builder-source-pins-sha256", required=True)
    parser.add_argument("--chain-auditor-source-pins", required=True, type=Path)
    parser.add_argument("--chain-auditor-source-pins-sha256", required=True)
    parser.add_argument("--runner-source-pins", required=True, type=Path)
    parser.add_argument("--runner-source-pins-sha256", required=True)
    parser.add_argument("--output-root", required=True, type=Path)
    args = parser.parse_args()
    result = run_cycle(
        args.assignment_summary,
        args.assignment_summary_sha256,
        args.review_handoff_audit,
        args.review_handoff_audit_sha256,
        args.export_root,
        args.history_root,
        args.progress_source_pins,
        args.progress_source_pins_sha256,
        args.continuity_source_pins,
        args.continuity_source_pins_sha256,
        args.manifest_builder_source_pins,
        args.manifest_builder_source_pins_sha256,
        args.chain_auditor_source_pins,
        args.chain_auditor_source_pins_sha256,
        args.runner_source_pins,
        args.runner_source_pins_sha256,
        args.output_root,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
