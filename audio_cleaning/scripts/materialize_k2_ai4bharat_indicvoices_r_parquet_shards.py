#!/usr/bin/env python3
"""Materialize IndicVoices-R Nepali directly from Parquet audio bytes on k2."""

from __future__ import annotations

import argparse
import json
import shlex
import subprocess
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_HOST = "k2@100.97.238.103"
DEFAULT_PASSWORD = "codingjokers"
DEFAULT_REMOTE_ROOT = "/Volumes/T9/asr_work/ai4bharat_indicvoices_r_nepali_20260613"
DEFAULT_REMOTE_PYTHON = "/Volumes/T9/asr_work/conda/youtube_ingest/bin/python"
DEFAULT_OUT_JSON = CATALOG / "k2_ai4bharat_indicvoices_r_train_shard0000_materialization_20260613.json"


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
        raise RuntimeError(f"k2 Parquet materialization failed with code {proc.returncode}: {proc.stderr.strip()}")
    return proc.stdout


def remote_python(remote_python_bin: str, remote_root: str, split: str, shard_limit: int, shard_offset: int) -> str:
    code = r"""
import hashlib
import json
import os
import time
import urllib.parse
import urllib.request
import wave
from datetime import datetime
from pathlib import Path

import fsspec
import pyarrow.parquet as pq

remote_root = Path(__REMOTE_ROOT__)
split = __SPLIT__
shard_limit = int(__SHARD_LIMIT__)
shard_offset = int(__SHARD_OFFSET__)
dataset = "ai4bharat/indicvoices_r"
config = "Nepali"
out_dir = remote_root / "materialized_parquet" / split / f"shards_{shard_offset:04d}_{shard_offset + shard_limit - 1:04d}"
audio_dir = out_dir / "audio"
manifest_path = out_dir / "manifest.jsonl"
summary_path = out_dir / "summary.json"
columns = [
    "text", "normalized", "verbatim", "speaker_id", "scenario", "task_name", "gender", "age_group",
    "duration", "snr", "cer", "audio"
]

def token_from_file():
    for path in (Path.home() / ".fmw", Path.home() / ".huggingface" / "token"):
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8").strip()
        if path.name == "token":
            return text
        for line in text.splitlines():
            if line.startswith("HF_TOKEN="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN")

def get_json(url, token):
    headers = {"User-Agent": "k2-indicvoices-parquet-materialize/1.0"}
    if token:
        headers["Authorization"] = "Bearer " + token
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=120) as response:
        return json.loads(response.read().decode("utf-8"))

def parquet_files(token):
    url = "https://datasets-server.huggingface.co/parquet?" + urllib.parse.urlencode({"dataset": dataset, "config": config})
    payload = get_json(url, token)
    rows = [
        row for row in payload.get("parquet_files", [])
        if row.get("config") == config and row.get("split") == split and row.get("url")
    ]
    rows.sort(key=lambda row: row.get("filename", ""))
    return rows

started = time.time()
summary = {
    "generated_at_remote": datetime.now().astimezone().isoformat(timespec="seconds"),
    "host": os.uname().nodename,
    "dataset": dataset,
    "config": config,
    "split": split,
    "shard_offset": shard_offset,
    "shard_limit": shard_limit,
    "remote_root": str(remote_root),
    "out_dir": str(out_dir),
    "audio_dir": str(audio_dir),
    "manifest_path": str(manifest_path),
    "counted_clean_hours": 0.0,
    "counting_rule": "Parquet materialization proves access/decode/header consistency only. It does not count clean hours.",
}
try:
    token = token_from_file()
    summary["token_present"] = bool(token)
    if not token:
        raise RuntimeError("No HF token found on k2")
    audio_dir.mkdir(parents=True, exist_ok=True)
    stat = os.statvfs(str(remote_root))
    summary["t9_available_bytes_before"] = int(stat.f_bavail * stat.f_frsize)
    files = parquet_files(token)
    selected = files[shard_offset:shard_offset + shard_limit]
    headers = {"User-Agent": "k2-indicvoices-parquet-materialize/1.0"}
    if token:
        headers["Authorization"] = "Bearer " + token
    fs = fsspec.filesystem("https", headers=headers)
    rows_written = 0
    errors = []
    sample_rate_counts = {}
    channel_counts = {}
    sample_width_counts = {}
    total_meta_seconds = 0.0
    total_header_seconds = 0.0
    total_audio_bytes = 0
    max_duration_delta = 0.0
    shard_rows = []
    with manifest_path.open("w", encoding="utf-8") as manifest:
        global_row_idx = 0
        for shard_index, shard in enumerate(selected, shard_offset):
            shard_started = time.time()
            shard_rows_written = 0
            with fs.open(shard["url"], "rb", block_size=2**20) as f:
                pf = pq.ParquetFile(f)
                table = pf.read(columns=columns)
            data = {name: table.column(name).to_pylist() for name in table.column_names}
            for idx in range(table.num_rows):
                try:
                    audio = data["audio"][idx]
                    blob = audio.get("bytes") if isinstance(audio, dict) else None
                    if not blob:
                        raise RuntimeError("missing audio bytes")
                    row_id = f"indicvoices_r_nepali_{split}_shard{shard_index:04d}_{idx:06d}"
                    wav_path = audio_dir / f"{row_id}.wav"
                    wav_path.write_bytes(blob)
                    with wave.open(str(wav_path), "rb") as wav:
                        frames = wav.getnframes()
                        rate = wav.getframerate()
                        channels = wav.getnchannels()
                        sample_width = wav.getsampwidth()
                    header_seconds = frames / float(rate) if rate else 0.0
                    meta_seconds = float(data.get("duration", [0.0])[idx] or 0.0)
                    delta = abs(meta_seconds - header_seconds)
                    max_duration_delta = max(max_duration_delta, delta)
                    total_meta_seconds += meta_seconds
                    total_header_seconds += header_seconds
                    total_audio_bytes += len(blob)
                    sample_rate_counts[str(rate)] = sample_rate_counts.get(str(rate), 0) + 1
                    channel_counts[str(channels)] = channel_counts.get(str(channels), 0) + 1
                    sample_width_counts[str(sample_width)] = sample_width_counts.get(str(sample_width), 0) + 1
                    rec = {
                        "id": row_id,
                        "dataset": dataset,
                        "config": config,
                        "split": split,
                        "shard_index": shard_index,
                        "shard_filename": shard.get("filename", ""),
                        "row_in_shard": idx,
                        "global_row_idx_in_selected": global_row_idx,
                        "audio_path": str(wav_path),
                        "duration": round(meta_seconds, 6),
                        "header_duration": round(header_seconds, 6),
                        "duration_delta": round(delta, 6),
                        "text": data.get("text", [""])[idx] or "",
                        "normalized": data.get("normalized", [""])[idx] or "",
                        "verbatim": data.get("verbatim", [""])[idx] or "",
                        "speaker_id": data.get("speaker_id", [""])[idx] or "",
                        "scenario": data.get("scenario", [""])[idx] or "",
                        "task_name": data.get("task_name", [""])[idx] or "",
                        "gender": data.get("gender", [""])[idx] or "",
                        "age_group": data.get("age_group", [""])[idx] or "",
                        "snr": data.get("snr", [None])[idx],
                        "cer": data.get("cer", [None])[idx],
                        "sha256": hashlib.sha256(blob).hexdigest(),
                        "audio_bytes": len(blob),
                        "sample_rate": rate,
                        "channels": channels,
                        "sample_width_bytes": sample_width,
                    }
                    manifest.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    rows_written += 1
                    shard_rows_written += 1
                    global_row_idx += 1
                except Exception as exc:
                    if len(errors) < 20:
                        errors.append({"shard_index": shard_index, "row_in_shard": idx, "error": f"{type(exc).__name__}: {str(exc)[:300]}"})
            shard_rows.append({
                "shard_index": shard_index,
                "filename": shard.get("filename", ""),
                "size": shard.get("size", 0),
                "rows_written": shard_rows_written,
                "elapsed_sec": round(time.time() - shard_started, 3),
            })
    stat_after = os.statvfs(str(remote_root))
    status = "ok" if selected and not errors else "partial"
    summary.update({
        "status": status,
        "available_shards": len(files),
        "selected_shards": len(selected),
        "shard_rows": shard_rows,
        "rows_written": rows_written,
        "errors": errors,
        "error_rows": len(errors),
        "duration_seconds_metadata": round(total_meta_seconds, 6),
        "duration_hours_metadata": round(total_meta_seconds / 3600.0, 6),
        "duration_seconds_header": round(total_header_seconds, 6),
        "duration_hours_header": round(total_header_seconds / 3600.0, 6),
        "max_duration_delta_seconds": round(max_duration_delta, 6),
        "sample_rate_counts": sample_rate_counts,
        "channel_counts": channel_counts,
        "sample_width_counts": sample_width_counts,
        "total_audio_bytes": total_audio_bytes,
        "t9_available_bytes_after": int(stat_after.f_bavail * stat_after.f_frsize),
        "elapsed_sec": round(time.time() - started, 3),
    })
except Exception as exc:
    summary.update({"status": "error", "error": f"{type(exc).__name__}: {str(exc)[:800]}", "elapsed_sec": round(time.time() - started, 3)})
summary_path.parent.mkdir(parents=True, exist_ok=True)
summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps(summary, ensure_ascii=False, indent=2))
"""
    for key, value in {
        "__REMOTE_ROOT__": repr(remote_root),
        "__SPLIT__": repr(split),
        "__SHARD_LIMIT__": str(int(shard_limit)),
        "__SHARD_OFFSET__": str(int(shard_offset)),
    }.items():
        code = code.replace(key, value)
    return shlex.quote(remote_python_bin) + " - <<'PY'\n" + code + "\nPY"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    parser.add_argument("--remote-root", default=DEFAULT_REMOTE_ROOT)
    parser.add_argument("--remote-python", default=DEFAULT_REMOTE_PYTHON)
    parser.add_argument("--split", default="train")
    parser.add_argument("--shard-offset", type=int, default=0)
    parser.add_argument("--shard-limit", type=int, default=1)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    args = parser.parse_args()

    try:
        raw = run_remote(
            args.host,
            args.password,
            remote_python(args.remote_python, args.remote_root, args.split, args.shard_limit, args.shard_offset),
        )
        summary = json.loads(raw)
    except Exception as exc:
        summary = {
            "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "host_target": args.host,
            "remote_root": args.remote_root,
            "split": args.split,
            "shard_offset": args.shard_offset,
            "shard_limit": args.shard_limit,
            "status": "error",
            "error": f"{type(exc).__name__}: {str(exc)[:1000]}",
            "counted_clean_hours": 0.0,
            "counting_rule": "Parquet materialization failed; no clean hours counted.",
        }
    summary["generated_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    summary["host_target"] = args.host
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
