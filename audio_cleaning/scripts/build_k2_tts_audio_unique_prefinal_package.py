#!/usr/bin/env python3
"""Stage a k2 prefinal package from audio-unique TTS silver manifests."""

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
DEFAULT_OUT_JSON = CATALOG / "k2_tts_audio_unique_prefinal_package_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "k2_tts_audio_unique_prefinal_package_20260614.tsv"

DEFAULT_HOST = "k2@100.97.238.103"
DEFAULT_PASSWORD = "codingjokers"
DEFAULT_REMOTE_ROOT = "/Volumes/T9/asr_work/tts_audio_unique_prefinal_package_20260614"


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
        raise RuntimeError(f"k2 prefinal package build failed with code {proc.returncode}: {proc.stderr.strip()}")
    return proc.stdout


def write_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = [
        "lane",
        "source_manifest",
        "package_manifest",
        "audio_dir",
        "rows",
        "duration_hours",
        "linked_audio_files",
        "copied_audio_files",
        "existing_audio_files",
        "missing_audio_files",
        "error_rows",
        "status",
    ]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows([{field: row.get(field, "") for field in fields} for row in rows])


def remote_python(manifests: list[dict[str, Any]], remote_root: str) -> str:
    manifests_json = json.dumps(manifests, ensure_ascii=True)
    code = f"""
import json
import os
import re
import shutil
from pathlib import Path

manifests = json.loads({manifests_json!r})
remote_root = Path({remote_root!r})
remote_root.mkdir(parents=True, exist_ok=True)

def duration(row):
    for key in ("duration_sec", "duration", "audio_duration"):
        try:
            return float(row.get(key) or 0.0)
        except (TypeError, ValueError):
            pass
    return 0.0

def safe_name(value, fallback):
    value = str(value or fallback)
    value = re.sub(r"[^A-Za-z0-9_.-]+", "_", value).strip("._")
    return value[:180] or str(fallback)

rows = []
for item in manifests:
    lane = item["lane"]
    src_manifest = Path(item["output_manifest"])
    lane_dir = remote_root / lane
    audio_dir = lane_dir / "audio"
    manifest_dir = lane_dir / "manifests"
    audio_dir.mkdir(parents=True, exist_ok=True)
    manifest_dir.mkdir(parents=True, exist_ok=True)
    package_manifest = manifest_dir / "manifest_audio_unique_prefinal.jsonl"
    seen_names = set()
    row_count = 0
    seconds = 0.0
    linked = 0
    copied = 0
    already_existing = 0
    missing = 0
    errors = []
    with src_manifest.open("r", encoding="utf-8") as fin, package_manifest.open("w", encoding="utf-8") as fout:
        for line_no, line in enumerate(fin, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            row_count += 1
            seconds += duration(row)
            src_audio = Path(str(row.get("audio_path") or row.get("audio_filepath") or row.get("path") or ""))
            stem = safe_name(row.get("id") or row.get("utt_id") or row.get("row_id"), line_no)
            name = stem + src_audio.suffix.lower()
            if name in seen_names:
                name = stem + "_" + str(line_no) + src_audio.suffix.lower()
            seen_names.add(name)
            rel_audio = Path(lane) / "audio" / name
            dst_audio = remote_root / rel_audio
            if not src_audio.exists():
                missing += 1
                errors.append({{"line": line_no, "id": row.get("id"), "error": "missing_audio", "source": str(src_audio)}})
            else:
                try:
                    if dst_audio.exists():
                        if dst_audio.stat().st_size == src_audio.stat().st_size:
                            already_existing += 1
                        else:
                            errors.append({{"line": line_no, "id": row.get("id"), "error": "existing_size_mismatch", "dest": str(dst_audio)}})
                    else:
                        try:
                            os.link(src_audio, dst_audio)
                            linked += 1
                        except OSError:
                            shutil.copy2(src_audio, dst_audio)
                            copied += 1
                except Exception as exc:
                    errors.append({{"line": line_no, "id": row.get("id"), "error": type(exc).__name__, "message": str(exc)}})
            out_row = dict(row)
            out_row["original_audio_path"] = str(src_audio)
            out_row["audio_path"] = str(rel_audio)
            out_row["audio_filepath"] = str(rel_audio)
            out_row["package_lane"] = lane
            fout.write(json.dumps(out_row, ensure_ascii=False) + "\\n")
    summary = {{
        "lane": lane,
        "source_manifest": str(src_manifest),
        "package_manifest": str(package_manifest),
        "audio_dir": str(audio_dir),
        "rows": row_count,
        "duration_hours": round(seconds / 3600.0, 6),
        "linked_audio_files": linked,
        "copied_audio_files": copied,
        "existing_audio_files": already_existing,
        "missing_audio_files": missing,
        "error_rows": len(errors),
        "errors": errors[:20],
    }}
    summary["status"] = "ok" if missing == 0 and not errors else "error"
    (lane_dir / "prefinal_package_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
    rows.append(summary)

total = {{
    "remote_root": str(remote_root),
    "lane_count": len(rows),
    "rows": sum(row["rows"] for row in rows),
    "duration_hours": round(sum(row["duration_hours"] for row in rows), 6),
    "linked_audio_files": sum(row["linked_audio_files"] for row in rows),
    "copied_audio_files": sum(row["copied_audio_files"] for row in rows),
    "existing_audio_files": sum(row["existing_audio_files"] for row in rows),
    "missing_audio_files": sum(row["missing_audio_files"] for row in rows),
    "error_rows": sum(row["error_rows"] for row in rows),
    "lane_summaries": rows,
}}
total["status"] = "ok_prefinal_package_staged" if total["missing_audio_files"] == 0 and total["error_rows"] == 0 else "error"
(remote_root / "prefinal_package_summary.json").write_text(json.dumps(total, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
print(json.dumps(total, ensure_ascii=False, indent=2))
"""
    return "python3 -c " + shlex.quote(code)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", type=Path, default=DEFAULT_BUILD)
    parser.add_argument("--remote-root", default=DEFAULT_REMOTE_ROOT)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    build = read_json(args.build)
    manifests = build["rows"]
    remote_summary = json.loads(run_remote(args.host, args.password, remote_python(manifests, args.remote_root)))
    rows = remote_summary["lane_summaries"]
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_build": str(args.build),
        "host": args.host,
        "remote_root": remote_summary["remote_root"],
        "status": remote_summary["status"],
        "lane_count": remote_summary["lane_count"],
        "rows": remote_summary["rows"],
        "duration_hours": remote_summary["duration_hours"],
        "linked_audio_files": remote_summary["linked_audio_files"],
        "copied_audio_files": remote_summary["copied_audio_files"],
        "existing_audio_files": remote_summary["existing_audio_files"],
        "missing_audio_files": remote_summary["missing_audio_files"],
        "error_rows": remote_summary["error_rows"],
        "lane_summaries": rows,
        "out_tsv": str(args.out_tsv),
        "counted_clean_hours": 0.0,
        "counting_rule": "This stages a prefinal audio-unique training package only. It does not count final TTS-base hours until listening labels, final packaging closure, and acceptance pass.",
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, rows)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
