#!/usr/bin/env python3
"""Build a local listening pack for a k2-materialized HF manifest."""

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
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_HOST = "k2@100.97.238.103"
DEFAULT_PASSWORD = "codingjokers"
DEFAULT_REMOTE_PYTHON = "/Volumes/T9/asr_work/conda/youtube_ingest/bin/python"
DEFAULT_OUT_DIR = CATALOG / "k2_hf_manifest_listening_pack_20260614"

LABEL_FIELDS = ["label_audio_clean", "label_text_match", "label_single_speaker", "notes"]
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
    "format",
    "source_audio_path",
    "remote_audio_path",
    "audio_sha256",
    "text_norm_sha1",
    "audio_file",
    "text",
    *LABEL_FIELDS,
]


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def safe_name(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("_")
    return cleaned[:120] or "audio"


def ssh_command(host: str, password: str, remote_script: str) -> list[str]:
    remote = "bash -lc " + shlex.quote(remote_script)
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
        remote,
    ]


def run_remote_python(host: str, password: str, remote_python_bin: str, code: str) -> str:
    proc = subprocess.run(
        ssh_command(host, password, f"{shlex.quote(remote_python_bin)} -"),
        input=code,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"k2 HF listening selection failed with code {proc.returncode}: {proc.stderr.strip()}")
    return proc.stdout


def remote_selection_code(manifest_path: str, target_rows: int, seed: int) -> str:
    return f"""
import json
import random
from pathlib import Path

manifest_path = Path({manifest_path!r})
target_rows = int({target_rows})
seed = int({seed})

by_audio = {{}}
for line in manifest_path.open(encoding="utf-8"):
    if not line.strip():
        continue
    row = json.loads(line)
    sha = row.get("audio_sha256") or ""
    if not sha or sha in by_audio:
        continue
    by_audio[sha] = row

rows = list(by_audio.values())
short = [row for row in rows if float(row.get("duration_sec") or 0.0) < 3.0]
long = [row for row in rows if float(row.get("duration_sec") or 0.0) >= 9.0]
mid = [row for row in rows if row not in short and row not in long]
rng = random.Random(seed)
rng.shuffle(short)
rng.shuffle(long)
rng.shuffle(mid)
selected = []
selected.extend(short[:min(len(short), target_rows // 5)])
selected.extend(long[:min(len(long), target_rows // 5)])
remaining = target_rows - len(selected)
selected.extend(mid[:remaining])
used = {{id(row) for row in selected}}
if len(selected) < target_rows:
    backfill = [row for row in [*mid, *long, *short] if id(row) not in used]
    selected.extend(backfill[: target_rows - len(selected)])
selected = selected[:target_rows]
selected.sort(key=lambda row: row.get("id") or "")
print(json.dumps({{
    "manifest_path": str(manifest_path),
    "unique_audio_rows": len(rows),
    "duration_buckets": {{"short_lt3s": len(short), "mid_3to9s": len(mid), "long_gte9s": len(long)}},
    "selected_rows": selected,
}}, ensure_ascii=False))
"""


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


