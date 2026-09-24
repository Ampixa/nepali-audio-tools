#!/usr/bin/env python3
"""Audit an OMAC liveness snapshot against an explicit dependent-chain contract."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
from types import ModuleType
from typing import Any


WRAPPER_VERSION = "remote_named_job_liveness_wrapper_v1"
CONTRACT_VERSION = "remote_named_dependent_chain_v1"
BASE_AUDITOR_FILENAME = "audit_remote_job_liveness.py"
BASE_AUDITOR_SHA256 = "fda26c51f36d885605be12bb8e85548b76eb76edfa015724c0a1cb58a4479297"
SAFE_ID = re.compile(r"^[A-Za-z0-9_.-]+$")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path}: expected a JSON object")
    return value


def load_base_auditor() -> tuple[ModuleType, Path]:
    path = Path(__file__).with_name(BASE_AUDITOR_FILENAME)
    observed_sha256 = sha256_file(path)
    if observed_sha256 != BASE_AUDITOR_SHA256:
        raise ValueError(
            f"base liveness auditor hash mismatch: {observed_sha256}"
        )
    spec = importlib.util.spec_from_file_location(
        "_pinned_audit_remote_job_liveness", path
    )
    if spec is None or spec.loader is None:
        raise ValueError(f"cannot load base liveness auditor: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, path


def load_dependent_contract(
    path: Path,
) -> tuple[dict[str, tuple[str, str, str | None]], dict[str, Any]]:
    contract = load_json(path)
    if contract.get("contract_version") != CONTRACT_VERSION:
        raise ValueError("dependent contract version mismatch")
    rows = contract.get("dependents")
    if not isinstance(rows, list) or not rows:
        raise ValueError("dependent contract must contain at least one job")

    dependencies: dict[str, tuple[str, str, str | None]] = {}
    upstream_by_id: dict[str, str | None] = {}
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ValueError(f"dependent contract row {index} is not an object")
        job_id = str(row.get("job_id") or "")
        phase = str(row.get("phase") or "")
        role = str(row.get("process_role") or "")
        upstream_value = row.get("upstream_job_id")
        upstream_id = None if upstream_value is None else str(upstream_value)
        if not SAFE_ID.fullmatch(job_id):
            raise ValueError(f"unsafe dependent job ID: {job_id}")
        if job_id in dependencies:
            raise ValueError(f"duplicate dependent job ID: {job_id}")
        if phase not in {"transfer", "upstream"}:
            raise ValueError(f"invalid dependent phase: {job_id}")
        if not SAFE_ID.fullmatch(role):
            raise ValueError(f"unsafe dependent process role: {job_id}")
        if upstream_id is not None and not SAFE_ID.fullmatch(upstream_id):
            raise ValueError(f"unsafe upstream job ID: {job_id}")
        dependencies[job_id] = (
            phase,
            role,
            None if upstream_id is None else f"{upstream_id}.json",
        )
        upstream_by_id[job_id] = upstream_id

    roots = [job_id for job_id, upstream in upstream_by_id.items() if upstream is None]
    if len(roots) != 1:
        raise ValueError("dependent contract must have exactly one root")
    root = roots[0]
    if dependencies[root][:2] != ("transfer", "post_transfer_audit"):
        raise ValueError("dependent root contract mismatch")

    child_count: dict[str, int] = {}
    for job_id, upstream_id in upstream_by_id.items():
        if upstream_id is None:
            continue
        if upstream_id not in dependencies or upstream_id == job_id:
            raise ValueError(f"invalid dependent upstream: {job_id}")
        if dependencies[job_id][0] != "upstream":
            raise ValueError(f"non-root dependent phase mismatch: {job_id}")
        child_count[upstream_id] = child_count.get(upstream_id, 0) + 1
    if any(count > 1 for count in child_count.values()):
        raise ValueError("dependent contract must be a linear chain")

    for job_id in dependencies:
        seen: set[str] = set()
        current = job_id
        while current != root:
            if current in seen:
                raise ValueError("dependent contract contains a cycle")
            seen.add(current)
            upstream_id = upstream_by_id.get(current)
            if upstream_id is None:
                raise ValueError(f"dependent contract is disconnected: {job_id}")
            current = upstream_id

    return dependencies, contract


def audit(
    snapshot_path: Path,
    dependent_contract_path: Path,
    expected_controller_id: str,
    expected_stale_running_records: int,
    max_current_activity_age_sec: float,
    max_dependent_heartbeat_age_sec: float,
    output: Path,
) -> dict[str, Any]:
    dependencies, contract = load_dependent_contract(dependent_contract_path)
    base, base_path = load_base_auditor()
    base.EXPECTED_DEPENDENCIES = dependencies
    result = base.audit(
        snapshot_path,
        expected_controller_id,
        expected_stale_running_records,
        max_current_activity_age_sec,
        max_dependent_heartbeat_age_sec,
        output,
    )
    result["named_chain_auditor"] = {
        "wrapper_version": WRAPPER_VERSION,
        "base_auditor": str(base_path.resolve()),
        "base_auditor_sha256": BASE_AUDITOR_SHA256,
        "dependent_contract": str(dependent_contract_path.resolve()),
        "dependent_contract_sha256": sha256_file(dependent_contract_path),
        "dependent_contract_version": contract["contract_version"],
        "expected_dependent_job_ids": list(dependencies),
    }
    base.write_json_atomic(output, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--dependent-contract", type=Path, required=True)
    parser.add_argument("--expected-controller-id", required=True)
    parser.add_argument(
        "--expected-stale-running-records", type=int, required=True
    )
    parser.add_argument(
        "--max-current-activity-age-sec", type=float, default=14400
    )
    parser.add_argument(
        "--max-dependent-heartbeat-age-sec", type=float, default=900
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(
        args.snapshot,
        args.dependent_contract,
        args.expected_controller_id,
        args.expected_stale_running_records,
        args.max_current_activity_age_sec,
        args.max_dependent_heartbeat_age_sec,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
