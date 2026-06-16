#!/usr/bin/env python3
"""Measure full internal exact-audio/text dedupe for a k2 HF manifest."""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_HOST = "k2@100.97.238.103"
DEFAULT_PASSWORD = "codingjokers"
DEFAULT_REMOTE_PYTHON = "/Volumes/T9/asr_work/conda/youtube_ingest/bin/python"
DEFAULT_OUT_JSON = CATALOG / "k2_hf_manifest_full_internal_dedupe_20260614.json"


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


def run_remote_python(host: str, password: str, remote_python_bin: str, python_code: str) -> str:
    remote_out = f"/tmp/learnin_k2_hf_manifest_internal_dedupe_{os.getpid()}.json"
    proc = subprocess.run(
        ssh_command(host, password, f"{shlex.quote(remote_python_bin)} - > {shlex.quote(remote_out)}"),
        input=python_code,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"k2 HF manifest internal dedupe failed with code {proc.returncode}: {proc.stderr.strip()}")
    fetch = subprocess.run(
        ssh_command(host, password, f"cat {shlex.quote(remote_out)} && rm -f {shlex.quote(remote_out)}"),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if fetch.returncode != 0:
        raise RuntimeError(f"k2 HF manifest internal dedupe result fetch failed with code {fetch.returncode}: {fetch.stderr.strip()}")
    return fetch.stdout


def remote_python(source_manifest: str, source_label: str) -> str:
    return f"""
import json
import time
from pathlib import Path

source_manifest = Path({source_manifest!r})
source_label = {source_label!r}
started = time.time()
by_audio = {{}}
by_text = {{}}
rows = 0
audio_sha_rows = 0
text_sha_rows = 0
total_sec = 0.0
errors = []
if source_manifest.exists():
    for line_no, line in enumerate(source_manifest.open(encoding="utf-8"), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            rows += 1
            dur = float(row.get("duration_sec") or row.get("duration") or 0.0)
            total_sec += dur
            audio_sha = row.get("audio_sha256") or ""
            if audio_sha:
                audio_sha_rows += 1
                if audio_sha not in by_audio:
                    by_audio[audio_sha] = {{
                        "id": row.get("id", ""),
                        "audio_path": row.get("audio_path", ""),
                        "duration_sec": dur,
                        "text": row.get("text", ""),
                    }}
            text_sha = row.get("text_norm_sha1") or ""
            if text_sha:
                text_sha_rows += 1
                if text_sha not in by_text:
                    by_text[text_sha] = {{
                        "id": row.get("id", ""),
                        "duration_sec": dur,
                        "text": row.get("text", ""),
                    }}
        except Exception as exc:
            if len(errors) < 20:
                errors.append({{"line": line_no, "error": f"{{type(exc).__name__}}: {{str(exc)[:300]}}"}})
unique_audio_sec = sum(row["duration_sec"] for row in by_audio.values())
unique_text_sec = sum(row["duration_sec"] for row in by_text.values())
status = "ok_full_internal_dedupe_measured" if (
    source_manifest.exists()
    and rows > 0
    and audio_sha_rows == rows
    and not errors
) else "gaps_found"
out = {{
    "status": status,
    "generated_at_remote": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    "source_label": source_label,
    "manifest_path": str(source_manifest),
    "manifest_exists": source_manifest.exists(),
    "rows": rows,
    "duration_sec": round(total_sec, 6),
    "duration_hours": round(total_sec / 3600.0, 6),
    "audio_sha256_rows": audio_sha_rows,
    "unique_audio_sha256": len(by_audio),
    "unique_audio_duration_sec": round(unique_audio_sec, 6),
    "unique_audio_duration_hours": round(unique_audio_sec / 3600.0, 6),
    "exact_audio_duplicate_surplus_rows": rows - len(by_audio),
    "text_sha1_rows": text_sha_rows,
    "unique_text_sha1": len(by_text),
    "unique_text_duration_sec": round(unique_text_sec, 6),
    "unique_text_duration_hours": round(unique_text_sec / 3600.0, 6),
    "exact_text_duplicate_surplus_rows": rows - len(by_text),
    "errors": errors,
    "elapsed_sec": round(time.time() - started, 3),
    "counted_clean_hours": 0.0,
    "counting_rule": "Full internal dedupe measurement only; no clean hours counted without license/source policy, cross-corpus dedupe, listening, and packaging.",
}}
print(json.dumps(out, ensure_ascii=False, indent=2))
"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-label", required=True)
    parser.add_argument("--source-manifest", required=True)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    parser.add_argument("--remote-python", default=DEFAULT_REMOTE_PYTHON)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    args = parser.parse_args()

    try:
        summary = json.loads(
            run_remote_python(
                args.host,
                args.password,
                args.remote_python,
                remote_python(args.source_manifest, args.source_label),
            )
        )
    except Exception as exc:
        summary = {
            "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "source_label": args.source_label,
            "manifest_path": args.source_manifest,
            "status": "error",
            "error": f"{type(exc).__name__}: {str(exc)[:1000]}",
            "counted_clean_hours": 0.0,
            "counting_rule": "Internal dedupe failed; no clean hours counted.",
        }
    summary["generated_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    summary["host_target"] = args.host
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    raise SystemExit(0 if summary.get("status") == "ok_full_internal_dedupe_measured" else 1)


if __name__ == "__main__":
    main()
