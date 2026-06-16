#!/usr/bin/env python3
"""Audit exact PCM overlap for a k2 HF materialized manifest."""

from __future__ import annotations

import argparse
import csv
import json
import os
import shlex
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_TTS_AUDIO_UNIQUE_BUILD = CATALOG / "k2_tts_audio_unique_manifest_build_20260613.json"
DEFAULT_INDICVOICES_INTERNAL_TEXT_UNIQUE = CATALOG / "k2_ai4bharat_indicvoices_r_internal_text_unique_manifest_20260614.json"
DEFAULT_K2_ACCEPTED_DEDUP = CATALOG / "k2_audited_clean_audio_dedup_20260612.tsv"
DEFAULT_HOST = "k2@100.97.238.103"
DEFAULT_PASSWORD = "codingjokers"
DEFAULT_REMOTE_PYTHON = "/Volumes/T9/asr_work/conda/youtube_ingest/bin/python"
DEFAULT_OUT_JSON = CATALOG / "k2_hf_manifest_cross_corpus_pcm_dedupe_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "k2_hf_manifest_cross_corpus_pcm_dedupe_20260614.tsv"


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


def run_remote_python(host: str, password: str, remote_python_bin: str, python_code: str) -> str:
    remote_out = f"/tmp/learnin_k2_hf_manifest_cross_pcm_{os.getpid()}.json"
    proc = subprocess.run(
        ssh_command(host, password, f"{shlex.quote(remote_python_bin)} - > {shlex.quote(remote_out)}"),
        input=python_code,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"k2 HF manifest cross-corpus PCM dedupe failed with code {proc.returncode}: {proc.stderr.strip()}")
    fetch = subprocess.run(
        ssh_command(host, password, f"cat {shlex.quote(remote_out)} && rm -f {shlex.quote(remote_out)}"),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if fetch.returncode != 0:
        raise RuntimeError(f"k2 HF manifest cross-corpus PCM dedupe result fetch failed with code {fetch.returncode}: {fetch.stderr.strip()}")
    return fetch.stdout


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def write_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = [
        "reference_group",
        "reference_manifest",
        "reference_line",
        "reference_id",
        "reference_audio_path",
        "reference_duration",
        "source_row_id",
        "source_audio_path",
        "source_duration_sec",
        "pcm_sha256",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows([{field: row.get(field, "") for field in fields} for row in rows])


def reference_manifests(
    tts_audio_unique_build: dict[str, Any],
    indicvoices_internal_text_unique: dict[str, Any],
    k2_accepted_dedup_rows: list[dict[str, str]],
) -> list[dict[str, str]]:
    refs: list[dict[str, str]] = []
    refs.extend(
        {
            "group": f"k2_accepted:{row['lane']}",
            "manifest_path": row["path"],
        }
        for row in k2_accepted_dedup_rows
        if row.get("status", "").startswith("audit_pass") and row.get("path") and row.get("path") != "all_lanes"
    )
    refs.extend(
        {
            "group": f"tts_audio_unique_build:{row['lane']}",
            "manifest_path": row["output_manifest"],
        }
        for row in tts_audio_unique_build.get("rows", [])
        if row.get("output_manifest")
    )
    if indicvoices_internal_text_unique.get("output_manifest"):
        refs.append(
            {
                "group": "indicvoices_internal_text_unique:ai4bharat_indicvoices_r_strict",
                "manifest_path": indicvoices_internal_text_unique["output_manifest"],
            }
        )

    seen: set[tuple[str, str]] = set()
    unique_refs: list[dict[str, str]] = []
    for ref in refs:
        key = (ref["group"], ref["manifest_path"])
        if key in seen:
            continue
        seen.add(key)
        unique_refs.append(ref)
    return unique_refs


def remote_python(source_manifest: str, source_label: str, refs: list[dict[str, str]]) -> str:
    refs_json = json.dumps(refs, ensure_ascii=True)
    code = f"""
import hashlib
import json
import time
import wave
from pathlib import Path

source_manifest = Path({source_manifest!r})
source_label = {source_label!r}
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
        frames = wav.getnframes()
        remaining = frames
        while remaining:
            take = min(65536, remaining)
            data = wav.readframes(take)
            if not data:
                break
            sha.update(data)
            remaining -= take
    return sha.hexdigest()

def resolve_audio_path(audio_path, manifest_path):
    ap = Path(str(audio_path))
    if ap.is_absolute():
        return ap
    candidates = [
        Path.cwd() / ap,
        manifest_path.parent / ap,
        manifest_path.parent.parent / ap,
        manifest_path.parent.parent.parent / ap,
        manifest_path.parent.parent.parent.parent / ap,
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[-2]

started = time.time()
source_hashes = {{}}
source_summary = {{
    "manifest_path": str(source_manifest),
    "manifest_exists": source_manifest.exists(),
    "rows": 0,
    "audio_path_rows": 0,
    "existing_audio_files": 0,
    "hash_rows": 0,
    "unique_pcm_sha256": 0,
    "duration_hours": 0.0,
    "missing_audio_files": 0,
    "decode_error_rows": 0,
    "errors": [],
}}
source_duration_sec = 0.0
if source_manifest.exists():
    with source_manifest.open("r", encoding="utf-8") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            source_summary["rows"] += 1
            dur = row_duration(row)
            source_duration_sec += dur
            audio_path = row.get("audio_path") or row.get("audio_filepath") or row.get("path")
            if not audio_path:
                if len(source_summary["errors"]) < 10:
                    source_summary["errors"].append({{"line": line_no, "error": "missing_audio_path"}})
                continue
            source_summary["audio_path_rows"] += 1
            ap = resolve_audio_path(audio_path, source_manifest)
            if not ap.exists():
                source_summary["missing_audio_files"] += 1
                if len(source_summary["errors"]) < 10:
                    source_summary["errors"].append({{"line": line_no, "audio_path": str(ap), "error": "missing_audio"}})
                continue
            source_summary["existing_audio_files"] += 1
            sha = row.get("audio_sha256") or row.get("pcm_sha256")
            try:
                if not sha:
                    sha = pcm_sha256(ap)
            except Exception as exc:
                source_summary["decode_error_rows"] += 1
                if len(source_summary["errors"]) < 10:
                    source_summary["errors"].append({{"line": line_no, "audio_path": str(ap), "error": str(exc)[:300]}})
                continue
            source_summary["hash_rows"] += 1
            source_hashes.setdefault(sha, {{
                "row_id": row.get("id", ""),
                "audio_path": str(ap),
                "duration_sec": dur,
            }})
source_summary["unique_pcm_sha256"] = len(source_hashes)
source_summary["duration_hours"] = round(source_duration_sec / 3600.0, 6)
source_summary["status"] = "ok" if (
    source_summary["manifest_exists"]
    and source_summary["rows"] == source_summary["audio_path_rows"] == source_summary["existing_audio_files"] == source_summary["hash_rows"]
    and source_summary["missing_audio_files"] == 0
    and source_summary["decode_error_rows"] == 0
    and not source_summary["errors"]
) else "gaps_found"

source_sha_set = set(source_hashes)
reference_summaries = []
overlaps = []

for ref in reference_manifests:
    group = ref["group"]
    manifest_path = Path(ref["manifest_path"])
    summary = {{
        "group": group,
        "manifest_path": str(manifest_path),
        "manifest_exists": manifest_path.exists(),
        "rows": 0,
        "audio_path_rows": 0,
        "existing_audio_files": 0,
        "fingerprinted_rows": 0,
        "missing_audio_files": 0,
        "decode_error_rows": 0,
        "duration_hours": 0.0,
        "overlap_rows": 0,
        "overlap_source_rows": 0,
        "overlap_source_duration_hours": 0.0,
        "errors": [],
    }}
    duration_seconds = 0.0
    if not manifest_path.exists():
        summary["errors"].append({{"error": "missing_manifest"}})
        reference_summaries.append(summary)
        continue
    with manifest_path.open("r", encoding="utf-8") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            summary["rows"] += 1
            duration_seconds += row_duration(row)
            audio_path = row.get("audio_path") or row.get("audio_filepath") or row.get("path")
            if not audio_path:
                if len(summary["errors"]) < 10:
                    summary["errors"].append({{"line": line_no, "error": "missing_audio_path"}})
                continue
            summary["audio_path_rows"] += 1
            ap = resolve_audio_path(audio_path, manifest_path)
            if not ap.exists():
                summary["missing_audio_files"] += 1
                if len(summary["errors"]) < 10:
                    summary["errors"].append({{"line": line_no, "audio_path": str(ap), "error": "missing_audio"}})
                continue
            summary["existing_audio_files"] += 1
            try:
                sha = pcm_sha256(ap)
            except Exception as exc:
                summary["decode_error_rows"] += 1
                if len(summary["errors"]) < 10:
                    summary["errors"].append({{"line": line_no, "audio_path": str(ap), "error": str(exc)[:300]}})
                continue
            summary["fingerprinted_rows"] += 1
            source_meta = source_hashes.get(sha)
            if not source_meta:
                continue
            summary["overlap_rows"] += 1
            summary["overlap_source_rows"] += 1
            summary["overlap_source_duration_hours"] += float(source_meta.get("duration_sec") or 0.0) / 3600.0
            if len(overlaps) < 500:
                overlaps.append({{
                    "reference_group": group,
                    "reference_manifest": str(manifest_path),
                    "reference_line": line_no,
                    "reference_id": row.get("id", ""),
                    "reference_audio_path": str(ap),
                    "reference_duration": row_duration(row),
                    "source_row_id": source_meta.get("row_id", ""),
                    "source_audio_path": source_meta.get("audio_path", ""),
                    "source_duration_sec": source_meta.get("duration_sec", ""),
                    "pcm_sha256": sha,
                }})
    summary["duration_hours"] = round(duration_seconds / 3600.0, 6)
    summary["overlap_source_duration_hours"] = round(summary["overlap_source_duration_hours"], 6)
    summary["status"] = "ok" if (
        summary["rows"] == summary["audio_path_rows"] == summary["existing_audio_files"] == summary["fingerprinted_rows"]
        and summary["missing_audio_files"] == 0
        and summary["decode_error_rows"] == 0
        and not summary["errors"]
    ) else "gaps_found"
    reference_summaries.append(summary)

error_reference_manifests = [item for item in reference_summaries if item.get("status") != "ok"]
unique_overlap_source_rows = len({{item["source_row_id"] for item in overlaps}})
unique_overlap_hashes = len({{item["pcm_sha256"] for item in overlaps}})
unique_overlap_duration = sum(
    float(source_hashes[item["pcm_sha256"]].get("duration_sec") or 0.0)
    for item in {{item["pcm_sha256"]: item for item in overlaps}}.values()
) / 3600.0
summary = {{
    "status": "ok_no_cross_corpus_pcm_overlap" if source_summary["status"] == "ok" and not overlaps and not error_reference_manifests else "overlap_or_reference_gaps_found",
    "source_label": source_label,
    "source_summary": source_summary,
    "reference_manifest_count": len(reference_summaries),
    "reference_rows": sum(item["rows"] for item in reference_summaries),
    "reference_fingerprinted_rows": sum(item["fingerprinted_rows"] for item in reference_summaries),
    "reference_duration_hours": round(sum(item["duration_hours"] for item in reference_summaries), 6),
    "reference_error_manifest_count": len(error_reference_manifests),
    "reference_missing_audio_files": sum(item["missing_audio_files"] for item in reference_summaries),
    "reference_decode_error_rows": sum(item["decode_error_rows"] for item in reference_summaries),
    "overlap_rows": len(overlaps),
    "overlap_source_rows": unique_overlap_source_rows,
    "overlap_unique_hashes": unique_overlap_hashes,
    "overlap_source_duration_hours": round(unique_overlap_duration, 6),
    "reference_summaries": reference_summaries,
    "overlaps": overlaps,
    "elapsed_sec": round(time.time() - started, 3),
}}
print(json.dumps(summary, ensure_ascii=False, indent=2))
"""
    return code


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-manifest", required=True)
    parser.add_argument("--source-label", required=True)
    parser.add_argument("--tts-audio-unique-build", type=Path, default=DEFAULT_TTS_AUDIO_UNIQUE_BUILD)
    parser.add_argument("--indicvoices-internal-text-unique", type=Path, default=DEFAULT_INDICVOICES_INTERNAL_TEXT_UNIQUE)
    parser.add_argument("--k2-accepted-dedup", type=Path, default=DEFAULT_K2_ACCEPTED_DEDUP)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    parser.add_argument("--remote-python", default=DEFAULT_REMOTE_PYTHON)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    refs = reference_manifests(
        read_json(args.tts_audio_unique_build),
        read_json(args.indicvoices_internal_text_unique),
        read_tsv(args.k2_accepted_dedup),
    )
    remote_summary = json.loads(
        run_remote_python(
            args.host,
            args.password,
            args.remote_python,
            remote_python(args.source_manifest, args.source_label, refs),
        )
    )
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_label": args.source_label,
        "host": args.host,
        "source_manifest": args.source_manifest,
        "reference_sources": {
            "tts_audio_unique_build": str(args.tts_audio_unique_build),
            "indicvoices_internal_text_unique": str(args.indicvoices_internal_text_unique),
            "k2_accepted_dedup": str(args.k2_accepted_dedup),
        },
        **remote_summary,
        "counted_clean_hours": 0.0,
        "counting_rule": (
            "This closes only exact PCM overlap between a k2 HF materialized source manifest and scanned "
            "accepted/staged k2 reference manifests. It does not count clean hours until license/provenance, "
            "listening, risk policy, and final packaging pass."
        ),
        "known_holes": [
            "Exact PCM only; near-duplicate audio, transformed duplicates, same-speaker/session reuse, and transcript-level overlap are not detected.",
            "Reference coverage is limited to k2 accepted dedup rows, staged TTS audio-unique source manifests, and the strict IndicVoices internal-text-unique source manifest available on k2.",
            "The private-HF accepted ASR ledger is not waveform-deduped here unless represented by the scanned k2 accepted manifests.",
        ],
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, summary.get("overlaps", []))
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
