#!/usr/bin/env python3
"""Sample-audit larger HF parquet audio candidates without full download."""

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
from collections import Counter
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
DEFAULT_OUT_JSON = CATALOG / "hf_large_parquet_audio_sample_audit_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "hf_large_parquet_audio_sample_rows_20260614.tsv"
DEFAULT_REPOS = [
    "amitpant7/nepali-speech-to-text",
    "lilgoose777/nepali_speech_english_translation_shuffle_dataset",
    "pujanpaudel/nepali_speech_to_text",
    "rishi70612/cleaned-nepali-asr-dataset",
]
TEXT_FIELDS = [
    "text",
    "sentence",
    "transcript",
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


def normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", value or "")).strip()


def text_hash(value: str) -> str:
    normalized = normalize_text(value)
    if not normalized:
        return ""
    return hashlib.sha1(normalized.encode("utf-8")).hexdigest()


def collect_reference_text_hashes(root: Path) -> set[str]:
    hashes: set[str] = set()

    def add_from_mapping(mapping: dict[str, Any]) -> None:
        for field in TEXT_FIELDS:
            value = mapping.get(field)
            if isinstance(value, str):
                digest = text_hash(value)
                if digest:
                    hashes.add(digest)

    for path in root.rglob("*"):
        if path.suffix not in {".json", ".jsonl", ".tsv", ".csv"}:
            continue
        if path.name.startswith("hf_large_parquet_audio_sample"):
            continue
        try:
            if path.stat().st_size > 250_000_000:
                continue
            if path.suffix == ".jsonl":
                with path.open("r", encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            item = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if isinstance(item, dict):
                            add_from_mapping(item)
            elif path.suffix == ".json":
                try:
                    item = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
                except json.JSONDecodeError:
                    continue
                stack = [item]
                while stack:
                    current = stack.pop()
                    if isinstance(current, dict):
                        add_from_mapping(current)
                        stack.extend(current.values())
                    elif isinstance(current, list):
                        stack.extend(current)
            else:
                with path.open("r", encoding="utf-8", errors="ignore", newline="") as f:
                    delimiter = "\t" if path.suffix == ".tsv" else ","
                    reader = csv.DictReader(f, delimiter=delimiter)
                    for row in reader:
                        add_from_mapping(row)
        except OSError:
            continue
    return hashes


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
        "path",
        "duration_sec",
        "samplerate",
        "channels",
        "format",
        "byte_len",
        "audio_sha1",
        "text_norm_sha1",
        "local_catalog_text_overlap",
        "text_chars",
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


def audio_payload(row: dict[str, Any]) -> tuple[bytes, str]:
    if isinstance(row.get("audio"), dict):
        audio = row["audio"]
        return audio.get("bytes") or b"", audio.get("path") or ""
    if isinstance(row.get("utterance"), dict):
        audio = row["utterance"]
        return audio.get("bytes") or b"", audio.get("path") or ""
    return row.get("bytes") or b"", row.get("path") or ""


def text_value(row: dict[str, Any]) -> str:
    for field in TEXT_FIELDS:
        value = row.get(field)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def decode_audio(audio_bytes: bytes, num_frames: Any = None) -> dict[str, Any]:
    if not audio_bytes:
        if num_frames is not None:
            try:
                frames = int(num_frames)
            except (TypeError, ValueError):
                frames = 0
            if frames > 0:
                return {
                    "duration_sec": round(float(frames) / 16000.0, 6),
                    "samplerate": 16000,
                    "channels": 0,
                    "format": "num_frames_proxy",
                }
        return {"duration_sec": 0.0, "samplerate": 0, "channels": 0, "format": "missing_audio_bytes"}
    try:
        info = sf.info(io.BytesIO(audio_bytes))
        return {
            "duration_sec": round(float(info.frames) / float(info.samplerate), 6),
            "samplerate": int(info.samplerate),
            "channels": int(info.channels),
            "format": str(info.format),
        }
    except Exception:  # noqa: BLE001
        return {"duration_sec": 0.0, "samplerate": 0, "channels": 0, "format": "decode_error"}


def repo_sample(
    repo_id: str,
    token: str,
    fs: HfFileSystem,
    api: HfApi,
    rng: random.Random,
    reference_text_hashes: set[str],
    max_row_groups: int,
    max_rows: int,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    info = api.dataset_info(repo_id, token=token, files_metadata=True)
    files = parquet_files(api, repo_id, token)
    row_groups: list[dict[str, Any]] = []
    schema_names_by_file: dict[str, list[str]] = {}
    total_rows = 0
    for file_row in files:
        filename = file_row["filename"]
        with fs.open(f"datasets/{repo_id}/{filename}", "rb") as f:
            parquet = pq.ParquetFile(f)
            schema_names_by_file[filename] = list(parquet.schema_arrow.names)
            total_rows += parquet.metadata.num_rows
            for row_group_index in range(parquet.metadata.num_row_groups):
                row_groups.append(
                    {
                        "filename": filename,
                        "row_group": row_group_index,
                        "rows": parquet.metadata.row_group(row_group_index).num_rows,
                    }
                )
    selected = row_groups[:]
    rng.shuffle(selected)
    selected = selected[:max_row_groups]

    rows: list[dict[str, Any]] = []
    for selected_group in selected:
        filename = selected_group["filename"]
        schema_names = schema_names_by_file[filename]
        columns = [
            name
            for name in ["audio", "utterance", "bytes", "path", "num_frames", *TEXT_FIELDS]
            if name in schema_names
        ]
        with fs.open(f"datasets/{repo_id}/{filename}", "rb") as f:
            parquet = pq.ParquetFile(f)
            table = parquet.read_row_group(selected_group["row_group"], columns=columns)
        group_rows = table.to_pylist()
        rng.shuffle(group_rows)
        remaining = max_rows - len(rows)
        for row_index, item in enumerate(group_rows[:remaining]):
            audio_bytes, audio_path = audio_payload(item)
            text = text_value(item)
            digest = text_hash(text)
            rows.append(
                {
                    "repo_id": repo_id,
                    "parquet_file": filename,
                    "row_group": selected_group["row_group"],
                    "row_index_in_group": row_index,
                    "path": audio_path,
                    "byte_len": len(audio_bytes),
                    "audio_sha1": hashlib.sha1(audio_bytes).hexdigest() if audio_bytes else "",
                    "text_norm_sha1": digest,
                    "local_catalog_text_overlap": bool(digest and digest in reference_text_hashes),
                    "text_chars": len(text),
                    **decode_audio(audio_bytes, item.get("num_frames")),
                }
            )
            if len(rows) >= max_rows:
                break
        if len(rows) >= max_rows:
            break

    durations = [row["duration_sec"] for row in rows if row["duration_sec"] > 0]
    mean_duration = mean(durations) if durations else 0.0
    estimated_hours = round(total_rows * mean_duration / 3600.0, 6)
    text_overlap_rows = [row for row in rows if row["local_catalog_text_overlap"]]
    text_overlap_rate = len(text_overlap_rows) / len(rows) if rows else 0.0
    estimated_fresh_hours = round(estimated_hours * (1.0 - text_overlap_rate), 6)
    summary = {
        "repo_id": repo_id,
        "private": bool(getattr(info, "private", False)),
        "gated": getattr(info, "gated", ""),
        "downloads": getattr(info, "downloads", ""),
        "likes": getattr(info, "likes", ""),
        "tags": list(info.tags or []),
        "last_modified": str(getattr(info, "last_modified", "")),
        "parquet_files": len(files),
        "parquet_bytes": sum(row["size"] for row in files),
        "metadata_rows": total_rows,
        "metadata_row_groups": len(row_groups),
        "sample_row_groups": len({(row["parquet_file"], row["row_group"]) for row in rows}),
        "sample_rows": len(rows),
        "sample_duration_hours": round(sum(durations) / 3600.0, 6),
        "sample_mean_duration_sec": round(mean_duration, 6) if durations else 0.0,
        "sample_min_duration_sec": round(min(durations), 6) if durations else 0.0,
        "sample_max_duration_sec": round(max(durations), 6) if durations else 0.0,
        "estimated_duration_hours": estimated_hours,
        "local_catalog_text_overlap_sample_rows": len(text_overlap_rows),
        "local_catalog_text_overlap_sample_rate": round(text_overlap_rate, 6),
        "estimated_locally_fresh_after_text_overlap_hours": estimated_fresh_hours,
        "decode_error_rows": sum(1 for row in rows if row["format"] == "decode_error"),
        "missing_audio_rows": sum(1 for row in rows if row["format"] == "missing_audio_bytes"),
        "samplerates": sorted({row["samplerate"] for row in rows}),
        "channels": sorted({row["channels"] for row in rows}),
        "formats": sorted({row["format"] for row in rows}),
        "sample_unique_audio_sha1": len({row["audio_sha1"] for row in rows if row["audio_sha1"]}),
        "counted_clean_hours": 0.0,
    }
    full_coverage = summary["sample_rows"] == total_rows and summary["sample_row_groups"] == len(row_groups)
    summary["full_row_coverage"] = full_coverage
    summary["status"] = (
        "candidate_full_embedded_audio_duration_audited_not_counted"
        if full_coverage
        else "candidate_sample_duration_estimated_not_counted"
    )
    return rows, summary


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--token-file", type=Path, default=DEFAULT_TOKEN_FILE)
    parser.add_argument("--repo", action="append", dest="repos", default=None)
    parser.add_argument("--overlap-root", type=Path, default=CATALOG)
    parser.add_argument("--max-row-groups", type=int, default=4)
    parser.add_argument("--max-rows-per-repo", type=int, default=240)
    parser.add_argument("--seed", type=int, default=20260614)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    token = read_token(args.token_file)
    rng = random.Random(args.seed)
    api = HfApi(token=token)
    fs = HfFileSystem(token=token)
    reference_text_hashes = collect_reference_text_hashes(args.overlap_root)

    all_rows: list[dict[str, Any]] = []
    repo_summaries: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    for repo_id in args.repos or DEFAULT_REPOS:
        try:
            rows, summary = repo_sample(
                repo_id,
                token,
                fs,
                api,
                rng,
                reference_text_hashes,
                args.max_row_groups,
                args.max_rows_per_repo,
            )
        except Exception as exc:  # noqa: BLE001
            errors.append({"repo_id": repo_id, "error": f"{type(exc).__name__}: {str(exc)[:500]}"})
            continue
        all_rows.extend(rows)
        repo_summaries.append(summary)

    estimated_hours = round(sum(row["estimated_duration_hours"] for row in repo_summaries), 6)
    estimated_fresh_hours = round(
        sum(row["estimated_locally_fresh_after_text_overlap_hours"] for row in repo_summaries),
        6,
    )
    full_coverage = bool(repo_summaries) and all(row.get("full_row_coverage") for row in repo_summaries)
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "token_source": str(args.token_file),
        "token_present": bool(token),
        "repos": args.repos or DEFAULT_REPOS,
        "repo_count": len(repo_summaries),
        "reference_text_hashes": len(reference_text_hashes),
        "seed": args.seed,
        "max_row_groups": args.max_row_groups,
        "max_rows_per_repo": args.max_rows_per_repo,
        "sample_rows": len(all_rows),
        "sample_duration_hours": round(sum(row["duration_sec"] for row in all_rows if row["duration_sec"] > 0) / 3600.0, 6),
        "estimated_duration_hours": estimated_hours,
        "estimated_locally_fresh_after_text_overlap_hours": estimated_fresh_hours,
        "repo_summaries": repo_summaries,
        "errors": errors,
        "out_tsv": str(args.out_tsv),
        "counted_clean_hours": 0.0,
        "full_row_coverage": full_coverage,
        "status": (
            "candidate_full_embedded_audio_duration_audited_not_counted"
            if full_coverage and not errors
            else "candidate_sample_duration_estimated_not_counted"
        ),
        "counting_rule": "Large HF parquet estimates count 0 clean hours until full duration/materialization, source/license review, exact dedupe against private HF/k2/public ledgers, random listening, and final packaging pass.",
        "known_holes": (
            [
                "This is a full embedded-audio duration/text-overlap audit for the selected repo set, but not a final clean/TTS-base package.",
                "Exact PCM/audio dedupe against private HF/k2/public ledgers is still open unless handled by a later package audit.",
                "No listening labels or final TTS handoff package exist for these candidates.",
            ]
            if full_coverage
            else [
                "This is a deterministic row-group sample, not a full embedded-audio duration audit.",
                "Estimated hours assume sampled mean duration represents each repo's full metadata row count.",
                "Only sampled exact normalized text overlap is measured locally; full text and PCM dedupe are open.",
                "No listening labels or final TTS handoff package exist for these candidates.",
            ]
        ),
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, all_rows)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
