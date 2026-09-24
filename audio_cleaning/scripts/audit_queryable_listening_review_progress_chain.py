#!/usr/bin/env python3
"""Audit an ordered, gap-free chain of listening-review progress reports."""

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

import audit_queryable_listening_review_progress_continuity as continuity_auditor  # noqa: E402
from host_safety import require_heavy_worker  # noqa: E402


AUDITOR_VERSION = "queryable_listening_review_progress_chain_auditor_v1"
MANIFEST_VERSION = "queryable_listening_review_progress_chain_manifest_v1"
SOURCE_PINS_VERSION = (
    "queryable_listening_review_progress_chain_auditor_source_pins_v1"
)
AUDITOR_SOURCE_PATH = Path(__file__).resolve()
SOURCE_PATHS = {
    **continuity_auditor.SOURCE_PATHS,
    "chain_auditor": AUDITOR_SOURCE_PATH,
}
CONTINUITY_SOURCE_LABELS = set(continuity_auditor.SOURCE_PATHS)
MANIFEST_KEYS = {"version", "history_root", "cycles"}
CYCLE_KEYS = {
    "sequence",
    "progress_report",
    "progress_report_sha256",
    "continuity_from_previous",
    "continuity_from_previous_sha256",
}
CONTINUITY_REPORT_KEYS = {
    "generated_at",
    "status",
    "auditor_version",
    "host",
    "worker_memory_bytes",
    "output",
    "continuity_status",
    "before_progress_status",
    "after_progress_status",
    "observation_interval_sec",
    "before_completed_review_rows",
    "after_completed_review_rows",
    "new_review_rows",
    "before_completed_assigned_audio_hours",
    "after_completed_assigned_audio_hours",
    "new_assigned_audio_hours",
    "before_submitted_part_count",
    "after_submitted_part_count",
    "new_part_count",
    "reviewer_deltas",
    "inputs",
    "sources",
    "evidence_file_count",
    "prior_shards_immutable",
    "ready_for_full_export_registry",
    "candidate_audio_hours",
    "counted_hours",
    "final_accepted_hours",
    "ready_for_counting",
    "production_host_policy",
    "counting_rule",
}
CONTINUITY_INPUT_KEYS = {
    "before_progress_report",
    "after_progress_report",
    "source_pins",
}


sha256_file = continuity_auditor.sha256_file
require_sha256 = continuity_auditor.require_sha256
verify_hash = continuity_auditor.verify_hash
evidence = continuity_auditor.evidence
parse_timestamp = continuity_auditor.parse_timestamp
read_evidence_record = continuity_auditor.read_evidence_record
require_nonnegative_int = continuity_auditor.require_nonnegative_int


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


def require_history_root(path_value: Path) -> Path:
    path = path_value.resolve()
    if not path_value.is_dir() or path_value.is_symlink():
        raise ValueError("history root is not a non-symlink directory")
    return path


def require_manifest_path(value: Any, expected_path: Path, label: str) -> Path:
    path = Path(str(value or ""))
    if not path.is_absolute() or path.resolve() != path:
        raise ValueError(f"{label} path must be canonical and absolute")
    if path != expected_path.resolve():
        raise ValueError(f"{label} path mismatch")
    return path


def read_manifest(
    path: Path,
    expected_sha256: str,
    history_root: Path,
) -> tuple[list[dict[str, Any]], str, list[str]]:
    manifest_hash = verify_hash(path, expected_sha256, "progress chain manifest")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or set(value) != MANIFEST_KEYS:
        raise ValueError("progress chain manifest keys mismatch")
    if value.get("version") != MANIFEST_VERSION:
        raise ValueError("progress chain manifest version mismatch")
    if value.get("history_root") != str(history_root):
        raise ValueError("progress chain manifest history root mismatch")
    cycle_values = value.get("cycles")
    if not isinstance(cycle_values, list) or not cycle_values:
        raise ValueError("progress chain manifest cycles must be a nonempty array")

    cycles = []
    expected_names = []
    for sequence, cycle in enumerate(cycle_values, 1):
        label = f"progress chain cycle {sequence}"
        if not isinstance(cycle, dict) or set(cycle) != CYCLE_KEYS:
            raise ValueError(f"{label} keys mismatch")
        if cycle.get("sequence") != sequence:
            raise ValueError(f"{label} sequence mismatch")
        progress_name = f"progress-{sequence:06d}.json"
        progress_path = require_manifest_path(
            cycle.get("progress_report"), history_root / progress_name, label
        )
        progress_hash = require_sha256(
            cycle.get("progress_report_sha256"), f"{label} progress report hash"
        )
        expected_names.append(progress_name)
        continuity_path = None
        continuity_hash = None
        if sequence == 1:
            if (
                cycle.get("continuity_from_previous") is not None
                or cycle.get("continuity_from_previous_sha256") is not None
            ):
                raise ValueError("first progress chain cycle cannot have continuity")
        else:
            continuity_name = f"continuity-{sequence - 1:06d}-{sequence:06d}.json"
            continuity_path = require_manifest_path(
                cycle.get("continuity_from_previous"),
                history_root / continuity_name,
                f"{label} continuity",
            )
            continuity_hash = require_sha256(
                cycle.get("continuity_from_previous_sha256"),
                f"{label} continuity hash",
            )
            expected_names.append(continuity_name)
        cycles.append(
            {
                "sequence": sequence,
                "progress_path": progress_path,
                "progress_sha256": progress_hash,
                "continuity_path": continuity_path,
                "continuity_sha256": continuity_hash,
            }
        )
    return cycles, manifest_hash, sorted(expected_names)


