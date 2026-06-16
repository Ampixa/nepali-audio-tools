#!/usr/bin/env python3
"""Build a raw-vs-noisereduce ASR comparison sheet for surviving candidates."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_SUMMARY_TSV = CATALOG / "stop_go_noisereduce_probe_summary_20260614.tsv"
DEFAULT_ENHANCED_DIR = CATALOG / "stop_go_promising_enhancement_k2_outputs_20260614" / "enhanced_noisereduce"
DEFAULT_OUT_DIR = CATALOG / "stop_go_noisereduce_asr_comparison_20260614"
DEFAULT_OUT_JSON = CATALOG / "stop_go_noisereduce_asr_comparison_20260614.json"
DEFAULT_OUT_MD = CATALOG / "stop_go_noisereduce_asr_comparison_20260614.md"
CANDIDATE_CLASS = "noisereduce_candidate_needs_asr_artifact_check"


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
    parser.add_argument("--summary-tsv", type=Path, default=DEFAULT_SUMMARY_TSV)
    parser.add_argument("--enhanced-dir", type=Path, default=DEFAULT_ENHANCED_DIR)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    source_rows = [row for row in read_tsv(args.summary_tsv) if row.get("noisereduce_classification") == CANDIDATE_CLASS]
    rows: list[dict[str, Any]] = []
    missing_audio: list[str] = []
    for row in source_rows:
        raw_audio = Path(row["source_audio_file"])
        enhanced_audio = args.enhanced_dir / Path(row["enhanced_audio_file"]).name
        for variant, audio in [("raw", raw_audio), ("noisereduce", enhanced_audio)]:
            if not audio.exists() or audio.stat().st_size <= 0:
                missing_audio.append(str(audio))
            rows.append(
                {
                    "pack": f"stop_go_noisereduce_{variant}",
                    "row_index": row["queue_rank"],
                    "id": f"{row['id']}::{variant}",
                    "source_id": row["id"],
                    "variant": variant,
                    "queue_rank": row["queue_rank"],
                    "risk_bucket": row["risk_bucket"],
                    "represented_duration_hours": row["represented_duration_hours"],
                    "human_required_fields": "label_text_match",
                    "audio_file": str(audio),
                    "text": row["text"],
                    "source_asr_bucket": row.get("asr_bucket", ""),
                    "source_asr_cer": row.get("asr_cer", ""),
                    "noisereduce_reasons": row.get("noisereduce_reasons", ""),
                    "rms_delta_db": row.get("rms_delta_db", ""),
                    "silence_delta": row.get("silence_delta", ""),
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
        "noisereduce_reasons",
        "rms_delta_db",
        "silence_delta",
    ]
    sheet = args.out_dir / "raw_vs_noisereduce_asr_sheet.tsv"
    write_tsv(sheet, rows, fields)
    represented_hours = round(sum(float(row["represented_duration_hours"] or 0.0) for row in source_rows), 6)
    summary = {
        "status": "ready_asr_comparison_sheet",
        "candidate_rows": len(source_rows),
        "comparison_rows": len(rows),
        "represented_hours": represented_hours,
        "missing_audio_files": len(missing_audio),
        "missing_audio_sample": missing_audio[:20],
        "sheet": str(sheet),
        "expected_fastconformer_json": str(args.out_dir / "fastconformer_raw_vs_noisereduce.json"),
        "expected_fastconformer_jsonl": str(args.out_dir / "fastconformer_raw_vs_noisereduce.jsonl"),
        "counted_clean_hours": 0.0,
        "policy": "This sheet compares raw and noisereduce ASR/text agreement. It does not accept enhanced audio without artifact, speaker, and policy gates.",
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md = [
        "# Stop/go noisereduce ASR comparison sheet",
        "",
        f"Status: **{summary['status']}**. Candidates: **{summary['candidate_rows']}** / **{summary['represented_hours']}h**. Comparison rows: **{summary['comparison_rows']}**. Missing audio: **{summary['missing_audio_files']}**.",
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
