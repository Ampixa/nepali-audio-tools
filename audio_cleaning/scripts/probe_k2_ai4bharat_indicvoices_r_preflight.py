#!/usr/bin/env python3
"""Preflight k2 for IndicVoices-R Nepali materialization with one small audio row."""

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
DEFAULT_OUT_JSON = CATALOG / "k2_ai4bharat_indicvoices_r_preflight_20260613.json"
DEFAULT_HOST = "k2@100.97.238.103"
DEFAULT_PASSWORD = "codingjokers"
DEFAULT_REMOTE_ROOT = "/Volumes/T9/asr_work/ai4bharat_indicvoices_r_nepali_20260613"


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
        raise RuntimeError(f"k2 IndicVoices preflight failed with code {proc.returncode}: {proc.stderr.strip()}")
    return proc.stdout


def remote_python(remote_root: str) -> str:
    code = r"""
import json
import os
import tempfile
import urllib.parse
import urllib.request
import wave
from datetime import datetime
from pathlib import Path

remote_root = Path(__REMOTE_ROOT__)
preflight_dir = remote_root / "preflight"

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
    headers = {"User-Agent": "k2-indicvoices-preflight/1.0"}
    if token:
        headers["Authorization"] = "Bearer " + token
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as response:
        return json.loads(response.read().decode("utf-8"))

def get_bytes(url, token):
    headers = {"User-Agent": "k2-indicvoices-preflight/1.0"}
    if token:
        headers["Authorization"] = "Bearer " + token
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as response:
        return response.read()

def asset_url(src, token):
    if src.startswith("http://") or src.startswith("https://"):
        return src
    params = {"src": src}
    if token:
        params["token"] = token
    return "https://datasets-server.huggingface.co/assets?" + urllib.parse.urlencode(params)

summary = {
    "generated_at_remote": datetime.now().astimezone().isoformat(timespec="seconds"),
    "host": os.uname().nodename,
    "remote_root": str(remote_root),
    "preflight_dir": str(preflight_dir),
    "counted_clean_hours": 0.0,
    "counting_rule": "k2 preflight proves one-row access/decode/storage only. It does not count clean hours.",
}
try:
    preflight_dir.mkdir(parents=True, exist_ok=True)
    stat = os.statvfs(str(remote_root))
    summary["t9_available_bytes"] = int(stat.f_bavail * stat.f_frsize)
    summary["remote_root_exists"] = remote_root.exists()
    token = token_from_file()
    summary["token_present"] = bool(token)
    if not token:
        raise RuntimeError("No HF token found in remote ~/.fmw, ~/.huggingface/token, or environment")
    rows_url = "https://datasets-server.huggingface.co/rows?" + urllib.parse.urlencode(
        {
            "dataset": "ai4bharat/indicvoices_r",
            "config": "Nepali",
            "split": "test",
            "offset": "0",
            "length": "1",
        }
    )
    row_payload = get_json(rows_url, token)
    row = (row_payload.get("rows") or [{}])[0].get("row") or {}
    audio = row.get("audio") or []
    if not audio or not isinstance(audio[0], dict) or not audio[0].get("src"):
        raise RuntimeError("Row did not expose an audio src")
    blob = get_bytes(asset_url(audio[0]["src"], token), token)
    out_wav = preflight_dir / "indicvoices_r_nepali_test_offset0.wav"
    out_wav.write_bytes(blob)
    with wave.open(str(out_wav), "rb") as wav:
        frames = wav.getnframes()
        rate = wav.getframerate()
        channels = wav.getnchannels()
        sample_width = wav.getsampwidth()
    decoded_seconds = frames / float(rate) if rate else 0.0
    row_seconds = float(row.get("duration") or 0.0)
    summary.update(
        {
            "status": "ok",
            "row_duration_seconds": round(row_seconds, 6),
            "audio_bytes": len(blob),
            "stored_wav": str(out_wav),
            "wav_frames": frames,
            "wav_sample_rate": rate,
            "wav_channels": channels,
            "wav_sample_width_bytes": sample_width,
            "wav_duration_seconds": round(decoded_seconds, 6),
            "duration_delta_seconds": round(abs(row_seconds - decoded_seconds), 6),
            "speaker_id_present": bool(row.get("speaker_id")),
            "text_present": bool(row.get("text")),
            "scenario": row.get("scenario", ""),
            "gender": row.get("gender", ""),
            "error": "",
        }
    )
except Exception as exc:
    summary.update({"status": "error", "error": f"{type(exc).__name__}: {str(exc)[:400]}"})
print(json.dumps(summary, ensure_ascii=False, indent=2))
"""
    return "python3 - <<'PY'\n" + code.replace("__REMOTE_ROOT__", repr(remote_root)) + "\nPY"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    parser.add_argument("--remote-root", default=DEFAULT_REMOTE_ROOT)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    args = parser.parse_args()

    try:
        raw = run_remote(args.host, args.password, remote_python(args.remote_root))
        summary = json.loads(raw)
    except Exception as exc:
        summary = {
            "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "host": args.host,
            "remote_root": args.remote_root,
            "status": "error",
            "error": f"{type(exc).__name__}: {str(exc)[:800]}",
            "counted_clean_hours": 0.0,
            "counting_rule": "k2 preflight failed; no clean hours counted.",
        }
    summary["generated_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    summary["host_target"] = args.host
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
