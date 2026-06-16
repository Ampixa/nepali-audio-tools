#!/usr/bin/env python3
"""Bounded duration sample for Firoj112/nepali-asr-whisper on k2."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import random
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from statistics import mean
from typing import Any

import pyarrow.parquet as pq
import soundfile as sf
from huggingface_hub import HfApi, HfFileSystem


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_TOKEN_FILE = Path.home() / ".fmw"
DEFAULT_REPO_ID = "Firoj112/nepali-asr-whisper"
DEFAULT_OUT_JSON = CATALOG / "hf_firoj_nepali_asr_whisper_duration_sample_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "hf_firoj_nepali_asr_whisper_duration_sample_rows_20260614.tsv"


def read_token(path: Path) -> str:
    explicit = os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN")
    if explicit:
        return explicit.strip()
    for candidate in [path, Path.home() / ".hf_token_env"]:
        if not candidate.exists():
            continue
        for line in candidate.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("HF_TOKEN="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
            if line and not line.startswith("#") and len(line) > 20:
                return line
    raise SystemExit(f"Could not find HF token in {path} or ~/.hf_token_env")


def normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", value or "")).strip()


def text_hash(value: str) -> str:
    normalized = normalize_text(value)
    if not normalized:
        return ""
    return hashlib.sha1(normalized.encode("utf-8")).hexdigest()


def clean_cell(value: Any) -> str:
    if value is None:
        return ""
    return str(value)


def write_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = [
        "repo_id",
        "parquet_file",
        "row_group",
        "row_index_in_group",
        "utt_id",
        "speaker_id",
        "duration_sec",
        "samplerate",
        "channels",
        "format",
        "byte_len",
        "audio_sha1",
        "sentence_norm_sha1",
        "sentence_chars",
        "decode_status",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows([{field: clean_cell(row.get(field)) for field in fields} for row in rows])


def parquet_files(api: HfApi, repo_id: str, token: str) -> list[dict[str, Any]]:
    info = api.dataset_info(repo_id, token=token, files_metadata=True)
    files: list[dict[str, Any]] = []
    for sibling in info.siblings or []:
        filename = sibling.rfilename
        if filename.endswith(".parquet"):
            files.append({"filename": filename, "size": int(getattr(sibling, "size", 0) or 0)})
    return sorted(files, key=lambda row: row["filename"])


def split_name(filename: str) -> str:
    return Path(filename).name.split("-", 1)[0]


def decode_audio(audio_bytes: bytes) -> dict[str, Any]:
    if not audio_bytes:
        return {
            "duration_sec": 0.0,
            "samplerate": 0,
            "channels": 0,
            "format": "",
            "decode_status": "missing_audio_bytes",
        }
    try:
        info = sf.info(io.BytesIO(audio_bytes))
        return {
            "duration_sec": round(float(info.frames) / float(info.samplerate), 6),
            "samplerate": int(info.samplerate),
            "channels": int(info.channels),
            "format": str(info.format),
            "decode_status": "ok",
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "duration_sec": 0.0,
            "samplerate": 0,
            "channels": 0,
            "format": "",
            "decode_status": f"decode_error:{type(exc).__name__}",
        }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--token-file", type=Path, default=DEFAULT_TOKEN_FILE)
    parser.add_argument("--repo-id", default=DEFAULT_REPO_ID)
    parser.add_argument("--sample-row-groups", type=int, default=12)
    parser.add_argument("--max-rows", type=int, default=720)
    parser.add_argument("--metadata-rows", type=int, default=0)
    parser.add_argument("--sample-splits", default="test,validation")
    parser.add_argument("--seed", type=int, default=20260614)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    token = read_token(args.token_file)
    rng = random.Random(args.seed)
    api = HfApi(token=token)
    fs = HfFileSystem(token=token)
    info = api.dataset_info(args.repo_id, token=token, files_metadata=True)
    files = parquet_files(api, args.repo_id, token)

    sample_splits = {item.strip() for item in args.sample_splits.split(",") if item.strip()}
    sample_files = [row for row in files if split_name(row["filename"]) in sample_splits] or files
    row_groups: list[dict[str, Any]] = []
    metadata_rows = int(args.metadata_rows or 0)
    for file_row in sample_files:
        with fs.open(f"datasets/{args.repo_id}/{file_row['filename']}", "rb") as f:
            parquet = pq.ParquetFile(f)
            if not args.metadata_rows:
                metadata_rows += parquet.metadata.num_rows
            for row_group_index in range(parquet.metadata.num_row_groups):
                row_groups.append(
                    {
                        "filename": file_row["filename"],
                        "row_group": row_group_index,
                        "rows": parquet.metadata.row_group(row_group_index).num_rows,
                    }
                )

    selected_groups = row_groups[:]
    rng.shuffle(selected_groups)
    selected_groups = selected_groups[: args.sample_row_groups]

    rows: list[dict[str, Any]] = []
    sample_errors: list[dict[str, Any]] = []
    for group in selected_groups:
        try:
            with fs.open(f"datasets/{args.repo_id}/{group['filename']}", "rb") as f:
                parquet = pq.ParquetFile(f)
                table = parquet.read_row_group(
                    group["row_group"],
                    columns=["utt_id", "speaker_id", "sentence", "audio"],
                )
        except Exception as exc:  # noqa: BLE001
            sample_errors.append(
                {
                    "filename": group["filename"],
                    "row_group": group["row_group"],
                    "error": f"{type(exc).__name__}: {str(exc)[:500]}",
                }
            )
            continue
        group_rows = table.to_pylist()
        rng.shuffle(group_rows)
        for row_index, item in enumerate(group_rows):
            audio = item.get("audio") or {}
            audio_bytes = audio.get("bytes") or b""
            sentence = item.get("sentence") or ""
            decoded = decode_audio(audio_bytes)
            rows.append(
                {
                    "repo_id": args.repo_id,
                    "parquet_file": group["filename"],
                    "row_group": group["row_group"],
                    "row_index_in_group": row_index,
                    "utt_id": item.get("utt_id", ""),
                    "speaker_id": item.get("speaker_id", ""),
                    "byte_len": len(audio_bytes),
                    "audio_sha1": hashlib.sha1(audio_bytes).hexdigest() if audio_bytes else "",
                    "sentence_norm_sha1": text_hash(sentence),
                    "sentence_chars": len(sentence),
                    **decoded,
                }
            )
            if len(rows) >= args.max_rows:
                break
        if len(rows) >= args.max_rows:
            break

    ok_rows = [row for row in rows if row["decode_status"] == "ok" and row["duration_sec"] > 0]
    sample_seconds = sum(float(row["duration_sec"]) for row in ok_rows)
    mean_duration_sec = mean(float(row["duration_sec"]) for row in ok_rows) if ok_rows else 0.0
    estimated_hours = round(metadata_rows * mean_duration_sec / 3600.0, 6)
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "repo_id": args.repo_id,
        "token_source": str(args.token_file),
        "token_present": bool(token),
        "private": bool(getattr(info, "private", False)),
        "gated": getattr(info, "gated", ""),
        "downloads": getattr(info, "downloads", ""),
        "likes": getattr(info, "likes", ""),
        "tags": list(info.tags or []),
        "last_modified": str(getattr(info, "last_modified", "")),
        "parquet_files": len(files),
        "parquet_bytes": sum(row["size"] for row in files),
        "sample_splits": sorted(sample_splits),
        "sample_files_considered": len(sample_files),
        "metadata_rows": metadata_rows,
        "metadata_row_groups": "sample_files_only" if args.metadata_rows else len(row_groups),
        "seed": args.seed,
        "sample_row_groups_requested": args.sample_row_groups,
        "sample_row_groups": len({(row["parquet_file"], row["row_group"]) for row in rows}),
        "sample_error_groups": len(sample_errors),
        "sample_rows": len(rows),
        "decoded_ok_rows": len(ok_rows),
        "decode_error_rows": sum(1 for row in rows if str(row["decode_status"]).startswith("decode_error")),
        "missing_audio_rows": sum(1 for row in rows if row["decode_status"] == "missing_audio_bytes"),
        "sample_duration_hours": round(sample_seconds / 3600.0, 6),
        "sample_mean_duration_sec": round(mean_duration_sec, 6),
        "sample_min_duration_sec": round(min(float(row["duration_sec"]) for row in ok_rows), 6) if ok_rows else 0.0,
        "sample_max_duration_sec": round(max(float(row["duration_sec"]) for row in ok_rows), 6) if ok_rows else 0.0,
        "estimated_duration_hours": estimated_hours,
        "samplerates": sorted({row["samplerate"] for row in rows}),
        "channels": sorted({row["channels"] for row in rows}),
        "formats": sorted({row["format"] for row in rows if row["format"]}),
        "unique_audio_sha1": len({row["audio_sha1"] for row in rows if row["audio_sha1"]}),
        "unique_sentence_hashes": len({row["sentence_norm_sha1"] for row in rows if row["sentence_norm_sha1"]}),
        "sample_errors": sample_errors,
        "out_tsv": str(args.out_tsv),
        "counted_clean_hours": 0.0,
        "status": "duration_sample_estimated_not_counted",
        "counting_rule": "Firoj sampled duration estimate remains 0 counted hours until full duration/materialization, source/license review, exact dedupe, random listening, and final packaging pass.",
        "known_holes": [
            "This is a bounded random row-group sample, not a full duration audit.",
            "Estimated hours assume sampled mean duration represents all metadata rows.",
            "No local text/PCM overlap, listening, or final packaging gates are closed.",
        ],
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, rows)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
