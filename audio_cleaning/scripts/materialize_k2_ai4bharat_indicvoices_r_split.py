#!/usr/bin/env python3
"""Materialize a bounded IndicVoices-R Nepali split on k2 and audit WAV headers."""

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
DEFAULT_HOST = "k2@100.97.238.103"
DEFAULT_PASSWORD = "codingjokers"
DEFAULT_REMOTE_ROOT = "/Volumes/T9/asr_work/ai4bharat_indicvoices_r_nepali_20260613"
DEFAULT_OUT_JSON = CATALOG / "k2_ai4bharat_indicvoices_r_test_materialization_20260613.json"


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
        raise RuntimeError(f"k2 IndicVoices materialization failed with code {proc.returncode}: {proc.stderr.strip()}")
    return proc.stdout


def remote_python(remote_root: str, split: str, limit: int, page_size: int) -> str:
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

remote_root = Path(__REMOTE_ROOT__)
split = __SPLIT__
limit = int(__LIMIT__)
page_size = int(__PAGE_SIZE__)
dataset = "ai4bharat/indicvoices_r"
config = "Nepali"
out_dir = remote_root / "materialized" / split
audio_dir = out_dir / "audio"
manifest_path = out_dir / "manifest.jsonl"
summary_path = out_dir / "summary.json"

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
    headers = {"User-Agent": "k2-indicvoices-materialize/1.0"}
    if token:
        headers["Authorization"] = "Bearer " + token
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=120) as response:
        return json.loads(response.read().decode("utf-8"))

def get_bytes(url, token):
    headers = {"User-Agent": "k2-indicvoices-materialize/1.0"}
    if token:
        headers["Authorization"] = "Bearer " + token
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=120) as response:
        return response.read()

def asset_url(src, token):
    if src.startswith("http://") or src.startswith("https://"):
        return src
    params = {"src": src}
    if token:
        params["token"] = token
    return "https://datasets-server.huggingface.co/assets?" + urllib.parse.urlencode(params)

def rows_page(offset, length, token):
    url = "https://datasets-server.huggingface.co/rows?" + urllib.parse.urlencode(
        {
            "dataset": dataset,
            "config": config,
            "split": split,
            "offset": str(offset),
            "length": str(length),
        }
    )
    return get_json(url, token).get("rows") or []

started = time.time()
summary = {
    "generated_at_remote": datetime.now().astimezone().isoformat(timespec="seconds"),
    "host": os.uname().nodename,
    "dataset": dataset,
    "config": config,
    "split": split,
    "limit": limit,
    "page_size": page_size,
    "remote_root": str(remote_root),
    "out_dir": str(out_dir),
    "audio_dir": str(audio_dir),
    "manifest_path": str(manifest_path),
    "counted_clean_hours": 0.0,
    "counting_rule": "Materialization pilot proves access/decode/header consistency only. It does not count clean hours.",
}
try:
    audio_dir.mkdir(parents=True, exist_ok=True)
    token = token_from_file()
    summary["token_present"] = bool(token)
    if not token:
        raise RuntimeError("No HF token found on k2")
    stat = os.statvfs(str(remote_root))
    summary["t9_available_bytes_before"] = int(stat.f_bavail * stat.f_frsize)
    rows_written = 0
    errors = []
    sample_rate_counts = {}
    channel_counts = {}
    sample_width_counts = {}
    total_meta_seconds = 0.0
    total_header_seconds = 0.0
    total_audio_bytes = 0
    max_duration_delta = 0.0
    with manifest_path.open("w", encoding="utf-8") as manifest:
        offset = 0
        while rows_written < limit:
            batch = rows_page(offset, min(page_size, limit - rows_written), token)
            if not batch:
                break
            for item in batch:
                if rows_written >= limit:
                    break
                row_idx = int(item.get("row_idx", offset + rows_written))
                row = item.get("row") or {}
                audio = row.get("audio") or []
                try:
                    if not audio or not isinstance(audio[0], dict) or not audio[0].get("src"):
                        raise RuntimeError("missing audio src")
                    blob = get_bytes(asset_url(audio[0]["src"], token), token)
                    row_id = f"indicvoices_r_nepali_{split}_{row_idx:06d}"
                    wav_path = audio_dir / f"{row_id}.wav"
                    wav_path.write_bytes(blob)
                    with wave.open(str(wav_path), "rb") as wav:
                        frames = wav.getnframes()
                        rate = wav.getframerate()
                        channels = wav.getnchannels()
                        sample_width = wav.getsampwidth()
                    header_seconds = frames / float(rate) if rate else 0.0
                    meta_seconds = float(row.get("duration") or 0.0)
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
                        "row_idx": row_idx,
                        "audio_path": str(wav_path),
                        "duration": round(meta_seconds, 6),
                        "header_duration": round(header_seconds, 6),
                        "duration_delta": round(delta, 6),
                        "text": row.get("text") or "",
                        "normalized": row.get("normalized") or "",
                        "verbatim": row.get("verbatim") or "",
                        "speaker_id": row.get("speaker_id") or "",
                        "scenario": row.get("scenario") or "",
                        "task_name": row.get("task_name") or "",
                        "gender": row.get("gender") or "",
                        "age_group": row.get("age_group") or "",
                        "snr": row.get("snr"),
                        "cer": row.get("cer"),
                        "sha256": hashlib.sha256(blob).hexdigest(),
                        "audio_bytes": len(blob),
                        "sample_rate": rate,
                        "channels": channels,
                        "sample_width_bytes": sample_width,
                    }
                    manifest.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    rows_written += 1
                except Exception as exc:
                    if len(errors) < 20:
                        errors.append({"row_idx": row_idx, "error": f"{type(exc).__name__}: {str(exc)[:300]}"})
            offset += len(batch)
            if len(batch) == 0:
                break
    stat_after = os.statvfs(str(remote_root))
    status = "ok" if rows_written == limit and not errors else "partial"
    summary.update(
        {
            "status": status,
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
        }
    )
except Exception as exc:
    summary.update({"status": "error", "error": f"{type(exc).__name__}: {str(exc)[:800]}", "elapsed_sec": round(time.time() - started, 3)})
summary_path.parent.mkdir(parents=True, exist_ok=True)
summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps(summary, ensure_ascii=False, indent=2))
"""
    replacements = {
        "__REMOTE_ROOT__": repr(remote_root),
        "__SPLIT__": repr(split),
        "__LIMIT__": str(int(limit)),
        "__PAGE_SIZE__": str(int(page_size)),
    }
    for key, value in replacements.items():
        code = code.replace(key, value)
    return "python3 - <<'PY'\n" + code + "\nPY"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    parser.add_argument("--remote-root", default=DEFAULT_REMOTE_ROOT)
    parser.add_argument("--split", default="test")
    parser.add_argument("--limit", type=int, default=300)
    parser.add_argument("--page-size", type=int, default=50)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    args = parser.parse_args()

    try:
        raw = run_remote(args.host, args.password, remote_python(args.remote_root, args.split, args.limit, args.page_size))
        summary = json.loads(raw)
    except Exception as exc:
        summary = {
            "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "host_target": args.host,
            "remote_root": args.remote_root,
            "split": args.split,
            "limit": args.limit,
            "status": "error",
            "error": f"{type(exc).__name__}: {str(exc)[:1000]}",
            "counted_clean_hours": 0.0,
            "counting_rule": "Materialization pilot failed; no clean hours counted.",
        }
    summary["generated_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    summary["host_target"] = args.host
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
