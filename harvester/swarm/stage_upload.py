#!/usr/bin/env python3
"""Upload staged harvest shards to a private HF dataset and verify them against what the Hub reports.

usage:  stage_upload.py REPO_ID STAGE_DIR
STAGE_DIR layout:  data/<host>/<host>-NNNNN.tar   index/<host>.jsonl   README.md
Uses upload_large_folder (resumable: re-running continues where it stopped). Afterwards every local file is checked
against the Hub tree: size, and sha256 for LFS files. Exits 1 if anything is missing or differs, so a "success"
message can never hide a refused upload (the 2026-09-08 archive logged UPLOADED while the Hub had rejected it).
"""
import hashlib
import sys
from pathlib import Path

from huggingface_hub import HfApi


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    repo, stage = sys.argv[1], Path(sys.argv[2])
    api = HfApi()
    api.create_repo(repo, repo_type="dataset", private=True, exist_ok=True)
    api.upload_large_folder(repo_id=repo, folder_path=str(stage), repo_type="dataset")
    remote = {}
    for e in api.list_repo_tree(repo, repo_type="dataset", recursive=True, expand=True):
        if getattr(e, "size", None) is not None:
            lfs = getattr(e, "lfs", None)
            remote[e.path] = (e.size, getattr(lfs, "sha256", None) if lfs else None)
    local = [p for p in stage.rglob("*") if p.is_file() and ".cache" not in p.parts]
    bad = []
    for p in sorted(local):
        rel = p.relative_to(stage).as_posix()
        if rel not in remote:
            bad.append(f"MISSING on hub: {rel}")
            continue
        size, rsha = remote[rel]
        if size != p.stat().st_size:
            bad.append(f"SIZE differs: {rel} local={p.stat().st_size} hub={size}")
        elif rsha and rsha != sha256(p):
            bad.append(f"SHA256 differs: {rel}")
    print(f"verified {len(local) - len(bad)}/{len(local)} files against the hub tree of {repo}")
    for b in bad:
        print("  " + b)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
