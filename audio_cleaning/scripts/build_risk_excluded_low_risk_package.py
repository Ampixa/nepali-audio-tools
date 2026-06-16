#!/usr/bin/env python3
"""Stage a combined low-risk package that excludes machine-QC risk rows."""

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
DEFAULT_TTS_PACKAGE = CATALOG / "k2_tts_audio_unique_prefinal_package_20260614.json"
DEFAULT_TTS_RISK = CATALOG / "k2_tts_audio_unique_prefinal_audio_quality_risk_rows_20260614.tsv"
DEFAULT_INDIC_PACKAGE = CATALOG / "k2_ai4bharat_indicvoices_r_prefinal_package_20260614.json"
DEFAULT_INDIC_RISK = CATALOG / "k2_ai4bharat_indicvoices_r_prefinal_audio_quality_risk_rows_20260614.tsv"
DEFAULT_OUT_JSON = CATALOG / "risk_excluded_low_risk_package_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "risk_excluded_low_risk_package_20260614.tsv"
DEFAULT_REMOTE_ROOT = "/Volumes/T9/asr_work/risk_excluded_low_risk_package_20260614"
DEFAULT_HOST = "k2@100.97.238.103"
DEFAULT_PASSWORD = "codingjokers"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def risk_ids(path: Path) -> set[str]:
    return {row["id"] for row in read_tsv(path)}


def write_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = [
        "lane",
        "source",
        "source_manifest",
        "package_manifest",
        "audio_dir",
        "rows",
        "duration_hours",
        "excluded_risk_rows",
        "excluded_risk_hours",
        "linked_audio_files",
        "copied_audio_files",
        "existing_audio_files",
        "missing_audio_files",
        "error_rows",
        "status",
    ]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def ssh_command(host: str, password: str, remote_script: str) -> list[str]:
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
        "bash -lc " + shlex.quote(remote_script),
    ]


