#!/usr/bin/env python3
"""Audit a labeled real/fake HF manifest against inventory and a canonical key index."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any


AUDIT_VERSION = "hf_deepfake_pair_manifest_audit_v1"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def git_blob_sha1(path: Path) -> str:
    digest = hashlib.sha1()
    size = path.stat().st_size
    digest.update(f"blob {size}\0".encode("ascii"))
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


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def canonical_keys(path: Path) -> set[str]:
    keys = set()
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        fields = line.split("\t", 1)
        key = fields[0]
        if len(fields) != 2 or not key or key in keys:
            raise ValueError(f"{path}:{line_number}: malformed or duplicate canonical key")
        keys.add(key)
    if not keys:
        raise ValueError("canonical key index is empty")
    return keys


def validate_retrieval(
    inventory_path: Path,
    summary_path: Path,
    manifest_path: Path,
    metadata_path: Path,
) -> None:
    summary = load_json(summary_path)
    rows = load_jsonl(manifest_path)
    if summary.get("status") != "verified" or int(summary.get("files") or 0) != 1:
        raise ValueError("metadata retrieval summary is not verified for one file")
    if summary.get("inventory_sha256") != sha256_file(inventory_path):
        raise ValueError("metadata retrieval inventory hash mismatch")
    if summary.get("manifest_sha256") != sha256_file(manifest_path) or len(rows) != 1:
        raise ValueError("metadata retrieval manifest mismatch")
    row = rows[0]
    if row.get("source_path") != "dataset.csv":
        raise ValueError("retrieved metadata is not dataset.csv")
    if metadata_path.stat().st_size != int(row.get("bytes") or 0):
        raise ValueError("dataset.csv byte count mismatch")
    if sha256_file(metadata_path) != row.get("sha256"):
        raise ValueError("dataset.csv SHA-256 mismatch")
    if git_blob_sha1(metadata_path) != row.get("git_blob_sha1"):
        raise ValueError("dataset.csv Git blob mismatch")


def audit(
    inventory_path: Path,
    retrieval_summary_path: Path,
    retrieval_manifest_path: Path,
    metadata_path: Path,
    canonical_key_index_path: Path,
    expected_repo_id: str,
    expected_revision: str,
    expected_pairs: int,
    output: Path,
) -> dict[str, Any]:
    if expected_pairs <= 0:
        raise ValueError("expected pair count must be positive")
    inventory = load_json(inventory_path)
    if inventory.get("repo_id") != expected_repo_id:
        raise ValueError("inventory repository mismatch")
    if inventory.get("resolved_revision") != expected_revision:
        raise ValueError("inventory revision mismatch")
    if inventory.get("status") != "blocked" or inventory.get("problems") != [
        "readme_missing_or_duplicated"
    ]:
        raise ValueError("inventory is not blocked solely by the missing README")
    if inventory.get("license_tags") != [] or inventory.get("support_files") != []:
        raise ValueError("inventory unexpectedly has a license or source card")
    if inventory.get("payload_retrieval_status") != "not_retrieved":
        raise ValueError("inventory claims payload retrieval")
    validate_retrieval(
        inventory_path,
        retrieval_summary_path,
        retrieval_manifest_path,
        metadata_path,
    )
    retrieval_summary = load_json(retrieval_summary_path)
    if retrieval_summary.get("repo_id") != expected_repo_id:
        raise ValueError("retrieval repository mismatch")
    if retrieval_summary.get("revision") != expected_revision:
        raise ValueError("retrieval revision mismatch")

    with metadata_path.open("r", encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        if reader.fieldnames != ["filepath", "label"]:
            raise ValueError("dataset.csv schema mismatch")
        rows = list(reader)
    if len(rows) != expected_pairs * 2:
        raise ValueError("dataset.csv row count mismatch")

    normalized_paths = []
    labels = Counter()
    by_lane: dict[str, set[str]] = {"real": set(), "fake": set()}
    for row in rows:
        path = PurePosixPath(row["filepath"])
        if len(path.parts) < 2 or path.parent.name not in by_lane or not path.name:
            raise ValueError("dataset.csv contains an unexpected audio path")
        lane = path.parent.name
        expected_label = "0" if lane == "real" else "1"
        if row["label"] != expected_label:
            raise ValueError("dataset.csv label does not match the real/fake directory")
        relative = f"{lane}/{path.name}"
        normalized_paths.append(relative)
        labels[row["label"]] += 1
        if path.name in by_lane[lane]:
            raise ValueError("dataset.csv contains a duplicate lane basename")
        by_lane[lane].add(path.name)
    if labels != Counter({"0": expected_pairs, "1": expected_pairs}):
        raise ValueError("dataset.csv label counts do not reconcile")
    if by_lane["real"] != by_lane["fake"]:
        raise ValueError("real and fake basenames are not paired exactly")

    audio_files = inventory.get("audio_files")
    if not isinstance(audio_files, list):
        raise ValueError("inventory audio files are missing")
    inventory_paths = [str(row.get("path") or "") for row in audio_files]
    if len(set(inventory_paths)) != len(inventory_paths):
        raise ValueError("inventory audio paths are not unique")
    if set(inventory_paths) != set(normalized_paths):
        raise ValueError("dataset.csv paths do not match repository audio inventory")

    keys = canonical_keys(canonical_key_index_path)
    real_stems = {Path(name).stem for name in by_lane["real"]}
    if keys != real_stems or len(keys) != expected_pairs:
        raise ValueError("real basenames do not match the canonical key index")

    result = {
        "status": "verified_filename_pair_nonadditive_and_synthetic_excluded",
        "audit_version": AUDIT_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "repo_id": expected_repo_id,
        "revision": expected_revision,
        "repository_files": int(inventory.get("repository_files") or 0),
        "repository_bytes": int(inventory.get("repository_bytes") or 0),
        "repository_audio_files": len(inventory_paths),
        "repository_audio_bytes": int(inventory.get("audio_bytes") or 0),
        "inventory": str(inventory_path.resolve()),
        "inventory_sha256": sha256_file(inventory_path),
        "retrieval_summary": str(retrieval_summary_path.resolve()),
        "retrieval_summary_sha256": sha256_file(retrieval_summary_path),
        "retrieval_manifest": str(retrieval_manifest_path.resolve()),
        "retrieval_manifest_sha256": sha256_file(retrieval_manifest_path),
        "metadata": str(metadata_path.resolve()),
        "metadata_sha256": sha256_file(metadata_path),
        "metadata_rows": len(rows),
        "label_counts": dict(sorted(labels.items())),
        "real_fake_pairs": expected_pairs,
        "paired_basenames": len(by_lane["real"] & by_lane["fake"]),
        "canonical_key_index": str(canonical_key_index_path.resolve()),
        "canonical_key_index_sha256": sha256_file(canonical_key_index_path),
        "canonical_filename_matches": len(keys),
        "canonical_identity_scope": "filename_stem_only_audio_bytes_not_compared",
        "source_card_status": "absent",
        "license_status": "absent",
        "payload_audio_retrieved": False,
        "real_lane_decision": "nonadditive_canonical_filename_match",
        "fake_lane_decision": "synthetic_or_manipulated_lane_excluded_from_clean_human_tts",
        "candidate_audio_hours": 0.0,
        "prior_disjoint_additive_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "Filename alignment does not prove audio-byte identity. The real lane matches a "
            "canonical source already represented in the prior corpus by all filename stems; "
            "the paired fake lane is synthetic/manipulated by its own manifest classification. "
            "Neither lane adds eligible clean human TTS hours without stronger evidence."
        ),
    }
    write_json_atomic(output, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--retrieval-summary", type=Path, required=True)
    parser.add_argument("--retrieval-manifest", type=Path, required=True)
    parser.add_argument("--metadata", type=Path, required=True)
    parser.add_argument("--canonical-key-index", type=Path, required=True)
    parser.add_argument("--expected-repo-id", required=True)
    parser.add_argument("--expected-revision", required=True)
    parser.add_argument("--expected-pairs", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(
        args.inventory,
        args.retrieval_summary,
        args.retrieval_manifest,
        args.metadata,
        args.canonical_key_index,
        args.expected_repo_id,
        args.expected_revision,
        args.expected_pairs,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
