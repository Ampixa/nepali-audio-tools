#!/usr/bin/env python3
"""Audit full embedded-audio quality and internal exact-PCM dedupe for the lilgoose777 HF slice."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import os
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow.parquet as pq
import soundfile as sf
from huggingface_hub import HfApi, HfFileSystem


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_TOKEN_FILE = Path.home() / ".fmw"
DEFAULT_SOURCE_AUDIT = CATALOG / "hf_lilgoose777_full_audio_audit_20260614.json"
DEFAULT_REPO = "lilgoose777/nepali_speech_english_translation_shuffle_dataset"
DEFAULT_OUT_JSON = CATALOG / "hf_lilgoose777_full_audio_quality_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "hf_lilgoose777_full_audio_quality_20260614.tsv"
DEFAULT_OUT_RISK_TSV = CATALOG / "hf_lilgoose777_full_audio_quality_risk_rows_20260614.tsv"

TEXT_FIELDS = [
    "text",
    "sentence",
    "transcription",
    "reference_text",
    "normalized",
    "verbatim",
    "utt",
    "caption",
]


def read_token(path: Path) -> str:
    explicit = os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN")
    if explicit:
        return explicit.strip()
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("HF_TOKEN="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit(f"Could not find HF_TOKEN= in {path}")


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def parquet_files(api: HfApi, repo_id: str, token: str) -> list[str]:
    info = api.dataset_info(repo_id, token=token, files_metadata=True)
    return sorted(sibling.rfilename for sibling in info.siblings or [] if sibling.rfilename.endswith(".parquet"))


def audio_payload(row: dict[str, Any]) -> tuple[bytes, str]:
    for key in ("audio", "utterance"):
        value = row.get(key)
        if isinstance(value, dict):
            return value.get("bytes") or b"", value.get("path") or ""
    return row.get("bytes") or b"", row.get("path") or ""


def text_value(row: dict[str, Any]) -> str:
    for field in TEXT_FIELDS:
        value = row.get(field)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def dbfs(value: float) -> float:
    if value <= 1e-12:
        return -120.0
    return round(20.0 * math.log10(value), 6)


def decode_metrics(audio_bytes: bytes) -> dict[str, Any]:
    if not audio_bytes:
        return {"status": "missing_audio_bytes"}
    try:
        with sf.SoundFile(io.BytesIO(audio_bytes)) as handle:
            samplerate = int(handle.samplerate)
            channels = int(handle.channels)
            frames = int(len(handle))
            subtype = str(handle.subtype)
            fmt = str(handle.format)
            data = handle.read(dtype="float32", always_2d=True)
    except Exception as exc:  # noqa: BLE001
        return {"status": "decode_error", "decode_error": f"{type(exc).__name__}: {str(exc)[:200]}"}

    if data.size == 0 or frames <= 0:
        return {
            "status": "ok",
            "samplerate": samplerate,
            "channels": channels,
            "frames": frames,
            "duration_sec": 0.0,
            "format": fmt,
            "subtype": subtype,
            "pcm_sha256": "",
            "rms_dbfs": -120.0,
            "peak_dbfs": -120.0,
            "silence_ratio": 1.0,
            "clipping_ratio": 0.0,
        }

    clipped = np.clip(data, -1.0, 1.0)
    pcm16 = np.round(clipped * 32767.0).astype("<i2", copy=False)
    abs_data = np.abs(data)
    peak = float(abs_data.max(initial=0.0))
    rms = float(np.sqrt(np.mean(np.square(data, dtype=np.float64))))
    silence_ratio = float(np.mean(abs_data <= (3.0 / 32768.0)))
    clipping_ratio = float(np.mean(abs_data >= 0.999))
    return {
        "status": "ok",
        "samplerate": samplerate,
        "channels": channels,
        "frames": frames,
        "duration_sec": round(frames / float(samplerate), 6) if samplerate else 0.0,
        "format": fmt,
        "subtype": subtype,
        "pcm_sha256": hashlib.sha256(pcm16.tobytes()).hexdigest(),
        "rms_dbfs": dbfs(rms),
        "peak_dbfs": dbfs(peak),
        "silence_ratio": round(silence_ratio, 6),
        "clipping_ratio": round(clipping_ratio, 9),
    }


def risk_flags(row: dict[str, Any]) -> list[str]:
    flags: list[str] = []
    if row["duration_sec"] < 0.5:
        flags.append("too_short")
    if row["duration_sec"] > 30.0:
        flags.append("too_long")
    if row["rms_dbfs"] < -45.0:
        flags.append("very_quiet")
    if row["rms_dbfs"] > -8.0:
        flags.append("very_loud")
    if row["peak_dbfs"] > -0.1 or row["clipping_ratio"] > 0.001:
        flags.append("clipping_risk")
    if row["silence_ratio"] > 0.60:
        flags.append("high_near_silence")
    return flags


def write_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = [
        "row_id",
        "repo_id",
        "parquet_file",
        "row_group",
        "row_index_in_group",
        "path",
        "duration_sec",
        "samplerate",
        "channels",
        "format",
        "subtype",
        "byte_len",
        "audio_sha1",
        "pcm_sha256",
        "rms_dbfs",
        "peak_dbfs",
        "silence_ratio",
        "clipping_ratio",
        "risk_flags",
        "text_chars",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fields})


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--token-file", type=Path, default=DEFAULT_TOKEN_FILE)
    parser.add_argument("--source-audit", type=Path, default=DEFAULT_SOURCE_AUDIT)
    parser.add_argument("--repo", default=DEFAULT_REPO)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    parser.add_argument("--out-risk-tsv", type=Path, default=DEFAULT_OUT_RISK_TSV)
    args = parser.parse_args()

    token = read_token(args.token_file)
    source_audit = read_json(args.source_audit)
    api = HfApi(token=token)
    fs = HfFileSystem(token=token)

    rows: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    for parquet_file in parquet_files(api, args.repo, token):
        with fs.open(f"datasets/{args.repo}/{parquet_file}", "rb") as f:
            parquet = pq.ParquetFile(f)
            schema_names = set(parquet.schema_arrow.names)
            columns = [name for name in ["audio", "utterance", "bytes", "path", *TEXT_FIELDS] if name in schema_names]
            for row_group in range(parquet.metadata.num_row_groups):
                table = parquet.read_row_group(row_group, columns=columns)
                for index, item in enumerate(table.to_pylist()):
                    audio_bytes, audio_path = audio_payload(item)
                    row_id = f"{parquet_file}:rg{row_group}:row{index}"
                    metrics = decode_metrics(audio_bytes)
                    if metrics.get("status") != "ok":
                        errors.append({"row_id": row_id, "path": audio_path, "error": metrics.get("decode_error", metrics["status"])})
                        continue
                    row = {
                        "row_id": row_id,
                        "repo_id": args.repo,
                        "parquet_file": parquet_file,
                        "row_group": row_group,
                        "row_index_in_group": index,
                        "path": audio_path,
                        "byte_len": len(audio_bytes),
                        "audio_sha1": hashlib.sha1(audio_bytes).hexdigest() if audio_bytes else "",
                        "text_chars": len(text_value(item)),
                        **metrics,
                    }
                    row["risk_flags"] = ",".join(risk_flags(row))
                    rows.append(row)

    by_pcm: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        if row.get("pcm_sha256"):
            by_pcm[row["pcm_sha256"]].append(row)
    duplicate_groups = [group for group in by_pcm.values() if len(group) > 1]
    risk_rows = [row for row in rows if row["risk_flags"]]
    duration_hours = round(sum(row["duration_sec"] for row in rows) / 3600.0, 6)
    risk_hours = round(sum(row["duration_sec"] for row in risk_rows) / 3600.0, 6)
    flag_counts = Counter(flag for row in risk_rows for flag in row["risk_flags"].split(",") if flag)
    format_counts = Counter(f"{row['channels']}ch_{row['samplerate']}hz_{row['format']}_{row['subtype']}" for row in rows)

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_audit": str(args.source_audit),
        "repo_id": args.repo,
        "source_full_row_coverage": source_audit.get("full_row_coverage"),
        "source_rows": source_audit.get("sample_rows"),
        "audited_rows": len(rows),
        "duration_hours": duration_hours,
        "decode_error_rows": len(errors),
        "missing_audio_rows": sum(1 for row in errors if row.get("error") == "missing_audio_bytes"),
        "unique_encoded_audio_sha1": len({row["audio_sha1"] for row in rows if row["audio_sha1"]}),
        "unique_pcm_sha256": len(by_pcm),
        "internal_exact_pcm_duplicate_groups": len(duplicate_groups),
        "internal_exact_pcm_duplicate_rows": sum(len(group) for group in duplicate_groups),
        "internal_exact_pcm_duplicate_surplus_rows": sum(len(group) - 1 for group in duplicate_groups),
        "risk_rows": len(risk_rows),
        "risk_hours": risk_hours,
        "risk_row_pct": round((len(risk_rows) / len(rows)) * 100.0, 6) if rows else 0.0,
        "risk_flag_counts": dict(sorted(flag_counts.items())),
        "format_counts": dict(sorted(format_counts.items())),
        "min_rms_dbfs": min((row["rms_dbfs"] for row in rows), default=None),
        "max_rms_dbfs": max((row["rms_dbfs"] for row in rows), default=None),
        "min_peak_dbfs": min((row["peak_dbfs"] for row in rows), default=None),
        "max_peak_dbfs": max((row["peak_dbfs"] for row in rows), default=None),
        "max_silence_ratio": max((row["silence_ratio"] for row in rows), default=0.0),
        "max_clipping_ratio": max((row["clipping_ratio"] for row in rows), default=0.0),
        "duplicate_examples": [
            [
                {
                    "row_id": row["row_id"],
                    "path": row["path"],
                    "duration_sec": row["duration_sec"],
                    "pcm_sha256": row["pcm_sha256"],
                }
                for row in group[:5]
            ]
            for group in duplicate_groups[:20]
        ],
        "risk_examples": [
            {
                "row_id": row["row_id"],
                "path": row["path"],
                "duration_sec": row["duration_sec"],
                "rms_dbfs": row["rms_dbfs"],
                "peak_dbfs": row["peak_dbfs"],
                "silence_ratio": row["silence_ratio"],
                "clipping_ratio": row["clipping_ratio"],
                "risk_flags": row["risk_flags"],
            }
            for row in risk_rows[:50]
        ],
        "errors": errors[:50],
        "out_tsv": str(args.out_tsv),
        "out_risk_tsv": str(args.out_risk_tsv),
        "status": "risk_rows_found" if risk_rows else "ok_no_machine_audio_risk",
        "counted_clean_hours": 0.0,
        "counting_rule": "This closes full internal exact-PCM and machine audio-QC checks only. It counts 0 clean hours until source provenance, cross-corpus PCM dedupe, listening, and packaging pass.",
        "known_holes": [
            "Cross-corpus exact PCM dedupe against private HF/k2/public ledgers still needs a reference-hash export.",
            "Machine audio QC does not replace human listening labels for clean/TTS-base acceptance.",
            "Source/audio provenance and final packaging remain open.",
        ],
    }

    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, rows)
    write_tsv(args.out_risk_tsv, risk_rows)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
