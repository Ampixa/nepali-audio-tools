#!/usr/bin/env python3
"""Verify OpenSLR54 official manifest alignment with the public HF duration proxy."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_OFFICIAL = CATALOG / "openslr54_asr_audit_20260613" / "utt_spk_text.tsv"
DEFAULT_HF_ORIG = (
    CATALOG
    / "public_hf_openslr_metadata_samples_20260613"
    / "spktsagar__openslr-nepali-asr-cleaned"
    / "data"
    / "utt_spk_text_orig.tsv"
)
DEFAULT_HF_CLEAN = (
    CATALOG
    / "public_hf_openslr_metadata_samples_20260613"
    / "spktsagar__openslr-nepali-asr-cleaned"
    / "data"
    / "utt_spk_text_clean.tsv"
)
DEFAULT_OUT_JSON = CATALOG / "openslr54_asr_audit_20260613" / "hf_proxy_alignment.json"
DEFAULT_OUT_TSV = CATALOG / "openslr54_asr_audit_20260613" / "hf_proxy_alignment.tsv"


def read_official(path: Path) -> dict[str, tuple[str, str]]:
    rows: dict[str, tuple[str, str]] = {}
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.reader(f, delimiter="\t")
        for parts in reader:
            if not parts:
                continue
            utterance = parts[0] if len(parts) > 0 else ""
            speaker = parts[1] if len(parts) > 1 else ""
            text = parts[2] if len(parts) > 2 else ""
            rows[utterance] = (speaker, text)
    return rows


def read_hf(path: Path) -> dict[str, dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {}
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for row in reader:
            utterance = row.get("utterance_id") or ""
            if not utterance:
                continue
            try:
                num_frames = int(row.get("num_frames") or 0)
            except ValueError:
                num_frames = 0
            rows[utterance] = {
                "speaker_id": row.get("speaker_id") or "",
                "transcription": row.get("transcription") or "",
                "num_frames": num_frames,
            }
    return rows


def compare(official: dict[str, tuple[str, str]], hf_rows: dict[str, dict[str, Any]]) -> dict[str, Any]:
    official_ids = set(official)
    hf_ids = set(hf_rows)
    shared = official_ids & hf_ids
    missing_from_hf = sorted(official_ids - hf_ids)
    extra_in_hf = sorted(hf_ids - official_ids)
    speaker_mismatch: list[str] = []
    transcript_mismatch: list[str] = []
    total_frames = 0
    zero_or_negative_frames = 0
    for utterance in shared:
        official_speaker, official_text = official[utterance]
        hf = hf_rows[utterance]
        if official_speaker != hf["speaker_id"] and len(speaker_mismatch) < 20:
            speaker_mismatch.append(utterance)
        if official_text != hf["transcription"] and len(transcript_mismatch) < 20:
            transcript_mismatch.append(utterance)
        frames = int(hf["num_frames"])
        total_frames += frames
        if frames <= 0:
            zero_or_negative_frames += 1
    return {
        "official_rows": len(official),
        "hf_rows": len(hf_rows),
        "shared_ids": len(shared),
        "missing_from_hf": len(missing_from_hf),
        "extra_in_hf": len(extra_in_hf),
        "speaker_mismatch": len(speaker_mismatch),
        "speaker_mismatch_sample": speaker_mismatch,
        "transcript_mismatch": len(transcript_mismatch),
        "transcript_mismatch_sample": transcript_mismatch,
        "zero_or_negative_num_frames": zero_or_negative_frames,
        "duration_seconds_from_num_frames_16khz": round(total_frames / 16000.0, 6),
        "duration_hours_from_num_frames_16khz": round(total_frames / 16000.0 / 3600.0, 6),
        "ids_match": not missing_from_hf and not extra_in_hf,
        "speaker_text_match": not speaker_mismatch and not transcript_mismatch,
        "missing_from_hf_sample": missing_from_hf[:20],
        "extra_in_hf_sample": extra_in_hf[:20],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--official", type=Path, default=DEFAULT_OFFICIAL)
    parser.add_argument("--hf-orig", type=Path, default=DEFAULT_HF_ORIG)
    parser.add_argument("--hf-clean", type=Path, default=DEFAULT_HF_CLEAN)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    official = read_official(args.official)
    hf_orig = read_hf(args.hf_orig)
    hf_clean = read_hf(args.hf_clean)
    orig = compare(official, hf_orig)
    clean = compare(official, hf_clean)
    rows = [
        {
            "proxy": "spktsagar_orig",
            "source_file": str(args.hf_orig),
            **orig,
        },
        {
            "proxy": "spktsagar_clean",
            "source_file": str(args.hf_clean),
            **clean,
        },
    ]
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "official_manifest": str(args.official),
        "rows": rows,
        "orig_proxy_aligned": bool(orig["ids_match"] and orig["speaker_text_match"] and orig["zero_or_negative_num_frames"] == 0),
        "clean_proxy_aligned": bool(clean["ids_match"] and clean["speaker_text_match"] and clean["zero_or_negative_num_frames"] == 0),
        "counted_clean_hours": 0.0,
        "counting_rule": "This proves metadata alignment for duration proxy use only. OpenSLR54 remains 0 counted clean hours until license compatibility, dedupe, random listening, and final packaging pass.",
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        fields = [
            "proxy",
            "official_rows",
            "hf_rows",
            "shared_ids",
            "ids_match",
            "speaker_text_match",
            "zero_or_negative_num_frames",
            "duration_hours_from_num_frames_16khz",
            "counted_clean_hours",
            "source_file",
        ]
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows([{field: row.get(field, 0.0 if field == "counted_clean_hours" else "") for field in fields} for row in rows])
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
