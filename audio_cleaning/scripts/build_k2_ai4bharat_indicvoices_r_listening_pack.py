#!/usr/bin/env python3
"""Build a deterministic k2 listening review pack for IndicVoices-R Nepali."""

from __future__ import annotations

import argparse
import json
import shlex
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_TRAIN_PROGRESS = CATALOG / "k2_ai4bharat_indicvoices_r_materialization_progress_20260613.json"
DEFAULT_TEST_MATERIALIZATION = CATALOG / "k2_ai4bharat_indicvoices_r_test_materialization_20260613.json"
DEFAULT_OUT_DIR = CATALOG / "k2_ai4bharat_indicvoices_r_listening_review_pack_20260614"
DEFAULT_REMOTE_PACK_DIR = (
    "/Volumes/T9/asr_work/ai4bharat_indicvoices_r_nepali_20260613/"
    "listening_review_pack_20260614_seed20260614"
)
DEFAULT_HOST = "k2@100.97.238.103"
DEFAULT_PASSWORD = "codingjokers"


SHEET_FIELDS = [
    "review_index",
    "review_bucket",
    "id",
    "split",
    "scenario",
    "speaker_id",
    "gender",
    "age_group",
    "duration",
    "snr",
    "cer",
    "audio_file",
    "text",
    "verbatim",
    "label_audio_clean",
    "label_text_match",
    "label_single_speaker",
    "label_speaker_suitable_tts",
    "notes",
]


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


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


def run_remote(host: str, password: str, remote_script: str) -> str:
    proc = subprocess.run(
        ssh_command(host, password, remote_script),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"k2 IndicVoices listening-pack build failed with code {proc.returncode}: "
            f"{proc.stderr.strip()}"
        )
    return proc.stdout


def scp_from_remote(host: str, password: str, remote_path: str, local_dir: Path) -> None:
    local_dir.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [
            "sshpass",
            "-p",
            password,
            "scp",
            "-o",
            "PubkeyAuthentication=no",
            "-o",
            "PreferredAuthentications=password",
            "-o",
            "StrictHostKeyChecking=no",
            "-o",
            "UserKnownHostsFile=/dev/null",
            f"{host}:{remote_path}",
            str(local_dir),
        ],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"scp failed for {remote_path}: {proc.stderr.strip()}")


