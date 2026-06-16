#!/usr/bin/env python3
"""Backfill missing snr_proxy_db values for the existing low-risk TTS sheet."""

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
DEFAULT_IN_SHEET = (
    CATALOG
    / "low_risk_focused_review_packs_20260614"
    / "tts_existing_random_low_risk_subset"
    / "review_sheet.tsv"
)
DEFAULT_MANIFEST = CATALOG / "tts_existing_low_risk_missing_snr_manifest_20260614.jsonl"
DEFAULT_BASIC_SCORES = CATALOG / "tts_existing_low_risk_missing_snr_basic_scores_20260614.jsonl"
DEFAULT_OUT_SHEET = (
    CATALOG
    / "low_risk_focused_review_packs_20260614"
    / "tts_existing_random_low_risk_subset"
    / "review_sheet.snr_backfilled.tsv"
)
DEFAULT_OUT_JSON = CATALOG / "tts_existing_low_risk_snr_backfill_20260614.json"
DEFAULT_OUT_MD = CATALOG / "tts_existing_low_risk_snr_backfill_20260614.md"


def read_tsv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        return list(reader.fieldnames or []), list(reader)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not path.exists():
        return rows
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def row_id(row: dict[str, str]) -> str:
    return str(row.get("id") or row.get("source_row_id") or row.get("review_index") or "")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--in-sheet", type=Path, default=DEFAULT_IN_SHEET)
    parser.add_argument("--basic-scores", type=Path, default=DEFAULT_BASIC_SCORES)
    parser.add_argument("--out-manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--out-sheet", type=Path, default=DEFAULT_OUT_SHEET)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    fields, rows = read_tsv(args.in_sheet)
    missing_rows = [
        row
        for row in rows
        if not str(row.get("snr_proxy_db") or "").strip()
        and str(row.get("audio_file") or row.get("local_audio_file") or "").strip()
    ]
    args.out_manifest.parent.mkdir(parents=True, exist_ok=True)
    with args.out_manifest.open("w", encoding="utf-8") as f:
        for row in missing_rows:
            audio_path = str(row.get("audio_file") or row.get("local_audio_file") or "")
            out = {
                "id": row_id(row),
                "video_id": row.get("video_id", ""),
                "audio_filepath": audio_path,
                "duration_sec": row.get("duration_sec", ""),
                "text": row.get("text", ""),
            }
            f.write(json.dumps(out, ensure_ascii=False) + "\n")

    scores = read_jsonl(args.basic_scores)
    scores_by_id = {str(row.get("id") or ""): row for row in scores}
    counts: Counter[str] = Counter(str(row.get("status") or "") for row in scores)
    backfilled = 0
    unresolved = 0
    unavailable_no_silent_frames = 0
    output_rows: list[dict[str, str]] = []
    for row in rows:
        out = dict(row)
        out.setdefault("snr_proxy_status", "")
        if not str(out.get("snr_proxy_db") or "").strip():
            score = scores_by_id.get(row_id(out))
            value = "" if score is None else str(score.get("snr_proxy_db") or "").strip()
            if value:
                out["snr_proxy_db"] = value
                out["snr_proxy_status"] = "backfilled"
                backfilled += 1
            elif score is not None and score.get("status") == "ok" and score.get("snr_proxy_db") == "":
                out["snr_proxy_status"] = "unavailable_no_silent_frames"
                unavailable_no_silent_frames += 1
            elif str(out.get("audio_file") or out.get("local_audio_file") or "").strip():
                out["snr_proxy_status"] = "unresolved"
                unresolved += 1
        elif not out.get("snr_proxy_status"):
            out["snr_proxy_status"] = "present"
        output_rows.append(out)

    if "snr_proxy_db" not in fields:
        fields.append("snr_proxy_db")
    if "snr_proxy_status" not in fields:
        fields.append("snr_proxy_status")
    args.out_sheet.parent.mkdir(parents=True, exist_ok=True)
    with args.out_sheet.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(output_rows)

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ok" if unresolved == 0 and len(scores) >= len(missing_rows) else "scores_pending_or_partial",
        "input_sheet": str(args.in_sheet),
        "out_manifest": str(args.out_manifest),
        "basic_scores": str(args.basic_scores),
        "out_sheet": str(args.out_sheet),
        "rows": len(rows),
        "missing_snr_rows_in_input": len(missing_rows),
        "basic_score_rows": len(scores),
        "basic_score_status_counts": dict(counts),
        "backfilled_snr_rows": backfilled,
        "snr_unavailable_no_silent_frames_rows": unavailable_no_silent_frames,
        "unresolved_snr_rows": unresolved,
        "policy": "Backfills only missing snr_proxy_db for machine-triage consistency. It does not change final clean-hour acceptance.",
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md = [
        "# TTS existing low-risk SNR backfill",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        f"Status: **{summary['status']}**. Input missing SNR rows: **{summary['missing_snr_rows_in_input']}**. Basic score rows: **{summary['basic_score_rows']}**. Backfilled: **{summary['backfilled_snr_rows']}**. SNR unavailable/no silent frames: **{summary['snr_unavailable_no_silent_frames_rows']}**. Unresolved: **{summary['unresolved_snr_rows']}**.",
        "",
        f"Manifest: `{summary['out_manifest']}`",
        f"Output sheet: `{summary['out_sheet']}`",
        "",
        f"Policy: {summary['policy']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)
    print(args.out_manifest)
    print(args.out_sheet)


if __name__ == "__main__":
    main()
