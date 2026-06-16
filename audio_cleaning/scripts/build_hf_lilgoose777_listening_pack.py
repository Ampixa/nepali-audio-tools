#!/usr/bin/env python3
"""Build a local listening pack for the full lilgoose777 HF embedded-audio slice."""

from __future__ import annotations

import argparse
import csv
import json
import os
import random
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
from huggingface_hub import HfFileSystem


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_TOKEN_FILE = Path.home() / ".fmw"
DEFAULT_REPO = "lilgoose777/nepali_speech_english_translation_shuffle_dataset"
DEFAULT_QUALITY_TSV = CATALOG / "hf_lilgoose777_full_audio_quality_20260614.tsv"
DEFAULT_OUT_DIR = CATALOG / "hf_lilgoose777_listening_pack_20260614"

TEXT_FIELDS = [
    "text",
    "sentence",
    "transcription",
    "reference_text",
    "normalized",
    "verbatim",
    "utt",
    "caption",
    "english_translation",
    "translation",
]
LABEL_FIELDS = ["label_audio_clean", "label_text_match", "label_single_speaker", "notes"]
SHEET_FIELDS = [
    "review_index",
    "review_bucket",
    "repo_id",
    "row_id",
    "parquet_file",
    "row_group",
    "row_index_in_group",
    "path",
    "duration_sec",
    "samplerate",
    "channels",
    "format",
    "subtype",
    "rms_dbfs",
    "peak_dbfs",
    "silence_ratio",
    "clipping_ratio",
    "risk_flags",
    "audio_sha1",
    "pcm_sha256",
    "audio_file",
    "text",
    *LABEL_FIELDS,
]


