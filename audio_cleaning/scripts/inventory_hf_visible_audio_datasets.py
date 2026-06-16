#!/usr/bin/env python3
"""Inventory HF datasets visible through the local token without printing it."""

from __future__ import annotations

import argparse
import csv
import json
import os
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from huggingface_hub import HfApi


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_OUT_DIR = CATALOG / "hf_visible_20260613"
DEFAULT_TOKEN_FILE = Path.home() / ".fmw"
AUDIO_EXTS = {".wav", ".flac", ".mp3", ".m4a", ".ogg", ".opus", ".webm", ".aac"}
MANIFEST_EXTS = {".jsonl", ".json", ".csv", ".tsv", ".parquet", ".txt"}


def read_token(path: Path) -> str:
    explicit = os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN")
    if explicit:
        return explicit.strip()
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("HF_TOKEN="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit(f"Could not find HF_TOKEN= in {path}")


def clean_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple, set)):
        return ",".join(str(item) for item in value)
    return str(value)


def write_tsv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, delimiter="\t", fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: clean_cell(row.get(field)) for field in fieldnames})


def extension(path: str) -> str:
    return Path(path).suffix.lower()


def repo_tree(api: HfApi, info: Any, token: str, deep_tree: bool) -> list[Any]:
    if not deep_tree:
        return list(api.list_repo_files(repo_id=info.id, repo_type="dataset", token=token))
    return list(api.list_repo_tree(repo_id=info.id, repo_type="dataset", recursive=True, expand=True, token=token))


def item_path(item: Any) -> str:
    if isinstance(item, str):
        return item
    return str(getattr(item, "path", ""))


def item_size(item: Any) -> int:
    if isinstance(item, str):
        return 0
    return int(getattr(item, "size", 0) or 0)


