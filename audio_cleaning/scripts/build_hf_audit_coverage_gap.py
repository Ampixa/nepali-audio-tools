#!/usr/bin/env python3
"""Build a revision-checked coverage gap report for Hugging Face source audits."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


REPORT_VERSION = "hf_audit_coverage_gap_v1"
COVERAGE_STATES = (
    "authoritative_registry",
    "policy_governed_not_registry",
    "triage_decision_not_registry",
    "unclassified_not_registry",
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


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        value = json.loads(line)
        if not isinstance(value, dict):
            raise ValueError(f"{path}:{line_number}: expected a JSON object")
        rows.append(value)
    return rows


def validate_revision(value: Any, context: str) -> str:
    revision = str(value or "")
    if len(revision) != 40 or any(char not in "0123456789abcdef" for char in revision):
        raise ValueError(f"{context}: invalid Git revision")
    return revision


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def load_discovery(paths: list[Path]) -> tuple[dict[str, dict[str, Any]], list[dict[str, str]]]:
    rows_by_key: dict[str, dict[str, Any]] = {}
    sources = []
    for path in paths:
        sources.append({"path": str(path.resolve()), "sha256": sha256_file(path)})
        for row in load_jsonl(path):
            repo_id = str(row.get("repo_id") or "")
            revision = validate_revision(row.get("revision"), f"{path}:{repo_id}")
            if not repo_id:
                raise ValueError(f"{path}: discovery row has no repository ID")
            normalized = {
                "repo_id": repo_id,
                "revision": revision,
                "repository_bytes": int(row.get("repository_bytes") or 0),
                "repository_files": int(row.get("repository_files") or 0),
                "declared_license": row.get("declared_license"),
                "rights_status": row.get("rights_status"),
                "gated": row.get("gated"),
                "private": bool(row.get("private")),
                "downloads": int(row.get("downloads") or 0),
                "likes": int(row.get("likes") or 0),
                "source_url": row.get("source_url"),
            }
            key = repo_id.casefold()
            previous = rows_by_key.get(key)
            if previous is not None and previous != normalized:
                raise ValueError(f"conflicting discovery rows for {repo_id}")
            rows_by_key[key] = normalized
    return rows_by_key, sources


def parse_hf_repo_url(value: Any) -> tuple[str, str | None] | None:
    if not value:
        return None
    parsed = urlparse(str(value))
    if parsed.hostname != "huggingface.co":
        return None
    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) < 3 or parts[0] != "datasets":
        return None
    repo_id = f"{parts[1]}/{parts[2]}"
    revision = None
    if len(parts) >= 5 and parts[3] in {"blob", "tree"}:
        candidate = parts[4]
        if len(candidate) == 40 and all(char in "0123456789abcdef" for char in candidate):
            revision = candidate
    return repo_id, revision


def load_registry(path: Path) -> dict[str, dict[str, Any]]:
    value = load_json(path)
    if value.get("status") != "verified_revision_bound_zero_hour_registry":
        raise ValueError(f"{path}: registry status is not verified")
    for field in ("candidate_audio_hours", "counted_hours", "final_accepted_hours"):
        if float(value.get(field) or 0.0) != 0.0:
            raise ValueError(f"{path}: registry {field} is not zero")
    sources = value.get("sources")
    if not isinstance(sources, list) or int(value.get("source_count") or 0) != len(sources):
        raise ValueError(f"{path}: registry source count does not reconcile")
    result = {}
    for source in sources:
        repo_id = str(source.get("repo_id") or "")
        key = repo_id.casefold()
        if not repo_id or key in result:
            raise ValueError(f"{path}: missing or duplicate registry repository: {repo_id}")
        result[key] = source
    return result


def load_triage(path: Path) -> dict[str, dict[str, Any]]:
    value = load_json(path)
    decisions = value.get("decisions")
    if not isinstance(decisions, list):
        raise ValueError(f"{path}: triage decisions are missing")
    result = {}
    for decision in decisions:
        repo_id = str(decision.get("repo_id") or "")
        key = repo_id.casefold()
        if not repo_id or key in result:
            raise ValueError(f"{path}: missing or duplicate triage repository: {repo_id}")
        validate_revision(decision.get("revision"), f"{path}:{repo_id}")
        result[key] = decision
    return result


def load_policy(path: Path) -> dict[str, dict[str, Any]]:
    value = load_json(path)
    sources = value.get("sources")
    if not isinstance(sources, dict):
        raise ValueError(f"{path}: policy sources are missing")
    result = {}
    for source_key, policy in sources.items():
        if not isinstance(policy, dict):
            raise ValueError(f"{path}: policy source {source_key} is not an object")
        parsed = parse_hf_repo_url(policy.get("source_url"))
        if parsed is None:
            continue
        repo_id, revision = parsed
        key = repo_id.casefold()
        if key in result:
            raise ValueError(f"{path}: duplicate Hugging Face policy repository: {repo_id}")
        result[key] = {
            "policy_source_key": source_key,
            "policy_rights_status": policy.get("rights_status"),
            "policy_license": policy.get("license"),
            "policy_revision": revision,
        }
    return result


def priority(row: dict[str, Any]) -> tuple[int, str]:
    gated = str(row.get("gated")).casefold() not in {"false", "none", "0", ""}
    if row.get("private") or gated:
        return 3, "restricted_metadata_or_access"
    if row.get("declared_license"):
        return 1, "public_with_declared_license_requires_provenance_audit"
    return 2, "public_missing_license_requires_card_audit"


def build_report(
    discovery_paths: list[Path],
    registry_path: Path,
    triage_path: Path,
    policy_path: Path,
    expected_discovery_count: int,
    output: Path,
) -> dict[str, Any]:
    discovery, discovery_sources = load_discovery(discovery_paths)
    if len(discovery) != expected_discovery_count:
        raise ValueError(
            f"discovery count mismatch: expected {expected_discovery_count}, got {len(discovery)}"
        )
    registry = load_registry(registry_path)
    triage = load_triage(triage_path)
    policy = load_policy(policy_path)

    rows = []
    for key, discovered in discovery.items():
        registry_entry = registry.get(key)
        triage_entry = triage.get(key)
        policy_entry = policy.get(key)
        if registry_entry is not None:
            for field in ("revision", "repository_bytes", "repository_files"):
                if registry_entry.get(field) != discovered[field]:
                    raise ValueError(
                        f"registry {field} does not match discovery: {discovered['repo_id']}"
                    )
        if triage_entry is not None and triage_entry.get("revision") != discovered["revision"]:
            raise ValueError(f"triage revision does not match discovery: {discovered['repo_id']}")
        if (
            policy_entry is not None
            and policy_entry["policy_revision"] is not None
            and policy_entry["policy_revision"] != discovered["revision"]
        ):
            raise ValueError(f"policy revision does not match discovery: {discovered['repo_id']}")

        if registry_entry is not None:
            state = "authoritative_registry"
        elif triage_entry is not None:
            state = "triage_decision_not_registry"
        elif policy_entry is not None:
            state = "policy_governed_not_registry"
        else:
            state = "unclassified_not_registry"
        tier, reason = priority(discovered)
        row = {
            **discovered,
            "coverage_state": state,
            "audit_priority_tier": tier if state == "unclassified_not_registry" else None,
            "audit_priority_reason": reason if state == "unclassified_not_registry" else None,
            "registry_decision_status": (
                registry_entry.get("decision_status") if registry_entry is not None else None
            ),
            "registry_decision_artifact_sha256": (
                registry_entry.get("decision_artifact_sha256")
                if registry_entry is not None
                else None
            ),
            "triage_decision": (
                triage_entry.get("decision") if triage_entry is not None else None
            ),
            **(policy_entry or {}),
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        rows.append(row)

    rows.sort(key=lambda row: row["repo_id"].casefold())
    unclassified = [row for row in rows if row["coverage_state"] == "unclassified_not_registry"]
    unclassified.sort(
        key=lambda row: (
            row["audit_priority_tier"],
            -row["repository_bytes"],
            row["repo_id"].casefold(),
        )
    )
    coverage_counts = Counter(row["coverage_state"] for row in rows)
    result = {
        "report_version": REPORT_VERSION,
        "status": "verified_revision_bound_coverage_gap",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "inputs": {
            "discovery": discovery_sources,
            "registry": {"path": str(registry_path.resolve()), "sha256": sha256_file(registry_path)},
            "triage": {"path": str(triage_path.resolve()), "sha256": sha256_file(triage_path)},
            "policy": {"path": str(policy_path.resolve()), "sha256": sha256_file(policy_path)},
        },
        "discovered_source_count": len(rows),
        "discovered_repository_bytes": sum(row["repository_bytes"] for row in rows),
        "coverage_counts": {state: coverage_counts[state] for state in COVERAGE_STATES},
        "registry_coverage_bytes": sum(
            row["repository_bytes"]
            for row in rows
            if row["coverage_state"] == "authoritative_registry"
        ),
        "unclassified_source_count": len(unclassified),
        "unclassified_repository_bytes": sum(row["repository_bytes"] for row in unclassified),
        "triage_sources_outside_discovery": sorted(
            triage_entry["repo_id"] for key, triage_entry in triage.items() if key not in discovery
        ),
        "policy_sources_outside_discovery": sorted(
            policy_entry["policy_source_key"] for key, policy_entry in policy.items() if key not in discovery
        ),
        "unclassified_queue": unclassified,
        "sources": rows,
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "Repository bytes measure pinned metadata review coverage only. They may include "
            "mirrors, derivatives, synthetic audio, and repeated payloads; they are not unique "
            "audio bytes or eligible hours. Every row remains zero-hour until source-specific "
            "provenance, rights, overlap, quality, speaker, listening, and packaging gates pass."
        ),
    }
    write_json_atomic(output, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--discovery", type=Path, action="append", required=True)
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--triage", type=Path, required=True)
    parser.add_argument("--policy", type=Path, required=True)
    parser.add_argument("--expected-discovery-count", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = build_report(
        args.discovery,
        args.registry,
        args.triage,
        args.policy,
        args.expected_discovery_count,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
