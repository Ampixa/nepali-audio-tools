#!/usr/bin/env python3
"""Audit the k2 prefinal audio-unique TTS package."""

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
DEFAULT_PACKAGE = CATALOG / "k2_tts_audio_unique_prefinal_package_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "k2_tts_audio_unique_prefinal_package_audit_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "k2_tts_audio_unique_prefinal_package_audit_20260614.tsv"

DEFAULT_HOST = "k2@100.97.238.103"
DEFAULT_PASSWORD = "codingjokers"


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
        raise RuntimeError(f"k2 prefinal package audit failed with code {proc.returncode}: {proc.stderr.strip()}")
    return proc.stdout


def write_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = [
        "lane",
        "package_manifest",
        "expected_rows",
        "manifest_rows",
        "duration_hours",
        "relative_audio_path_rows",
        "absolute_audio_path_rows",
        "existing_audio_files",
        "missing_audio_files",
        "fingerprinted_rows",
        "unique_pcm_sha256",
        "exact_pcm_duplicate_groups",
        "format_counts",
        "status",
    ]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows([{field: row.get(field, "") for field in fields} for row in rows])


def remote_python(package: dict[str, Any]) -> str:
    package_json = json.dumps(package, ensure_ascii=True)
    code = f"""
import hashlib
import json
import wave
from collections import defaultdict
from pathlib import Path

package = json.loads({package_json!r})
remote_root = Path(package["remote_root"])

def duration(row):
    for key in ("duration_sec", "duration", "audio_duration", "header_duration"):
        if row.get(key) in (None, ""):
            continue
        try:
            return float(row.get(key))
        except (TypeError, ValueError):
            pass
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
rows = []
for item in package["lane_summaries"]:
    lane = item["lane"]
    manifest = Path(item["package_manifest"])
    lane_by_sha = defaultdict(list)
    row = {{
        "lane": lane,
        "package_manifest": str(manifest),
        "expected_rows": int(item["rows"]),
        "expected_hours": float(item["duration_hours"]),
        "manifest_exists": manifest.exists(),
        "manifest_rows": 0,
        "duration_seconds": 0.0,
        "duration_hours": 0.0,
        "relative_audio_path_rows": 0,
        "absolute_audio_path_rows": 0,
        "existing_audio_files": 0,
        "missing_audio_files": 0,
        "fingerprinted_rows": 0,
        "unique_pcm_sha256": 0,
        "exact_pcm_duplicate_groups": 0,
        "format_counts": {{}},
        "errors": [],
        "missing_audio_samples": [],
    }}
    if not manifest.exists():
        row["status"] = "missing_manifest"
        rows.append(row)
        continue
    with manifest.open("r", encoding="utf-8") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            rec = json.loads(line)
            row["manifest_rows"] += 1
            row["duration_seconds"] += duration(rec)
            audio_value = rec.get("audio_path") or rec.get("audio_filepath") or rec.get("path")
            if not audio_value:
                row["errors"].append({{"line": line_no, "error": "missing_audio_path"}})
                continue
            audio_path = Path(str(audio_value))
            if audio_path.is_absolute():
                row["absolute_audio_path_rows"] += 1
                resolved = audio_path
            else:
                row["relative_audio_path_rows"] += 1
                resolved = remote_root / audio_path
            if not resolved.exists():
                row["missing_audio_files"] += 1
                if len(row["missing_audio_samples"]) < 10:
                    row["missing_audio_samples"].append({{"line": line_no, "audio_path": str(audio_path), "resolved": str(resolved)}})
                continue
            row["existing_audio_files"] += 1
            try:
                sha, channels, sample_rate, sample_width = pcm_sha256(resolved)
            except Exception as exc:
                row["errors"].append({{"line": line_no, "audio_path": str(audio_path), "resolved": str(resolved), "error": str(exc)[:300]}})
                continue
            row["fingerprinted_rows"] += 1
            fmt = f"{{channels}}ch_{{sample_rate}}hz_{{sample_width}}bytes"
            row["format_counts"][fmt] = row["format_counts"].get(fmt, 0) + 1
            meta = {{"lane": lane, "line": line_no, "audio_path": str(audio_path), "resolved": str(resolved)}}
            lane_by_sha[sha].append(meta)
            global_by_sha[sha].append(meta)
    lane_dupes = [items for items in lane_by_sha.values() if len(items) > 1]
    row["duration_hours"] = round(row["duration_seconds"] / 3600.0, 6)
    row["unique_pcm_sha256"] = len(lane_by_sha)
    row["exact_pcm_duplicate_groups"] = len(lane_dupes)
    expected_match = row["manifest_rows"] == row["expected_rows"] and row["duration_hours"] == round(row["expected_hours"], 6)
    row["expected_match"] = expected_match
    row["status"] = "ok" if (
        expected_match
        and row["manifest_rows"] == row["relative_audio_path_rows"] == row["existing_audio_files"] == row["fingerprinted_rows"]
        and row["absolute_audio_path_rows"] == 0
        and row["missing_audio_files"] == 0
        and row["exact_pcm_duplicate_groups"] == 0
        and not row["errors"]
    ) else "gaps_found"
    rows.append(row)

global_dupes = [
    {{"rows": len(items), "lanes": sorted({{item["lane"] for item in items}}), "items": items[:10]}}
    for items in global_by_sha.values()
    if len(items) > 1
]
summary = {{
    "remote_root": str(remote_root),
    "package_status": package.get("status"),
    "rows": rows,
    "lane_count": len(rows),
    "manifest_rows": sum(row["manifest_rows"] for row in rows),
    "duration_hours": round(sum(row["duration_hours"] for row in rows), 6),
    "relative_audio_path_rows": sum(row["relative_audio_path_rows"] for row in rows),
    "absolute_audio_path_rows": sum(row["absolute_audio_path_rows"] for row in rows),
    "existing_audio_files": sum(row["existing_audio_files"] for row in rows),
    "missing_audio_files": sum(row["missing_audio_files"] for row in rows),
    "fingerprinted_rows": sum(row["fingerprinted_rows"] for row in rows),
    "unique_pcm_sha256": len(global_by_sha),
    "exact_pcm_duplicate_groups": len(global_dupes),
    "exact_pcm_duplicate_rows": sum(group["rows"] for group in global_dupes),
    "exact_pcm_cross_lane_duplicate_groups": sum(1 for group in global_dupes if len(group["lanes"]) > 1),
    "exact_pcm_duplicates": global_dupes[:20],
}}
summary["status"] = "ok" if all(row["status"] == "ok" for row in rows) and not global_dupes else "gaps_found"
print(json.dumps(summary, ensure_ascii=False, indent=2))
"""
    return "python3 -c " + shlex.quote(code)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--package", type=Path, default=DEFAULT_PACKAGE)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    package = read_json(args.package)
    remote_summary = json.loads(run_remote(args.host, args.password, remote_python(package)))
    rows = remote_summary["rows"]
    for row in rows:
        row["format_counts"] = json.dumps(row.get("format_counts") or {}, sort_keys=True)
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_package": str(args.package),
        "host": args.host,
        "remote_root": remote_summary["remote_root"],
        "package_status": remote_summary["package_status"],
        "status": remote_summary["status"],
        "lane_count": remote_summary["lane_count"],
        "manifest_rows": remote_summary["manifest_rows"],
        "duration_hours": remote_summary["duration_hours"],
        "relative_audio_path_rows": remote_summary["relative_audio_path_rows"],
        "absolute_audio_path_rows": remote_summary["absolute_audio_path_rows"],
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
        "counting_rule": "This verifies the staged prefinal package. It still counts 0 final TTS-base hours until listening labels, final handoff closure, and acceptance pass.",
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, rows)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
