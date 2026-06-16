#!/usr/bin/env python3
"""Audit k2 TTS silver handoff manifests for referenced audio availability."""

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
DEFAULT_PACKAGING = CATALOG / "tts_silver_handoff_packaging_audit_20260613.json"
DEFAULT_OUT_JSON = CATALOG / "k2_tts_handoff_audio_reference_audit_20260613.json"
DEFAULT_OUT_TSV = CATALOG / "k2_tts_handoff_audio_reference_audit_20260613.tsv"

DEFAULT_HOST = "k2@100.97.238.103"
DEFAULT_PASSWORD = "codingjokers"
DEFAULT_HEADER_SAMPLE_ROWS = 32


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
        raise RuntimeError(f"k2 handoff audio audit failed with code {proc.returncode}: {proc.stderr.strip()}")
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
        "missing_audio_files",
        "existing_audio_files",
        "sampled_header_rows",
        "header_error_rows",
        "unexpected_header_rows",
        "total_audio_bytes",
        "status",
    ]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows([{field: row.get(field, "") for field in fields} for row in rows])


def remote_python(manifests: list[dict[str, Any]], header_sample_rows: int) -> str:
    manifest_json = json.dumps(manifests, ensure_ascii=True)
    code = f"""
import json
import os
import wave
from pathlib import Path

manifests = json.loads({manifest_json!r})
header_sample_rows = {int(header_sample_rows)}

def audit_manifest(item):
    manifest_path = Path(item["manifest_path"])
    out = {{
        "lane": item["lane"],
        "manifest_path": str(manifest_path),
        "expected_rows": int(item.get("expected_rows") or 0),
        "expected_hours": float(item.get("expected_hours") or 0.0),
        "manifest_exists": manifest_path.exists(),
        "manifest_size_bytes": manifest_path.stat().st_size if manifest_path.exists() else 0,
        "manifest_rows": 0,
        "duration_seconds": 0.0,
        "duration_hours": 0.0,
        "audio_path_rows": 0,
        "missing_audio_files": 0,
        "existing_audio_files": 0,
        "total_audio_bytes": 0,
        "sampled_header_rows": 0,
        "header_error_rows": 0,
        "unexpected_header_rows": 0,
        "sample_rate_counts": {{}},
        "channel_counts": {{}},
        "sample_width_counts": {{}},
        "missing_audio_samples": [],
        "header_error_samples": [],
        "unexpected_header_samples": [],
    }}
    if not manifest_path.exists():
        out["status"] = "missing_manifest"
        return out

    seen_for_header = 0
    with manifest_path.open("r", encoding="utf-8") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            out["manifest_rows"] += 1
            row = json.loads(line)
            duration = row.get("duration_sec", row.get("duration", row.get("audio_duration", 0.0)))
            try:
                out["duration_seconds"] += float(duration or 0.0)
            except (TypeError, ValueError):
                pass
            audio_path = row.get("audio_path") or row.get("audio_filepath") or row.get("path")
            if not audio_path:
                continue
            out["audio_path_rows"] += 1
            path = Path(str(audio_path))
            if not path.exists():
                out["missing_audio_files"] += 1
                if len(out["missing_audio_samples"]) < 10:
                    out["missing_audio_samples"].append({{"line": line_no, "audio_path": str(path)}})
                continue
            out["existing_audio_files"] += 1
            try:
                out["total_audio_bytes"] += path.stat().st_size
            except OSError:
                pass
            if seen_for_header >= header_sample_rows:
                continue
            seen_for_header += 1
            try:
                with wave.open(str(path), "rb") as wav:
                    sample_rate = wav.getframerate()
                    channels = wav.getnchannels()
                    sample_width = wav.getsampwidth()
                out["sampled_header_rows"] += 1
                out["sample_rate_counts"][str(sample_rate)] = out["sample_rate_counts"].get(str(sample_rate), 0) + 1
                out["channel_counts"][str(channels)] = out["channel_counts"].get(str(channels), 0) + 1
                out["sample_width_counts"][str(sample_width)] = out["sample_width_counts"].get(str(sample_width), 0) + 1
                if sample_rate != 16000 or channels != 1 or sample_width != 2:
                    out["unexpected_header_rows"] += 1
                    if len(out["unexpected_header_samples"]) < 10:
                        out["unexpected_header_samples"].append(
                            {{
                                "line": line_no,
                                "audio_path": str(path),
                                "sample_rate": sample_rate,
                                "channels": channels,
                                "sample_width": sample_width,
                            }}
                        )
            except Exception as exc:
                out["header_error_rows"] += 1
                if len(out["header_error_samples"]) < 10:
                    out["header_error_samples"].append({{"line": line_no, "audio_path": str(path), "error": str(exc)}})

    out["duration_hours"] = round(out["duration_seconds"] / 3600.0, 6)
    if out["missing_audio_files"] == 0 and out["audio_path_rows"] == out["manifest_rows"]:
        out["status"] = "ok_audio_references_resolve"
    else:
        out["status"] = "audio_reference_gaps"
    return out

rows = [audit_manifest(item) for item in manifests]
summary = {{
    "rows": rows,
    "lane_count": len(rows),
    "manifest_exists_lanes": sum(1 for row in rows if row["manifest_exists"]),
    "manifest_rows": sum(int(row["manifest_rows"]) for row in rows),
    "duration_hours": round(sum(float(row["duration_hours"]) for row in rows), 6),
    "audio_path_rows": sum(int(row["audio_path_rows"]) for row in rows),
    "existing_audio_files": sum(int(row["existing_audio_files"]) for row in rows),
    "missing_audio_files": sum(int(row["missing_audio_files"]) for row in rows),
    "sampled_header_rows": sum(int(row["sampled_header_rows"]) for row in rows),
    "header_error_rows": sum(int(row["header_error_rows"]) for row in rows),
    "unexpected_header_rows": sum(int(row["unexpected_header_rows"]) for row in rows),
    "total_audio_bytes": sum(int(row["total_audio_bytes"]) for row in rows),
}}
summary["status"] = "ok" if (
    summary["lane_count"] == summary["manifest_exists_lanes"]
    and summary["manifest_rows"] == summary["audio_path_rows"] == summary["existing_audio_files"]
    and summary["missing_audio_files"] == 0
    and summary["header_error_rows"] == 0
    and summary["unexpected_header_rows"] == 0
) else "gaps_found"
print(json.dumps(summary, ensure_ascii=False, indent=2))
"""
    return "python3 -c " + shlex.quote(code)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--packaging", type=Path, default=DEFAULT_PACKAGING)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    parser.add_argument("--header-sample-rows", type=int, default=DEFAULT_HEADER_SAMPLE_ROWS)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    packaging = read_json(args.packaging)
    manifests = [
        {
            "lane": row["lane"],
            "manifest_path": row["manifest_copy"],
            "expected_rows": row["rows"],
            "expected_hours": row["hours"],
        }
        for row in packaging.get("rows", [])
        if row.get("manifest_copy")
    ]
    remote_out = run_remote(args.host, args.password, remote_python(manifests, args.header_sample_rows))
    remote_summary = json.loads(remote_out)
    rows = remote_summary["rows"]
    for row in rows:
        row["expected_match"] = (
            int(row["manifest_rows"]) == int(row["expected_rows"])
            and round(float(row["duration_hours"]), 6) == round(float(row["expected_hours"]), 6)
        )

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_packaging": str(args.packaging),
        "host": args.host,
        "header_sample_rows_per_lane": args.header_sample_rows,
        "status": remote_summary["status"],
        "lane_count": remote_summary["lane_count"],
        "manifest_exists_lanes": remote_summary["manifest_exists_lanes"],
        "manifest_rows": remote_summary["manifest_rows"],
        "duration_hours": remote_summary["duration_hours"],
        "audio_path_rows": remote_summary["audio_path_rows"],
        "existing_audio_files": remote_summary["existing_audio_files"],
        "missing_audio_files": remote_summary["missing_audio_files"],
        "sampled_header_rows": remote_summary["sampled_header_rows"],
        "header_error_rows": remote_summary["header_error_rows"],
        "unexpected_header_rows": remote_summary["unexpected_header_rows"],
        "total_audio_bytes": remote_summary["total_audio_bytes"],
        "rows": rows,
        "out_tsv": str(args.out_tsv),
        "counted_clean_hours": 0.0,
        "counting_rule": "This proves referenced k2 handoff audio availability only. Final TTS-base hours remain 0 until human listening labels and final packaging/upload are closed.",
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, rows)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
