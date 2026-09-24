#!/usr/bin/env python3
"""Audit a cardless sharded HF manifest that contains reference-only audio rows."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any


AUDIT_VERSION = "hf_cardless_sharded_reference_manifest_audit_v1"
EXPECTED_COLUMNS = ["audio", "text", "text_description"]
SHARD_PATTERN = re.compile(r"data/train/data_(\d{5})\.parquet")
TRANSIENT_PATH_PATTERN = re.compile(r"/content/tmp[^/]+/\d{6}\.wav")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_values(values: list[Any]) -> str:
    encoded = json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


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


def load_line_index(path: Path) -> list[tuple[str, str]]:
    rows = []
    seen = set()
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        key, separator, text = line.partition("\t")
        if not separator or not key.strip() or not text.strip():
            raise ValueError(f"{path}:{line_number}: malformed canonical line-index row")
        if key in seen:
            raise ValueError(f"{path}:{line_number}: duplicate canonical line-index ID")
        seen.add(key)
        rows.append((key, text))
    if not rows:
        raise ValueError("canonical line index is empty")
    return rows


def normalize_text(value: str) -> str:
    return " ".join(value.split())


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def validate_readme_absence(path: Path, repo_id: str, revision: str) -> None:
    job = load_json(path)
    if job.get("status") != "failed" or "HTTP Error 404" not in str(job.get("error") or ""):
        raise ValueError("README retrieval does not record a 404")
    if job.get("repo_id") != repo_id or job.get("revision") != revision:
        raise ValueError("README retrieval identity mismatch")
    if job.get("source_path") != "README.md":
        raise ValueError("README retrieval source path mismatch")
    if job.get("credential_mode") != "public_unauthenticated":
        raise ValueError("README retrieval was not public unauthenticated")
    if job.get("credential_value_recorded") is not False:
        raise ValueError("README retrieval records a credential value")


def audit(
    discovery_path: Path,
    repository_info_path: Path,
    readme_job_path: Path,
    retrieval_summary_paths: list[Path],
    parquet_paths: list[Path],
    canonical_line_index_path: Path,
    repo_id: str,
    revision: str,
    expected_shards: int,
    expected_rows: int,
    expected_descriptions: int,
    output: Path,
) -> dict[str, Any]:
    import pyarrow as pa
    import pyarrow.parquet as pq

    if min(expected_shards, expected_rows, expected_descriptions) <= 0:
        raise ValueError("expected counts must be positive")
    if len(retrieval_summary_paths) != expected_shards or len(parquet_paths) != expected_shards:
        raise ValueError("retrieval or Parquet path count does not match expected shards")

    discovery = load_discovery_row(discovery_path, repo_id)
    if discovery.get("revision") != revision:
        raise ValueError("discovery revision mismatch")
    if discovery.get("declared_license") is not None:
        raise ValueError("discovery unexpectedly declares a license")
    repository_files = int(discovery.get("repository_files") or 0)
    repository_bytes = int(discovery.get("repository_bytes") or 0)

    repository_info = load_json(repository_info_path)
    if repository_info.get("sha") != revision:
        raise ValueError("repository metadata revision mismatch")
    if repository_info.get("private") is not False or repository_info.get("gated") is not False:
        raise ValueError("repository metadata is not public and ungated")
    tags = [str(tag) for tag in repository_info.get("tags") or []]
    if any(tag.startswith("license:") for tag in tags):
        raise ValueError("repository metadata unexpectedly declares a license")
    siblings = repository_info.get("siblings")
    if not isinstance(siblings, list) or not all(isinstance(row, dict) for row in siblings):
        raise ValueError("repository sibling metadata is malformed")
    if len(siblings) != repository_files:
        raise ValueError("repository file count does not match discovery")
    if sum(int(row.get("size") or 0) for row in siblings) != repository_bytes:
        raise ValueError("repository byte count does not match discovery")
    if any(int(row.get("size") or 0) <= 0 or not row.get("blobId") for row in siblings):
        raise ValueError("repository file metadata is incomplete")
    by_path = {str(row.get("rfilename") or ""): row for row in siblings}
    if len(by_path) != len(siblings):
        raise ValueError("repository paths are missing or duplicated")
    if "README.md" in by_path:
        raise ValueError("repository unexpectedly contains README.md")

    shard_metadata = {
        path: row for path, row in by_path.items() if SHARD_PATTERN.fullmatch(path)
    }
    expected_names = {f"data/train/data_{index:05d}.parquet" for index in range(expected_shards)}
    if set(shard_metadata) != expected_names:
        raise ValueError("repository Parquet shard paths are incomplete or noncontiguous")
    if set(by_path) != {".gitattributes", *expected_names}:
        raise ValueError("repository contains an unexpected non-shard file")
    if any(PurePosixPath(path).suffix.lower() in {".wav", ".flac", ".mp3", ".ogg"} for path in by_path):
        raise ValueError("repository unexpectedly contains an audio file")
    for path, row in shard_metadata.items():
        lfs = row.get("lfs") or {}
        if len(str(lfs.get("sha256") or "")) != 64:
            raise ValueError(f"repository shard LFS SHA-256 is missing: {path}")

    validate_readme_absence(readme_job_path, repo_id, revision)

    parquet_by_source: dict[str, Path] = {}
    retrieval_evidence = []
    for summary_path, parquet_path in zip(retrieval_summary_paths, parquet_paths):
        summary = load_json(summary_path)
        source_path = str(summary.get("source_path") or "")
        if summary.get("status") != "verified_revision_bound_retrieval":
            raise ValueError("Parquet retrieval is not verified")
        if summary.get("repo_id") != repo_id or summary.get("revision") != revision:
            raise ValueError("Parquet retrieval identity mismatch")
        if source_path not in shard_metadata or source_path in parquet_by_source:
            raise ValueError("Parquet retrieval source path is missing or duplicated")
        if summary.get("credential_mode") != "public_unauthenticated":
            raise ValueError("Parquet retrieval was not public unauthenticated")
        if summary.get("credential_value_recorded") is not False:
            raise ValueError("Parquet retrieval records a credential value")
        file_sha256 = sha256_file(parquet_path)
        metadata = shard_metadata[source_path]
        lfs = metadata.get("lfs") or {}
        if int(summary.get("bytes") or 0) != parquet_path.stat().st_size:
            raise ValueError("Parquet retrieval byte count mismatch")
        if int(metadata.get("size") or 0) != parquet_path.stat().st_size:
            raise ValueError("Parquet repository byte count mismatch")
        if summary.get("sha256") != file_sha256 or lfs.get("sha256") != file_sha256:
            raise ValueError("Parquet SHA-256 mismatch")
        etag = str((summary.get("response_headers") or {}).get("etag") or "").strip('"')
        if not etag:
            raise ValueError("Parquet response ETag is missing")
        parquet_by_source[source_path] = parquet_path
        retrieval_evidence.append(
            {
                "source_path": source_path,
                "summary_sha256": sha256_file(summary_path),
                "parquet_sha256": file_sha256,
                "bytes": parquet_path.stat().st_size,
                "etag": etag,
            }
        )
    if set(parquet_by_source) != expected_names:
        raise ValueError("retrieved Parquet shards do not cover repository shards")

    rows = []
    shard_rows: dict[str, int] = {}
    for source_path in sorted(parquet_by_source):
        table = pq.read_table(parquet_by_source[source_path])
        if table.column_names != EXPECTED_COLUMNS:
            raise ValueError("Parquet schema mismatch")
        audio_type = table.schema.field("audio").type
        if not pa.types.is_struct(audio_type) or [field.name for field in audio_type] != ["bytes", "path"]:
            raise ValueError("Parquet audio schema mismatch")
        if not pa.types.is_binary(audio_type.field("bytes").type):
            raise ValueError("Parquet audio bytes schema mismatch")
        if not pa.types.is_string(audio_type.field("path").type):
            raise ValueError("Parquet audio path schema mismatch")
        metadata = table.schema.metadata or {}
        try:
            hf_metadata = json.loads(metadata[b"huggingface"])
            sampling_rate = hf_metadata["info"]["features"]["audio"]["sampling_rate"]
        except (KeyError, TypeError, json.JSONDecodeError) as error:
            raise ValueError("Parquet Hugging Face audio metadata is malformed") from error
        if sampling_rate != 16000:
            raise ValueError("Parquet sampling rate is not 16000")
        shard_rows[source_path] = table.num_rows
        rows.extend(table.to_pylist())
    if len(rows) != expected_rows:
        raise ValueError("Parquet row count mismatch")

    paths = []
    texts = []
    descriptions = []
    for row_number, row in enumerate(rows, 1):
        audio = row.get("audio")
        if not isinstance(audio, dict):
            raise ValueError(f"Parquet row {row_number} has malformed audio metadata")
        if audio.get("bytes") is not None:
            raise ValueError(f"Parquet row {row_number} unexpectedly embeds audio bytes")
        path = audio.get("path")
        text = row.get("text")
        description = row.get("text_description")
        if not isinstance(path, str) or not path.strip():
            raise ValueError(f"Parquet row {row_number} has an empty audio path")
        if not TRANSIENT_PATH_PATTERN.fullmatch(path):
            raise ValueError(f"Parquet row {row_number} audio path is not transient")
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"Parquet row {row_number} has empty text")
        if not isinstance(description, str) or not description.strip():
            raise ValueError(f"Parquet row {row_number} has an empty text description")
        paths.append(path)
        texts.append(text)
        descriptions.append(description)
    if len(set(paths)) != expected_rows:
        raise ValueError("Parquet transient audio paths are duplicated")
    if sum(any("\u0900" <= char <= "\u097f" for char in text) for text in texts) != expected_rows:
        raise ValueError("Parquet contains text without Devanagari characters")
    description_counts = Counter(descriptions)
    if len(description_counts) != expected_descriptions:
        raise ValueError("Parquet text-description count mismatch")

    canonical_rows = load_line_index(canonical_line_index_path)
    if len(canonical_rows) != expected_rows:
        raise ValueError("canonical line-index row count mismatch")
    normalized_texts = [normalize_text(text) for text in texts]
    normalized_canonical = [normalize_text(text) for _, text in canonical_rows]
    if normalized_texts != normalized_canonical:
        raise ValueError("Parquet text sequence does not match canonical line index")

    retrieval_evidence.sort(key=lambda row: row["source_path"])
    result = {
        "status": "verified_exact_openslr43_text_mirror_no_audio_nonadditive",
        "audit_version": AUDIT_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "repo_id": repo_id,
        "revision": revision,
        "repository_files": repository_files,
        "repository_bytes": repository_bytes,
        "repository_parquet_shards": len(shard_metadata),
        "repository_parquet_bytes": sum(int(row["size"]) for row in shard_metadata.values()),
        "repository_audio_files": 0,
        "repository_audio_bytes": 0,
        "repository_license_status": "absent",
        "repository_readme_status": "verified_absent_404_and_inventory",
        "discovery": str(discovery_path.resolve()),
        "discovery_sha256": sha256_file(discovery_path),
        "repository_info": str(repository_info_path.resolve()),
        "repository_info_sha256": sha256_file(repository_info_path),
        "readme_job": str(readme_job_path.resolve()),
        "readme_job_sha256": sha256_file(readme_job_path),
        "canonical_line_index": str(canonical_line_index_path.resolve()),
        "canonical_line_index_sha256": sha256_file(canonical_line_index_path),
        "parquet_evidence_digest_sha256": sha256_values(retrieval_evidence),
        "manifest_shard_rows": shard_rows,
        "manifest_rows": len(rows),
        "manifest_columns": EXPECTED_COLUMNS,
        "manifest_sampling_rate": 16000,
        "manifest_embedded_audio_rows": 0,
        "manifest_reference_audio_path_rows": len(paths),
        "manifest_transient_audio_path_rows": len(paths),
        "manifest_unique_reference_audio_paths": len(set(paths)),
        "manifest_reference_path_digest_sha256": sha256_values(paths),
        "manifest_devanagari_rows": len(texts),
        "manifest_unique_normalized_texts": len(set(normalized_texts)),
        "manifest_text_digest_sha256": sha256_values(normalized_texts),
        "manifest_unique_text_descriptions": len(description_counts),
        "manifest_text_description_count_distribution": sorted(description_counts.values()),
        "manifest_text_description_digest_sha256": sha256_values(
            sorted(hashlib.sha256(value.encode("utf-8")).hexdigest() for value in description_counts)
        ),
        "canonical_text_identity_status": "verified_exact_normalized_text_sequence",
        "audio_materialization_status": "absent_null_bytes_and_transient_paths",
        "original_recording_source_status": "canonical_openslr43_text_sequence_only",
        "original_recording_rights_status": "mirror_has_no_license_or_audio_rights_evidence",
        "speaker_provenance_status": "absent",
        "upstream_overlap_status": "exact_text_sequence_matches_authoritative_openslr43",
        "payload_audio_retrieved": False,
        "candidate_audio_hours": 0.0,
        "prior_disjoint_additive_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "All manifest text matches the authoritative OpenSLR43 sequence, while every audio "
            "byte field is null and every path is a transient build path absent from the repository. "
            "The cardless mirror supplies no additive audio object or independent rights evidence. "
            "All corpus-hour totals remain zero."
        ),
    }
    write_json_atomic(output, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--discovery", type=Path, required=True)
    parser.add_argument("--repository-info", type=Path, required=True)
    parser.add_argument("--readme-job", type=Path, required=True)
    parser.add_argument("--retrieval-summary", type=Path, action="append", required=True)
    parser.add_argument("--parquet", type=Path, action="append", required=True)
    parser.add_argument("--canonical-line-index", type=Path, required=True)
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--expected-shards", type=int, required=True)
    parser.add_argument("--expected-rows", type=int, required=True)
    parser.add_argument("--expected-descriptions", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(
        args.discovery,
        args.repository_info,
        args.readme_job,
        args.retrieval_summary,
        args.parquet,
        args.canonical_line_index,
        args.repo_id,
        args.revision,
        args.expected_shards,
        args.expected_rows,
        args.expected_descriptions,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
