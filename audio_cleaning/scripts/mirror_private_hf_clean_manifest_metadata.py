#!/usr/bin/env python3
"""Mirror small private HF clean-manifest metadata files locally.

This intentionally fetches only small metadata files such as manifest.json and
missing_audio.jsonl. It does not download audio tar shards or large row JSONL
manifests.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from huggingface_hub import hf_hub_download


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_TOKEN_FILE = Path.home() / ".fmw"
DEFAULT_REPO_ID = "voidash/nepali-asr-staging"
DEFAULT_PREFIXES = ["clean/v1/youtube_caption_source_audited_k2_20260612"]
DEFAULT_OUT = CATALOG / "private_hf_clean_manifest_metadata_mirror_20260614.json"


def hf_token(path: Path) -> str:
    explicit = os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN")
    if explicit:
        return explicit
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("HF_TOKEN="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit(f"Could not find HF_TOKEN= in {path}")


def copy_hf_file(repo_id: str, filename: str, token: str, out_root: Path) -> dict[str, Any]:
    local = Path(hf_hub_download(repo_id=repo_id, repo_type="dataset", filename=filename, token=token))
    dest = out_root / filename
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(local, dest)
    return {
        "filename": filename,
        "destination": str(dest),
        "bytes": dest.stat().st_size,
        "status": "mirrored",
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--token-file", type=Path, default=DEFAULT_TOKEN_FILE)
    parser.add_argument("--repo-id", default=DEFAULT_REPO_ID)
    parser.add_argument("--prefix", action="append", dest="prefixes")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    token = hf_token(args.token_file)
    prefixes = args.prefixes or DEFAULT_PREFIXES
    mirrored: list[dict[str, Any]] = []
    for prefix in prefixes:
        for name in ("manifest.json", "missing_audio.jsonl"):
            mirrored.append(copy_hf_file(args.repo_id, f"{prefix}/{name}", token, CATALOG / "hf_manifests"))

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "repo_id": args.repo_id,
        "token_source": str(args.token_file),
        "prefixes": prefixes,
        "mirrored_files": mirrored,
        "skipped_large_files": [
            "audio tar shards",
            "files.jsonl",
            "dataset row jsonl manifest",
        ],
        "counting_rule": "Mirroring metadata does not add clean hours; accepted hours still come from the accepted ASR marker.",
    }
    args.out.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(args.out)


if __name__ == "__main__":
    main()
