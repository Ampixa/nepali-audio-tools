#!/usr/bin/env python3
"""Summarize machine acoustic evidence for the low-risk TTS review rows."""

from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_PREFILL = CATALOG / "asr_assisted_machine_label_prefill_20260614.tsv"
DEFAULT_OUT_JSON = CATALOG / "low_risk_machine_audio_evidence_20260614.json"
DEFAULT_OUT_MD = CATALOG / "low_risk_machine_audio_evidence_20260614.md"
DEFAULT_OUT_TSV = CATALOG / "low_risk_machine_audio_evidence_20260614.tsv"
DEFAULT_SHEETS = [
    CATALOG / "low_risk_focused_review_packs_20260614" / "tts_existing_random_low_risk_subset" / "review_sheet.snr_backfilled.tsv",
    CATALOG / "low_risk_backfill_review_packs_20260614" / "tts_low_risk_backfill" / "review_sheet.machine_audio_scored.tsv",
    CATALOG / "low_risk_focused_review_packs_20260614" / "indicvoices_existing_strict_low_risk_subset" / "review_sheet.tsv",
    CATALOG / "low_risk_backfill_review_packs_20260614" / "indicvoices_low_risk_backfill" / "review_sheet.tsv",
]
AUDIO_METRIC_FIELDS = [
    "music_score",
    "noise_score",
    "speech_event_score",
    "snr_proxy_db",
    "rms_dbfs",
    "peak_dbfs",
    "snr",
    "duration",
    "duration_sec",
]
YOUTUBE_METRIC_FIELDS = [
    "music_score",
    "noise_score",
    "speech_event_score",
    "snr_proxy_db",
    "rms_dbfs",
    "peak_dbfs",
    "duration_sec",
]
INDIC_METRIC_FIELDS = ["snr", "duration"]


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def fnum(row: dict[str, str], field: str) -> float | None:
    value = str(row.get(field) or "").strip()
    if not value:
        return None
    match = re.search(r"-?\d+(?:\.\d+)?", value)
    return float(match.group(0)) if match else None


def pack_name(path: Path) -> str:
    return path.parent.name


def row_key(pack: str, row: dict[str, str], row_index: int) -> tuple[str, str, str]:
    return (pack, str(row.get("id") or row.get("source_row_id") or ""), str(row_index))


def metric_presence(row: dict[str, str], fields: list[str]) -> dict[str, bool]:
    present = {field: bool(str(row.get(field) or "").strip()) for field in fields}
    if "snr_proxy_db" in present and row.get("snr_proxy_status") == "unavailable_no_silent_frames":
        present["snr_proxy_db"] = True
    return present


def youtube_audio_bucket(row: dict[str, str]) -> tuple[str, str]:
    music = fnum(row, "music_score")
    noise = fnum(row, "noise_score")
    speech = fnum(row, "speech_event_score")
    peak = fnum(row, "peak_dbfs")
    rms = fnum(row, "rms_dbfs")
    if all(value is not None for value in [music, noise, speech, peak, rms]):
        if music <= 0.03 and noise <= 0.03 and speech >= 0.65 and -38.0 <= rms <= -8.0 and peak <= -0.5:
            return "machine_audio_clean_pass", "music<=0.03 noise<=0.03 speech>=0.65 -38<=rms<=-8 peak<=-0.5"
        return "human_audio_clean_exception", "youtube acoustic metrics are present but outside low-risk pass threshold"
    return "human_audio_clean_exception", "youtube acoustic event/level metrics missing"


def indic_audio_bucket(row: dict[str, str]) -> tuple[str, str]:
    snr = fnum(row, "snr")
    duration = fnum(row, "duration")
    if snr is not None and duration is not None and snr >= 30.0 and 1.0 <= duration <= 15.0:
        return "machine_audio_clean_pass", "snr>=30 duration 1-15s"
    return "human_audio_clean_exception", "indicvoices SNR/duration outside pass threshold or missing"


