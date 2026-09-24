#!/usr/bin/env python3
"""Audit the pinned InfoBay call-center repositories as a sample-only vendor pair."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDIT_VERSION = "hf_infobay_pair_audit_v1"
STATUS = "verified_exact_revision_paired_sample_only_vendor_lead_permission_required"
DURATION_RE = re.compile(r"Duration:\s*([0-9,]+(?:\.[0-9]+)?)\s*hours", re.IGNORECASE)
TOTAL_RE = re.compile(
    r"containing\s+([0-9,]+(?:\.[0-9]+)?)\s+hours.*?across\s+([0-9]+)\s+languages",
    re.IGNORECASE | re.DOTALL,
)
RATE_RE = re.compile(r"Sampling Rate:\s*([0-9,]+)\s*Hz", re.IGNORECASE)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def git_blob_sha1(path: Path) -> str:
    digest = hashlib.sha1()
    digest.update(f"blob {path.stat().st_size}\0".encode("ascii"))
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


def load_discovery(path: Path, repo_ids: set[str]) -> dict[str, dict[str, Any]]:
    matches: dict[str, dict[str, Any]] = {}
    by_key = {repo_id.casefold(): repo_id for repo_id in repo_ids}
    for row in load_jsonl(path):
        repo_id = str(row.get("repo_id") or "")
        canonical = by_key.get(repo_id.casefold())
        if canonical is None:
            continue
        if canonical in matches:
            raise ValueError(f"duplicate discovery row for {canonical}")
        matches[canonical] = row
    if set(matches) != repo_ids:
        raise ValueError("InfoBay discovery rows are incomplete")
    return matches


def close(actual: Any, expected: float) -> bool:
    return math.isclose(float(actual or 0.0), expected, rel_tol=0.0, abs_tol=1e-6)


def require_zero(value: dict[str, Any], keys: tuple[str, ...], label: str) -> None:
    for key in keys:
        if key in value and not close(value.get(key), 0.0):
            raise ValueError(f"{label} records nonzero {key}")


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def expected_paths(channel: str) -> set[str]:
    if channel == "single":
        audio = {f"Nepali/Sample - {index:02d}.wav" for index in range(1, 4)}
    elif channel == "dual":
        audio = {
            f"Sample - {index:02d}/SPEAKER_{speaker:02d}.wav"
            for index in range(1, 4)
            for speaker in range(2)
        }
    else:
        raise ValueError(f"unsupported channel configuration: {channel}")
    return audio | {".gitattributes", "README.md"}


def validate_listing(
    *,
    channel: str,
    discovery: dict[str, Any],
    inventory_path: Path,
    retrieval_summary_path: Path,
    retrieval_manifest_path: Path,
    source_card_path: Path,
    repo_id: str,
    revision: str,
    expected_license: str,
    expected_repository_files: int,
    expected_repository_bytes: int,
    expected_audio_files: int,
    expected_audio_bytes: int,
    expected_nepali_hours: float,
    expected_all_language_hours: float,
    expected_languages: int,
    expected_sample_rate: int,
) -> dict[str, Any]:
    if discovery.get("revision") != revision:
        raise ValueError(f"{channel} discovery revision mismatch")
    if int(discovery.get("repository_files") or 0) != expected_repository_files:
        raise ValueError(f"{channel} discovery repository file count mismatch")
    if int(discovery.get("repository_bytes") or 0) != expected_repository_bytes:
        raise ValueError(f"{channel} discovery repository byte count mismatch")
    if str(discovery.get("declared_license") or "").casefold() != expected_license.casefold():
        raise ValueError(f"{channel} discovery license mismatch")
    if discovery.get("private") is not False or discovery.get("gated") != "auto":
        raise ValueError(f"{channel} discovery access state mismatch")
    require_zero(discovery, ("counted_hours",), f"{channel} discovery")

    inventory = load_json(inventory_path)
    if inventory.get("status") != "verified":
        raise ValueError(f"{channel} inventory status mismatch")
    if inventory.get("repo_id") != repo_id:
        raise ValueError(f"{channel} inventory repository mismatch")
    if inventory.get("requested_revision") != revision or inventory.get("resolved_revision") != revision:
        raise ValueError(f"{channel} inventory revision mismatch")
    if inventory.get("private") is not False or inventory.get("gated") != "auto":
        raise ValueError(f"{channel} inventory access state mismatch")
    if inventory.get("credential_mode") != "cached_token" or inventory.get(
        "credential_value_recorded"
    ) is not False:
        raise ValueError(f"{channel} inventory credential contract mismatch")
    if inventory.get("payload_retrieval_status") != "not_retrieved":
        raise ValueError(f"{channel} inventory unexpectedly reports payload retrieval")
    if inventory.get("license_tags") != [expected_license]:
        raise ValueError(f"{channel} inventory license mismatch")
    if int(inventory.get("repository_files") or 0) != expected_repository_files:
        raise ValueError(f"{channel} inventory repository file count mismatch")
    if int(inventory.get("repository_bytes") or 0) != expected_repository_bytes:
        raise ValueError(f"{channel} inventory repository byte count mismatch")
    if int(inventory.get("audio_file_count") or 0) != expected_audio_files:
        raise ValueError(f"{channel} inventory audio file count mismatch")
    if int(inventory.get("audio_bytes") or 0) != expected_audio_bytes:
        raise ValueError(f"{channel} inventory audio byte count mismatch")
    require_zero(inventory, ("counted_hours",), f"{channel} inventory")

    files = inventory.get("files")
    audio_files = inventory.get("audio_files")
    if not isinstance(files, list) or not isinstance(audio_files, list):
        raise ValueError(f"{channel} inventory file metadata is malformed")
    by_path = {str(row.get("path") or ""): row for row in files}
    if len(by_path) != len(files) or set(by_path) != expected_paths(channel):
        raise ValueError(f"{channel} inventory paths mismatch")
    if sum(int(row.get("size") or 0) for row in files) != expected_repository_bytes:
        raise ValueError(f"{channel} inventory file bytes do not reconcile")
    audio_by_path = {str(row.get("path") or ""): row for row in audio_files}
    expected_audio_paths = expected_paths(channel) - {".gitattributes", "README.md"}
    if len(audio_by_path) != len(audio_files) or set(audio_by_path) != expected_audio_paths:
        raise ValueError(f"{channel} inventory audio paths mismatch")
    if sum(int(row.get("size") or 0) for row in audio_files) != expected_audio_bytes:
        raise ValueError(f"{channel} inventory audio bytes do not reconcile")
    lfs_hashes = []
    for path in sorted(expected_audio_paths):
        file_row = by_path[path]
        audio_row = audio_by_path[path]
        for field in ("size", "blob_id", "lfs_sha256"):
            if file_row.get(field) != audio_row.get(field):
                raise ValueError(f"{channel} inventory audio/file metadata mismatch")
        if not re.fullmatch(r"[0-9a-f]{40}", str(file_row.get("blob_id") or "")):
            raise ValueError(f"{channel} inventory audio Git blob is malformed")
        lfs_sha256 = str(file_row.get("lfs_sha256") or "")
        if not re.fullmatch(r"[0-9a-f]{64}", lfs_sha256):
            raise ValueError(f"{channel} inventory audio LFS hash is malformed")
        lfs_hashes.append(lfs_sha256)
    if len(set(lfs_hashes)) != expected_audio_files:
        raise ValueError(f"{channel} inventory audio LFS hashes are not unique")

    support_files = inventory.get("support_files")
    if not isinstance(support_files, list) or len(support_files) != 1:
        raise ValueError(f"{channel} inventory support file mismatch")
    support = support_files[0]
    if support.get("path") != "README.md" or support != {
        "path": "README.md",
        "size": by_path["README.md"].get("size"),
        "blob_id": by_path["README.md"].get("blob_id"),
        "lfs_sha256": None,
    }:
        raise ValueError(f"{channel} inventory README metadata mismatch")

    manifest_rows = load_jsonl(retrieval_manifest_path)
    if len(manifest_rows) != 1:
        raise ValueError(f"{channel} retrieval manifest row count mismatch")
    manifest = manifest_rows[0]
    if manifest.get("status") != "verified" or manifest.get("source_path") != "README.md":
        raise ValueError(f"{channel} README retrieval row mismatch")
    if manifest.get("repo_id") != repo_id or manifest.get("revision") != revision:
        raise ValueError(f"{channel} README retrieval identity mismatch")
    if manifest.get("credential_mode") != "cached_token" or manifest.get(
        "credential_value_recorded"
    ) is not False:
        raise ValueError(f"{channel} README retrieval credential contract mismatch")
    require_zero(manifest, ("counted_hours",), f"{channel} README retrieval row")

    summary = load_json(retrieval_summary_path)
    if summary.get("status") != "verified" or summary.get("collection") != "support_files":
        raise ValueError(f"{channel} retrieval summary status mismatch")
    if summary.get("repo_id") != repo_id or summary.get("revision") != revision:
        raise ValueError(f"{channel} retrieval summary identity mismatch")
    if summary.get("credential_mode") != "cached_token" or summary.get(
        "credential_value_recorded"
    ) is not False:
        raise ValueError(f"{channel} retrieval summary credential contract mismatch")
    if summary.get("selected_source_paths") != ["README.md"] or int(summary.get("files") or 0) != 1:
        raise ValueError(f"{channel} retrieval summary selection mismatch")
    if summary.get("inventory_sha256") != sha256_file(inventory_path):
        raise ValueError(f"{channel} retrieval summary inventory hash mismatch")
    if summary.get("manifest_sha256") != sha256_file(retrieval_manifest_path):
        raise ValueError(f"{channel} retrieval summary manifest hash mismatch")
    require_zero(summary, ("counted_hours",), f"{channel} retrieval summary")

    card_sha256 = sha256_file(source_card_path)
    card_blob_sha1 = git_blob_sha1(source_card_path)
    if source_card_path.stat().st_size != int(support.get("size") or -1):
        raise ValueError(f"{channel} source-card byte count mismatch")
    if card_blob_sha1 != support.get("blob_id"):
        raise ValueError(f"{channel} source-card Git blob mismatch")
    if manifest.get("sha256") != card_sha256:
        raise ValueError(f"{channel} source-card SHA-256 mismatch")
    if manifest.get("git_blob_sha1") != card_blob_sha1 or manifest.get(
        "expected_git_blob_sha1"
    ) != card_blob_sha1:
        raise ValueError(f"{channel} retrieval manifest Git blob mismatch")
    if int(manifest.get("bytes") or 0) != source_card_path.stat().st_size:
        raise ValueError(f"{channel} retrieval manifest byte count mismatch")

    card_text = source_card_path.read_text(encoding="utf-8")
    lower = card_text.casefold()
    if "license: cc-by-4.0" not in lower:
        raise ValueError(f"{channel} sample-card license declaration mismatch")
    if f"{channel}-channel" not in lower:
        raise ValueError(f"{channel} source-card channel claim mismatch")
    required_phrases = (
        "it contains only sample data",
        "enterprise licensing options",
        "procured through formal agreements",
        "research and educational purposes only",
    )
    if any(phrase not in lower for phrase in required_phrases):
        raise ValueError(f"{channel} source-card access or rights language drifted")
    duration_match = DURATION_RE.search(card_text)
    total_match = TOTAL_RE.search(card_text)
    rate_match = RATE_RE.search(card_text)
    if duration_match is None or total_match is None or rate_match is None:
        raise ValueError(f"{channel} source-card claims are incomplete")
    claimed_nepali_hours = float(duration_match.group(1).replace(",", ""))
    claimed_all_language_hours = float(total_match.group(1).replace(",", ""))
    claimed_languages = int(total_match.group(2))
    claimed_sample_rate = int(rate_match.group(1).replace(",", ""))
    if not close(claimed_nepali_hours, expected_nepali_hours):
        raise ValueError(f"{channel} source-card Nepali duration claim mismatch")
    if not close(claimed_all_language_hours, expected_all_language_hours):
        raise ValueError(f"{channel} source-card all-language duration claim mismatch")
    if claimed_languages != expected_languages or claimed_sample_rate != expected_sample_rate:
        raise ValueError(f"{channel} source-card language count or sample rate mismatch")

    return {
        "repo_id": repo_id,
        "revision": revision,
        "channel_configuration": channel,
        "repository_files": expected_repository_files,
        "repository_bytes": expected_repository_bytes,
        "repository_audio_files": expected_audio_files,
        "repository_audio_bytes": expected_audio_bytes,
        "repository_audio_lfs_sha256": lfs_hashes,
        "claimed_nepali_hours": claimed_nepali_hours,
        "claimed_all_language_hours": claimed_all_language_hours,
        "claimed_languages": claimed_languages,
        "claimed_sample_rate": claimed_sample_rate,
        "inventory": str(inventory_path.resolve()),
        "inventory_sha256": sha256_file(inventory_path),
        "retrieval_summary": str(retrieval_summary_path.resolve()),
        "retrieval_summary_sha256": sha256_file(retrieval_summary_path),
        "retrieval_manifest": str(retrieval_manifest_path.resolve()),
        "retrieval_manifest_sha256": sha256_file(retrieval_manifest_path),
        "source_card": str(source_card_path.resolve()),
        "source_card_sha256": card_sha256,
        "source_card_git_blob_sha1": card_blob_sha1,
    }


def audit(
    *,
    discovery_path: Path,
    triage_path: Path,
    source_policy_path: Path,
    acquisition_queue_path: Path,
    paired_card_audit_path: Path,
    single_inventory_path: Path,
    single_retrieval_summary_path: Path,
    single_retrieval_manifest_path: Path,
    single_source_card_path: Path,
    dual_inventory_path: Path,
    dual_retrieval_summary_path: Path,
    dual_retrieval_manifest_path: Path,
    dual_source_card_path: Path,
    single_repo_id: str,
    single_revision: str,
    dual_repo_id: str,
    dual_revision: str,
    expected_license: str,
    expected_single_repository_files: int,
    expected_single_repository_bytes: int,
    expected_single_audio_files: int,
    expected_single_audio_bytes: int,
    expected_dual_repository_files: int,
    expected_dual_repository_bytes: int,
    expected_dual_audio_files: int,
    expected_dual_audio_bytes: int,
    expected_nepali_hours: float,
    expected_single_all_language_hours: float,
    expected_dual_all_language_hours: float,
    expected_languages: int,
    expected_sample_rate: int,
) -> dict[str, Any]:
    for revision in (single_revision, dual_revision):
        if not re.fullmatch(r"[0-9a-f]{40}", revision):
            raise ValueError("InfoBay revisions must be lowercase 40-character Git hashes")
    repo_ids = {single_repo_id, dual_repo_id}
    if len(repo_ids) != 2:
        raise ValueError("InfoBay pair repository IDs must be distinct")
    discovery = load_discovery(discovery_path, repo_ids)

    single = validate_listing(
        channel="single",
        discovery=discovery[single_repo_id],
        inventory_path=single_inventory_path,
        retrieval_summary_path=single_retrieval_summary_path,
        retrieval_manifest_path=single_retrieval_manifest_path,
        source_card_path=single_source_card_path,
        repo_id=single_repo_id,
        revision=single_revision,
        expected_license=expected_license,
        expected_repository_files=expected_single_repository_files,
        expected_repository_bytes=expected_single_repository_bytes,
        expected_audio_files=expected_single_audio_files,
        expected_audio_bytes=expected_single_audio_bytes,
        expected_nepali_hours=expected_nepali_hours,
        expected_all_language_hours=expected_single_all_language_hours,
        expected_languages=expected_languages,
        expected_sample_rate=expected_sample_rate,
    )
    dual = validate_listing(
        channel="dual",
        discovery=discovery[dual_repo_id],
        inventory_path=dual_inventory_path,
        retrieval_summary_path=dual_retrieval_summary_path,
        retrieval_manifest_path=dual_retrieval_manifest_path,
        source_card_path=dual_source_card_path,
        repo_id=dual_repo_id,
        revision=dual_revision,
        expected_license=expected_license,
        expected_repository_files=expected_dual_repository_files,
        expected_repository_bytes=expected_dual_repository_bytes,
        expected_audio_files=expected_dual_audio_files,
        expected_audio_bytes=expected_dual_audio_bytes,
        expected_nepali_hours=expected_nepali_hours,
        expected_all_language_hours=expected_dual_all_language_hours,
        expected_languages=expected_languages,
        expected_sample_rate=expected_sample_rate,
    )

    paired = load_json(paired_card_audit_path)
    if paired.get("status") != "verified_licensing_lead" or paired.get(
        "source_group"
    ) != "infobay_nepali_call_center":
        raise ValueError("paired card audit status or source group mismatch")
    if not close(paired.get("listing_claim_sum_hours"), expected_nepali_hours * 2):
        raise ValueError("paired card audit listing claim sum mismatch")
    if paired.get("combined_unique_claimed_hours") is not None:
        raise ValueError("paired card audit improperly assigns unique claimed hours")
    if paired.get("cross_listing_audio_identity_status") != "unresolved":
        raise ValueError("paired card audit cross-listing identity status mismatch")
    if paired.get("full_dataset_rights_status") != "permission_required" or paired.get(
        "acquisition_status"
    ) != "enterprise_license_and_manifest_required":
        raise ValueError("paired card audit rights or acquisition status mismatch")
    if paired.get("tts_suitability_status") != "unresolved_high_risk":
        raise ValueError("paired card audit TTS suitability status mismatch")
    require_zero(
        paired,
        ("candidate_hours", "candidate_audio_hours", "counted_hours", "final_accepted_hours"),
        "paired card audit",
    )
    paired_listings = paired.get("listings")
    if not isinstance(paired_listings, list) or len(paired_listings) != 2:
        raise ValueError("paired card audit listing count mismatch")
    paired_by_repo = {row.get("repo_id"): row for row in paired_listings}
    if set(paired_by_repo) != repo_ids:
        raise ValueError("paired card audit repositories mismatch")
    for listing in (single, dual):
        recorded = paired_by_repo[listing["repo_id"]]
        expected_fields = {
            "revision": listing["revision"],
            "channel_configuration": listing["channel_configuration"],
            "repository_audio_files": listing["repository_audio_files"],
            "repository_audio_bytes": listing["repository_audio_bytes"],
            "claimed_nepali_hours": listing["claimed_nepali_hours"],
            "claimed_all_language_hours": listing["claimed_all_language_hours"],
            "claimed_languages": listing["claimed_languages"],
            "claimed_sample_rate": listing["claimed_sample_rate"],
            "inventory_sha256": listing["inventory_sha256"],
            "retrieval_manifest_sha256": listing["retrieval_manifest_sha256"],
            "source_card_sha256": listing["source_card_sha256"],
            "source_card_git_blob_sha1": listing["source_card_git_blob_sha1"],
        }
        if any(recorded.get(key) != value for key, value in expected_fields.items()):
            raise ValueError("paired card audit listing evidence mismatch")
        if recorded.get("repository_scope") != "samples_only" or recorded.get(
            "full_payload_retrieval_status"
        ) != "not_available_in_repository":
            raise ValueError("paired card audit repository/full-product scope mismatch")
        if recorded.get("transcript_payload_status") != "not_present_in_repository_inventory":
            raise ValueError("paired card audit transcript payload status mismatch")
        if recorded.get("full_dataset_rights_status") != "permission_required":
            raise ValueError("paired card audit listing rights status mismatch")
        require_zero(recorded, ("counted_hours",), "paired card audit listing")

    triage = load_json(triage_path)
    decisions = triage.get("decisions") or []
    triage_by_repo = {row.get("repo_id"): row for row in decisions if row.get("repo_id") in repo_ids}
    if set(triage_by_repo) != repo_ids:
        raise ValueError("InfoBay triage decisions are incomplete")
    for repo_id, revision in ((single_repo_id, single_revision), (dual_repo_id, dual_revision)):
        decision = triage_by_repo[repo_id]
        if decision.get("revision") != revision or decision.get("decision") != "hold_gated_card_unavailable":
            raise ValueError("InfoBay triage decision or revision mismatch")
        if str(decision.get("declared_license") or "").casefold() != expected_license.casefold():
            raise ValueError("InfoBay triage license mismatch")
    require_zero(triage, ("counted_hours",), "InfoBay triage")

    policy = load_json(source_policy_path)
    policy_sources = policy.get("sources")
    policy_row = policy_sources.get("infobay_call_center_full") if isinstance(policy_sources, dict) else None
    if not isinstance(policy_row, dict):
        raise ValueError("source policy has no InfoBay full-product entry")
    expected_dual_tree = f"https://huggingface.co/datasets/{dual_repo_id}/tree/{dual_revision}"
    expected_dual_card = f"https://huggingface.co/datasets/{dual_repo_id}/blob/{dual_revision}/README.md"
    if policy_row.get("source_url") != expected_dual_tree or policy_row.get(
        "rights_evidence_url"
    ) != expected_dual_card:
        raise ValueError("source policy InfoBay revision URL mismatch")
    if policy_row.get("rights_status") != "permission_required" or policy_row.get("license") is not None:
        raise ValueError("source policy InfoBay rights or license status mismatch")
    if "samples only" not in str(policy_row.get("policy_note") or "").casefold():
        raise ValueError("source policy InfoBay sample-only note mismatch")

    acquisition = load_json(acquisition_queue_path)
    leads = acquisition.get("leads")
    if not isinstance(leads, list):
        raise ValueError("acquisition queue has no leads")
    matches = [row for row in leads if row.get("lead_id") == "infobay_nepali_call_center_full"]
    if len(matches) != 1:
        raise ValueError("acquisition queue InfoBay lead missing or duplicated")
    lead = matches[0]
    if lead.get("evidence_revisions") != {
        "single_channel": single_revision,
        "dual_channel": dual_revision,
    }:
        raise ValueError("acquisition queue InfoBay revisions mismatch")
    if lead.get("repository_scope") != "samples_only" or lead.get(
        "full_dataset_rights_status"
    ) != "permission_required":
        raise ValueError("acquisition queue InfoBay scope or rights status mismatch")
    if lead.get("acquisition_status") != "enterprise_license_and_manifest_required":
        raise ValueError("acquisition queue InfoBay acquisition status mismatch")
    if lead.get("combined_unique_claimed_hours") is not None or lead.get(
        "cross_listing_audio_identity_status"
    ) != "unresolved":
        raise ValueError("acquisition queue improperly resolves the paired claim")
    if not close(lead.get("claimed_hours"), expected_nepali_hours) or not close(
        lead.get("claimed_nepali_hours_per_listing"), expected_nepali_hours
    ):
        raise ValueError("acquisition queue InfoBay claimed hours mismatch")
    if lead.get("sample_card_license") != "CC-BY-4.0" or int(
        lead.get("source_card_sample_rate") or 0
    ) != expected_sample_rate:
        raise ValueError("acquisition queue InfoBay sample-card metadata mismatch")
    if not isinstance(lead.get("vendor_diligence_requirements"), list) or len(
        lead["vendor_diligence_requirements"]
    ) < 8:
        raise ValueError("acquisition queue InfoBay diligence requirements are incomplete")
    require_zero(lead, ("candidate_hours", "counted_hours", "final_accepted_hours"), "InfoBay lead")
    require_zero(acquisition, ("counted_hours",), "acquisition queue")

    members = []
    for listing in (single, dual):
        members.append(
            {
                "repo_id": listing["repo_id"],
                "revision": listing["revision"],
                "repository_files": listing["repository_files"],
                "repository_bytes": listing["repository_bytes"],
                "repository_audio_files": listing["repository_audio_files"],
                "repository_audio_bytes": listing["repository_audio_bytes"],
                "inventory_sha256": listing["inventory_sha256"],
                "source_card_sha256": listing["source_card_sha256"],
                "counted_hours": 0.0,
                "final_accepted_hours": 0.0,
            }
        )

    return {
        "audit_version": AUDIT_VERSION,
        "status": STATUS,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_group": "infobay_nepali_call_center",
        "members": members,
        "repository_files": expected_single_repository_files + expected_dual_repository_files,
        "repository_bytes": expected_single_repository_bytes + expected_dual_repository_bytes,
        "repository_sample_audio_files": expected_single_audio_files + expected_dual_audio_files,
        "repository_sample_audio_bytes": expected_single_audio_bytes + expected_dual_audio_bytes,
        "repository_scope": "nine_sample_wavs_only_full_products_not_in_repositories",
        "repository_access_status": "gated_auto_authorized_metadata_and_readme_retrieval_verified",
        "credential_status": "cached_token_used_value_not_recorded_or_transferred",
        "sample_card_license": "CC-BY-4.0",
        "full_dataset_license_status": "enterprise_terms_not_supplied",
        "full_dataset_rights_status": "permission_required",
        "full_dataset_payload_status": "not_available_in_repositories_not_requested",
        "transcript_payload_status": "not_present_in_repository_inventories",
        "claimed_nepali_hours_per_listing": expected_nepali_hours,
        "listing_claim_sum_hours": expected_nepali_hours * 2,
        "combined_unique_claimed_hours": None,
        "cross_listing_audio_identity_status": "unresolved_do_not_sum_claims",
        "claimed_sample_rate": expected_sample_rate,
        "tts_suitability_status": "unresolved_high_risk_8khz_call_center_audio",
        "historical_triage_status": "unauthenticated_401_superseded_by_authorized_metadata_only_retrieval",
        "acquisition_status": "enterprise_license_and_manifest_required",
        "candidate_audio_hours": 0.0,
        "prior_disjoint_additive_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "discovery": str(discovery_path.resolve()),
        "discovery_sha256": sha256_file(discovery_path),
        "triage": str(triage_path.resolve()),
        "triage_sha256": sha256_file(triage_path),
        "source_policy": str(source_policy_path.resolve()),
        "source_policy_sha256": sha256_file(source_policy_path),
        "acquisition_queue": str(acquisition_queue_path.resolve()),
        "acquisition_queue_sha256": sha256_file(acquisition_queue_path),
        "paired_card_audit": str(paired_card_audit_path.resolve()),
        "paired_card_audit_sha256": sha256_file(paired_card_audit_path),
        "listings": [single, dual],
        "counting_rule": (
            "The exact revisions contain only three single-channel and six dual-channel "
            "sample WAVs. Their CC BY 4.0 repository cards do not license or deliver the "
            "claimed enterprise products. The two identical 235,410-hour Nepali claims "
            "cannot be summed because cross-listing identity is unresolved. Assign zero "
            "candidate, additive, counted, and final-accepted hours until a reviewed license, "
            "no-audio manifest, consent/privacy chain, transcripts, speaker mapping, "
            "fingerprint deduplication, quality, listening, and final packaging all pass."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--discovery", type=Path, required=True)
    parser.add_argument("--triage", type=Path, required=True)
    parser.add_argument("--source-policy", type=Path, required=True)
    parser.add_argument("--acquisition-queue", type=Path, required=True)
    parser.add_argument("--paired-card-audit", type=Path, required=True)
    parser.add_argument("--single-inventory", type=Path, required=True)
    parser.add_argument("--single-retrieval-summary", type=Path, required=True)
    parser.add_argument("--single-retrieval-manifest", type=Path, required=True)
    parser.add_argument("--single-source-card", type=Path, required=True)
    parser.add_argument("--dual-inventory", type=Path, required=True)
    parser.add_argument("--dual-retrieval-summary", type=Path, required=True)
    parser.add_argument("--dual-retrieval-manifest", type=Path, required=True)
    parser.add_argument("--dual-source-card", type=Path, required=True)
    parser.add_argument("--single-repo-id", required=True)
    parser.add_argument("--single-revision", required=True)
    parser.add_argument("--dual-repo-id", required=True)
    parser.add_argument("--dual-revision", required=True)
    parser.add_argument("--expected-license", required=True)
    parser.add_argument("--expected-single-repository-files", type=int, required=True)
    parser.add_argument("--expected-single-repository-bytes", type=int, required=True)
    parser.add_argument("--expected-single-audio-files", type=int, required=True)
    parser.add_argument("--expected-single-audio-bytes", type=int, required=True)
    parser.add_argument("--expected-dual-repository-files", type=int, required=True)
    parser.add_argument("--expected-dual-repository-bytes", type=int, required=True)
    parser.add_argument("--expected-dual-audio-files", type=int, required=True)
    parser.add_argument("--expected-dual-audio-bytes", type=int, required=True)
    parser.add_argument("--expected-nepali-hours", type=float, required=True)
    parser.add_argument("--expected-single-all-language-hours", type=float, required=True)
    parser.add_argument("--expected-dual-all-language-hours", type=float, required=True)
    parser.add_argument("--expected-languages", type=int, required=True)
    parser.add_argument("--expected-sample-rate", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(
        discovery_path=args.discovery,
        triage_path=args.triage,
        source_policy_path=args.source_policy,
        acquisition_queue_path=args.acquisition_queue,
        paired_card_audit_path=args.paired_card_audit,
        single_inventory_path=args.single_inventory,
        single_retrieval_summary_path=args.single_retrieval_summary,
        single_retrieval_manifest_path=args.single_retrieval_manifest,
        single_source_card_path=args.single_source_card,
        dual_inventory_path=args.dual_inventory,
        dual_retrieval_summary_path=args.dual_retrieval_summary,
        dual_retrieval_manifest_path=args.dual_retrieval_manifest,
        dual_source_card_path=args.dual_source_card,
        single_repo_id=args.single_repo_id,
        single_revision=args.single_revision,
        dual_repo_id=args.dual_repo_id,
        dual_revision=args.dual_revision,
        expected_license=args.expected_license,
        expected_single_repository_files=args.expected_single_repository_files,
        expected_single_repository_bytes=args.expected_single_repository_bytes,
        expected_single_audio_files=args.expected_single_audio_files,
        expected_single_audio_bytes=args.expected_single_audio_bytes,
        expected_dual_repository_files=args.expected_dual_repository_files,
        expected_dual_repository_bytes=args.expected_dual_repository_bytes,
        expected_dual_audio_files=args.expected_dual_audio_files,
        expected_dual_audio_bytes=args.expected_dual_audio_bytes,
        expected_nepali_hours=args.expected_nepali_hours,
        expected_single_all_language_hours=args.expected_single_all_language_hours,
        expected_dual_all_language_hours=args.expected_dual_all_language_hours,
        expected_languages=args.expected_languages,
        expected_sample_rate=args.expected_sample_rate,
    )
    write_json_atomic(args.output, result)
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
