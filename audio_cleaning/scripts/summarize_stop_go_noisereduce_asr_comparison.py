#!/usr/bin/env python3
"""Summarize FastConformer raw-vs-noisereduce ASR comparison."""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_SHEET = CATALOG / "stop_go_noisereduce_asr_comparison_20260614" / "raw_vs_noisereduce_asr_sheet.tsv"
DEFAULT_RESULTS = CATALOG / "stop_go_noisereduce_asr_comparison_20260614" / "fastconformer_raw_vs_noisereduce.jsonl"
DEFAULT_RUN_SUMMARY = CATALOG / "stop_go_noisereduce_asr_comparison_20260614" / "fastconformer_raw_vs_noisereduce.json"
DEFAULT_OUT_JSON = CATALOG / "stop_go_noisereduce_asr_comparison_summary_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "stop_go_noisereduce_asr_comparison_summary_20260614.tsv"
DEFAULT_OUT_MD = CATALOG / "stop_go_noisereduce_asr_comparison_summary_20260614.md"


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def fnum(value: Any) -> float:
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def h(value: float) -> float:
    return round(value, 6)


def table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def decision(raw_cer: float, enhanced_cer: float) -> str:
    delta = enhanced_cer - raw_cer
    if delta <= -0.02:
        return "enhanced_asr_better"
    if delta >= 0.02:
        return "raw_asr_better"
    return "asr_tie"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sheet", type=Path, default=DEFAULT_SHEET)
    parser.add_argument("--results", type=Path, default=DEFAULT_RESULTS)
    parser.add_argument("--run-summary", type=Path, default=DEFAULT_RUN_SUMMARY)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    sheet_rows = read_tsv(args.sheet)
    result_rows = read_jsonl(args.results)
    run_summary = read_json(args.run_summary)
    sheet_by_id = {row["id"]: row for row in sheet_rows}
    result_by_id = {row["id"]: row for row in result_rows}
    source_ids = sorted({row["source_id"] for row in sheet_rows}, key=lambda value: int(next(r["queue_rank"] for r in sheet_rows if r["source_id"] == value)))
    pair_rows: list[dict[str, Any]] = []
    decision_counts: Counter[str] = Counter()
    decision_hours: Counter[str] = Counter()
    missing_pairs = 0
    for source_id in source_ids:
        raw_id = f"{source_id}::raw"
        enh_id = f"{source_id}::noisereduce"
        raw = result_by_id.get(raw_id)
        enh = result_by_id.get(enh_id)
        sheet = sheet_by_id.get(raw_id) or sheet_by_id.get(enh_id) or {}
        if raw is None or enh is None:
            missing_pairs += 1
            continue
        raw_cer = fnum(raw["cer"])
        enh_cer = fnum(enh["cer"])
        dec = decision(raw_cer, enh_cer)
        represented_hours = fnum(sheet.get("represented_duration_hours"))
        out = {
            "source_id": source_id,
            "queue_rank": sheet.get("queue_rank", ""),
            "risk_bucket": sheet.get("risk_bucket", ""),
            "represented_duration_hours": sheet.get("represented_duration_hours", ""),
            "raw_cer": raw_cer,
            "noisereduce_cer": enh_cer,
            "cer_delta_noisereduce_minus_raw": round(enh_cer - raw_cer, 6),
            "decision": dec,
            "raw_bucket": raw.get("bucket", ""),
            "noisereduce_bucket": enh.get("bucket", ""),
            "text": sheet.get("text", ""),
            "raw_asr_text": raw.get("asr_text", ""),
            "noisereduce_asr_text": enh.get("asr_text", ""),
        }
        pair_rows.append(out)
        decision_counts[dec] += 1
        decision_hours[dec] += represented_hours

    fields = [
        "source_id",
        "queue_rank",
        "risk_bucket",
        "represented_duration_hours",
        "raw_cer",
        "noisereduce_cer",
        "cer_delta_noisereduce_minus_raw",
        "decision",
        "raw_bucket",
        "noisereduce_bucket",
        "text",
        "raw_asr_text",
        "noisereduce_asr_text",
    ]
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(pair_rows)

    total_hours = sum(fnum(row["represented_duration_hours"]) for row in pair_rows)
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_asr_comparison_not_acceptance",
        "sheet": str(args.sheet),
        "results": str(args.results),
        "run_summary": str(args.run_summary),
        "run_status": run_summary.get("status", ""),
        "comparison_rows": len(result_rows),
        "candidate_pairs": len(pair_rows),
        "missing_pairs": missing_pairs,
        "represented_hours": h(total_hours),
        "decision_counts": dict(decision_counts),
        "decision_hours": {key: h(value) for key, value in sorted(decision_hours.items())},
        "enhanced_asr_better_rows": decision_counts["enhanced_asr_better"],
        "enhanced_asr_better_hours": h(decision_hours["enhanced_asr_better"]),
        "raw_asr_better_rows": decision_counts["raw_asr_better"],
        "raw_asr_better_hours": h(decision_hours["raw_asr_better"]),
        "asr_tie_rows": decision_counts["asr_tie"],
        "asr_tie_hours": h(decision_hours["asr_tie"]),
        "out_tsv": str(args.out_tsv),
        "counted_clean_hours": 0.0,
        "policy": "ASR comparison is routing evidence only. Enhanced rows still need artifact, speaker, and final acceptance gates before TTS-base use.",
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md = [
        "# Stop/go noisereduce ASR comparison summary",
        "",
        f"Generated: `{summary['generated_at']}`",
        "",
        f"Status: **{summary['status']}**. Pairs: **{summary['candidate_pairs']}** / **{summary['represented_hours']}h**. Enhanced ASR better: **{summary['enhanced_asr_better_rows']}** rows / **{summary['enhanced_asr_better_hours']}h**. Raw ASR better: **{summary['raw_asr_better_rows']}** rows / **{summary['raw_asr_better_hours']}h**. Tie: **{summary['asr_tie_rows']}** rows / **{summary['asr_tie_hours']}h**.",
        "",
        *table(
            ["Decision", "Rows", "Hours"],
            [[key, decision_counts[key], summary["decision_hours"][key]] for key in sorted(decision_counts)],
        ),
        "",
        f"Rows TSV: `{args.out_tsv}`",
        "",
        "Policy: " + summary["policy"],
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_tsv)
    print(args.out_md)


if __name__ == "__main__":
    main()
