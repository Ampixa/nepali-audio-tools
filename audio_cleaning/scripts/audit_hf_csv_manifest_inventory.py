#!/usr/bin/env python3
"""Audit paired Hugging Face CSV manifests against a pinned audio inventory."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any


AUDIT_VERSION = "hf_csv_manifest_inventory_audit_v1"
MANIFEST_FIELDS = ["original_path", "processed_path", "transcription", "dataset", "filename"]
TRAINING_FIELDS = ["audio", "text"]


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


def load_csv(path: Path, expected_fields: list[str]) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        if reader.fieldnames != expected_fields:
            raise ValueError(f"{path}: unexpected CSV fields: {reader.fieldnames}")
        return list(reader)


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def validate_retrieval(
    inventory_path: Path,
    summary_path: Path,
    manifest_path: Path,
    files: dict[str, Path],
) -> dict[str, dict[str, Any]]:
    summary = load_json(summary_path)
    if summary.get("status") != "verified":
        raise ValueError("retrieval summary is not verified")
    if summary.get("inventory_sha256") != sha256_file(inventory_path):
        raise ValueError("retrieval inventory hash mismatch")
    if summary.get("manifest_sha256") != sha256_file(manifest_path):
        raise ValueError("retrieval manifest hash mismatch")
    rows = load_jsonl(manifest_path)
    if int(summary.get("files") or 0) != len(rows):
        raise ValueError("retrieval file count mismatch")
    by_source = {str(row.get("source_path") or ""): row for row in rows}
    if len(by_source) != len(rows) or set(by_source) != set(files):
        raise ValueError("retrieved source paths do not match expected CSV files")
    for source_path, path in files.items():
        row = by_source[source_path]
        if path.stat().st_size != int(row.get("bytes") or 0):
            raise ValueError(f"retrieved byte count mismatch: {source_path}")
        if sha256_file(path) != row.get("sha256"):
            raise ValueError(f"retrieved SHA-256 mismatch: {source_path}")
        if git_blob_sha1(path) != row.get("git_blob_sha1"):
            raise ValueError(f"retrieved Git blob mismatch: {source_path}")
    return by_source


def audit(
    inventory_path: Path,
    retrieval_summary_path: Path,
    retrieval_manifest_path: Path,
    dataset_manifest_path: Path,
    training_data_path: Path,
    expected_repo_id: str,
    expected_revision: str,
    expected_inventory_problems: list[str],
    output: Path,
) -> dict[str, Any]:
    inventory = load_json(inventory_path)
    if inventory.get("repo_id") != expected_repo_id:
        raise ValueError("inventory repository mismatch")
    if inventory.get("resolved_revision") != expected_revision:
        raise ValueError("inventory revision mismatch")
    actual_problems = sorted(set(str(value) for value in (inventory.get("problems") or [])))
    if inventory.get("status") != "blocked" or actual_problems != sorted(
        set(expected_inventory_problems)
    ):
        raise ValueError("inventory status or problem set mismatch")
    if inventory.get("payload_retrieval_status") != "not_retrieved":
        raise ValueError("inventory claims payload retrieval")

    retrieval_rows = validate_retrieval(
        inventory_path,
        retrieval_summary_path,
        retrieval_manifest_path,
        {
            "dataset_manifest.csv": dataset_manifest_path,
            "training_data.csv": training_data_path,
        },
    )
    retrieval_summary = load_json(retrieval_summary_path)
    if retrieval_summary.get("repo_id") != expected_repo_id:
        raise ValueError("retrieval repository mismatch")
    if retrieval_summary.get("revision") != expected_revision:
        raise ValueError("retrieval revision mismatch")

    manifest_rows = load_csv(dataset_manifest_path, MANIFEST_FIELDS)
    training_rows = load_csv(training_data_path, TRAINING_FIELDS)
    if len(manifest_rows) != len(training_rows):
        raise ValueError("paired CSV row counts differ")
    if any(not all(row[field] for field in MANIFEST_FIELDS) for row in manifest_rows):
        raise ValueError("dataset manifest contains blank required fields")
    if any(not all(row[field] for field in TRAINING_FIELDS) for row in training_rows):
        raise ValueError("training data contains blank required fields")

    pair_audio_matches = sum(
        manifest["filename"] == training["audio"]
        for manifest, training in zip(manifest_rows, training_rows)
    )
    pair_text_matches = sum(
        manifest["transcription"] == training["text"]
        for manifest, training in zip(manifest_rows, training_rows)
    )
    if pair_audio_matches != len(manifest_rows) or pair_text_matches != len(manifest_rows):
        raise ValueError("paired CSV rows do not align exactly")

    manifest_filenames = [row["filename"] for row in manifest_rows]
    training_filenames = [row["audio"] for row in training_rows]
    manifest_filename_set = set(manifest_filenames)
    if len(manifest_filename_set) != len(manifest_filenames):
        raise ValueError("dataset manifest filenames are not unique")
    if len(set(training_filenames)) != len(training_filenames):
        raise ValueError("training filenames are not unique")

    audio_files = inventory.get("audio_files")
    if not isinstance(audio_files, list):
        raise ValueError("inventory audio files are missing")
    inventory_names = [PurePosixPath(str(row.get("path") or "")).name for row in audio_files]
    inventory_name_set = set(inventory_names)
    if len(inventory_name_set) != len(inventory_names):
        raise ValueError("inventory audio basenames are not unique")

    available = [row for row in manifest_rows if row["filename"] in inventory_name_set]
    missing = [row for row in manifest_rows if row["filename"] not in inventory_name_set]
    inventory_unreferenced = sorted(inventory_name_set - manifest_filename_set)
    source_counts = Counter(row["dataset"] for row in manifest_rows)
    available_source_counts = Counter(row["dataset"] for row in available)
    missing_source_counts = Counter(row["dataset"] for row in missing)
    reasons = [
        "repository_readme_missing",
        "repository_license_missing",
        "original_recording_rights_missing",
        "speaker_provenance_missing",
        "duration_unverified",
    ]
    if missing:
        reasons.append("manifest_references_missing_repository_audio")
    if any(row["dataset"] == "final" for row in manifest_rows):
        reasons.append("final_source_label_is_not_external_provenance")

    result = {
        "status": "blocked_manifest_incomplete_and_provenance_missing",
        "audit_version": AUDIT_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "repo_id": expected_repo_id,
        "revision": expected_revision,
        "inventory": str(inventory_path.resolve()),
        "inventory_sha256": sha256_file(inventory_path),
        "retrieval_summary": str(retrieval_summary_path.resolve()),
        "retrieval_summary_sha256": sha256_file(retrieval_summary_path),
        "retrieval_manifest": str(retrieval_manifest_path.resolve()),
        "retrieval_manifest_sha256": sha256_file(retrieval_manifest_path),
        "retrieved_csvs": {
            source_path: {
                "path": str(path.resolve()),
                "sha256": retrieval_rows[source_path]["sha256"],
                "bytes": retrieval_rows[source_path]["bytes"],
            }
            for source_path, path in {
                "dataset_manifest.csv": dataset_manifest_path,
                "training_data.csv": training_data_path,
            }.items()
        },
        "repository_files": int(inventory.get("repository_files") or 0),
        "repository_bytes": int(inventory.get("repository_bytes") or 0),
        "repository_audio_files": len(inventory_names),
        "repository_audio_bytes": int(inventory.get("audio_bytes") or 0),
        "manifest_rows": len(manifest_rows),
        "manifest_unique_filenames": len(manifest_filename_set),
        "training_rows": len(training_rows),
        "pair_audio_matches": pair_audio_matches,
        "pair_text_matches": pair_text_matches,
        "manifest_rows_with_repository_audio": len(available),
        "manifest_rows_missing_repository_audio": len(missing),
        "repository_audio_unreferenced_by_manifest": len(inventory_unreferenced),
        "manifest_source_counts": dict(sorted(source_counts.items())),
        "available_source_counts": dict(sorted(available_source_counts.items())),
        "missing_source_counts": dict(sorted(missing_source_counts.items())),
        "license_tags": inventory.get("license_tags") or [],
        "support_files": inventory.get("support_files") or [],
        "inventory_problems": actual_problems,
        "payload_audio_retrieved": False,
        "block_reasons": sorted(reasons),
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "CSV alignment and repository inventory do not establish original recording "
            "rights, speaker provenance, duration, payload completeness, quality, overlap, "
            "listening acceptance, or additive corpus hours."
        ),
    }
    write_json_atomic(output, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--retrieval-summary", type=Path, required=True)
    parser.add_argument("--retrieval-manifest", type=Path, required=True)
    parser.add_argument("--dataset-manifest", type=Path, required=True)
    parser.add_argument("--training-data", type=Path, required=True)
    parser.add_argument("--expected-repo-id", required=True)
    parser.add_argument("--expected-revision", required=True)
    parser.add_argument("--expected-inventory-problem", action="append", default=[])
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(
        args.inventory,
        args.retrieval_summary,
        args.retrieval_manifest,
        args.dataset_manifest,
        args.training_data,
        args.expected_repo_id,
        args.expected_revision,
        args.expected_inventory_problem,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