def validate_continuity_report(
    path: Path,
    expected_sha256: str,
    before: dict[str, Any],
    after: dict[str, Any],
    comparison: dict[str, Any],
    source_hashes: dict[str, str],
    label: str,
) -> tuple[dict[str, Any], str, list[tuple[str, Path, str]]]:
    report_hash = verify_hash(path, expected_sha256, f"{label} continuity report")
    report = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(report, dict) or set(report) != CONTINUITY_REPORT_KEYS:
        raise ValueError(f"{label} continuity report keys mismatch")
    if (
        report.get("status") != "passed"
        or report.get("auditor_version") != continuity_auditor.AUDITOR_VERSION
        or report.get("output") != str(path.resolve())
        or report.get("continuity_status") != "verified_monotonic_progress"
        or not str(report.get("host") or "").strip()
        or type(report.get("worker_memory_bytes")) is not int
        or report["worker_memory_bytes"] <= 0
        or report.get("prior_shards_immutable") is not True
        or report.get("ready_for_counting") is not False
        or report.get("production_host_policy")
        != "remote_worker_only_not_orchestration_mac"
        or not str(report.get("counting_rule") or "").strip()
    ):
        raise ValueError(f"{label} continuity report identity mismatch")
    generated_at = parse_timestamp(report.get("generated_at"), f"{label} generated_at")
    if generated_at < after["generated_at"]:
        raise ValueError(f"{label} continuity report predates after progress report")
    for field in ("candidate_audio_hours", "counted_hours", "final_accepted_hours"):
        if report.get(field) != 0 or isinstance(report.get(field), bool):
            raise ValueError(f"{label} continuity report {field} must be exactly zero")
    evidence_file_count = require_nonnegative_int(
        report.get("evidence_file_count"), f"{label} evidence file count"
    )
    if evidence_file_count == 0:
        raise ValueError(f"{label} evidence file count must be positive")

    before_report = before["report"]
    after_report = after["report"]
    expected_scalars = {
        "before_progress_status": before_report["review_progress_status"],
        "after_progress_status": after_report["review_progress_status"],
        "observation_interval_sec": comparison["observation_interval_sec"],
        "before_completed_review_rows": before_report["completed_review_rows"],
        "after_completed_review_rows": after_report["completed_review_rows"],
        "new_review_rows": comparison["new_review_rows"],
        "before_completed_assigned_audio_hours": before_report[
            "completed_assigned_audio_hours"
        ],
        "after_completed_assigned_audio_hours": after_report[
            "completed_assigned_audio_hours"
        ],
        "new_assigned_audio_hours": comparison["new_assigned_audio_hours"],
        "before_submitted_part_count": before_report["submitted_part_count"],
        "after_submitted_part_count": after_report["submitted_part_count"],
        "new_part_count": comparison["new_part_count"],
        "reviewer_deltas": comparison["reviewer_deltas"],
        "ready_for_full_export_registry": after_report[
            "ready_for_full_export_registry"
        ],
    }
    for field, expected in expected_scalars.items():
        if report.get(field) != expected:
            raise ValueError(f"{label} continuity report {field} mismatch")

    inputs = report.get("inputs")
    if not isinstance(inputs, dict) or set(inputs) != CONTINUITY_INPUT_KEYS:
        raise ValueError(f"{label} continuity input keys mismatch")
    records = []
    for name, expected_path, expected_hash in (
        ("before_progress_report", before["path"], before["sha256"]),
        ("after_progress_report", after["path"], after["sha256"]),
    ):
        record_path, digest = read_evidence_record(
            inputs[name],
            f"{label} input {name}",
            expected_path,
            expected_hash,
        )
        records.append((f"input_{name}", record_path, digest))
    pins_path, pins_hash = read_evidence_record(
        inputs["source_pins"], f"{label} input source pins"
    )
    records.append(("input_source_pins", pins_path, pins_hash))

    sources = report.get("sources")
    if not isinstance(sources, dict) or set(sources) != CONTINUITY_SOURCE_LABELS:
        raise ValueError(f"{label} continuity source keys mismatch")
    for name in sorted(CONTINUITY_SOURCE_LABELS):
        source_path, digest = read_evidence_record(
            sources[name],
            f"{label} source {name}",
            continuity_auditor.SOURCE_PATHS[name],
            source_hashes[name],
        )
        records.append((f"source_{name}", source_path, digest))
    return report, report_hash, records