def line_table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--prefill", type=Path, default=DEFAULT_PREFILL)
    parser.add_argument("--sheet", action="append", type=Path, default=[])
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    prefill_rows = read_tsv(args.prefill)
    prefill_by_key = {
        (row["pack"], row["id"], row["row_index"]): row
        for row in prefill_rows
    }

    rows: list[dict[str, str]] = []
    missing_prefill_rows = 0
    sheets = args.sheet or DEFAULT_SHEETS
    for sheet in sheets:
        pack = pack_name(sheet)
        for idx, source in enumerate(read_tsv(sheet), start=1):
            key = row_key(pack, source, idx)
            prefill = prefill_by_key.get(key)
            if prefill is None:
                missing_prefill_rows += 1
                continue
            is_indic = pack.startswith("indicvoices")
            applicable_fields = INDIC_METRIC_FIELDS if is_indic else YOUTUBE_METRIC_FIELDS
            bucket, reason = indic_audio_bucket(source) if is_indic else youtube_audio_bucket(source)
            present = metric_presence(source, applicable_fields)
            row = {
                "pack": pack,
                "row_index": str(idx),
                "id": key[1],
                "audio_bucket": bucket,
                "audio_reason": reason,
                "prefill_label_audio_clean": prefill.get("label_audio_clean", ""),
                "prefill_label_audio_clean_reason": prefill.get("label_audio_clean_reason", ""),
                "human_required_fields": prefill.get("human_required_fields", ""),
                "metric_family": "indicvoices_snr_duration" if is_indic else "youtube_event_level",
                "metrics_present_count": str(sum(present.values())),
                "metrics_missing": ",".join(field for field, ok in present.items() if not ok),
                "music_score": source.get("music_score", ""),
                "noise_score": source.get("noise_score", ""),
                "speech_event_score": source.get("speech_event_score", ""),
                "snr_proxy_db": source.get("snr_proxy_db", ""),
                "snr_proxy_status": source.get("snr_proxy_status", ""),
                "rms_dbfs": source.get("rms_dbfs", ""),
                "peak_dbfs": source.get("peak_dbfs", ""),
                "snr": source.get("snr", ""),
                "duration": source.get("duration") or source.get("duration_sec", ""),
                "audio_file": source.get("audio_file", ""),
            }
            rows.append(row)

    by_pack: dict[str, Counter[str]] = defaultdict(Counter)
    reason_counts: Counter[str] = Counter()
    missing_metric_counts: Counter[str] = Counter()
    for row in rows:
        pack = row["pack"]
        by_pack[pack]["rows"] += 1
        by_pack[pack][row["audio_bucket"]] += 1
        if row["prefill_label_audio_clean"] == "pass":
            by_pack[pack]["prefill_audio_clean_pass"] += 1
        else:
            by_pack[pack]["prefill_audio_clean_exception"] += 1
        reason_counts[row["prefill_label_audio_clean_reason"]] += 1
        for field in row["metrics_missing"].split(","):
            if field:
                missing_metric_counts[field] += 1

    holes = [
        "SNR proxies and event classifiers can miss subtle noise, room tone, music beds, clipping perception, and speaker overlap.",
        "Generated captions or ASR agreement stabilize text matching but do not prove acoustic cleanliness.",
    ]
    if missing_metric_counts.get("music_score") or missing_metric_counts.get("noise_score") or missing_metric_counts.get("speech_event_score"):
        holes.insert(
            0,
            "Some YouTube rows still lack AST event metrics, so their audio-clean label stays human exception unless metrics are backfilled.",
        )
    else:
        holes.insert(
            0,
            "YouTube backfill now has AST event and basic level metrics; remaining YouTube audio-clean exceptions are threshold-borderline rows, not missing-score rows.",
        )

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_machine_evidence_not_acceptance",
        "source_prefill": str(args.prefill),
        "rows": len(rows),
        "missing_prefill_rows": missing_prefill_rows,
        "machine_audio_clean_pass_rows": sum(row["audio_bucket"] == "machine_audio_clean_pass" for row in rows),
        "human_audio_clean_exception_rows": sum(row["audio_bucket"] != "machine_audio_clean_pass" for row in rows),
        "prefill_audio_clean_pass_rows": sum(row["prefill_label_audio_clean"] == "pass" for row in rows),
        "prefill_audio_clean_exception_rows": sum(row["prefill_label_audio_clean"] != "pass" for row in rows),
        "packs": [
            {
                "pack": pack,
                "rows": counts["rows"],
                "machine_audio_clean_pass_rows": counts["machine_audio_clean_pass"],
                "human_audio_clean_exception_rows": counts["human_audio_clean_exception"],
                "prefill_audio_clean_pass_rows": counts["prefill_audio_clean_pass"],
                "prefill_audio_clean_exception_rows": counts["prefill_audio_clean_exception"],
            }
            for pack, counts in sorted(by_pack.items())
        ],
        "audio_clean_reason_counts": dict(reason_counts),
        "missing_metric_counts": dict(missing_metric_counts),
        "out_tsv": str(args.out_tsv),
        "policy": "Machine evidence triages background-noise/audio-clean decisions only. It is not final TTS-base acceptance without exception labels, audit sampling, and package gates.",
        "holes": holes,
        "source_artifacts": {
            "prefill": str(args.prefill),
            "sheets": [str(path) for path in sheets],
        },
    }

    fields = [
        "pack",
        "row_index",
        "id",
        "audio_bucket",
        "audio_reason",
        "prefill_label_audio_clean",
        "prefill_label_audio_clean_reason",
        "human_required_fields",
        "metric_family",
        "metrics_present_count",
        "metrics_missing",
        "music_score",
        "noise_score",
        "speech_event_score",
        "snr_proxy_db",
        "snr_proxy_status",
        "rms_dbfs",
        "peak_dbfs",
        "snr",
        "duration",
        "audio_file",
    ]
    args.out_tsv.parent.mkdir(parents=True, exist_ok=True)
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Low-risk machine audio evidence",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        f"Status: **{summary['status']}**. Rows: **{summary['rows']}**. Machine audio-clean pass: **{summary['machine_audio_clean_pass_rows']}**. Human audio-clean exceptions: **{summary['human_audio_clean_exception_rows']}**.",
        f"Prefill audio-clean pass: **{summary['prefill_audio_clean_pass_rows']}**. Prefill audio-clean exceptions: **{summary['prefill_audio_clean_exception_rows']}**.",
        "",
        "## Packs",
        "",
        *line_table(
            ["Pack", "Rows", "Machine audio-clean pass", "Human audio-clean exceptions", "Prefill pass", "Prefill exceptions"],
            [
                [
                    row["pack"],
                    row["rows"],
                    row["machine_audio_clean_pass_rows"],
                    row["human_audio_clean_exception_rows"],
                    row["prefill_audio_clean_pass_rows"],
                    row["prefill_audio_clean_exception_rows"],
                ]
                for row in summary["packs"]
            ],
        ),
        "",
        "## Audio-Clean Reasons",
        "",
        *line_table(["Reason", "Rows"], [[key, value] for key, value in sorted(reason_counts.items())]),
        "",
        "## Missing Metrics",
        "",
        *line_table(["Metric", "Rows missing"], [[key, value] for key, value in sorted(missing_metric_counts.items())]),
        "",
        "## Holes",
        "",
        *(f"- {hole}" for hole in summary["holes"]),
        "",
        f"Evidence TSV: `{summary['out_tsv']}`",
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
