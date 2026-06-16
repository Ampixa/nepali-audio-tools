#!/usr/bin/env python3
"""Audit public HF OpenSLR-style Nepali audio mirrors against private HF staging."""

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
DEFAULT_PRIVATE_FILES = CATALOG / "hf_visible_20260613" / "voidash__nepali-asr-staging_files.txt"
DEFAULT_OUT_DIR = CATALOG / "public_hf_openslr_mirror_audit_20260613"
DEFAULT_TOKEN_FILE = Path.home() / ".fmw"
PUBLIC_REPOS = [
    "Aananda-giri/openSLR-Nepali",
    "spktsagar/openslr-nepali-asr-cleaned",
    "Firoj112/nepali-asr-whisper",
]
AUDIO_EXTS = {".wav", ".flac", ".mp3", ".m4a", ".ogg", ".opus", ".webm", ".aac"}
MANIFEST_EXTS = {".jsonl", ".json", ".csv", ".tsv", ".parquet", ".txt"}


def read_token(path: Path) -> str | None:
    explicit = os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN")
    if explicit:
        return explicit.strip()
    if not path.exists():
        return None
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("HF_TOKEN="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return None


def extension(path: str) -> str:
    return Path(path).suffix.lower()


def stem_key(path: str) -> str:
    return Path(path).stem.lower()


def write_tsv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, delimiter="\t", fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fieldnames})


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--private-files", type=Path, default=DEFAULT_PRIVATE_FILES)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--token-file", type=Path, default=DEFAULT_TOKEN_FILE)
    parser.add_argument("--repos", nargs="*", default=PUBLIC_REPOS)
    args = parser.parse_args()

    token = read_token(args.token_file)
    api = HfApi(token=token)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    private_paths = args.private_files.read_text(encoding="utf-8").splitlines()
    private_audio_paths = [path for path in private_paths if extension(path) in AUDIO_EXTS]
    private_stems = {stem_key(path) for path in private_audio_paths}

    repo_rows: list[dict[str, Any]] = []
    overlap_rows: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []

    for repo_id in args.repos:
        safe = repo_id.replace("/", "__")
        try:
            files = api.list_repo_files(repo_id=repo_id, repo_type="dataset", token=token)
        except Exception as exc:  # noqa: BLE001
            errors.append({"repo_id": repo_id, "error": f"{type(exc).__name__}: {exc}"})
            continue

        audio_paths = [path for path in files if extension(path) in AUDIO_EXTS]
        manifest_paths = [path for path in files if extension(path) in MANIFEST_EXTS]
        stems = {stem_key(path) for path in audio_paths}
        overlap = stems & private_stems
        ext_counts = Counter(extension(path) or "<none>" for path in files)
        top_dirs = Counter(path.split("/")[0] if "/" in path else "<root>" for path in files)
        (args.out_dir / f"{safe}_files.txt").write_text("\n".join(files) + "\n", encoding="utf-8")
        row = {
            "repo_id": repo_id,
            "file_count": len(files),
            "audio_file_count": len(audio_paths),
            "manifest_file_count": len(manifest_paths),
            "private_audio_stem_overlap": len(overlap),
            "private_audio_overlap_rate": round(len(overlap) / len(stems), 6) if stems else 0.0,
            "top_extensions": ",".join(f"{key}:{value}" for key, value in ext_counts.most_common(10)),
            "top_dirs": ",".join(f"{key}:{value}" for key, value in top_dirs.most_common(10)),
            "file_list": str(args.out_dir / f"{safe}_files.txt"),
            "counted_clean_hours": 0.0,
            "status": "manifest_listed_dedupe_required",
            "next_action": "Download metadata/manifest rows only, compute durations if absent, then dedupe by content hash/audio fingerprint before any count.",
        }
        repo_rows.append(row)
        for item in sorted(overlap)[:200]:
            overlap_rows.append({"repo_id": repo_id, "private_audio_stem_overlap": item})

    write_tsv(
        args.out_dir / "repo_summary.tsv",
        repo_rows,
        [
            "repo_id",
            "file_count",
            "audio_file_count",
            "manifest_file_count",
            "private_audio_stem_overlap",
            "private_audio_overlap_rate",
            "top_extensions",
            "top_dirs",
            "file_list",
            "counted_clean_hours",
            "status",
            "next_action",
        ],
    )
    write_tsv(args.out_dir / "private_audio_stem_overlap_sample.tsv", overlap_rows, ["repo_id", "private_audio_stem_overlap"])
    write_tsv(args.out_dir / "errors.tsv", errors, ["repo_id", "error"])

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "private_file_list": str(args.private_files),
        "private_audio_files": len(private_audio_paths),
        "repos": repo_rows,
        "errors": errors,
        "counted_clean_hours": 0.0,
        "counting_rule": "Public OpenSLR mirrors count 0 clean hours until license/access, manifest audit, strong dedupe against private HF/k2, random listening, and packaging pass.",
    }
    (args.out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
