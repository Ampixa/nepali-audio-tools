#!/usr/bin/env python3
"""Replace stale TTS listening rows that were dropped from audio-unique manifests."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shlex
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_ALIGNMENT = CATALOG / "tts_listening_master_audio_unique_alignment_20260613.json"
DEFAULT_SOURCE_SHEET = (
    CATALOG / "k2_podcast_extra_gate_20260613" / "listening_review_pack_20260613_seed20260613" / "review_sheet.tsv"
)
DEFAULT_MASTER = CATALOG / "tts_listening_master_queue_20260613.tsv"
DEFAULT_BUNDLE = CATALOG / "tts_listening_master_audio_20260613"
DEFAULT_AUDIO_UNIQUE_MANIFEST = (
    "/Volumes/T9/asr_work/tts_handoffs_audio_unique_20260613/"
    "podcast_extra_20260613/manifest_keep_dedup_text_clean_audio_unique.jsonl"
)
DEFAULT_HOST = "k2@100.97.238.103"
DEFAULT_PASSWORD = "codingjokers"
DEFAULT_OUT_JSON = CATALOG / "tts_listening_master_audio_unique_repair_20260613.json"

MASTER_ID = "04_podcast_extra_20260613_040"
SOURCE_REVIEW_INDEX = "40"
REPLACEMENT_ID = "yt_9Ig0hTzKC-U_000128"


def read_tsv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        return list(reader.fieldnames or []), list(reader)


def write_tsv(path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, delimiter="\t", fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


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


def fetch_replacement_row(host: str, password: str, manifest: str) -> dict[str, Any]:
    code = f"""
import json
target = {REPLACEMENT_ID!r}
with open({manifest!r}, encoding="utf-8") as f:
    for line in f:
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("id") == target:
            print(json.dumps(row, ensure_ascii=False))
            break
    else:
        raise SystemExit(f"missing replacement id {{target}}")
"""
    proc = subprocess.run(
        ssh_command(host, password, "python3 -c " + shlex.quote(code)),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"replacement lookup failed: {proc.stderr.strip()}")
    return json.loads(proc.stdout)


def scp_from_k2(host: str, password: str, remote_path: str, local_path: Path) -> None:
    local_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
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
        str(local_path),
    ]
    proc = subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode != 0:
        raise RuntimeError(f"scp failed: {proc.stderr.strip()}")


def as_str(value: Any) -> str:
    return "" if value is None else str(value)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--alignment", type=Path, default=DEFAULT_ALIGNMENT)
    parser.add_argument("--source-sheet", type=Path, default=DEFAULT_SOURCE_SHEET)
    parser.add_argument("--master", type=Path, default=DEFAULT_MASTER)
    parser.add_argument("--bundle-dir", type=Path, default=DEFAULT_BUNDLE)
    parser.add_argument("--audio-unique-manifest", default=DEFAULT_AUDIO_UNIQUE_MANIFEST)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    args = parser.parse_args()

    alignment = read_json(args.alignment)
    stale_rows = alignment.get("stale_rows") or []
    if len(stale_rows) != 1 or stale_rows[0].get("master_review_id") != MASTER_ID:
        raise RuntimeError("expected exactly the known stale master row before repair")

    replacement = fetch_replacement_row(args.host, args.password, args.audio_unique_manifest)
    replacement_audio = str(replacement["audio_path"])

    sheet_fields, sheet_rows = read_tsv(args.source_sheet)
    target_rows = [row for row in sheet_rows if row.get("review_index") == SOURCE_REVIEW_INDEX]
    if len(target_rows) != 1:
        raise RuntimeError(f"expected one source sheet row review_index={SOURCE_REVIEW_INDEX}")
    old_source_row = dict(target_rows[0])
    target = target_rows[0]
    updates = {
        "review_bucket": "audio_unique_exact_pcm_keeper_replacement",
        "id": as_str(replacement.get("id")),
        "video_id": as_str(replacement.get("video_id")),
        "channel": as_str(replacement.get("channel")),
        "title": as_str(replacement.get("title")),
        "duration_sec": as_str(replacement.get("duration_sec")),
        "segment_start_sec": as_str(replacement.get("segment_start_sec")),
        "segment_end_sec": as_str(replacement.get("segment_end_sec")),
        "speaker_id": as_str(replacement.get("speaker_id")),
        "music_score": as_str(replacement.get("music_score")),
        "noise_score": as_str(replacement.get("noise_score")),
        "snr_proxy_db": as_str(replacement.get("snr_proxy_db")),
        "rms_dbfs": as_str(replacement.get("rms_dbfs")),
        "peak_dbfs": as_str(replacement.get("peak_dbfs")),
        "speech_event_score": as_str(replacement.get("speech_event_score")),
        "caption_lang": as_str(replacement.get("caption_lang")),
        "source_url": as_str(replacement.get("source_url")),
        "audio_file": replacement_audio,
        "text": as_str(replacement.get("text") or replacement.get("reference_text")),
        "label_audio_clean": "",
        "label_text_match": "",
        "label_single_speaker": "",
        "notes": "",
    }
    for key, value in updates.items():
        if key in sheet_fields:
            target[key] = value
    write_tsv(args.source_sheet, sheet_fields, sheet_rows)

    # Rebuild master queue from source sheets so source_row_id/id stay consistent.
    subprocess.run([sys.executable, str(ROOT / "scripts" / "build_tts_listening_master_queue.py")], check=True)

    master_fields, master_rows = read_tsv(args.master)
    master_target = [row for row in master_rows if row.get("master_review_id") == MASTER_ID]
    if len(master_target) != 1:
        raise RuntimeError(f"expected one master row {MASTER_ID}")
    local_audio = Path(master_target[0]["local_audio_file"])
    scp_from_k2(args.host, args.password, replacement_audio, local_audio)

    manifest_path = args.bundle_dir / "audio_bundle_manifest.jsonl"
    bundle_rows = read_jsonl(manifest_path)
    bundle_target = [row for row in bundle_rows if row.get("master_review_id") == MASTER_ID]
    if len(bundle_target) != 1:
        raise RuntimeError(f"expected one bundle manifest row {MASTER_ID}")
    bundle_target[0].update(
        {
            "lane": "podcast_extra_20260613",
            "source_row_id": REPLACEMENT_ID,
            "remote_audio_file": replacement_audio,
            "local_relpath": str(local_audio.relative_to(args.bundle_dir)),
            "duration_sec": as_str(replacement.get("duration_sec")),
            "text": as_str(replacement.get("text") or replacement.get("reference_text")),
            "bytes": local_audio.stat().st_size,
            "sha256": sha256(local_audio),
        }
    )
    write_jsonl(manifest_path, bundle_rows)

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "repaired",
        "master_review_id": MASTER_ID,
        "source_sheet": str(args.source_sheet),
        "source_review_index": SOURCE_REVIEW_INDEX,
        "old_source_row_id": old_source_row.get("id"),
        "replacement_source_row_id": REPLACEMENT_ID,
        "replacement_audio": replacement_audio,
        "local_audio_file": str(local_audio),
        "local_audio_bytes": local_audio.stat().st_size,
        "local_audio_sha256": sha256(local_audio),
        "bundle_manifest": str(manifest_path),
        "counting_rule": "This repairs the listening review queue only. It does not promote any TTS hours without human labels and final packaging.",
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
