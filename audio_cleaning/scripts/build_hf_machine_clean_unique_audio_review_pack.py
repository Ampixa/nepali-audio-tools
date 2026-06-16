#!/usr/bin/env python3
"""Build a local review pack from the HF machine-clean unique-audio manifest."""

from __future__ import annotations

import argparse
import csv
import io
import json
import random
import re
import shlex
import subprocess
import tarfile
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_MANIFEST_JSON = CATALOG / "hf_machine_clean_cross_source_audio_unique_20260614.json"
DEFAULT_OUT_DIR = CATALOG / "hf_machine_clean_unique_audio_review_pack_20260614"
DEFAULT_HOST = "k2@100.97.238.103"
DEFAULT_PASSWORD = "codingjokers"
LABEL_FIELDS = [
    "label_audio_clean",
    "label_text_match",
    "label_single_speaker",
    "label_speaker_suitable_tts",
    "notes",
]
SHEET_FIELDS = [
    "review_index",
    "review_bucket",
    "source_label",
    "repo_id",
    "id",
    "parquet_file",
    "row_group",
    "row_index_in_group",
    "duration_sec",
    "samplerate",
    "channels",
    "subtype",
    "source_audio_path",
    "remote_audio_path",
    "audio_sha256",
    "text_norm_sha1",
    "duplicate_rows_for_hash",
    "audio_file",
    "text",
    *LABEL_FIELDS,
]


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def safe_name(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("_")
    return cleaned[:120] or "audio"


def audio_suffix(row: dict[str, Any]) -> str:
    subtype = str(row.get("subtype") or "").upper()
    remote = Path(str(row.get("audio_path") or ""))
    if remote.suffix and remote.suffix.lower() not in {".audio"}:
        return remote.suffix.lower()
    if "MPEG" in subtype or "MP3" in subtype:
        return ".mp3"
    if "WAV" in subtype or "PCM" in subtype:
        return ".wav"
    return ".audio"


def ssh_command(host: str, password: str, remote_script: str) -> list[str]:
    return [
        "sshpass",
        "-p",
        password,
        "ssh",
        "-o",
        "PubkeyAuthentication=no",
        "-o",
        "PreferredAuthentications=password",
        "-o",
        "StrictHostKeyChecking=no",
        "-o",
        "UserKnownHostsFile=/dev/null",
        host,
        "bash -lc " + shlex.quote(remote_script),
    ]


def scp_remote_batch(host: str, password: str, remote_paths: list[str], local_dir: Path) -> None:
    local_dir.mkdir(parents=True, exist_ok=True)
    if not remote_paths:
        return
    code = (
        "import json, pathlib, sys, tarfile\n"
        f"paths = json.loads({json.dumps(remote_paths)!r})\n"
        "with tarfile.open(fileobj=sys.stdout.buffer, mode='w|') as tar:\n"
        "    for value in paths:\n"
        "        path = pathlib.Path(value)\n"
        "        tar.add(path, arcname=path.name)\n"
    )
    proc = subprocess.run(
        ssh_command(host, password, "python3 -c " + shlex.quote(code)),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    with tarfile.open(fileobj=io.BytesIO(proc.stdout), mode="r|") as tar:
        tar.extractall(local_dir)


def bucket_for(row: dict[str, Any]) -> str:
    duration = float(row.get("duration_sec") or 0.0)
    if duration < 3.0:
        return "short_lt3s"
    if duration >= 9.0:
        return "long_gte9s"
    return "mid_3to9s"


def source_allocations(rows: list[dict[str, Any]], target_rows: int, min_per_source: int) -> dict[str, int]:
    by_repo: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_repo[str(row.get("repo_id") or "")].append(row)
    hours_by_repo = {
        repo: sum(float(row.get("duration_sec") or 0.0) for row in repo_rows) / 3600.0
        for repo, repo_rows in by_repo.items()
    }
    total_hours = sum(hours_by_repo.values())
    allocations = {
        repo: min(len(by_repo[repo]), max(min_per_source, round((hours / total_hours) * target_rows)))
        for repo, hours in hours_by_repo.items()
        if hours > 0
    }
    while sum(allocations.values()) > target_rows:
        repo = max(allocations, key=lambda key: allocations[key] - min_per_source)
        if allocations[repo] <= min_per_source:
            break
        allocations[repo] -= 1
    while sum(allocations.values()) < target_rows:
        candidates = [repo for repo in allocations if allocations[repo] < len(by_repo[repo])]
        if not candidates:
            break
        repo = max(candidates, key=lambda key: hours_by_repo[key] / max(allocations[key], 1))
        allocations[repo] += 1
    return allocations


def select_rows(rows: list[dict[str, Any]], target_rows: int, min_per_source: int, seed: int) -> list[dict[str, Any]]:
    rng = random.Random(seed)
    allocations = source_allocations(rows, target_rows, min_per_source)
    selected: list[dict[str, Any]] = []
    for repo, repo_target in sorted(allocations.items()):
        repo_rows = [row for row in rows if row.get("repo_id") == repo]
        by_bucket: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in repo_rows:
            by_bucket[bucket_for(row)].append(row)
        for bucket_rows in by_bucket.values():
            rng.shuffle(bucket_rows)
        bucket_targets = {
            "short_lt3s": repo_target // 5,
            "long_gte9s": repo_target // 5,
        }
        repo_selected: list[dict[str, Any]] = []
        for bucket, count in bucket_targets.items():
            repo_selected.extend(by_bucket[bucket][: min(count, len(by_bucket[bucket]))])
        used = {id(row) for row in repo_selected}
        remaining = repo_target - len(repo_selected)
        backfill = [
            row
            for row in [*by_bucket["mid_3to9s"], *by_bucket["long_gte9s"], *by_bucket["short_lt3s"]]
            if id(row) not in used
        ]
        repo_selected.extend(backfill[:remaining])
        selected.extend(repo_selected[:repo_target])
    selected.sort(key=lambda row: (row.get("repo_id", ""), row.get("id", "")))
    return selected


def write_pack(out_dir: Path, rows: list[dict[str, Any]], host: str, password: str) -> dict[str, Any]:
    audio_dir = out_dir / "audio"
    review_sheet = out_dir / "review_sheet.tsv"
    review_manifest = out_dir / "review_manifest.jsonl"
    out_dir.mkdir(parents=True, exist_ok=True)
    audio_dir.mkdir(parents=True, exist_ok=True)
    for stale_audio in audio_dir.iterdir():
        if stale_audio.is_file():
            stale_audio.unlink()
    remote_paths = [str(row["audio_path"]) for row in rows]
    scp_remote_batch(host, password, remote_paths, audio_dir)

    missing: list[dict[str, str]] = []
    copied = 0
    with review_sheet.open("w", encoding="utf-8", newline="") as sf, review_manifest.open("w", encoding="utf-8") as mf:
        writer = csv.DictWriter(sf, fieldnames=SHEET_FIELDS, delimiter="\t")
        writer.writeheader()
        for index, row in enumerate(rows, start=1):
            remote_audio = Path(str(row["audio_path"]))
            downloaded = audio_dir / remote_audio.name
            audio_file = audio_dir / f"{index:03d}_{safe_name(str(row.get('id') or remote_audio.stem))}{audio_suffix(row)}"
            if downloaded.exists() and downloaded.stat().st_size > 0:
                if downloaded != audio_file:
                    downloaded.replace(audio_file)
                copied += 1
            elif audio_file.exists() and audio_file.stat().st_size > 0:
                copied += 1
            else:
                missing.append({"id": str(row.get("id", "")), "remote_audio_path": str(remote_audio)})
            out = {
                "review_index": index,
                "review_bucket": bucket_for(row),
                "source_label": "hf_machine_clean_unique_audio",
                "repo_id": row.get("repo_id", ""),
                "id": row.get("id", ""),
                "parquet_file": row.get("parquet_file", ""),
                "row_group": row.get("row_group", ""),
                "row_index_in_group": row.get("row_index_in_group", ""),
                "duration_sec": row.get("duration_sec", ""),
                "samplerate": row.get("samplerate", ""),
                "channels": row.get("channels", ""),
                "subtype": row.get("subtype", ""),
                "source_audio_path": row.get("source_audio_path", ""),
                "remote_audio_path": str(remote_audio),
                "audio_sha256": row.get("audio_sha256", ""),
                "text_norm_sha1": row.get("text_norm_sha1", ""),
                "duplicate_rows_for_hash": row.get("duplicate_rows_for_hash", ""),
                "audio_file": str(audio_file),
                "text": row.get("text", ""),
                "label_audio_clean": "",
                "label_text_match": "",
                "label_single_speaker": "",
                "label_speaker_suitable_tts": "",
                "notes": "",
            }
            writer.writerow(out)
            manifest = dict(out)
            manifest["review_audio_copied"] = audio_file.exists() and audio_file.stat().st_size > 0
            mf.write(json.dumps(manifest, ensure_ascii=False) + "\n")
    return {
        "review_sheet": str(review_sheet),
        "review_manifest": str(review_manifest),
        "audio_dir": str(audio_dir),
        "copied_audio_files": copied,
        "missing_audio_files": len(missing),
        "missing": missing[:20],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest-json", type=Path, default=DEFAULT_MANIFEST_JSON)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--target-rows", type=int, default=160)
    parser.add_argument("--min-per-source", type=int, default=16)
    parser.add_argument("--seed", type=int, default=20260614)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    args = parser.parse_args()

    manifest_summary = read_json(args.manifest_json)
    rows = read_jsonl(Path(manifest_summary["combined_jsonl"]))
    selected = select_rows(rows, args.target_rows, args.min_per_source, args.seed)
    pack = write_pack(args.out_dir, selected, args.host, args.password)
    repo_counts = Counter(str(row.get("repo_id") or "") for row in selected)
    bucket_counts = Counter(bucket_for(row) for row in selected)
    sample_hours = round(sum(float(row.get("duration_sec") or 0.0) for row in selected) / 3600.0, 6)
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_for_human_review",
        "source_manifest_summary": str(args.manifest_json),
        "source_manifest_jsonl": manifest_summary["combined_jsonl"],
        "target_rows": args.target_rows,
        "sample_rows": len(selected),
        "sample_hours": sample_hours,
        "repo_counts": dict(repo_counts),
        "bucket_counts": dict(bucket_counts),
        "copied_audio_files": pack["copied_audio_files"],
        "missing_audio_files": pack["missing_audio_files"],
        "missing": pack["missing"],
        **pack,
        "counted_clean_hours": 0.0,
        "counting_rule": "Review pack only. No clean/TTS-base hours count until labels, policy, packaging, and final acceptance close.",
    }
    out_json = args.out_dir / "review_pack_summary.json"
    out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(out_json)


if __name__ == "__main__":
    main()
