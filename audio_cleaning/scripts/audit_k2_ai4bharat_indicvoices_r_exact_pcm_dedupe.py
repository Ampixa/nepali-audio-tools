#!/usr/bin/env python3
"""Audit exact PCM dedupe for materialized IndicVoices-R Nepali on k2."""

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
DEFAULT_TRAIN_PROGRESS = CATALOG / "k2_ai4bharat_indicvoices_r_materialization_progress_20260613.json"
DEFAULT_TEST_MATERIALIZATION = CATALOG / "k2_ai4bharat_indicvoices_r_test_materialization_20260613.json"
DEFAULT_TTS_AUDIO_UNIQUE_BUILD = CATALOG / "k2_tts_audio_unique_manifest_build_20260613.json"
DEFAULT_K2_ACCEPTED_DEDUP = CATALOG / "k2_audited_clean_audio_dedup_20260612.tsv"
DEFAULT_OUT_JSON = CATALOG / "k2_ai4bharat_indicvoices_r_exact_pcm_dedupe_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "k2_ai4bharat_indicvoices_r_exact_pcm_dedupe_20260614.tsv"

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
        raise RuntimeError(f"k2 IndicVoices exact PCM dedupe failed with code {proc.returncode}: {proc.stderr.strip()}")
    return proc.stdout


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def duration(row: dict[str, Any]) -> float:
    for key in ("duration_sec", "duration", "audio_duration", "header_duration"):
        if row.get(key) in (None, ""):
            continue
        try:
            return float(row[key])
        except (TypeError, ValueError):
            continue
    return 0.0


def write_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = [
        "reference_group",
        "reference_manifest",
        "reference_id",
        "reference_audio_path",
        "indic_id",
        "indic_audio_path",
        "indic_duration",
        "pcm_sha256",
    ]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows([{field: row.get(field, "") for field in fields} for row in rows])


