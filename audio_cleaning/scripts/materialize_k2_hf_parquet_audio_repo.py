#!/usr/bin/env python3
"""Materialize embedded-audio HF Parquet datasets on k2."""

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
DEFAULT_REMOTE_PYTHON = "/Volumes/T9/asr_work/conda/youtube_ingest/bin/python"
DEFAULT_REMOTE_ROOT = "/Volumes/T9/asr_work/hf_parquet_audio_materialized_20260614"
DEFAULT_OUT_JSON = CATALOG / "k2_hf_parquet_audio_materialization_20260614.json"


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
        raise RuntimeError(f"k2 HF Parquet materialization failed with code {proc.returncode}: {proc.stderr.strip()}")
    return proc.stdout


def remote_python(remote_python_bin: str, remote_root: str, repo_id: str, max_rows: int) -> str:
    code = r"""
import hashlib
import io
import json
import os
import re
import time
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import pyarrow.parquet as pq
import soundfile as sf
from huggingface_hub import HfApi, HfFileSystem

repo_id = __REPO_ID__
remote_root = Path(__REMOTE_ROOT__)
max_rows = int(__MAX_ROWS__)
safe_repo = repo_id.replace("/", "__")
out_dir = remote_root / safe_repo
audio_dir = out_dir / "audio"
manifest_path = out_dir / "manifest.jsonl"
summary_path = out_dir / "summary.json"
TEXT_FIELDS = ["text", "sentence", "transcript", "transcription", "reference_text", "normalized", "verbatim", "utt", "caption"]

def token_from_file():
    explicit = os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN")
    if explicit:
        return explicit.strip()
    for path in (Path.home() / ".fmw", Path.home() / ".huggingface" / "token"):
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8").strip()
        if path.name == "token":
            return text
        for line in text.splitlines():
            if line.startswith("HF_TOKEN="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""

def normalize_text(value):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", value or "")).strip()

def text_value(row):
    for field in TEXT_FIELDS:
        value = row.get(field)
        if isinstance(value, str) and value.strip():
            return value
    return ""

def audio_payload(row):
    for field in ("audio", "utterance"):
        value = row.get(field)
        if isinstance(value, dict):
            return value.get("bytes") or b"", value.get("path") or ""
    return row.get("bytes") or b"", row.get("path") or ""

def audio_info(blob):
    info = sf.info(io.BytesIO(blob))
    return {
        "duration_sec": round(float(info.frames) / float(info.samplerate), 6),
        "samplerate": int(info.samplerate),
        "channels": int(info.channels),
        "format": str(info.format),
        "subtype": str(info.subtype),
        "frames": int(info.frames),
    }

started = time.time()
summary = {
    "generated_at_remote": datetime.now().astimezone().isoformat(timespec="seconds"),
    "host": os.uname().nodename,
    "repo_id": repo_id,
    "remote_root": str(remote_root),
    "out_dir": str(out_dir),
    "audio_dir": str(audio_dir),
    "manifest_path": str(manifest_path),
    "max_rows": max_rows,
    "counted_clean_hours": 0.0,
    "counting_rule": "Materialization, decode, and exact-byte dedupe close machine gates only. No clean hours are counted without license/source policy, listening labels, and final packaging.",
}
try:
    token = token_from_file()
    summary["token_present"] = bool(token)
    if not token:
        raise RuntimeError("No HF token found on k2")
    api = HfApi(token=token)
    fs = HfFileSystem(token=token)
    info = api.dataset_info(repo_id, token=token, files_metadata=True)
    files = sorted(
        [
            {"filename": item.rfilename, "size": int(getattr(item, "size", 0) or 0)}
            for item in (info.siblings or [])
            if item.rfilename.endswith(".parquet")
        ],
        key=lambda row: row["filename"],
    )
    audio_dir.mkdir(parents=True, exist_ok=True)
    stat = os.statvfs(str(remote_root))
    summary["t9_available_bytes_before"] = int(stat.f_bavail * stat.f_frsize)
    manifest_tmp = manifest_path.with_suffix(".jsonl.tmp")
    rows_written = 0
    missing_audio_rows = 0
    decode_error_rows = 0
    total_duration_sec = 0.0
    total_audio_bytes = 0
    samplerates = Counter()
    channels = Counter()
    formats = Counter()
    audio_sha_counts = Counter()
    text_sha_counts = Counter()
    errors = []
    file_rows = []
    with manifest_tmp.open("w", encoding="utf-8") as manifest:
        stop = False
        for file_index, file_row in enumerate(files):
            file_started = time.time()
            file_rows_written = 0
            with fs.open(f"datasets/{repo_id}/{file_row['filename']}", "rb") as f:
                parquet = pq.ParquetFile(f)
                schema = set(parquet.schema_arrow.names)
                columns = [name for name in ["audio", "utterance", "bytes", "path", *TEXT_FIELDS] if name in schema]
                for row_group_index in range(parquet.metadata.num_row_groups):
                    table = parquet.read_row_group(row_group_index, columns=columns)
                    for row_index, row in enumerate(table.to_pylist()):
                        if max_rows > 0 and rows_written >= max_rows:
                            stop = True
                            break
                        try:
                            blob, source_audio_path = audio_payload(row)
                            if not blob:
                                missing_audio_rows += 1
                                continue
                            decoded = audio_info(blob)
                            audio_sha = hashlib.sha256(blob).hexdigest()
                            text = text_value(row)
                            text_norm = normalize_text(text)
                            text_sha = hashlib.sha1(text_norm.encode("utf-8")).hexdigest() if text_norm else ""
                            row_id = f"{safe_repo}_{rows_written:07d}"
                            suffix = ".wav" if decoded["format"].upper() == "WAV" else ".audio"
                            audio_path = audio_dir / f"{row_id}{suffix}"
                            audio_path.write_bytes(blob)
                            rows_written += 1
                            file_rows_written += 1
                            total_duration_sec += float(decoded["duration_sec"])
                            total_audio_bytes += len(blob)
                            samplerates[str(decoded["samplerate"])] += 1
                            channels[str(decoded["channels"])] += 1
                            formats[decoded["format"]] += 1
                            audio_sha_counts[audio_sha] += 1
                            if text_sha:
                                text_sha_counts[text_sha] += 1
                            manifest.write(json.dumps({
                                "id": row_id,
                                "repo_id": repo_id,
                                "parquet_file": file_row["filename"],
                                "file_index": file_index,
                                "row_group": row_group_index,
                                "row_index_in_group": row_index,
                                "source_audio_path": source_audio_path,
                                "audio_path": str(audio_path),
                                "duration_sec": decoded["duration_sec"],
                                "samplerate": decoded["samplerate"],
                                "channels": decoded["channels"],
                                "format": decoded["format"],
                                "subtype": decoded["subtype"],
                                "frames": decoded["frames"],
                                "byte_len": len(blob),
                                "audio_sha256": audio_sha,
                                "text": text,
                                "text_norm_sha1": text_sha,
                            }, ensure_ascii=False) + "\n")
                        except Exception as exc:
                            decode_error_rows += 1
                            if len(errors) < 30:
                                errors.append({
                                    "parquet_file": file_row["filename"],
                                    "row_group": row_group_index,
                                    "row_index_in_group": row_index,
                                    "error": f"{type(exc).__name__}: {str(exc)[:300]}",
                                })
                    if stop:
                        break
            file_rows.append({
                "filename": file_row["filename"],
                "size": file_row["size"],
                "rows_written": file_rows_written,
                "elapsed_sec": round(time.time() - file_started, 3),
            })
            if stop:
                break
    manifest_tmp.replace(manifest_path)
    duplicate_audio_groups = sum(1 for count in audio_sha_counts.values() if count > 1)
    duplicate_audio_rows = sum(count for count in audio_sha_counts.values() if count > 1)
    duplicate_audio_surplus_rows = sum(count - 1 for count in audio_sha_counts.values() if count > 1)
    duplicate_text_groups = sum(1 for count in text_sha_counts.values() if count > 1)
    duplicate_text_rows = sum(count for count in text_sha_counts.values() if count > 1)
    duplicate_text_surplus_rows = sum(count - 1 for count in text_sha_counts.values() if count > 1)
    stat_after = os.statvfs(str(remote_root))
    status = "ok_full_materialized" if rows_written and not missing_audio_rows and not decode_error_rows and (max_rows <= 0) else "ok_partial_materialized" if rows_written else "error_no_rows"
    summary.update({
        "status": status,
        "hf_sha": getattr(info, "sha", ""),
        "private": bool(getattr(info, "private", False)),
        "gated": getattr(info, "gated", ""),
        "parquet_files": len(files),
        "parquet_bytes": sum(row["size"] for row in files),
        "file_rows": file_rows,
        "rows_written": rows_written,
        "missing_audio_rows": missing_audio_rows,
        "decode_error_rows": decode_error_rows,
        "errors": errors,
        "duration_sec": round(total_duration_sec, 6),
        "duration_hours": round(total_duration_sec / 3600.0, 6),
        "total_audio_bytes": total_audio_bytes,
        "samplerates": dict(sorted(samplerates.items())),
        "channels": dict(sorted(channels.items())),
        "formats": dict(sorted(formats.items())),
        "unique_audio_sha256": len(audio_sha_counts),
        "exact_audio_duplicate_groups": duplicate_audio_groups,
        "exact_audio_duplicate_rows": duplicate_audio_rows,
        "exact_audio_duplicate_surplus_rows": duplicate_audio_surplus_rows,
        "unique_text_sha1": len(text_sha_counts),
        "exact_text_duplicate_groups": duplicate_text_groups,
        "exact_text_duplicate_rows": duplicate_text_rows,
        "exact_text_duplicate_surplus_rows": duplicate_text_surplus_rows,
        "t9_available_bytes_after": int(stat_after.f_bavail * stat_after.f_frsize),
        "elapsed_sec": round(time.time() - started, 3),
    })
except Exception as exc:
    summary.update({"status": "error", "error": f"{type(exc).__name__}: {str(exc)[:1000]}", "elapsed_sec": round(time.time() - started, 3)})
summary_path.parent.mkdir(parents=True, exist_ok=True)
summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps(summary, ensure_ascii=False, indent=2))
"""
    for key, value in {
        "__REPO_ID__": repr(repo_id),
        "__REMOTE_ROOT__": repr(remote_root),
        "__MAX_ROWS__": str(int(max_rows)),
    }.items():
        code = code.replace(key, value)
    return shlex.quote(remote_python_bin) + " - <<'PY'\n" + code + "\nPY"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    parser.add_argument("--remote-python", default=DEFAULT_REMOTE_PYTHON)
    parser.add_argument("--remote-root", default=DEFAULT_REMOTE_ROOT)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--max-rows", type=int, default=0, help="0 means materialize all rows")
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    args = parser.parse_args()

    try:
        raw = run_remote(
            args.host,
            args.password,
            remote_python(args.remote_python, args.remote_root, args.repo, args.max_rows),
        )
        summary = json.loads(raw)
    except Exception as exc:
        summary = {
            "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "host_target": args.host,
            "repo_id": args.repo,
            "remote_root": args.remote_root,
            "status": "error",
            "error": f"{type(exc).__name__}: {str(exc)[:1000]}",
            "counted_clean_hours": 0.0,
            "counting_rule": "Materialization failed; no clean hours counted.",
        }
    summary["generated_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    summary["host_target"] = args.host
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
