#!/usr/bin/env python3
"""Build a provenance-pinned, metadata-only manifest for Google FLEURS Nepali."""

from __future__ import annotations

import argparse
import ast
import csv
import hashlib
import json
import os
import re
import socket
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any


BUILDER_VERSION = "google_fleurs_metadata_manifest_v1"
SOURCE = "google_fleurs_ne_np"
EXPECTED_REPO_ID = "google/fleurs"
EXPECTED_CONFIG = "ne_np"
EXPECTED_LICENSE = "cc-by-4.0"
RIGHTS_STATUS = "redistributable"
EXPECTED_METADATA_SPLITS = {"dev", "test", "train"}
HF_SPLIT_BY_METADATA_SPLIT = {
    "dev": "validation",
    "test": "test",
    "train": "train",
}
GENDER_BY_SOURCE_LABEL = {
    "MALE": "M",
    "FEMALE": "F",
    "OTHER": "other",
}


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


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


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def read_jsonl_objects(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError(f"{path}:{line_number}: expected object")
            rows.append(row)
    return rows


def normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip())


def extract_audio_sample_rate(dataset_script: Path) -> int:
    tree = ast.parse(dataset_script.read_text(encoding="utf-8"), dataset_script.name)
    sample_rates: list[int] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if not isinstance(node.func, ast.Attribute) or node.func.attr != "Audio":
            continue
        for keyword in node.keywords:
            if keyword.arg != "sampling_rate":
                continue
            if not isinstance(keyword.value, ast.Constant) or not isinstance(
                keyword.value.value, int
            ):
                raise ValueError("FLEURS Audio sampling_rate is not an integer constant")
            sample_rates.append(keyword.value.value)
    unique = sorted(set(sample_rates))
    if len(unique) != 1 or unique[0] <= 0:
        raise ValueError(f"expected one positive FLEURS Audio sample rate, found {unique}")
    return unique[0]


def metadata_split(path: str) -> str:
    split = PurePosixPath(path).stem
    if split not in EXPECTED_METADATA_SPLITS:
        raise ValueError(f"unexpected FLEURS metadata split path: {path}")
    return split


def verify_inputs(
    inventory_path: Path,
    retrieval_manifest_path: Path,
    dataset_script: Path,
    expected_dataset_script_blob_id: str,
) -> tuple[dict[str, Any], list[dict[str, Any]], int, str]:
    inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
    if inventory.get("status") != "verified":
        raise ValueError("FLEURS inventory is not verified")
    if inventory.get("repo_id") != EXPECTED_REPO_ID:
        raise ValueError("unexpected FLEURS repository")
    if inventory.get("config") != EXPECTED_CONFIG:
        raise ValueError("unexpected FLEURS config")
    if inventory.get("resolved_revision") != inventory.get("requested_revision"):
        raise ValueError("FLEURS requested and resolved revisions differ")
    if EXPECTED_LICENSE not in set(inventory.get("license_tags") or []):
        raise ValueError("expected FLEURS license tag is absent")

    expected_metadata = inventory.get("collections", {}).get("raw_metadata") or []
    expected_audio = inventory.get("collections", {}).get("raw_audio") or []
    if {metadata_split(str(row["path"])) for row in expected_metadata} != EXPECTED_METADATA_SPLITS:
        raise ValueError("FLEURS metadata split set is incomplete")
    if {metadata_split(str(row["path"]).removesuffix(".tar.gz") + ".tsv") for row in expected_audio} != EXPECTED_METADATA_SPLITS:
        raise ValueError("FLEURS audio split set is incomplete")

    retrieval_rows = read_jsonl_objects(retrieval_manifest_path)
    retrieval_by_path: dict[str, dict[str, Any]] = {}
    for row in retrieval_rows:
        source_path = str(row.get("source_path") or "")
        if not source_path or source_path in retrieval_by_path:
            raise ValueError(f"blank or duplicate retrieval source path: {source_path}")
        retrieval_by_path[source_path] = row
    expected_by_path = {str(row["path"]): row for row in expected_metadata}
    if set(retrieval_by_path) != set(expected_by_path):
        raise ValueError("retrieval manifest does not exactly cover inventoried metadata")

    verified_rows = []
    for source_path in sorted(expected_by_path):
        expected = expected_by_path[source_path]
        retrieved = retrieval_by_path[source_path]
        if retrieved.get("status") != "verified":
            raise ValueError(f"metadata retrieval is not verified: {source_path}")
        for field, expected_value in (
            ("repo_id", inventory["repo_id"]),
            ("revision", inventory["resolved_revision"]),
            ("config", inventory["config"]),
            ("git_blob_sha1", expected["blob_id"]),
        ):
            if retrieved.get(field) != expected_value:
                raise ValueError(f"metadata retrieval {field} mismatch: {source_path}")
        local_path = Path(str(retrieved.get("local_path") or ""))
        if not local_path.is_file():
            raise ValueError(f"retrieved metadata is absent: {local_path}")
        if local_path.stat().st_size != int(expected["size"]):
            raise ValueError(f"metadata size mismatch: {source_path}")
        if sha256_file(local_path) != retrieved.get("sha256"):
            raise ValueError(f"metadata SHA-256 mismatch: {source_path}")
        if git_blob_sha1(local_path) != expected["blob_id"]:
            raise ValueError(f"metadata Git blob mismatch: {source_path}")
        verified_rows.append({**retrieved, "_local_path": local_path})

    actual_dataset_script_blob_id = git_blob_sha1(dataset_script)
    if actual_dataset_script_blob_id != expected_dataset_script_blob_id:
        raise ValueError(
            "dataset loader Git blob mismatch: "
            f"{actual_dataset_script_blob_id} != {expected_dataset_script_blob_id}"
        )
    sample_rate = extract_audio_sample_rate(dataset_script)
    return inventory, verified_rows, sample_rate, actual_dataset_script_blob_id


