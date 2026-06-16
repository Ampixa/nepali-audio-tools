#!/usr/bin/env python3
"""Upload a prepared clean ASR shard directory and update the release marker."""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path
from typing import Any

from huggingface_hub import CommitOperationAdd, HfApi, hf_hub_download


def load_json(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected JSON object")
    return data


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-id", default="voidash/nepali-asr-staging")
    parser.add_argument("--repo-type", default="dataset")
    parser.add_argument("--upload-dir", type=Path, required=True)
    parser.add_argument("--shard-root", type=Path, required=True)
    parser.add_argument("--dataset-name", required=True)
    parser.add_argument("--tier", required=True)
    parser.add_argument("--review-status", required=True)
    parser.add_argument("--release-marker", default="clean/releases/nepali_asr_clean_accepted_20260511.json")
    parser.add_argument("--state-file", type=Path, required=True)
    parser.add_argument("--expected-total-hours", type=float, required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN")
    api = HfApi(token=token)
    manifest = load_json(args.upload_dir / "manifest.json")
    rows = int(manifest["rows"])
    hours = float(manifest["hours"])
    missing_audio = int(manifest["missing_audio"])
    if missing_audio:
        raise SystemExit(f"refusing upload with missing_audio={missing_audio}")

    files = sorted(path for path in args.upload_dir.rglob("*") if path.is_file() and not path.name.startswith("._"))
    done = set()
    if args.state_file.exists():
        done = {line.strip() for line in args.state_file.read_text(encoding="utf-8").splitlines() if line.strip()}

    print(f"dataset={args.dataset_name} rows={rows} hours={hours:.6f} files={len(files)}", flush=True)
    for index, path in enumerate(files, 1):
        rel = path.relative_to(args.shard_root).as_posix()
        if rel in done:
            print(f"[{index}/{len(files)}] skip {rel}", flush=True)
            continue
        print(f"[{index}/{len(files)}] upload {rel} bytes={path.stat().st_size}", flush=True)
        if args.dry_run:
            continue
        last_error: Exception | None = None
        for attempt in range(1, 4):
            try:
                api.upload_file(
                    repo_id=args.repo_id,
                    repo_type=args.repo_type,
                    path_or_fileobj=str(path),
                    path_in_repo=rel,
                    commit_message=f"upload {args.dataset_name}: {path.name}",
                )
                args.state_file.parent.mkdir(parents=True, exist_ok=True)
                with args.state_file.open("a", encoding="utf-8") as f:
                    f.write(rel + "\n")
                print(f"[{index}/{len(files)}] done {rel}", flush=True)
                break
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                print(f"[{index}/{len(files)}] attempt {attempt} failed: {exc!r}", flush=True)
                time.sleep(20 * attempt)
        else:
            raise SystemExit(f"failed to upload {rel}: {last_error!r}")

    if args.dry_run:
        print("dry run complete; release marker not updated", flush=True)
        return 0

    release_path = hf_hub_download(
        repo_id=args.repo_id,
        repo_type=args.repo_type,
        filename=args.release_marker,
        token=token,
    )
    release = load_json(Path(release_path))
    datasets = list(release.get("datasets") or [])
    new_entry = {
        "name": args.dataset_name,
        "tier": args.tier,
        "rows": rows,
        "hours": round(hours, 6),
        "hf_prefix": f"clean/v1/{args.dataset_name}",
        "review_status": args.review_status,
    }
    replaced = False
    for i, row in enumerate(datasets):
        if row.get("name") == args.dataset_name or row.get("hf_prefix") == new_entry["hf_prefix"]:
            datasets[i] = new_entry
            replaced = True
            break
    if not replaced:
        datasets.append(new_entry)
    release["datasets"] = datasets
    release["total_hours"] = round(args.expected_total_hours, 4)
    release["status"] = "accepted_for_training_base"

    body = json.dumps(release, ensure_ascii=False, indent=2).encode("utf-8") + b"\n"
    api.create_commit(
        repo_id=args.repo_id,
        repo_type=args.repo_type,
        operations=[
            CommitOperationAdd(
                path_in_repo=args.release_marker,
                path_or_fileobj=body,
            )
        ],
        commit_message=f"Update accepted clean ASR release marker with {args.dataset_name}",
    )
    print(f"release marker updated total_hours={release['total_hours']}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