def write_review_pack(out_dir: Path, source_label: str, rows: list[dict[str, Any]], host: str, password: str) -> dict[str, Any]:
    audio_dir = out_dir / "audio"
    review_sheet = out_dir / "review_sheet.tsv"
    review_manifest = out_dir / "review_manifest.jsonl"
    out_dir.mkdir(parents=True, exist_ok=True)
    audio_dir.mkdir(parents=True, exist_ok=True)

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
            audio_file = audio_dir / f"{index:03d}_{safe_name(row.get('id', '') or remote_audio.stem)}.wav"
            if downloaded.exists() and downloaded.stat().st_size > 0:
                if downloaded != audio_file:
                    downloaded.replace(audio_file)
                copied += 1
            elif audio_file.exists() and audio_file.stat().st_size > 0:
                copied += 1
            else:
                missing.append({"id": str(row.get("id", "")), "remote_audio_path": str(remote_audio)})
            duration = float(row.get("duration_sec") or 0.0)
            bucket = "short_lt3s" if duration < 3.0 else "long_gte9s" if duration >= 9.0 else "mid_3to9s"
            out = {
                "review_index": index,
                "review_bucket": bucket,
                "source_label": source_label,
                "repo_id": row.get("repo_id", ""),
                "id": row.get("id", ""),
                "parquet_file": row.get("parquet_file", ""),
                "row_group": row.get("row_group", ""),
                "row_index_in_group": row.get("row_index_in_group", ""),
                "duration_sec": row.get("duration_sec", ""),
                "samplerate": row.get("samplerate", ""),
                "channels": row.get("channels", ""),
                "format": row.get("format", ""),
                "source_audio_path": row.get("source_audio_path", ""),
                "remote_audio_path": str(remote_audio),
                "audio_sha256": row.get("audio_sha256", ""),
                "text_norm_sha1": row.get("text_norm_sha1", ""),
                "audio_file": str(audio_file),
                "text": row.get("text", ""),
                "label_audio_clean": "",
                "label_text_match": "",
                "label_single_speaker": "",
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
    parser.add_argument("--source-label", required=True)
    parser.add_argument("--materialization-json", type=Path, required=True)
    parser.add_argument("--dedupe-json", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--target-rows", type=int, default=160)
    parser.add_argument("--seed", type=int, default=20260614)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    parser.add_argument("--remote-python", default=DEFAULT_REMOTE_PYTHON)
    args = parser.parse_args()

    materialization = read_json(args.materialization_json)
    dedupe = read_json(args.dedupe_json)
    selection = json.loads(
        run_remote_python(
            args.host,
            args.password,
            args.remote_python,
            remote_selection_code(materialization["manifest_path"], args.target_rows, args.seed),
        )
    )
    rows = selection["selected_rows"]
    pack = write_review_pack(args.out_dir, args.source_label, rows, args.host, args.password)
    bucket_counts = Counter(
        "short_lt3s" if float(row.get("duration_sec") or 0.0) < 3.0 else "long_gte9s" if float(row.get("duration_sec") or 0.0) >= 9.0 else "mid_3to9s"
        for row in rows
    )
    sample_hours = round(sum(float(row.get("duration_sec") or 0.0) for row in rows) / 3600.0, 6)
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_for_human_review" if rows and pack["missing_audio_files"] == 0 else "missing_audio_files",
        "source_label": args.source_label,
        "repo_id": materialization["repo_id"],
        "source_materialization_json": str(args.materialization_json),
        "source_dedupe_json": str(args.dedupe_json),
        "source_manifest": materialization["manifest_path"],
        "pack_dir": str(args.out_dir),
        "target_rows": args.target_rows,
        "sample_rows": len(rows),
        "sample_hours": sample_hours,
        "labeled_rows": 0,
        "unlabeled_rows": len(rows),
        "unique_audio_population_rows": dedupe["unique_audio_sha256"],
        "unique_audio_population_hours": dedupe["unique_audio_duration_hours"],
        "bucket_counts": dict(bucket_counts),
        "duration_bucket_population_counts": selection["duration_buckets"],
        "review_sheet": pack["review_sheet"],
        "review_manifest": pack["review_manifest"],
        "review_html": str(args.out_dir / "review.html"),
        "review_ui_summary": str(args.out_dir / "review_ui_summary.json"),
        "listening_label_summary": str(args.out_dir / "listening_label_summary.json"),
        "audio_dir": pack["audio_dir"],
        "copied_audio_files": pack["copied_audio_files"],
        "missing_audio_files": pack["missing_audio_files"],
        "missing": pack["missing"],
        "counted_clean_hours": 0.0,
        "counting_rule": "This pack samples unique-audio rows for human TTS-base review. It counts 0 clean hours until labels, source/license policy, and packaging close.",
    }
    out_json = args.out_dir / "review_pack_summary.json"
    out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    raise SystemExit(0 if summary["status"] == "ready_for_human_review" else 1)


if __name__ == "__main__":
    main()
