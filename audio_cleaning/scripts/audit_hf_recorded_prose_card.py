#!/usr/bin/env python3
"""Audit a revision-pinned HF prose card that claims newly recorded speech."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDIT_VERSION = "hf_recorded_prose_card_audit_v1"
RECORDING_COUNT_RE = re.compile(r"\b(\d+)\s+Nepali audio recordings\b", re.IGNORECASE)
RIGHTS_DETAIL_RE = re.compile(
    r"\b(consent|permission|recording release|speaker release|ownership|rightsholder|"
    r"rights holder|contributor agreement)\b",
    re.IGNORECASE,
)
SPEAKER_IDENTITY_RE = re.compile(
    r"\b(speaker id|speaker_id|speaker name|named speaker|participant id)\b",
    re.IGNORECASE,
)
REQUIRED_COLLECTION_CLAIMS = (
    "ai-assisted generation of medicinal plant descriptions",
    "native nepali speakers recorded each sentence",
    "manual quality verification of all recordings",
    "all recordings are clean, single-speaker clips",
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
    retrieval_summary_path: Path,
    source_card_path: Path,
    repo_id: str,
    revision: str,
    expected_recordings: int,
    expected_license_claim: str,
    output: Path,
) -> dict[str, Any]:
    if expected_recordings <= 0:
        raise ValueError("expected recordings must be positive")
    if not expected_license_claim.strip():
        raise ValueError("expected license claim must be nonempty")

    discovery = load_discovery_row(discovery_path, repo_id)
    if discovery.get("revision") != revision:
        raise ValueError("discovery revision mismatch")
    if discovery.get("declared_license") is not None:
        raise ValueError("discovery now declares a license; policy review is required")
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

    card = source_card_path.read_text(encoding="utf-8")
    card_folded = card.casefold()
    if card.lstrip().startswith("---"):
        raise ValueError("source card unexpectedly contains YAML front matter")
    count_matches = [int(value) for value in RECORDING_COUNT_RE.findall(card)]
    if count_matches != [expected_recordings]:
        raise ValueError("source-card recording count mismatch")
    if expected_license_claim.casefold() not in card_folded:
        raise ValueError("expected prose license claim is missing")
    missing_claims = [claim for claim in REQUIRED_COLLECTION_CLAIMS if claim not in card_folded]
    if missing_claims:
        raise ValueError(f"required collection claims are missing: {missing_claims}")
    if "16khz wav audio format" not in card_folded:
        raise ValueError("source-card audio-format claim is missing")
    if RIGHTS_DETAIL_RE.search(card):
        raise ValueError("source card now contains recording-rights detail; new review required")
    if SPEAKER_IDENTITY_RE.search(card):
        raise ValueError("source card now contains speaker identity detail; new review required")

    result = {
        "status": "blocked_recording_rights_and_speaker_provenance_missing",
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
        "source_card_body_bytes": source_card_path.stat().st_size,
        "source_card_declared_recordings": expected_recordings,
        "source_card_audio_format_claim": "16kHz WAV",
        "source_card_license_claim": expected_license_claim,
        "license_evidence_status": "prose_claim_only_hub_license_tag_absent",
        "collection_claims": {
            "ai_assisted_text_generation": True,
            "native_nepali_speakers_recorded_sentences": True,
            "manual_quality_verification": True,
            "clean_single_speaker_clips": True,
        },
        "original_recording_source_status": "card_claims_direct_collection_without_contributor_detail",
        "original_recording_rights_status": "absent_consent_release_ownership_chain",
        "speaker_provenance_status": "unnamed_speakers_no_stable_ids",
        "upstream_overlap_status": "unknown",
        "payload_audio_retrieved": False,
        "candidate_audio_hours": 0.0,
        "prior_disjoint_additive_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "A prose license and direct-recording claim do not establish contributor consent, "
            "recording ownership, relicensing authority, stable speaker identity, duration, "
            "overlap, listening results, or final acceptance. Only the revision-pinned card was "
            "retrieved; all corpus-hour totals remain zero."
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
    parser.add_argument("--expected-recordings", type=int, required=True)
    parser.add_argument("--expected-license-claim", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(
        args.discovery,
        args.retrieval_summary,
        args.source_card,
        args.repo_id,
        args.revision,
        args.expected_recordings,
        args.expected_license_claim,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