def remote_python(
    manifests: list[str],
    remote_pack_dir: str,
    sample_rows: int,
    seed: int,
) -> str:
    manifests_json = json.dumps(manifests, ensure_ascii=True)
    pack_dir_json = json.dumps(remote_pack_dir, ensure_ascii=True)
    sheet_fields_json = json.dumps(SHEET_FIELDS, ensure_ascii=True)
    code = f"""
import csv
import json
import random
import shutil
from collections import Counter
from pathlib import Path

manifests = json.loads({manifests_json!r})
pack_dir = Path(json.loads({pack_dir_json!r}))
sample_rows = {sample_rows}
seed = {seed}
sheet_fields = json.loads({sheet_fields_json!r})

def duration(row):
    for key in ("duration", "header_duration", "duration_sec", "audio_duration"):
        if row.get(key) in (None, ""):
            continue
        try:
            return float(row[key])
        except (TypeError, ValueError):
            pass
    return 0.0

def numeric(row, key, default=0.0):
    try:
        return float(row.get(key))
    except (TypeError, ValueError):
        return default

def row_key(row):
    return str(row.get("id") or row.get("audio_path") or "")

def read_rows():
    for manifest in manifests:
        mp = Path(manifest)
        if not mp.exists():
            raise FileNotFoundError(str(mp))
        with mp.open("r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    yield json.loads(line)

rows = list(read_rows())
rng = random.Random(seed)
selected = {{}}

def add(bucket, candidates, count):
    added = 0
    for row in candidates:
        key = row_key(row)
        if not key or key in selected:
            continue
        selected[key] = (bucket, row)
        added += 1
        if added >= count:
            break

add("longest_duration", sorted(rows, key=duration, reverse=True), 12)
add("shortest_duration", sorted(rows, key=duration), 12)
add("highest_cer", sorted(rows, key=lambda row: numeric(row, "cer"), reverse=True), 12)
add("lowest_snr", sorted(rows, key=lambda row: numeric(row, "snr", 999.0)), 12)

for split in sorted({{str(row.get("split") or "") for row in rows}}):
    pool = [row for row in rows if str(row.get("split") or "") == split]
    rng.shuffle(pool)
    add(f"random_split_{{split}}", pool, 20 if split == "train" else 8)

for scenario in sorted({{str(row.get("scenario") or "") for row in rows}}):
    pool = [row for row in rows if str(row.get("scenario") or "") == scenario]
    rng.shuffle(pool)
    add(f"random_scenario_{{scenario or 'unknown'}}", pool, 6)

for gender in sorted({{str(row.get("gender") or "") for row in rows}}):
    pool = [row for row in rows if str(row.get("gender") or "") == gender]
    rng.shuffle(pool)
    add(f"random_gender_{{gender or 'unknown'}}", pool, 8)

remaining = [row for row in rows if row_key(row) not in selected]
rng.shuffle(remaining)
add("random_fill", remaining, max(0, sample_rows - len(selected)))

ordered = sorted(
    selected.values(),
    key=lambda item: (item[0] == "random_fill", item[0], row_key(item[1])),
)[:sample_rows]

pack_dir.mkdir(parents=True, exist_ok=True)
audio_dir = pack_dir / "audio"
audio_dir.mkdir(parents=True, exist_ok=True)
review_manifest = pack_dir / "review_manifest.jsonl"
review_sheet = pack_dir / "review_sheet.tsv"
summary_path = pack_dir / "review_pack_summary.json"

missing = []
copied = 0
bucket_counts = Counter()
scenario_counts = Counter()
gender_counts = Counter()
split_counts = Counter()
sample_seconds = 0.0

with review_manifest.open("w", encoding="utf-8") as mf, review_sheet.open("w", encoding="utf-8", newline="") as sf:
    writer = csv.DictWriter(sf, fieldnames=sheet_fields, delimiter="\\t")
    writer.writeheader()
    for index, (bucket, row) in enumerate(ordered, start=1):
        src = Path(str(row.get("audio_path") or row.get("audio_filepath") or ""))
        dst = audio_dir / f"{{index:03d}}_{{row_key(row)}}.wav"
        copied_ok = False
        if src.exists():
            shutil.copy2(src, dst)
            copied += 1
            copied_ok = True
        else:
            missing.append({{"id": row_key(row), "audio_path": str(src)}})

        row_out = dict(row)
        row_out["review_index"] = index
        row_out["review_bucket"] = bucket
        row_out["review_audio_file"] = str(dst)
        row_out["review_audio_copied"] = copied_ok
        mf.write(json.dumps(row_out, ensure_ascii=False) + "\\n")

        writer.writerow({{
            "review_index": index,
            "review_bucket": bucket,
            "id": row.get("id") or "",
            "split": row.get("split") or "",
            "scenario": row.get("scenario") or "",
            "speaker_id": row.get("speaker_id") or "",
            "gender": row.get("gender") or "",
            "age_group": row.get("age_group") or "",
            "duration": duration(row),
            "snr": row.get("snr", ""),
            "cer": row.get("cer", ""),
            "audio_file": str(dst),
            "text": row.get("text") or row.get("normalized") or "",
            "verbatim": row.get("verbatim") or "",
            "label_audio_clean": "",
            "label_text_match": "",
            "label_single_speaker": "",
            "label_speaker_suitable_tts": "",
            "notes": "",
        }})

        bucket_counts[bucket] += 1
        scenario_counts[str(row.get("scenario") or "")] += 1
        gender_counts[str(row.get("gender") or "")] += 1
        split_counts[str(row.get("split") or "")] += 1
        sample_seconds += duration(row)

summary = {{
    "status": "ready_for_human_review" if not missing else "missing_audio_files",
    "source": "AI4Bharat_IndicVoices_R_Nepali",
    "seed": seed,
    "sample_rows": len(ordered),
    "sample_hours": round(sample_seconds / 3600.0, 6),
    "source_rows": len(rows),
    "source_manifest_count": len(manifests),
    "pack_dir": str(pack_dir),
    "audio_dir": str(audio_dir),
    "review_manifest": str(review_manifest),
    "review_sheet": str(review_sheet),
    "copied_audio_files": copied,
    "missing_audio_files": len(missing),
    "bucket_counts": dict(bucket_counts),
    "split_counts": dict(split_counts),
    "scenario_counts": dict(scenario_counts),
    "gender_counts": dict(gender_counts),
    "missing": missing[:20],
    "counted_clean_hours": 0.0,
    "counting_rule": "This listening pack is review evidence only. IndicVoices-R still counts 0 clean hours until labels and final packaging pass.",
}}
summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
print(json.dumps(summary, ensure_ascii=False, indent=2))
"""
    return "python3 -c " + shlex.quote(code)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--train-progress", type=Path, default=DEFAULT_TRAIN_PROGRESS)
    parser.add_argument("--test-materialization", type=Path, default=DEFAULT_TEST_MATERIALIZATION)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    parser.add_argument("--remote-pack-dir", default=DEFAULT_REMOTE_PACK_DIR)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--source-manifest", action="append", default=[])
    parser.add_argument("--sample-rows", type=int, default=160)
    parser.add_argument("--seed", type=int, default=20260614)
    args = parser.parse_args()

    if args.source_manifest:
        manifests = args.source_manifest
    else:
        train = read_json(args.train_progress)
        test = read_json(args.test_materialization)
        manifests = [chunk["manifest_path"] for chunk in train["chunks"] if chunk.get("status") == "ok"]
        manifests.append(test["manifest_path"])

    summary = json.loads(
        run_remote(
            args.host,
            args.password,
            remote_python(manifests, args.remote_pack_dir, args.sample_rows, args.seed),
        )
    )
    summary["generated_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    summary["host"] = args.host
    summary["local_dir"] = str(args.out_dir)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    for name in ("review_pack_summary.json", "review_manifest.jsonl", "review_sheet.tsv"):
        scp_from_remote(args.host, args.password, f"{args.remote_pack_dir}/{name}", args.out_dir)
    (args.out_dir / "review_pack_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
