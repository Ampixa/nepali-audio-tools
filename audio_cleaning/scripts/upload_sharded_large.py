#!/usr/bin/env python3
"""Upload the sharded TTS-ready dataset folder using upload_large_folder."""
from __future__ import annotations

import os
from pathlib import Path

from huggingface_hub import HfApi


def main() -> int:
    folder = Path("/Volumes/T9/asr_work/tts_ready_sharded_upload_20260615")
    repo_id = "voidash/nepali-tts-ready"
    token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN")
    api = HfApi(token=token)
    # Disable hf-transfer: upload_large_folder is much faster with Python requests
    # when uploading a modest number of large shards, because it can run many
    # LFS uploaders in parallel instead of a single Rust uploader.
    os.environ["HF_HUB_ENABLE_HF_TRANSFER"] = "0"
    print(f"Uploading {folder} to {repo_id}")
    api.upload_large_folder(
        repo_id=repo_id,
        repo_type="dataset",
        folder_path=str(folder),
    )
    print("Upload complete")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
