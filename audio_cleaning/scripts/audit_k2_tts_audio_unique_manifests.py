#!/usr/bin/env python3
"""Audit k2 audio-unique TTS manifests for audio availability and duplicates."""

from __future__ import annotations

import argparse
import csv
import json
import shlex
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_BUILD = CATALOG / "k2_tts_audio_unique_manifest_build_20260613.json"
DEFAULT_OUT_JSON = CATALOG / "k2_tts_audio_unique_manifest_audit_20260613.json"
DEFAULT_OUT_TSV = CATALOG / "k2_tts_audio_unique_manifest_audit_20260613.tsv"

DEFAULT_HOST = "k2@100.97.238.103"
DEFAULT_PASSWORD = "codingjokers"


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
        raise RuntimeError(f"k2 audio-unique audit failed with code {proc.returncode}: {proc.stderr.strip()}")
    return proc.stdout


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def write_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = [
        "lane",
        "manifest_path",
        "manifest_exists",
        "manifest_rows",
        "duration_hours",
        "audio_path_rows",
        "existing_audio_files",
        "missing_audio_files",
        "fingerprinted_rows",
        "unique_pcm_sha256",
        "exact_pcm_duplicate_groups",
        "exact_pcm_duplicate_rows",
        "format_counts",
        "status",
    ]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows([{field: row.get(field, "") for field in fields} for row in rows])


