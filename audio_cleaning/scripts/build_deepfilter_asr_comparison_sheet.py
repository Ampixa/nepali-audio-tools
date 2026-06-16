#!/usr/bin/env python3
"""Build a raw-vs-DeepFilter ASR comparison sheet for DeepFilter candidates."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_PROBE_TSV = CATALOG / "deepfilter_noise_probe_20260615.tsv"
DEFAULT_STOP_GO_REVIEW = CATALOG / "single_human_stop_go_review_20260614" / "single_human_stop_go_review_sheet.tsv"
DEFAULT_OUT_DIR = CATALOG / "deepfilter_asr_comparison_20260615"
DEFAULT_OUT_JSON = CATALOG / "deepfilter_asr_comparison_20260615.json"
DEFAULT_OUT_MD = CATALOG / "deepfilter_asr_comparison_20260615.md"
CANDIDATE_CLASS = "deepfilter_candidate_needs_asr_artifact_check"


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def write_tsv(path: Path, rows: list[dict[str, Any]], fields: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--probe-tsv", type=Path, default=DEFAULT_PROBE_TSV)
    parser.add_argument("--stop-go-review", type=Path, default=DEFAULT_STOP_GO_REVIEW)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    source_rows = [row for row in read_tsv(args.probe_tsv) if row.get("classification") == CANDIDATE_CLASS]
    review_by_id = {row["id"]: row for row in read_tsv(args.stop_go_review)}
    rows: list[dict[str, Any]] = []
    missing_audio: list[str] = []
    missing_review: list[str] = []
    for row in source_rows:
        review = review_by_id.get(row["id"])
        if review is None:
            missing_review.append(row["id"])
            continue
        raw_audio = Path(row["raw_audio"])
        enhanced_audio = Path(row["enhanced_audio"])
        for variant, audio in [("raw", raw_audio), ("deepfilter", enhanced_audio)]:
            if not audio.exists() or audio.stat().st_size <= 0:
                missing_audio.append(str(audio))
            rows.append(
                {
                    "pack": f"deepfilter_{variant}",
                    "row_index": review.get("queue_rank", row["id"]),
                    "id": f"{row['id']}::{variant}",
                    "source_id": row["id"],
                    "variant": variant,
                    "queue_rank": review.get("queue_rank", ""),
                    "risk_bucket": review.get("risk_bucket", ""),
                    "represented_duration_hours": row["represented_duration_hours"],
                    "human_required_fields": "label_text_match",
                    "audio_file": str(audio),
                    "text": review.get("text", ""),
                    "source_asr_bucket": review.get("asr_bucket", ""),
                    "source_asr_cer": review.get("asr_cer", ""),
                    "deepfilter_reasons": row.get("reasons", ""),
                    "noise_floor_delta_db": row.get("noise_floor_delta_db", ""),
                    "rms_delta_db": row.get("rms_delta_db", ""),
                    "low_band_delta": row.get("low_band_delta", ""),
                }
            )

    fields = [
        "pack",
        "row_index",
        "id",
        "source_id",
        "variant",
        "queue_rank",
        "risk_bucket",
        "represented_duration_hours",
        "human_required_fields",
        "audio_file",
        "text",
        "source_asr_bucket",
        "source_asr_cer",
        "deepfilter_reasons",
        "noise_floor_delta_db",
        "rms_delta_db",
        "low_band_delta",
    ]
    sheet = args.out_dir / "raw_vs_deepfilter_asr_sheet.tsv"
    write_tsv(sheet, rows, fields)
    represented_hours = round(sum(float(row["represented_duration_hours"] or 0.0) for row in source_rows), 6)
    summary = {
        "status": "ready_asr_comparison_sheet",
        "candidate_rows": len(source_rows),
        "comparison_rows": len(rows),
        "represented_hours": represented_hours,
        "missing_audio_files": len(missing_audio),
        "missing_audio_sample": missing_audio[:20],
        "missing_review_rows": len(missing_review),
        "missing_review_sample": missing_review[:20],
        "sheet": str(sheet),
        "expected_fastconformer_json": str(args.out_dir / "fastconformer_raw_vs_deepfilter.json"),
        "expected_fastconformer_jsonl": str(args.out_dir / "fastconformer_raw_vs_deepfilter.jsonl"),
        "counted_clean_hours": 0.0,
        "policy": "This sheet compares raw and DeepFilter ASR/text agreement. It does not accept enhanced audio without artifact, speaker, and policy gates.",
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md = [
        "# DeepFilter ASR comparison sheet",
        "",
        f"Status: **{summary['status']}**. Candidates: **{summary['candidate_rows']}** / **{summary['represented_hours']}h**. Comparison rows: **{summary['comparison_rows']}**. Missing audio: **{summary['missing_audio_files']}**. Missing review rows: **{summary['missing_review_rows']}**.",
        "",
        f"Sheet: `{sheet}`",
        "",
        "Policy: " + summary["policy"],
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(sheet)


if __name__ == "__main__":
    main()