def build(
    history_root_value: Path,
    manifest_path: Path,
    manifest_sha256: str,
    source_pins_path: Path,
    source_pins_sha256: str,
    output_path_value: Path,
) -> dict[str, Any]:
    worker_memory_bytes = require_heavy_worker(
        "production queryable listening review progress chain audit"
    )
    source_pins, source_pins_hash = read_source_pins(
        source_pins_path, source_pins_sha256
    )
    source_hashes = verify_sources(source_pins)
    history_root = require_history_root(history_root_value)
    cycles, manifest_hash, expected_names = read_manifest(
        manifest_path, manifest_sha256, history_root
    )
    initial_names = sorted(path.name for path in history_root.iterdir())
    if initial_names != expected_names:
        missing = sorted(set(expected_names) - set(initial_names))
        unexpected = sorted(set(initial_names) - set(expected_names))
        raise ValueError(
            f"progress history root coverage mismatch: missing={missing}, "
            f"unexpected={unexpected}"
        )
    for path in history_root.iterdir():
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"progress history entry is not a regular file: {path.name}")

    progress_reports = [
        continuity_auditor.read_progress_report(
            cycle["progress_path"],
            cycle["progress_sha256"],
            source_hashes,
            f"cycle {cycle['sequence']}",
        )
        for cycle in cycles
    ]
    continuity_reports = []
    continuity_evidence = []
    continuity_source_pins: tuple[str, str] | None = None
    for index in range(1, len(cycles)):
        before = progress_reports[index - 1]
        after = progress_reports[index]
        comparison = continuity_auditor.compare_reports(before, after)
        report, report_hash, records = validate_continuity_report(
            cycles[index]["continuity_path"],
            cycles[index]["continuity_sha256"],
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
            raise ValueError("continuity source pins changed within progress chain")
        continuity_reports.append((report, report_hash))
        continuity_evidence.extend(
            (f"continuity_{index:06d}_{name}", path, digest)
            for name, path, digest in records
        )

    output_path = output_path_value.resolve()
    try:
        output_path.relative_to(history_root)
    except ValueError:
        pass
    else:
        raise ValueError("progress chain output must be outside the history root")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if os.path.lexists(output_path):
        raise ValueError(f"output already exists: {output_path}")
    lock_path = output_path.parent / f".{output_path.name}.review-progress-chain.lock"
    try:
        lock_path.mkdir()
    except FileExistsError as exc:
        raise ValueError(f"review progress chain lock already exists: {lock_path}") from exc

    staging_root: Path | None = None
    detached_candidate: Path | None = None
    try:
        staging_root = Path(
            tempfile.mkdtemp(prefix=f".{output_path.name}.staging-", dir=output_path.parent)
        )
        inputs = {
            "chain_manifest": evidence(manifest_path, manifest_hash),
            "source_pins": evidence(source_pins_path, source_pins_hash),
        }
        sources = {
            label: evidence(SOURCE_PATHS[label], source_hashes[label])
            for label in sorted(SOURCE_PATHS)
        }
        closing_records = [
            ("chain_manifest", manifest_path.resolve(), manifest_hash),
            ("source_pins", source_pins_path.resolve(), source_pins_hash),
            *[
                (f"source_{label}", SOURCE_PATHS[label], source_hashes[label])
                for label in sorted(SOURCE_PATHS)
            ],
            *[
                (
                    f"progress_report_{cycle['sequence']:06d}",
                    report["path"],
                    report["sha256"],
                )
                for cycle, report in zip(cycles, progress_reports, strict=True)
            ],
            *[
                (f"progress_{index:06d}_{name}", path, digest)
                for index, report in enumerate(progress_reports, 1)
                for name, path, digest in report["evidence_records"]
            ],
            *[
                (
                    f"continuity_report_{index:06d}",
                    cycles[index]["continuity_path"],
                    report_hash,
                )
                for index, (_, report_hash) in enumerate(continuity_reports, 1)
            ],
            *continuity_evidence,
        ]
        for label, path, digest in closing_records:
            if sha256_file(path) != digest:
                raise ValueError(f"{label} changed before progress chain completion")
        if sorted(path.name for path in history_root.iterdir()) != initial_names:
            raise ValueError("progress history root changed before chain completion")

        history = []
        for index, (cycle, progress) in enumerate(
            zip(cycles, progress_reports, strict=True)
        ):
            progress_report = progress["report"]
            continuity_record = None
            if index:
                continuity_record = evidence(
                    cycle["continuity_path"], continuity_reports[index - 1][1]
                )
            history.append(
                {
                    "sequence": cycle["sequence"],
                    "progress_report": evidence(progress["path"], progress["sha256"]),
                    "continuity_from_previous": continuity_record,
                    "progress_status": progress_report["review_progress_status"],
                    "completed_review_rows": progress_report[
                        "completed_review_rows"
                    ],
                    "completed_assigned_audio_hours": progress_report[
                        "completed_assigned_audio_hours"
                    ],
                    "submitted_part_count": progress_report["submitted_part_count"],
                    "ready_for_full_export_registry": progress_report[
                        "ready_for_full_export_registry"
                    ],
                }
            )
        first = progress_reports[0]["report"]
        latest = progress_reports[-1]["report"]
        result = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "status": "passed",
            "auditor_version": AUDITOR_VERSION,
            "host": socket.gethostname(),
            "worker_memory_bytes": worker_memory_bytes,
            "output": str(output_path),
            "chain_status": "verified_gap_free_monotonic_history",
            "history_root": str(history_root),
            "cycle_count": len(cycles),
            "continuity_link_count": len(continuity_reports),
            "first_progress_report": evidence(
                progress_reports[0]["path"], progress_reports[0]["sha256"]
            ),
            "latest_progress_report": evidence(
                progress_reports[-1]["path"], progress_reports[-1]["sha256"]
            ),
            "first_progress_status": first["review_progress_status"],
            "latest_progress_status": latest["review_progress_status"],
            "first_completed_review_rows": first["completed_review_rows"],
            "latest_completed_review_rows": latest["completed_review_rows"],
            "cumulative_new_review_rows": latest["completed_review_rows"]
            - first["completed_review_rows"],
            "first_completed_assigned_audio_hours": first[
                "completed_assigned_audio_hours"
            ],
            "latest_completed_assigned_audio_hours": latest[
                "completed_assigned_audio_hours"
            ],
            "cumulative_new_assigned_audio_hours": round(
                latest["completed_assigned_audio_hours"]
                - first["completed_assigned_audio_hours"],
                9,
            ),
            "history": history,
            "inputs": inputs,
            "sources": sources,
            "evidence_file_count": len({str(path) for _, path, _ in closing_records}),
            "exact_history_directory_coverage": True,
            "prior_shards_immutable": True,
            "ready_for_full_export_registry": latest[
                "ready_for_full_export_registry"
            ],
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
            "ready_for_counting": False,
            "production_host_policy": "remote_worker_only_not_orchestration_mac",
            "counting_rule": (
                "The progress chain proves ordered reviewer workload history only. "
                "It counts zero corpus hours and does not replace full sealing, review "
                "assembly, independent listening audit, or the v4 counting receipt."
            ),
        }
        candidate_path = staging_root / output_path.name
        candidate_path.write_text(
            json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        detached_candidate = output_path.parent / (
            f".{output_path.name}.candidate-{staging_root.name}"
        )
        os.rename(candidate_path, detached_candidate)
        shutil.rmtree(staging_root)
        staging_root = None
        os.rename(detached_candidate, output_path)
        detached_candidate = None
        return result
    except BaseException:
        if staging_root is not None:
            shutil.rmtree(staging_root, ignore_errors=True)
        if detached_candidate is not None:
            detached_candidate.unlink(missing_ok=True)
        raise
    finally:
        lock_path.rmdir()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--history-root", required=True, type=Path)
    parser.add_argument("--chain-manifest", required=True, type=Path)
    parser.add_argument("--chain-manifest-sha256", required=True)
    parser.add_argument("--source-pins", required=True, type=Path)
    parser.add_argument("--source-pins-sha256", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = build(
        args.history_root,
        args.chain_manifest,
        args.chain_manifest_sha256,
        args.source_pins,
        args.source_pins_sha256,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
