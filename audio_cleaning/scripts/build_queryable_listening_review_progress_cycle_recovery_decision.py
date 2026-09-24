#!/usr/bin/env python3
"""Build a draft, non-mutating decision for a recovery audit."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
sys.path.insert(0, str(SCRIPT_DIR.parent))

import audit_queryable_listening_review_progress_cycle_recovery_decision as decision_auditor  # noqa: E402
from host_safety import require_heavy_worker  # noqa: E402


BUILDER_VERSION = (
    "queryable_listening_review_progress_cycle_recovery_decision_builder_v1"
)
SOURCE_PINS_VERSION = (
    "queryable_listening_review_progress_cycle_recovery_decision_builder_source_pins_v1"
)
BUILDER_SOURCE_PATH = Path(__file__).resolve()
SOURCE_PATHS = {
    **decision_auditor.SOURCE_PATHS,
    "recovery_decision_builder": BUILDER_SOURCE_PATH,
}


sha256_file = decision_auditor.sha256_file
require_sha256 = decision_auditor.require_sha256
verify_hash = decision_auditor.verify_hash


def read_source_pins(path: Path, expected_sha256: str) -> tuple[dict[str, str], str]:
    pins_hash = verify_hash(path, expected_sha256, "recovery decision builder source pins")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or set(value) != {"version", "sources"}:
        raise ValueError("recovery decision builder source pins keys mismatch")
    if value.get("version") != SOURCE_PINS_VERSION:
        raise ValueError("recovery decision builder source pins version mismatch")
    sources = value.get("sources")
    if not isinstance(sources, dict) or set(sources) != set(SOURCE_PATHS):
        raise ValueError("recovery decision builder source pins source keys mismatch")
    result = {}
    for label, record in sources.items():
        if not isinstance(record, dict) or set(record) != {"sha256"}:
            raise ValueError(f"recovery decision builder source pin {label} mismatch")
        result[label] = require_sha256(
            record.get("sha256"), f"recovery decision builder source pin {label}"
        )
    return result, pins_hash


def verify_sources(pins: dict[str, str]) -> dict[str, str]:
    return {
        label: verify_hash(path, pins[label], f"{label} source")
        for label, path in SOURCE_PATHS.items()
    }


def require_decision_id(value: str) -> str:
    decision_id = str(value or "").strip()
    if decision_auditor.DECISION_ID_PATTERN.fullmatch(decision_id) is None:
        raise ValueError("recovery decision ID mismatch")
    return decision_id


def require_output_location(
    output_path_value: Path,
    recovery_path: Path,
    recovery_report: dict[str, Any],
) -> Path:
    output_path = output_path_value.resolve()
    protected = [
        recovery_path.resolve(),
        Path(recovery_report["inputs"]["history_root"]["path"]),
        Path(recovery_report["inputs"]["cycle_output_root"]["path"]),
        Path(recovery_report["cycle_lock"]["path"]),
    ]
    for path in protected:
        if output_path == path or output_path.is_relative_to(path):
            raise ValueError("recovery decision output is inside a protected input path")
    if os.path.lexists(output_path):
        raise ValueError(f"recovery decision output already exists: {output_path}")
    return output_path


def verify_closing_state(
    closing_records: list[tuple[str, Path, str]],
    recovery_report: dict[str, Any],
) -> None:
    for label, path, digest in closing_records:
        if not path.is_file() or path.is_symlink() or sha256_file(path) != digest:
            raise ValueError(f"{label} changed before recovery decision completion")
    decision_auditor.verify_assessed_state(recovery_report)


def build(
    decision_id_value: str,
    recovery_path: Path,
    recovery_sha256: str,
    source_pins_path: Path,
    source_pins_sha256: str,
    output_path_value: Path,
) -> dict[str, Any]:
    require_heavy_worker(
        "production queryable listening review progress cycle recovery decision construction"
    )
    decision_id = require_decision_id(decision_id_value)
    pins, source_pins_hash = read_source_pins(source_pins_path, source_pins_sha256)
    source_hashes = verify_sources(pins)
    recovery_report, recovery_hash, recovery_records = (
        decision_auditor.read_recovery_report(
            recovery_path,
            recovery_sha256,
            source_hashes,
        )
    )
    output_path = require_output_location(
        output_path_value, recovery_path, recovery_report
    )
    created_at = datetime.now(timezone.utc)
    recovery_generated_at = decision_auditor.parse_timestamp(
        recovery_report["generated_at"], "recovery generated_at"
    )
    if created_at < recovery_generated_at:
        raise ValueError("recovery audit timestamp is in the future")

    recovery_state = recovery_report["recovery_state"]
    decision_class = decision_auditor.STATE_DECISION_CLASSES[recovery_state]
    decision = {
        "version": decision_auditor.DECISION_VERSION,
        "decision_id": decision_id,
        "created_at": created_at.isoformat(),
        "recovery_audit": {
            "path": str(recovery_path.resolve()),
            "sha256": recovery_hash,
        },
        "recovery_state": recovery_state,
        "decision_class": decision_class,
        "decision_status": "draft_not_approved",
        "owner_role": "review_operations_owner",
        "review": None,
        "scope": {
            "history_root": recovery_report["inputs"]["history_root"]["path"],
            "cycle_output_root": recovery_report["inputs"]["cycle_output_root"][
                "path"
            ],
            "cycle_lock": recovery_report["cycle_lock"]["path"],
        },
        "required_preconditions": decision_auditor.REQUIRED_PRECONDITIONS[
            decision_class
        ],
        "prohibited_actions": decision_auditor.PROHIBITED_ACTIONS,
        "mutation_authorized": False,
        "automatic_recovery_authorized": False,
        "automatic_deletion_authorized": False,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
    }
    closing_records = [
        ("recovery_audit", recovery_path.resolve(), recovery_hash),
        ("source_pins", source_pins_path.resolve(), source_pins_hash),
        *[
            (f"source_{label}", SOURCE_PATHS[label], source_hashes[label])
            for label in sorted(SOURCE_PATHS)
        ],
        *recovery_records,
    ]
    verify_closing_state(closing_records, recovery_report)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = output_path.parent / f".{output_path.name}.recovery-decision.lock"
    try:
        lock_path.mkdir()
    except FileExistsError as exc:
        raise ValueError(f"recovery decision lock already exists: {lock_path}") from exc
    staging_root: Path | None = None
    detached_candidate: Path | None = None
    try:
        staging_root = Path(
            tempfile.mkdtemp(prefix=f".{output_path.name}.staging-", dir=output_path.parent)
        )
        candidate_path = staging_root / output_path.name
        candidate_path.write_text(
            json.dumps(decision, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        detached_candidate = output_path.parent / (
            f".{output_path.name}.candidate-{staging_root.name}"
        )
        os.rename(candidate_path, detached_candidate)
        shutil.rmtree(staging_root)
        staging_root = None
        verify_closing_state(closing_records, recovery_report)
        os.rename(detached_candidate, output_path)
        detached_candidate = None
        return decision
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
    parser.add_argument("--decision-id", required=True)
    parser.add_argument("--recovery-audit", required=True, type=Path)
    parser.add_argument("--recovery-audit-sha256", required=True)
    parser.add_argument("--source-pins", required=True, type=Path)
    parser.add_argument("--source-pins-sha256", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = build(
        args.decision_id,
        args.recovery_audit,
        args.recovery_audit_sha256,
        args.source_pins,
        args.source_pins_sha256,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
