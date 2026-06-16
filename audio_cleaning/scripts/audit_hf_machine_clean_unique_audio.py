#!/usr/bin/env python3
"""Compute row-level unique-audio machine-nonrisk hours for k2 HF manifests."""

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
DEFAULT_HOST = "k2@100.97.238.103"
DEFAULT_PASSWORD = "codingjokers"
DEFAULT_REMOTE_PYTHON = "/Volumes/T9/asr_work/conda/youtube_ingest/bin/python"
DEFAULT_OUT_JSON = CATALOG / "hf_machine_clean_unique_audio_audit_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "hf_machine_clean_unique_audio_audit_20260614.tsv"
DEFAULT_OUT_MD = CATALOG / "hf_machine_clean_unique_audio_audit_20260614.md"

SOURCES = [
    {
        "repo_id": "shunyalabs/nepali-speech-dataset",
        "manifest": "/Volumes/T9/asr_work/hf_parquet_audio_materialized_20260614/shunyalabs__nepali-speech-dataset/manifest.jsonl",
        "risk_tsv": CATALOG / "k2_hf_shunyalabs_nepali_speech_dataset_audio_quality_risk_rows_20260614.tsv",
        "internal_dedupe": CATALOG / "k2_hf_shunyalabs_nepali_speech_dataset_full_internal_dedupe_20260614.json",
    },
    {
        "repo_id": "Bijay13/nepali-podcast-code-switch-asr-dataset",
        "manifest": "/Volumes/T9/asr_work/hf_parquet_audio_materialized_20260614/Bijay13__nepali-podcast-code-switch-asr-dataset/manifest.jsonl",
        "risk_tsv": CATALOG / "k2_hf_bijay13_nepali_podcast_code_switch_audio_quality_risk_rows_20260614.tsv",
        "internal_dedupe": CATALOG / "k2_hf_bijay13_nepali_podcast_code_switch_full_internal_dedupe_20260614.json",
    },
    {
        "repo_id": "pujanpaudel/nepali_speech_to_text",
        "manifest": "/Volumes/T9/asr_work/hf_parquet_audio_materialized_20260614/pujanpaudel__nepali_speech_to_text/manifest.jsonl",
        "risk_tsv": CATALOG / "k2_hf_pujanpaudel_nepali_speech_to_text_audio_quality_risk_rows_20260614.tsv",
        "internal_dedupe": CATALOG / "k2_hf_pujanpaudel_nepali_speech_to_text_full_internal_dedupe_20260614.json",
    },
    {
        "repo_id": "biplov-thapa/nepali-tts-streamable",
        "manifest": "/Volumes/T9/asr_work/hf_parquet_audio_materialized_20260614/biplov-thapa__nepali-tts-streamable/manifest.jsonl",
        "risk_tsv": CATALOG / "k2_hf_biplov_nepali_tts_streamable_audio_quality_risk_rows_20260614.tsv",
        "internal_dedupe": CATALOG / "k2_hf_biplov_nepali_tts_streamable_full_internal_dedupe_20260614.json",
    },
    {
        "repo_id": "amitpant7/nepali-speech-to-text",
        "manifest": "/Volumes/T9/asr_work/hf_parquet_audio_materialized_20260614/amitpant7__nepali-speech-to-text/manifest.jsonl",
        "risk_tsv": CATALOG / "k2_hf_amitpant7_nepali_speech_to_text_audio_quality_risk_rows_20260614.tsv",
        "internal_dedupe": CATALOG / "k2_hf_amitpant7_nepali_speech_to_text_full_internal_dedupe_20260614.json",
    },
    {
        "repo_id": "kshitizzzzzzz/Nepali_ASR_Data",
        "manifest": "/Volumes/T9/asr_work/hf_parquet_audio_materialized_20260614/kshitizzzzzzz__Nepali_ASR_Data/manifest.jsonl",
        "risk_tsv": CATALOG / "k2_hf_kshitiz_nepali_asr_data_audio_quality_risk_rows_20260614.tsv",
        "internal_dedupe": CATALOG / "k2_hf_kshitiz_nepali_asr_data_full_internal_dedupe_20260614.json",
    },
]


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def risk_ids(path: Path) -> set[str]:
    ids: set[str] = set()
    with path.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            value = (row.get("id") or "").strip()
            if value:
                ids.add(value)
    return ids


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