def read_tsv(path: Path) -> list[tuple[str, str, str, str, str, int, str]]:
    rows = []
    with path.open(encoding="utf-8", newline="") as source:
        # The pinned upstream loader uses literal tab splitting; quote characters
        # in transcripts are data, not TSV quoting syntax.
        reader = csv.reader(source, delimiter="\t", quoting=csv.QUOTE_NONE)
        for line_number, fields in enumerate(reader, 1):
            if len(fields) != 7:
                raise ValueError(f"{path}:{line_number}: expected exactly seven fields")
            sample_id, filename, raw_text, text, tokens, samples, gender = (
                value.strip() for value in fields
            )
            if not sample_id.isdigit():
                raise ValueError(f"{path}:{line_number}: invalid audio-sample ID")
            pure_filename = PurePosixPath(filename)
            if (
                not filename
                or pure_filename.name != filename
                or pure_filename.suffix.lower() != ".wav"
            ):
                raise ValueError(f"{path}:{line_number}: invalid audio filename")
            if not raw_text or not text:
                raise ValueError(f"{path}:{line_number}: blank transcript")
            try:
                num_samples = int(samples)
            except ValueError as exc:
                raise ValueError(f"{path}:{line_number}: invalid num_samples") from exc
            if num_samples <= 0:
                raise ValueError(f"{path}:{line_number}: nonpositive num_samples")
            if gender not in GENDER_BY_SOURCE_LABEL:
                raise ValueError(f"{path}:{line_number}: unsupported gender label {gender}")
            rows.append(
                (sample_id, filename, raw_text, text, tokens, num_samples, gender)
            )
    return rows


