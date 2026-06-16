#!/usr/bin/env python3
"""Audit concrete GitHub audio datasets referenced by Nepali dataset indexes."""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import tempfile
import urllib.request
import zipfile
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

import soundfile as sf
from huggingface_hub import HfApi


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_OUT_DIR = CATALOG / "github_audio_index_audit_20260613"
DEFAULT_WORK_DIR = Path(tempfile.gettempdir()) / "clean_audio_github_audio_index_20260613"
AUDIO_EXTS = {".wav", ".flac", ".ogg", ".mp3", ".m4a", ".opus", ".aac"}
TARGETS = [
    {
        "id": "github_meamit_nepali_text_to_speech",
        "repo": "meamit/nepali-text-to-speech",
        "class": "public_github_tts_small",
        "source_indexes": "amitness,IOST-ASCOL",
        "expected_path_hint": "speechdb",
        "status": "small_tts_no_license_not_counted",
        "next_action": "Do not count until license, text mapping, dedupe, listening, and packaging pass; likely too small for main gap.",
    },
    {
        "id": "github_anuragregmi_speak_nepali",
        "repo": "anuragregmi/speak_nepali",
        "class": "public_github_word_audio_small",
        "source_indexes": "amitness,IOST-ASCOL",
        "expected_path_hint": "sounds",
        "status": "small_word_audio_gpl_not_counted",
        "next_action": "Treat as toy/word-audio resource; GPL compatibility and task fit block clean-base counting.",
    },
    {
        "id": "github_hcoebct069_nepali_asr",
        "repo": "hcoebct069/nepali-asr",
        "class": "public_github_asr_toy_small",
        "source_indexes": "amitness,IOST-ASCOL",
        "expected_path_hint": "recordings",
        "status": "small_demo_asr_no_license_not_counted",
        "next_action": "Treat as demo/small ASR resource; no clean-hour credit without license, manifest, dedupe, listening, and packaging.",
    },
    {
        "id": "github_tsumansapkota_devanagari_characters_speech",
        "repo": "tsumansapkota/Devanagari_Characters_Speech",
        "class": "public_github_character_speech",
        "source_indexes": "amitness,IOST-ASCOL",
        "expected_path_hint": "data",
        "status": "character_speech_not_general_clean_base",
        "next_action": "Useful for character/syllable eval or augmentation experiments, not counted as general clean ASR/TTS base without task-specific acceptance.",
    },
]


def write_tsv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, delimiter="\t", fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fieldnames})


def repo_info(api: HfApi, repo: str) -> dict[str, Any]:
    # Use urllib for GitHub API to avoid adding another dependency.
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}", headers={"User-Agent": "clean-audio-audit/1.0"})
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def download_archive(repo: str, branch: str, work_dir: Path) -> Path:
    safe = repo.replace("/", "__")
    archive = work_dir / f"{safe}.zip"
    if archive.exists() and archive.stat().st_size > 0:
        return archive
    url = f"https://codeload.github.com/{repo}/zip/refs/heads/{branch}"
    req = urllib.request.Request(url, headers={"User-Agent": "clean-audio-audit/1.0"})
    with urllib.request.urlopen(req, timeout=120) as response, archive.open("wb") as out:
        shutil.copyfileobj(response, out)
    return archive


def extract_archive(archive: Path, work_dir: Path, repo: str) -> Path:
    extract_dir = work_dir / (archive.stem + "_extract")
    if extract_dir.exists() and any(extract_dir.iterdir()):
        roots = [item for item in extract_dir.iterdir() if item.is_dir()]
        return roots[0] if roots else extract_dir
    extract_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as zf:
        zf.extractall(extract_dir)
    roots = [item for item in extract_dir.iterdir() if item.is_dir()]
    if not roots:
        raise RuntimeError(f"No extracted root for {repo}")
    return roots[0]