def classify_dataset(info: Any, files: list[Any]) -> tuple[str, str]:
    tags = set(info.tags or [])
    paths = [item_path(item) for item in files]
    exts = {extension(path) for path in paths}
    audio_files = [path for path in paths if extension(path) in AUDIO_EXTS]
    manifest_files = [path for path in paths if extension(path) in MANIFEST_EXTS]
    tag_text = " ".join(sorted(tags)).lower()
    path_text = " ".join(paths).lower()
    repo_id = str(info.id)

    if repo_id == "voidash/nepali-asr-staging":
        return "known_clean_asr_source", "Known staged human ASR clean source; current accepted clean hours are tracked in clean_audio_1000h_ledger_20260612.tsv."
    if repo_id == "ampixa/neptts-bench":
        return "audio_benchmark_not_training_pool", "Audio benchmark/TTS evaluation repo; not counted as clean human speech training data."
    if "text-to-speech" in tags or "tts" in tag_text or "synthetic" in path_text:
        return "tts_or_synthetic_not_human_clean_source", "TTS/synthetic or evaluation signals present; do not count as human clean speech without manual audit."
    if audio_files:
        return "audio_candidate_needs_manifest_audit", "Repo has audio files; needs manifest/schema audit, random listening sample, and dedupe before counting."
    if manifest_files and any(word in tag_text + " " + path_text for word in ("audio", "speech", "asr", "wav", "flac")):
        return "manifest_audio_candidate_needs_download_audit", "Repo has manifest-like files with audio/speech signals; needs small manifest download and audit."
    return "not_audio_candidate", "No strong audio-source signal from tags or repo file extensions."


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--token-file", type=Path, default=DEFAULT_TOKEN_FILE)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--owners", nargs="*", help="Override owners/orgs to inspect. Default: token user plus orgs.")
    parser.add_argument("--deep-tree", action="store_true", help="Recursively expand repository trees. Slower, but includes sizes.")
    args = parser.parse_args()

    token = read_token(args.token_file)
    api = HfApi(token=token)
    who = api.whoami(token=token)
    username = str(who.get("name") or "")
    orgs = [str(org.get("name") or "") for org in who.get("orgs", []) if org.get("name")]
    owners = args.owners or [owner for owner in [username, *orgs] if owner]

    dataset_rows: list[dict[str, Any]] = []
    candidate_rows: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []

    for owner in owners:
        for listed in api.list_datasets(author=owner, token=token):
            info = api.dataset_info(repo_id=listed.id, token=token, files_metadata=args.deep_tree)
            try:
                files = repo_tree(api, info, token, args.deep_tree)
            except Exception as exc:  # noqa: BLE001
                files = []
                errors.append({"repo_id": str(info.id), "error": f"{type(exc).__name__}: {exc}"})

            paths = [item_path(item) for item in files]
            audio_paths = [path for path in paths if extension(path) in AUDIO_EXTS]
            manifest_paths = [path for path in paths if extension(path) in MANIFEST_EXTS]
            total_bytes = sum(item_size(item) for item in files)
            audio_bytes = sum(item_size(item) for item in files if extension(item_path(item)) in AUDIO_EXTS)
            ext_counts = Counter(extension(path) or "<none>" for path in paths)
            classification, next_action = classify_dataset(info, files)
            row = {
                "owner": owner,
                "id": info.id,
                "private": bool(getattr(info, "private", False)),
                "gated": bool(getattr(info, "gated", False)),
                "downloads": getattr(info, "downloads", ""),
                "likes": getattr(info, "likes", ""),
                "created_at": getattr(info, "created_at", ""),
                "last_modified": getattr(info, "last_modified", ""),
                "tags": info.tags or [],
                "file_count": len(paths),
                "total_bytes": total_bytes,
                "audio_file_count": len(audio_paths),
                "audio_bytes": audio_bytes,
                "manifest_file_count": len(manifest_paths),
                "top_extensions": ",".join(f"{key}:{value}" for key, value in ext_counts.most_common(12)),
                "classification": classification,
                "next_action": next_action,
            }
            dataset_rows.append(row)

            safe_name = str(info.id).replace("/", "__")
            file_list_path = args.out_dir / f"{safe_name}_files.txt"
            file_list_path.parent.mkdir(parents=True, exist_ok=True)
            file_list_path.write_text("\n".join(paths) + ("\n" if paths else ""), encoding="utf-8")
            row["file_list"] = str(file_list_path)

            if classification != "not_audio_candidate":
                candidate_rows.append(row)

    dataset_rows.sort(key=lambda row: (str(row["owner"]), str(row["id"])))
    candidate_rows.sort(key=lambda row: (str(row["classification"]), str(row["id"])))

    dataset_fields = [
        "owner",
        "id",
        "private",
        "gated",
        "downloads",
        "likes",
        "created_at",
        "last_modified",
        "tags",
        "file_count",
        "total_bytes",
        "audio_file_count",
        "audio_bytes",
        "manifest_file_count",
        "top_extensions",
        "classification",
        "next_action",
        "file_list",
    ]
    write_tsv(args.out_dir / "visible_datasets.tsv", dataset_rows, dataset_fields)
    write_tsv(args.out_dir / "audio_dataset_candidates.tsv", candidate_rows, dataset_fields)
    write_tsv(args.out_dir / "errors.tsv", errors, ["repo_id", "error"])

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "token_source": str(args.token_file),
        "token_present": bool(token),
        "username": username,
        "owners": owners,
        "visible_dataset_repos": len(dataset_rows),
        "audio_candidate_repos": len(candidate_rows),
        "classification_counts": dict(Counter(row["classification"] for row in dataset_rows)),
        "total_audio_files_listed": sum(int(row["audio_file_count"]) for row in dataset_rows),
        "total_audio_bytes_listed": sum(int(row["audio_bytes"]) for row in dataset_rows),
        "outputs": {
            "visible_datasets": str(args.out_dir / "visible_datasets.tsv"),
            "audio_dataset_candidates": str(args.out_dir / "audio_dataset_candidates.tsv"),
            "errors": str(args.out_dir / "errors.tsv"),
        },
        "deep_tree": args.deep_tree,
        "counting_rule": "HF-visible repos count 0 new clean hours until manifest/schema audit, random listening sample, dedupe, and packaging prove clean human speech.",
        "errors": errors,
    }
    (args.out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