def build(
    inventory_path: Path,
    retrieval_manifest_path: Path,
    dataset_script: Path,
    dataset_script_source_path: str,
    dataset_script_blob_id: str,
    output_manifest: Path,
    output_summary: Path,
) -> dict[str, Any]:
    inventory, retrieval_rows, sample_rate, actual_script_blob = verify_inputs(
        inventory_path,
        retrieval_manifest_path,
        dataset_script,
        dataset_script_blob_id,
    )
    revision = str(inventory["resolved_revision"])
    audio_by_split = {
        metadata_split(str(row["path"]).removesuffix(".tar.gz") + ".tsv"): row
        for row in inventory["collections"]["raw_audio"]
    }

    output_manifest.parent.mkdir(parents=True, exist_ok=True)
    temporary = output_manifest.with_suffix(output_manifest.suffix + ".tmp")
    row_ids: set[str] = set()
    audio_member_keys: set[str] = set()
    filename_counts: Counter[str] = Counter()
    text_counts: Counter[str] = Counter()
    split_counts: Counter[str] = Counter()
    split_seconds: Counter[str] = Counter()
    gender_counts: Counter[str] = Counter()
    gender_seconds: Counter[str] = Counter()
    total_seconds = 0.0

    with temporary.open("w", encoding="utf-8") as output:
        for retrieval in sorted(retrieval_rows, key=lambda row: row["source_path"]):
            split = metadata_split(str(retrieval["source_path"]))
            archive = audio_by_split[split]
            for sample_id, filename, raw_text, text, tokens, num_samples, source_gender in read_tsv(
                retrieval["_local_path"]
            ):
                row_id = f"{SOURCE}:{split}:{PurePosixPath(filename).stem.lower()}"
                member_key = f"{split}/{filename}"
                if row_id in row_ids:
                    raise ValueError(f"duplicate canonical row ID: {row_id}")
                if member_key in audio_member_keys:
                    raise ValueError(f"duplicate archive member key: {member_key}")
                row_ids.add(row_id)
                audio_member_keys.add(member_key)

                duration_sec = num_samples / sample_rate
                gender = GENDER_BY_SOURCE_LABEL[source_gender]
                normalized_text = normalize_text(text)
                filename_counts[filename] += 1
                text_counts[normalized_text] += 1
                split_counts[split] += 1
                split_seconds[split] += duration_sec
                gender_counts[gender] += 1
                gender_seconds[gender] += duration_sec
                total_seconds += duration_sec
                row = {
                    "id": row_id,
                    "source": SOURCE,
                    "repo_id": inventory["repo_id"],
                    "config": inventory["config"],
                    "source_sample_id": int(sample_id),
                    "source_audio_filename": filename,
                    "source_metadata_split": split,
                    "split": HF_SPLIT_BY_METADATA_SPLIT[split],
                    "tier": "clean_tts_candidate_metadata_only",
                    "audio_available": False,
                    "audio_path": None,
                    "audio_resolution_status": "source_archive_not_retrieved",
                    "source_audio_archive_path": archive["path"],
                    "source_audio_archive_lfs_sha256": archive["lfs_sha256"],
                    "source_audio_archive_member": filename,
                    "duration_sec": duration_sec,
                    "duration_source": "upstream_num_samples_and_pinned_loader_sample_rate",
                    "num_samples": num_samples,
                    "sample_rate": sample_rate,
                    "channels": None,
                    "audio_file_sha256": None,
                    "pcm_sha256": None,
                    "text": normalized_text,
                    "raw_transcription": raw_text,
                    "upstream_transcription": text,
                    "upstream_tokens": tokens,
                    "transcript_source": "revision_pinned_upstream_tsv",
                    "transcript_language": "ne",
                    "transcript_status": "source_provided_unreviewed",
                    "speaker_global_id": None,
                    "speaker_identity_quality": "unresolved",
                    "speaker_identity_status": "not_provided_by_source_metadata",
                    "gender": gender,
                    "gender_source_label": source_gender,
                    "gender_status": "upstream_utterance_label_unreviewed",
                    "genre": "read_speech",
                    "source_url": f"https://huggingface.co/datasets/{inventory['repo_id']}",
                    "metadata_retrieval_id": retrieval["retrieval_id"],
                    "metadata_file_sha256": retrieval["sha256"],
                    "license": EXPECTED_LICENSE,
                    "rights_status": RIGHTS_STATUS,
                    "rights_evidence": (
                        f"hf:{inventory['repo_id']}@{revision}:license_tag:{EXPECTED_LICENSE}"
                    ),
                    "quality_status": "not_audited",
                    "music_noise_status": "not_audited",
                    "listening_review_status": "not_started",
                    "cross_corpus_dedupe_status": "not_started",
                    "pipeline_version": BUILDER_VERSION,
                    "source_manifest_revision": revision,
                    "dataset_loader_source_path": dataset_script_source_path,
                    "dataset_loader_git_blob_sha1": actual_script_blob,
                    "acceptance_status": "candidate_audio_unretrieved",
                    "final_accepted": False,
                    "counted_hours": 0.0,
                }
                output.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    temporary.replace(output_manifest)

    summary = {
        "status": "complete",
        "builder_version": BUILDER_VERSION,
        "generated_at": now(),
        "source": SOURCE,
        "repo_id": inventory["repo_id"],
        "config": inventory["config"],
        "revision": revision,
        "inventory": str(inventory_path.resolve()),
        "inventory_sha256": sha256_file(inventory_path),
        "retrieval_manifest": str(retrieval_manifest_path.resolve()),
        "retrieval_manifest_sha256": sha256_file(retrieval_manifest_path),
        "dataset_loader": str(dataset_script.resolve()),
        "dataset_loader_source_path": dataset_script_source_path,
        "dataset_loader_sha256": sha256_file(dataset_script),
        "dataset_loader_git_blob_sha1": actual_script_blob,
        "sample_rate": sample_rate,
        "manifest": str(output_manifest.resolve()),
        "manifest_sha256": sha256_file(output_manifest),
        "rows": len(row_ids),
        "metadata_hours": round(total_seconds / 3600.0, 6),
        "by_metadata_split": {
            split: {
                "rows": split_counts[split],
                "hours": round(split_seconds[split] / 3600.0, 6),
            }
            for split in sorted(split_counts)
        },
        "by_upstream_gender_label": {
            gender: {
                "rows": gender_counts[gender],
                "hours": round(gender_seconds[gender] / 3600.0, 6),
            }
            for gender in sorted(gender_counts)
        },
        "unique_row_ids": len(row_ids),
        "unique_archive_member_keys": len(audio_member_keys),
        "duplicate_filename_groups_across_splits": sum(
            count > 1 for count in filename_counts.values()
        ),
        "internal_duplicate_text_groups": sum(
            count > 1 for count in text_counts.values()
        ),
        "unresolved_audio_rows": len(row_ids),
        "exact_audio_fingerprint_rows": 0,
        "verified_individual_speakers": 0,
        "license": EXPECTED_LICENSE,
        "rights_status": RIGHTS_STATUS,
        "quality_status": "not_audited",
        "music_noise_status": "not_audited",
        "listening_review_status": "not_started",
        "cross_corpus_dedupe_status": "not_started",
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "Metadata duration is gross opportunity only. Rows count only after audio "
            "retrieval and every acceptance contract gate pass."
        ),
    }
    write_json_atomic(output_summary, summary)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--retrieval-manifest", type=Path, required=True)
    parser.add_argument("--dataset-script", type=Path, required=True)
    parser.add_argument("--dataset-script-source-path", default="fleurs.py")
    parser.add_argument("--dataset-script-blob-id", required=True)
    parser.add_argument("--output-manifest", type=Path, required=True)
    parser.add_argument("--output-summary", type=Path, required=True)
    parser.add_argument("--job", type=Path, required=True)
    args = parser.parse_args()

    started_at = now()
    job = {
        "job_id": args.job.stem,
        "kind": "canonical_source_metadata_manifest_build",
        "status": "running",
        "host": socket.gethostname(),
        "pid": os.getpid(),
        "command": sys.argv,
        "builder_version": BUILDER_VERSION,
        "source": SOURCE,
        "inventory": str(args.inventory.resolve()),
        "retrieval_manifest": str(args.retrieval_manifest.resolve()),
        "dataset_script": str(args.dataset_script.resolve()),
        "output_manifest": str(args.output_manifest.resolve()),
        "output_summary": str(args.output_summary.resolve()),
        "started_at": started_at,
        "updated_at": started_at,
        "counted_hours": 0.0,
    }
    write_json_atomic(args.job, job)
    try:
        summary = build(
            args.inventory,
            args.retrieval_manifest,
            args.dataset_script,
            args.dataset_script_source_path,
            args.dataset_script_blob_id,
            args.output_manifest,
            args.output_summary,
        )
    except Exception as exc:
        job.update(
            status="failed",
            updated_at=now(),
            finished_at=now(),
            error=f"{type(exc).__name__}: {exc}"[:1000],
        )
        write_json_atomic(args.job, job)
        raise
    job.update(
        status="complete",
        updated_at=now(),
        finished_at=now(),
        rows=summary["rows"],
        metadata_hours=summary["metadata_hours"],
        final_accepted_hours=0.0,
        output_manifest_sha256=summary["manifest_sha256"],
        output_summary_sha256=sha256_file(args.output_summary),
    )
    write_json_atomic(args.job, job)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