def audio_summary(root: Path) -> dict[str, Any]:
    audio_files = [path for path in root.rglob("*") if path.is_file() and path.suffix.lower() in AUDIO_EXTS]
    total_sec = 0.0
    readable = 0
    lfs_pointer_files = 0
    errors: list[dict[str, str]] = []
    ext_counts: Counter[str] = Counter()
    sr_counts: Counter[str] = Counter()
    ch_counts: Counter[str] = Counter()
    durations: list[float] = []
    for path in audio_files:
        ext_counts[path.suffix.lower()] += 1
        try:
            head = path.read_bytes()[:128]
            if head.startswith(b"version https://git-lfs.github.com/spec/"):
                lfs_pointer_files += 1
                continue
        except OSError:
            pass
        try:
            info = sf.info(str(path))
            duration = float(info.duration)
            total_sec += duration
            durations.append(duration)
            readable += 1
            sr_counts[str(info.samplerate)] += 1
            ch_counts[str(info.channels)] += 1
        except Exception as exc:  # noqa: BLE001
            if len(errors) < 20:
                errors.append({"path": str(path.relative_to(root)), "error": f"{type(exc).__name__}: {exc}"})
    return {
        "audio_files": len(audio_files),
        "readable_audio_files": readable,
        "lfs_pointer_audio_files": lfs_pointer_files,
        "audio_size_bytes": sum(path.stat().st_size for path in audio_files),
        "duration_seconds": round(total_sec, 6),
        "duration_hours": round(total_sec / 3600.0, 6),
        "extension_counts": dict(sorted(ext_counts.items())),
        "sample_rate_counts": dict(sorted(sr_counts.items())),
        "channel_counts": dict(sorted(ch_counts.items())),
        "min_duration_sec": round(min(durations), 6) if durations else 0,
        "max_duration_sec": round(max(durations), 6) if durations else 0,
        "errors": errors,
        "audio_sample": [str(path.relative_to(root)) for path in audio_files[:10]],
    }


def metadata_summary(root: Path) -> dict[str, Any]:
    out: dict[str, Any] = {}
    dataset_csv = root / "dataset.csv"
    if dataset_csv.exists():
        rows = 0
        labels: Counter[str] = Counter()
        with dataset_csv.open("r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                rows += 1
                labels[row.get("label", "")] += 1
        out["dataset_csv_rows"] = rows
        out["dataset_csv_unique_labels"] = len(labels)
        out["dataset_csv_top_labels"] = dict(labels.most_common(10))
    credits_csv = root / "credits.csv"
    if credits_csv.exists():
        with credits_csv.open("r", encoding="utf-8", newline="") as f:
            out["credits_rows"] = sum(1 for _ in csv.DictReader(f))
    label_csv = root / "label_to_character.csv"
    if label_csv.exists():
        with label_csv.open("r", encoding="utf-8", newline="") as f:
            out["label_to_character_rows"] = sum(1 for _ in csv.DictReader(f))
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--work-dir", type=Path, default=DEFAULT_WORK_DIR)
    parser.add_argument("--redownload", action="store_true")
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    args.work_dir.mkdir(parents=True, exist_ok=True)
    if args.redownload and args.work_dir.exists():
        shutil.rmtree(args.work_dir)
        args.work_dir.mkdir(parents=True, exist_ok=True)

    rows: list[dict[str, Any]] = []
    api = HfApi()
    for target in TARGETS:
        info = repo_info(api, target["repo"])
        branch = info.get("default_branch") or "master"
        archive = download_archive(target["repo"], branch, args.work_dir)
        root = extract_archive(archive, args.work_dir, target["repo"])
        audio = audio_summary(root)
        meta = metadata_summary(root)
        row = {
            **target,
            "repo_url": f"https://github.com/{target['repo']}",
            "default_branch": branch,
            "github_size_kb": info.get("size"),
            "github_license": (info.get("license") or {}).get("spdx_id") or "NOASSERTION",
            "archived": bool(info.get("archived")),
            "archive_size_bytes": archive.stat().st_size,
            **audio,
            **meta,
            "counted_clean_hours": 0.0,
            "local_archive": str(archive),
            "local_extract_root": str(root),
        }
        rows.append(row)

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "work_dir": str(args.work_dir),
        "rows": rows,
        "total_duration_hours": round(sum(float(row["duration_hours"]) for row in rows), 6),
        "counted_clean_hours": 0.0,
        "counting_rule": "GitHub index sources count 0 clean hours until license, task fit, manifest/text pairing, dedupe, random listening, and packaging pass. Several are toy/character/word datasets rather than general ASR/TTS base.",
    }
    (args.out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(
        args.out_dir / "summary.tsv",
        rows,
        [
            "id",
            "repo",
            "class",
            "duration_hours",
            "audio_files",
            "readable_audio_files",
            "lfs_pointer_audio_files",
            "github_license",
            "status",
            "counted_clean_hours",
            "repo_url",
            "next_action",
        ],
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
