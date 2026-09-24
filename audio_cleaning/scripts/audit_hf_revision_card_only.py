#!/usr/bin/env python3
"""Audit a revision-pinned HF card against an authoritative discovery row."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDIT_VERSION = "hf_revision_card_only_audit_v1"
EXAMPLES_RE = re.compile(r"^\s*num_examples:\s*(\d+)\s*$")
LICENSE_RE = re.compile(r"^\s*license:\s*\S+\s*$", re.IGNORECASE)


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


def load_discovery_row(path: Path, repo_id: str) -> dict[str, Any]:
    matches = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        value = json.loads(line)
        if not isinstance(value, dict):
            raise ValueError(f"{path}:{line_number}: expected a JSON object")
        if str(value.get("repo_id") or "").casefold() == repo_id.casefold():
            matches.append(value)
    if len(matches) != 1:
        raise ValueError(f"expected exactly one discovery row for {repo_id}")
    return matches[0]


def split_front_matter(text: str) -> tuple[str, str]:
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        raise ValueError("source card has no YAML front matter")
    for index, line in enumerate(lines[1:], 1):
        if line.strip() == "---":
            return "".join(lines[1:index]), "".join(lines[index + 1 :])
    raise ValueError("source card front matter is not closed")


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def audit(
    discovery_path: Path,
    retrieval_summary_path: Path,
    source_card_path: Path,
    repo_id: str,
    revision: str,
    expected_rows: int,
    output: Path,
) -> dict[str, Any]:
    if expected_rows <= 0:
        raise ValueError("expected rows must be positive")
    discovery = load_discovery_row(discovery_path, repo_id)
    if discovery.get("revision") != revision:
        raise ValueError("discovery revision mismatch")
    if discovery.get("declared_license") is not None:
        raise ValueError("discovery unexpectedly declares a license")
    repository_files = int(discovery.get("repository_files") or 0)
    repository_bytes = int(discovery.get("repository_bytes") or 0)
    if repository_files <= 0 or repository_bytes <= 0:
        raise ValueError("discovery repository inventory is incomplete")

    retrieval = load_json(retrieval_summary_path)
    if retrieval.get("status") != "verified_revision_bound_retrieval":
        raise ValueError("source-card retrieval is not verified")
    if retrieval.get("repo_id") != repo_id or retrieval.get("revision") != revision:
        raise ValueError("source-card retrieval identity mismatch")
    if retrieval.get("source_path") != "README.md":
        raise ValueError("retrieved file is not README.md")
    if retrieval.get("credential_mode") != "public_unauthenticated":
        raise ValueError("source-card retrieval is not public unauthenticated")
    if retrieval.get("credential_value_recorded") is not False:
        raise ValueError("source-card retrieval records a credential value")
    if int(retrieval.get("bytes") or 0) != source_card_path.stat().st_size:
        raise ValueError("source-card byte count mismatch")
    card_sha256 = sha256_file(source_card_path)
    if retrieval.get("sha256") != card_sha256:
        raise ValueError("source-card SHA-256 mismatch")
    headers = retrieval.get("response_headers") or {}
    if headers.get("x_repo_commit") != revision:
        raise ValueError("source-card response does not confirm the requested commit")

    front_matter, body = split_front_matter(source_card_path.read_text(encoding="utf-8"))
    example_counts = [
        int(match.group(1))
        for line in front_matter.splitlines()
        if (match := EXAMPLES_RE.match(line))
    ]
    if not example_counts or sum(example_counts) != expected_rows:
        raise ValueError("source-card declared row count mismatch")
    if body.strip():
        raise ValueError("source card has a nonempty provenance body")
    if any(LICENSE_RE.match(line) for line in front_matter.splitlines()):
        raise ValueError("source card unexpectedly declares a license")

    result = {
        "status": "blocked_original_recording_provenance_missing",
        "audit_version": AUDIT_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "repo_id": repo_id,
        "revision": revision,
        "repository_files": repository_files,
        "repository_bytes": repository_bytes,
        "discovery": str(discovery_path.resolve()),
        "discovery_sha256": sha256_file(discovery_path),
        "retrieval_summary": str(retrieval_summary_path.resolve()),
        "retrieval_summary_sha256": sha256_file(retrieval_summary_path),
        "source_card": str(source_card_path.resolve()),
        "source_card_sha256": card_sha256,
        "source_card_declared_rows": expected_rows,
        "source_card_split_example_counts": example_counts,
        "source_card_body_nonwhitespace_bytes": len(body.strip().encode("utf-8")),
        "source_card_license_status": "absent",
        "original_recording_source_status": "absent",
        "original_recording_rights_status": "absent",
        "speaker_provenance_status": "absent",
        "upstream_overlap_status": "unknown_not_inferred_from_repo_name_or_row_count",
        "payload_audio_retrieved": False,
        "candidate_audio_hours": 0.0,
        "prior_disjoint_additive_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "A repository name, schema, and row count do not establish canonical lineage, "
            "recording rights, duration, speaker identity, overlap, quality, or acceptance. "
            "Only the revision-pinned card was retrieved; all corpus-hour totals remain zero."
        ),
    }
    write_json_atomic(output, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--discovery", type=Path, required=True)
    parser.add_argument("--retrieval-summary", type=Path, required=True)
    parser.add_argument("--source-card", type=Path, required=True)
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--expected-rows", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(
        args.discovery,
        args.retrieval_summary,
        args.source_card,
        args.repo_id,
        args.revision,
        args.expected_rows,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
