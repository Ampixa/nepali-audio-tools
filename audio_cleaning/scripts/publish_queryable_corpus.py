#!/usr/bin/env python3
"""Publish pinned queryable segment and speaker indexes with strict contracts."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq


PUBLISHER_VERSION = "queryable_corpus_publisher_v3"
CONTRACT_VERSION = "queryable_v2"
RIGHTS_STATUSES = {
    "redistributable",
    "research_only",
    "permission_required",
    "unknown_do_not_train",
}
ACCEPTANCE_STATUSES = {"machine_gated", "human_reviewed", "final_accepted", "asr_only"}
REVIEW_STATUSES = {"not_reviewed", "human_pass", "human_reject"}
CONTRACT_FIELDS = [
    ("source_url", pa.string()),
    ("channel_id", pa.string()),
    ("video_id", pa.string()),
    ("retrieval_id", pa.string()),
    ("retrieved_at", pa.string()),
    ("transcript_source", pa.string()),
    ("transcript_language", pa.string()),
    ("transcript_status", pa.string()),
    ("speaker_identity_quality", pa.string()),
    ("audio_resolved_available", pa.bool_()),
    ("audio_resolved_ref", pa.string()),
    ("sample_rate", pa.int32()),
    ("channels", pa.int32()),
    ("audio_fingerprint", pa.string()),
    ("license", pa.string()),
    ("rights_status", pa.string()),
    ("rights_evidence_url", pa.string()),
    ("quality_cleanliness", pa.string()),
    ("quality_snr_proxy_db", pa.float64()),
    ("quality_music_score", pa.float64()),
    ("noise_score", pa.float64()),
    ("clipping_fraction", pa.float64()),
    ("silence_fraction", pa.float64()),
    ("pipeline_version", pa.string()),
    ("source_manifest_revision", pa.string()),
    ("review_status", pa.string()),
    ("acceptance_status", pa.string()),
    ("final_accepted", pa.bool_()),
    ("contract_version", pa.string()),
    ("contract_complete", pa.bool_()),
    ("contract_missing_fields", pa.string()),
    ("source_policy_revision", pa.string()),
    ("publisher_version", pa.string()),
    ("published_at", pa.string()),
]
BASE_INPUT_KEYS = {
    "source",
    "tier",
    "who_quality",
    "audio_available",
    "audio_ref",
    "text",
    "duration_sec",
    "speaker_global_id",
    "cleanliness",
    "snr_proxy_db",
    "music_score",
}
CONTRACT_INPUT_KEYS = {
    "source_url",
    "channel_id",
    "video_id",
    "retrieval_id",
    "retrieved_at",
    "transcript_source",
    "transcript_language",
    "transcript_status",
    "speaker_identity_quality",
    "audio_resolved_available",
    "audio_resolved_ref",
    "sample_rate",
    "channels",
    "audio_fingerprint",
    "license",
    "rights_status",
    "rights_evidence_url",
    "quality_cleanliness",
    "quality_snr_proxy_db",
    "quality_music_score",
    "noise_score",
    "clipping_fraction",
    "silence_fraction",
    "pipeline_version",
    "source_manifest_revision",
    "review_status",
    "acceptance_status",
}
ADDITION_REQUIRED_KEYS = {"id"} | BASE_INPUT_KEYS | CONTRACT_INPUT_KEYS
ENRICHMENT_REQUIRED_KEYS = {"id"} | CONTRACT_INPUT_KEYS
QUALITY_FIELDS = (
    "quality_snr_proxy_db",
    "quality_music_score",
    "noise_score",
    "clipping_fraction",
    "silence_fraction",
)
FINAL_QUALITY_POLICY_VERSION = "tts_final_quality_v1"
FINAL_QUALITY_POLICY = {
    "required_cleanliness": "clean",
    "minimum_snr_proxy_db": 10.0,
    "maximum_music_score_exclusive": 0.5,
    "maximum_noise_score_exclusive": 0.5,
    "maximum_clipping_fraction_inclusive": 0.001,
    "maximum_silence_fraction_inclusive": 0.60,
}
GENERATED_CONTRACT_VALUES = {
    "contract_version",
    "contract_complete",
    "contract_missing_fields",
    "source_policy_revision",
    "publisher_version",
    "published_at",
    "final_accepted",
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_hash(path: Path, expected: str) -> str:
    actual = sha256_file(path)
    if actual != expected:
        raise ValueError(f"sha256 mismatch for {path}: expected {expected}, got {actual}")
    return actual


def read_policy(path: Path) -> tuple[dict[str, dict[str, Any]], str, str]:
    data = json.loads(path.read_text(encoding="utf-8"))
    policies = data.get("sources") or {}
    if not policies:
        raise ValueError("source policy has no sources")
    for source, policy in policies.items():
        rights = policy.get("rights_status")
        if rights not in RIGHTS_STATUSES:
            raise ValueError(f"invalid rights status for {source}: {rights}")
        if rights in {"redistributable", "research_only"}:
            if not policy.get("license") or not policy.get("rights_evidence_url"):
                raise ValueError(f"{source} needs license and evidence for rights status {rights}")
    return policies, str(data.get("version") or "unversioned"), sha256_file(path)


def read_rows(paths: list[Path]) -> list[dict[str, Any]]:
    rows = []
    for path in paths:
        if path.suffix.lower() == ".parquet":
            rows.extend(pq.read_table(path).to_pylist())
            continue
        with path.open(encoding="utf-8") as f:
            for line_number, line in enumerate(f, 1):
                if not line.strip():
                    continue
                value = json.loads(line)
                if not isinstance(value, dict):
                    raise ValueError(f"{path}:{line_number}: expected a JSON object")
                rows.append(value)
    return rows


def require_text(row: dict[str, Any], key: str, row_id: str, row_kind: str) -> str:
    value = str(row.get(key) or "").strip()
    if not value:
        raise ValueError(f"{row_kind} {row_id} has empty {key}")
    return value


def validate_final_quality(row: dict[str, Any], row_id: str, row_kind: str) -> None:
    cleanliness = str(row.get("quality_cleanliness") or "").strip()
    if cleanliness != FINAL_QUALITY_POLICY["required_cleanliness"]:
        raise ValueError(
            f"final {row_kind} {row_id} has disallowed quality cleanliness: {cleanliness}"
        )
    values = {field: float(row[field]) for field in QUALITY_FIELDS}
    if values["quality_snr_proxy_db"] < FINAL_QUALITY_POLICY["minimum_snr_proxy_db"]:
        raise ValueError(f"final {row_kind} {row_id} is below the minimum SNR proxy")
    if (
        values["quality_music_score"]
        >= FINAL_QUALITY_POLICY["maximum_music_score_exclusive"]
    ):
        raise ValueError(f"final {row_kind} {row_id} exceeds the music-score ceiling")
    if values["noise_score"] >= FINAL_QUALITY_POLICY["maximum_noise_score_exclusive"]:
        raise ValueError(f"final {row_kind} {row_id} exceeds the noise-score ceiling")
    if (
        values["clipping_fraction"]
        > FINAL_QUALITY_POLICY["maximum_clipping_fraction_inclusive"]
    ):
        raise ValueError(f"final {row_kind} {row_id} exceeds the clipping ceiling")
    if (
        values["silence_fraction"]
        > FINAL_QUALITY_POLICY["maximum_silence_fraction_inclusive"]
    ):
        raise ValueError(f"final {row_kind} {row_id} exceeds the silence ceiling")


def validate_contract_row(
    row: dict[str, Any],
    policies: dict[str, dict[str, Any]],
    used_final_fingerprints: set[str],
    row_kind: str,
) -> None:
    row_id = require_text(row, "id", "<unknown>", row_kind)
    source = require_text(row, "source", row_id, row_kind)
    if source not in policies:
        raise ValueError(f"{row_kind} {row_id} has no source policy: {source}")
    tier = require_text(row, "tier", row_id, row_kind)
    if tier not in {"clean_tts", "asr"}:
        raise ValueError(f"{row_kind} {row_id} has invalid tier: {tier}")
    require_text(row, "who_quality", row_id, row_kind)
    require_text(row, "audio_ref", row_id, row_kind)
    require_text(row, "text", row_id, row_kind)
    for key in (
        "source_url",
        "channel_id",
        "video_id",
        "retrieval_id",
        "retrieved_at",
        "transcript_source",
        "transcript_language",
        "transcript_status",
        "speaker_identity_quality",
        "quality_cleanliness",
        "pipeline_version",
        "source_manifest_revision",
        "review_status",
    ):
        require_text(row, key, row_id, row_kind)

    try:
        duration_sec = float(row.get("duration_sec"))
    except (TypeError, ValueError):
        duration_sec = 0.0
    if not math.isfinite(duration_sec) or duration_sec <= 0:
        raise ValueError(f"{row_kind} {row_id} has non-positive duration")
    if not isinstance(row.get("audio_available"), bool):
        raise ValueError(f"{row_kind} {row_id} audio_available must be boolean")
    if not isinstance(row.get("audio_resolved_available"), bool):
        raise ValueError(f"{row_kind} {row_id} audio_resolved_available must be boolean")
    if row_kind == "addition":
        if row["audio_available"] != row["audio_resolved_available"]:
            raise ValueError(f"addition {row_id} has inconsistent audio availability")
        if str(row.get("audio_ref") or "") != str(row.get("audio_resolved_ref") or ""):
            raise ValueError(f"addition {row_id} has inconsistent audio references")

    rights = require_text(row, "rights_status", row_id, row_kind)
    if rights not in RIGHTS_STATUSES:
        raise ValueError(f"{row_kind} {row_id} has invalid rights status: {rights}")
    policy = policies[source]
    if rights != policy.get("rights_status"):
        raise ValueError(f"{row_kind} {row_id} rights do not match source policy for {source}")
    for key in ("license", "rights_evidence_url"):
        expected = policy.get(key) or None
        actual = row.get(key) or None
        if actual != expected:
            raise ValueError(f"{row_kind} {row_id} {key} does not match source policy for {source}")

    acceptance = require_text(row, "acceptance_status", row_id, row_kind)
    if acceptance not in ACCEPTANCE_STATUSES:
        raise ValueError(f"{row_kind} {row_id} has invalid acceptance status: {acceptance}")
    if acceptance == "asr_only" and tier != "asr":
        raise ValueError(f"{row_kind} {row_id} has asr_only acceptance outside the ASR tier")
    if tier == "asr" and acceptance == "final_accepted":
        raise ValueError(f"final {row_kind} {row_id} must be clean_tts")
    review_status = require_text(row, "review_status", row_id, row_kind)
    if review_status not in REVIEW_STATUSES:
        raise ValueError(f"{row_kind} {row_id} has invalid review status: {review_status}")
    if acceptance == "human_reviewed" and review_status not in {"human_pass", "human_reject"}:
        raise ValueError(f"human-reviewed {row_kind} {row_id} lacks a human review result")
    if tier == "clean_tts":
        require_text(row, "speaker_global_id", row_id, row_kind)
        for key in QUALITY_FIELDS:
            try:
                value = float(row.get(key))
            except (TypeError, ValueError):
                value = math.nan
            if not math.isfinite(value):
                raise ValueError(f"clean-TTS {row_kind} {row_id} has invalid {key}")
    if row["audio_resolved_available"]:
        require_text(row, "audio_resolved_ref", row_id, row_kind)
        require_text(row, "audio_fingerprint", row_id, row_kind)
        try:
            sample_rate = int(row.get("sample_rate") or 0)
            channels = int(row.get("channels") or 0)
        except (TypeError, ValueError):
            sample_rate = 0
            channels = 0
        if sample_rate <= 0:
            raise ValueError(f"{row_kind} {row_id} has invalid sample_rate")
        if channels <= 0:
            raise ValueError(f"{row_kind} {row_id} has invalid channels")
    if acceptance == "final_accepted":
        if tier != "clean_tts" or not row["audio_resolved_available"]:
            raise ValueError(f"final {row_kind} {row_id} must be clean_tts with available audio")
        if rights not in {"redistributable", "research_only"}:
            raise ValueError(f"final {row_kind} {row_id} has blocked rights status: {rights}")
        require_text(row, "license", row_id, row_kind)
        require_text(row, "rights_evidence_url", row_id, row_kind)
        if review_status != "human_pass":
            raise ValueError(f"final {row_kind} {row_id} lacks human_pass review")
        validate_final_quality(row, row_id, row_kind)
        fingerprint = require_text(row, "audio_fingerprint", row_id, row_kind)
        if fingerprint in used_final_fingerprints:
            raise ValueError(f"final {row_kind} {row_id} has duplicate audio fingerprint")
        used_final_fingerprints.add(fingerprint)


def validate_additions(
    rows: list[dict[str, Any]],
    policies: dict[str, dict[str, Any]],
    base_ids: set[str],
    used_final_fingerprints: set[str],
) -> None:
    seen_ids: set[str] = set()
    for row in rows:
        row_id = require_text(row, "id", "<unknown>", "addition")
        missing = sorted(ADDITION_REQUIRED_KEYS - row.keys())
        if missing:
            raise ValueError(f"addition {row_id} is missing contract keys: {missing}")
        if row_id in seen_ids or row_id in base_ids:
            raise ValueError(f"addition id collision: {row_id}")
        seen_ids.add(row_id)
        validate_contract_row(row, policies, used_final_fingerprints, "addition")


def validate_enrichments(
    rows: list[dict[str, Any]],
    base: pa.Table,
    policies: dict[str, dict[str, Any]],
    used_final_fingerprints: set[str],
) -> list[dict[str, Any]]:
    if not rows:
        return []
    seen_ids: set[str] = set()
    ids: list[str] = []
    for row in rows:
        row_id = require_text(row, "id", "<unknown>", "enrichment")
        missing = sorted(ENRICHMENT_REQUIRED_KEYS - row.keys())
        if missing:
            raise ValueError(f"enrichment {row_id} is missing contract keys: {missing}")
        if row_id in seen_ids:
            raise ValueError(f"duplicate enrichment id: {row_id}")
        seen_ids.add(row_id)
        ids.append(row_id)

    base_id_values = base["id"].combine_chunks()
    positions = pc.index_in(pa.array(ids, type=base_id_values.type), value_set=base_id_values)
    if positions.null_count:
        missing_ids = [row_id for row_id, position in zip(ids, positions.to_pylist()) if position is None]
        raise ValueError(f"enrichment IDs are absent from base: {missing_ids[:10]}")
    base_rows = base.take(positions).to_pylist()
    contract_names = {name for name, _ in CONTRACT_FIELDS} | GENERATED_CONTRACT_VALUES
    normalized: list[dict[str, Any]] = []
    for enrichment, base_row in zip(rows, base_rows):
        row_id = str(enrichment["id"])
        for key in set(base.column_names) - contract_names:
            if key in enrichment and enrichment[key] != base_row.get(key):
                raise ValueError(f"enrichment {row_id} attempts to change frozen base field {key}")
        merged = dict(base_row)
        merged.update(enrichment)
        validate_contract_row(merged, policies, used_final_fingerprints, "enrichment")
        normalized.append(merged)
    return normalized


def repeated(value: Any, length: int, data_type: pa.DataType) -> pa.Array:
    return pa.repeat(pa.scalar(value, type=data_type), length)


def policy_values(
    sources: pa.ChunkedArray,
    policies: dict[str, dict[str, Any]],
    key: str,
    data_type: pa.DataType,
) -> pa.Array:
    names = sorted(policies)
    indices = pc.index_in(sources.combine_chunks(), value_set=pa.array(names, type=pa.string()))
    if indices.null_count:
        unknown = sorted(set(sources.to_pylist()) - set(names))
        raise ValueError(f"source policy missing base sources: {unknown}")
    values = pa.array([policies[name].get(key) for name in names], type=data_type)
    return pc.take(values, indices)


def append_legacy_contract(
    base: pa.Table,
    policies: dict[str, dict[str, Any]],
    base_sha256: str,
    policy_revision: str,
    published_at: str,
) -> pa.Table:
    length = base.num_rows
    source = base["source"]
    tier = base["tier"]
    who = base["who_quality"]
    speaker_quality = pc.take(
        pa.array(["clustered", "upstream_id", "unassigned"]),
        pc.index_in(
            who.combine_chunks(), value_set=pa.array(["real-clustered", "upstream-id", "none"])
        ),
    )
    values: dict[str, pa.Array | pa.ChunkedArray] = {
        "source_url": policy_values(source, policies, "source_url", pa.string()),
        "channel_id": pa.nulls(length, pa.string()),
        "video_id": pa.nulls(length, pa.string()),
        "retrieval_id": pa.nulls(length, pa.string()),
        "retrieved_at": pa.nulls(length, pa.string()),
        "transcript_source": repeated("legacy_unspecified", length, pa.string()),
        "transcript_language": repeated("ne", length, pa.string()),
        "transcript_status": repeated("legacy_present_unverified", length, pa.string()),
        "speaker_identity_quality": speaker_quality,
        "audio_resolved_available": base["audio_available"].combine_chunks(),
        "audio_resolved_ref": pc.cast(base["audio_ref"].combine_chunks(), pa.string()),
        "sample_rate": pa.nulls(length, pa.int32()),
        "channels": pa.nulls(length, pa.int32()),
        "audio_fingerprint": pa.nulls(length, pa.string()),
        "license": policy_values(source, policies, "license", pa.string()),
        "rights_status": policy_values(source, policies, "rights_status", pa.string()),
        "rights_evidence_url": policy_values(source, policies, "rights_evidence_url", pa.string()),
        "quality_cleanliness": pc.cast(base["cleanliness"].combine_chunks(), pa.string()),
        "quality_snr_proxy_db": base["snr_proxy_db"].combine_chunks(),
        "quality_music_score": base["music_score"].combine_chunks(),
        "noise_score": pa.nulls(length, pa.float64()),
        "clipping_fraction": pa.nulls(length, pa.float64()),
        "silence_fraction": pa.nulls(length, pa.float64()),
        "pipeline_version": repeated("legacy_v6", length, pa.string()),
        "source_manifest_revision": repeated(f"sha256:{base_sha256}", length, pa.string()),
        "review_status": repeated("not_reviewed", length, pa.string()),
        "acceptance_status": pc.if_else(
            pc.equal(tier, "asr"),
            repeated("asr_only", length, pa.string()),
            repeated("machine_gated", length, pa.string()),
        ),
        "final_accepted": repeated(False, length, pa.bool_()),
        "contract_version": repeated("legacy_v6", length, pa.string()),
        "contract_complete": repeated(False, length, pa.bool_()),
        "contract_missing_fields": repeated(
            "retrieval_lineage,audio_fingerprint,resolved_audio,channels,quality_contract,human_review",
            length,
            pa.string(),
        ),
        "source_policy_revision": repeated(policy_revision, length, pa.string()),
        "publisher_version": repeated(PUBLISHER_VERSION, length, pa.string()),
        "published_at": repeated(published_at, length, pa.string()),
    }
    for name, data_type in CONTRACT_FIELDS:
        if name in base.column_names:
            continue
        base = base.append_column(pa.field(name, data_type), values[name])
    return base


def normalize_contract_rows(
    rows: list[dict[str, Any]], policy_revision: str, published_at: str
) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for row in rows:
        value = dict(row)
        value.update(
            {
                "final_accepted": row["acceptance_status"] == "final_accepted",
                "contract_version": CONTRACT_VERSION,
                "contract_complete": True,
                "contract_missing_fields": "",
                "source_policy_revision": policy_revision,
                "publisher_version": PUBLISHER_VERSION,
                "published_at": published_at,
            }
        )
        normalized.append(value)
    return normalized


def additions_table(
    rows: list[dict[str, Any]],
    schema: pa.Schema,
    policy_revision: str,
    published_at: str,
) -> pa.Table:
    normalized = normalize_contract_rows(rows, policy_revision, published_at)
    arrays = []
    for field in schema:
        arrays.append(pa.array([row.get(field.name) for row in normalized], type=field.type))
    return pa.Table.from_arrays(arrays, schema=schema)


def apply_enrichments(
    segments: pa.Table,
    rows: list[dict[str, Any]],
    policy_revision: str,
    published_at: str,
) -> pa.Table:
    if not rows:
        return segments
    normalized = normalize_contract_rows(rows, policy_revision, published_at)
    row_ids = pa.array([row["id"] for row in normalized], type=segments["id"].type)
    positions = pc.index_in(segments["id"].combine_chunks(), value_set=row_ids)
    present = pc.is_valid(positions)
    safe_positions = pc.fill_null(positions, 0)
    for name, data_type in CONTRACT_FIELDS:
        replacements = pa.array([row.get(name) for row in normalized], type=data_type)
        values = pc.if_else(
            present,
            pc.take(replacements, safe_positions),
            segments[name].combine_chunks(),
        )
        column_index = segments.schema.get_field_index(name)
        segments = segments.set_column(column_index, pa.field(name, data_type), values)
    return segments


def load_reference_fingerprints(paths: list[Path]) -> set[str]:
    values: set[str] = set()
    for path in paths:
        with path.open(encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                try:
                    value = json.loads(line)
                except json.JSONDecodeError:
                    value = line.strip()
                if isinstance(value, dict):
                    value = value.get("audio_fingerprint") or value.get("audio_sha256")
                if value:
                    values.add(str(value))
    return values


def update_speakers(base: pa.Table, additions: list[dict[str, Any]]) -> pa.Table:
    rows = base.to_pylist()
    by_id = {str(row["speaker_global_id"]): row for row in rows}
    delta: dict[str, dict[str, Any]] = {}
    for row in additions:
        speaker_id = str(row.get("speaker_global_id") or "").strip()
        if not speaker_id:
            continue
        item = delta.setdefault(
            speaker_id,
            {
                "hours": 0.0,
                "n_segs": 0,
                "tier": row.get("tier"),
                "source": row.get("source"),
                "who_quality": row.get("who_quality"),
                "gender": row.get("gender"),
                "genre": row.get("genre"),
            },
        )
        for key in ("tier", "source", "who_quality"):
            if item[key] != row.get(key):
                raise ValueError(f"speaker {speaker_id} has inconsistent {key} across additions")
        item["hours"] += float(row.get("duration_sec") or 0.0) / 3600.0
        item["n_segs"] += 1

    new_rows: list[dict[str, Any]] = []
    for speaker_id, item in delta.items():
        if speaker_id in by_id:
            row = by_id[speaker_id]
            row["total_hours"] = float(row.get("total_hours") or 0.0) + item["hours"]
            row["n_segs"] = int(row.get("n_segs") or 0) + item["n_segs"]
            if not row.get("gender") and item.get("gender"):
                row["gender"] = item["gender"]
        else:
            row = {name: None for name in base.column_names}
            row.update(
                {
                    "speaker_global_id": speaker_id,
                    "tier": item["tier"],
                    "source": item["source"],
                    "who_quality": item["who_quality"],
                    "gender": item["gender"],
                    "total_hours": item["hours"],
                    "n_segs": item["n_segs"],
                    "genre": item["genre"],
                }
            )
            new_rows.append(row)
            by_id[speaker_id] = row
    rows.extend(sorted(new_rows, key=lambda row: str(row.get("speaker_global_id") or "")))
    if len(rows) != len({str(row["speaker_global_id"]) for row in rows}):
        raise ValueError("speaker index contains duplicate speaker_global_id values")
    return pa.Table.from_pylist(rows, schema=base.schema)


def append_final_speaker_accounting(speakers: pa.Table, segments: pa.Table) -> pa.Table:
    final_segments = segments.filter(segments["final_accepted"])
    accepted: dict[str, tuple[float, int]] = {}
    if final_segments.num_rows:
        grouped = final_segments.group_by("speaker_global_id").aggregate(
            [("duration_sec", "sum"), ("id", "count")]
        )
        accepted = {
            str(row["speaker_global_id"]): (
                float(row["duration_sec_sum"] or 0.0) / 3600.0,
                int(row["id_count"] or 0),
            )
            for row in grouped.to_pylist()
        }
    speaker_ids = [str(value) for value in speakers["speaker_global_id"].to_pylist()]
    missing_speaker_ids = sorted(set(accepted) - set(speaker_ids))
    if missing_speaker_ids:
        raise ValueError(
            "final segments reference speaker IDs absent from the speaker index: "
            f"{missing_speaker_ids[:10]}"
        )
    final_hours = pa.array([accepted.get(value, (0.0, 0))[0] for value in speaker_ids], pa.float64())
    final_segments_count = pa.array(
        [accepted.get(value, (0.0, 0))[1] for value in speaker_ids], pa.int64()
    )
    fields = (
        ("final_accepted_hours", final_hours),
        ("final_accepted_segments", final_segments_count),
    )
    for name, values in fields:
        column_index = speakers.schema.get_field_index(name)
        if column_index == -1:
            speakers = speakers.append_column(name, values)
        else:
            speakers = speakers.set_column(column_index, name, values)
    return speakers


def speaker_depth_summary(
    speaker_rows: list[dict[str, Any]], hours_field: str, prefix: str = ""
) -> dict[str, int]:
    result: dict[str, int] = {}
    for threshold in (10, 20, 50):
        result[f"{prefix}speakers_ge_{threshold}h"] = sum(
            float(row.get(hours_field) or 0.0) >= threshold for row in speaker_rows
        )
        result[f"{prefix}female_speakers_ge_{threshold}h"] = sum(
            str(row.get("gender") or "").upper() == "F"
            and float(row.get(hours_field) or 0.0) >= threshold
            for row in speaker_rows
        )
    return result


def grouped_hours(table: pa.Table, field: str) -> list[dict[str, Any]]:
    grouped = table.group_by(field).aggregate([("duration_sec", "sum"), ("id", "count")])
    rows = []
    for row in grouped.to_pylist():
        rows.append(
            {
                field: row[field],
                "rows": row["id_count"],
                "hours": round(float(row["duration_sec_sum"] or 0.0) / 3600.0, 6),
            }
        )
    return sorted(rows, key=lambda row: str(row[field]))


def write_parquet_atomic(table: pa.Table, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    pq.write_table(table, temp, compression="zstd")
    temp.replace(path)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-segments", type=Path, required=True)
    parser.add_argument("--base-segments-sha256", required=True)
    parser.add_argument("--base-speakers", type=Path, required=True)
    parser.add_argument("--base-speakers-sha256", required=True)
    parser.add_argument("--source-policy", type=Path, required=True)
    parser.add_argument("--enrichment", type=Path, action="append", default=[])
    parser.add_argument("--addition", type=Path, action="append", default=[])
    parser.add_argument("--reference-audio-fingerprints", type=Path, action="append", default=[])
    parser.add_argument("--out-segments", type=Path, required=True)
    parser.add_argument("--out-speakers", type=Path, required=True)
    parser.add_argument("--summary", type=Path, required=True)
    args = parser.parse_args()

    base_segments_sha = verify_hash(args.base_segments, args.base_segments_sha256)
    base_speakers_sha = verify_hash(args.base_speakers, args.base_speakers_sha256)
    policies, policy_version, policy_sha = read_policy(args.source_policy)
    published_at = datetime.now(timezone.utc).isoformat()

    base = pq.read_table(args.base_segments)
    if pc.count_distinct(base["id"]).as_py() != base.num_rows:
        raise ValueError("base segments contain duplicate IDs")
    base_sources = set(base["source"].to_pylist())
    if missing_policy := sorted(base_sources - set(policies)):
        raise ValueError(f"source policy missing base sources: {missing_policy}")
    enrichment_rows = read_rows(args.enrichment)
    addition_rows = read_rows(args.addition)
    base_ids = set(str(value) for value in base["id"].to_pylist()) if addition_rows else set()
    used_final_fingerprints = load_reference_fingerprints(args.reference_audio_fingerprints)
    if {"final_accepted", "audio_fingerprint"}.issubset(base.column_names):
        existing_final = pc.filter(base["audio_fingerprint"], base["final_accepted"]).to_pylist()
        used_final_fingerprints.update(str(value) for value in existing_final if value)
    normalized_enrichments = validate_enrichments(
        enrichment_rows, base, policies, used_final_fingerprints
    )
    validate_additions(addition_rows, policies, base_ids, used_final_fingerprints)

    segments = append_legacy_contract(base, policies, base_segments_sha, policy_sha, published_at)
    segments = apply_enrichments(
        segments, normalized_enrichments, policy_sha, published_at
    )
    if addition_rows:
        additions = additions_table(addition_rows, segments.schema, policy_sha, published_at)
        segments = pa.concat_tables([segments, additions])
    if pc.count_distinct(segments["id"]).as_py() != segments.num_rows:
        raise ValueError("published segments contain duplicate IDs")

    base_speakers = pq.read_table(args.base_speakers)
    speakers = update_speakers(base_speakers, addition_rows)
    speakers = append_final_speaker_accounting(speakers, segments)
    write_parquet_atomic(segments, args.out_segments)
    write_parquet_atomic(speakers, args.out_speakers)

    total_seconds = float(pc.sum(segments["duration_sec"]).as_py() or 0.0)
    final_seconds = float(
        pc.sum(pc.filter(segments["duration_sec"], segments["final_accepted"])).as_py() or 0.0
    )
    contract_complete = int(pc.sum(pc.cast(segments["contract_complete"], pa.int64())).as_py() or 0)
    speaker_rows = speakers.to_pylist()
    summary = {
        "status": "complete",
        "publisher_version": PUBLISHER_VERSION,
        "final_quality_policy_version": FINAL_QUALITY_POLICY_VERSION,
        "final_quality_policy": FINAL_QUALITY_POLICY,
        "published_at": published_at,
        "source_policy_version": policy_version,
        "source_policy_sha256": policy_sha,
        "base_segments": str(args.base_segments.resolve()),
        "base_segments_sha256": base_segments_sha,
        "base_speakers": str(args.base_speakers.resolve()),
        "base_speakers_sha256": base_speakers_sha,
        "enrichment_manifests": [
            {"path": str(path.resolve()), "sha256": sha256_file(path)} for path in args.enrichment
        ],
        "addition_manifests": [
            {"path": str(path.resolve()), "sha256": sha256_file(path)} for path in args.addition
        ],
        "reference_audio_fingerprint_files": [str(path.resolve()) for path in args.reference_audio_fingerprints],
        "base_rows": base.num_rows,
        "enriched_rows": len(normalized_enrichments),
        "addition_rows": len(addition_rows),
        "published_rows": segments.num_rows,
        "published_hours": round(total_seconds / 3600.0, 6),
        "final_accepted_hours": round(final_seconds / 3600.0, 6),
        "unique_ids": int(pc.count_distinct(segments["id"]).as_py()),
        "contract_complete_rows": contract_complete,
        "legacy_contract_incomplete_rows": segments.num_rows - contract_complete,
        "by_source": grouped_hours(segments, "source"),
        "by_tier": grouped_hours(segments, "tier"),
        "by_rights_status": grouped_hours(segments, "rights_status"),
        "by_acceptance_status": grouped_hours(segments, "acceptance_status"),
        "speaker_rows": len(speaker_rows),
        "out_segments": str(args.out_segments.resolve()),
        "out_segments_sha256": sha256_file(args.out_segments),
        "out_speakers": str(args.out_speakers.resolve()),
        "out_speakers_sha256": sha256_file(args.out_speakers),
        "validations": {
            "pinned_inputs": True,
            "unique_segment_ids": True,
            "unique_speaker_ids": True,
            "final_speaker_ids_resolved": True,
            "enrichment_contracts_complete": True,
            "addition_contracts_complete": True,
            "final_contract_rights_allowed": True,
            "final_contract_quality_policy_enforced": True,
            "final_contract_audio_fingerprints_unique": True,
        },
        "counting_rule": "Only final_accepted_hours count toward the active program target.",
    }
    summary.update(speaker_depth_summary(speaker_rows, "final_accepted_hours"))
    summary.update(speaker_depth_summary(speaker_rows, "total_hours", "all_corpus_"))
    args.summary.parent.mkdir(parents=True, exist_ok=True)
    args.summary.write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
