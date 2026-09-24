#!/usr/bin/env python3
"""Prove whether the private voidash package is an additive corpus or a v6 mirror."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import socket
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDIT_VERSION = "voidash_nepali_speech_package_identity_v1"
EXPECTED_REPO = "voidash/nepali-speech-corpus-v4"
EXPECTED_REVISION = "46fa3071fc56b27b9f1f0f6a102585bb81606f42"
V6_SEGMENTS_SHA256 = "e6898ee511c77066a840d4d0e48842d89c53083b8a908e1480792fa6757e434c"
V6_SPEAKERS_SHA256 = "9701e7e6cc2e2a465ace338cc58172ba59d1059b4b6ed1b3083078cf3d0a190f"
CARD_ROWS_RE = re.compile(r"([0-9,]+)\s+segments")
CARD_HOURS_RE = re.compile(r"\*\*([0-9,]+)h\*\* of Nepali speech")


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


def audit(
    inventory_path: Path,
    retrieval_manifest_path: Path,
    source_card: Path,
    output: Path,
) -> dict[str, Any]:
    inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
    if inventory.get("status") != "verified":
        raise ValueError("voidash inventory is not verified")
    if inventory.get("repo_id") != EXPECTED_REPO:
        raise ValueError("unexpected voidash repository")
    if inventory.get("resolved_revision") != EXPECTED_REVISION:
        raise ValueError("unexpected voidash revision")
    if inventory.get("license_tags") != [] or inventory.get("expected_license") is not None:
        raise ValueError("voidash missing-license state changed")
    if inventory.get("repository_files") != 51:
        raise ValueError("voidash repository file count changed")
    if inventory.get("private") is not True:
        raise ValueError("voidash package is no longer recorded as private")

    files = {row["path"]: row for row in inventory["files"]}
    if len(files) != 51:
        raise ValueError("voidash inventory paths are not unique")
    segments = files.get("data/segments.parquet")
    speakers = files.get("data/speakers.parquet")
    if segments is None or segments.get("lfs_sha256") != V6_SEGMENTS_SHA256:
        raise ValueError("voidash segment index is not exact frozen v6")
    if speakers is None or speakers.get("lfs_sha256") != V6_SPEAKERS_SHA256:
        raise ValueError("voidash speaker index is not exact frozen v6")

    retrieval_rows = read_jsonl(retrieval_manifest_path)
    if len(retrieval_rows) != 1 or retrieval_rows[0].get("source_path") != "README.md":
        raise ValueError("voidash retrieval must contain only README.md")
    retrieval = retrieval_rows[0]
    readme = files["README.md"]
    if retrieval.get("status") != "verified":
        raise ValueError("voidash README retrieval is not verified")
    if Path(str(retrieval.get("local_path") or "")).resolve() != source_card.resolve():
        raise ValueError("voidash README path mismatch")
    if source_card.stat().st_size != int(readme["size"]):
        raise ValueError("voidash README size mismatch")
    if git_blob_sha1(source_card) != readme["blob_id"]:
        raise ValueError("voidash README Git blob mismatch")
    if sha256_file(source_card) != retrieval.get("sha256"):
        raise ValueError("voidash README SHA-256 mismatch")

    text = source_card.read_text(encoding="utf-8")
    row_match = CARD_ROWS_RE.search(text)
    hours_match = CARD_HOURS_RE.search(text)
    if "queryable (v5)" not in text or row_match is None or hours_match is None:
        raise ValueError("voidash source-card stale-baseline claims changed")
    card_rows = int(row_match.group(1).replace(",", ""))
    card_hours = float(hours_match.group(1).replace(",", ""))

    shard_counts: Counter[str] = Counter()
    shard_bytes: Counter[str] = Counter()
    for path, row in files.items():
        parts = Path(path).parts
        if len(parts) == 3 and parts[0] == "audio" and path.endswith(".parquet"):
            shard_counts[parts[1]] += 1
            shard_bytes[parts[1]] += int(row["size"])
            if len(str(row.get("lfs_sha256") or "")) != 64:
                raise ValueError(f"voidash audio shard lacks LFS hash: {path}")
    expected_counts = {"asr": 16, "clean_tts": 19, "new_crawl": 2, "sushant": 10}
    if dict(sorted(shard_counts.items())) != expected_counts:
        raise ValueError("voidash audio shard families changed")

    summary = {
        "status": "verified_nonadditive_v6_mirror",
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
        "repository_files": inventory["repository_files"],
        "repository_bytes": inventory["repository_bytes"],
        "private": True,
        "declared_license": None,
        "rights_status": "unknown_do_not_train",
        "segment_index_lfs_sha256": segments["lfs_sha256"],
        "speaker_index_lfs_sha256": speakers["lfs_sha256"],
        "package_identity_status": "exact_frozen_v6_index_hashes",
        "audio_shard_counts": dict(sorted(shard_counts.items())),
        "audio_shard_bytes": dict(sorted(shard_bytes.items())),
        "audio_payload_retrieval_status": "not_retrieved_not_required_for_identity",
        "source_card_baseline_label": "v5",
        "source_card_claimed_rows": card_rows,
        "source_card_claimed_hours": card_hours,
        "source_card_status": "stale_conflicts_with_exact_v6_index_hashes",
        "authoritative_frozen_v6_rows": 791762,
        "authoritative_frozen_v6_hours": 1773.804584,
        "prior_disjoint_additive_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "Exact frozen-v6 segment and speaker index hashes prove package identity. "
            "This private mirror is not an additive source, regardless of stale card totals."
        ),
    }
    write_json_atomic(output, summary)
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
        "kind": "voidash_nepali_speech_package_identity",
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
        final_accepted_hours=0.0,
    )
    write_json_atomic(args.job, job)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
