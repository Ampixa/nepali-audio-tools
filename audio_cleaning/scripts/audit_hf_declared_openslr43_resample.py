#!/usr/bin/env python3
"""Audit a pinned HF repository declared to be an OpenSLR43 resample."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDIT_VERSION = "hf_declared_openslr43_resample_audit_v1"
CANONICAL_SOURCE_URL = "https://www.openslr.org/43/"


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


def expected_payload_paths() -> set[str]:
    return {
        f"data/{split}-{index:05d}-of-00004.parquet"
        for split in ("test", "train")
        for index in range(4)
    }


def audit(
    *,
    discovery_path: Path,
    repository_info_path: Path,
    retrieval_summary_path: Path,
    source_card_path: Path,
    triage_path: Path,
    source_policy_path: Path,
    canonical_summary_path: Path,
    canonical_k2_summary_path: Path,
    canonical_text_overlap_path: Path,
    frozen_package_audit_path: Path,
    repo_id: str,
    revision: str,
    expected_license: str,
    expected_repository_files: int,
    expected_repository_bytes: int,
    expected_payload_files: int,
    expected_payload_bytes: int,
    expected_canonical_rows: int,
    expected_canonical_hours: float,
    expected_frozen_rows: int,
    expected_frozen_hours: float,
) -> dict[str, Any]:
    if len(revision) != 40 or not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("revision must be a lowercase 40-character Git hash")
    if min(
        expected_repository_files,
        expected_repository_bytes,
        expected_payload_files,
        expected_payload_bytes,
        expected_canonical_rows,
        expected_frozen_rows,
    ) <= 0:
        raise ValueError("expected counts and byte totals must be positive")
    if expected_payload_files != 8:
        raise ValueError("OpenSLR43 resample inventory must have eight Parquet payloads")

    discovery = load_discovery_row(discovery_path, repo_id)
    if discovery.get("revision") != revision:
        raise ValueError("discovery revision mismatch")
    if int(discovery.get("repository_files") or 0) != expected_repository_files:
        raise ValueError("discovery repository file count mismatch")
    if int(discovery.get("repository_bytes") or 0) != expected_repository_bytes:
        raise ValueError("discovery repository byte count mismatch")
    if str(discovery.get("declared_license") or "").casefold() != expected_license.casefold():
        raise ValueError("discovery license mismatch")
    if discovery.get("private") is not False or str(discovery.get("gated")).casefold() != "false":
        raise ValueError("discovery does not describe a public ungated repository")
    require_zero(discovery, ("counted_hours",), "discovery")

    repository = load_json(repository_info_path)
    if repository.get("id") != repo_id or repository.get("sha") != revision:
        raise ValueError("repository metadata identity or revision mismatch")
    if repository.get("private") is not False or repository.get("gated") is not False:
        raise ValueError("repository metadata does not describe public ungated access")
    tags = set(repository.get("tags") or [])
    required_tags = {
        "task_categories:text-to-speech",
        "language:ne",
        f"license:{expected_license}",
        "format:parquet",
        "modality:audio",
        "modality:text",
    }
    if not required_tags.issubset(tags):
        raise ValueError("repository metadata tags mismatch")
    card_data = repository.get("cardData")
    if not isinstance(card_data, dict):
        raise ValueError("repository metadata has no cardData")
    if card_data.get("language") != ["ne"]:
        raise ValueError("repository cardData language mismatch")
    if card_data.get("task_categories") != ["text-to-speech"]:
        raise ValueError("repository cardData task mismatch")
    if str(card_data.get("license") or "").casefold() != expected_license.casefold():
        raise ValueError("repository cardData license mismatch")
    if card_data.get("pretty_name") != "Nepali Female Speech Dataset (OpenSLR43 - Resampled for XTTS)":
        raise ValueError("repository cardData pretty name mismatch")

    siblings = repository.get("siblings")
    if not isinstance(siblings, list) or len(siblings) != expected_repository_files:
        raise ValueError("repository sibling count mismatch")
    by_path = {str(row.get("rfilename") or ""): row for row in siblings}
    if len(by_path) != len(siblings):
        raise ValueError("repository siblings contain duplicate paths")
    payload_paths = expected_payload_paths()
    if set(by_path) != payload_paths | {".gitattributes", "README.md"}:
        raise ValueError("repository sibling paths mismatch")
    repository_bytes = sum(int(row.get("size") or 0) for row in siblings)
    if repository_bytes != expected_repository_bytes:
        raise ValueError("repository sibling bytes mismatch")
    payload_rows = [by_path[path] for path in sorted(payload_paths)]
    if len(payload_rows) != expected_payload_files:
        raise ValueError("repository payload file count mismatch")
    if sum(int(row.get("size") or 0) for row in payload_rows) != expected_payload_bytes:
        raise ValueError("repository payload byte count mismatch")
    payload_lfs = []
    for row in payload_rows:
        lfs = row.get("lfs")
        if not isinstance(lfs, dict) or int(lfs.get("size") or 0) != int(row.get("size") or -1):
            raise ValueError("repository payload LFS size mismatch")
        digest = str(lfs.get("sha256") or "")
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("repository payload LFS hash is malformed")
        payload_lfs.append({"path": row["rfilename"], "bytes": row["size"], "sha256": digest})
    if len({row["sha256"] for row in payload_lfs}) != expected_payload_files:
        raise ValueError("repository payload LFS hashes are not unique")

    retrieval = load_json(retrieval_summary_path)
    if retrieval.get("status") != "verified_revision_bound_retrieval":
        raise ValueError("README retrieval status mismatch")
    if retrieval.get("repo_id") != repo_id or retrieval.get("revision") != revision:
        raise ValueError("README retrieval identity or revision mismatch")
    if retrieval.get("credential_mode") != "public_unauthenticated" or retrieval.get(
        "credential_value_recorded"
    ) is not False:
        raise ValueError("README retrieval credential contract mismatch")
    if retrieval.get("source_path") != "README.md":
        raise ValueError("README retrieval source path mismatch")
    readme_info = by_path["README.md"]
    card_sha256 = sha256_file(source_card_path)
    card_blob_sha1 = git_blob_sha1(source_card_path)
    if int(retrieval.get("bytes") or 0) != source_card_path.stat().st_size:
        raise ValueError("README retrieval byte count mismatch")
    if int(readme_info.get("size") or 0) != source_card_path.stat().st_size:
        raise ValueError("README metadata byte count mismatch")
    if retrieval.get("sha256") != card_sha256:
        raise ValueError("README retrieval SHA-256 mismatch")
    if readme_info.get("blobId") != card_blob_sha1:
        raise ValueError("README Git blob mismatch")
    headers = retrieval.get("response_headers") or {}
    if headers.get("x_repo_commit") != revision:
        raise ValueError("README response commit mismatch")
    if str(headers.get("content_length") or "") != str(source_card_path.stat().st_size):
        raise ValueError("README response content length mismatch")
    if str(headers.get("etag") or "").strip('"') != card_blob_sha1:
        raise ValueError("README response ETag mismatch")
    require_zero(retrieval, ("counted_hours",), "README retrieval")

    card_text = source_card_path.read_text(encoding="utf-8")
    card_lower = card_text.casefold()
    required_card_fragments = (
        "openslr resource 43",
        CANONICAL_SOURCE_URL,
        "collected by **google**",
        "resampled to 22050 hz",
        "original audio was recorded at 48000 hz",
        "mono channel",
        "pcm 16-bit wav format",
        "speaker_id",
        "extracted from original filename",
        "cc by-sa 4.0",
        "research and academic purposes",
    )
    missing = [fragment for fragment in required_card_fragments if fragment not in card_lower]
    if missing:
        raise ValueError(f"source card lineage or format declarations drifted: {missing}")

    triage = load_json(triage_path)
    decisions = triage.get("decisions") or []
    matches = [row for row in decisions if row.get("repo_id") == repo_id]
    if len(matches) != 1:
        raise ValueError("triage decision missing or duplicated")
    decision = matches[0]
    if decision.get("revision") != revision:
        raise ValueError("triage revision mismatch")
    if str(decision.get("declared_license") or "").casefold() != expected_license.casefold():
        raise ValueError("triage license mismatch")
    if decision.get("decision") != "derivative_no_additive_hours":
        raise ValueError("triage decision mismatch")
    if decision.get("canonical_source") != CANONICAL_SOURCE_URL:
        raise ValueError("triage canonical source mismatch")
    require_zero(triage, ("counted_hours",), "triage")

    policy = load_json(source_policy_path)
    sources = policy.get("sources")
    if not isinstance(sources, dict) or not isinstance(sources.get("openslr43"), dict):
        raise ValueError("source policy has no openslr43 entry")
    openslr43_policy = sources["openslr43"]
    if openslr43_policy.get("source_url") != CANONICAL_SOURCE_URL or openslr43_policy.get(
        "rights_evidence_url"
    ) != CANONICAL_SOURCE_URL:
        raise ValueError("source policy OpenSLR43 URL mismatch")
    if str(openslr43_policy.get("license") or "").casefold() != expected_license.casefold():
        raise ValueError("source policy OpenSLR43 license mismatch")
    if openslr43_policy.get("rights_status") != "redistributable":
        raise ValueError("source policy OpenSLR43 rights status mismatch")

    canonical_summary = load_json(canonical_summary_path)
    if canonical_summary.get("source_url") != CANONICAL_SOURCE_URL:
        raise ValueError("canonical summary source URL mismatch")
    canonical_rows = canonical_summary.get("rows")
    if not isinstance(canonical_rows, list) or len(canonical_rows) != 1:
        raise ValueError("canonical summary must contain exactly one source row")
    canonical = canonical_rows[0]
    if canonical.get("source_url") != CANONICAL_SOURCE_URL:
        raise ValueError("canonical source row URL mismatch")
    if int(canonical.get("manifest_rows") or 0) != expected_canonical_rows or int(
        canonical.get("wav_files") or 0
    ) != expected_canonical_rows:
        raise ValueError("canonical OpenSLR43 row count mismatch")
    if not close(canonical.get("duration_hours"), expected_canonical_hours):
        raise ValueError("canonical OpenSLR43 duration mismatch")
    if canonical.get("sample_rate_counts") != {"48000": expected_canonical_rows}:
        raise ValueError("canonical OpenSLR43 sample rate mismatch")
    if canonical.get("channel_counts") != {"1": expected_canonical_rows}:
        raise ValueError("canonical OpenSLR43 channel count mismatch")
    if canonical.get("sample_width_counts") != {"2": expected_canonical_rows}:
        raise ValueError("canonical OpenSLR43 sample width mismatch")
    if "CC BY-SA 4.0" not in str(canonical.get("license") or ""):
        raise ValueError("canonical OpenSLR43 license mismatch")
    if not close(canonical_summary.get("candidate_tts_base_hours"), expected_canonical_hours):
        raise ValueError("canonical OpenSLR43 candidate duration mismatch")
    require_zero(canonical, ("counted_clean_hours",), "canonical source row")
    require_zero(canonical_summary, ("counted_clean_hours",), "canonical summary")

    canonical_k2 = load_json(canonical_k2_summary_path)
    if int(canonical_k2.get("wav_members") or 0) != expected_canonical_rows or int(
        canonical_k2.get("extracted_wav_files") or 0
    ) != expected_canonical_rows or int(canonical_k2.get("readable_wav_files") or 0) != expected_canonical_rows:
        raise ValueError("canonical k2 WAV count mismatch")
    if int(canonical_k2.get("manifest_rows") or 0) != expected_canonical_rows:
        raise ValueError("canonical k2 manifest row count mismatch")
    if not close(canonical_k2.get("duration_hours"), expected_canonical_hours):
        raise ValueError("canonical k2 duration mismatch")
    if canonical_k2.get("sample_rate_counts") != {"48000": expected_canonical_rows}:
        raise ValueError("canonical k2 sample rate mismatch")
    if canonical_k2.get("channel_counts") != {"1": expected_canonical_rows}:
        raise ValueError("canonical k2 channel count mismatch")
    if canonical_k2.get("sample_width_counts") != {"2": expected_canonical_rows}:
        raise ValueError("canonical k2 sample width mismatch")

    overlap = load_json(canonical_text_overlap_path)
    if overlap.get("status") != "complete":
        raise ValueError("canonical text overlap status mismatch")
    if int(overlap.get("source_rows") or 0) != expected_canonical_rows:
        raise ValueError("canonical text overlap source row count mismatch")
    if int(overlap.get("source_overlap_rows") or 0) != expected_canonical_rows:
        raise ValueError("canonical text overlap is incomplete")
    if overlap.get("source_nonoverlap_rows") is None or int(
        overlap["source_nonoverlap_rows"]
    ) != 0:
        raise ValueError("canonical text overlap records nonoverlap rows")
    if int(overlap.get("reference_rows") or 0) != expected_frozen_rows:
        raise ValueError("canonical text overlap reference row count mismatch")
    require_zero(
        overlap,
        ("source_hours", "source_nonoverlap_hours", "counted_hours"),
        "canonical text overlap",
    )

    frozen = load_json(frozen_package_audit_path)
    if frozen.get("status") != "verified_exact_revision_aggregate_already_represented_mixed_source_rights_blocked":
        raise ValueError("frozen package audit status mismatch")
    if frozen.get("canonical_openslr43_mapping_status") != "all_2064_rows_exact_text_matched_pcm_identity_not_claimed":
        raise ValueError("frozen package OpenSLR43 mapping status mismatch")
    overlap_sha256 = sha256_file(canonical_text_overlap_path)
    if frozen.get("openslr43_text_audit_sha256") != overlap_sha256:
        raise ValueError("frozen package does not bind the supplied OpenSLR43 text overlap")
    if int(frozen.get("frozen_package_source_rows") or 0) != expected_frozen_rows:
        raise ValueError("frozen package source row count mismatch")
    if not close(frozen.get("frozen_package_source_hours"), expected_frozen_hours):
        raise ValueError("frozen package source duration mismatch")
    if frozen.get("source_policy_sha256") != sha256_file(source_policy_path):
        raise ValueError("frozen package does not bind the supplied source policy")
    require_zero(
        frozen,
        ("candidate_audio_hours", "prior_disjoint_additive_hours", "counted_hours", "final_accepted_hours"),
        "frozen package audit",
    )

    return {
        "audit_version": AUDIT_VERSION,
        "status": "verified_exact_revision_declared_openslr43_resample_nonadditive_payload_unverified",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "repo_id": repo_id,
        "revision": revision,
        "repository_access_status": "public_ungated_metadata_verified",
        "repository_files": expected_repository_files,
        "repository_bytes": expected_repository_bytes,
        "repository_payload_files": expected_payload_files,
        "repository_payload_bytes": expected_payload_bytes,
        "repository_payload_lfs": payload_lfs,
        "repository_license_status": "cc_by_sa_4_0_declared_and_canonical_policy_redistributable",
        "source_card_sha256": card_sha256,
        "source_card_git_blob_sha1": card_blob_sha1,
        "source_card_declared_lineage": "complete_repository_declared_as_openslr43_derivative",
        "source_card_declared_resample": "48000_hz_to_22050_hz",
        "source_card_declared_audio_format": "mono_pcm16_wav",
        "source_card_declared_speaker_mapping": "speaker_id_extracted_from_original_filename",
        "source_card_intended_use": "research_and_academic_experimentation",
        "canonical_source_url": CANONICAL_SOURCE_URL,
        "canonical_measured_rows": expected_canonical_rows,
        "canonical_measured_hours": expected_canonical_hours,
        "canonical_measured_audio_format": "48000_hz_mono_pcm16_wav",
        "canonical_frozen_text_overlap_rows": expected_canonical_rows,
        "canonical_frozen_text_nonoverlap_rows": 0,
        "canonical_frozen_mapping_status": "all_canonical_rows_exact_text_matched_pcm_identity_not_claimed",
        "derivative_payload_status": "not_retrieved_row_pcm_identity_unverified",
        "derivative_resampling_status": "source_card_declaration_only_not_payload_verified",
        "derivative_row_count_status": "not_claimed_or_verified",
        "payload_download_decision": "skip_declared_resample_of_fully_text_represented_canonical_source",
        "candidate_audio_hours": 0.0,
        "prior_disjoint_additive_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "triage_decision": decision["decision"],
        "discovery": str(discovery_path.resolve()),
        "discovery_sha256": sha256_file(discovery_path),
        "repository_info": str(repository_info_path.resolve()),
        "repository_info_sha256": sha256_file(repository_info_path),
        "retrieval_summary": str(retrieval_summary_path.resolve()),
        "retrieval_summary_sha256": sha256_file(retrieval_summary_path),
        "source_card": str(source_card_path.resolve()),
        "triage": str(triage_path.resolve()),
        "triage_sha256": sha256_file(triage_path),
        "source_policy": str(source_policy_path.resolve()),
        "source_policy_sha256": sha256_file(source_policy_path),
        "canonical_summary": str(canonical_summary_path.resolve()),
        "canonical_summary_sha256": sha256_file(canonical_summary_path),
        "canonical_k2_summary": str(canonical_k2_summary_path.resolve()),
        "canonical_k2_summary_sha256": sha256_file(canonical_k2_summary_path),
        "canonical_text_overlap": str(canonical_text_overlap_path.resolve()),
        "canonical_text_overlap_sha256": overlap_sha256,
        "frozen_package_audit": str(frozen_package_audit_path.resolve()),
        "frozen_package_audit_sha256": sha256_file(frozen_package_audit_path),
        "counting_rule": (
            "The exact-revision source card declares this entire repository as a 22.05 kHz "
            "resample of OpenSLR43, and every row of the authoritative 48 kHz source has "
            "exact transcript representation in the frozen package. Count the canonical "
            "source once and assign this derivative zero additive hours. The payload was not "
            "retrieved, so this audit does not claim derivative row count, byte or PCM identity, "
            "resampling correctness, quality, speaker mapping, or final acceptance."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--discovery", type=Path, required=True)
    parser.add_argument("--repository-info", type=Path, required=True)
    parser.add_argument("--retrieval-summary", type=Path, required=True)
    parser.add_argument("--source-card", type=Path, required=True)
    parser.add_argument("--triage", type=Path, required=True)
    parser.add_argument("--source-policy", type=Path, required=True)
    parser.add_argument("--canonical-summary", type=Path, required=True)
    parser.add_argument("--canonical-k2-summary", type=Path, required=True)
    parser.add_argument("--canonical-text-overlap", type=Path, required=True)
    parser.add_argument("--frozen-package-audit", type=Path, required=True)
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--expected-license", required=True)
    parser.add_argument("--expected-repository-files", type=int, required=True)
    parser.add_argument("--expected-repository-bytes", type=int, required=True)
    parser.add_argument("--expected-payload-files", type=int, required=True)
    parser.add_argument("--expected-payload-bytes", type=int, required=True)
    parser.add_argument("--expected-canonical-rows", type=int, required=True)
    parser.add_argument("--expected-canonical-hours", type=float, required=True)
    parser.add_argument("--expected-frozen-rows", type=int, required=True)
    parser.add_argument("--expected-frozen-hours", type=float, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(
        discovery_path=args.discovery,
        repository_info_path=args.repository_info,
        retrieval_summary_path=args.retrieval_summary,
        source_card_path=args.source_card,
        triage_path=args.triage,
        source_policy_path=args.source_policy,
        canonical_summary_path=args.canonical_summary,
        canonical_k2_summary_path=args.canonical_k2_summary,
        canonical_text_overlap_path=args.canonical_text_overlap,
        frozen_package_audit_path=args.frozen_package_audit,
        repo_id=args.repo_id,
        revision=args.revision,
        expected_license=args.expected_license,
        expected_repository_files=args.expected_repository_files,
        expected_repository_bytes=args.expected_repository_bytes,
        expected_payload_files=args.expected_payload_files,
        expected_payload_bytes=args.expected_payload_bytes,
        expected_canonical_rows=args.expected_canonical_rows,
        expected_canonical_hours=args.expected_canonical_hours,
        expected_frozen_rows=args.expected_frozen_rows,
        expected_frozen_hours=args.expected_frozen_hours,
    )
    write_json_atomic(args.output, result)
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
