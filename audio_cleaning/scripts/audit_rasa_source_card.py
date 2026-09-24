#!/usr/bin/env python3
"""Audit pinned Rasa Nepali schema and opportunity claims from its source card."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import socket
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml


AUDIT_VERSION = "rasa_nepali_source_card_v1"
EXPECTED_REPO = "ai4bharat/Rasa"
EXPECTED_CONFIG = "Nepali"
EXPECTED_LICENSE = "cc-by-4.0"
EXPECTED_FEATURES = [
    ("filename", "string"),
    ("text", "string"),
    ("language", "string"),
    ("gender", "string"),
    ("style", "string"),
    ("duration", "string"),
    ("wav_path", "string"),
    ("audio", "audio"),
]
SPEAKER_ROW = re.compile(
    r"^\|\s*Nepali\s*\|\s*(Female|Male)\s*\|\s*([0-9]+(?:\.[0-9]+)?)\s*"
    r"\|\s*([0-9,]+)\s*\|\s*$",
    re.MULTILINE,
)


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


def front_matter(text: str) -> dict[str, Any]:
    if not text.startswith("---\n"):
        raise ValueError("source card has no YAML front matter")
    end = text.find("\n---\n", 4)
    if end < 0:
        raise ValueError("source card YAML front matter is unterminated")
    value = yaml.safe_load(text[4:end])
    if not isinstance(value, dict):
        raise ValueError("source card YAML front matter is not an object")
    return value


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, 1):
            if not line.strip():
                continue
            value = json.loads(line)
            if not isinstance(value, dict):
                raise ValueError(f"{path}:{line_number}: expected object")
            rows.append(value)
    return rows


def audit(
    inventory_path: Path,
    retrieval_manifest_path: Path,
    source_card: Path,
    output_path: Path,
) -> dict[str, Any]:
    inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
    if inventory.get("status") != "verified":
        raise ValueError("Rasa inventory is not verified")
    if inventory.get("repo_id") != EXPECTED_REPO:
        raise ValueError("unexpected Rasa repository")
    if inventory.get("expected_license") != EXPECTED_LICENSE:
        raise ValueError("unexpected Rasa license")
    if inventory.get("parquet_file_count") != 64:
        raise ValueError("unexpected Rasa Nepali shard count")

    support = inventory.get("support_files") or []
    expected_readme = next(
        (row for row in support if row.get("path") == "README.md"), None
    )
    if expected_readme is None:
        raise ValueError("Rasa inventory has no README metadata")
    retrieval_rows = read_jsonl(retrieval_manifest_path)
    if len(retrieval_rows) != 1 or retrieval_rows[0].get("source_path") != "README.md":
        raise ValueError("Rasa support retrieval does not exactly contain README.md")
    retrieval = retrieval_rows[0]
    if retrieval.get("status") != "verified":
        raise ValueError("Rasa README retrieval is not verified")
    if Path(str(retrieval.get("local_path") or "")).resolve() != source_card.resolve():
        raise ValueError("Rasa README retrieval path mismatch")
    if source_card.stat().st_size != int(expected_readme["size"]):
        raise ValueError("Rasa README size mismatch")
    if git_blob_sha1(source_card) != expected_readme["blob_id"]:
        raise ValueError("Rasa README Git blob mismatch")
    if sha256_file(source_card) != retrieval.get("sha256"):
        raise ValueError("Rasa README SHA-256 mismatch")

    text = source_card.read_text(encoding="utf-8")
    metadata = front_matter(text)
    configs = metadata.get("dataset_info")
    if not isinstance(configs, list):
        raise ValueError("Rasa source card has no dataset_info list")
    matches = [row for row in configs if row.get("config_name") == EXPECTED_CONFIG]
    if len(matches) != 1:
        raise ValueError("Rasa source card does not have exactly one Nepali config")
    config = matches[0]
    features = [
        (str(row.get("name")), str(row.get("dtype")))
        for row in config.get("features") or []
    ]
    if features != EXPECTED_FEATURES:
        raise ValueError("Rasa Nepali feature schema mismatch")
    split_examples = {
        str(row.get("name")): int(row.get("num_examples"))
        for row in config.get("splits") or []
    }
    if split_examples != {"train": 28128, "test": 3127}:
        raise ValueError("Rasa Nepali source-card split counts mismatch")
    if int(config.get("download_size")) != int(inventory["parquet_bytes"]):
        raise ValueError("Rasa source-card download size and inventory differ")
    if metadata.get("license") != EXPECTED_LICENSE:
        raise ValueError("Rasa source-card license mismatch")
    if "text-to-speech" not in set(metadata.get("task_categories") or []):
        raise ValueError("Rasa source card does not declare text-to-speech")
    if "48 KHz, Mono" not in text:
        raise ValueError("Rasa source card lacks 48 KHz mono evidence")

    speaker_rows = {}
    for gender, hours, utterances in SPEAKER_ROW.findall(text):
        if gender in speaker_rows:
            raise ValueError(f"duplicate Rasa Nepali {gender} source-card row")
        speaker_rows[gender] = {
            "source_speaker_lane": f"rasa_nepali_{gender.lower()}",
            "gender": "F" if gender == "Female" else "M",
            "hours": float(hours),
            "utterances": int(utterances.replace(",", "")),
            "speaker_identity_status": "source_card_single_gender_lane",
        }
    if set(speaker_rows) != {"Female", "Male"}:
        raise ValueError("Rasa source card lacks both Nepali speaker lanes")
    total_utterances = sum(row["utterances"] for row in speaker_rows.values())
    if total_utterances != sum(split_examples.values()):
        raise ValueError("Rasa speaker and split utterance totals differ")
    total_hours = sum(row["hours"] for row in speaker_rows.values())

    summary = {
        "status": "verified",
        "audit_version": AUDIT_VERSION,
        "generated_at": now(),
        "source": "rasa_nepali",
        "repo_id": inventory["repo_id"],
        "revision": inventory["resolved_revision"],
        "config": EXPECTED_CONFIG,
        "inventory": str(inventory_path.resolve()),
        "inventory_sha256": sha256_file(inventory_path),
        "retrieval_manifest": str(retrieval_manifest_path.resolve()),
        "retrieval_manifest_sha256": sha256_file(retrieval_manifest_path),
        "source_card": str(source_card.resolve()),
        "source_card_sha256": sha256_file(source_card),
        "source_card_git_blob_sha1": git_blob_sha1(source_card),
        "license": "CC-BY-4.0",
        "task": "text-to-speech",
        "sample_rate": 48000,
        "channels": 1,
        "parquet_files": inventory["parquet_file_count"],
        "parquet_bytes": inventory["parquet_bytes"],
        "parquet_retrieval_status": "not_retrieved_to_remote_worker",
        "split_examples": split_examples,
        "candidate_rows": total_utterances,
        "candidate_hours": round(total_hours, 6),
        "speaker_lanes": speaker_rows,
        "source_speaker_lanes": 2,
        "row_level_speaker_mapping_status": "not_retrieved",
        "audio_fingerprint_status": "not_retrieved",
        "cross_corpus_dedupe_status": "not_started",
        "quality_status": "not_audited",
        "music_noise_status": "not_audited",
        "listening_review_status": "not_started",
        "final_accepted_hours": 0.0,
        "counted_hours": 0.0,
        "counting_rule": (
            "Source-card hours are gross candidate opportunity only. Count rows only "
            "after authorized remote retrieval and every acceptance contract gate pass."
        ),
    }
    write_json_atomic(output_path, summary)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--retrieval-manifest", type=Path, required=True)
    parser.add_argument("--source-card", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--job", type=Path, required=True)
    args = parser.parse_args()

    started_at = now()
    job = {
        "job_id": args.job.stem,
        "kind": "rasa_nepali_source_card_audit",
        "status": "running",
        "host": socket.gethostname(),
        "pid": os.getpid(),
        "command": sys.argv,
        "inventory": str(args.inventory.resolve()),
        "retrieval_manifest": str(args.retrieval_manifest.resolve()),
        "source_card": str(args.source_card.resolve()),
        "output": str(args.output.resolve()),
        "started_at": started_at,
        "updated_at": started_at,
        "counted_hours": 0.0,
    }
    write_json_atomic(args.job, job)
    try:
        summary = audit(
            args.inventory,
            args.retrieval_manifest,
            args.source_card,
            args.output,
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
        candidate_rows=summary["candidate_rows"],
        candidate_hours=summary["candidate_hours"],
        final_accepted_hours=0.0,
        output_sha256=sha256_file(args.output),
    )
    write_json_atomic(args.job, job)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