def run_remote(host: str, password: str, payload: dict[str, Any]) -> dict[str, Any]:
    code = r"""
import json
import os
import re
import shutil
import sys
from pathlib import Path

payload = json.load(sys.stdin)
remote_root = Path(payload["remote_root"])
remote_root.mkdir(parents=True, exist_ok=True)

def duration(row):
    for key in ("duration_sec", "duration", "audio_duration", "header_duration"):
        if row.get(key) in (None, ""):
            continue
        try:
            return float(row.get(key))
        except (TypeError, ValueError):
            pass
    return 0.0

def safe_name(value, fallback):
    value = str(value or fallback)
    value = re.sub(r"[^A-Za-z0-9_.-]+", "_", value).strip("._")
    return value[:180] or str(fallback)

lane_summaries = []
for item in payload["lanes"]:
    lane = item["lane"]
    source = item["source"]
    source_remote_root = Path(item["source_remote_root"])
    source_manifest = Path(item["source_manifest"])
    risk_ids = set(item["risk_ids"])
    lane_dir = remote_root / lane
    audio_dir = lane_dir / "audio"
    manifest_dir = lane_dir / "manifests"
    audio_dir.mkdir(parents=True, exist_ok=True)
    manifest_dir.mkdir(parents=True, exist_ok=True)
    package_manifest = manifest_dir / "manifest_low_risk.jsonl"
    seen_names = set()
    kept_rows = 0
    kept_seconds = 0.0
    excluded_rows = 0
    excluded_seconds = 0.0
    linked = 0
    copied = 0
    existing = 0
    missing = 0
    errors = []
    with source_manifest.open("r", encoding="utf-8") as fin, package_manifest.open("w", encoding="utf-8") as fout:
        for line_no, line in enumerate(fin, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            row_duration = duration(row)
            row_id = str(row.get("id") or "")
            if row_id in risk_ids:
                excluded_rows += 1
                excluded_seconds += row_duration
                continue
            kept_rows += 1
            kept_seconds += row_duration
            audio_value = row.get("audio_path") or row.get("audio_filepath") or row.get("path") or ""
            src_audio = Path(str(audio_value))
            if not src_audio.is_absolute():
                src_audio = source_remote_root / src_audio
            stem = safe_name(row.get("id") or row.get("utt_id") or row.get("row_id"), line_no)
            suffix = src_audio.suffix.lower() or ".wav"
            name = stem + suffix
            if name in seen_names:
                name = stem + "_" + str(line_no) + suffix
            seen_names.add(name)
            rel_audio = Path(lane) / "audio" / name
            dst_audio = remote_root / rel_audio
            if not src_audio.exists():
                missing += 1
                errors.append({"line": line_no, "id": row.get("id"), "error": "missing_audio", "source": str(src_audio)})
            else:
                try:
                    if dst_audio.exists():
                        if dst_audio.stat().st_size == src_audio.stat().st_size:
                            existing += 1
                        else:
                            errors.append({"line": line_no, "id": row.get("id"), "error": "existing_size_mismatch", "dest": str(dst_audio)})
                    else:
                        try:
                            os.link(src_audio, dst_audio)
                            linked += 1
                        except OSError:
                            shutil.copy2(src_audio, dst_audio)
                            copied += 1
                except Exception as exc:
                    errors.append({"line": line_no, "id": row.get("id"), "error": type(exc).__name__, "message": str(exc)})
            out_row = dict(row)
            out_row["source_package_manifest"] = str(source_manifest)
            out_row["original_audio_path"] = str(src_audio)
            out_row["audio_path"] = str(rel_audio)
            out_row["audio_filepath"] = str(rel_audio)
            out_row["package_lane"] = lane
            out_row["risk_excluded"] = True
            fout.write(json.dumps(out_row, ensure_ascii=False) + "\n")
    summary = {
        "lane": lane,
        "source": source,
        "source_manifest": str(source_manifest),
        "package_manifest": str(package_manifest),
        "audio_dir": str(audio_dir),
        "rows": kept_rows,
        "duration_hours": round(kept_seconds / 3600.0, 6),
        "excluded_risk_rows": excluded_rows,
        "excluded_risk_hours": round(excluded_seconds / 3600.0, 6),
        "linked_audio_files": linked,
        "copied_audio_files": copied,
        "existing_audio_files": existing,
        "missing_audio_files": missing,
        "error_rows": len(errors),
        "errors": errors[:20],
    }
    summary["status"] = "ok" if missing == 0 and not errors else "error"
    (lane_dir / "low_risk_package_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lane_summaries.append(summary)

total = {
    "remote_root": str(remote_root),
    "lane_count": len(lane_summaries),
    "rows": sum(row["rows"] for row in lane_summaries),
    "duration_hours": round(sum(row["duration_hours"] for row in lane_summaries), 6),
    "excluded_risk_rows": sum(row["excluded_risk_rows"] for row in lane_summaries),
    "excluded_risk_hours": round(sum(row["excluded_risk_hours"] for row in lane_summaries), 6),
    "linked_audio_files": sum(row["linked_audio_files"] for row in lane_summaries),
    "copied_audio_files": sum(row["copied_audio_files"] for row in lane_summaries),
    "existing_audio_files": sum(row["existing_audio_files"] for row in lane_summaries),
    "missing_audio_files": sum(row["missing_audio_files"] for row in lane_summaries),
    "error_rows": sum(row["error_rows"] for row in lane_summaries),
    "lane_summaries": lane_summaries,
}
total["status"] = "ok_risk_excluded_package_staged" if total["missing_audio_files"] == 0 and total["error_rows"] == 0 else "error"
(remote_root / "risk_excluded_package_summary.json").write_text(json.dumps(total, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps(total, ensure_ascii=False))
"""
    proc = subprocess.run(
        ssh_command(host, password, "python3 -c " + shlex.quote(code)),
        input=json.dumps(payload),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    return json.loads(proc.stdout)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tts-package", type=Path, default=DEFAULT_TTS_PACKAGE)
    parser.add_argument("--tts-risk", type=Path, default=DEFAULT_TTS_RISK)
    parser.add_argument("--indic-package", type=Path, default=DEFAULT_INDIC_PACKAGE)
    parser.add_argument("--indic-risk", type=Path, default=DEFAULT_INDIC_RISK)
    parser.add_argument("--remote-root", default=DEFAULT_REMOTE_ROOT)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    tts_package = read_json(args.tts_package)
    indic_package = read_json(args.indic_package)
    tts_risk_ids = risk_ids(args.tts_risk)
    indic_risk_ids = risk_ids(args.indic_risk)
    lanes: list[dict[str, Any]] = []
    for row in tts_package["lane_summaries"]:
        lanes.append(
            {
                "lane": "tts_" + row["lane"],
                "source": "current_audio_unique_tts_silver",
                "source_remote_root": tts_package["remote_root"],
                "source_manifest": row["package_manifest"],
                "risk_ids": sorted(tts_risk_ids),
            }
        )
    for row in indic_package["lane_summaries"]:
        lanes.append(
            {
                "lane": row["lane"],
                "source": "AI4Bharat_IndicVoices_R_Nepali",
                "source_remote_root": indic_package["remote_root"],
                "source_manifest": row["package_manifest"],
                "risk_ids": sorted(indic_risk_ids),
            }
        )
    payload = {"remote_root": args.remote_root, "lanes": lanes}
    remote_summary = run_remote(args.host, args.password, payload)
    lane_summaries = remote_summary["lane_summaries"]
    tts_rows = [row for row in lane_summaries if row["source"] == "current_audio_unique_tts_silver"]
    indic_rows = [row for row in lane_summaries if row["source"] == "AI4Bharat_IndicVoices_R_Nepali"]
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "host": args.host,
        "remote_root": remote_summary["remote_root"],
        "status": remote_summary["status"],
        "lane_count": remote_summary["lane_count"],
        "rows": remote_summary["rows"],
        "duration_hours": remote_summary["duration_hours"],
        "excluded_risk_rows": remote_summary["excluded_risk_rows"],
        "excluded_risk_hours": remote_summary["excluded_risk_hours"],
        "linked_audio_files": remote_summary["linked_audio_files"],
        "copied_audio_files": remote_summary["copied_audio_files"],
        "existing_audio_files": remote_summary["existing_audio_files"],
        "missing_audio_files": remote_summary["missing_audio_files"],
        "error_rows": remote_summary["error_rows"],
        "tts_low_risk_rows": sum(row["rows"] for row in tts_rows),
        "tts_low_risk_hours": round(sum(row["duration_hours"] for row in tts_rows), 6),
        "indicvoices_low_risk_rows": sum(row["rows"] for row in indic_rows),
        "indicvoices_low_risk_hours": round(sum(row["duration_hours"] for row in indic_rows), 6),
        "lane_summaries": lane_summaries,
        "out_tsv": str(args.out_tsv),
        "counted_clean_hours": 0.0,
        "counting_rule": "This stages risk-excluded low-risk packages only. It counts 0 clean hours until labels, policy, package audit, final accounting, and validation pass.",
        "source_artifacts": {
            "tts_package": str(args.tts_package),
            "tts_risk": str(args.tts_risk),
            "indic_package": str(args.indic_package),
            "indic_risk": str(args.indic_risk),
        },
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, lane_summaries)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
