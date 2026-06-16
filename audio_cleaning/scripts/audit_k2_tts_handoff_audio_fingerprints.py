#!/usr/bin/env python3
"""Audit full-corpus exact audio fingerprints for k2 TTS handoff WAVs."""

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
DEFAULT_REFERENCES = CATALOG / "k2_tts_handoff_audio_reference_audit_20260613.json"
DEFAULT_OUT_JSON = CATALOG / "k2_tts_handoff_audio_fingerprint_audit_20260613.json"
DEFAULT_OUT_TSV = CATALOG / "k2_tts_handoff_audio_fingerprint_audit_20260613.tsv"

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
        raise RuntimeError(f"k2 handoff fingerprint audit failed with code {proc.returncode}: {proc.stderr.strip()}")
    return proc.stdout


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def write_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = [
        "lane",
        "manifest_rows",
        "fingerprinted_rows",
        "error_rows",
        "unique_pcm_sha256",
        "exact_pcm_duplicate_groups",
        "exact_pcm_duplicate_rows",
        "exact_pcm_duplicate_surplus_rows",
        "exact_pcm_duplicate_surplus_duration_hours",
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

def pcm_sha256(path):
    sha = hashlib.sha256()
    with wave.open(str(path), "rb") as wav:
        channels = wav.getnchannels()
        sample_rate = wav.getframerate()
        sample_width = wav.getsampwidth()
        frames = wav.getnframes()
        remaining = frames
        chunk = 65536
        while remaining:
            take = min(chunk, remaining)
            data = wav.readframes(take)
            if not data:
                break
            sha.update(data)
            remaining -= take
    return sha.hexdigest(), channels, sample_rate, sample_width, frames

def audit_manifest(item, global_by_sha):
    manifest_path = Path(item["manifest_path"])
    lane = item["lane"]
    row = {{
        "lane": lane,
        "manifest_path": str(manifest_path),
        "manifest_rows": 0,
        "fingerprinted_rows": 0,
        "error_rows": 0,
        "unique_pcm_sha256": 0,
        "exact_pcm_duplicate_groups": 0,
        "exact_pcm_duplicate_rows": 0,
        "exact_pcm_duplicate_surplus_rows": 0,
        "exact_pcm_duplicate_surplus_duration_hours": 0.0,
        "format_counts": {{}},
        "errors": [],
        "duplicate_examples": [],
        "status": "missing_manifest" if not manifest_path.exists() else "ok",
    }}
    if not manifest_path.exists():
        return row, []

    by_sha = defaultdict(list)
    with manifest_path.open("r", encoding="utf-8") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            row["manifest_rows"] += 1
            manifest_row = json.loads(line)
            audio_path = manifest_row.get("audio_path") or manifest_row.get("audio_filepath") or manifest_row.get("path")
            if not audio_path:
                row["error_rows"] += 1
                if len(row["errors"]) < 10:
                    row["errors"].append({{"line": line_no, "error": "missing_audio_path"}})
                continue
            try:
                sha, channels, sample_rate, sample_width, frames = pcm_sha256(Path(str(audio_path)))
            except Exception as exc:
                row["error_rows"] += 1
                if len(row["errors"]) < 10:
                    row["errors"].append({{"line": line_no, "audio_path": str(audio_path), "error": str(exc)[:300]}})
                continue
            row["fingerprinted_rows"] += 1
            fmt = f"{{channels}}ch_{{sample_rate}}hz_{{sample_width}}bytes"
            row["format_counts"][fmt] = row["format_counts"].get(fmt, 0) + 1
            item_meta = {{
                "lane": lane,
                "line": line_no,
                "audio_path": str(audio_path),
                "source_url": manifest_row.get("source_url") or manifest_row.get("url") or "",
                "duration_sec": manifest_row.get("duration_sec") or manifest_row.get("duration") or manifest_row.get("audio_duration") or "",
                "frames": frames,
            }}
            by_sha[sha].append(item_meta)
            global_by_sha[sha].append(item_meta)

    duplicate_groups = []
    for sha, items in by_sha.items():
        if len(items) > 1:
            duplicate_groups.append({{"pcm_sha256": sha, "rows": len(items), "items": items}})
    duplicate_groups.sort(key=lambda group: (-group["rows"], group["pcm_sha256"]))
    row["unique_pcm_sha256"] = len(by_sha)
    row["exact_pcm_duplicate_groups"] = len(duplicate_groups)
    row["exact_pcm_duplicate_rows"] = sum(group["rows"] for group in duplicate_groups)
    row["exact_pcm_duplicate_surplus_rows"] = sum(group["rows"] - 1 for group in duplicate_groups)
    duplicate_surplus_seconds = 0.0
    for group in duplicate_groups:
        sorted_items = sorted(group["items"], key=lambda item: (str(item["duration_sec"]), item["audio_path"]))
        for duplicate_item in sorted_items[1:]:
            try:
                duplicate_surplus_seconds += float(duplicate_item.get("duration_sec") or 0.0)
            except (TypeError, ValueError):
                pass
    row["exact_pcm_duplicate_surplus_duration_hours"] = round(duplicate_surplus_seconds / 3600.0, 6)
    row["duplicate_examples"] = duplicate_groups[:20]
    row["status"] = "ok" if row["error_rows"] == 0 else "errors"
    return row, duplicate_groups

lane_rows = []
global_by_sha = defaultdict(list)
for item in manifests:
    lane_row, _lane_duplicates = audit_manifest(item, global_by_sha)
    lane_rows.append(lane_row)

global_duplicates = [
    {{"pcm_sha256": sha, "rows": len(items), "lanes": sorted({{item["lane"] for item in items}}), "items": items}}
    for sha, items in global_by_sha.items()
    if len(items) > 1
]
global_duplicates.sort(key=lambda group: (-group["rows"], group["pcm_sha256"]))
global_duplicate_surplus_seconds = 0.0
for group in global_duplicates:
    sorted_items = sorted(group["items"], key=lambda item: (str(item["duration_sec"]), item["audio_path"]))
    for duplicate_item in sorted_items[1:]:
        try:
            global_duplicate_surplus_seconds += float(duplicate_item.get("duration_sec") or 0.0)
        except (TypeError, ValueError):
            pass
summary = {{
    "status": "ok" if all(row["status"] == "ok" for row in lane_rows) else "errors",
    "lane_count": len(lane_rows),
    "manifest_rows": sum(row["manifest_rows"] for row in lane_rows),
    "fingerprinted_rows": sum(row["fingerprinted_rows"] for row in lane_rows),
    "error_rows": sum(row["error_rows"] for row in lane_rows),
    "unique_pcm_sha256": len(global_by_sha),
    "exact_pcm_duplicate_groups": len(global_duplicates),
    "exact_pcm_duplicate_rows": sum(group["rows"] for group in global_duplicates),
    "exact_pcm_duplicate_surplus_rows": sum(group["rows"] - 1 for group in global_duplicates),
    "exact_pcm_duplicate_surplus_duration_hours": round(global_duplicate_surplus_seconds / 3600.0, 6),
    "exact_pcm_cross_lane_duplicate_groups": sum(1 for group in global_duplicates if len(group["lanes"]) > 1),
    "exact_pcm_duplicates": global_duplicates,
    "rows": lane_rows,
}}
print(json.dumps(summary, ensure_ascii=False, indent=2))
"""
    return "python3 -c " + shlex.quote(code)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--references", type=Path, default=DEFAULT_REFERENCES)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    references = read_json(args.references)
    manifests = [
        {"lane": row["lane"], "manifest_path": row["manifest_path"]}
        for row in references.get("rows", [])
        if row.get("manifest_path")
    ]
    remote_out = run_remote(args.host, args.password, remote_python(manifests))
    remote_summary = json.loads(remote_out)
    rows = remote_summary["rows"]
    for row in rows:
        row["format_counts"] = json.dumps(row.get("format_counts") or {}, sort_keys=True)

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_references": str(args.references),
        "host": args.host,
        "status": remote_summary["status"],
        "lane_count": remote_summary["lane_count"],
        "manifest_rows": remote_summary["manifest_rows"],
        "fingerprinted_rows": remote_summary["fingerprinted_rows"],
        "error_rows": remote_summary["error_rows"],
        "unique_pcm_sha256": remote_summary["unique_pcm_sha256"],
        "exact_pcm_duplicate_groups": remote_summary["exact_pcm_duplicate_groups"],
        "exact_pcm_duplicate_rows": remote_summary["exact_pcm_duplicate_rows"],
        "exact_pcm_duplicate_surplus_rows": remote_summary["exact_pcm_duplicate_surplus_rows"],
        "exact_pcm_duplicate_surplus_duration_hours": remote_summary["exact_pcm_duplicate_surplus_duration_hours"],
        "exact_pcm_cross_lane_duplicate_groups": remote_summary["exact_pcm_cross_lane_duplicate_groups"],
        "exact_pcm_duplicates": remote_summary["exact_pcm_duplicates"],
        "rows": rows,
        "out_tsv": str(args.out_tsv),
        "counted_clean_hours": 0.0,
        "counting_rule": "This audits exact PCM duplicates across the full k2 TTS silver handoff corpus. It does not count final TTS-base hours; listening labels and final packaging remain separate gates.",
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, rows)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
