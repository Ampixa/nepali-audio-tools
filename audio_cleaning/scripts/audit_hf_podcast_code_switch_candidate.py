#!/usr/bin/env python3
"""Sample-audit the Bijay13 Nepali podcast code-switch HF lead."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import unicodedata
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
DEFAULT_REPO_ID = "Bijay13/nepali-podcast-code-switch-asr-dataset"
DEFAULT_OUT_JSON = CATALOG / "hf_bijay13_nepali_podcast_code_switch_audit_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "hf_bijay13_nepali_podcast_code_switch_rows_20260614.tsv"
YOUTUBE_ID_RE = re.compile(r"(?:watch\?v=|yt_)([A-Za-z0-9_-]{11})")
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


def clean_cell(value: Any) -> str:
    if value is None:
        return ""
    return str(value)


def write_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = [
        "split",
        "row_index",
        "audio_path",
        "video_id",
        "local_catalog_video_overlap",
        "guarded_candidate_video_overlap",
        "podcast_extra_video_overlap",
        "local_catalog_text_overlap",
        "local_catalog_sentence_overlap",
        "text_norm_sha1",
        "sentence_norm_sha1",
        "duration_sec",
        "samplerate",
        "channels",
        "format",
        "byte_len",
        "text_chars",
        "sentence_chars",
    ]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows([{field: clean_cell(row.get(field)) for field in fields} for row in rows])


def split_rows_from_card(card_data: Any) -> dict[str, int]:
    rows: dict[str, int] = {}
    if not card_data:
        return rows
    data = card_data.to_dict() if hasattr(card_data, "to_dict") else dict(card_data)
    dataset_info = data.get("dataset_info") or {}
    for split in dataset_info.get("splits") or []:
        rows[str(split["name"])] = int(split["num_examples"])
    return rows


def data_files_from_card(card_data: Any) -> dict[str, list[str]]:
    data = card_data.to_dict() if hasattr(card_data, "to_dict") else dict(card_data)
    configs = data.get("configs") or []
    patterns: dict[str, list[str]] = {}
    for config in configs:
        for item in config.get("data_files") or []:
            patterns.setdefault(str(item["split"]), []).append(str(item["path"]))
    return patterns


def parquet_files_for_split(api: HfApi, repo_id: str, token: str, split: str) -> list[str]:
    files = [
        str(getattr(item, "path", ""))
        for item in api.list_repo_tree(repo_id=repo_id, repo_type="dataset", recursive=True, expand=True, token=token)
    ]
    return sorted(path for path in files if path.startswith(f"data/{split}-") and path.endswith(".parquet"))


def video_id_from_audio_path(path: str) -> str:
    stem = Path(path).stem
    if len(stem) >= 11:
        return stem[:11]
    return ""


def normalize_text(value: str) -> str:
    text = unicodedata.normalize("NFKC", value or "")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def text_hash(value: str) -> str:
    normalized = normalize_text(value)
    if not normalized:
        return ""
    return hashlib.sha1(normalized.encode("utf-8")).hexdigest()


def collect_reference_video_ids(root: Path) -> dict[str, set[str]]:
    buckets = {
        "all_local_catalog": set(),
        "current_tts_plans_and_reviews": set(),
        "guarded_candidate_plan": set(),
        "podcast_extra_plans": set(),
    }
    for path in root.rglob("*"):
        if path.suffix not in {".json", ".jsonl", ".tsv", ".csv", ".md"}:
            continue
        if path.name.startswith("hf_bijay13_nepali_podcast_code_switch"):
            continue
        try:
            if path.stat().st_size > 20_000_000:
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        found = set(YOUTUBE_ID_RE.findall(text))
        if not found:
            continue
        path_text = str(path)
        buckets["all_local_catalog"].update(found)
        if "candidate_after_listening_combined" in path_text:
            buckets["guarded_candidate_plan"].update(found)
        if "podcast_extra" in path_text:
            buckets["podcast_extra_plans"].update(found)
        if (
            "k2_" in path_text
            or "tts_listening" in path_text
            or "k2_tts_" in path_text
            or "random_review_samples" in path_text
        ):
            buckets["current_tts_plans_and_reviews"].update(found)
    return buckets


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
        if path.name.startswith("hf_bijay13_nepali_podcast_code_switch"):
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


def audit_parquet(repo_id: str, token: str, split: str, parquet_path: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    local_path = hf_hub_download(repo_id=repo_id, filename=parquet_path, repo_type="dataset", token=token)
    pf = pq.ParquetFile(local_path)
    rows: list[dict[str, Any]] = []
    row_index = 0
    for row_group_index in range(pf.metadata.num_row_groups):
        table = pf.read_row_group(row_group_index, columns=["audio", "sentence", "text"])
        for row in table.to_pylist():
            row_index += 1
            audio = row.get("audio") or {}
            audio_bytes = audio.get("bytes") or b""
            audio_path = audio.get("path") or ""
            try:
                info = sf.info(io.BytesIO(audio_bytes))
                duration_sec = round(float(info.frames) / float(info.samplerate), 6)
                samplerate = int(info.samplerate)
                channels = int(info.channels)
                fmt = str(info.format)
            except Exception:  # noqa: BLE001
                duration_sec = 0.0
                samplerate = 0
                channels = 0
                fmt = "decode_error"
            rows.append(
                {
                    "split": split,
                    "row_index": row_index,
                    "audio_path": audio_path,
                    "video_id": video_id_from_audio_path(audio_path),
                    "duration_sec": duration_sec,
                    "samplerate": samplerate,
                    "channels": channels,
                    "format": fmt,
                    "byte_len": len(audio_bytes),
                    "text_norm_sha1": text_hash(row.get("text") or ""),
                    "sentence_norm_sha1": text_hash(row.get("sentence") or ""),
                    "text_chars": len(row.get("text") or ""),
                    "sentence_chars": len(row.get("sentence") or ""),
                }
            )
    durations = [row["duration_sec"] for row in rows if row["duration_sec"] > 0]
    summary = {
        "split": split,
        "parquet_file": parquet_path,
        "parquet_rows": pf.metadata.num_rows,
        "audited_rows": len(rows),
        "duration_hours": round(sum(durations) / 3600.0, 6),
        "mean_duration_sec": round(mean(durations), 6) if durations else 0.0,
        "min_duration_sec": round(min(durations), 6) if durations else 0.0,
        "max_duration_sec": round(max(durations), 6) if durations else 0.0,
        "decode_error_rows": sum(1 for row in rows if row["format"] == "decode_error"),
        "samplerates": sorted({row["samplerate"] for row in rows}),
        "channels": sorted({row["channels"] for row in rows}),
        "formats": sorted({row["format"] for row in rows}),
        "unique_video_ids": len({row["video_id"] for row in rows if row["video_id"]}),
    }
    return rows, summary


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--token-file", type=Path, default=DEFAULT_TOKEN_FILE)
    parser.add_argument("--repo-id", default=DEFAULT_REPO_ID)
    parser.add_argument("--overlap-root", type=Path, default=CATALOG)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    token = read_token(args.token_file)
    api = HfApi(token=token)
    info = api.dataset_info(args.repo_id, token=token, files_metadata=False)
    split_counts = split_rows_from_card(info.cardData)
    data_patterns = data_files_from_card(info.cardData)

    audited_rows: list[dict[str, Any]] = []
    split_summaries: list[dict[str, Any]] = []
    for split in sorted(split_counts):
        files = parquet_files_for_split(api, args.repo_id, token, split)
        if not files:
            split_summaries.append({"split": split, "status": "missing_parquet_files"})
            continue
        split_rows: list[dict[str, Any]] = []
        file_summaries: list[dict[str, Any]] = []
        for file_path in files:
            rows, summary = audit_parquet(args.repo_id, token, split, file_path)
            file_summaries.append(summary)
            split_rows.extend(rows)
        durations = [row["duration_sec"] for row in split_rows if row["duration_sec"] > 0]
        split_summaries.append(
            {
                "split": split,
                "dataset_rows": split_counts[split],
                "parquet_files": files,
                "audited_rows": len(split_rows),
                "duration_hours": round(sum(durations) / 3600.0, 6),
                "mean_duration_sec": round(mean(durations), 6) if durations else 0.0,
                "min_duration_sec": round(min(durations), 6) if durations else 0.0,
                "max_duration_sec": round(max(durations), 6) if durations else 0.0,
                "decode_error_rows": sum(1 for row in split_rows if row["format"] == "decode_error"),
                "unique_video_ids": len({row["video_id"] for row in split_rows if row["video_id"]}),
                "file_summaries": file_summaries,
            }
        )
        audited_rows.extend(split_rows)

    total_rows = sum(split_counts.values())
    duration_hours = round(sum(row["duration_sec"] for row in audited_rows if row["duration_sec"] > 0) / 3600.0, 6)
    candidate_video_ids = {row["video_id"] for row in audited_rows if row["video_id"]}
    reference_video_ids = collect_reference_video_ids(args.overlap_root)
    reference_text_hashes = collect_reference_text_hashes(args.overlap_root)
    for row in audited_rows:
        row["local_catalog_video_overlap"] = row["video_id"] in reference_video_ids["all_local_catalog"]
        row["guarded_candidate_video_overlap"] = row["video_id"] in reference_video_ids["guarded_candidate_plan"]
        row["podcast_extra_video_overlap"] = row["video_id"] in reference_video_ids["podcast_extra_plans"]
        row["local_catalog_text_overlap"] = bool(row["text_norm_sha1"] and row["text_norm_sha1"] in reference_text_hashes)
        row["local_catalog_sentence_overlap"] = bool(
            row["sentence_norm_sha1"] and row["sentence_norm_sha1"] in reference_text_hashes
        )
    local_overlap_rows = [row for row in audited_rows if row["local_catalog_video_overlap"]]
    guarded_overlap_rows = [row for row in audited_rows if row["guarded_candidate_video_overlap"]]
    podcast_extra_overlap_rows = [row for row in audited_rows if row["podcast_extra_video_overlap"]]
    local_overlap_hours = round(sum(row["duration_sec"] for row in local_overlap_rows) / 3600.0, 6)
    guarded_overlap_hours = round(sum(row["duration_sec"] for row in guarded_overlap_rows) / 3600.0, 6)
    podcast_extra_overlap_hours = round(sum(row["duration_sec"] for row in podcast_extra_overlap_rows) / 3600.0, 6)
    locally_fresh_rows = len(audited_rows) - len(local_overlap_rows)
    locally_fresh_hours = round(duration_hours - local_overlap_hours, 6)
    text_overlap_rows = [
        row for row in audited_rows if row["local_catalog_text_overlap"] or row["local_catalog_sentence_overlap"]
    ]
    text_overlap_hours = round(sum(row["duration_sec"] for row in text_overlap_rows) / 3600.0, 6)
    fresh_after_video_or_text_overlap_rows = [
        row
        for row in audited_rows
        if not row["local_catalog_video_overlap"]
        and not row["local_catalog_text_overlap"]
        and not row["local_catalog_sentence_overlap"]
    ]
    fresh_after_video_or_text_overlap_hours = round(
        sum(row["duration_sec"] for row in fresh_after_video_or_text_overlap_rows) / 3600.0,
        6,
    )
    overlap = {
        name: {
            "reference_video_ids": len(ids),
            "overlap_video_ids": len(candidate_video_ids & ids),
            "overlap_samples": sorted(candidate_video_ids & ids)[:25],
        }
        for name, ids in reference_video_ids.items()
    }
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "repo_id": args.repo_id,
        "token_source": str(args.token_file),
        "private": bool(getattr(info, "private", False)),
        "gated": getattr(info, "gated", ""),
        "downloads": getattr(info, "downloads", ""),
        "likes": getattr(info, "likes", ""),
        "tags": list(info.tags or []),
        "last_modified": str(getattr(info, "last_modified", "")),
        "data_file_patterns": data_patterns,
        "dataset_rows": total_rows,
        "split_rows": split_counts,
        "audited_rows": len(audited_rows),
        "duration_hours": duration_hours,
        "unique_video_ids": len(candidate_video_ids),
        "local_catalog_video_overlap_rows": len(local_overlap_rows),
        "local_catalog_video_overlap_hours": local_overlap_hours,
        "guarded_candidate_video_overlap_rows": len(guarded_overlap_rows),
        "guarded_candidate_video_overlap_hours": guarded_overlap_hours,
        "podcast_extra_video_overlap_rows": len(podcast_extra_overlap_rows),
        "podcast_extra_video_overlap_hours": podcast_extra_overlap_hours,
        "locally_fresh_after_video_overlap_rows": locally_fresh_rows,
        "locally_fresh_after_video_overlap_hours": locally_fresh_hours,
        "local_catalog_text_reference_hashes": len(reference_text_hashes),
        "local_catalog_exact_text_overlap_rows": len(text_overlap_rows),
        "local_catalog_exact_text_overlap_hours": text_overlap_hours,
        "locally_fresh_after_video_or_text_overlap_rows": len(fresh_after_video_or_text_overlap_rows),
        "locally_fresh_after_video_or_text_overlap_hours": fresh_after_video_or_text_overlap_hours,
        "catalog_video_id_overlap": overlap,
        "split_summaries": split_summaries,
        "out_tsv": str(args.out_tsv),
        "counted_clean_hours": 0.0,
        "status": "candidate_full_duration_audited_not_counted",
        "counting_rule": "This is a full embedded-audio duration plus local catalog video-id and exact normalized text-overlap audit. The podcast candidate counts 0 clean hours until source/license proof, exact dedupe against private HF/k2/public ledgers, human listening, and final packaging pass.",
        "known_holes": [
            "Catalog video-id overlap is local-evidence only because the full T9 audio-unique manifests are not mounted here.",
            "Podcast source rights are not resolved.",
            "Code-switching is present in text, so TTS-base suitability needs stricter listening/text review.",
            "Exact text overlap is local-catalog only and does not replace exact PCM dedupe against accepted clean audio or TTS silver.",
        ],
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, audited_rows)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
