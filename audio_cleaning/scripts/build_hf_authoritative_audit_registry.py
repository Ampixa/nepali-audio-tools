#!/usr/bin/env python3
"""Build a revision-checked registry from authoritative Hugging Face audits."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


REGISTRY_VERSION = "hf_authoritative_revision_audit_registry_v2"
AUDIT_MANIFEST_STATUS = "verified_authoritative_audit_inputs"
GENERIC_DECISION_STATUSES = {"blocked", "complete", "running", "verified", "waiting"}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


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


def load_audit_manifest(path: Path) -> tuple[list[Path], dict[str, Any]]:
    value = load_json(path)
    if value.get("status") != AUDIT_MANIFEST_STATUS:
        raise ValueError(f"{path}: audit manifest status is not verified")
    audits = value.get("audits")
    if not isinstance(audits, list) or not audits:
        raise ValueError(f"{path}: audit manifest has no audits")
    if int(value.get("audit_artifact_count") or 0) != len(audits):
        raise ValueError(f"{path}: audit manifest artifact count does not reconcile")
    audit_paths = []
    seen: set[Path] = set()
    for row in audits:
        if not isinstance(row, dict):
            raise ValueError(f"{path}: audit manifest row is not an object")
        audit_path = Path(str(row.get("path") or "")).resolve()
        if audit_path in seen:
            raise ValueError(f"{path}: duplicate audit artifact: {audit_path}")
        seen.add(audit_path)
        if not audit_path.is_file():
            raise ValueError(f"{path}: audit artifact is missing: {audit_path}")
        if row.get("sha256") != sha256_file(audit_path):
            raise ValueError(f"{path}: audit artifact hash mismatch: {audit_path}")
        audit_paths.append(audit_path)
    sources = value.get("sources")
    if not isinstance(sources, list) or not sources:
        raise ValueError(f"{path}: audit manifest has no sources")
    if int(value.get("source_count") or 0) != len(sources):
        raise ValueError(f"{path}: audit manifest source count does not reconcile")
    declared_sources = {}
    for row in sources:
        if not isinstance(row, dict):
            raise ValueError(f"{path}: audit manifest source row is not an object")
        repo_id = str(row.get("repo_id") or "")
        if not repo_id or repo_id in declared_sources:
            raise ValueError(f"{path}: missing or duplicate manifest source: {repo_id}")
        declared_sources[repo_id] = row
    expanded_sources = {}
    for audit_path in audit_paths:
        for row in expand_audit(audit_path):
            repo_id = row["repo_id"]
            if repo_id in expanded_sources:
                raise ValueError(f"{path}: duplicate audited manifest source: {repo_id}")
            expanded_sources[repo_id] = row
    if set(declared_sources) != set(expanded_sources):
        raise ValueError(f"{path}: audit manifest source set does not match artifacts")
    required_fields = (
        "revision",
        "repository_bytes",
        "decision_status",
        "decision_artifact",
        "decision_artifact_sha256",
    )
    for repo_id, declared in declared_sources.items():
        expanded = expanded_sources[repo_id]
        normalized = dict(declared)
        normalized["decision_artifact"] = str(
            Path(str(declared.get("decision_artifact") or "")).resolve()
        )
        if any(normalized.get(field) != expanded.get(field) for field in required_fields):
            raise ValueError(f"{path}: audit manifest source does not match artifact: {repo_id}")
        if expanded.get("repository_files") is not None and declared.get(
            "repository_files"
        ) != expanded.get("repository_files"):
            raise ValueError(
                f"{path}: audit manifest source file count does not match artifact: {repo_id}"
            )
    return audit_paths, {
        "path": str(path.resolve()),
        "sha256": sha256_file(path),
        "source_count": len(sources),
        "audit_artifact_count": len(audits),
    }


def validate_revision(value: Any, context: str) -> str:
    revision = str(value or "")
    if len(revision) != 40 or any(char not in "0123456789abcdef" for char in revision):
        raise ValueError(f"{context}: invalid Git revision")
    return revision


def validate_zero_hours(value: dict[str, Any], context: str) -> None:
    for field in (
        "candidate_audio_hours",
        "prior_disjoint_additive_hours",
        "right_prior_disjoint_additive_hours",
        "counted_hours",
        "final_accepted_hours",
    ):
        if field in value and value[field] is not None and float(value[field]) != 0.0:
            raise ValueError(f"{context}: {field} is not zero")


def expand_audit(path: Path) -> list[dict[str, Any]]:
    value = load_json(path)
    validate_zero_hours(value, str(path))
    status = str(value.get("status") or "")
    if not status:
        raise ValueError(f"{path}: audit status is missing")
    if status in GENERIC_DECISION_STATUSES:
        raise ValueError(f"{path}: audit status is not source-specific: {status}")
    artifact_sha256 = sha256_file(path)
    artifact = str(path.resolve())

    members = value.get("members")
    if isinstance(members, list):
        if not members:
            raise ValueError(f"{path}: family audit has no members")
        rows = []
        for member in members:
            if not isinstance(member, dict):
                raise ValueError(f"{path}: family member is not an object")
            rows.append(
                {
                    "repo_id": str(member.get("repo_id") or ""),
                    "revision": validate_revision(member.get("revision"), str(path)),
                    "repository_bytes": int(member.get("repository_bytes") or 0),
                    "repository_files": int(member.get("repository_files") or 0),
                    "decision_status": status,
                    "decision_artifact": artifact,
                    "decision_artifact_sha256": artifact_sha256,
                    "member_audit_sha256": member.get("audit_sha256"),
                    "member_inventory_sha256": member.get("inventory_sha256"),
                    "member_source_card_sha256": member.get("source_card_sha256"),
                }
            )
        return rows

    if value.get("left_repo_id") and value.get("right_repo_id"):
        return [
            {
                "repo_id": str(value["left_repo_id"]),
                "revision": validate_revision(value.get("left_revision"), str(path)),
                "repository_bytes": int(value.get("left_repository_bytes") or 0),
                "repository_files": None,
                "repository_audio_files": int(value.get("audio_file_count") or 0),
                "decision_status": "verified_pair_reference_audio_identity_only",
                "decision_artifact": artifact,
                "decision_artifact_sha256": artifact_sha256,
            },
            {
                "repo_id": str(value["right_repo_id"]),
                "revision": validate_revision(value.get("right_revision"), str(path)),
                "repository_bytes": int(value.get("right_repository_bytes") or 0),
                "repository_files": None,
                "repository_audio_files": int(value.get("audio_file_count") or 0),
                "decision_status": "verified_exact_audio_mirror_nonadditive",
                "decision_artifact": artifact,
                "decision_artifact_sha256": artifact_sha256,
            },
        ]

    repo_id = str(value.get("repo_id") or "")
    if not repo_id:
        raise ValueError(f"{path}: repository ID is missing")
    revision = validate_revision(
        value.get("revision")
        or value.get("resolved_revision")
        or value.get("requested_revision"),
        str(path),
    )
    return [
        {
            "repo_id": repo_id,
            "revision": revision,
            "repository_bytes": int(value.get("repository_bytes") or 0),
            "repository_files": int(value.get("repository_files") or 0),
            "decision_status": status,
            "decision_artifact": artifact,
            "decision_artifact_sha256": artifact_sha256,
        }
    ]


def load_discovery(paths: list[Path]) -> tuple[dict[str, dict[str, Any]], list[dict[str, str]]]:
    by_repo: dict[str, dict[str, Any]] = {}
    sources = []
    for path in paths:
        sources.append({"path": str(path.resolve()), "sha256": sha256_file(path)})
        for row in load_jsonl(path):
            repo_id = str(row.get("repo_id") or "")
            if not repo_id:
                raise ValueError(f"{path}: discovery row has no repository ID")
            revision = validate_revision(row.get("revision"), f"{path}:{repo_id}")
            previous = by_repo.get(repo_id)
            if previous is not None and previous["revision"] != revision:
                raise ValueError(f"discovery revision conflict for {repo_id}")
            by_repo[repo_id] = {
                "revision": revision,
                "repository_bytes": int(row.get("repository_bytes") or 0),
                "repository_files": int(row.get("repository_files") or 0),
                "declared_license": row.get("declared_license"),
                "rights_status": row.get("rights_status"),
                "gated": row.get("gated"),
                "private": row.get("private"),
                "source_url": row.get("source_url"),
            }
    return by_repo, sources


def build_registry(
    discovery_paths: list[Path],
    audit_paths: list[Path],
    expected_repo_count: int,
    output: Path,
    audit_manifest_paths: list[Path] | None = None,
) -> dict[str, Any]:
    manifest_paths = audit_manifest_paths or []
    if not discovery_paths or (not audit_paths and not manifest_paths):
        raise ValueError("at least one discovery and one audit source are required")
    if expected_repo_count <= 0:
        raise ValueError("expected repository count must be positive")
    discovery, discovery_sources = load_discovery(discovery_paths)
    resolved_audit_paths = [path.resolve() for path in audit_paths]
    manifest_audit_paths: list[Path] = []
    audit_manifest_sources = []
    for manifest_path in manifest_paths:
        manifest_audits, manifest_source = load_audit_manifest(manifest_path)
        manifest_audit_paths.extend(manifest_audits)
        audit_manifest_sources.append(manifest_source)
    if len(manifest_audit_paths) != len(set(manifest_audit_paths)) or set(
        resolved_audit_paths
    ).intersection(manifest_audit_paths):
        raise ValueError("duplicate audit artifact across direct and manifest inputs")
    resolved_audit_paths.extend(manifest_audit_paths)
    entries = []
    seen: set[str] = set()
    for audit_path in resolved_audit_paths:
        for entry in expand_audit(audit_path):
            repo_id = entry["repo_id"]
            if not repo_id or repo_id in seen:
                raise ValueError(f"missing or duplicate audited repository: {repo_id}")
            seen.add(repo_id)
            discovered = discovery.get(repo_id)
            if discovered is None:
                raise ValueError(f"audited repository is absent from discovery: {repo_id}")
            if entry["revision"] != discovered["revision"]:
                raise ValueError(f"audited revision does not match discovery: {repo_id}")
            if entry["repository_bytes"] != discovered["repository_bytes"]:
                raise ValueError(f"audited repository bytes do not match discovery: {repo_id}")
            if (
                entry["repository_files"] is not None
                and entry["repository_files"] != discovered["repository_files"]
            ):
                raise ValueError(f"audited repository files do not match discovery: {repo_id}")
            entry.update(
                repository_files=discovered["repository_files"],
                declared_license=discovered["declared_license"],
                rights_status=discovered["rights_status"],
                gated=discovered["gated"],
                private=discovered["private"],
                source_url=discovered["source_url"],
                candidate_audio_hours=0.0,
                counted_hours=0.0,
                final_accepted_hours=0.0,
            )
            entries.append(entry)
    if len(entries) != expected_repo_count:
        raise ValueError(
            f"audited repository count mismatch: expected {expected_repo_count}, got {len(entries)}"
        )
    entries.sort(key=lambda row: row["repo_id"].casefold())
    decision_counts = Counter(row["decision_status"] for row in entries)
    result = {
        "registry_version": REGISTRY_VERSION,
        "status": "verified_revision_bound_zero_hour_registry",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "discovery_sources": discovery_sources,
        "audit_manifest_sources": audit_manifest_sources,
        "source_count": len(entries),
        "cataloged_repository_bytes": sum(row["repository_bytes"] for row in entries),
        "decision_counts": dict(sorted(decision_counts.items())),
        "sources": entries,
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "This registry binds source decisions to pinned discovery revisions and audit "
            "hashes. Cataloged repository bytes measure review coverage, not unique payload "
            "bytes or eligible corpus hours. Every source remains zero-hour until its own "
            "provenance, rights, overlap, quality, speaker, listening, and packaging gates pass."
        ),
    }
    write_json_atomic(output, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--discovery", type=Path, action="append", required=True)
    parser.add_argument("--audit", type=Path, action="append", default=[])
    parser.add_argument("--audit-manifest", type=Path, action="append", default=[])
    parser.add_argument("--expected-repo-count", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = build_registry(
        args.discovery,
        args.audit,
        args.expected_repo_count,
        args.output,
        args.audit_manifest,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