def read_token(path: Path) -> str:
    explicit = os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN")
    if explicit:
        return explicit.strip()
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("HF_TOKEN="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit(f"Could not find HF_TOKEN= in {path}")


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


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


def safe_name(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("_")
    return cleaned[:140] or "row"


def f(row: dict[str, str], key: str) -> float:
    try:
        return float(row.get(key) or 0.0)
    except ValueError:
        return 0.0


def select_rows(rows: list[dict[str, str]], target_rows: int, seed: int) -> list[dict[str, str]]:
    risk_rows = [row for row in rows if row.get("risk_flags")]
    nonrisk_rows = [row for row in rows if not row.get("risk_flags")]
    risk_sorted = sorted(
        risk_rows,
        key=lambda row: (
            row.get("risk_flags") or "",
            f(row, "rms_dbfs"),
            -f(row, "silence_ratio"),
            row.get("row_id") or "",
        ),
    )
    rng = random.Random(seed)
    nonrisk_sample = nonrisk_rows[:]
    rng.shuffle(nonrisk_sample)
    remaining = max(0, target_rows - len(risk_sorted))
    selected = risk_sorted + sorted(nonrisk_sample[:remaining], key=lambda row: row.get("row_id") or "")
    return selected[:target_rows]


def parquet_grouped_selection(rows: list[dict[str, str]]) -> dict[str, dict[int, set[int]]]:
    grouped: dict[str, dict[int, set[int]]] = {}
    for row in rows:
        parquet_file = row["parquet_file"]
        row_group = int(row["row_group"])
        row_index = int(row["row_index_in_group"])
        grouped.setdefault(parquet_file, {}).setdefault(row_group, set()).add(row_index)
    return grouped


def load_selected_payloads(repo: str, token: str, selected: list[dict[str, str]]) -> dict[str, dict[str, Any]]:
    fs = HfFileSystem(token=token)
    wanted = parquet_grouped_selection(selected)
    payloads: dict[str, dict[str, Any]] = {}
    for parquet_file, groups in sorted(wanted.items()):
        with fs.open(f"datasets/{repo}/{parquet_file}", "rb") as f:
            parquet = pq.ParquetFile(f)
            schema_names = set(parquet.schema_arrow.names)
            columns = [name for name in ["audio", "utterance", "bytes", "path", *TEXT_FIELDS] if name in schema_names]
            for row_group, wanted_indexes in sorted(groups.items()):
                table = parquet.read_row_group(row_group, columns=columns)
                for index, item in enumerate(table.to_pylist()):
                    if index not in wanted_indexes:
                        continue
                    audio_bytes, audio_path = audio_payload(item)
                    row_id = f"{parquet_file}:rg{row_group}:row{index}"
                    payloads[row_id] = {
                        "audio_bytes": audio_bytes,
                        "audio_path": audio_path,
                        "text": text_value(item),
                    }
    return payloads


def write_review_pack(out_dir: Path, rows: list[dict[str, str]], payloads: dict[str, dict[str, Any]]) -> dict[str, Any]:
    audio_dir = out_dir / "audio"
    review_sheet = out_dir / "review_sheet.tsv"
    review_manifest = out_dir / "review_manifest.jsonl"
    out_dir.mkdir(parents=True, exist_ok=True)
    audio_dir.mkdir(parents=True, exist_ok=True)

    copied = 0
    missing: list[dict[str, str]] = []
    with review_sheet.open("w", encoding="utf-8", newline="") as sf, review_manifest.open("w", encoding="utf-8") as mf:
        writer = csv.DictWriter(sf, fieldnames=SHEET_FIELDS, delimiter="\t")
        writer.writeheader()
        for index, row in enumerate(rows, start=1):
            row_id = row["row_id"]
            payload = payloads.get(row_id) or {}
            audio_bytes = payload.get("audio_bytes") or b""
            source_path = payload.get("audio_path") or row.get("path") or row_id
            audio_file = audio_dir / f"{index:03d}_{safe_name(Path(source_path).name)}"
            if not audio_file.suffix:
                audio_file = audio_file.with_suffix(".wav")
            if audio_bytes:
                audio_file.write_bytes(audio_bytes)
                copied += 1
            else:
                missing.append({"row_id": row_id, "path": row.get("path", "")})

            out = {
                "review_index": index,
                "review_bucket": "qc_risk" if row.get("risk_flags") else "random_nonrisk",
                "repo_id": row.get("repo_id", ""),
                "row_id": row_id,
                "parquet_file": row.get("parquet_file", ""),
                "row_group": row.get("row_group", ""),
                "row_index_in_group": row.get("row_index_in_group", ""),
                "path": row.get("path", ""),
                "duration_sec": row.get("duration_sec", ""),
                "samplerate": row.get("samplerate", ""),
                "channels": row.get("channels", ""),
                "format": row.get("format", ""),
                "subtype": row.get("subtype", ""),
                "rms_dbfs": row.get("rms_dbfs", ""),
                "peak_dbfs": row.get("peak_dbfs", ""),
                "silence_ratio": row.get("silence_ratio", ""),
                "clipping_ratio": row.get("clipping_ratio", ""),
                "risk_flags": row.get("risk_flags", ""),
                "audio_sha1": row.get("audio_sha1", ""),
                "pcm_sha256": row.get("pcm_sha256", ""),
                "audio_file": str(audio_file),
                "text": payload.get("text", ""),
                "label_audio_clean": "",
                "label_text_match": "",
                "label_single_speaker": "",
                "notes": "",
            }
            writer.writerow(out)
            manifest = dict(out)
            manifest["review_audio_copied"] = audio_file.exists() and audio_file.stat().st_size > 0
            mf.write(json.dumps(manifest, ensure_ascii=False) + "\n")

    return {
        "review_sheet": str(review_sheet),
        "review_manifest": str(review_manifest),
        "audio_dir": str(audio_dir),
        "copied_audio_files": copied,
        "missing_audio_files": len(missing),
        "missing": missing[:20],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--token-file", type=Path, default=DEFAULT_TOKEN_FILE)
    parser.add_argument("--repo", default=DEFAULT_REPO)
    parser.add_argument("--quality-tsv", type=Path, default=DEFAULT_QUALITY_TSV)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--target-rows", type=int, default=160)
    parser.add_argument("--seed", type=int, default=20260614)
    args = parser.parse_args()

    token = read_token(args.token_file)
    quality_rows = read_tsv(args.quality_tsv)
    selected = select_rows(quality_rows, args.target_rows, args.seed)
    payloads = load_selected_payloads(args.repo, token, selected)
    pack = write_review_pack(args.out_dir, selected, payloads)

    bucket_counts = Counter("qc_risk" if row.get("risk_flags") else "random_nonrisk" for row in selected)
    risk_flag_counts = Counter(flag for row in selected for flag in (row.get("risk_flags") or "").split(",") if flag)
    sample_hours = round(sum(f(row, "duration_sec") for row in selected) / 3600.0, 6)
    risk_population_rows = sum(1 for row in quality_rows if row.get("risk_flags"))
    risk_population_hours = round(sum(f(row, "duration_sec") for row in quality_rows if row.get("risk_flags")) / 3600.0, 6)
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_for_human_review" if selected and pack["missing_audio_files"] == 0 else "missing_audio_files",
        "repo_id": args.repo,
        "source_quality_tsv": str(args.quality_tsv),
        "pack_dir": str(args.out_dir),
        "target_rows": args.target_rows,
        "sample_rows": len(selected),
        "sample_hours": sample_hours,
        "labeled_rows": 0,
        "unlabeled_rows": len(selected),
        "risk_population_rows": risk_population_rows,
        "risk_population_hours": risk_population_hours,
        "selected_risk_rows": bucket_counts.get("qc_risk", 0),
        "selected_nonrisk_rows": bucket_counts.get("random_nonrisk", 0),
        "risk_population_covered_rows": bucket_counts.get("qc_risk", 0),
        "risk_population_coverage_pct": round((bucket_counts.get("qc_risk", 0) / risk_population_rows) * 100.0, 6)
        if risk_population_rows
        else 0.0,
        "bucket_counts": dict(bucket_counts),
        "risk_flag_counts": dict(sorted(risk_flag_counts.items())),
        "review_sheet": pack["review_sheet"],
        "review_manifest": pack["review_manifest"],
        "review_html": str(args.out_dir / "review.html"),
        "review_ui_summary": str(args.out_dir / "review_ui_summary.json"),
        "listening_label_summary": str(args.out_dir / "listening_label_summary.json"),
        "audio_dir": pack["audio_dir"],
        "copied_audio_files": pack["copied_audio_files"],
        "missing_audio_files": pack["missing_audio_files"],
        "missing": pack["missing"],
        "counted_clean_hours": 0.0,
        "selection_rule": "All machine-risk rows plus a deterministic random sample of non-risk rows up to target_rows.",
        "counting_rule": "This review pack counts 0 clean hours until labels are filled, source provenance/risk policy is accepted, and final packaging closes.",
    }
    out_json = args.out_dir / "review_pack_summary.json"
    out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    raise SystemExit(0 if summary["status"] == "ready_for_human_review" else 1)


if __name__ == "__main__":
    main()
