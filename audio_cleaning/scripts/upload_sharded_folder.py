#!/usr/bin/env python3
"""Upload the sharded TTS-ready dataset folder to HuggingFace."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from huggingface_hub import HfApi


def main() -> int:
    folder = Path("/Volumes/T9/asr_work/tts_ready_sharded_upload_20260615")
    repo_id = "voidash/nepali-tts-ready"
    token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN")
    api = HfApi(token=token)
    print(f"Uploading {folder} to {repo_id}")
    api.upload_folder(
        repo_id=repo_id,
        repo_type="dataset",
        folder_path=str(folder),
        commit_message="Upload Nepali TTS-ready dataset v1 (sharded, 515k rows, 1011h)",
        commit_description="Audio packaged in WebDataset tar shards to avoid Hub API rate limits.",
    )
    print("Upload complete")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
