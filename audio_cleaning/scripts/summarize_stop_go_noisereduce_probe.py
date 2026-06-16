#!/usr/bin/env python3
"""Summarize k2 noisereduce outputs for stop/go promising rows."""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_ROWS = CATALOG / "stop_go_promising_enhancement_k2_outputs_20260614" / "noisereduce_probe_rows.tsv"
DEFAULT_REMOTE_SUMMARY = CATALOG / "stop_go_promising_enhancement_k2_outputs_20260614" / "noisereduce_probe_summary.json"
DEFAULT_PACKAGE = CATALOG / "stop_go_promising_enhancement_package_20260614.json"
DEFAULT_DEPLOY = CATALOG / "stop_go_promising_enhancement_k2_deploy_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "stop_go_noisereduce_probe_summary_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "stop_go_noisereduce_probe_summary_20260614.tsv"
DEFAULT_OUT_MD = CATALOG / "stop_go_noisereduce_probe_summary_20260614.md"


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def fnum(row: dict[str, str], field: str) -> float:
    value = str(row.get(field) or "").strip()
    return float(value) if value else 0.0


def h(value: float) -> float:
    return round(value, 6)


def pct(part: float, total: float) -> float:
    return round((part / total) * 100.0, 3) if total else 0.0


def classify(row: dict[str, str]) -> tuple[str, list[str]]:
    reasons: list[str] = []
    rms_delta = fnum(row, "rms_delta_db")
    silence_delta = fnum(row, "silence_delta")
    raw_clip = fnum(row, "raw_clipping_ratio")
    enhanced_clip = fnum(row, "enhanced_clipping_ratio")
    low_delta = fnum(row, "low_band_delta")
    noise_delta = fnum(row, "noise_floor_delta_db")

    if rms_delta < -7.0:
        reasons.append("speech_energy_drop_gt7db")
    if silence_delta > 0.12:
        reasons.append("silence_gap_increase_gt0.12")
    if enhanced_clip > raw_clip + 0.0001:
        reasons.append("clipping_increase")
    if low_delta <= -0.08:
        reasons.append("low_band_reduced")
    if noise_delta <= -3.0:
        reasons.append("cheap_probe_noise_floor_improved")

    artifact = any(reason in reasons for reason in ["speech_energy_drop_gt7db", "silence_gap_increase_gt0.12", "clipping_increase"])
    improvement = any(reason in reasons for reason in ["low_band_reduced", "cheap_probe_noise_floor_improved"])
    if artifact:
        return "noisereduce_artifact_risk_raw_preferred", reasons
    if improvement:
        return "noisereduce_candidate_needs_asr_artifact_check", reasons
    return "noisereduce_no_clear_gain_raw_preferred", reasons


def write_tsv(path: Path, rows: list[dict[str, Any]], fields: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fields})


def table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=Path, default=DEFAULT_ROWS)
    parser.add_argument("--remote-summary", type=Path, default=DEFAULT_REMOTE_SUMMARY)
    parser.add_argument("--package", type=Path, default=DEFAULT_PACKAGE)
    parser.add_argument("--deploy", type=Path, default=DEFAULT_DEPLOY)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    source_rows = read_tsv(args.rows)
    remote_summary = read_json(args.remote_summary)
    package = read_json(args.package)
    deploy = read_json(args.deploy)
    rows: list[dict[str, Any]] = []
    class_counts: Counter[str] = Counter()
    class_hours: Counter[str] = Counter()
    risk_counts: dict[str, Counter[str]] = defaultdict(Counter)
    reason_counts: Counter[str] = Counter()
    reason_hours: Counter[str] = Counter()
    for row in source_rows:
        classification, reasons = classify(row)
        represented_hours = fnum(row, "represented_duration_hours")
        out = dict(row)
        out["noisereduce_classification"] = classification
        out["noisereduce_reasons"] = ",".join(reasons)
        rows.append(out)
        class_counts[classification] += 1
        class_hours[classification] += represented_hours
        risk_counts[row.get("risk_bucket", "")][classification] += 1
        for reason in reasons:
            reason_counts[reason] += 1
            reason_hours[reason] += represented_hours

    candidate = "noisereduce_candidate_needs_asr_artifact_check"
    artifact = "noisereduce_artifact_risk_raw_preferred"
    no_gain = "noisereduce_no_clear_gain_raw_preferred"
    fields = list(rows[0].keys()) if rows else []
    write_tsv(args.out_tsv, rows, fields)
    total_hours = sum(fnum(row, "represented_duration_hours") for row in source_rows)
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_noisereduce_summary_not_acceptance",
        "rows": len(rows),
        "represented_hours": h(total_hours),
        "remote_run_status": remote_summary.get("status", ""),
        "deploy_status": deploy.get("status", ""),
        "package_status": package.get("status", ""),
        "candidate_rows": class_counts[candidate],
        "candidate_hours": h(class_hours[candidate]),
        "candidate_pct_rows": pct(class_counts[candidate], len(rows)),
        "candidate_pct_hours": pct(class_hours[candidate], total_hours),
        "artifact_risk_rows": class_counts[artifact],
        "artifact_risk_hours": h(class_hours[artifact]),
        "no_clear_gain_rows": class_counts[no_gain],
        "no_clear_gain_hours": h(class_hours[no_gain]),
        "raw_preferred_rows": class_counts[artifact] + class_counts[no_gain],
        "raw_preferred_hours": h(class_hours[artifact] + class_hours[no_gain]),
        "classification_counts": dict(class_counts),
        "classification_hours": {key: h(value) for key, value in sorted(class_hours.items())},
        "reason_counts": dict(reason_counts),
        "reason_hours": {key: h(value) for key, value in sorted(reason_hours.items())},
        "risk_bucket_classification_counts": {key: dict(value) for key, value in sorted(risk_counts.items())},
        "out_tsv": str(args.out_tsv),
        "counted_clean_hours": 0.0,
        "policy": (
            "Noisereduce output is diagnostic only. Candidate rows still need ASR/text agreement, artifact checks, "
            "speaker gates, and final policy before any TTS-base acceptance."
        ),
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md = [
        "# Stop/go noisereduce probe summary",
        "",
        f"Generated: `{summary['generated_at']}`",
        "",
        f"Status: **{summary['status']}**. Rows: **{summary['rows']}** / **{summary['represented_hours']}h**. Candidate for ASR/artifact follow-up: **{summary['candidate_rows']}** rows / **{summary['candidate_hours']}h**. Raw preferred: **{summary['raw_preferred_rows']}** rows / **{summary['raw_preferred_hours']}h**. Counted clean hours: **0.0h**.",
        "",
        *table(
            ["Classification", "Rows", "Hours"],
            [[key, class_counts[key], summary["classification_hours"][key]] for key in sorted(class_counts)],
        ),
        "",
        *table(
            ["Reason", "Rows", "Hours"],
            [[key, reason_counts[key], summary["reason_hours"][key]] for key in sorted(reason_counts)],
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
