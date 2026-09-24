#!/usr/bin/env python3
"""Audit an exact-revision HF source already represented and text-overlapped."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDIT_VERSION = "hf_existing_text_overlap_materialization_audit_v1"
EXPECTED_LICENSE = "mit"
EXPECTED_FEATURES = ["audio", "transcription"]
EXPECTED_SPLITS = {"train.0": 1000, "train.1": 1000, "train.2": 650}
EXPECTED_SAMPLE_RATES = {"32000": 586, "48000": 2064}
EXPECTED_FORMATS = {"MP3": 586, "WAV": 2064}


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
        if float(value.get(key, 0.0)) != 0.0:
            raise ValueError(f"{label} records nonzero {key}")


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def validate_listening_pack(
    pack: dict[str, Any],
    labels: dict[str, Any],
    *,
    label: str,
    expected_rows: int,
    expected_hours: float,
) -> None:
    if pack.get("status") != "ready_for_human_review":
        raise ValueError(f"{label} pack status mismatch")
    for key in ("target_rows", "sample_rows", "copied_audio_files", "unlabeled_rows"):
        if int(pack.get(key) or 0) != expected_rows:
            raise ValueError(f"{label} pack {key} mismatch")
    if int(pack.get("labeled_rows") or 0) != 0 or int(pack.get("missing_audio_files") or 0) != 0:
        raise ValueError(f"{label} pack records labels or missing audio")
    if not close(pack.get("sample_hours"), expected_hours):
        raise ValueError(f"{label} pack duration mismatch")
    require_zero(pack, ("counted_clean_hours",), f"{label} pack")
    if int(labels.get("review_rows") or 0) != expected_rows:
        raise ValueError(f"{label} listening row count mismatch")
    if int(labels.get("labeled_rows") or 0) != 0 or int(labels.get("unlabeled_rows") or 0) != expected_rows:
        raise ValueError(f"{label} listening label state mismatch")
    if labels.get("decision_counts") != {"unlabeled": expected_rows}:
        raise ValueError(f"{label} listening decisions mismatch")
    if not close((labels.get("duration_hours_by_decision") or {}).get("unlabeled"), expected_hours):
        raise ValueError(f"{label} listening duration mismatch")


def audit(
    discovery_path: Path,
    repository_info_path: Path,
    retrieval_summary_path: Path,
    source_card_path: Path,
    historical_candidate_path: Path,
    materialization_path: Path,
    internal_dedupe_path: Path,
    cross_corpus_path: Path,
    quality_path: Path,
    text_overlap_path: Path,
    random_pack_path: Path,
    random_labels_path: Path,
    risk_pack_path: Path,
    risk_labels_path: Path,
    publisher_summary_path: Path,
    source_policy_path: Path,
    source_key: str,
    repo_id: str,
    revision: str,
    expected_rows: int,
    expected_payload_shards: int,
    expected_payload_bytes: int,
    expected_gross_hours: float,
    expected_listening_rows: int,
    expected_random_listening_hours: float,
    expected_risk_listening_hours: float,
    output: Path,
) -> dict[str, Any]:
    if min(expected_rows, expected_payload_shards, expected_payload_bytes, expected_listening_rows) <= 0:
        raise ValueError("expected counts must be positive")
    if min(expected_gross_hours, expected_random_listening_hours, expected_risk_listening_hours) <= 0:
        raise ValueError("expected durations must be positive")

    discovery = load_discovery_row(discovery_path, repo_id)
    if discovery.get("revision") != revision:
        raise ValueError("discovery revision mismatch")
    if discovery.get("declared_license") != EXPECTED_LICENSE:
        raise ValueError("discovery license mismatch")
    if discovery.get("gated") != "False" or discovery.get("private") is not False:
        raise ValueError("discovery does not record a public ungated repository")
    repository_files = int(discovery.get("repository_files") or 0)
    repository_bytes = int(discovery.get("repository_bytes") or 0)

    repository = load_json(repository_info_path)
    if repository.get("id") != repo_id or repository.get("sha") != revision:
        raise ValueError("repository metadata identity mismatch")
    if repository.get("private") is not False or repository.get("gated") is not False:
        raise ValueError("repository metadata does not confirm public ungated access")
    tags = [str(tag) for tag in repository.get("tags") or []]
    card_data = repository.get("cardData") or {}
    if f"license:{EXPECTED_LICENSE}" not in tags or card_data.get("license") != EXPECTED_LICENSE:
        raise ValueError("repository metadata license mismatch")
    dataset_info = card_data.get("dataset_info") or {}
    features = [row.get("name") for row in dataset_info.get("features") or []]
    if features != EXPECTED_FEATURES:
        raise ValueError("repository feature schema mismatch")
    split_rows = {
        str(row.get("name")): int(row.get("num_examples") or 0)
        for row in dataset_info.get("splits") or []
    }
    if split_rows != EXPECTED_SPLITS or sum(split_rows.values()) != expected_rows:
        raise ValueError("repository split row counts mismatch")
    if int(dataset_info.get("download_size") or 0) != expected_payload_bytes:
        raise ValueError("repository card payload byte count mismatch")

    siblings = repository.get("siblings")
    if not isinstance(siblings, list) or not all(isinstance(row, dict) for row in siblings):
        raise ValueError("repository sibling metadata is malformed")
    if len(siblings) != repository_files:
        raise ValueError("repository file count does not match discovery")
    if sum(int(row.get("size") or 0) for row in siblings) != repository_bytes:
        raise ValueError("repository byte count does not match discovery")
    by_path = {str(row.get("rfilename") or ""): row for row in siblings}
    expected_payload_paths = {
        f"data/train.{index}-00000-of-00001.parquet" for index in range(expected_payload_shards)
    }
    if expected_payload_shards != 3:
        raise ValueError("existing source must have three payload shards")
    if set(by_path) != {".gitattributes", "README.md", *expected_payload_paths}:
        raise ValueError("repository paths do not match the exact source contract")
    payload_rows = [by_path[path] for path in sorted(expected_payload_paths)]
    if sum(int(row.get("size") or 0) for row in payload_rows) != expected_payload_bytes:
        raise ValueError("repository payload byte count mismatch")
    payload_lfs_sha256 = []
    for row in payload_rows:
        lfs = row.get("lfs") or {}
        digest = str(lfs.get("sha256") or "")
        if int(lfs.get("size") or 0) != int(row.get("size") or 0):
            raise ValueError("repository payload LFS size mismatch")
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("repository payload LFS SHA-256 is missing")
        payload_lfs_sha256.append(digest)
    if len(set(payload_lfs_sha256)) != expected_payload_shards:
        raise ValueError("repository payload LFS hashes are not unique")

    retrieval = load_json(retrieval_summary_path)
    if retrieval.get("status") != "verified_revision_bound_retrieval":
        raise ValueError("source-card retrieval is not verified")
    if retrieval.get("repo_id") != repo_id or retrieval.get("revision") != revision:
        raise ValueError("source-card retrieval identity mismatch")
    if retrieval.get("source_path") != "README.md":
        raise ValueError("retrieved file is not README.md")
    if retrieval.get("credential_mode") != "public_unauthenticated":
        raise ValueError("source-card retrieval was not public unauthenticated")
    if retrieval.get("credential_value_recorded") is not False:
        raise ValueError("source-card retrieval records a credential value")
    card_sha256 = sha256_file(source_card_path)
    card_blob_sha1 = git_blob_sha1(source_card_path)
    readme_metadata = by_path["README.md"]
    if int(retrieval.get("bytes") or 0) != source_card_path.stat().st_size:
        raise ValueError("source-card retrieval byte count mismatch")
    if retrieval.get("sha256") != card_sha256:
        raise ValueError("source-card SHA-256 mismatch")
    if int(readme_metadata.get("size") or 0) != source_card_path.stat().st_size:
        raise ValueError("source-card repository byte count mismatch")
    if readme_metadata.get("blobId") != card_blob_sha1:
        raise ValueError("source-card Git blob mismatch")
    response_headers = retrieval.get("response_headers") or {}
    if response_headers.get("x_repo_commit") != revision:
        raise ValueError("source-card response does not confirm the requested revision")
    if str(response_headers.get("etag") or "").strip('"') != card_blob_sha1:
        raise ValueError("source-card response ETag does not match its Git blob")
    card_text = source_card_path.read_text(encoding="utf-8")
    card_parts = re.split(r"^---\s*$", card_text, flags=re.MULTILINE)
    if len(card_parts) != 3 or card_parts[2].strip():
        raise ValueError("source card is not YAML-only")

    candidate = load_json(historical_candidate_path)
    if candidate.get("repo_id") != repo_id:
        raise ValueError("historical candidate identity mismatch")
    if candidate.get("status") != "full_materialized_nonadditive_policy_review_required":
        raise ValueError("historical candidate status mismatch")
    if candidate.get("license_policy_status") != "policy_review_required_license_tag":
        raise ValueError("historical candidate license status mismatch")
    if candidate.get("source_provenance_status") != "upstream_source_incomplete":
        raise ValueError("historical candidate provenance status mismatch")
    if int(candidate.get("effective_candidate_rows") or 0) != 0:
        raise ValueError("historical candidate unexpectedly records fresh rows")
    if not close(candidate.get("duration_hours"), expected_gross_hours):
        raise ValueError("historical candidate duration mismatch")
    if not close(candidate.get("effective_unique_audio_hours"), expected_gross_hours):
        raise ValueError("historical candidate unique duration mismatch")
    if not close(candidate.get("effective_candidate_hours"), 0.0):
        raise ValueError("historical candidate unexpectedly records fresh hours")
    if candidate.get("effective_candidate_basis") != "full_unique_audio_minus_exact_local_catalog_text_overlap":
        raise ValueError("historical candidate basis mismatch")
    require_zero(candidate, ("counted_clean_hours",), "historical candidate")

    materialization = load_json(materialization_path)
    internal = load_json(internal_dedupe_path)
    cross = load_json(cross_corpus_path)
    quality = load_json(quality_path)
    text_overlap = load_json(text_overlap_path)
    random_pack = load_json(random_pack_path)
    random_labels = load_json(random_labels_path)
    risk_pack = load_json(risk_pack_path)
    risk_labels = load_json(risk_labels_path)
    embedded = {
        "k2_full_materialization": materialization,
        "k2_full_internal_dedupe": internal,
        "k2_cross_corpus_pcm_dedupe": cross,
        "k2_audio_quality": quality,
        "k2_text_overlap": text_overlap,
        "listening_pack": random_pack,
        "listening_labels": random_labels,
        "qc_risk_pack": risk_pack,
        "qc_risk_labels": risk_labels,
    }
    for key, value in embedded.items():
        if candidate.get(key) != value:
            raise ValueError(f"historical candidate embedded {key} evidence mismatch")

    if materialization.get("status") != "ok_full_materialized":
        raise ValueError("materialization status mismatch")
    if materialization.get("repo_id") != repo_id or materialization.get("hf_sha") != revision:
        raise ValueError("materialization identity mismatch")
    if int(materialization.get("rows_written") or 0) != expected_rows:
        raise ValueError("materialization row count mismatch")
    if int(materialization.get("parquet_files") or 0) != expected_payload_shards:
        raise ValueError("materialization shard count mismatch")
    if int(materialization.get("parquet_bytes") or 0) != expected_payload_bytes:
        raise ValueError("materialization payload byte count mismatch")
    materialized_files = {
        str(row.get("filename") or ""): int(row.get("size") or 0)
        for row in materialization.get("file_rows") or []
    }
    repository_files_by_size = {path: int(by_path[path].get("size") or 0) for path in expected_payload_paths}
    if materialized_files != repository_files_by_size:
        raise ValueError("materialization shard inventory does not match exact revision")
    if not close(materialization.get("duration_hours"), expected_gross_hours):
        raise ValueError("materialization duration mismatch")
    if materialization.get("samplerates") != EXPECTED_SAMPLE_RATES:
        raise ValueError("materialization sample-rate profile mismatch")
    if materialization.get("formats") != EXPECTED_FORMATS or materialization.get("channels") != {"1": expected_rows}:
        raise ValueError("materialization media profile mismatch")
    if int(materialization.get("unique_audio_sha256") or 0) != expected_rows:
        raise ValueError("materialization unique-audio count mismatch")
    if int(materialization.get("exact_audio_duplicate_surplus_rows") or 0) != 0:
        raise ValueError("materialization unexpectedly records duplicate audio")
    if int(materialization.get("missing_audio_rows") or 0) != 0 or int(materialization.get("decode_error_rows") or 0) != 0 or materialization.get("errors") != []:
        raise ValueError("materialization records missing or invalid audio")
    require_zero(materialization, ("counted_clean_hours",), "materialization")

    if internal.get("status") != "ok_full_internal_dedupe_measured" or internal.get("source_label") != repo_id:
        raise ValueError("internal dedupe identity or status mismatch")
    if int(internal.get("rows") or 0) != expected_rows or int(internal.get("unique_audio_sha256") or 0) != expected_rows:
        raise ValueError("internal dedupe row count mismatch")
    if not close(internal.get("duration_hours"), expected_gross_hours) or not close(internal.get("unique_audio_duration_hours"), expected_gross_hours):
        raise ValueError("internal dedupe duration mismatch")
    if int(internal.get("exact_audio_duplicate_surplus_rows") or 0) != 0:
        raise ValueError("internal dedupe unexpectedly records duplicate audio")
    require_zero(internal, ("counted_clean_hours",), "internal dedupe")

    if cross.get("status") != "ok_no_cross_corpus_pcm_overlap" or cross.get("source_label") != repo_id:
        raise ValueError("historical cross-corpus identity or status mismatch")
    cross_source = cross.get("source_summary") or {}
    if int(cross_source.get("rows") or 0) != expected_rows or int(cross_source.get("unique_pcm_sha256") or 0) != expected_rows:
        raise ValueError("historical cross-corpus source count mismatch")
    if int(cross.get("reference_rows") or 0) != 272400:
        raise ValueError("historical cross-corpus reference scope mismatch")
    if any(int(cross.get(key) or 0) != 0 for key in ("overlap_rows", "overlap_source_rows", "overlap_unique_hashes")):
        raise ValueError("historical cross-corpus audit records PCM overlap")
    if not close(cross.get("overlap_source_duration_hours"), 0.0):
        raise ValueError("historical cross-corpus audit records overlap duration")
    require_zero(cross, ("counted_clean_hours",), "historical cross-corpus audit")

    if quality.get("status") != "risk_rows_found" or len(quality.get("rows") or []) != 1:
        raise ValueError("quality audit status or lane count mismatch")
    quality_row = quality["rows"][0]
    if quality_row.get("lane") != repo_id or int(quality_row.get("audited_rows") or 0) != expected_rows:
        raise ValueError("quality audit source or row count mismatch")
    if int(quality_row.get("risk_rows") or 0) != expected_rows:
        raise ValueError("quality audit risk row count mismatch")
    if not close(quality_row.get("risk_hours"), expected_gross_hours):
        raise ValueError("quality audit risk duration mismatch")
    if int(quality_row.get("sample_rate_bad_rows") or 0) != expected_rows:
        raise ValueError("quality audit sample-rate risk count mismatch")
    if int(quality_row.get("missing_audio_files") or 0) != 0 or int(quality_row.get("decode_error_rows") or 0) != 0:
        raise ValueError("quality audit records missing or invalid audio")
    require_zero(quality, ("counted_clean_hours",), "quality audit")

    if text_overlap.get("status") != "exact_text_overlap_found" or text_overlap.get("source_label") != repo_id:
        raise ValueError("text-overlap identity or status mismatch")
    if int(text_overlap.get("rows") or 0) != expected_rows or not close(text_overlap.get("duration_hours"), expected_gross_hours):
        raise ValueError("text-overlap source aggregate mismatch")
    if int(text_overlap.get("local_catalog_exact_text_overlap_rows") or 0) != expected_rows:
        raise ValueError("text-overlap row count mismatch")
    if not close(text_overlap.get("local_catalog_exact_text_overlap_hours"), expected_gross_hours):
        raise ValueError("text-overlap duration mismatch")
    if int(text_overlap.get("locally_fresh_after_text_overlap_rows") or 0) != 0 or not close(text_overlap.get("locally_fresh_after_text_overlap_hours"), 0.0):
        raise ValueError("text-overlap audit unexpectedly records fresh material")
    if int(text_overlap.get("reference_text_hashes") or 0) != 271271:
        raise ValueError("text-overlap reference scope mismatch")
    require_zero(text_overlap, ("counted_clean_hours",), "text-overlap audit")

    validate_listening_pack(
        random_pack,
        random_labels,
        label="random",
        expected_rows=expected_listening_rows,
        expected_hours=expected_random_listening_hours,
    )
    if random_pack.get("repo_id") != repo_id or random_pack.get("source_label") != repo_id:
        raise ValueError("random listening pack identity mismatch")
    validate_listening_pack(
        risk_pack,
        risk_labels,
        label="risk",
        expected_rows=expected_listening_rows,
        expected_hours=expected_risk_listening_hours,
    )
    if int(risk_pack.get("risk_population_rows") or 0) != expected_rows:
        raise ValueError("risk listening population mismatch")

    policy = load_json(source_policy_path)
    if policy.get("version") != "queryable_source_policy_v7":
        raise ValueError("source policy version mismatch")
    policy_row = (policy.get("sources") or {}).get(source_key)
    if not isinstance(policy_row, dict):
        raise ValueError("source policy row is missing")
    source_url = f"https://huggingface.co/datasets/{repo_id}"
    if policy_row.get("source_url") != source_url or policy_row.get("rights_evidence_url") != source_url:
        raise ValueError("source policy URL mismatch")
    if policy_row.get("rights_status") != "unknown_do_not_train" or policy_row.get("license") is not None:
        raise ValueError("source policy rights state mismatch")

    publisher = load_json(publisher_summary_path)
    if publisher.get("status") != "complete" or publisher.get("publisher_version") != "queryable_corpus_publisher_v3":
        raise ValueError("publisher summary status mismatch")
    source_rows = [row for row in publisher.get("by_source") or [] if row.get("source") == source_key]
    if len(source_rows) != 1:
        raise ValueError("publisher source aggregate is missing or duplicated")
    source_aggregate = source_rows[0]
    if int(source_aggregate.get("rows") or 0) != expected_rows:
        raise ValueError("publisher source row count mismatch")
    if not close(source_aggregate.get("hours"), expected_gross_hours):
        raise ValueError("publisher source duration mismatch")
    if int(publisher.get("contract_complete_rows") or 0) != 0:
        raise ValueError("publisher unexpectedly records contract-complete rows")
    require_zero(publisher, ("final_accepted_hours",), "publisher")
    publisher_segments_sha256 = str(publisher.get("out_segments_sha256") or "")
    if not re.fullmatch(r"[0-9a-f]{64}", publisher_segments_sha256):
        raise ValueError("publisher output hash is missing")

    result = {
        "status": "verified_exact_revision_aggregate_already_represented_text_nonadditive_rights_blocked",
        "audit_version": AUDIT_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "repo_id": repo_id,
        "revision": revision,
        "source_key": source_key,
        "repository_files": repository_files,
        "repository_bytes": repository_bytes,
        "repository_parquet_files": expected_payload_shards,
        "repository_parquet_bytes": expected_payload_bytes,
        "repository_parquet_lfs_sha256": payload_lfs_sha256,
        "repository_access_status": "public_ungated_metadata_verified",
        "repository_license_status": "mit_declared_original_recording_rights_unproven",
        "source_card_sha256": card_sha256,
        "source_card_git_blob_sha1": card_blob_sha1,
        "source_card_declared_rows": expected_rows,
        "source_card_body_status": "yaml_only_no_provenance_prose",
        "measured_audio_rows": expected_rows,
        "measured_gross_audio_hours": expected_gross_hours,
        "measured_unique_audio_rows": expected_rows,
        "measured_unique_audio_hours": expected_gross_hours,
        "exact_audio_duplicate_surplus_rows": 0,
        "historical_cross_corpus_pcm_scope_rows": 272400,
        "historical_cross_corpus_pcm_status": "no_overlap_in_historical_reference_scope",
        "local_catalog_exact_text_overlap_rows": expected_rows,
        "local_catalog_exact_text_overlap_hours": expected_gross_hours,
        "locally_fresh_after_text_overlap_rows": 0,
        "locally_fresh_after_text_overlap_hours": 0.0,
        "quality_risk_rows": expected_rows,
        "quality_risk_hours": expected_gross_hours,
        "quality_status": "all_rows_outside_16khz_convention_additional_risks_present",
        "random_listening_rows": expected_listening_rows,
        "random_listening_status": "all_sampled_rows_unlabeled",
        "risk_listening_rows": expected_listening_rows,
        "risk_listening_status": "all_sampled_rows_unlabeled",
        "frozen_package_identity_status": "source_url_and_aggregate_match_exact_revision_materialization",
        "frozen_package_source_rows": expected_rows,
        "frozen_package_source_hours": expected_gross_hours,
        "frozen_package_segments_sha256": publisher_segments_sha256,
        "original_recording_source_status": "absent",
        "original_recording_rights_status": "absent",
        "speaker_provenance_status": "absent",
        "prior_disjoint_additive_hours": 0.0,
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "The exact-revision aggregate is already present in the frozen package and every row "
            "has exact normalized-text overlap with the prior local catalog, so it adds no new "
            "hours. The repository MIT tag does not prove original recording rights; every row "
            "also triggers the current sample-rate quality rule, both listening packs are "
            "unlabeled, and speaker provenance and final packaging are absent."
        ),
        "discovery": str(discovery_path.resolve()),
        "discovery_sha256": sha256_file(discovery_path),
        "repository_info": str(repository_info_path.resolve()),
        "repository_info_sha256": sha256_file(repository_info_path),
        "retrieval_summary": str(retrieval_summary_path.resolve()),
        "retrieval_summary_sha256": sha256_file(retrieval_summary_path),
        "source_card": str(source_card_path.resolve()),
        "historical_candidate_audit": str(historical_candidate_path.resolve()),
        "historical_candidate_audit_sha256": sha256_file(historical_candidate_path),
        "materialization_audit": str(materialization_path.resolve()),
        "materialization_audit_sha256": sha256_file(materialization_path),
        "internal_dedupe_audit": str(internal_dedupe_path.resolve()),
        "internal_dedupe_audit_sha256": sha256_file(internal_dedupe_path),
        "cross_corpus_audit": str(cross_corpus_path.resolve()),
        "cross_corpus_audit_sha256": sha256_file(cross_corpus_path),
        "quality_audit": str(quality_path.resolve()),
        "quality_audit_sha256": sha256_file(quality_path),
        "text_overlap_audit": str(text_overlap_path.resolve()),
        "text_overlap_audit_sha256": sha256_file(text_overlap_path),
        "random_listening_pack": str(random_pack_path.resolve()),
        "random_listening_pack_sha256": sha256_file(random_pack_path),
        "random_listening_labels": str(random_labels_path.resolve()),
        "random_listening_labels_sha256": sha256_file(random_labels_path),
        "risk_listening_pack": str(risk_pack_path.resolve()),
        "risk_listening_pack_sha256": sha256_file(risk_pack_path),
        "risk_listening_labels": str(risk_labels_path.resolve()),
        "risk_listening_labels_sha256": sha256_file(risk_labels_path),
        "publisher_summary": str(publisher_summary_path.resolve()),
        "publisher_summary_sha256": sha256_file(publisher_summary_path),
        "source_policy": str(source_policy_path.resolve()),
        "source_policy_sha256": sha256_file(source_policy_path),
    }
    write_json_atomic(output, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--discovery", type=Path, required=True)
    parser.add_argument("--repository-info", type=Path, required=True)
    parser.add_argument("--retrieval-summary", type=Path, required=True)
    parser.add_argument("--source-card", type=Path, required=True)
    parser.add_argument("--historical-candidate-audit", type=Path, required=True)
    parser.add_argument("--materialization-audit", type=Path, required=True)
    parser.add_argument("--internal-dedupe-audit", type=Path, required=True)
    parser.add_argument("--cross-corpus-audit", type=Path, required=True)
    parser.add_argument("--quality-audit", type=Path, required=True)
    parser.add_argument("--text-overlap-audit", type=Path, required=True)
    parser.add_argument("--random-listening-pack", type=Path, required=True)
    parser.add_argument("--random-listening-labels", type=Path, required=True)
    parser.add_argument("--risk-listening-pack", type=Path, required=True)
    parser.add_argument("--risk-listening-labels", type=Path, required=True)
    parser.add_argument("--publisher-summary", type=Path, required=True)
    parser.add_argument("--source-policy", type=Path, required=True)
    parser.add_argument("--source-key", required=True)
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--expected-rows", type=int, required=True)
    parser.add_argument("--expected-payload-shards", type=int, required=True)
    parser.add_argument("--expected-payload-bytes", type=int, required=True)
    parser.add_argument("--expected-gross-hours", type=float, required=True)
    parser.add_argument("--expected-listening-rows", type=int, required=True)
    parser.add_argument("--expected-random-listening-hours", type=float, required=True)
    parser.add_argument("--expected-risk-listening-hours", type=float, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(
        args.discovery,
        args.repository_info,
        args.retrieval_summary,
        args.source_card,
        args.historical_candidate_audit,
        args.materialization_audit,
        args.internal_dedupe_audit,
        args.cross_corpus_audit,
        args.quality_audit,
        args.text_overlap_audit,
        args.random_listening_pack,
        args.random_listening_labels,
        args.risk_listening_pack,
        args.risk_listening_labels,
        args.publisher_summary,
        args.source_policy,
        args.source_key,
        args.repo_id,
        args.revision,
        args.expected_rows,
        args.expected_payload_shards,
        args.expected_payload_bytes,
        args.expected_gross_hours,
        args.expected_listening_rows,
        args.expected_random_listening_hours,
        args.expected_risk_listening_hours,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
