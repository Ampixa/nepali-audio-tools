#!/usr/bin/env python3
"""Build a concrete HF unique-audio machine-nonrisk candidate manifest."""

from __future__ import annotations

import argparse
import csv
import json
import shlex
import subprocess
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_HOST = "k2@100.97.238.103"
DEFAULT_PASSWORD = "codingjokers"
DEFAULT_REMOTE_PYTHON = "/Volumes/T9/asr_work/conda/youtube_ingest/bin/python"
DEFAULT_OUT_DIR = CATALOG / "hf_machine_clean_unique_audio_manifest_20260614"
DEFAULT_OUT_JSON = CATALOG / "hf_machine_clean_unique_audio_manifest_20260614.json"
DEFAULT_OUT_MD = CATALOG / "hf_machine_clean_unique_audio_manifest_20260614.md"

SOURCES = [
    {
        "repo_id": "shunyalabs/nepali-speech-dataset",
        "manifest": "/Volumes/T9/asr_work/hf_parquet_audio_materialized_20260614/shunyalabs__nepali-speech-dataset/manifest.jsonl",
        "risk_tsv": CATALOG / "k2_hf_shunyalabs_nepali_speech_dataset_audio_quality_risk_rows_20260614.tsv",
    },
    {
        "repo_id": "Bijay13/nepali-podcast-code-switch-asr-dataset",
        "manifest": "/Volumes/T9/asr_work/hf_parquet_audio_materialized_20260614/Bijay13__nepali-podcast-code-switch-asr-dataset/manifest.jsonl",
        "risk_tsv": CATALOG / "k2_hf_bijay13_nepali_podcast_code_switch_audio_quality_risk_rows_20260614.tsv",
    },
    {
        "repo_id": "pujanpaudel/nepali_speech_to_text",
        "manifest": "/Volumes/T9/asr_work/hf_parquet_audio_materialized_20260614/pujanpaudel__nepali_speech_to_text/manifest.jsonl",
        "risk_tsv": CATALOG / "k2_hf_pujanpaudel_nepali_speech_to_text_audio_quality_risk_rows_20260614.tsv",
    },
    {
        "repo_id": "biplov-thapa/nepali-tts-streamable",
        "manifest": "/Volumes/T9/asr_work/hf_parquet_audio_materialized_20260614/biplov-thapa__nepali-tts-streamable/manifest.jsonl",
        "risk_tsv": CATALOG / "k2_hf_biplov_nepali_tts_streamable_audio_quality_risk_rows_20260614.tsv",
    },
    {
        "repo_id": "amitpant7/nepali-speech-to-text",
        "manifest": "/Volumes/T9/asr_work/hf_parquet_audio_materialized_20260614/amitpant7__nepali-speech-to-text/manifest.jsonl",
        "risk_tsv": CATALOG / "k2_hf_amitpant7_nepali_speech_to_text_audio_quality_risk_rows_20260614.tsv",
    },
    {
        "repo_id": "kshitizzzzzzz/Nepali_ASR_Data",
        "manifest": "/Volumes/T9/asr_work/hf_parquet_audio_materialized_20260614/kshitizzzzzzz__Nepali_ASR_Data/manifest.jsonl",
        "risk_tsv": CATALOG / "k2_hf_kshitiz_nepali_asr_data_audio_quality_risk_rows_20260614.tsv",
    },
]

MANIFEST_FIELDS = [
    "repo_id",
    "id",
    "duration_sec",
    "audio_sha256",
    "text_norm_sha1",
    "audio_path",
    "text",
    "samplerate",
    "channels",
    "subtype",
    "source_audio_path",
    "parquet_file",
    "row_group",
    "row_index_in_group",
    "duplicate_rows_for_hash",
]


def risk_ids(path: Path) -> set[str]:
    out: set[str] = set()
    with path.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            row_id = (row.get("id") or "").strip()
            if row_id:
                out.add(row_id)
    return out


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


def stream_remote_manifest(host: str, password: str, remote_python: str, manifest: str) -> list[dict[str, Any]]:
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
            "repo_id": row.get("repo_id") or "",
            "id": row.get("id") or "",
            "duration_sec": float(row.get("duration_sec") or row.get("duration") or 0.0),
            "audio_sha256": row.get("audio_sha256") or "",
            "text_norm_sha1": row.get("text_norm_sha1") or "",
            "audio_path": row.get("audio_path") or "",
            "text": row.get("text") or "",
            "samplerate": row.get("samplerate") or "",
            "channels": row.get("channels") or "",
            "subtype": row.get("subtype") or "",
            "source_audio_path": row.get("source_audio_path") or "",
            "parquet_file": row.get("parquet_file") or "",
            "row_group": row.get("row_group") if row.get("row_group") is not None else "",
            "row_index_in_group": row.get("row_index_in_group") if row.get("row_index_in_group") is not None else "",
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


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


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


