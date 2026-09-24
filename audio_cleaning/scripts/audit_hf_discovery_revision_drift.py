#!/usr/bin/env python3
"""Compare a fresh Hugging Face discovery to authoritative pinned coverage."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDIT_VERSION = "hf_discovery_revision_drift_audit_v1"
DRIFT_FIELDS = (
    "revision",
    "repository_bytes",
    "repository_files",
    "declared_license",
    "rights_status",
    "gated",
    "private",
)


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


def validate_revision(value: Any, context: str) -> str:
    revision = str(value or "")
    if len(revision) != 40 or any(char not in "0123456789abcdef" for char in revision):
        raise ValueError(f"{context}: invalid Git revision")
    return revision


def load_discovery(path: Path) -> dict[str, dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {}
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        value = json.loads(line)
        if not isinstance(value, dict):
            raise ValueError(f"{path}:{line_number}: expected a JSON object")
        repo_id = str(value.get("repo_id") or "")
        if repo_id.count("/") != 1:
            raise ValueError(f"{path}:{line_number}: invalid repository ID")
        key = repo_id.casefold()
        if key in rows:
            raise ValueError(f"{path}:{line_number}: duplicate repository: {repo_id}")
        revision = validate_revision(value.get("revision"), f"{path}:{repo_id}")
        repository_bytes = int(value.get("repository_bytes") or 0)
        repository_files = int(value.get("repository_files") or 0)
        if repository_bytes <= 0 or repository_files <= 0:
            raise ValueError(f"{path}:{repo_id}: invalid repository inventory")
        if not isinstance(value.get("private"), bool):
            raise ValueError(f"{path}:{repo_id}: private flag is not boolean")
        if not isinstance(value.get("gated"), str):
            raise ValueError(f"{path}:{repo_id}: gated flag is not normalized")
        if float(value.get("counted_hours") or 0.0) != 0.0:
            raise ValueError(f"{path}:{repo_id}: discovery row is not zero-hour")
        expected_url = f"https://huggingface.co/datasets/{repo_id}"
        if value.get("source_url") != expected_url:
            raise ValueError(f"{path}:{repo_id}: source URL mismatch")
        rows[key] = {
            "repo_id": repo_id,
            "revision": revision,
            "repository_bytes": repository_bytes,
            "repository_files": repository_files,
            "declared_license": value.get("declared_license"),
            "rights_status": value.get("rights_status"),
            "gated": value.get("gated"),
            "private": value.get("private"),
            "source_url": expected_url,
        }
    if not rows:
        raise ValueError(f"{path}: discovery is empty")
    return rows


def validate_refresh_summary(
    path: Path, current_discovery_path: Path, current_source_count: int
) -> dict[str, Any]:
    summary = load_json(path)
    if summary.get("status") != "complete" or summary.get("errors") != []:
        raise ValueError(f"{path}: metadata refresh is not complete and error-free")
    if int(summary.get("sources") or 0) != current_source_count:
        raise ValueError(f"{path}: metadata refresh source count does not reconcile")
    if Path(str(summary.get("output") or "")).resolve() != current_discovery_path.resolve():
        raise ValueError(f"{path}: metadata refresh output path mismatch")
    if float(summary.get("counted_hours") or 0.0) != 0.0:
        raise ValueError(f"{path}: metadata refresh is not zero-hour")
    queries = summary.get("queries")
    if not isinstance(queries, list) or not queries or len(set(queries)) != len(queries):
        raise ValueError(f"{path}: metadata refresh queries are invalid")
    if int(summary.get("per_query") or 0) <= 0:
        raise ValueError(f"{path}: metadata refresh per-query limit is invalid")
    return summary


def validate_authoritative_baseline(
    coverage_path: Path,
    baseline_path: Path,
    baseline: dict[str, dict[str, Any]],
) -> tuple[Counter[str], int]:
    coverage = load_json(coverage_path)
    if coverage.get("status") != "verified_revision_bound_coverage_gap":
        raise ValueError(f"{coverage_path}: coverage status is not verified")
    for field in ("candidate_audio_hours", "counted_hours", "final_accepted_hours"):
        if float(coverage.get(field) or 0.0) != 0.0:
            raise ValueError(f"{coverage_path}: coverage {field} is not zero")
    if int(coverage.get("unclassified_source_count") or 0) != 0:
        raise ValueError(f"{coverage_path}: coverage still has unclassified sources")

    baseline_binding = {
        "path": str(baseline_path.resolve()),
        "sha256": sha256_file(baseline_path),
    }
    discovery_inputs = (coverage.get("inputs") or {}).get("discovery") or []
    if baseline_binding not in discovery_inputs:
        raise ValueError(f"{coverage_path}: baseline discovery is not hash-bound")

    coverage_sources = coverage.get("sources")
    if not isinstance(coverage_sources, list):
        raise ValueError(f"{coverage_path}: coverage sources are missing")
    coverage_rows = {
        str(row.get("repo_id") or "").casefold(): row
        for row in coverage_sources
    }
    if len(coverage_rows) != len(coverage_sources):
        raise ValueError(f"{coverage_path}: coverage repositories are missing or duplicated")
    states: Counter[str] = Counter()
    for key, baseline_row in baseline.items():
        coverage_row = coverage_rows.get(key)
        if coverage_row is None:
            raise ValueError(
                f"{coverage_path}: baseline repository is absent: {baseline_row['repo_id']}"
            )
        for field in DRIFT_FIELDS:
            if coverage_row.get(field) != baseline_row[field]:
                raise ValueError(
                    f"{coverage_path}: baseline {field} mismatch: "
                    f"{baseline_row['repo_id']}"
                )
        state = str(coverage_row.get("coverage_state") or "")
        if not state:
            raise ValueError(
                f"{coverage_path}: coverage state is missing: {baseline_row['repo_id']}"
            )
        states[state] += 1
    return states, len(coverage_rows)


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def build_audit(
    baseline_path: Path,
    current_path: Path,
    current_summary_path: Path,
    coverage_path: Path,
) -> dict[str, Any]:
    baseline = load_discovery(baseline_path)
    current = load_discovery(current_path)
    refresh_summary = validate_refresh_summary(
        current_summary_path, current_path, len(current)
    )
    coverage_states, authoritative_coverage_source_count = (
        validate_authoritative_baseline(
        coverage_path, baseline_path, baseline
        )
    )

    baseline_keys = set(baseline)
    current_keys = set(current)
    new_repositories = [current[key] for key in sorted(current_keys - baseline_keys)]
    missing_repositories = [
        baseline[key] for key in sorted(baseline_keys - current_keys)
    ]
    changed_repositories = []
    for key in sorted(baseline_keys & current_keys):
        changes = {
            field: {"before": baseline[key][field], "after": current[key][field]}
            for field in DRIFT_FIELDS
            if baseline[key][field] != current[key][field]
        }
        if changes:
            changed_repositories.append(
                {"repo_id": current[key]["repo_id"], "changes": changes}
            )

    revision_drift_count = sum(
        "revision" in row["changes"] for row in changed_repositories
    )
    inventory_drift_count = sum(
        bool({"repository_bytes", "repository_files"} & row["changes"].keys())
        for row in changed_repositories
    )
    rights_or_access_drift_count = sum(
        bool(
            {"declared_license", "rights_status", "gated", "private"}
            & row["changes"].keys()
        )
        for row in changed_repositories
    )
    drift_detected = bool(
        new_repositories or missing_repositories or changed_repositories
    )
    return {
        "audit_version": AUDIT_VERSION,
        "status": (
            "drift_detected_requires_authoritative_reaudit"
            if drift_detected
            else "verified_no_repository_revision_inventory_or_rights_drift"
        ),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "inputs": {
            "baseline_discovery": {
                "path": str(baseline_path.resolve()),
                "sha256": sha256_file(baseline_path),
            },
            "current_discovery": {
                "path": str(current_path.resolve()),
                "sha256": sha256_file(current_path),
            },
            "current_summary": {
                "path": str(current_summary_path.resolve()),
                "sha256": sha256_file(current_summary_path),
            },
            "authoritative_coverage": {
                "path": str(coverage_path.resolve()),
                "sha256": sha256_file(coverage_path),
            },
        },
        "queries": refresh_summary["queries"],
        "per_query": refresh_summary["per_query"],
        "baseline_source_count": len(baseline),
        "current_source_count": len(current),
        "current_repository_ids": [
            current[key]["repo_id"] for key in sorted(current)
        ],
        "authoritative_coverage_source_count": (
            authoritative_coverage_source_count
        ),
        "authoritative_coverage_complete": (
            set(current) == set(baseline)
            and len(current) == authoritative_coverage_source_count
        ),
        "baseline_coverage_counts": dict(sorted(coverage_states.items())),
        "repository_set_unchanged": not new_repositories and not missing_repositories,
        "new_repository_count": len(new_repositories),
        "new_repositories": new_repositories,
        "missing_repository_count": len(missing_repositories),
        "missing_repositories": missing_repositories,
        "changed_repository_count": len(changed_repositories),
        "changed_repositories": changed_repositories,
        "revision_drift_count": revision_drift_count,
        "inventory_drift_count": inventory_drift_count,
        "rights_or_access_drift_count": rights_or_access_drift_count,
        "payload_retrieval_status": "not_retrieved_metadata_only",
        "remote_state_changed_by_audit": False,
        "safe_next_action": (
            "reaudit_changed_repositories_before_registry_refresh"
            if drift_detected
            else "continue_using_authoritative_revision_bound_registry"
        ),
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "Metadata stability preserves the prior audit boundary; it does not prove "
            "audio identity, rights, quality, uniqueness, or accepted corpus hours."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline-discovery", type=Path, required=True)
    parser.add_argument("--current-discovery", type=Path, required=True)
    parser.add_argument("--current-summary", type=Path, required=True)
    parser.add_argument("--authoritative-coverage", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = build_audit(
        args.baseline_discovery,
        args.current_discovery,
        args.current_summary,
        args.authoritative_coverage,
    )
    write_json_atomic(args.output, result)
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"].startswith("verified_") else 2


if __name__ == "__main__":
    raise SystemExit(main())
