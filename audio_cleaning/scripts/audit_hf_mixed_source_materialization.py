#!/usr/bin/env python3
"""Audit an exact-revision mixed-source HF corpus already present in v6."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDIT_VERSION = "hf_mixed_source_materialization_audit_v1"
EXPECTED_LICENSE = "mit"
EXPECTED_FEATURES = ["audio", "transcription"]
EXPECTED_SPLITS = {"train": 7481, "test": 726}
EXPECTED_SAMPLE_RATES = {
    "16000": 4363,
    "22050": 675,
    "32000": 772,
    "44100": 333,
    "48000": 2064,
}
EXPECTED_CARD_SOURCE_HOURS = {
    "Common Voice 20": 1.71,
    "Google Fleurs": 14.38,
    "OpenSLR 143": 1.24,
    "OpenSLR 43": 2.80,
    "Nepali Parliament Audio": 2.74,
}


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


def require_summary(
    value: dict[str, Any],
    *,
    label: str,
    rows: int,
    overlap_rows: int,
    overlap_hours: float | None = None,
) -> None:
    if value.get("status") != "complete":
        raise ValueError(f"{label} status mismatch")
    if int(value.get("source_rows") or 0) != rows:
        raise ValueError(f"{label} source row count mismatch")
    if int(value.get("source_overlap_rows") or 0) != overlap_rows:
        raise ValueError(f"{label} overlap row count mismatch")
    if int(value.get("source_nonoverlap_rows") or 0) != 0:
        raise ValueError(f"{label} unexpectedly records nonoverlap rows")
    if overlap_hours is not None:
        if not close(value.get("source_overlap_hours"), overlap_hours):
            raise ValueError(f"{label} overlap duration mismatch")
        if not close(value.get("source_nonoverlap_hours"), 0.0):
            raise ValueError(f"{label} unexpectedly records nonoverlap hours")
    require_zero(value, ("counted_hours",), label)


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
    shunyalabs_overlap_path: Path,
    fleurs_metadata_path: Path,
    fleurs_source_key_path: Path,
    openslr43_text_path: Path,
    openslr143_text_path: Path,
    common_voice_subset_path: Path,
    publisher_summary_path: Path,
    source_policy_path: Path,
    source_key: str,
    repo_id: str,
    revision: str,
    expected_rows: int,
    expected_payload_shards: int,
    expected_payload_bytes: int,
    expected_gross_hours: float,
    expected_shunyalabs_overlap_rows: int,
    expected_shunyalabs_overlap_hours: float,
    expected_shunyalabs_fresh_rows: int,
    expected_shunyalabs_fresh_hours: float,
    expected_quality_risk_rows: int,
    expected_quality_risk_hours: float,
    output: Path,
) -> dict[str, Any]:
    if min(
        expected_rows,
        expected_payload_shards,
        expected_payload_bytes,
        expected_shunyalabs_overlap_rows,
        expected_shunyalabs_fresh_rows,
        expected_quality_risk_rows,
    ) <= 0:
        raise ValueError("expected counts must be positive")
    if min(
        expected_gross_hours,
        expected_shunyalabs_overlap_hours,
        expected_shunyalabs_fresh_hours,
        expected_quality_risk_hours,
    ) <= 0:
        raise ValueError("expected durations must be positive")
    if expected_shunyalabs_overlap_rows + expected_shunyalabs_fresh_rows != expected_rows:
        raise ValueError("Shunyalabs overlap and fresh row counts do not partition the source")
    if not close(expected_shunyalabs_overlap_hours + expected_shunyalabs_fresh_hours, expected_gross_hours):
        raise ValueError("Shunyalabs overlap and fresh durations do not partition the source")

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
    features = [row.get("name") for row in (card_data.get("dataset_info") or {}).get("features") or []]
    if features != EXPECTED_FEATURES:
        raise ValueError("repository feature schema mismatch")
    split_rows = {
        str(row.get("name")): int(row.get("num_examples") or 0)
        for row in (card_data.get("dataset_info") or {}).get("splits") or []
    }
    if split_rows != EXPECTED_SPLITS or sum(split_rows.values()) != expected_rows:
        raise ValueError("repository split row counts mismatch")
    if int((card_data.get("dataset_info") or {}).get("download_size") or 0) != expected_payload_bytes:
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
        *(f"data/test-{index:05d}-of-00002.parquet" for index in range(2)),
        *(f"data/train-{index:05d}-of-00012.parquet" for index in range(12)),
    }
    if expected_payload_shards != 14:
        raise ValueError("mixed-source repository must have fourteen payload shards")
    if set(by_path) != {".gitattributes", "README.md", *expected_payload_paths}:
        raise ValueError("repository paths do not match the exact mixed-source contract")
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
    headers = retrieval.get("response_headers") or {}
    if headers.get("x_repo_commit") != revision:
        raise ValueError("source-card response does not confirm the requested revision")
    if str(headers.get("etag") or "").strip('"') != card_blob_sha1:
        raise ValueError("source-card response ETag does not match its Git blob")

    card_text = source_card_path.read_text(encoding="utf-8")
    if "various open-source platforms and other publicly available sources" not in card_text:
        raise ValueError("source card no longer records the mixed-source provenance claim")
    if "approximately 22.87 hours" not in card_text:
        raise ValueError("source card gross-duration claim mismatch")
    for source_name, hours in EXPECTED_CARD_SOURCE_HOURS.items():
        pattern = rf"\|\s*{re.escape(source_name)}\s*\|\s*{hours:.2f}\s*\|"
        if re.search(pattern, card_text) is None:
            raise ValueError(f"source card breakdown mismatch for {source_name}")
    lowered_card = card_text.casefold()
    if any(term in lowered_card for term in ("rightsholder", "recording consent", "recording permission")):
        raise ValueError("source card rights language changed and requires a new decision")

    candidate = load_json(historical_candidate_path)
    if candidate.get("repo_id") != repo_id or candidate.get("hf_sha") != revision:
        raise ValueError("historical candidate identity mismatch")
    if candidate.get("license_tag") != EXPECTED_LICENSE or candidate.get("card_license") != EXPECTED_LICENSE:
        raise ValueError("historical candidate license mismatch")
    source_signals = candidate.get("source_signals") or {}
    expected_signals = {
        "named_upstream_source": True,
        "attribution_detail": True,
        "consent_or_rights_detail": False,
        "non_metadata_body": True,
    }
    if source_signals != expected_signals:
        raise ValueError("historical candidate source-provenance signals changed")
    if candidate.get("source_provenance_status") != "upstream_source_incomplete":
        raise ValueError("historical candidate provenance status mismatch")
    if candidate.get("status") != "full_materialized_nonadditive_policy_review_required":
        raise ValueError("historical candidate status mismatch")
    if not close(candidate.get("effective_unique_audio_hours"), expected_gross_hours):
        raise ValueError("historical candidate unique duration mismatch")
    if not close(candidate.get("effective_candidate_hours"), expected_shunyalabs_fresh_hours):
        raise ValueError("historical candidate fresh duration mismatch")
    if candidate.get("effective_candidate_basis") != "k2_full_internal_dedupe_minus_direct_shunyalabs_audio_or_text_overlap":
        raise ValueError("historical candidate basis mismatch")
    require_zero(candidate, ("counted_clean_hours",), "historical candidate")

    materialization = load_json(materialization_path)
    internal = load_json(internal_dedupe_path)
    cross = load_json(cross_corpus_path)
    quality = load_json(quality_path)
    shunyalabs = load_json(shunyalabs_overlap_path)
    embedded = {
        "k2_full_materialization": materialization,
        "k2_full_internal_dedupe": internal,
        "k2_cross_corpus_pcm_dedupe": cross,
        "k2_audio_quality": quality,
        "shunyalabs_direct_overlap": shunyalabs,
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
        raise ValueError("materialization payload bytes mismatch")
    historical_files = {
        str(row.get("filename") or ""): int(row.get("size") or 0)
        for row in materialization.get("file_rows") or []
    }
    repository_files_by_size = {path: int(by_path[path].get("size") or 0) for path in expected_payload_paths}
    if historical_files != repository_files_by_size:
        raise ValueError("materialization shard inventory does not match exact revision")
    if not close(materialization.get("duration_hours"), expected_gross_hours):
        raise ValueError("materialization duration mismatch")
    if materialization.get("samplerates") != EXPECTED_SAMPLE_RATES:
        raise ValueError("materialization sample-rate profile mismatch")
    if materialization.get("channels") != {"1": expected_rows} or materialization.get("formats") != {"WAV": expected_rows}:
        raise ValueError("materialization media profile mismatch")
    if int(materialization.get("unique_audio_sha256") or 0) != expected_rows:
        raise ValueError("materialization unique-audio count mismatch")
    if int(materialization.get("exact_audio_duplicate_surplus_rows") or 0) != 0:
        raise ValueError("materialization unexpectedly records internal audio duplicates")
    if materialization.get("missing_audio_rows") != 0 or materialization.get("decode_error_rows") != 0 or materialization.get("errors") != []:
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
    if int(quality_row.get("risk_rows") or 0) != expected_quality_risk_rows:
        raise ValueError("quality audit risk row count mismatch")
    if not close(quality_row.get("risk_hours"), expected_quality_risk_hours):
        raise ValueError("quality audit risk duration mismatch")
    if int(quality_row.get("missing_audio_files") or 0) != 0 or int(quality_row.get("decode_error_rows") or 0) != 0:
        raise ValueError("quality audit records missing or invalid audio")
    require_zero(quality, ("counted_clean_hours",), "quality audit")

    if shunyalabs.get("status") != "ok" or shunyalabs.get("source") != repo_id:
        raise ValueError("Shunyalabs overlap identity or status mismatch")
    if shunyalabs.get("reference") != "shunyalabs/nepali-speech-dataset":
        raise ValueError("Shunyalabs overlap reference mismatch")
    expected_shunyalabs = {
        "source_rows": expected_rows,
        "audio_overlap_rows": expected_shunyalabs_overlap_rows,
        "audio_or_text_overlap_rows": expected_shunyalabs_overlap_rows,
        "fresh_after_audio_or_text_overlap_rows": expected_shunyalabs_fresh_rows,
    }
    for key, expected in expected_shunyalabs.items():
        if int(shunyalabs.get(key) or 0) != expected:
            raise ValueError(f"Shunyalabs overlap {key} mismatch")
    expected_shunyalabs_hours = {
        "source_hours": expected_gross_hours,
        "audio_overlap_hours": expected_shunyalabs_overlap_hours,
        "audio_or_text_overlap_hours": expected_shunyalabs_overlap_hours,
        "fresh_after_audio_or_text_overlap_hours": expected_shunyalabs_fresh_hours,
    }
    for key, expected in expected_shunyalabs_hours.items():
        if not close(shunyalabs.get(key), expected):
            raise ValueError(f"Shunyalabs overlap {key} mismatch")
    require_zero(shunyalabs, ("counted_clean_hours",), "Shunyalabs overlap")

    fleurs_metadata = load_json(fleurs_metadata_path)
    if fleurs_metadata.get("status") != "complete" or fleurs_metadata.get("repo_id") != "google/fleurs":
        raise ValueError("FLEURS canonical metadata identity or status mismatch")
    if int(fleurs_metadata.get("rows") or 0) != 4363 or not close(fleurs_metadata.get("metadata_hours"), 14.509983):
        raise ValueError("FLEURS canonical metadata aggregate mismatch")
    if fleurs_metadata.get("sample_rate") != 16000 or fleurs_metadata.get("license") != "cc-by-4.0":
        raise ValueError("FLEURS canonical metadata profile mismatch")
    if int(fleurs_metadata.get("unresolved_audio_rows") or 0) != 4363:
        raise ValueError("FLEURS canonical audio retrieval state mismatch")
    require_zero(fleurs_metadata, ("final_accepted_hours",), "FLEURS canonical metadata")

    fleurs_keys = load_json(fleurs_source_key_path)
    require_summary(fleurs_keys, label="FLEURS source-key audit", rows=4363, overlap_rows=4363, overlap_hours=14.509983)
    if int(fleurs_keys.get("source_rows_with_full_comparison_match") or 0) != 4363:
        raise ValueError("FLEURS source-key metadata comparisons are incomplete")
    if fleurs_keys.get("comparison_result_counts") != {
        "num_samples=frames:equal": 4363,
        "sample_rate=samplerate:equal": 4363,
    }:
        raise ValueError("FLEURS source-key comparison profile mismatch")

    openslr43 = load_json(openslr43_text_path)
    require_summary(openslr43, label="OpenSLR43 text audit", rows=2064, overlap_rows=2064)
    openslr143 = load_json(openslr143_text_path)
    require_summary(openslr143, label="OpenSLR143 text audit", rows=675, overlap_rows=675, overlap_hours=1.241604)
    reference_hashes = {
        str((value.get("reference_manifests") or [{}])[0].get("sha256") or "")
        for value in (fleurs_keys, openslr43, openslr143)
    }
    if len(reference_hashes) != 1 or not re.fullmatch(r"[0-9a-f]{64}", next(iter(reference_hashes), "")):
        raise ValueError("canonical overlap audits do not share one Pujan reference manifest")

    common_voice = load_json(common_voice_subset_path)
    if common_voice.get("status") != "complete" or int(common_voice.get("input_rows") or 0) != expected_rows:
        raise ValueError("Common Voice-shaped subset input mismatch")
    if int(common_voice.get("selected_rows") or 0) != 772 or not close(common_voice.get("selected_hours"), 0.8151):
        raise ValueError("Common Voice-shaped subset aggregate mismatch")
    if common_voice.get("input_manifest_sha256") not in reference_hashes:
        raise ValueError("Common Voice-shaped subset uses a different Pujan manifest")
    if int(common_voice.get("duplicate_selected_values") or 0) != 0 or int(common_voice.get("blank_field_rows") or 0) != 0:
        raise ValueError("Common Voice-shaped subset contains invalid reference keys")
    require_zero(common_voice, ("counted_hours",), "Common Voice-shaped subset")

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
        "status": "verified_exact_revision_aggregate_already_represented_mixed_source_rights_blocked",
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
        "repository_license_status": "mit_declared_mixed_upstream_audio_rights_not_inherited",
        "source_card_sha256": card_sha256,
        "source_card_git_blob_sha1": card_blob_sha1,
        "source_card_declared_rows": expected_rows,
        "source_card_declared_hours": 22.87,
        "source_card_source_hour_claims": EXPECTED_CARD_SOURCE_HOURS,
        "source_card_provenance_status": "source_classes_named_item_level_rights_and_recording_urls_absent",
        "measured_audio_rows": expected_rows,
        "measured_gross_audio_hours": expected_gross_hours,
        "measured_unique_audio_rows": expected_rows,
        "measured_unique_audio_hours": expected_gross_hours,
        "exact_audio_duplicate_surplus_rows": 0,
        "historical_cross_corpus_pcm_scope_rows": 272400,
        "historical_cross_corpus_pcm_status": "no_overlap_in_historical_reference_scope",
        "shunyalabs_exact_audio_overlap_rows": expected_shunyalabs_overlap_rows,
        "shunyalabs_exact_audio_overlap_hours": expected_shunyalabs_overlap_hours,
        "historical_shunyalabs_fresh_rows": expected_shunyalabs_fresh_rows,
        "historical_shunyalabs_fresh_hours": expected_shunyalabs_fresh_hours,
        "quality_risk_rows": expected_quality_risk_rows,
        "quality_risk_hours": expected_quality_risk_hours,
        "quality_status": "machine_risk_rows_found_human_review_absent",
        "canonical_fleurs_mapping_status": "all_4363_rows_source_key_and_metadata_matched",
        "canonical_openslr43_mapping_status": "all_2064_rows_exact_text_matched_pcm_identity_not_claimed",
        "canonical_openslr143_mapping_status": "all_675_rows_exact_text_matched_pcm_identity_not_claimed",
        "common_voice_mapping_status": "772_filename_shaped_rows_release_identity_unverified",
        "parliament_mapping_status": "333_residual_44100hz_rows_item_level_sources_and_rights_absent",
        "frozen_package_identity_status": "source_url_and_aggregate_match_exact_revision_materialization",
        "frozen_package_source_rows": expected_rows,
        "frozen_package_source_hours": expected_gross_hours,
        "frozen_package_segments_sha256": publisher_segments_sha256,
        "original_recording_rights_status": "mixed_unresolved",
        "speaker_provenance_status": "absent",
        "listening_status": "not_built",
        "prior_disjoint_additive_hours": 0.0,
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "The exact-revision aggregate is already present in the frozen package, so it adds "
            "no new hours. Historical Shunyalabs-fresh duration is context only and remains "
            "ineligible because the mixed upstream recordings do not inherit the repository MIT "
            "tag, Parliament and Common Voice lineage is incomplete, machine quality found risk "
            "rows, speaker provenance and listening are absent, and final packaging is incomplete."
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
        "shunyalabs_overlap_audit": str(shunyalabs_overlap_path.resolve()),
        "shunyalabs_overlap_audit_sha256": sha256_file(shunyalabs_overlap_path),
        "fleurs_metadata": str(fleurs_metadata_path.resolve()),
        "fleurs_metadata_sha256": sha256_file(fleurs_metadata_path),
        "fleurs_source_key_audit": str(fleurs_source_key_path.resolve()),
        "fleurs_source_key_audit_sha256": sha256_file(fleurs_source_key_path),
        "openslr43_text_audit": str(openslr43_text_path.resolve()),
        "openslr43_text_audit_sha256": sha256_file(openslr43_text_path),
        "openslr143_text_audit": str(openslr143_text_path.resolve()),
        "openslr143_text_audit_sha256": sha256_file(openslr143_text_path),
        "common_voice_subset": str(common_voice_subset_path.resolve()),
        "common_voice_subset_sha256": sha256_file(common_voice_subset_path),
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
    parser.add_argument("--shunyalabs-overlap-audit", type=Path, required=True)
    parser.add_argument("--fleurs-metadata", type=Path, required=True)
    parser.add_argument("--fleurs-source-key-audit", type=Path, required=True)
    parser.add_argument("--openslr43-text-audit", type=Path, required=True)
    parser.add_argument("--openslr143-text-audit", type=Path, required=True)
    parser.add_argument("--common-voice-subset", type=Path, required=True)
    parser.add_argument("--publisher-summary", type=Path, required=True)
    parser.add_argument("--source-policy", type=Path, required=True)
    parser.add_argument("--source-key", required=True)
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--expected-rows", type=int, required=True)
    parser.add_argument("--expected-payload-shards", type=int, required=True)
    parser.add_argument("--expected-payload-bytes", type=int, required=True)
    parser.add_argument("--expected-gross-hours", type=float, required=True)
    parser.add_argument("--expected-shunyalabs-overlap-rows", type=int, required=True)
    parser.add_argument("--expected-shunyalabs-overlap-hours", type=float, required=True)
    parser.add_argument("--expected-shunyalabs-fresh-rows", type=int, required=True)
    parser.add_argument("--expected-shunyalabs-fresh-hours", type=float, required=True)
    parser.add_argument("--expected-quality-risk-rows", type=int, required=True)
    parser.add_argument("--expected-quality-risk-hours", type=float, required=True)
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
        args.shunyalabs_overlap_audit,
        args.fleurs_metadata,
        args.fleurs_source_key_audit,
        args.openslr43_text_audit,
        args.openslr143_text_audit,
        args.common_voice_subset,
        args.publisher_summary,
        args.source_policy,
        args.source_key,
        args.repo_id,
        args.revision,
        args.expected_rows,
        args.expected_payload_shards,
        args.expected_payload_bytes,
        args.expected_gross_hours,
        args.expected_shunyalabs_overlap_rows,
        args.expected_shunyalabs_overlap_hours,
        args.expected_shunyalabs_fresh_rows,
        args.expected_shunyalabs_fresh_hours,
        args.expected_quality_risk_rows,
        args.expected_quality_risk_hours,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