def remote_python(manifests: list[dict[str, Any]]) -> str:
    manifest_json = json.dumps(manifests, ensure_ascii=True)
    code = f"""
import hashlib
import json
import wave
from collections import defaultdict
from pathlib import Path

manifests = json.loads({manifest_json!r})

def duration(row):
    for key in ("duration_sec", "duration", "audio_duration"):
        try:
            return float(row.get(key) or 0.0)
        except (TypeError, ValueError):
            continue
    return 0.0

def pcm_sha256(path):
    sha = hashlib.sha256()
    with wave.open(str(path), "rb") as wav:
        channels = wav.getnchannels()
        sample_rate = wav.getframerate()
        sample_width = wav.getsampwidth()
        frames = wav.getnframes()
        remaining = frames
        while remaining:
            take = min(65536, remaining)
            data = wav.readframes(take)
            if not data:
                break
            sha.update(data)
            remaining -= take
    return sha.hexdigest(), channels, sample_rate, sample_width

global_by_sha = defaultdict(list)
lane_rows = []
for item in manifests:
    lane = item["lane"]
    manifest_path = Path(item["manifest_path"])
    row = {{
        "lane": lane,
        "manifest_path": str(manifest_path),
        "expected_rows": int(item.get("expected_rows") or 0),
        "expected_hours": float(item.get("expected_hours") or 0.0),
        "manifest_exists": manifest_path.exists(),
        "manifest_rows": 0,
        "duration_seconds": 0.0,
        "duration_hours": 0.0,
        "audio_path_rows": 0,
        "existing_audio_files": 0,
        "missing_audio_files": 0,
        "fingerprinted_rows": 0,
        "unique_pcm_sha256": 0,
        "exact_pcm_duplicate_groups": 0,
        "exact_pcm_duplicate_rows": 0,
        "format_counts": {{}},
        "missing_audio_samples": [],
        "errors": [],
    }}
    lane_by_sha = defaultdict(list)
    if not manifest_path.exists():
        row["status"] = "missing_manifest"
        lane_rows.append(row)
        continue
    with manifest_path.open("r", encoding="utf-8") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            manifest_row = json.loads(line)
            row["manifest_rows"] += 1
            row["duration_seconds"] += duration(manifest_row)
            audio_path = manifest_row.get("audio_path") or manifest_row.get("audio_filepath") or manifest_row.get("path")
            if not audio_path:
                row["errors"].append({{"line": line_no, "error": "missing_audio_path"}})
                continue
            row["audio_path_rows"] += 1
            path = Path(str(audio_path))
            if not path.exists():
                row["missing_audio_files"] += 1
                if len(row["missing_audio_samples"]) < 10:
                    row["missing_audio_samples"].append({{"line": line_no, "audio_path": str(path)}})
                continue
            row["existing_audio_files"] += 1
            try:
                sha, channels, sample_rate, sample_width = pcm_sha256(path)
            except Exception as exc:
                row["errors"].append({{"line": line_no, "audio_path": str(path), "error": str(exc)[:300]}})
                continue
            row["fingerprinted_rows"] += 1
            fmt = f"{{channels}}ch_{{sample_rate}}hz_{{sample_width}}bytes"
            row["format_counts"][fmt] = row["format_counts"].get(fmt, 0) + 1
            meta = {{"lane": lane, "line": line_no, "audio_path": str(path)}}
            lane_by_sha[sha].append(meta)
            global_by_sha[sha].append(meta)
    lane_duplicates = [items for items in lane_by_sha.values() if len(items) > 1]
    row["duration_hours"] = round(row["duration_seconds"] / 3600.0, 6)
    row["unique_pcm_sha256"] = len(lane_by_sha)
    row["exact_pcm_duplicate_groups"] = len(lane_duplicates)
    row["exact_pcm_duplicate_rows"] = sum(len(items) for items in lane_duplicates)
    row["status"] = "ok" if (
        row["manifest_rows"] == row["audio_path_rows"] == row["existing_audio_files"] == row["fingerprinted_rows"]
        and row["missing_audio_files"] == 0
        and not row["errors"]
        and row["exact_pcm_duplicate_groups"] == 0
    ) else "gaps_found"
    lane_rows.append(row)

global_duplicates = [
    {{"rows": len(items), "lanes": sorted({{item["lane"] for item in items}}), "items": items[:10]}}
    for items in global_by_sha.values()
    if len(items) > 1
]
summary = {{
    "rows": lane_rows,
    "status": "ok" if all(row["status"] == "ok" for row in lane_rows) and not global_duplicates else "gaps_found",
    "lane_count": len(lane_rows),
    "manifest_rows": sum(row["manifest_rows"] for row in lane_rows),
    "duration_hours": round(sum(row["duration_hours"] for row in lane_rows), 6),
    "audio_path_rows": sum(row["audio_path_rows"] for row in lane_rows),
    "existing_audio_files": sum(row["existing_audio_files"] for row in lane_rows),
    "missing_audio_files": sum(row["missing_audio_files"] for row in lane_rows),
    "fingerprinted_rows": sum(row["fingerprinted_rows"] for row in lane_rows),
    "unique_pcm_sha256": len(global_by_sha),
    "exact_pcm_duplicate_groups": len(global_duplicates),
    "exact_pcm_duplicate_rows": sum(group["rows"] for group in global_duplicates),
    "exact_pcm_cross_lane_duplicate_groups": sum(1 for group in global_duplicates if len(group["lanes"]) > 1),
    "exact_pcm_duplicates": global_duplicates[:20],
}}
print(json.dumps(summary, ensure_ascii=False, indent=2))
"""
    return "python3 -c " + shlex.quote(code)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", type=Path, default=DEFAULT_BUILD)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    build = read_json(args.build)
    manifests = [
        {
            "lane": row["lane"],
            "manifest_path": row["output_manifest"],
            "expected_rows": row["output_rows"],
            "expected_hours": row["output_hours"],
        }
        for row in build.get("rows", [])
    ]
    remote_summary = json.loads(run_remote(args.host, args.password, remote_python(manifests)))
    rows = remote_summary["rows"]
    for row in rows:
        row["format_counts"] = json.dumps(row.get("format_counts") or {}, sort_keys=True)
        row["expected_match"] = (
            int(row.get("manifest_rows") or 0) == int(row.get("expected_rows") or 0)
            and round(float(row.get("duration_hours") or 0.0), 6) == round(float(row.get("expected_hours") or 0.0), 6)
        )
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_build": str(args.build),
        "host": args.host,
        "status": remote_summary["status"],
        "lane_count": remote_summary["lane_count"],
        "manifest_rows": remote_summary["manifest_rows"],
        "duration_hours": remote_summary["duration_hours"],
        "audio_path_rows": remote_summary["audio_path_rows"],
        "existing_audio_files": remote_summary["existing_audio_files"],
        "missing_audio_files": remote_summary["missing_audio_files"],
        "fingerprinted_rows": remote_summary["fingerprinted_rows"],
        "unique_pcm_sha256": remote_summary["unique_pcm_sha256"],
        "exact_pcm_duplicate_groups": remote_summary["exact_pcm_duplicate_groups"],
        "exact_pcm_duplicate_rows": remote_summary["exact_pcm_duplicate_rows"],
        "exact_pcm_cross_lane_duplicate_groups": remote_summary["exact_pcm_cross_lane_duplicate_groups"],
        "exact_pcm_duplicates": remote_summary["exact_pcm_duplicates"],
        "rows": rows,
        "out_tsv": str(args.out_tsv),
        "counted_clean_hours": 0.0,
        "counting_rule": "This verifies the audio-unique k2 staging manifests only. It still does not promote final TTS-base hours without listening labels and final packaging.",
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, rows)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
