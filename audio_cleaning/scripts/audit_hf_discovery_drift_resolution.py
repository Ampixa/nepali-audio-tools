#!/usr/bin/env python3
"""Verify that detected Hugging Face discovery drift has been reclassified."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDIT_VERSION = "hf_discovery_drift_resolution_audit_v1"
ZERO_HOUR_FIELDS = (
    "candidate_audio_hours",
    "counted_hours",
    "final_accepted_hours",
)
REQUIRES_EXACT_REAUDIT = {
    "revision",
    "repository_bytes",
    "repository_files",
    "declared_license",
    "rights_status",
    "private",
}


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


def validate_zero_hours(value: dict[str, Any], context: str) -> None:
    for field in ZERO_HOUR_FIELDS:
        if field not in value:
            raise ValueError(f"{context}: {field} is missing")
        if float(value[field]) != 0.0:
            raise ValueError(f"{context}: {field} is not zero")


def validate_binding(binding: Any, context: str) -> dict[str, str]:
    if not isinstance(binding, dict):
        raise ValueError(f"{context}: input binding is missing")
    path = Path(str(binding.get("path") or "")).resolve()
    expected_sha256 = str(binding.get("sha256") or "")
    if not path.is_file():
        raise ValueError(f"{context}: bound file is missing")
    if sha256_file(path) != expected_sha256:
        raise ValueError(f"{context}: bound file digest mismatch")
    return {"path": str(path), "sha256": expected_sha256}


def load_reaudits(paths: list[Path]) -> dict[str, tuple[Path, dict[str, Any]]]:
    result: dict[str, tuple[Path, dict[str, Any]]] = {}
    for path in paths:
        audit = load_json(path)
        repo_id = str(audit.get("repo_id") or "")
        key = repo_id.casefold()
        if repo_id.count("/") != 1 or key in result:
            raise ValueError(f"{path}: missing or duplicate re-audit repository")
        if not str(audit.get("status") or "").startswith("verified_"):
            raise ValueError(f"{path}: re-audit status is not verified")
        validate_zero_hours(audit, str(path))
        revision = str(audit.get("revision") or "")
        if len(revision) != 40 or any(char not in "0123456789abcdef" for char in revision):
            raise ValueError(f"{path}: invalid re-audit revision")
        result[key] = (path.resolve(), audit)
    return result


def build_resolution(
    drift_path: Path,
    current_coverage_path: Path,
    revision_reaudit_paths: list[Path],
) -> dict[str, Any]:
    drift = load_json(drift_path)
    coverage = load_json(current_coverage_path)
    if drift.get("status") != "drift_detected_requires_authoritative_reaudit":
        raise ValueError("discovery drift audit does not require resolution")
    if drift.get("safe_next_action") != "reaudit_changed_repositories_before_registry_refresh":
        raise ValueError("discovery drift audit safe-next-action mismatch")
    validate_zero_hours(drift, str(drift_path))
    if int(drift.get("new_repository_count") or 0) or int(
        drift.get("missing_repository_count") or 0
    ):
        raise ValueError("repository-set drift requires a full source admission audit")
    if drift.get("repository_set_unchanged") is not True:
        raise ValueError("repository set is not unchanged")

    changed = drift.get("changed_repositories")
    if not isinstance(changed, list) or not changed:
        raise ValueError("changed repositories are missing")
    if int(drift.get("changed_repository_count") or 0) != len(changed):
        raise ValueError("changed repository count does not reconcile")

    if coverage.get("status") != "verified_revision_bound_coverage_gap":
        raise ValueError("current authoritative coverage is not verified")
    validate_zero_hours(coverage, str(current_coverage_path))
    if int(coverage.get("unclassified_source_count") or 0) != 0:
        raise ValueError("current authoritative coverage is incomplete")

    current_binding = validate_binding(
        (drift.get("inputs") or {}).get("current_discovery"),
        "drift current discovery",
    )
    coverage_discovery = (coverage.get("inputs") or {}).get("discovery")
    if coverage_discovery != [current_binding]:
        raise ValueError("current coverage is not bound to the drift discovery")

    source_rows = coverage.get("sources")
    if not isinstance(source_rows, list):
        raise ValueError("current coverage sources are missing")
    sources = {
        str(row.get("repo_id") or "").casefold(): row
        for row in source_rows
        if isinstance(row, dict)
    }
    if len(sources) != len(source_rows):
        raise ValueError("current coverage repositories are missing or duplicated")
    if len(sources) != int(drift.get("current_source_count") or 0):
        raise ValueError("current coverage source count does not reconcile")

    reaudits = load_reaudits(revision_reaudit_paths)
    required_reaudit_keys: set[str] = set()
    resolutions = []
    for changed_row in changed:
        if not isinstance(changed_row, dict):
            raise ValueError("invalid changed repository row")
        repo_id = str(changed_row.get("repo_id") or "")
        key = repo_id.casefold()
        changes = changed_row.get("changes")
        if not isinstance(changes, dict) or not changes:
            raise ValueError(f"{repo_id}: drift changes are missing")
        source = sources.get(key)
        if source is None:
            raise ValueError(f"{repo_id}: changed repository is absent from current coverage")
        if source.get("coverage_state") == "unclassified_not_registry":
            raise ValueError(f"{repo_id}: changed repository remains unclassified")
        validate_zero_hours(source, f"current coverage:{repo_id}")
        for field, transition in changes.items():
            if not isinstance(transition, dict) or "after" not in transition:
                raise ValueError(f"{repo_id}: invalid {field} transition")
            if source.get(field) != transition["after"]:
                raise ValueError(f"{repo_id}: current coverage {field} mismatch")

        needs_reaudit = bool(REQUIRES_EXACT_REAUDIT & set(changes))
        if needs_reaudit:
            required_reaudit_keys.add(key)
            binding = reaudits.get(key)
            if binding is None:
                raise ValueError(f"{repo_id}: exact-revision re-audit is missing")
            path, audit = binding
            if audit.get("revision") != source.get("revision"):
                raise ValueError(f"{repo_id}: re-audit revision mismatch")
            for field in ("repository_bytes", "repository_files"):
                if int(audit.get(field) or -1) != int(source.get(field) or -2):
                    raise ValueError(f"{repo_id}: re-audit {field} mismatch")
            resolution = {
                "mode": "exact_revision_reaudit",
                "audit": {"path": str(path), "sha256": sha256_file(path)},
                "audit_status": audit["status"],
            }
        else:
            if set(changes) != {"gated"}:
                raise ValueError(f"{repo_id}: unsupported drift without exact re-audit")
            resolution = {
                "mode": "unchanged_revision_access_reclassification",
                "audit": None,
                "audit_status": None,
            }
        resolutions.append(
            {
                "repo_id": repo_id,
                "revision": source.get("revision"),
                "changes": changes,
                "coverage_state": source.get("coverage_state"),
                "current_decision": source.get("triage_decision")
                or source.get("registry_decision_status")
                or source.get("policy_rights_status"),
                **resolution,
                "candidate_audio_hours": 0.0,
                "counted_hours": 0.0,
                "final_accepted_hours": 0.0,
            }
        )

    if set(reaudits) != required_reaudit_keys:
        raise ValueError("re-audit inputs do not exactly match repositories requiring re-audit")

    resolutions.sort(key=lambda row: row["repo_id"].casefold())
    return {
        "audit_version": AUDIT_VERSION,
        "status": "verified_authoritative_hf_drift_resolved_zero_hour",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "inputs": {
            "drift_audit": {
                "path": str(drift_path.resolve()),
                "sha256": sha256_file(drift_path),
            },
            "current_authoritative_coverage": {
                "path": str(current_coverage_path.resolve()),
                "sha256": sha256_file(current_coverage_path),
            },
            "current_discovery": current_binding,
        },
        "current_source_count": len(sources),
        "changed_repository_count": len(resolutions),
        "resolved_repository_count": len(resolutions),
        "unresolved_repository_count": 0,
        "exact_revision_reaudit_count": len(required_reaudit_keys),
        "unchanged_revision_access_reclassification_count": sum(
            row["mode"] == "unchanged_revision_access_reclassification"
            for row in resolutions
        ),
        "resolutions": resolutions,
        "payload_scope": "revision_reaudits_only_under_source_specific_bounds",
        "remote_state_changed_by_audit": False,
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "safe_next_action": "refresh_program_checkpoint_with_current_authoritative_coverage",
        "counting_rule": (
            "Resolving repository metadata drift only restores the authoritative audit "
            "boundary. It does not establish additive, licensed, unique, quality-approved, "
            "or final-accepted TTS audio hours."
        ),
    }


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--drift-audit", type=Path, required=True)
    parser.add_argument("--current-authoritative-coverage", type=Path, required=True)
    parser.add_argument("--revision-reaudit", type=Path, action="append", default=[])
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = build_resolution(
        args.drift_audit,
        args.current_authoritative_coverage,
        args.revision_reaudit,
    )
    write_json_atomic(args.output, result)
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
