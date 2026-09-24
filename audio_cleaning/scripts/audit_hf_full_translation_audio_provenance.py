#!/usr/bin/env python3
"""Audit a revision-pinned translated-audio HF source from full row ledgers."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDIT_VERSION = "hf_full_translation_audio_provenance_audit_v1"
EXPECTED_SAMPLE_RATE_COUNTS = {16000: 103, 44100: 465, 48000: 494}
EXPECTED_CHANNEL_COUNTS = {1: 390, 2: 672}
EXPECTED_RISK_FLAG_COUNTS = {"very_quiet": 51}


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


def load_jsonl_row(path: Path, repo_id: str) -> dict[str, Any]:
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


def load_tsv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8", newline="") as source:
        reader = csv.DictReader(source, delimiter="\t")
        rows = list(reader)
        return list(reader.fieldnames or []), rows


def close(actual: Any, expected: float) -> bool:
    return math.isclose(float(actual or 0.0), expected, rel_tol=0.0, abs_tol=1e-6)


def require_zero(value: dict[str, Any], keys: tuple[str, ...], label: str) -> None:
    for key in keys:
        if key in value and float(value.get(key) or 0.0) != 0.0:
            raise ValueError(f"{label} records nonzero {key}")


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def expected_payload_paths(shards: int) -> set[str]:
    return {f"data/train-{index:05d}-of-{shards:05d}.parquet" for index in range(shards)}


def parse_int_counter(value: str, label: str) -> dict[int, int]:
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as exc:
        raise argparse.ArgumentTypeError(f"{label} must be a JSON object") from exc
    if not isinstance(parsed, dict):
        raise argparse.ArgumentTypeError(f"{label} must be a JSON object")
    try:
        result = {int(key): int(count) for key, count in parsed.items()}
    except (TypeError, ValueError) as exc:
        raise argparse.ArgumentTypeError(f"{label} keys and values must be integers") from exc
    if any(key <= 0 or count <= 0 for key, count in result.items()):
        raise argparse.ArgumentTypeError(f"{label} keys and values must be positive")
    return result


def parse_string_counter(value: str, label: str) -> dict[str, int]:
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as exc:
        raise argparse.ArgumentTypeError(f"{label} must be a JSON object") from exc
    if not isinstance(parsed, dict):
        raise argparse.ArgumentTypeError(f"{label} must be a JSON object")
    try:
        result = {str(key): int(count) for key, count in parsed.items()}
    except (TypeError, ValueError) as exc:
        raise argparse.ArgumentTypeError(f"{label} values must be integers") from exc
    if any(not key or count <= 0 for key, count in result.items()):
        raise argparse.ArgumentTypeError(f"{label} keys must be nonempty and values positive")
    return result


def validate_full_rows(
    path: Path,
    *,
    repo_id: str,
    payload_paths: set[str],
    expected_rows: int,
    expected_hours: float,
    expected_sample_rate_counts: dict[int, int],
    expected_channel_counts: dict[int, int],
    expected_text_overlap_rows: int,
) -> dict[str, Any]:
    expected_fields = [
        "repo_id",
        "parquet_file",
        "row_group",
        "row_index_in_group",
        "path",
        "duration_sec",
        "samplerate",
        "channels",
        "format",
        "byte_len",
        "audio_sha1",
        "text_norm_sha1",
        "local_catalog_text_overlap",
        "text_chars",
    ]
    fields, rows = load_tsv(path)
    if fields != expected_fields or len(rows) != expected_rows:
        raise ValueError("full audio row ledger schema or count mismatch")
    if {row["repo_id"] for row in rows} != {repo_id}:
        raise ValueError("full audio row ledger repository mismatch")
    if {row["parquet_file"] for row in rows} != payload_paths:
        raise ValueError("full audio row ledger shard coverage mismatch")

    for name in payload_paths:
        file_rows = [row for row in rows if row["parquet_file"] == name]
        if not file_rows:
            raise ValueError("full audio row ledger has an empty payload shard")
        group_ids = sorted({int(row["row_group"]) for row in file_rows})
        if group_ids != list(range(len(group_ids))):
            raise ValueError("full audio row-group IDs are not contiguous")
        for group_id in group_ids:
            indices = sorted(
                int(row["row_index_in_group"])
                for row in file_rows
                if int(row["row_group"]) == group_id
            )
            if indices != list(range(len(indices))):
                raise ValueError("full audio row-group coverage mismatch")

    durations = [float(row["duration_sec"]) for row in rows]
    if any(duration <= 0.0 for duration in durations) or not close(sum(durations) / 3600.0, expected_hours):
        raise ValueError("full audio row duration mismatch")
    audio_hashes = [row["audio_sha1"] for row in rows]
    if any(not re.fullmatch(r"[0-9a-f]{40}", value) for value in audio_hashes):
        raise ValueError("full audio row encoded hash is malformed")
    if len(set(audio_hashes)) != expected_rows:
        raise ValueError("full audio row encoded hashes are not unique")
    if any(not re.fullmatch(r"[0-9a-f]{40}", row["text_norm_sha1"]) for row in rows):
        raise ValueError("full audio row text hash is malformed")
    overlap_counts = Counter(row["local_catalog_text_overlap"] for row in rows)
    expected_overlap_counts = Counter(
        {"False": expected_rows - expected_text_overlap_rows, "True": expected_text_overlap_rows}
    )
    expected_overlap_counts += Counter()
    if overlap_counts != expected_overlap_counts:
        raise ValueError("full audio row ledger text overlap count mismatch")
    if {row["format"] for row in rows} != {"WAV"}:
        raise ValueError("full audio row format mismatch")
    sample_rates = Counter(int(row["samplerate"]) for row in rows)
    channels = Counter(int(row["channels"]) for row in rows)
    if sample_rates != Counter(expected_sample_rate_counts):
        raise ValueError("full audio row sample-rate distribution mismatch")
    if channels != Counter(expected_channel_counts):
        raise ValueError("full audio row channel distribution mismatch")
    return {
        "rows": rows,
        "audio_hashes": set(audio_hashes),
        "sample_rate_counts": dict(sorted(sample_rates.items())),
        "channel_counts": dict(sorted(channels.items())),
    }


def validate_quality_rows(
    path: Path,
    *,
    repo_id: str,
    expected_rows: int,
    expected_hours: float,
    expected_risk_rows: int,
    expected_risk_hours: float,
    expected_risk_flag_counts: dict[str, int],
    full_rows: list[dict[str, str]],
) -> dict[str, Any]:
    expected_fields = [
        "row_id",
        "repo_id",
        "parquet_file",
        "row_group",
        "row_index_in_group",
        "path",
        "duration_sec",
        "samplerate",
        "channels",
        "format",
        "subtype",
        "byte_len",
        "audio_sha1",
        "pcm_sha256",
        "rms_dbfs",
        "peak_dbfs",
        "silence_ratio",
        "clipping_ratio",
        "risk_flags",
        "text_chars",
    ]
    fields, rows = load_tsv(path)
    if fields != expected_fields or len(rows) != expected_rows:
        raise ValueError("quality row ledger schema or count mismatch")
    if {row["repo_id"] for row in rows} != {repo_id}:
        raise ValueError("quality row ledger repository mismatch")
    quality_by_hash = {row["audio_sha1"]: row for row in rows}
    if len(quality_by_hash) != expected_rows:
        raise ValueError("quality row encoded hashes are not unique")
    full_by_hash = {row["audio_sha1"]: row for row in full_rows}
    if set(quality_by_hash) != set(full_by_hash):
        raise ValueError("quality rows do not bind to the full audio ledger")
    for digest, row in quality_by_hash.items():
        full = full_by_hash[digest]
        for key in ("parquet_file", "path", "duration_sec", "samplerate", "channels", "format", "byte_len"):
            if row[key] != full[key]:
                raise ValueError(f"quality row {key} does not match full audio ledger")
        if row["subtype"] != "PCM_16":
            raise ValueError("quality row subtype mismatch")
    pcm_hashes = [row["pcm_sha256"] for row in rows]
    if any(not re.fullmatch(r"[0-9a-f]{64}", value) for value in pcm_hashes):
        raise ValueError("quality row PCM hash is malformed")
    if len(set(pcm_hashes)) != expected_rows:
        raise ValueError("quality row PCM hashes are not unique")
    if not close(sum(float(row["duration_sec"]) for row in rows) / 3600.0, expected_hours):
        raise ValueError("quality row duration mismatch")
    risk_rows = [row for row in rows if row["risk_flags"]]
    if len(risk_rows) != expected_risk_rows:
        raise ValueError("quality risk row count mismatch")
    if not close(sum(float(row["duration_sec"]) for row in risk_rows) / 3600.0, expected_risk_hours):
        raise ValueError("quality risk duration mismatch")
    risk_flags = Counter(row["risk_flags"] for row in risk_rows)
    if risk_flags != Counter(expected_risk_flag_counts):
        raise ValueError("quality risk flag distribution mismatch")
    format_counts = Counter(
        f"{row['channels']}ch_{row['samplerate']}hz_{row['format']}_{row['subtype']}"
        for row in rows
    )
    return {"pcm_hashes": set(pcm_hashes), "format_counts": dict(sorted(format_counts.items()))}


def audit(
    discovery_path: Path,
    repository_info_path: Path,
    retrieval_summary_path: Path,
    source_card_path: Path,
    provenance_path: Path,
    full_audio_audit_path: Path,
    full_audio_rows_path: Path,
    quality_audit_path: Path,
    quality_rows_path: Path,
    cross_corpus_path: Path,
    listening_pack_path: Path,
    listening_labels_path: Path,
    triage_path: Path,
    repo_id: str,
    revision: str,
    expected_license: str,
    expected_rows: int,
    expected_payload_shards: int,
    expected_payload_bytes: int,
    expected_hours: float,
    expected_risk_rows: int,
    expected_risk_hours: float,
    expected_listening_rows: int,
    expected_listening_hours: float,
    expected_reference_rows: int,
    output: Path,
    expected_sample_rate_counts: dict[int, int] | None = None,
    expected_channel_counts: dict[int, int] | None = None,
    expected_risk_flag_counts: dict[str, int] | None = None,
    expected_text_overlap_rows: int = 0,
    expected_locally_fresh_text_hours: float | None = None,
    expected_listening_target_rows: int | None = None,
) -> dict[str, Any]:
    expected_sample_rate_counts = expected_sample_rate_counts or EXPECTED_SAMPLE_RATE_COUNTS
    expected_channel_counts = expected_channel_counts or EXPECTED_CHANNEL_COUNTS
    expected_risk_flag_counts = expected_risk_flag_counts or EXPECTED_RISK_FLAG_COUNTS
    expected_listening_target_rows = expected_listening_target_rows or expected_listening_rows
    if min(
        expected_rows,
        expected_payload_shards,
        expected_payload_bytes,
        expected_risk_rows,
        expected_listening_rows,
        expected_reference_rows,
    ) <= 0:
        raise ValueError("expected counts must be positive")
    if min(expected_hours, expected_risk_hours, expected_listening_hours) <= 0:
        raise ValueError("expected durations must be positive")
    if not 0 <= expected_text_overlap_rows <= expected_rows:
        raise ValueError("expected text overlap rows are outside the row count")
    if sum(expected_sample_rate_counts.values()) != expected_rows:
        raise ValueError("expected sample-rate counts do not sum to expected rows")
    if sum(expected_channel_counts.values()) != expected_rows:
        raise ValueError("expected channel counts do not sum to expected rows")
    if sum(expected_risk_flag_counts.values()) != expected_risk_rows:
        raise ValueError("expected risk-flag counts do not sum to expected risk rows")
    if expected_listening_target_rows < expected_listening_rows:
        raise ValueError("expected listening target is below sampled rows")

    discovery = load_jsonl_row(discovery_path, repo_id)
    if discovery.get("revision") != revision:
        raise ValueError("discovery revision mismatch")
    if discovery.get("declared_license") != expected_license:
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
    tags = [str(value) for value in repository.get("tags") or []]
    card_data = repository.get("cardData") or {}
    if f"license:{expected_license}" not in tags or card_data.get("license") != expected_license:
        raise ValueError("repository metadata license mismatch")
    if card_data.get("language") != ["ne", "en"]:
        raise ValueError("repository language tags mismatch")
    if card_data.get("task_categories") != ["automatic-speech-recognition"]:
        raise ValueError("repository task tag mismatch")

    siblings = repository.get("siblings")
    if not isinstance(siblings, list) or not all(isinstance(row, dict) for row in siblings):
        raise ValueError("repository sibling metadata is malformed")
    if len(siblings) != repository_files:
        raise ValueError("repository file count does not match discovery")
    if sum(int(row.get("size") or 0) for row in siblings) != repository_bytes:
        raise ValueError("repository byte count does not match discovery")
    by_path = {str(row.get("rfilename") or ""): row for row in siblings}
    payload_paths = expected_payload_paths(expected_payload_shards)
    if set(by_path) != {".gitattributes", "README.md", *payload_paths}:
        raise ValueError("repository paths do not match the source contract")
    payload_rows = [by_path[path] for path in sorted(payload_paths)]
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
    if int(retrieval.get("bytes") or 0) != source_card_path.stat().st_size:
        raise ValueError("source-card retrieval byte count mismatch")
    if retrieval.get("sha256") != card_sha256:
        raise ValueError("source-card retrieval hash mismatch")
    headers = retrieval.get("response_headers") or {}
    if headers.get("x_repo_commit") != revision:
        raise ValueError("source-card response revision mismatch")
    if str(headers.get("etag") or "").strip('"') != card_blob_sha1:
        raise ValueError("source-card response blob mismatch")
    readme_metadata = by_path["README.md"]
    if int(readme_metadata.get("size") or 0) != source_card_path.stat().st_size:
        raise ValueError("repository README byte count mismatch")
    if readme_metadata.get("blobId") != card_blob_sha1:
        raise ValueError("repository README blob mismatch")

    card_text = source_card_path.read_text(encoding="utf-8")
    card_folded = card_text.casefold()
    required_card_fragments = (
        "license: cc-by-4.0",
        "nepali audio recordings with english translations.",
        f"**total samples:** {expected_rows}",
        "**audio format:** wav, 16khz",
        "**source language:** nepali (ne)",
        "**target language:** english (en)",
        "# english translation",
    )
    if any(fragment not in card_folded for fragment in required_card_fragments):
        raise ValueError("source card translation/format claims mismatch")

    provenance = load_json(provenance_path)
    if provenance.get("repo_id") != repo_id or provenance.get("hf_sha") != revision:
        raise ValueError("historical provenance identity mismatch")
    if provenance.get("private") is not False or provenance.get("gated") is not False:
        raise ValueError("historical provenance access mismatch")
    if provenance.get("license_tag") != expected_license or provenance.get("card_license") != expected_license:
        raise ValueError("historical provenance license mismatch")
    if provenance.get("license_evidence_status") != "explicit_cc_by_4_0":
        raise ValueError("historical provenance license status mismatch")
    if provenance.get("readme_sha256") != card_sha256:
        raise ValueError("historical provenance README hash mismatch")
    if int(provenance.get("readme_bytes") or 0) != source_card_path.stat().st_size:
        raise ValueError("historical provenance README byte count mismatch")
    for key in (
        "readme_has_named_upstream_source",
        "readme_has_attribution_detail",
        "readme_has_consent_or_rights_detail",
    ):
        if provenance.get(key) is not False:
            raise ValueError(f"historical provenance {key} changed")
    file_summary = provenance.get("file_summary") or {}
    historical_files = {str(row.get("path")): int(row.get("size") or 0) for row in file_summary.get("files") or []}
    current_files = {name: int(row.get("size") or 0) for name, row in by_path.items()}
    if historical_files != current_files:
        raise ValueError("historical provenance file inventory mismatch")
    if int(file_summary.get("file_count") or 0) != repository_files:
        raise ValueError("historical provenance file count mismatch")
    if int(file_summary.get("total_bytes") or 0) != repository_bytes:
        raise ValueError("historical provenance repository bytes mismatch")
    if int(provenance.get("audited_audio_rows") or 0) != expected_rows:
        raise ValueError("historical provenance audio row count mismatch")
    if not close(provenance.get("audited_audio_hours"), expected_hours):
        raise ValueError("historical provenance audio duration mismatch")
    if provenance.get("full_row_coverage") is not True:
        raise ValueError("historical provenance is not full-row coverage")
    if provenance.get("cross_pcm_status") != "ok_no_cross_corpus_pcm_overlap":
        raise ValueError("historical provenance cross-PCM status mismatch")
    if provenance.get("listening_pack_status") != "ready_for_human_review":
        raise ValueError("historical provenance listening status mismatch")
    if int(provenance.get("listening_pack_rows") or 0) != expected_listening_rows:
        raise ValueError("historical provenance listening row count mismatch")
    if provenance.get("provenance_status") != "license_evidence_present_upstream_source_incomplete":
        raise ValueError("historical provenance decision mismatch")
    require_zero(provenance, ("counted_clean_hours",), "historical provenance")

    full_audit = load_json(full_audio_audit_path)
    if full_audit.get("status") != "candidate_full_embedded_audio_duration_audited_not_counted":
        raise ValueError("historical full audio audit status mismatch")
    if full_audit.get("repos") != [repo_id] or int(full_audit.get("repo_count") or 0) != 1:
        raise ValueError("historical full audio audit repository mismatch")
    if int(full_audit.get("sample_rows") or 0) != expected_rows:
        raise ValueError("historical full audio audit row count mismatch")
    if not close(full_audit.get("sample_duration_hours"), expected_hours):
        raise ValueError("historical full audio audit duration mismatch")
    if full_audit.get("full_row_coverage") is not True or full_audit.get("errors") != []:
        raise ValueError("historical full audio audit is incomplete")
    summaries = full_audit.get("repo_summaries") or []
    if len(summaries) != 1:
        raise ValueError("historical full audio repository summary missing")
    source_summary = summaries[0]
    expected_summary_values = {
        "repo_id": repo_id,
        "parquet_files": expected_payload_shards,
        "parquet_bytes": expected_payload_bytes,
        "metadata_rows": expected_rows,
        "sample_rows": expected_rows,
        "sample_unique_audio_sha1": expected_rows,
        "local_catalog_text_overlap_sample_rows": expected_text_overlap_rows,
        "decode_error_rows": 0,
        "missing_audio_rows": 0,
    }
    for key, expected in expected_summary_values.items():
        if source_summary.get(key) != expected:
            raise ValueError(f"historical full audio summary {key} mismatch")
    if not close(source_summary.get("sample_duration_hours"), expected_hours):
        raise ValueError("historical full audio source duration mismatch")
    if source_summary.get("samplerates") != sorted(expected_sample_rate_counts):
        raise ValueError("historical full audio sample rates mismatch")
    if source_summary.get("channels") != sorted(expected_channel_counts):
        raise ValueError("historical full audio channels mismatch")
    if source_summary.get("formats") != ["WAV"] or source_summary.get("full_row_coverage") is not True:
        raise ValueError("historical full audio format or coverage mismatch")
    if expected_locally_fresh_text_hours is not None and not close(
        source_summary.get("estimated_locally_fresh_after_text_overlap_hours"),
        expected_locally_fresh_text_hours,
    ):
        raise ValueError("historical full audio locally fresh text estimate mismatch")
    require_zero(full_audit, ("counted_clean_hours",), "historical full audio audit")

    full_ledger = validate_full_rows(
        full_audio_rows_path,
        repo_id=repo_id,
        payload_paths=payload_paths,
        expected_rows=expected_rows,
        expected_hours=expected_hours,
        expected_sample_rate_counts=expected_sample_rate_counts,
        expected_channel_counts=expected_channel_counts,
        expected_text_overlap_rows=expected_text_overlap_rows,
    )

    quality = load_json(quality_audit_path)
    if quality.get("status") != "risk_rows_found" or quality.get("repo_id") != repo_id:
        raise ValueError("historical quality audit status or repository mismatch")
    expected_quality_values = {
        "source_rows": expected_rows,
        "audited_rows": expected_rows,
        "decode_error_rows": 0,
        "missing_audio_rows": 0,
        "unique_encoded_audio_sha1": expected_rows,
        "unique_pcm_sha256": expected_rows,
        "internal_exact_pcm_duplicate_groups": 0,
        "internal_exact_pcm_duplicate_rows": 0,
        "internal_exact_pcm_duplicate_surplus_rows": 0,
        "risk_rows": expected_risk_rows,
    }
    for key, expected in expected_quality_values.items():
        if int(quality.get(key) or 0) != expected:
            raise ValueError(f"historical quality audit {key} mismatch")
    if quality.get("source_full_row_coverage") is not True or quality.get("errors") != []:
        raise ValueError("historical quality audit is incomplete")
    if not close(quality.get("duration_hours"), expected_hours):
        raise ValueError("historical quality duration mismatch")
    if not close(quality.get("risk_hours"), expected_risk_hours):
        raise ValueError("historical quality risk duration mismatch")
    if quality.get("risk_flag_counts") != expected_risk_flag_counts:
        raise ValueError("historical quality risk flags mismatch")
    require_zero(quality, ("counted_clean_hours",), "historical quality audit")

    quality_ledger = validate_quality_rows(
        quality_rows_path,
        repo_id=repo_id,
        expected_rows=expected_rows,
        expected_hours=expected_hours,
        expected_risk_rows=expected_risk_rows,
        expected_risk_hours=expected_risk_hours,
        expected_risk_flag_counts=expected_risk_flag_counts,
        full_rows=full_ledger["rows"],
    )
    if quality.get("format_counts") != quality_ledger["format_counts"]:
        raise ValueError("historical quality format counts do not match row ledger")

    cross = load_json(cross_corpus_path)
    if cross.get("status") != "ok_no_cross_corpus_pcm_overlap" or cross.get("source") != repo_id:
        raise ValueError("historical cross-corpus audit status or source mismatch")
    cross_expected = {
        "hf_hash_rows": expected_rows,
        "reference_rows": expected_reference_rows,
        "reference_fingerprinted_rows": expected_reference_rows,
        "reference_error_manifest_count": 0,
        "reference_missing_audio_files": 0,
        "reference_decode_error_rows": 0,
        "overlap_rows": 0,
        "overlap_hf_rows": 0,
    }
    for key, expected in cross_expected.items():
        if int(cross.get(key) or 0) != expected:
            raise ValueError(f"historical cross-corpus audit {key} mismatch")
    if not close(cross.get("overlap_hf_duration_hours"), 0.0):
        raise ValueError("historical cross-corpus audit records overlap hours")
    require_zero(cross, ("counted_clean_hours",), "historical cross-corpus audit")

    listening_pack = load_json(listening_pack_path)
    if listening_pack.get("status") != "ready_for_human_review":
        raise ValueError("listening pack status mismatch")
    if listening_pack.get("repo_id") != repo_id:
        raise ValueError("listening pack repository mismatch")
    if int(listening_pack.get("target_rows") or 0) != expected_listening_target_rows:
        raise ValueError("listening pack target_rows mismatch")
    for key in ("sample_rows", "copied_audio_files", "unlabeled_rows"):
        if int(listening_pack.get(key) or 0) != expected_listening_rows:
            raise ValueError(f"listening pack {key} mismatch")
    if int(listening_pack.get("labeled_rows") or 0) != 0:
        raise ValueError("listening pack records completed labels")
    if int(listening_pack.get("missing_audio_files") or 0) != 0:
        raise ValueError("listening pack records missing audio")
    if not close(listening_pack.get("sample_hours"), expected_listening_hours):
        raise ValueError("listening pack duration mismatch")
    if int(listening_pack.get("risk_population_rows") or 0) != expected_risk_rows:
        raise ValueError("listening pack risk population mismatch")
    if int(listening_pack.get("selected_risk_rows") or 0) != expected_risk_rows:
        raise ValueError("listening pack risk selection mismatch")
    if listening_pack.get("bucket_counts") != {
        "qc_risk": expected_risk_rows,
        "random_nonrisk": expected_listening_rows - expected_risk_rows,
    }:
        raise ValueError("listening pack bucket counts mismatch")
    require_zero(listening_pack, ("counted_clean_hours",), "listening pack")

    listening_labels = load_json(listening_labels_path)
    if int(listening_labels.get("review_rows") or 0) != expected_listening_rows:
        raise ValueError("listening label row count mismatch")
    if int(listening_labels.get("labeled_rows") or 0) != 0:
        raise ValueError("listening labels record completed labels")
    if int(listening_labels.get("unlabeled_rows") or 0) != expected_listening_rows:
        raise ValueError("listening label unlabeled count mismatch")
    if listening_labels.get("decision_counts") != {"unlabeled": expected_listening_rows}:
        raise ValueError("listening decision counts mismatch")
    if not close(
        (listening_labels.get("duration_hours_by_decision") or {}).get("unlabeled"),
        expected_listening_hours,
    ):
        raise ValueError("listening unlabeled duration mismatch")

    triage = load_json(triage_path)
    decisions = triage.get("decisions") or []
    matches = [row for row in decisions if row.get("repo_id") == repo_id]
    if len(matches) != 1:
        raise ValueError("triage decision missing or duplicated")
    decision = matches[0]
    if decision.get("revision") != revision or decision.get("declared_license") != expected_license:
        raise ValueError("triage identity or license mismatch")
    if decision.get("decision") != "hold_asr_original_recording_provenance_missing":
        raise ValueError("triage decision mismatch")

    result = {
        "audit_version": AUDIT_VERSION,
        "status": "verified_exact_revision_full_audio_translation_text_and_rights_blocked",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "repo_id": repo_id,
        "revision": revision,
        "repository_files": repository_files,
        "repository_bytes": repository_bytes,
        "repository_payload_files": expected_payload_shards,
        "repository_payload_bytes": expected_payload_bytes,
        "repository_payload_lfs_sha256": payload_lfs_sha256,
        "repository_access_status": "public_ungated_metadata_verified",
        "repository_license_status": "cc_by_4_0_declared_original_recording_rights_unproven",
        "source_card_sha256": card_sha256,
        "source_card_git_blob_sha1": card_blob_sha1,
        "source_card_original_recording_source_status": "absent",
        "source_card_speaker_provenance_status": "absent",
        "source_card_consent_or_rights_chain_status": "absent",
        "text_role_status": "english_translation_not_nepali_verbatim_tts_transcript_per_card",
        "source_card_audio_format_claim": "wav_16khz",
        "measured_audio_format_status": (
            "card_16khz_claim_confirmed_by_full_row_ledger"
            if expected_sample_rate_counts == {16000: expected_rows}
            else "card_16khz_claim_contradicted_by_full_row_ledger"
        ),
        "measured_rows_outside_16khz": expected_rows - expected_sample_rate_counts.get(16000, 0),
        "measured_stereo_rows": expected_channel_counts.get(2, 0),
        "measured_audio_rows": expected_rows,
        "measured_audio_hours": expected_hours,
        "measured_unique_encoded_audio_rows": expected_rows,
        "measured_unique_pcm_audio_rows": expected_rows,
        "measured_sample_rate_counts": full_ledger["sample_rate_counts"],
        "measured_channel_counts": full_ledger["channel_counts"],
        "local_catalog_exact_text_overlap_rows": expected_text_overlap_rows,
        "historical_locally_fresh_text_estimate_hours": expected_locally_fresh_text_hours,
        "historical_reference_scope_rows": expected_reference_rows,
        "historical_reference_scope_pcm_overlap_rows": 0,
        "historical_reference_scope_pcm_nonoverlap_hours": expected_hours,
        "historical_reference_scope_status": "no_exact_pcm_overlap_in_limited_historical_scope",
        "quality_risk_rows": expected_risk_rows,
        "quality_risk_hours": expected_risk_hours,
        "quality_risk_flags": expected_risk_flag_counts,
        "listening_rows": expected_listening_rows,
        "listening_hours": expected_listening_hours,
        "listening_status": "all_sampled_rows_unlabeled",
        "triage_decision": decision["decision"],
        "candidate_audio_hours": 0.0,
        "prior_disjoint_additive_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "discovery": str(discovery_path.resolve()),
        "discovery_sha256": sha256_file(discovery_path),
        "repository_info": str(repository_info_path.resolve()),
        "repository_info_sha256": sha256_file(repository_info_path),
        "retrieval_summary": str(retrieval_summary_path.resolve()),
        "retrieval_summary_sha256": sha256_file(retrieval_summary_path),
        "source_card": str(source_card_path.resolve()),
        "historical_provenance": str(provenance_path.resolve()),
        "historical_provenance_sha256": sha256_file(provenance_path),
        "full_audio_audit": str(full_audio_audit_path.resolve()),
        "full_audio_audit_sha256": sha256_file(full_audio_audit_path),
        "full_audio_rows": str(full_audio_rows_path.resolve()),
        "full_audio_rows_sha256": sha256_file(full_audio_rows_path),
        "quality_audit": str(quality_audit_path.resolve()),
        "quality_audit_sha256": sha256_file(quality_audit_path),
        "quality_rows": str(quality_rows_path.resolve()),
        "quality_rows_sha256": sha256_file(quality_rows_path),
        "cross_corpus_audit": str(cross_corpus_path.resolve()),
        "cross_corpus_audit_sha256": sha256_file(cross_corpus_path),
        "listening_pack": str(listening_pack_path.resolve()),
        "listening_pack_sha256": sha256_file(listening_pack_path),
        "listening_labels": str(listening_labels_path.resolve()),
        "listening_labels_sha256": sha256_file(listening_labels_path),
        "triage": str(triage_path.resolve()),
        "triage_sha256": sha256_file(triage_path),
        "counting_rule": (
            "The exact-revision full embedded-audio ledger is measured and internally unique, "
            "but its text field is documented as an English translation rather than a Nepali "
            "verbatim transcript. The repository license tag does not establish the original "
            "recording rights chain. The cross-corpus comparison covers only a historical "
            "reference scope, all listening "
            "rows are unlabeled, and speaker provenance and final packaging are absent."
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
    parser.add_argument("--provenance", type=Path, required=True)
    parser.add_argument("--full-audio-audit", type=Path, required=True)
    parser.add_argument("--full-audio-rows", type=Path, required=True)
    parser.add_argument("--quality-audit", type=Path, required=True)
    parser.add_argument("--quality-rows", type=Path, required=True)
    parser.add_argument("--cross-corpus-audit", type=Path, required=True)
    parser.add_argument("--listening-pack", type=Path, required=True)
    parser.add_argument("--listening-labels", type=Path, required=True)
    parser.add_argument("--triage", type=Path, required=True)
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--expected-license", required=True)
    parser.add_argument("--expected-rows", type=int, required=True)
    parser.add_argument("--expected-payload-shards", type=int, required=True)
    parser.add_argument("--expected-payload-bytes", type=int, required=True)
    parser.add_argument("--expected-hours", type=float, required=True)
    parser.add_argument("--expected-risk-rows", type=int, required=True)
    parser.add_argument("--expected-risk-hours", type=float, required=True)
    parser.add_argument("--expected-listening-rows", type=int, required=True)
    parser.add_argument("--expected-listening-hours", type=float, required=True)
    parser.add_argument("--expected-reference-rows", type=int, required=True)
    parser.add_argument(
        "--expected-sample-rate-counts",
        type=lambda value: parse_int_counter(value, "expected sample-rate counts"),
        default=EXPECTED_SAMPLE_RATE_COUNTS,
    )
    parser.add_argument(
        "--expected-channel-counts",
        type=lambda value: parse_int_counter(value, "expected channel counts"),
        default=EXPECTED_CHANNEL_COUNTS,
    )
    parser.add_argument(
        "--expected-risk-flag-counts",
        type=lambda value: parse_string_counter(value, "expected risk-flag counts"),
        default=EXPECTED_RISK_FLAG_COUNTS,
    )
    parser.add_argument("--expected-text-overlap-rows", type=int, default=0)
    parser.add_argument("--expected-locally-fresh-text-hours", type=float)
    parser.add_argument("--expected-listening-target-rows", type=int)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(
        args.discovery,
        args.repository_info,
        args.retrieval_summary,
        args.source_card,
        args.provenance,
        args.full_audio_audit,
        args.full_audio_rows,
        args.quality_audit,
        args.quality_rows,
        args.cross_corpus_audit,
        args.listening_pack,
        args.listening_labels,
        args.triage,
        args.repo_id,
        args.revision,
        args.expected_license,
        args.expected_rows,
        args.expected_payload_shards,
        args.expected_payload_bytes,
        args.expected_hours,
        args.expected_risk_rows,
        args.expected_risk_hours,
        args.expected_listening_rows,
        args.expected_listening_hours,
        args.expected_reference_rows,
        args.output,
        args.expected_sample_rate_counts,
        args.expected_channel_counts,
        args.expected_risk_flag_counts,
        args.expected_text_overlap_rows,
        args.expected_locally_fresh_text_hours,
        args.expected_listening_target_rows,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
