#!/usr/bin/env python3
"""Merge production audio scores into the TTS low-risk backfill review sheet."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_REVIEW_SHEET = (
    CATALOG / "low_risk_backfill_review_packs_20260614" / "tts_low_risk_backfill" / "review_sheet.tsv"
)
DEFAULT_BASIC = CATALOG / "tts_low_risk_backfill_audio_basic_scores_20260614.jsonl"
DEFAULT_EVENTS = CATALOG / "tts_low_risk_backfill_audio_event_scores_20260614.jsonl"
DEFAULT_OUT_TSV = (
    CATALOG
    / "low_risk_backfill_review_packs_20260614"
    / "tts_low_risk_backfill"
    / "review_sheet.machine_audio_scored.tsv"
)
DEFAULT_OUT_JSON = CATALOG / "tts_low_risk_backfill_machine_audio_score_merge_20260614.json"
DEFAULT_OUT_MD = CATALOG / "tts_low_risk_backfill_machine_audio_score_merge_20260614.md"
MERGE_FIELDS = [
    "music_score",
    "noise_score",
    "speech_event_score",
    "snr_proxy_db",
    "rms_dbfs",
    "peak_dbfs",
    "audio_event_model",
    "audio_event_top_labels",
    "audio_basic_status",
    "audio_event_status",
]


def read_tsv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        return list(reader.fieldnames or []), list(reader)


def read_jsonl_by_id(path: Path) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            row = json.loads(line)
            row_id = str(row.get("id") or "")
            if row_id:
                out[row_id] = row
    return out


def write_tsv(path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def line_table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def fmt(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return str(value)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--review-sheet", type=Path, default=DEFAULT_REVIEW_SHEET)
    parser.add_argument("--basic-jsonl", type=Path, default=DEFAULT_BASIC)
    parser.add_argument("--events-jsonl", type=Path, default=DEFAULT_EVENTS)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    fields, rows = read_tsv(args.review_sheet)
    basic_by_id = read_jsonl_by_id(args.basic_jsonl)
    event_by_id = read_jsonl_by_id(args.events_jsonl)
    out_fields = list(fields)
    for field in MERGE_FIELDS:
        if field not in out_fields:
            out_fields.append(field)

    merged_rows: list[dict[str, str]] = []
    missing_basic = 0
    missing_events = 0
    audio_clean_pass_rows = 0
    for row in rows:
        out = dict(row)
        row_id = str(row.get("id") or "")
        basic = basic_by_id.get(row_id)
        events = event_by_id.get(row_id)
        if basic is None:
            missing_basic += 1
        else:
            out["audio_basic_status"] = fmt(basic.get("status"))
            out["snr_proxy_db"] = fmt(basic.get("snr_proxy_db"))
            out["rms_dbfs"] = fmt(basic.get("rms_dbfs"))
            out["peak_dbfs"] = fmt(basic.get("peak_dbfs"))
        if events is None:
            missing_events += 1
        else:
            out["audio_event_status"] = fmt(events.get("status"))
            out["audio_event_model"] = fmt(events.get("audio_event_model"))
            out["music_score"] = fmt(events.get("music_score"))
            out["noise_score"] = fmt(events.get("noise_score"))
            out["speech_event_score"] = fmt(events.get("speech_event_score"))
            out["audio_event_top_labels"] = fmt(events.get("audio_event_top_labels"))
        try:
            music = float(out.get("music_score") or "nan")
            noise = float(out.get("noise_score") or "nan")
            speech = float(out.get("speech_event_score") or "nan")
            rms = float(out.get("rms_dbfs") or "nan")
            peak = float(out.get("peak_dbfs") or "nan")
            if music <= 0.03 and noise <= 0.03 and speech >= 0.65 and -38.0 <= rms <= -8.0 and peak <= -0.5:
                audio_clean_pass_rows += 1
        except ValueError:
            pass
        merged_rows.append(out)

    write_tsv(args.out_tsv, out_fields, merged_rows)
    status = "ok" if missing_basic == 0 and missing_events == 0 else "missing_scores"
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": status,
        "rows": len(rows),
        "missing_basic_rows": missing_basic,
        "missing_event_rows": missing_events,
        "audio_clean_pass_rows_under_prefill_threshold": audio_clean_pass_rows,
        "audio_clean_exception_rows_under_prefill_threshold": len(rows) - audio_clean_pass_rows,
        "review_sheet": str(args.review_sheet),
        "basic_jsonl": str(args.basic_jsonl),
        "events_jsonl": str(args.events_jsonl),
        "out_tsv": str(args.out_tsv),
        "policy": "Scored sheet is a derived review input. Original review sheet is preserved.",
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md = [
        "# TTS low-risk backfill machine audio score merge",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        f"Status: **{summary['status']}**. Rows: **{summary['rows']}**. Missing basic rows: **{summary['missing_basic_rows']}**. Missing event rows: **{summary['missing_event_rows']}**.",
        f"Audio-clean pass under current prefill threshold: **{summary['audio_clean_pass_rows_under_prefill_threshold']}**. Exceptions: **{summary['audio_clean_exception_rows_under_prefill_threshold']}**.",
        "",
        *line_table(
            ["Artifact", "Path"],
            [
                ["Scored sheet", summary["out_tsv"]],
                ["Basic scores", summary["basic_jsonl"]],
                ["AST event scores", summary["events_jsonl"]],
            ],
        ),
        "",
        f"Policy: {summary['policy']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)
    print(args.out_tsv)


if __name__ == "__main__":
    main()
