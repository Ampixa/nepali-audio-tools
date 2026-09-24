#!/usr/bin/env python3
"""Audit the minimal Aadarsh Nepali ASR card and its gated-access state."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import socket
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml


AUDIT_VERSION = "aadarsh17_nepali_asr_source_card_v1"
EXPECTED_REPO = "Aadarsh17/nepali-asr-dataset-public"
EXPECTED_REVISION = "32d5055501ef755f5ca52da297b58d03eafb3fa9"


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


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as source:
        return [json.loads(line) for line in source if line.strip()]


def front_matter(text: str) -> tuple[dict[str, Any], str]:
    if not text.startswith("---\n"):
        raise ValueError("source card has no YAML front matter")
    end = text.find("\n---\n", 4)
    if end < 0:
        raise ValueError("source card YAML front matter is unterminated")
    value = yaml.safe_load(text[4:end])
    if not isinstance(value, dict):
        raise ValueError("source card YAML front matter is not an object")
    return value, text[end + 5 :]


def audit(
    inventory_path: Path,
    retrieval_manifest_path: Path,
    source_card: Path,
    access_path: Path,
    output: Path,
) -> dict[str, Any]:
    inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
    if inventory.get("status") != "verified":
        raise ValueError("Aadarsh inventory is not verified")
    if inventory.get("repo_id") != EXPECTED_REPO:
        raise ValueError("unexpected Aadarsh repository")
    if inventory.get("resolved_revision") != EXPECTED_REVISION:
        raise ValueError("unexpected Aadarsh revision")
    if inventory.get("repository_files") != 40:
        raise ValueError("Aadarsh repository file count changed")
    if inventory.get("license_tags") != []:
        raise ValueError("Aadarsh declared-license state changed")
    if inventory.get("gated") != "auto":
        raise ValueError("Aadarsh gate state changed")

    files = {row["path"]: row for row in inventory["files"]}
    arrow = [row for path, row in files.items() if path.startswith("arrow_dataset/data-") and path.endswith(".arrow")]
    if len(arrow) != 34:
        raise ValueError("Aadarsh Arrow shard count changed")
    if any(len(str(row.get("lfs_sha256") or "")) != 64 for row in arrow):
        raise ValueError("Aadarsh Arrow LFS hashes are incomplete")

    retrieval_rows = read_jsonl(retrieval_manifest_path)
    if len(retrieval_rows) != 1 or retrieval_rows[0].get("source_path") != "README.md":
        raise ValueError("Aadarsh support retrieval must contain only README.md")
    retrieval = retrieval_rows[0]
    readme = files["README.md"]
    if retrieval.get("status") != "verified":
        raise ValueError("Aadarsh README retrieval is not verified")
    if Path(str(retrieval.get("local_path") or "")).resolve() != source_card.resolve():
        raise ValueError("Aadarsh README path mismatch")
    if source_card.stat().st_size != int(readme["size"]):
        raise ValueError("Aadarsh README size mismatch")
    if git_blob_sha1(source_card) != readme["blob_id"]:
        raise ValueError("Aadarsh README Git blob mismatch")
    if sha256_file(source_card) != retrieval.get("sha256"):
        raise ValueError("Aadarsh README SHA-256 mismatch")

    metadata, body = front_matter(source_card.read_text(encoding="utf-8"))
    if body.strip():
        raise ValueError("Aadarsh source card gained unreviewed body content")
    if "license" in metadata:
        raise ValueError("Aadarsh source card license state changed")
    dataset_info = metadata.get("dataset_info")
    if not isinstance(dataset_info, dict):
        raise ValueError("Aadarsh source card dataset_info is missing")
    features = [(row.get("name"), row.get("dtype")) for row in dataset_info.get("features") or []]
    if features != [("audio", "large_string"), ("text", "large_string")]:
        raise ValueError("Aadarsh source-card feature schema changed")
    splits = {
        row.get("name"): int(row.get("num_examples"))
        for row in dataset_info.get("splits") or []
    }
    if splits != {"train": 49216}:
        raise ValueError("Aadarsh source-card row count changed")
    if int(dataset_info.get("download_size")) != 2785290:
        raise ValueError("Aadarsh source-card metadata download size changed")
    if int(dataset_info.get("dataset_size")) != 17310317:
        raise ValueError("Aadarsh source-card dataset size changed")

    access = json.loads(access_path.read_text(encoding="utf-8"))
    if access.get("status") != "verified":
        raise ValueError("Aadarsh access audit is not verified")
    if access.get("inventory_sha256") != sha256_file(inventory_path):
        raise ValueError("Aadarsh access audit inventory hash mismatch")
    if access.get("access_status") != "credential_not_authorized" or access.get("http_status") != 403:
        raise ValueError("Aadarsh access gate is no longer fail-closed")
    if access.get("payload_retrieved") is not False:
        raise ValueError("Aadarsh access audit unexpectedly retrieved payload")

    summary = {
        "status": "blocked_missing_access_license_and_provenance",
        "audit_version": AUDIT_VERSION,
        "generated_at": now(),
        "repo_id": EXPECTED_REPO,
        "revision": EXPECTED_REVISION,
        "inventory": str(inventory_path.resolve()),
        "inventory_sha256": sha256_file(inventory_path),
        "retrieval_manifest": str(retrieval_manifest_path.resolve()),
        "retrieval_manifest_sha256": sha256_file(retrieval_manifest_path),
        "source_card": str(source_card.resolve()),
        "source_card_sha256": sha256_file(source_card),
        "source_card_git_blob_sha1": git_blob_sha1(source_card),
        "access_audit": str(access_path.resolve()),
        "access_audit_sha256": sha256_file(access_path),
        "repository_files": inventory["repository_files"],
        "repository_bytes": inventory["repository_bytes"],
        "arrow_shards": len(arrow),
        "arrow_bytes": sum(int(row["size"]) for row in arrow),
        "source_card_rows": 49216,
        "source_card_features": ["audio:large_string", "text:large_string"],
        "declared_license": None,
        "rights_status": "unknown_do_not_train",
        "recording_provenance_status": "absent_from_source_card",
        "speaker_mapping_status": "absent_from_source_card",
        "duration_status": "absent_from_source_card",
        "access_status": access["access_status"],
        "http_status": access["http_status"],
        "payload_retrieved": False,
        "candidate_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "next_action": (
            "Obtain repository access plus explicit original recording provenance "
            "and license evidence before any bounded remote metadata pilot."
        ),
        "counting_rule": (
            "A row-count-only card with no license or recording provenance and a "
            "403 payload gate contributes zero candidate or accepted hours."
        ),
    }
    write_json_atomic(output, summary)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--retrieval-manifest", type=Path, required=True)
    parser.add_argument("--source-card", type=Path, required=True)
    parser.add_argument("--access-audit", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--job", type=Path, required=True)
    args = parser.parse_args()

    started_at = now()
    job = {
        "job_id": args.job.stem,
        "kind": "aadarsh17_nepali_asr_source_card_audit",
        "status": "running",
        "host": socket.gethostname(),
        "pid": os.getpid(),
        "command": sys.argv,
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
            args.access_audit,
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
        output_sha256=sha256_file(args.output),
        candidate_hours=0.0,
        final_accepted_hours=0.0,
    )
    write_json_atomic(args.job, job)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
