#!/usr/bin/env python3
"""Verify the uploaded Nepali TTS-ready dataset can be loaded from the Hub."""
from __future__ import annotations

import io
import json
import os
import tarfile
from pathlib import Path

import soundfile as sf
from huggingface_hub import HfApi, hf_hub_download

REPO_ID = "voidash/nepali-tts-ready"
REPO_TYPE = "dataset"


def main() -> int:
    token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN")
    api = HfApi(token=token)

    # Check repo files
    files = {f.path for f in api.list_repo_tree(repo_id=REPO_ID, repo_type=REPO_TYPE, recursive=True)}
    shards = sorted([p for p in files if p.startswith("audio_shards/shard_") and p.endswith(".tar")])
    print(f"shards in repo: {len(shards)} / 126")
    if len(shards) != 126:
        print("ERROR: not all shards uploaded")
        return 1

    for required in ["README.md", "dataset_info.json", "metadata.jsonl"]:
        if required not in files:
            print(f"ERROR: missing {required}")
            return 1
        print(f"{required}: present")

    if any(p.startswith("audio/") for p in files):
        print("WARNING: stale audio/ folder still present")

    # Download one small shard and decode a few samples
    print("\nDownloading a shard and decoding samples...")
    shard_path = shards[0]
    local_shard = hf_hub_download(repo_id=REPO_ID, filename=shard_path, repo_type=REPO_TYPE, local_dir="/tmp/hf_verify")
    with tarfile.open(local_shard, "r") as tar:
        members = tar.getmembers()
        for i in range(3):
            json_member = members[i * 2]
            bin_member = members[i * 2 + 1]
            meta = json.loads(tar.extractfile(json_member).read())
            audio_bytes = tar.extractfile(bin_member).read()
            arr, sr = sf.read(io.BytesIO(audio_bytes), dtype="float32")
            print(f"  sample {i}: id={meta.get('id')} sr={sr} len={len(arr)} text={meta.get('text','')[:60]}...")

    print("\nVerification passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
