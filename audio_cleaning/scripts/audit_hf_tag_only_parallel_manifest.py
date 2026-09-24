#!/usr/bin/env python3
"""Audit parallel text manifests in a tag-only Hugging Face audio repository."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any


AUDIT_VERSION = "hf_tag_only_parallel_manifest_audit_v1"
LICENSE_RE = re.compile(r"^\s*license:\s*\S+\s*$", re.IGNORECASE)
DEVANAGARI_RE = re.compile(r"[\u0900-\u097f]")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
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


def split_front_matter(text: str) -> tuple[str, str]:
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        raise ValueError("source card has no YAML front matter")
    for index, line in enumerate(lines[1:], 1):
        if line.strip() == "---":
            return "".join(lines[1:index]), "".join(lines[index + 1 :])
    raise ValueError("source card front matter is not closed")


def validate_retrieval(
    summary_path: Path,
    payload_path: Path,
    repo_id: str,
    revision: str,
    source_path: str,
) -> dict[str, Any]:
    summary = load_json(summary_path)
    if summary.get("status") != "verified_revision_bound_retrieval":
        raise ValueError(f"{source_path}: retrieval is not verified")
    if summary.get("repo_id") != repo_id or summary.get("revision") != revision:
        raise ValueError(f"{source_path}: retrieval identity mismatch")
    if summary.get("source_path") != source_path:
        raise ValueError(f"{source_path}: retrieval source path mismatch")
    if summary.get("credential_mode") != "public_unauthenticated":
        raise ValueError(f"{source_path}: retrieval is not public unauthenticated")
    if summary.get("credential_value_recorded") is not False:
        raise ValueError(f"{source_path}: retrieval records a credential value")
    if int(summary.get("bytes") or -1) != payload_path.stat().st_size:
        raise ValueError(f"{source_path}: retrieval byte count mismatch")
    if summary.get("sha256") != sha256_file(payload_path):
        raise ValueError(f"{source_path}: retrieval SHA-256 mismatch")
    headers = summary.get("response_headers") or {}
    if headers.get("x_repo_commit") != revision:
        raise ValueError(f"{source_path}: response does not confirm the requested commit")
    return summary


def parse_pair_lines(path: Path, label: str) -> list[tuple[str, str]]:
    rows = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            raise ValueError(f"{label}:{line_number}: blank row")
        fields = line.split(maxsplit=1)
        if len(fields) != 2 or not fields[0] or not fields[1].strip():
            raise ValueError(f"{label}:{line_number}: expected ID and value")
        rows.append((fields[0], fields[1]))
    return rows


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
    source_card_summary_path: Path,
    source_card_path: Path,
    dataset_summary_path: Path,
    dataset_manifest_path: Path,
    audio_paths_summary_path: Path,
    audio_paths_path: Path,
    text_summary_path: Path,
    text_path: Path,
    repo_id: str,
    revision: str,
    manifest_path_prefix: str,
    expected_audio_files: int,
    expected_manifest_rows: int,
    expected_unreferenced_audio: int,
    output: Path,
) -> dict[str, Any]:
    if not manifest_path_prefix or not manifest_path_prefix.endswith("/"):
        raise ValueError("manifest path prefix must be nonempty and end with '/'")
    if min(expected_audio_files, expected_manifest_rows) <= 0:
        raise ValueError("expected audio files and manifest rows must be positive")
    if expected_unreferenced_audio < 0:
        raise ValueError("expected unreferenced audio must be nonnegative")

    discovery = load_discovery_row(discovery_path, repo_id)
    if discovery.get("revision") != revision:
        raise ValueError("discovery revision mismatch")
    if discovery.get("declared_license") is not None:
        raise ValueError("discovery unexpectedly declares a license")

    repository_info = load_json(repository_info_path)
    if repository_info.get("id") != repo_id or repository_info.get("sha") != revision:
        raise ValueError("repository metadata identity or revision mismatch")
    if repository_info.get("private") is not False or repository_info.get("gated") is not False:
        raise ValueError("repository is not public and ungated")
    tags = repository_info.get("tags") or []
    card_data = repository_info.get("cardData") or {}
    if any(str(tag).startswith("license:") for tag in tags) or card_data.get("license"):
        raise ValueError("repository metadata unexpectedly declares a license")

    siblings = repository_info.get("siblings")
    if not isinstance(siblings, list) or not siblings:
        raise ValueError("repository metadata has no file inventory")
    sibling_paths = [str(row.get("rfilename") or "") for row in siblings]
    if any(not path for path in sibling_paths) or len(set(sibling_paths)) != len(sibling_paths):
        raise ValueError("repository file inventory has missing or duplicate paths")
    repository_files = len(siblings)
    repository_bytes = sum(int(row.get("size") or 0) for row in siblings)
    if repository_files != int(discovery.get("repository_files") or 0):
        raise ValueError("repository file count does not match discovery")
    if repository_bytes != int(discovery.get("repository_bytes") or 0):
        raise ValueError("repository byte count does not match discovery")

    required_support = {"README.md", "dataset.csv", "audio_paths", "text"}
    if not required_support.issubset(set(sibling_paths)):
        raise ValueError("repository inventory is missing a required support file")
    wav_entries = [row for row in siblings if str(row.get("rfilename") or "").endswith(".wav")]
    if len(wav_entries) != expected_audio_files:
        raise ValueError("repository audio-file count mismatch")
    for row in wav_entries:
        lfs = row.get("lfs") or {}
        lfs_sha256 = str(lfs.get("sha256") or "")
        if int(row.get("size") or 0) <= 0 or len(lfs_sha256) != 64:
            raise ValueError("repository WAV metadata is incomplete")
    inventory_audio_paths = {str(row["rfilename"]) for row in wav_entries}

    validate_retrieval(
        source_card_summary_path, source_card_path, repo_id, revision, "README.md"
    )
    validate_retrieval(
        dataset_summary_path, dataset_manifest_path, repo_id, revision, "dataset.csv"
    )
    validate_retrieval(
        audio_paths_summary_path, audio_paths_path, repo_id, revision, "audio_paths"
    )
    validate_retrieval(text_summary_path, text_path, repo_id, revision, "text")

    front_matter, body = split_front_matter(source_card_path.read_text(encoding="utf-8"))
    if body.strip():
        raise ValueError("source card has a nonempty provenance body")
    if any(LICENSE_RE.match(line) for line in front_matter.splitlines()):
        raise ValueError("source card unexpectedly declares a license")

    with dataset_manifest_path.open("r", encoding="utf-8", newline="") as source:
        reader = csv.DictReader(source)
        if reader.fieldnames != ["audio", "transcription"]:
            raise ValueError("dataset CSV schema mismatch")
        dataset_rows = list(reader)
    if len(dataset_rows) != expected_manifest_rows:
        raise ValueError("dataset CSV row count mismatch")
    if any(set(row) != {"audio", "transcription"} for row in dataset_rows):
        raise ValueError("dataset CSV has malformed rows")
    dataset_pairs = []
    for row in dataset_rows:
        audio = str(row.get("audio") or "")
        transcription = str(row.get("transcription") or "")
        if not audio or audio != audio.strip() or not transcription.strip():
            raise ValueError("dataset CSV has an empty or untrimmed value")
        dataset_pairs.append((audio, transcription))

    path_rows = parse_pair_lines(audio_paths_path, "audio_paths")
    text_rows = parse_pair_lines(text_path, "text")
    if len(path_rows) != expected_manifest_rows or len(text_rows) != expected_manifest_rows:
        raise ValueError("parallel manifest row count mismatch")
    path_ids = [row[0] for row in path_rows]
    text_ids = [row[0] for row in text_rows]
    if len(set(path_ids)) != len(path_ids) or len(set(text_ids)) != len(text_ids):
        raise ValueError("parallel manifest IDs are not unique")
    if path_ids != text_ids:
        raise ValueError("parallel manifest IDs do not align")
    if dataset_pairs != [(path, text) for (_, path), (_, text) in zip(path_rows, text_rows)]:
        raise ValueError("CSV, path, and text manifests do not align")

    manifest_audio_paths = [row[0] for row in dataset_pairs]
    if len(set(manifest_audio_paths)) != len(manifest_audio_paths):
        raise ValueError("manifest audio paths are not unique")
    if any(not path.startswith(manifest_path_prefix) for path in manifest_audio_paths):
        raise ValueError("manifest audio path prefix mismatch")
    normalized_paths = [path.removeprefix(manifest_path_prefix) for path in manifest_audio_paths]
    if any(
        PurePosixPath(path).is_absolute() or ".." in PurePosixPath(path).parts
        for path in normalized_paths
    ):
        raise ValueError("manifest contains an unsafe audio path")
    normalized_set = set(normalized_paths)
    if not normalized_set.issubset(inventory_audio_paths):
        raise ValueError("manifest references audio absent from repository inventory")
    unreferenced_audio = sorted(inventory_audio_paths - normalized_set)
    if len(unreferenced_audio) != expected_unreferenced_audio:
        raise ValueError("unreferenced repository audio count mismatch")

    transcriptions = [row[1] for row in dataset_pairs]
    wav_sizes = {int(row["size"]) for row in wav_entries}
    result = {
        "status": "blocked_partial_manifest_and_provenance_missing",
        "audit_version": AUDIT_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "repo_id": repo_id,
        "revision": revision,
        "discovery": str(discovery_path.resolve()),
        "discovery_sha256": sha256_file(discovery_path),
        "repository_info": str(repository_info_path.resolve()),
        "repository_info_sha256": sha256_file(repository_info_path),
        "repository_files": repository_files,
        "repository_bytes": repository_bytes,
        "repository_audio_files": len(wav_entries),
        "repository_audio_bytes": sum(int(row["size"]) for row in wav_entries),
        "uniform_repository_audio_file_bytes": next(iter(wav_sizes)) if len(wav_sizes) == 1 else None,
        "source_card": str(source_card_path.resolve()),
        "source_card_sha256": sha256_file(source_card_path),
        "source_card_body_nonwhitespace_bytes": len(body.strip().encode("utf-8")),
        "source_card_license_status": "absent",
        "manifest_rows": len(dataset_pairs),
        "manifest_unique_ids": len(set(path_ids)),
        "manifest_unique_audio_paths": len(normalized_set),
        "manifest_devanagari_rows": sum(bool(DEVANAGARI_RE.search(text)) for text in transcriptions),
        "manifest_path_prefix": manifest_path_prefix,
        "manifest_three_way_alignment_status": "verified_exact_ordered_mapping",
        "manifest_inventory_coverage_status": "partial",
        "manifest_unreferenced_audio_files": unreferenced_audio,
        "manifest_unreferenced_audio_count": len(unreferenced_audio),
        "original_recording_source_status": "absent",
        "original_recording_rights_status": "absent",
        "speaker_provenance_status": "absent",
        "duration_status": "unknown_not_inferred_from_repository_object_sizes",
        "upstream_overlap_status": "unknown",
        "payload_audio_retrieved": False,
        "candidate_audio_hours": 0.0,
        "prior_disjoint_additive_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "Exact alignment of small text manifests establishes query metadata only. It does "
            "not establish recording provenance, rights, speaker identity, duration, overlap, "
            "quality, or acceptance; unreferenced repository audio is not queryable. No audio "
            "payload was retrieved and all corpus-hour totals remain zero."
        ),
    }
    write_json_atomic(output, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--discovery", type=Path, required=True)
    parser.add_argument("--repository-info", type=Path, required=True)
    parser.add_argument("--source-card-summary", type=Path, required=True)
    parser.add_argument("--source-card", type=Path, required=True)
    parser.add_argument("--dataset-summary", type=Path, required=True)
    parser.add_argument("--dataset-manifest", type=Path, required=True)
    parser.add_argument("--audio-paths-summary", type=Path, required=True)
    parser.add_argument("--audio-paths", type=Path, required=True)
    parser.add_argument("--text-summary", type=Path, required=True)
    parser.add_argument("--text", type=Path, required=True)
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--manifest-path-prefix", required=True)
    parser.add_argument("--expected-audio-files", type=int, required=True)
    parser.add_argument("--expected-manifest-rows", type=int, required=True)
    parser.add_argument("--expected-unreferenced-audio", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(
        args.discovery,
        args.repository_info,
        args.source_card_summary,
        args.source_card,
        args.dataset_summary,
        args.dataset_manifest,
        args.audio_paths_summary,
        args.audio_paths,
        args.text_summary,
        args.text,
        args.repo_id,
        args.revision,
        args.manifest_path_prefix,
        args.expected_audio_files,
        args.expected_manifest_rows,
        args.expected_unreferenced_audio,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
