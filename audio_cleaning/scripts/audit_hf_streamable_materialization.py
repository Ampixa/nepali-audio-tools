#!/usr/bin/env python3
"""Audit a fully materialized HF source already represented in the frozen package."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDIT_VERSION = "hf_streamable_materialization_audit_v1"
EXPECTED_FEATURES = ["audio", "text"]
EXPECTED_LICENSE = "apache-2.0"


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


def split_front_matter(text: str) -> tuple[list[str], str]:
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        raise ValueError("source card has no YAML front matter")
    for index, line in enumerate(lines[1:], 1):
        if line.strip() == "---":
            return [value.rstrip("\r\n") for value in lines[1:index]], "".join(lines[index + 1 :])
    raise ValueError("source card front matter is not closed")


def scalar_values(lines: list[str], key: str) -> list[str]:
    pattern = re.compile(rf"^\s*{re.escape(key)}:\s*([^\s]+)\s*$")
    return [match.group(1) for line in lines if (match := pattern.match(line))]


def feature_names(lines: list[str]) -> list[str]:
    try:
        start = next(index for index, line in enumerate(lines) if line.strip() == "features:")
        end = next(
            index for index, line in enumerate(lines[start + 1 :], start + 1)
            if line.strip() == "splits:"
        )
    except StopIteration as error:
        raise ValueError("source card schema has no bounded features block") from error
    pattern = re.compile(r"^\s*-\s+name:\s*([A-Za-z_][A-Za-z0-9_]*)\s*$")
    return [match.group(1) for line in lines[start + 1 : end] if (match := pattern.match(line))]


def close(actual: float, expected: float) -> bool:
    return math.isclose(actual, expected, rel_tol=0.0, abs_tol=1e-6)


def require_zero_hours(value: dict[str, Any], keys: tuple[str, ...], label: str) -> None:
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


def audit(
    discovery_path: Path,
    repository_info_path: Path,
    retrieval_summary_path: Path,
    source_card_path: Path,
    historical_candidate_path: Path,
    materialization_path: Path,
    internal_dedupe_path: Path,
    cross_corpus_path: Path,
    listening_summary_path: Path,
    publisher_summary_path: Path,
    source_policy_path: Path,
    source_key: str,
    repo_id: str,
    revision: str,
    expected_rows: int,
    expected_sample_rate: int,
    expected_payload_shards: int,
    expected_payload_bytes: int,
    expected_gross_hours: float,
    expected_unique_audio_rows: int,
    expected_unique_audio_hours: float,
    expected_listening_rows: int,
    output: Path,
) -> dict[str, Any]:
    if min(
        expected_rows,
        expected_sample_rate,
        expected_payload_shards,
        expected_payload_bytes,
        expected_unique_audio_rows,
        expected_listening_rows,
    ) <= 0:
        raise ValueError("expected counts must be positive")
    if min(expected_gross_hours, expected_unique_audio_hours) <= 0:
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
    siblings = repository.get("siblings")
    if not isinstance(siblings, list) or not all(isinstance(row, dict) for row in siblings):
        raise ValueError("repository sibling metadata is malformed")
    if len(siblings) != repository_files:
        raise ValueError("repository file count does not match discovery")
    if sum(int(row.get("size") or 0) for row in siblings) != repository_bytes:
        raise ValueError("repository byte count does not match discovery")
    by_path = {str(row.get("rfilename") or ""): row for row in siblings}
    expected_payload_paths = {
        f"data/train-{index:05d}-of-{expected_payload_shards:05d}.parquet"
        for index in range(expected_payload_shards)
    }
    if set(by_path) != {".gitattributes", "README.md", *expected_payload_paths}:
        raise ValueError("repository file paths do not match the sharded streamable contract")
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

    front_matter, body = split_front_matter(source_card_path.read_text(encoding="utf-8"))
    if body.strip():
        raise ValueError("source card has unexpected provenance prose")
    if scalar_values(front_matter, "license") != [EXPECTED_LICENSE]:
        raise ValueError("source card license mismatch")
    features = feature_names(front_matter)
    if features != EXPECTED_FEATURES:
        raise ValueError("source card feature schema mismatch")
    if scalar_values(front_matter, "num_examples") != [str(expected_rows)]:
        raise ValueError("source card declared row count mismatch")
    if scalar_values(front_matter, "sampling_rate") != [str(expected_sample_rate)]:
        raise ValueError("source card declared sample rate mismatch")
    if scalar_values(front_matter, "download_size") != [str(expected_payload_bytes)]:
        raise ValueError("source card download size mismatch")
    if scalar_values(front_matter, "path") != ["data/train-*"]:
        raise ValueError("source card data-file pattern mismatch")

    candidate = load_json(historical_candidate_path)
    if candidate.get("repo_id") != repo_id or candidate.get("hf_sha") != revision:
        raise ValueError("historical candidate identity mismatch")
    if candidate.get("license_tag") != EXPECTED_LICENSE or candidate.get("card_license") != EXPECTED_LICENSE:
        raise ValueError("historical candidate license mismatch")
    source_signals = candidate.get("source_signals") or {}
    if any(source_signals.get(key) is not False for key in (
        "named_upstream_source",
        "attribution_detail",
        "consent_or_rights_detail",
        "non_metadata_body",
    )):
        raise ValueError("historical candidate source-provenance signals changed")
    if candidate.get("source_provenance_status") != "upstream_source_incomplete":
        raise ValueError("historical candidate provenance status mismatch")
    if int(candidate.get("metadata_rows") or 0) != expected_rows:
        raise ValueError("historical candidate row count mismatch")
    if int(candidate.get("parquet_files") or 0) != expected_payload_shards:
        raise ValueError("historical candidate shard count mismatch")
    if int(candidate.get("parquet_bytes") or 0) != expected_payload_bytes:
        raise ValueError("historical candidate payload bytes mismatch")
    if candidate.get("status") != "full_materialized_policy_review_required":
        raise ValueError("historical candidate status mismatch")
    require_zero_hours(candidate, ("counted_clean_hours",), "historical candidate")

    materialization = load_json(materialization_path)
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
    if not close(float(materialization.get("duration_hours") or 0.0), expected_gross_hours):
        raise ValueError("materialization duration mismatch")
    if int(materialization.get("unique_audio_sha256") or 0) != expected_unique_audio_rows:
        raise ValueError("materialization unique-audio count mismatch")
    if int(materialization.get("exact_audio_duplicate_surplus_rows") or 0) != expected_rows - expected_unique_audio_rows:
        raise ValueError("materialization duplicate-surplus count mismatch")
    if materialization.get("samplerates") != {str(expected_sample_rate): expected_rows}:
        raise ValueError("materialization sample-rate profile mismatch")
    if materialization.get("channels") != {"1": expected_rows} or materialization.get("formats") != {"WAV": expected_rows}:
        raise ValueError("materialization media profile mismatch")
    if materialization.get("errors") != []:
        raise ValueError("materialization records errors")
    require_zero_hours(materialization, ("counted_clean_hours",), "materialization")

    internal = load_json(internal_dedupe_path)
    if internal.get("status") != "ok_full_internal_dedupe_measured" or internal.get("repo_id") != repo_id:
        raise ValueError("internal dedupe identity or status mismatch")
    if int(internal.get("rows") or 0) != expected_rows:
        raise ValueError("internal dedupe row count mismatch")
    if not close(float(internal.get("duration_hours") or 0.0), expected_gross_hours):
        raise ValueError("internal dedupe gross duration mismatch")
    if int(internal.get("unique_audio_sha256") or 0) != expected_unique_audio_rows:
        raise ValueError("internal dedupe unique-audio count mismatch")
    if not close(float(internal.get("unique_audio_duration_hours") or 0.0), expected_unique_audio_hours):
        raise ValueError("internal dedupe unique-audio duration mismatch")
    if int(internal.get("exact_audio_duplicate_surplus_rows") or 0) != expected_rows - expected_unique_audio_rows:
        raise ValueError("internal dedupe duplicate-surplus count mismatch")
    require_zero_hours(internal, ("counted_clean_hours",), "internal dedupe")

    cross = load_json(cross_corpus_path)
    if cross.get("status") != "ok_no_cross_corpus_pcm_overlap" or cross.get("source_label") != repo_id:
        raise ValueError("cross-corpus audit identity or status mismatch")
    cross_source = cross.get("source_summary") or {}
    if int(cross_source.get("rows") or 0) != expected_rows:
        raise ValueError("cross-corpus source row count mismatch")
    if int(cross_source.get("unique_pcm_sha256") or 0) != expected_unique_audio_rows:
        raise ValueError("cross-corpus unique-audio count mismatch")
    if int(cross.get("overlap_rows") or 0) != 0 or float(cross.get("overlap_source_duration_hours") or 0.0) != 0.0:
        raise ValueError("cross-corpus audit records exact PCM overlap")
    require_zero_hours(cross, ("counted_clean_hours",), "cross-corpus audit")

    listening = load_json(listening_summary_path)
    if int(listening.get("review_rows") or 0) != expected_listening_rows:
        raise ValueError("listening review row count mismatch")
    if int(listening.get("labeled_rows") or 0) != 0:
        raise ValueError("listening summary unexpectedly contains labels")
    if int(listening.get("unlabeled_rows") or 0) != expected_listening_rows:
        raise ValueError("listening unlabeled row count mismatch")
    if listening.get("decision_counts") != {"unlabeled": expected_listening_rows}:
        raise ValueError("listening decision counts mismatch")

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
    if not close(float(source_aggregate.get("hours") or 0.0), expected_gross_hours):
        raise ValueError("publisher source duration mismatch")
    if int(publisher.get("contract_complete_rows") or 0) != 0:
        raise ValueError("publisher unexpectedly records contract-complete rows")
    require_zero_hours(publisher, ("final_accepted_hours",), "publisher")
    publisher_sha256 = str(publisher.get("out_segments_sha256") or "")
    if not re.fullmatch(r"[0-9a-f]{64}", publisher_sha256):
        raise ValueError("publisher output hash is missing")

    result = {
        "status": "verified_source_aggregate_already_represented_nonadditive_rights_blocked",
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
        "repository_license_status": "apache_2_0_declared_upstream_audio_rights_unproven",
        "source_card_declared_rows": expected_rows,
        "source_card_declared_sample_rate": expected_sample_rate,
        "source_card_features": features,
        "source_card_body_status": "yaml_only_no_provenance_prose",
        "measured_gross_audio_hours": expected_gross_hours,
        "measured_unique_audio_rows": expected_unique_audio_rows,
        "measured_unique_audio_hours": expected_unique_audio_hours,
        "exact_audio_duplicate_surplus_rows": expected_rows - expected_unique_audio_rows,
        "frozen_package_source_rows": expected_rows,
        "frozen_package_source_hours": expected_gross_hours,
        "frozen_package_segments_sha256": publisher_sha256,
        "frozen_package_identity_status": "source_url_and_aggregate_match_exact_revision_materialization",
        "original_recording_source_status": "absent",
        "original_recording_rights_status": "absent",
        "speaker_provenance_status": "absent",
        "listening_status": "all_sampled_rows_unlabeled",
        "listening_rows": expected_listening_rows,
        "cross_corpus_exact_pcm_status": "no_overlap_in_historical_reference_scope",
        "discovery": str(discovery_path.resolve()),
        "discovery_sha256": sha256_file(discovery_path),
        "repository_info": str(repository_info_path.resolve()),
        "repository_info_sha256": sha256_file(repository_info_path),
        "retrieval_summary": str(retrieval_summary_path.resolve()),
        "retrieval_summary_sha256": sha256_file(retrieval_summary_path),
        "source_card": str(source_card_path.resolve()),
        "source_card_sha256": card_sha256,
        "source_card_git_blob_sha1": card_blob_sha1,
        "historical_candidate_audit": str(historical_candidate_path.resolve()),
        "historical_candidate_audit_sha256": sha256_file(historical_candidate_path),
        "materialization_audit": str(materialization_path.resolve()),
        "materialization_audit_sha256": sha256_file(materialization_path),
        "internal_dedupe_audit": str(internal_dedupe_path.resolve()),
        "internal_dedupe_audit_sha256": sha256_file(internal_dedupe_path),
        "cross_corpus_audit": str(cross_corpus_path.resolve()),
        "cross_corpus_audit_sha256": sha256_file(cross_corpus_path),
        "listening_summary": str(listening_summary_path.resolve()),
        "listening_summary_sha256": sha256_file(listening_summary_path),
        "publisher_summary": str(publisher_summary_path.resolve()),
        "publisher_summary_sha256": sha256_file(publisher_summary_path),
        "source_policy": str(source_policy_path.resolve()),
        "source_policy_sha256": sha256_file(source_policy_path),
        "candidate_audio_hours": 0.0,
        "prior_disjoint_additive_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "The exact-revision source is already represented in the frozen package at the "
            "same source URL, row count, and gross duration, so it adds no new hours. Its "
            "measured unique-audio duration is not eligible because original recording rights, "
            "consent, speaker provenance, completed listening review, and final packaging are "
            "absent. Repository Apache-2.0 metadata is not treated as upstream audio-rights proof."
        ),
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
    parser.add_argument("--listening-summary", type=Path, required=True)
    parser.add_argument("--publisher-summary", type=Path, required=True)
    parser.add_argument("--source-policy", type=Path, required=True)
    parser.add_argument("--source-key", required=True)
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--expected-rows", type=int, required=True)
    parser.add_argument("--expected-sample-rate", type=int, required=True)
    parser.add_argument("--expected-payload-shards", type=int, required=True)
    parser.add_argument("--expected-payload-bytes", type=int, required=True)
    parser.add_argument("--expected-gross-hours", type=float, required=True)
    parser.add_argument("--expected-unique-audio-rows", type=int, required=True)
    parser.add_argument("--expected-unique-audio-hours", type=float, required=True)
    parser.add_argument("--expected-listening-rows", type=int, required=True)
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
        args.listening_summary,
        args.publisher_summary,
        args.source_policy,
        args.source_key,
        args.repo_id,
        args.revision,
        args.expected_rows,
        args.expected_sample_rate,
        args.expected_payload_shards,
        args.expected_payload_bytes,
        args.expected_gross_hours,
        args.expected_unique_audio_rows,
        args.expected_unique_audio_hours,
        args.expected_listening_rows,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
