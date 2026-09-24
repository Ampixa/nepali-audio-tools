#!/usr/bin/env python3
"""Audit paired InfoBay call-center cards as a licensing lead, not a corpus."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import socket
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml


AUDIT_VERSION = "infobay_nepali_call_center_cards_v1"
DURATION_RE = re.compile(r"Duration:\s*([0-9,]+(?:\.[0-9]+)?)\s*hours", re.IGNORECASE)
TOTAL_RE = re.compile(
    r"containing\s+([0-9,]+(?:\.[0-9]+)?)\s+hours.*?across\s+([0-9]+)\s+languages",
    re.IGNORECASE | re.DOTALL,
)
RATE_RE = re.compile(r"Sampling Rate:\s*([0-9,]+)\s*Hz", re.IGNORECASE)


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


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


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as source:
        return [json.loads(line) for line in source if line.strip()]


def front_matter(text: str) -> dict[str, Any]:
    if not text.startswith("---\n"):
        raise ValueError("source card has no YAML front matter")
    end = text.find("\n---\n", 4)
    if end < 0:
        raise ValueError("source card YAML front matter is unterminated")
    value = yaml.safe_load(text[4:end])
    if not isinstance(value, dict):
        raise ValueError("source card YAML front matter is not an object")
    return value


def verify_card(
    inventory_path: Path,
    retrieval_manifest_path: Path,
    source_card: Path,
    channel_configuration: str,
) -> dict[str, Any]:
    inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
    if inventory.get("status") != "verified":
        raise ValueError(f"{channel_configuration} inventory is not verified")
    retrieval_rows = read_jsonl(retrieval_manifest_path)
    if len(retrieval_rows) != 1 or retrieval_rows[0].get("source_path") != "README.md":
        raise ValueError(f"{channel_configuration} retrieval must contain only README.md")
    retrieval = retrieval_rows[0]
    if retrieval.get("status") != "verified":
        raise ValueError(f"{channel_configuration} README retrieval is not verified")
    if Path(str(retrieval.get("local_path") or "")).resolve() != source_card.resolve():
        raise ValueError(f"{channel_configuration} README path mismatch")
    expected = inventory["support_files"][0]
    if source_card.stat().st_size != int(expected["size"]):
        raise ValueError(f"{channel_configuration} README size mismatch")
    if git_blob_sha1(source_card) != expected["blob_id"]:
        raise ValueError(f"{channel_configuration} README Git blob mismatch")
    if sha256_file(source_card) != retrieval.get("sha256"):
        raise ValueError(f"{channel_configuration} README SHA-256 mismatch")

    text = source_card.read_text(encoding="utf-8")
    metadata = front_matter(text)
    if metadata.get("license") != "cc-by-4.0":
        raise ValueError(f"{channel_configuration} sample-card license mismatch")
    duration_match = DURATION_RE.search(text)
    total_match = TOTAL_RE.search(text)
    rate_match = RATE_RE.search(text)
    if duration_match is None or total_match is None or rate_match is None:
        raise ValueError(f"{channel_configuration} source-card statistics are incomplete")
    expected_phrase = f"{channel_configuration}-channel"
    if expected_phrase.lower() not in text.lower():
        raise ValueError(f"{channel_configuration} channel configuration is not evidenced")
    lower = text.lower()
    required_phrases = [
        "it contains only sample data",
        "enterprise licensing options",
        "procured through formal agreements",
        "research and educational purposes only",
    ]
    missing = [phrase for phrase in required_phrases if phrase not in lower]
    if missing:
        raise ValueError(
            f"{channel_configuration} source-card policy evidence missing: {missing}"
        )

    return {
        "repo_id": inventory["repo_id"],
        "revision": inventory["resolved_revision"],
        "channel_configuration": channel_configuration,
        "sample_card_license": "CC-BY-4.0",
        "claimed_nepali_hours": float(duration_match.group(1).replace(",", "")),
        "claimed_all_language_hours": float(total_match.group(1).replace(",", "")),
        "claimed_languages": int(total_match.group(2)),
        "claimed_sample_rate": int(rate_match.group(1).replace(",", "")),
        "repository_audio_files": inventory["audio_file_count"],
        "repository_audio_bytes": inventory["audio_bytes"],
        "repository_scope": "samples_only",
        "full_dataset_access": "enterprise_license_required",
        "full_dataset_rights_status": "permission_required",
        "full_payload_retrieval_status": "not_available_in_repository",
        "transcript_payload_status": "not_present_in_repository_inventory",
        "source_card_quality_claims_status": "vendor_claims_not_independently_audited",
        "inventory": str(inventory_path.resolve()),
        "inventory_sha256": sha256_file(inventory_path),
        "retrieval_manifest": str(retrieval_manifest_path.resolve()),
        "retrieval_manifest_sha256": sha256_file(retrieval_manifest_path),
        "source_card": str(source_card.resolve()),
        "source_card_sha256": sha256_file(source_card),
        "source_card_git_blob_sha1": git_blob_sha1(source_card),
        "credential_value_recorded": False,
        "counted_hours": 0.0,
    }


def audit(
    single_inventory: Path,
    single_retrieval: Path,
    single_card: Path,
    dual_inventory: Path,
    dual_retrieval: Path,
    dual_card: Path,
    output: Path,
) -> dict[str, Any]:
    single = verify_card(single_inventory, single_retrieval, single_card, "single")
    dual = verify_card(dual_inventory, dual_retrieval, dual_card, "dual")
    claims = {single["claimed_nepali_hours"], dual["claimed_nepali_hours"]}
    if claims != {235410.0}:
        raise ValueError("paired InfoBay Nepali duration claims changed")
    if {single["claimed_sample_rate"], dual["claimed_sample_rate"]} != {8000}:
        raise ValueError("paired InfoBay sample-rate claims changed")

    summary = {
        "status": "verified_licensing_lead",
        "audit_version": AUDIT_VERSION,
        "generated_at": now(),
        "source_group": "infobay_nepali_call_center",
        "listings": [single, dual],
        "listing_claim_sum_hours": 470820.0,
        "combined_unique_claimed_hours": None,
        "cross_listing_audio_identity_status": "unresolved",
        "planning_rule": (
            "Do not sum the two identical 235,410-hour claims. Require full "
            "vendor manifests and cross-listing fingerprints to determine whether "
            "single- and dual-channel products represent the same calls."
        ),
        "tts_suitability_status": "unresolved_high_risk",
        "tts_risks": [
            "8_khz_telephony",
            "conversational_and_overlapping_speech",
            "no_transcript_payload_in_repository",
            "no_speaker_inventory_or_depth_evidence",
            "privacy_consent_and_pii_contract_review_required",
            "vendor_quality_metrics_not_independently_audited",
        ],
        "acquisition_status": "enterprise_license_and_manifest_required",
        "full_dataset_rights_status": "permission_required",
        "candidate_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "Sample cards and vendor claims count zero. Count only delivered, "
            "contract-covered, fingerprint-deduplicated rows that pass the clean "
            "TTS acceptance contract."
        ),
    }
    write_json_atomic(output, summary)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--single-inventory", type=Path, required=True)
    parser.add_argument("--single-retrieval", type=Path, required=True)
    parser.add_argument("--single-card", type=Path, required=True)
    parser.add_argument("--dual-inventory", type=Path, required=True)
    parser.add_argument("--dual-retrieval", type=Path, required=True)
    parser.add_argument("--dual-card", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--job", type=Path, required=True)
    args = parser.parse_args()

    started_at = now()
    job = {
        "job_id": args.job.stem,
        "kind": "infobay_nepali_call_center_source_card_audit",
        "status": "running",
        "host": socket.gethostname(),
        "pid": os.getpid(),
        "command": sys.argv,
        "output": str(args.output.resolve()),
        "started_at": started_at,
        "updated_at": started_at,
        "credential_value_recorded": False,
        "counted_hours": 0.0,
    }
    write_json_atomic(args.job, job)
    try:
        summary = audit(
            args.single_inventory,
            args.single_retrieval,
            args.single_card,
            args.dual_inventory,
            args.dual_retrieval,
            args.dual_card,
            args.output,
        )
    except Exception as exc:
        job.update(
            status="failed",
            updated_at=now(),
            finished_at=now(),
            error=f"{type(exc).__name__}: {exc}"[:1000],
        )
        write_json_atomic(args.job, job)
        raise
    job.update(
        status="complete",
        updated_at=now(),
        finished_at=now(),
        output_sha256=sha256_file(args.output),
        candidate_hours=0.0,
        final_accepted_hours=0.0,
    )
    write_json_atomic(args.job, job)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
