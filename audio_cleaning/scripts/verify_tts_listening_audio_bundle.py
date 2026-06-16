#!/usr/bin/env python3
"""Verify the local audio bundle for the consolidated TTS listening queue."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_MASTER = CATALOG / "tts_listening_master_queue_20260613.tsv"
DEFAULT_BUNDLE = CATALOG / "tts_listening_master_audio_20260613"
DEFAULT_OUT = DEFAULT_BUNDLE / "audio_bundle_summary.json"


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--master", type=Path, default=DEFAULT_MASTER)
    parser.add_argument("--bundle-dir", type=Path, default=DEFAULT_BUNDLE)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    master_rows = read_tsv(args.master)
    manifest_path = args.bundle_dir / "audio_bundle_manifest.jsonl"
    manifest_rows = read_jsonl(manifest_path)
    by_id = {row["master_review_id"]: row for row in manifest_rows}
    missing: list[dict[str, str]] = []
    mismatched: list[dict[str, str]] = []
    checked = 0
    total_bytes = 0

    for row in master_rows:
        master_id = row["master_review_id"]
        manifest = by_id.get(master_id)
        if manifest is None:
            missing.append({"master_review_id": master_id, "reason": "missing_manifest_row"})
            continue
        local_path = args.bundle_dir / str(manifest["local_relpath"])
        if not local_path.exists() or local_path.stat().st_size == 0:
            missing.append({"master_review_id": master_id, "reason": "missing_audio_file", "path": str(local_path)})
            continue
        if local_path.stat().st_size != int(manifest["bytes"]):
            mismatched.append({"master_review_id": master_id, "reason": "bytes", "path": str(local_path)})
            continue
        actual_sha = sha256(local_path)
        if actual_sha != manifest["sha256"]:
            mismatched.append({"master_review_id": master_id, "reason": "sha256", "path": str(local_path)})
            continue
        checked += 1
        total_bytes += local_path.stat().st_size

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready" if not missing and not mismatched and checked == len(master_rows) else "failed",
        "master_rows": len(master_rows),
        "manifest_rows": len(manifest_rows),
        "checked_audio_files": checked,
        "missing_audio_files": len(missing),
        "mismatched_audio_files": len(mismatched),
        "bytes": total_bytes,
        "bundle_dir": str(args.bundle_dir),
        "manifest": str(manifest_path),
        "missing": missing[:20],
        "mismatched": mismatched[:20],
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["status"] == "ready" else 1


if __name__ == "__main__":
    raise SystemExit(main())
