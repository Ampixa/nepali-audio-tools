#!/usr/bin/env python3
"""Upload the sharded TTS-ready dataset using parallel upload_file calls."""
from __future__ import annotations

import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from huggingface_hub import HfApi


def upload_one(args: tuple[Path, Path, str, set]) -> tuple[str, float]:
    local_path, repo_root, repo_id, existing = args
    token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN")
    api = HfApi(token=token)
    rel = local_path.relative_to(repo_root).as_posix()
    if rel in existing:
        print(f"skip existing {rel}")
        return rel, 0.0
    start = time.time()
    api.upload_file(
        path_or_fileobj=str(local_path),
        path_in_repo=rel,
        repo_id=repo_id,
        repo_type="dataset",
    )
    elapsed = time.time() - start
    size_mb = local_path.stat().st_size / 1e6
    print(f"uploaded {rel}: {size_mb:.1f} MB in {elapsed:.1f}s ({size_mb/elapsed:.2f} MB/s)")
    return rel, elapsed


def main() -> int:
    repo_root = Path("/Volumes/T9/asr_work/tts_ready_sharded_upload_20260615")
    repo_id = "voidash/nepali-tts-ready"
    workers = int(os.environ.get("UPLOAD_WORKERS", "6"))

    # Enable hf-transfer (Rust-based uploads); much less prone to connection leaks.
    os.environ["HF_HUB_ENABLE_HF_TRANSFER"] = "1"

    token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN")
    api = HfApi(token=token)

    files = sorted(repo_root.rglob("*"))
    files = [
        f for f in files
        if f.is_file()
        and f.name != ".gitattributes"
        and ".cache" not in f.parts
        and not any(p.startswith(".") for p in f.relative_to(repo_root).parts)
    ]

    # Skip files already present in the remote repo.
    existing = {f.path for f in api.list_repo_tree(repo_id=repo_id, repo_type="dataset", recursive=True)}
    to_upload = [f for f in files if f.relative_to(repo_root).as_posix() not in existing]
    skipped = len(files) - len(to_upload)
    print(f"Uploading {len(to_upload)} files from {repo_root} to {repo_id} with {workers} workers ({skipped} already present)")

    start = time.time()
    with ThreadPoolExecutor(max_workers=workers) as exe:
        futures = [exe.submit(upload_one, (f, repo_root, repo_id, existing)) for f in to_upload]
        for fut in as_completed(futures):
            try:
                fut.result()
            except Exception as e:
                print(f"ERROR: {e}", file=sys.stderr)
                raise
    elapsed = time.time() - start
    total_gb = sum(f.stat().st_size for f in to_upload) / 1e9
    print(f"All done: {total_gb:.2f} GB in {elapsed:.1f}s ({total_gb/elapsed*60:.2f} GB/min)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