def selected_rows_for_source(source: dict[str, Any], host: str, password: str, remote_python: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    risks = risk_ids(source["risk_tsv"])
    rows = stream_remote_manifest(host, password, remote_python, source["manifest"])
    by_hash: dict[str, dict[str, Any]] = {}
    duplicate_counts: dict[str, int] = defaultdict(int)
    risk_hashes: set[str] = set()
    total_sec = 0.0
    risk_sec = 0.0

    for row in rows:
        row["repo_id"] = row["repo_id"] or source["repo_id"]
        row_id = str(row["id"])
        duration = float(row["duration_sec"] or 0.0)
        audio_hash = str(row.get("audio_sha256") or f"missing_hash:{row_id}")
        total_sec += duration
        duplicate_counts[audio_hash] += 1
        if audio_hash not in by_hash:
            by_hash[audio_hash] = row
        if row_id in risks:
            risk_hashes.add(audio_hash)
            risk_sec += duration

    selected: list[dict[str, Any]] = []
    for audio_hash, row in by_hash.items():
        if audio_hash in risk_hashes:
            continue
        out = {field: row.get(field, "") for field in MANIFEST_FIELDS if field != "duplicate_rows_for_hash"}
        out["duplicate_rows_for_hash"] = duplicate_counts[audio_hash]
        selected.append(out)

    selected.sort(key=lambda row: (row["repo_id"], row["id"]))
    selected_sec = sum(float(row["duration_sec"] or 0.0) for row in selected)
    summary = {
        "repo_id": source["repo_id"],
        "source_manifest": source["manifest"],
        "risk_tsv": str(source["risk_tsv"]),
        "manifest_rows": len(rows),
        "risk_rows": len(risks),
        "unique_audio_hashes": len(by_hash),
        "unique_risk_hashes": len(risk_hashes),
        "selected_rows": len(selected),
        "selected_hours": round(selected_sec / 3600.0, 6),
        "duration_hours": round(total_sec / 3600.0, 6),
        "risk_row_hours": round(risk_sec / 3600.0, 6),
        "counted_clean_hours": 0.0,
    }
    return selected, summary


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    parser.add_argument("--remote-python", default=DEFAULT_REMOTE_PYTHON)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    combined_rows: list[dict[str, Any]] = []
    summaries: list[dict[str, Any]] = []
    for source in SOURCES:
        rows, summary = selected_rows_for_source(source, args.host, args.password, args.remote_python)
        safe_name = source["repo_id"].replace("/", "__").replace("-", "_")
        source_jsonl = args.out_dir / f"{safe_name}.machine_nonrisk_unique.jsonl"
        source_tsv = args.out_dir / f"{safe_name}.machine_nonrisk_unique.tsv"
        write_jsonl(source_jsonl, rows)
        write_tsv(source_tsv, rows, MANIFEST_FIELDS)
        summary["source_jsonl"] = str(source_jsonl)
        summary["source_tsv"] = str(source_tsv)
        combined_rows.extend(rows)
        summaries.append(summary)

    combined_rows.sort(key=lambda row: (row["repo_id"], row["id"]))
    combined_jsonl = args.out_dir / "hf_machine_clean_unique_audio_manifest.jsonl"
    combined_tsv = args.out_dir / "hf_machine_clean_unique_audio_manifest.tsv"
    summary_tsv = args.out_dir / "hf_machine_clean_unique_audio_manifest_summary.tsv"
    write_jsonl(combined_jsonl, combined_rows)
    write_tsv(combined_tsv, combined_rows, MANIFEST_FIELDS)
    write_tsv(
        summary_tsv,
        summaries,
        [
            "repo_id",
            "manifest_rows",
            "risk_rows",
            "unique_audio_hashes",
            "unique_risk_hashes",
            "selected_rows",
            "selected_hours",
            "duration_hours",
            "risk_row_hours",
            "counted_clean_hours",
            "source_manifest",
            "risk_tsv",
            "source_jsonl",
            "source_tsv",
        ],
    )

    total_hours = round(sum(float(row["selected_hours"]) for row in summaries), 6)
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_machine_nonrisk_unique_manifest_not_acceptance",
        "source_rows": len(summaries),
        "selected_rows": len(combined_rows),
        "selected_hours": total_hours,
        "counted_clean_hours": 0.0,
        "combined_jsonl": str(combined_jsonl),
        "combined_tsv": str(combined_tsv),
        "summary_tsv": str(summary_tsv),
        "rows": summaries,
        "counting_rule": (
            "This manifest contains one representative row per exact audio hash whose duplicate group has no "
            "machine audio-risk row. It is a concrete routing candidate list, not accepted clean/TTS-base data."
        ),
        "blocking_gates": [
            "source_license_policy",
            "source_provenance",
            "text_match_or_caption_policy",
            "speaker_suitability",
            "listening_or_stronger_audio_policy",
            "packaging",
            "final_acceptance",
        ],
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md = [
        "# HF machine-clean unique-audio manifest",
        "",
        f"Generated: `{summary['generated_at']}`",
        "",
        f"Status: **{summary['status']}**. Selected rows: **{summary['selected_rows']}**. Selected hours: **{summary['selected_hours']}h**. Counted clean hours: **{summary['counted_clean_hours']}h**.",
        "",
        *table(
            ["Repo", "Rows", "Hours", "Unique hashes", "Risk hashes"],
            [
                [
                    row["repo_id"],
                    row["selected_rows"],
                    row["selected_hours"],
                    row["unique_audio_hashes"],
                    row["unique_risk_hashes"],
                ]
                for row in summaries
            ],
        ),
        "",
        f"Combined JSONL: `{combined_jsonl}`",
        f"Combined TSV: `{combined_tsv}`",
        "",
        "Counting rule: " + summary["counting_rule"],
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(combined_jsonl)
    print(combined_tsv)


if __name__ == "__main__":
    main()