def stream_manifest_rows(host: str, password: str, remote_python: str, manifest: str) -> list[dict[str, Any]]:
    code = f"""
import json
from pathlib import Path

manifest = Path({manifest!r})
with manifest.open("r", encoding="utf-8") as f:
    for line_no, line in enumerate(f, 1):
        if not line.strip():
            continue
        row = json.loads(line)
        out = {{
            "line": line_no,
            "id": row.get("id") or "",
            "duration_sec": float(row.get("duration_sec") or row.get("duration") or 0.0),
            "audio_sha256": row.get("audio_sha256") or "",
            "text_norm_sha1": row.get("text_norm_sha1") or "",
        }}
        print(json.dumps(out, ensure_ascii=False))
"""
    remote_script = shlex.quote(remote_python) + " - <<'PY'\n" + code + "\nPY"
    proc = subprocess.run(
        ssh_command(host, password, remote_script),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"remote manifest read failed for {manifest}: {proc.stderr.strip()}")
    return [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]


def write_tsv(path: Path, rows: list[dict[str, Any]], fields: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: str(row.get(field, "")) for field in fields})


def table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def audit_source(source: dict[str, Any], host: str, password: str, remote_python: str) -> dict[str, Any]:
    risks = risk_ids(source["risk_tsv"])
    rows = stream_manifest_rows(host, password, remote_python, source["manifest"])
    hash_duration: dict[str, float] = {}
    hash_rows: dict[str, int] = {}
    risk_hashes: set[str] = set()
    risk_row_count = 0
    risk_duration_sec = 0.0
    total_duration_sec = 0.0
    missing_audio_hash_rows = 0

    for row in rows:
        row_id = str(row["id"])
        duration = float(row["duration_sec"] or 0.0)
        audio_hash = str(row.get("audio_sha256") or "")
        total_duration_sec += duration
        if not audio_hash:
            missing_audio_hash_rows += 1
            audio_hash = f"missing_hash:{row_id}"
        if audio_hash not in hash_duration:
            hash_duration[audio_hash] = duration
            hash_rows[audio_hash] = 0
        hash_rows[audio_hash] += 1
        if row_id in risks:
            risk_row_count += 1
            risk_duration_sec += duration
            risk_hashes.add(audio_hash)

    unique_hashes = set(hash_duration)
    nonrisk_hashes = unique_hashes - risk_hashes
    unique_audio_duration_sec = sum(hash_duration[h] for h in unique_hashes)
    unique_risk_duration_sec = sum(hash_duration[h] for h in risk_hashes)
    unique_nonrisk_duration_sec = sum(hash_duration[h] for h in nonrisk_hashes)
    dedupe = read_json(source["internal_dedupe"])
    expected_unique_hours = round(float(dedupe.get("unique_audio_duration_hours") or 0.0), 6)
    unique_hours = round(unique_audio_duration_sec / 3600.0, 6)

    return {
        "repo_id": source["repo_id"],
        "manifest": source["manifest"],
        "risk_tsv": str(source["risk_tsv"]),
        "internal_dedupe": str(source["internal_dedupe"]),
        "manifest_rows": len(rows),
        "risk_rows": risk_row_count,
        "line_nonrisk_rows": len(rows) - risk_row_count,
        "duration_hours": round(total_duration_sec / 3600.0, 6),
        "risk_hours": round(risk_duration_sec / 3600.0, 6),
        "line_nonrisk_hours": round((total_duration_sec - risk_duration_sec) / 3600.0, 6),
        "unique_audio_hashes": len(unique_hashes),
        "unique_risk_hashes": len(risk_hashes),
        "unique_nonrisk_hashes": len(nonrisk_hashes),
        "unique_audio_hours": unique_hours,
        "unique_risk_hours": round(unique_risk_duration_sec / 3600.0, 6),
        "unique_nonrisk_hours": round(unique_nonrisk_duration_sec / 3600.0, 6),
        "duplicate_rows": len(rows) - len(unique_hashes),
        "missing_audio_hash_rows": missing_audio_hash_rows,
        "expected_unique_audio_hours": expected_unique_hours,
        "unique_audio_hours_delta": round(unique_hours - expected_unique_hours, 6),
        "counted_clean_hours": 0.0,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    parser.add_argument("--remote-python", default=DEFAULT_REMOTE_PYTHON)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    rows = [audit_source(source, args.host, args.password, args.remote_python) for source in SOURCES]
    rows.sort(key=lambda row: (-row["unique_nonrisk_hours"], row["repo_id"].lower()))
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "unique_audio_machine_nonrisk_routing_only_not_acceptance",
        "source_rows": len(rows),
        "manifest_rows": sum(row["manifest_rows"] for row in rows),
        "duration_hours": round(sum(row["duration_hours"] for row in rows), 6),
        "line_nonrisk_hours": round(sum(row["line_nonrisk_hours"] for row in rows), 6),
        "unique_audio_hashes": sum(row["unique_audio_hashes"] for row in rows),
        "unique_nonrisk_hashes": sum(row["unique_nonrisk_hashes"] for row in rows),
        "unique_audio_hours": round(sum(row["unique_audio_hours"] for row in rows), 6),
        "unique_nonrisk_hours": round(sum(row["unique_nonrisk_hours"] for row in rows), 6),
        "unique_risk_hours": round(sum(row["unique_risk_hours"] for row in rows), 6),
        "counted_clean_hours": 0.0,
        "max_abs_unique_audio_hours_delta": max(abs(row["unique_audio_hours_delta"]) for row in rows),
        "rows": rows,
        "counting_rule": (
            "Unique non-risk hours are a conservative row-level machine routing signal: a unique audio hash is "
            "counted non-risk only if no duplicate row for that hash appears in the machine risk TSV. These "
            "hours remain 0 counted clean/TTS-base hours until source/license, text, listening/QC policy, "
            "packaging, and final acceptance close."
        ),
        "known_holes": [
            "This audit uses current machine audio-risk flags only; it does not detect all background noise, music beds, speaker overlap, transcript errors, or speaker suitability problems.",
            "Risk propagation is conservative at the exact-audio hash level, but not a substitute for listening or final policy.",
        ],
    }

    fields = [
        "repo_id",
        "manifest_rows",
        "risk_rows",
        "line_nonrisk_rows",
        "duration_hours",
        "risk_hours",
        "line_nonrisk_hours",
        "unique_audio_hashes",
        "unique_risk_hashes",
        "unique_nonrisk_hashes",
        "unique_audio_hours",
        "unique_risk_hours",
        "unique_nonrisk_hours",
        "duplicate_rows",
        "missing_audio_hash_rows",
        "expected_unique_audio_hours",
        "unique_audio_hours_delta",
        "counted_clean_hours",
        "manifest",
        "risk_tsv",
        "internal_dedupe",
    ]
    write_tsv(args.out_tsv, rows, fields)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# HF machine-clean unique-audio audit",
        "",
        f"Generated: `{summary['generated_at']}`",
        "",
        f"Status: **{summary['status']}**. Sources: **{summary['source_rows']}**. Manifest rows: **{summary['manifest_rows']}**. Counted clean hours: **{summary['counted_clean_hours']}h**.",
        f"Line-level machine non-risk: **{summary['line_nonrisk_hours']}h**. Unique-audio machine non-risk after risk propagation across duplicate hashes: **{summary['unique_nonrisk_hours']}h** / **{summary['unique_nonrisk_hashes']}** hashes.",
        "",
        *table(
            ["Repo", "Unique audio h", "Unique non-risk h", "Unique risk h", "Risk rows", "Delta vs dedupe"],
            [
                [
                    row["repo_id"],
                    row["unique_audio_hours"],
                    row["unique_nonrisk_hours"],
                    row["unique_risk_hours"],
                    row["risk_rows"],
                    row["unique_audio_hours_delta"],
                ]
                for row in rows
            ],
        ),
        "",
        "Counting rule: " + summary["counting_rule"],
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_tsv)
    print(args.out_md)


if __name__ == "__main__":
    main()
