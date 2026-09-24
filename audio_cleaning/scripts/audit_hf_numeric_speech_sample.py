#!/usr/bin/env python3
"""Audit an HF numeric-speech repository and its historical bounded sample."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDIT_VERSION = "hf_numeric_speech_sample_audit_v1"
EXPECTED_FEATURES = ["audio", "transcript", "file_name"]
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


def load_sample_rows(
    path: Path,
    repo_id: str,
    payload_path: str,
    expected_rows: int,
    expected_hours: float,
) -> dict[str, Any]:
    with path.open("r", encoding="utf-8", newline="") as source:
        reader = csv.DictReader(source, delimiter="\t")
        required = {
            "repo_id",
            "parquet_file",
            "duration_sec",
            "samplerate",
            "channels",
            "format",
            "audio_sha1",
            "local_catalog_text_overlap",
        }
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise ValueError("historical sample TSV schema mismatch")
        rows = list(reader)
    if len(rows) != expected_rows:
        raise ValueError("historical sample TSV row count mismatch")
    if any(row["repo_id"] != repo_id or row["parquet_file"] != payload_path for row in rows):
        raise ValueError("historical sample TSV source identity mismatch")
    durations = [float(row["duration_sec"]) for row in rows]
    if any(duration <= 0 for duration in durations):
        raise ValueError("historical sample TSV has a nonpositive duration")
    audio_hashes = [row["audio_sha1"] for row in rows]
    if any(not re.fullmatch(r"[0-9a-f]{40}", value) for value in audio_hashes):
        raise ValueError("historical sample TSV has an invalid audio SHA-1")
    if len(set(audio_hashes)) != expected_rows:
        raise ValueError("historical sample TSV audio hashes are not unique")
    sample_hours = sum(durations) / 3600.0
    if not close(sample_hours, expected_hours):
        raise ValueError("historical sample TSV duration mismatch")
    sample_rates = sorted({int(row["samplerate"]) for row in rows})
    channels = sorted({int(row["channels"]) for row in rows})
    formats = sorted({row["format"] for row in rows})
    overlap_values = sorted({row["local_catalog_text_overlap"] for row in rows})
    if sample_rates != [48000] or channels != [1, 2] or formats != ["MP3"]:
        raise ValueError("historical sample TSV media profile mismatch")
    if overlap_values != ["False"]:
        raise ValueError("historical sample TSV text-overlap status mismatch")
    return {
        "rows": len(rows),
        "duration_hours": round(sample_hours, 6),
        "unique_audio_sha1": len(set(audio_hashes)),
        "sample_rates": sample_rates,
        "channels": channels,
        "formats": formats,
        "local_catalog_text_overlap_rows": 0,
    }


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
    historical_sample_path: Path,
    historical_sample_rows_path: Path,
    repo_id: str,
    revision: str,
    expected_rows: int,
    expected_payload_path: str,
    expected_payload_bytes: int,
    expected_sample_rows: int,
    expected_sample_duration_hours: float,
    expected_projected_duration_hours: float,
    output: Path,
) -> dict[str, Any]:
    if min(expected_rows, expected_payload_bytes, expected_sample_rows) <= 0:
        raise ValueError("expected counts must be positive")
    if min(expected_sample_duration_hours, expected_projected_duration_hours) <= 0:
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
    if set(by_path) != {".gitattributes", "README.md", expected_payload_path}:
        raise ValueError("repository file paths do not match the numeric-speech contract")
    readme_metadata = by_path["README.md"]
    payload_metadata = by_path[expected_payload_path]
    payload_lfs = payload_metadata.get("lfs") or {}
    if int(payload_metadata.get("size") or 0) != expected_payload_bytes:
        raise ValueError("repository payload byte count mismatch")
    payload_sha256 = str(payload_lfs.get("sha256") or "")
    if int(payload_lfs.get("size") or 0) != expected_payload_bytes or not re.fullmatch(
        r"[0-9a-f]{64}", payload_sha256
    ):
        raise ValueError("repository payload LFS identity is incomplete")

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
    if candidate.get("domain_status") != "narrow_numeric_speech_not_general_tts_base":
        raise ValueError("historical candidate domain status mismatch")
    if int(candidate.get("metadata_rows") or 0) != expected_rows:
        raise ValueError("historical candidate row count mismatch")
    if int(candidate.get("parquet_files") or 0) != 1 or int(candidate.get("parquet_bytes") or 0) != expected_payload_bytes:
        raise ValueError("historical candidate payload inventory mismatch")
    if int(candidate.get("sample_rows") or 0) != expected_sample_rows:
        raise ValueError("historical candidate sample row count mismatch")
    if not close(float(candidate.get("sample_duration_hours") or 0.0), expected_sample_duration_hours):
        raise ValueError("historical candidate sample duration mismatch")
    if not close(float(candidate.get("estimated_duration_hours") or 0.0), expected_projected_duration_hours):
        raise ValueError("historical candidate projected duration mismatch")
    if int(candidate.get("sample_unique_audio_sha1") or 0) != expected_sample_rows:
        raise ValueError("historical candidate sample hash count mismatch")
    transcript_stats = candidate.get("transcript_stats") or {}
    if int(transcript_stats.get("rows") or 0) != expected_rows:
        raise ValueError("historical candidate transcript row count mismatch")
    if int(transcript_stats.get("numeric_transcript_rows") or 0) != expected_rows:
        raise ValueError("historical candidate does not record all-numeric transcripts")
    if float(transcript_stats.get("numeric_transcript_row_pct") or 0.0) != 100.0:
        raise ValueError("historical candidate numeric transcript percentage mismatch")
    require_zero_hours(candidate, ("counted_clean_hours",), "historical candidate")

    sample = load_json(historical_sample_path)
    if sample.get("repos") != [repo_id] or int(sample.get("repo_count") or 0) != 1:
        raise ValueError("historical sample repository identity mismatch")
    if sample.get("status") != "candidate_sample_duration_estimated_not_counted":
        raise ValueError("historical sample status mismatch")
    if sample.get("full_row_coverage") is not False or sample.get("errors") != []:
        raise ValueError("historical sample scope or error state mismatch")
    if int(sample.get("sample_rows") or 0) != expected_sample_rows:
        raise ValueError("historical sample row count mismatch")
    if not close(float(sample.get("sample_duration_hours") or 0.0), expected_sample_duration_hours):
        raise ValueError("historical sample duration mismatch")
    if not close(float(sample.get("estimated_duration_hours") or 0.0), expected_projected_duration_hours):
        raise ValueError("historical sample projected duration mismatch")
    summaries = sample.get("repo_summaries")
    if not isinstance(summaries, list) or len(summaries) != 1:
        raise ValueError("historical sample repository summary mismatch")
    summary = summaries[0]
    if not isinstance(summary, dict) or summary.get("repo_id") != repo_id:
        raise ValueError("historical sample repository summary identity mismatch")
    if int(summary.get("metadata_rows") or 0) != expected_rows:
        raise ValueError("historical sample metadata row count mismatch")
    if int(summary.get("parquet_bytes") or 0) != expected_payload_bytes:
        raise ValueError("historical sample payload byte count mismatch")
    if int(summary.get("sample_unique_audio_sha1") or 0) != expected_sample_rows:
        raise ValueError("historical sample unique hash count mismatch")
    require_zero_hours(sample, ("counted_clean_hours",), "historical sample")
    require_zero_hours(summary, ("counted_clean_hours",), "historical sample summary")

    sample_rows = load_sample_rows(
        historical_sample_rows_path,
        repo_id,
        expected_payload_path,
        expected_sample_rows,
        expected_sample_duration_hours,
    )

    result = {
        "status": "blocked_original_recording_provenance_missing_numeric_sample_estimate_only",
        "audit_version": AUDIT_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "repo_id": repo_id,
        "revision": revision,
        "repository_files": repository_files,
        "repository_bytes": repository_bytes,
        "repository_parquet_files": 1,
        "repository_parquet_bytes": expected_payload_bytes,
        "repository_parquet_lfs_sha256": payload_sha256,
        "repository_access_status": "public_ungated_metadata_verified",
        "repository_license_status": "apache_2_0_declared_upstream_audio_rights_unproven",
        "source_card_declared_rows": expected_rows,
        "source_card_features": features,
        "source_card_body_status": "yaml_only_no_provenance_prose",
        "historical_sample_rows": sample_rows["rows"],
        "historical_sample_duration_hours": sample_rows["duration_hours"],
        "historical_sample_unique_audio_sha1": sample_rows["unique_audio_sha1"],
        "historical_sample_media_profile": {
            "sample_rates": sample_rows["sample_rates"],
            "channels": sample_rows["channels"],
            "formats": sample_rows["formats"],
        },
        "historical_projected_duration_hours": expected_projected_duration_hours,
        "duration_status": "bounded_sample_projection_not_full_duration",
        "domain_status": "narrow_all_numeric_transcripts_not_general_tts_base",
        "original_recording_source_status": "absent",
        "original_recording_rights_status": "absent",
        "speaker_provenance_status": "absent",
        "upstream_overlap_status": "historical_sample_text_only_no_pcm_dedupe",
        "quality_status": "bounded_decode_statistics_only_no_listening",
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
        "historical_sample_audit": str(historical_sample_path.resolve()),
        "historical_sample_audit_sha256": sha256_file(historical_sample_path),
        "historical_sample_rows_tsv": str(historical_sample_rows_path.resolve()),
        "historical_sample_rows_tsv_sha256": sha256_file(historical_sample_rows_path),
        "candidate_audio_hours": 0.0,
        "prior_disjoint_additive_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "The historical 1,200-row sample and its projected duration are statistical "
            "evidence only. A repository-level Apache-2.0 declaration does not prove "
            "original recording rights, consent, speaker provenance, full decoded duration, "
            "PCM-level disjointness, broad-domain suitability, listening quality, or final "
            "packaging. All corpus-hour totals remain zero."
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
    parser.add_argument("--historical-sample-audit", type=Path, required=True)
    parser.add_argument("--historical-sample-rows", type=Path, required=True)
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--expected-rows", type=int, required=True)
    parser.add_argument("--expected-payload-path", required=True)
    parser.add_argument("--expected-payload-bytes", type=int, required=True)
    parser.add_argument("--expected-sample-rows", type=int, required=True)
    parser.add_argument("--expected-sample-duration-hours", type=float, required=True)
    parser.add_argument("--expected-projected-duration-hours", type=float, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(
        args.discovery,
        args.repository_info,
        args.retrieval_summary,
        args.source_card,
        args.historical_candidate_audit,
        args.historical_sample_audit,
        args.historical_sample_rows,
        args.repo_id,
        args.revision,
        args.expected_rows,
        args.expected_payload_path,
        args.expected_payload_bytes,
        args.expected_sample_rows,
        args.expected_sample_duration_hours,
        args.expected_projected_duration_hours,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
