#!/usr/bin/env python3
"""Finalize the HuggingFace repo after all audio shards are uploaded.

- Re-upload README.md and dataset_info.json (overwrites stale versions)
- Upload metadata.jsonl if not present
- Remove stale top-level `audio/` tree left over from an earlier file-based upload
"""
from __future__ import annotations

import os
from pathlib import Path

from huggingface_hub import HfApi

REPO_ID = "voidash/nepali-tts-ready"
REPO_TYPE = "dataset"
UPLOAD_DIR = Path("/Volumes/T9/asr_work/tts_ready_sharded_upload_20260615")


def main() -> int:
    token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN")
    api = HfApi(token=token)

    # Overwrite README and dataset_info.json
    for rel in ["README.md", "dataset_info.json"]:
        local = UPLOAD_DIR / rel
        print(f"uploading/overwriting {rel} ({local.stat().st_size} bytes)")
        api.upload_file(
            path_or_fileobj=str(local),
            path_in_repo=rel,
            repo_id=REPO_ID,
            repo_type=REPO_TYPE,
        )

    # Upload metadata.jsonl if missing
    files = {f.path for f in api.list_repo_tree(repo_id=REPO_ID, repo_type=REPO_TYPE, recursive=True)}
    if "metadata.jsonl" not in files:
        local = UPLOAD_DIR / "metadata.jsonl"
        print(f"uploading {local.name} ({local.stat().st_size/1e9:.2f} GB)")
        api.upload_file(
            path_or_fileobj=str(local),
            path_in_repo="metadata.jsonl",
            repo_id=REPO_ID,
            repo_type=REPO_TYPE,
        )
    else:
        print("metadata.jsonl already present")

    # Delete stale audio/ folder from old file-based upload
    if any(p.startswith("audio/") for p in files):
        print("deleting stale audio/ folder from repo")
        api.delete_folder(path_in_repo="audio", repo_id=REPO_ID, repo_type=REPO_TYPE)
    else:
        print("no stale audio/ folder found")

    # Optionally remove stale upload.log if present
    if "upload.log" in files:
        print("deleting stale upload.log")
        api.delete_file(path_in_repo="upload.log", repo_id=REPO_ID, repo_type=REPO_TYPE)

    print("finalize complete")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
