#!/usr/bin/env python3
"""Summarize objective risk signals in the TTS listening master queue."""

from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from statistics import median
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_MASTER = CATALOG / "tts_listening_master_queue_20260613.tsv"
DEFAULT_OUT_JSON = CATALOG / "tts_listening_review_risk_summary_20260613.json"
DEFAULT_OUT_TSV = CATALOG / "tts_listening_review_risk_top_20260613.tsv"


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def number(row: dict[str, str], field: str) -> float | None:
    value = (row.get(field) or "").strip()
    if not value:
        return None
    try:
        return float(value)
    except ValueError:
        return None


def quantile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = round((len(ordered) - 1) * fraction)
    return round(ordered[index], 6)


def risk_for_row(row: dict[str, str]) -> dict[str, Any]:
    music = number(row, "music_score") or 0.0
    noise = number(row, "noise_score") or 0.0
    speech = number(row, "speech_event_score") or 0.0
    snr = number(row, "snr_proxy_db")
    duration = number(row, "duration_sec") or 0.0
    peak = number(row, "peak_dbfs")

    flags: list[str] = []
    if music >= 0.10:
        flags.append("high_music_score")
    if noise >= 0.08:
        flags.append("high_noise_score")
    if speech < 0.60:
        flags.append("low_speech_event_score")
    if snr is None:
        flags.append("missing_snr_proxy")
    elif snr < 20.0:
        flags.append("low_snr_proxy")
    if duration < 3.0:
        flags.append("short_segment")
    if peak is not None and peak >= -0.1:
        flags.append("near_or_at_peak")

    score = 0.0
    score += min(music / 0.12, 1.0) * 2.0
    score += min(noise / 0.18, 1.0) * 2.0
    score += max(0.0, (0.75 - speech) / 0.75) * 2.0
    score += 1.0 if snr is None else max(0.0, (25.0 - snr) / 25.0)
    score += max(0.0, (3.5 - duration) / 3.5) * 0.75
    score += 0.75 if peak is not None and peak >= -0.1 else 0.0

    return {
        "risk_score": round(score, 6),
        "risk_flags": ",".join(flags),
        "risk_flag_count": len(flags),
    }


def lane_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    def values(field: str) -> list[float]:
        out: list[float] = []
        for row in rows:
            value = number(row, field)
            if value is not None:
                out.append(value)
        return out

    risk_scores = [float(row["risk_score"]) for row in rows]
    flagged = [row for row in rows if row["risk_flags"]]
    return {
        "review_rows": len(rows),
        "unlabeled_rows": sum(
            1
            for row in rows
            if not any((row.get(field) or "").strip() for field in ["label_audio_clean", "label_text_match", "label_single_speaker"])
        ),
        "risk_score_median": round(median(risk_scores), 6) if risk_scores else 0.0,
        "risk_score_p90": quantile(risk_scores, 0.90),
        "flagged_rows": len(flagged),
        "high_music_rows": sum("high_music_score" in row["risk_flags"].split(",") for row in rows),
        "high_noise_rows": sum("high_noise_score" in row["risk_flags"].split(",") for row in rows),
        "low_speech_rows": sum("low_speech_event_score" in row["risk_flags"].split(",") for row in rows),
        "missing_snr_rows": sum("missing_snr_proxy" in row["risk_flags"].split(",") for row in rows),
        "low_snr_rows": sum("low_snr_proxy" in row["risk_flags"].split(",") for row in rows),
        "short_segment_rows": sum("short_segment" in row["risk_flags"].split(",") for row in rows),
        "near_or_at_peak_rows": sum("near_or_at_peak" in row["risk_flags"].split(",") for row in rows),
        "music_score_p90": quantile(values("music_score"), 0.90),
        "noise_score_p90": quantile(values("noise_score"), 0.90),
        "speech_event_score_p10": quantile(values("speech_event_score"), 0.10),
        "snr_proxy_db_p10": quantile(values("snr_proxy_db"), 0.10),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--master", type=Path, default=DEFAULT_MASTER)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    parser.add_argument("--top-n", type=int, default=80)
    args = parser.parse_args()

    rows = read_tsv(args.master)
    enriched: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item.update(risk_for_row(row))
        enriched.append(item)

    by_lane: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in enriched:
        by_lane[row.get("lane", "")].append(row)

    lane_summaries = []
    for lane, lane_rows in sorted(by_lane.items()):
        summary = lane_summary(lane_rows)
        summary["lane"] = lane
        summary["lane_verified_silver_hours"] = float(lane_rows[0].get("lane_verified_silver_hours") or 0.0)
        lane_summaries.append(summary)

    top_rows = sorted(
        enriched,
        key=lambda row: (-float(row["risk_score"]), -int(row["risk_flag_count"]), row.get("master_review_id", "")),
    )[: max(0, args.top_n)]

    fields = [
        "master_review_id",
        "lane",
        "source_review_index",
        "risk_score",
        "risk_flag_count",
        "risk_flags",
        "music_score",
        "noise_score",
        "speech_event_score",
        "snr_proxy_db",
        "duration_sec",
        "peak_dbfs",
        "local_audio_file",
        "source_url",
        "text",
    ]

    args.out_tsv.parent.mkdir(parents=True, exist_ok=True)
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows([{field: row.get(field, "") for field in fields} for row in top_rows])

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_master_tsv": str(args.master),
        "status": "triage_only_not_acceptance",
        "review_rows": len(enriched),
        "top_rows_tsv": str(args.out_tsv),
        "top_n": len(top_rows),
        "counted_clean_hours": 0.0,
        "thresholds": {
            "high_music_score": "music_score >= 0.10",
            "high_noise_score": "noise_score >= 0.08",
            "low_speech_event_score": "speech_event_score < 0.60",
            "low_snr_proxy": "snr_proxy_db < 20.0",
            "missing_snr_proxy": "snr_proxy_db empty",
            "short_segment": "duration_sec < 3.0",
            "near_or_at_peak": "peak_dbfs >= -0.1",
        },
        "overall": lane_summary(enriched),
        "lanes": lane_summaries,
        "highest_risk_rows": [
            {
                "master_review_id": row.get("master_review_id", ""),
                "lane": row.get("lane", ""),
                "risk_score": row["risk_score"],
                "risk_flags": row["risk_flags"],
                "local_audio_file": row.get("local_audio_file", ""),
                "source_url": row.get("source_url", ""),
            }
            for row in top_rows[:20]
        ],
        "counting_rule": "This is a review triage artifact only. It does not promote or reject any row; final TTS-base acceptance still requires listening labels, text-match labels, speaker labels, and packaging.",
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
