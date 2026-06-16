#!/usr/bin/env python3
"""Full-audit small HF parquet audio+text candidate repos."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import unicodedata
from collections import Counter
from datetime import datetime
from pathlib import Path
from statistics import mean
from typing import Any

import pyarrow.parquet as pq
import soundfile as sf
from huggingface_hub import HfApi, hf_hub_download


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_TOKEN_FILE = Path.home() / ".fmw"
DEFAULT_OUT_JSON = CATALOG / "hf_small_parquet_audio_candidates_audit_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "hf_small_parquet_audio_candidates_rows_20260614.tsv"
DEFAULT_REPOS = [
    "lilgoose777/nepali-tts-massive-combined",
    "lilgoose777/nepali-english-speech-data",
]
TEXT_FIELDS = {
    "text",
    "sentence",
    "transcription",
    "reference_text",
    "reference_text_raw",
    "source_reference_text_raw",
    "normalized",
    "verbatim",
    "utt",
    "caption",
}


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
        if path.name.startswith("hf_small_parquet_audio_candidates"):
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
        "row_index",
        "path",
        "duration_sec",
        "samplerate",
        "channels",
        "format",
        "byte_len",
        "audio_sha1",
        "pcm_sha256",
        "internal_audio_duplicate",
        "local_catalog_text_overlap",
        "text_norm_sha1",
        "sentence_norm_sha1",
        "text_chars",
        "sentence_chars",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows([{field: clean_cell(row.get(field)) for field in fields} for row in rows])


def parquet_files(api: HfApi, repo_id: str, token: str) -> list[tuple[str, int]]:
    info = api.dataset_info(repo_id, token=token, files_metadata=True)
    files: list[tuple[str, int]] = []
    for sibling in info.siblings or []:
        filename = sibling.rfilename
        if filename.endswith(".parquet"):
            files.append((filename, int(getattr(sibling, "size", 0) or 0)))
    return sorted(files)


def audio_payload(row: dict[str, Any]) -> tuple[bytes, str]:
    if isinstance(row.get("audio"), dict):
        audio = row["audio"]
        return audio.get("bytes") or b"", audio.get("path") or ""
    return row.get("bytes") or b"", row.get("path") or ""


def decode_audio(audio_bytes: bytes) -> dict[str, Any]:
    if not audio_bytes:
        return {
            "duration_sec": 0.0,
            "samplerate": 0,
            "channels": 0,
            "format": "missing_audio_bytes",
            "pcm_sha256": "",
        }
    try:
        with sf.SoundFile(io.BytesIO(audio_bytes)) as snd:
            info = {
                "duration_sec": round(float(len(snd)) / float(snd.samplerate), 6),
                "samplerate": int(snd.samplerate),
                "channels": int(snd.channels),
                "format": str(snd.format),
            }
            data = snd.read(dtype="int16", always_2d=True)
        info["pcm_sha256"] = hashlib.sha256(
            f"{info['samplerate']}:{info['channels']}:".encode("ascii") + data.tobytes()
        ).hexdigest()
        return info
    except Exception:  # noqa: BLE001
        return {
            "duration_sec": 0.0,
            "samplerate": 0,
            "channels": 0,
            "format": "decode_error",
            "pcm_sha256": "",
        }


def audit_repo(repo_id: str, token: str, reference_text_hashes: set[str]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    api = HfApi(token=token)
    info = api.dataset_info(repo_id, token=token, files_metadata=True)
    files = parquet_files(api, repo_id, token)
    rows: list[dict[str, Any]] = []
    file_summaries: list[dict[str, Any]] = []
    row_index = 0
    for file_name, file_size in files:
        local_path = hf_hub_download(repo_id=repo_id, repo_type="dataset", filename=file_name, token=token)
        pf = pq.ParquetFile(local_path)
        file_rows: list[dict[str, Any]] = []
        columns = pf.schema.names
        for batch in pf.iter_batches(batch_size=256):
            for item in batch.to_pylist():
                row_index += 1
                audio_bytes, audio_path = audio_payload(item)
                decoded = decode_audio(audio_bytes)
                text = item.get("text") or ""
                sentence = item.get("sentence") or ""
                text_digest = text_hash(text)
                sentence_digest = text_hash(sentence)
                row = {
                    "repo_id": repo_id,
                    "parquet_file": file_name,
                    "row_index": row_index,
                    "path": audio_path,
                    "byte_len": len(audio_bytes),
                    "audio_sha1": hashlib.sha1(audio_bytes).hexdigest() if audio_bytes else "",
                    "text_norm_sha1": text_digest,
                    "sentence_norm_sha1": sentence_digest,
                    "local_catalog_text_overlap": bool(
                        (text_digest and text_digest in reference_text_hashes)
                        or (sentence_digest and sentence_digest in reference_text_hashes)
                    ),
                    "text_chars": len(text),
                    "sentence_chars": len(sentence),
                    **decoded,
                }
                rows.append(row)
                file_rows.append(row)
        durations = [row["duration_sec"] for row in file_rows if row["duration_sec"] > 0]
        file_summaries.append(
            {
                "file": file_name,
                "size": file_size,
                "schema": columns,
                "rows": len(file_rows),
                "duration_hours": round(sum(durations) / 3600.0, 6),
                "decode_error_rows": sum(1 for row in file_rows if row["format"] == "decode_error"),
                "missing_audio_rows": sum(1 for row in file_rows if row["format"] == "missing_audio_bytes"),
            }
        )
    pcm_counts = Counter(row["pcm_sha256"] for row in rows if row["pcm_sha256"])
    for row in rows:
        row["internal_audio_duplicate"] = bool(row["pcm_sha256"] and pcm_counts[row["pcm_sha256"]] > 1)
    durations = [row["duration_sec"] for row in rows if row["duration_sec"] > 0]
    duplicate_rows = [row for row in rows if row["internal_audio_duplicate"]]
    text_overlap_rows = [row for row in rows if row["local_catalog_text_overlap"]]
    summary = {
        "repo_id": repo_id,
        "private": bool(getattr(info, "private", False)),
        "gated": getattr(info, "gated", ""),
        "downloads": getattr(info, "downloads", ""),
        "likes": getattr(info, "likes", ""),
        "tags": list(info.tags or []),
        "last_modified": str(getattr(info, "last_modified", "")),
        "parquet_files": len(files),
        "parquet_bytes": sum(size for _name, size in files),
        "audited_rows": len(rows),
        "duration_hours": round(sum(durations) / 3600.0, 6),
        "mean_duration_sec": round(mean(durations), 6) if durations else 0.0,
        "min_duration_sec": round(min(durations), 6) if durations else 0.0,
        "max_duration_sec": round(max(durations), 6) if durations else 0.0,
        "decode_error_rows": sum(1 for row in rows if row["format"] == "decode_error"),
        "missing_audio_rows": sum(1 for row in rows if row["format"] == "missing_audio_bytes"),
        "samplerates": sorted({row["samplerate"] for row in rows}),
        "channels": sorted({row["channels"] for row in rows}),
        "formats": sorted({row["format"] for row in rows}),
        "unique_pcm_sha256": len(pcm_counts),
        "internal_audio_duplicate_rows": len(duplicate_rows),
        "internal_audio_duplicate_hours": round(sum(row["duration_sec"] for row in duplicate_rows) / 3600.0, 6),
        "local_catalog_exact_text_overlap_rows": len(text_overlap_rows),
        "local_catalog_exact_text_overlap_hours": round(sum(row["duration_sec"] for row in text_overlap_rows) / 3600.0, 6),
        "locally_fresh_after_text_overlap_rows": len(rows) - len(text_overlap_rows),
        "locally_fresh_after_text_overlap_hours": round(
            sum(row["duration_sec"] for row in rows if not row["local_catalog_text_overlap"]) / 3600.0,
            6,
        ),
        "file_summaries": file_summaries,
        "counted_clean_hours": 0.0,
        "status": "candidate_full_duration_audited_not_counted",
    }
    return rows, summary


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--token-file", type=Path, default=DEFAULT_TOKEN_FILE)
    parser.add_argument("--repo", action="append", dest="repos", default=None)
    parser.add_argument("--overlap-root", type=Path, default=CATALOG)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    token = read_token(args.token_file)
    reference_text_hashes = collect_reference_text_hashes(args.overlap_root)
    repos = args.repos or DEFAULT_REPOS
    all_rows: list[dict[str, Any]] = []
    repo_summaries: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    for repo_id in repos:
        try:
            rows, summary = audit_repo(repo_id, token, reference_text_hashes)
        except Exception as exc:  # noqa: BLE001
            errors.append({"repo_id": repo_id, "error": f"{type(exc).__name__}: {str(exc)[:500]}"})
            continue
        all_rows.extend(rows)
        repo_summaries.append(summary)

    total_hours = round(sum(row["duration_sec"] for row in all_rows if row["duration_sec"] > 0) / 3600.0, 6)
    text_overlap_hours = round(
        sum(row["duration_sec"] for row in all_rows if row["local_catalog_text_overlap"]) / 3600.0,
        6,
    )
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "token_source": str(args.token_file),
        "token_present": bool(token),
        "repos": repos,
        "repo_count": len(repo_summaries),
        "reference_text_hashes": len(reference_text_hashes),
        "audited_rows": len(all_rows),
        "duration_hours": total_hours,
        "local_catalog_exact_text_overlap_rows": sum(1 for row in all_rows if row["local_catalog_text_overlap"]),
        "local_catalog_exact_text_overlap_hours": text_overlap_hours,
        "locally_fresh_after_text_overlap_rows": sum(1 for row in all_rows if not row["local_catalog_text_overlap"]),
        "locally_fresh_after_text_overlap_hours": round(total_hours - text_overlap_hours, 6),
        "repo_summaries": repo_summaries,
        "errors": errors,
        "out_tsv": str(args.out_tsv),
        "counted_clean_hours": 0.0,
        "status": "candidate_full_duration_audited_not_counted",
        "counting_rule": "Small HF parquet audio candidates count 0 clean hours until license/source review, exact dedupe against private HF/k2/public ledgers, random listening, and final packaging pass.",
        "known_holes": [
            "Only local exact normalized text overlap and internal decoded-PCM duplicate checks are closed here.",
            "No cross-corpus exact PCM dedupe against k2/T9 accepted audio has been run for these HF rows.",
            "No random listening labels or final TTS handoff package exist for these candidates.",
            "Licenses/source provenance are not accepted for training yet.",
        ],
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, all_rows)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