def remote_python(indic_manifests: list[str], reference_manifests: list[dict[str, str]]) -> str:
    indic_json = json.dumps(indic_manifests, ensure_ascii=True)
    refs_json = json.dumps(reference_manifests, ensure_ascii=True)
    code = f"""
import hashlib
import json
import time
import wave
from collections import defaultdict
from pathlib import Path

indic_manifests = json.loads({indic_json!r})
reference_manifests = json.loads({refs_json!r})

def row_duration(row):
    for key in ("duration_sec", "duration", "audio_duration", "header_duration"):
        if row.get(key) in (None, ""):
            continue
        try:
            return float(row[key])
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

started = time.time()
indic_by_sha = defaultdict(list)
indic_rows = 0
indic_audio_path_rows = 0
indic_fingerprinted_rows = 0
indic_duration_seconds = 0.0
indic_missing_audio = 0
indic_errors = []
format_counts = {{}}
for manifest_path in indic_manifests:
    path = Path(manifest_path)
    if not path.exists():
        indic_errors.append({{"manifest": str(path), "error": "missing_manifest"}})
        continue
    with path.open("r", encoding="utf-8") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            indic_rows += 1
            indic_duration_seconds += row_duration(row)
            audio_path = row.get("audio_path") or row.get("audio_filepath") or row.get("path")
            if not audio_path:
                indic_errors.append({{"manifest": str(path), "line": line_no, "error": "missing_audio_path"}})
                continue
            indic_audio_path_rows += 1
            ap = Path(str(audio_path))
            if not ap.exists():
                indic_missing_audio += 1
                if len(indic_errors) < 20:
                    indic_errors.append({{"manifest": str(path), "line": line_no, "audio_path": str(ap), "error": "missing_audio"}})
                continue
            try:
                sha, channels, sample_rate, sample_width = pcm_sha256(ap)
            except Exception as exc:
                if len(indic_errors) < 20:
                    indic_errors.append({{"manifest": str(path), "line": line_no, "audio_path": str(ap), "error": str(exc)[:300]}})
                continue
            indic_fingerprinted_rows += 1
            fmt = f"{{channels}}ch_{{sample_rate}}hz_{{sample_width}}bytes"
            format_counts[fmt] = format_counts.get(fmt, 0) + 1
            indic_by_sha[sha].append({{
                "id": row.get("id", ""),
                "audio_path": str(ap),
                "duration": row_duration(row),
                "manifest": str(path),
                "line": line_no,
            }})

internal_duplicate_groups = [
    {{"pcm_sha256": sha, "rows": len(items), "surplus_rows": len(items) - 1, "surplus_duration": sum(item["duration"] for item in items[1:]), "items": items[:10]}}
    for sha, items in indic_by_sha.items()
    if len(items) > 1
]

reference_summaries = []
reference_hits = []
for ref in reference_manifests:
    group = ref["group"]
    manifest_path = Path(ref["manifest_path"])
    ref_summary = {{
        "group": group,
        "manifest_path": str(manifest_path),
        "manifest_exists": manifest_path.exists(),
        "rows": 0,
        "audio_path_rows": 0,
        "existing_audio_files": 0,
        "fingerprinted_rows": 0,
        "missing_audio_files": 0,
        "duration_seconds": 0.0,
        "duration_hours": 0.0,
        "overlap_rows": 0,
        "overlap_indic_rows": 0,
        "overlap_duration_hours": 0.0,
        "errors": [],
    }}
    if not manifest_path.exists():
        ref_summary["errors"].append({{"error": "missing_manifest"}})
        reference_summaries.append(ref_summary)
        continue
    with manifest_path.open("r", encoding="utf-8") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            ref_summary["rows"] += 1
            ref_summary["duration_seconds"] += row_duration(row)
            audio_path = row.get("audio_path") or row.get("audio_filepath") or row.get("path")
            if not audio_path:
                if len(ref_summary["errors"]) < 10:
                    ref_summary["errors"].append({{"line": line_no, "error": "missing_audio_path"}})
                continue
            ref_summary["audio_path_rows"] += 1
            ap = Path(str(audio_path))
            if not ap.exists():
                ref_summary["missing_audio_files"] += 1
                if len(ref_summary["errors"]) < 10:
                    ref_summary["errors"].append({{"line": line_no, "audio_path": str(ap), "error": "missing_audio"}})
                continue
            ref_summary["existing_audio_files"] += 1
            try:
                sha, channels, sample_rate, sample_width = pcm_sha256(ap)
            except Exception as exc:
                if len(ref_summary["errors"]) < 10:
                    ref_summary["errors"].append({{"line": line_no, "audio_path": str(ap), "error": str(exc)[:300]}})
                continue
            ref_summary["fingerprinted_rows"] += 1
            indic_hits = indic_by_sha.get(sha)
            if not indic_hits:
                continue
            ref_summary["overlap_rows"] += 1
            ref_summary["overlap_indic_rows"] += len(indic_hits)
            ref_summary["overlap_duration_hours"] += sum(item["duration"] for item in indic_hits) / 3600.0
            for indic in indic_hits[:10]:
                reference_hits.append({{
                    "reference_group": group,
                    "reference_manifest": str(manifest_path),
                    "reference_id": row.get("id", ""),
                    "reference_audio_path": str(ap),
                    "indic_id": indic.get("id", ""),
                    "indic_audio_path": indic.get("audio_path", ""),
                    "indic_duration": indic.get("duration", 0.0),
                    "pcm_sha256": sha,
                }})
    ref_summary["duration_hours"] = round(ref_summary["duration_seconds"] / 3600.0, 6)
    ref_summary["overlap_duration_hours"] = round(ref_summary["overlap_duration_hours"], 6)
    ref_summary["status"] = "ok" if (
        ref_summary["rows"] == ref_summary["audio_path_rows"] == ref_summary["existing_audio_files"] == ref_summary["fingerprinted_rows"]
        and ref_summary["missing_audio_files"] == 0
        and not ref_summary["errors"]
    ) else "gaps_found"
    reference_summaries.append(ref_summary)

summary = {{
    "status": "ok_no_exact_pcm_overlap" if not internal_duplicate_groups and not reference_hits and not indic_errors else "overlap_or_gaps_found",
    "indic_manifest_count": len(indic_manifests),
    "indic_rows": indic_rows,
    "indic_audio_path_rows": indic_audio_path_rows,
    "indic_fingerprinted_rows": indic_fingerprinted_rows,
    "indic_duration_hours": round(indic_duration_seconds / 3600.0, 6),
    "indic_unique_pcm_sha256": len(indic_by_sha),
    "indic_missing_audio_files": indic_missing_audio,
    "indic_error_rows": len(indic_errors),
    "indic_errors": indic_errors[:20],
    "indic_format_counts": format_counts,
    "internal_exact_duplicate_groups": len(internal_duplicate_groups),
    "internal_exact_duplicate_rows": sum(group["rows"] for group in internal_duplicate_groups),
    "internal_exact_duplicate_surplus_rows": sum(group["surplus_rows"] for group in internal_duplicate_groups),
    "internal_exact_duplicate_surplus_duration_hours": round(sum(group["surplus_duration"] for group in internal_duplicate_groups) / 3600.0, 6),
    "internal_exact_duplicates": internal_duplicate_groups[:20],
    "reference_manifest_count": len(reference_summaries),
    "reference_rows": sum(item["rows"] for item in reference_summaries),
    "reference_fingerprinted_rows": sum(item["fingerprinted_rows"] for item in reference_summaries),
    "reference_duration_hours": round(sum(item["duration_hours"] for item in reference_summaries), 6),
    "reference_overlap_rows": sum(item["overlap_rows"] for item in reference_summaries),
    "reference_overlap_indic_rows": sum(item["overlap_indic_rows"] for item in reference_summaries),
    "reference_overlap_duration_hours": round(sum(item["overlap_duration_hours"] for item in reference_summaries), 6),
    "reference_summaries": reference_summaries,
    "reference_hits": reference_hits[:200],
    "elapsed_sec": round(time.time() - started, 3),
}}
print(json.dumps(summary, ensure_ascii=False, indent=2))
"""
    return "python3 -c " + shlex.quote(code)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--train-progress", type=Path, default=DEFAULT_TRAIN_PROGRESS)
    parser.add_argument("--test-materialization", type=Path, default=DEFAULT_TEST_MATERIALIZATION)
    parser.add_argument("--tts-audio-unique-build", type=Path, default=DEFAULT_TTS_AUDIO_UNIQUE_BUILD)
    parser.add_argument("--k2-accepted-dedup", type=Path, default=DEFAULT_K2_ACCEPTED_DEDUP)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    train = read_json(args.train_progress)
    test = read_json(args.test_materialization)
    tts = read_json(args.tts_audio_unique_build)
    k2_accepted = read_tsv(args.k2_accepted_dedup)

    indic_manifests = [chunk["manifest_path"] for chunk in train["chunks"] if chunk.get("status") == "ok"]
    indic_manifests.append(test["manifest_path"])
    reference_manifests = [
        {"group": f"tts_audio_unique:{row['lane']}", "manifest_path": row["output_manifest"]}
        for row in tts.get("rows", [])
    ]
    reference_manifests.extend(
        {"group": f"k2_accepted:{row['lane']}", "manifest_path": row["path"]}
        for row in k2_accepted
        if row.get("status", "").startswith("audit_pass")
        and row.get("path")
        and row.get("path") != "all_lanes"
    )

    remote_summary = json.loads(run_remote(args.host, args.password, remote_python(indic_manifests, reference_manifests)))
    generated_at = datetime.now().astimezone().isoformat(timespec="seconds")
    summary = {
        "generated_at": generated_at,
        "source": "AI4Bharat_IndicVoices_R_Nepali",
        "host": args.host,
        **remote_summary,
        "counted_clean_hours": 0.0,
        "counting_rule": "Exact PCM dedupe closes only exact-audio duplicate risk against scanned k2/TTS references. It does not count clean hours until accepted-ASR packaged audio availability, random listening, and final packaging pass.",
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, summary.get("reference_hits", []))
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
