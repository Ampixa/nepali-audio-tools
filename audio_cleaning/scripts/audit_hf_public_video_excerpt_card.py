#!/usr/bin/env python3
"""Audit a pinned HF card for excerpts of third-party public videos."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDIT_VERSION = "hf_public_video_excerpt_card_audit_v1"
LICENSE_RE = re.compile(r"^\s*license:\s*(\S+)\s*$", re.IGNORECASE | re.MULTILINE)
RIGHTS_EVIDENCE_MARKERS = (
    "written permission from",
    "licensed by every source channel",
    "speaker consent",
    "recording release",
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def git_blob_sha1(path: Path) -> str:
    digest = hashlib.sha1()
    size = path.stat().st_size
    digest.update(f"blob {size}\0".encode("ascii"))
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
    inventory_path: Path,
    retrieval_summary_path: Path,
    source_card_path: Path,
    repo_id: str,
    revision: str,
    expected_license: str,
    declared_rows: int,
    declared_hours: float,
    declared_channels: int,
    declared_videos: int,
    required_card_text: list[str],
    output: Path,
) -> dict[str, Any]:
    if min(declared_rows, declared_channels, declared_videos) <= 0 or declared_hours <= 0:
        raise ValueError("declared corpus measures must be positive")
    if not required_card_text or any(not value for value in required_card_text):
        raise ValueError("required card text must be nonempty")

    discovery = load_discovery_row(discovery_path, repo_id)
    if discovery.get("revision") != revision:
        raise ValueError("discovery revision mismatch")
    if discovery.get("declared_license") != expected_license:
        raise ValueError("discovery license mismatch")
    repository_files = int(discovery.get("repository_files") or 0)
    repository_bytes = int(discovery.get("repository_bytes") or 0)
    if repository_files <= 0 or repository_bytes <= 0:
        raise ValueError("discovery repository inventory is incomplete")

    inventory = load_json(inventory_path)
    if inventory.get("status") != "verified":
        raise ValueError("repository inventory is not verified")
    if inventory.get("repo_id") != repo_id:
        raise ValueError("repository inventory ID mismatch")
    if (
        inventory.get("requested_revision") != revision
        or inventory.get("resolved_revision") != revision
    ):
        raise ValueError("repository inventory revision mismatch")
    if inventory.get("payload_retrieval_status") != "not_retrieved":
        raise ValueError("repository inventory unexpectedly reports payload retrieval")
    if expected_license not in (inventory.get("license_tags") or []):
        raise ValueError("repository inventory license mismatch")
    if (
        int(inventory.get("repository_files") or 0) != repository_files
        or int(inventory.get("repository_bytes") or 0) != repository_bytes
    ):
        raise ValueError("repository inventory does not match discovery")
    support_files = inventory.get("support_files")
    if not isinstance(support_files, list) or len(support_files) != 1:
        raise ValueError("repository inventory must contain one support file")
    support = support_files[0]
    if support.get("path") != "README.md":
        raise ValueError("repository support file is not README.md")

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
    card_blob = git_blob_sha1(source_card_path)
    if (
        int(support.get("size") or -1) != source_card_path.stat().st_size
        or support.get("blob_id") != card_blob
    ):
        raise ValueError("source-card inventory binding mismatch")
    if (retrieval.get("response_headers") or {}).get("x_repo_commit") != revision:
        raise ValueError("source-card response does not confirm the requested commit")

    card_text = source_card_path.read_text(encoding="utf-8")
    license_matches = [match.casefold() for match in LICENSE_RE.findall(card_text)]
    if license_matches != [expected_license.casefold()]:
        raise ValueError("source-card license declaration mismatch")
    missing_text = [value for value in required_card_text if value not in card_text]
    if missing_text:
        raise ValueError(f"source card is missing required declarations: {missing_text}")
    rights_markers = [
        marker for marker in RIGHTS_EVIDENCE_MARKERS if marker in card_text.casefold()
    ]
    if rights_markers:
        raise ValueError(
            "source card contains rights evidence requiring a different audit: "
            + ", ".join(rights_markers)
        )

    result = {
        "audit_version": AUDIT_VERSION,
        "status": "blocked_third_party_recording_rights_not_established",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "repo_id": repo_id,
        "revision": revision,
        "repository_files": repository_files,
        "repository_bytes": repository_bytes,
        "discovery": str(discovery_path.resolve()),
        "discovery_sha256": sha256_file(discovery_path),
        "repository_inventory": str(inventory_path.resolve()),
        "repository_inventory_sha256": sha256_file(inventory_path),
        "retrieval_summary": str(retrieval_summary_path.resolve()),
        "retrieval_summary_sha256": sha256_file(retrieval_summary_path),
        "source_card": str(source_card_path.resolve()),
        "source_card_sha256": card_sha256,
        "source_card_git_blob_sha1": card_blob,
        "source_card_declared_license": expected_license,
        "source_card_declared_rows": declared_rows,
        "source_card_declared_hours": declared_hours,
        "source_card_declared_channels": declared_channels,
        "source_card_declared_videos": declared_videos,
        "source_card_required_declarations": required_card_text,
        "source_identity_status": "youtube_video_ids_and_offsets_declared_not_payload_verified",
        "source_recording_class": "third_party_public_youtube_lecture_excerpts",
        "declared_license_scope_status": (
            "repository_tag_does_not_establish_upstream_recording_rights"
        ),
        "original_recording_rights_status": (
            "not_established_by_public_availability_or_research_fair_use_assertion"
        ),
        "channel_owner_permission_status": "absent_from_card",
        "speaker_voice_consent_status": "absent_from_card",
        "intended_use_status": "noncommercial_asr_research_claim_not_tts_authorization",
        "youtube_terms_status": "card_assigns_compliance_verification_to_users",
        "payload_retrieval_status": "not_retrieved",
        "payload_identity_status": "not_compared",
        "prior_disjoint_status": "not_established",
        "quality_status": "not_measured",
        "payload_download_decision": "hold_pending_recording_rights_and_voice_consent",
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "A revision-pinned card can establish the uploader's source and duration claims, "
            "but public availability, a repository license tag, and a research fair-use "
            "assertion do not establish channel-owner recording rights or speaker consent "
            "for TTS. No payload was retrieved, and all corpus-hour totals remain zero."
        ),
    }
    write_json_atomic(output, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--discovery", type=Path, required=True)
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--retrieval-summary", type=Path, required=True)
    parser.add_argument("--source-card", type=Path, required=True)
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--expected-license", required=True)
    parser.add_argument("--declared-rows", type=int, required=True)
    parser.add_argument("--declared-hours", type=float, required=True)
    parser.add_argument("--declared-channels", type=int, required=True)
    parser.add_argument("--declared-videos", type=int, required=True)
    parser.add_argument("--required-card-text", action="append", default=[])
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(
        args.discovery,
        args.inventory,
        args.retrieval_summary,
        args.source_card,
        args.repo_id,
        args.revision,
        args.expected_license,
        args.declared_rows,
        args.declared_hours,
        args.declared_channels,
        args.declared_videos,
        args.required_card_text,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
