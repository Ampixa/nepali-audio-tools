#!/usr/bin/env python3
"""Summarize automated background-noise/audio-quality coverage in represented hours."""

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
DEFAULT_AUDIO_EVIDENCE = CATALOG / "low_risk_machine_audio_evidence_20260614.tsv"
DEFAULT_HOUR_PREVIEW = CATALOG / "asr_assisted_hour_accounting_preview_20260614.tsv"
DEFAULT_OUT_JSON = CATALOG / "background_noise_automation_coverage_20260614.json"
DEFAULT_OUT_MD = CATALOG / "background_noise_automation_coverage_20260614.md"
DEFAULT_OUT_TSV = CATALOG / "background_noise_automation_coverage_20260614.tsv"


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def key(row: dict[str, str]) -> tuple[str, str, str]:
    return (str(row.get("pack") or ""), str(row.get("row_index") or ""), str(row.get("id") or ""))


def fnum(row: dict[str, str], field: str) -> float:
    value = str(row.get(field) or "").strip()
    return float(value) if value else 0.0


def hours(value: float) -> float:
    return round(value, 6)


def pct(part: float, total: float) -> float:
    return round((part / total) * 100.0, 3) if total else 0.0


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
    parser.add_argument("--audio-evidence", type=Path, default=DEFAULT_AUDIO_EVIDENCE)
    parser.add_argument("--hour-preview", type=Path, default=DEFAULT_HOUR_PREVIEW)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    audio_rows = read_tsv(args.audio_evidence)
    hour_rows = read_tsv(args.hour_preview)
    hour_by_key = {key(row): row for row in hour_rows}

    rows: list[dict[str, str]] = []
    missing_hour_rows = 0
    represented_total = 0.0
    represented_machine_pass = 0.0
    represented_exception = 0.0
    represented_missing_metrics = 0.0
    represented_threshold_exception = 0.0
    represented_audio_label_exception = 0.0
    represented_asr_fail = 0.0
    rows_by_bucket = Counter()
    hours_by_pack: dict[str, Counter[str]] = defaultdict(Counter)
    hours_by_reason = Counter()
    missing_metric_counts = Counter()
    represented_missing_metric_hours = Counter()

    for audio in audio_rows:
        joined = hour_by_key.get(key(audio))
        if joined is None:
            missing_hour_rows += 1
            represented_hours = 0.0
            hour_bucket = ""
            asr_bucket = ""
            needs_audio_clean = ""
        else:
            represented_hours = fnum(joined, "represented_duration_hours")
            hour_bucket = joined.get("bucket", "")
            asr_bucket = joined.get("asr_bucket", "")
            needs_audio_clean = joined.get("needs_audio_clean", "")

        represented_total += represented_hours
        pack = audio["pack"]
        audio_bucket = audio["audio_bucket"]
        reason = audio["audio_reason"]
        missing_metrics = [field for field in audio.get("metrics_missing", "").split(",") if field]
        metric_gap = bool(missing_metrics)
        if audio_bucket == "machine_audio_clean_pass":
            represented_machine_pass += represented_hours
        else:
            represented_exception += represented_hours
            if metric_gap:
                represented_missing_metrics += represented_hours
            else:
                represented_threshold_exception += represented_hours
        if needs_audio_clean == "True":
            represented_audio_label_exception += represented_hours
        if asr_bucket == "machine_fail_text_mismatch":
            represented_asr_fail += represented_hours

        rows_by_bucket[audio_bucket] += 1
        hours_by_pack[pack]["represented_hours"] += represented_hours
        hours_by_pack[pack][audio_bucket] += represented_hours
        hours_by_reason[reason] += represented_hours
        for field in missing_metrics:
            missing_metric_counts[field] += 1
            represented_missing_metric_hours[field] += represented_hours

        rows.append(
            {
                "pack": pack,
                "row_index": audio["row_index"],
                "id": audio["id"],
                "represented_duration_hours": f"{represented_hours:.9f}",
                "audio_bucket": audio_bucket,
                "audio_reason": reason,
                "metric_family": audio.get("metric_family", ""),
                "metrics_missing": audio.get("metrics_missing", ""),
                "hour_bucket": hour_bucket,
                "needs_audio_clean": needs_audio_clean,
                "asr_bucket": asr_bucket,
            }
        )

    source_metric_families = sorted({row.get("metric_family", "") for row in audio_rows if row.get("metric_family")})
    automation_tools = [
        {
            "name": "nepal-asr basic audio scorer",
            "purpose": "level, clipping/silence, speech-ratio, and SNR-proxy checks",
            "script": "/Users/cdjk/github/llm/nepal-asr/scripts/score_audio_basic.py",
            "used_for": "background-noise/audio-clean triage",
        },
        {
            "name": "nepal-asr AST event scorer",
            "purpose": "music/noise/speech event-probability checks",
            "script": "/Users/cdjk/github/llm/nepal-asr/scripts/score_audio_events_ast.py",
            "used_for": "background-noise/audio-clean triage",
        },
        {
            "name": "FastConformer ASR text-match checker",
            "purpose": "caption/transcript agreement by CER bucket",
            "model": "voidash/nepali-fastconformer-hybrid-asr",
            "space": "voidash/nepali-fastconformer-demo",
            "hf_public_check": "public voidash model/space found; public ampixa FastConformer search returned 0 models",
            "used_for": "text-match triage only, not audio-clean acceptance",
        },
    ]
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_automation_coverage_not_acceptance",
        "rows": len(rows),
        "missing_hour_rows": missing_hour_rows,
        "represented_candidate_hours": hours(represented_total),
        "machine_audio_clean_pass_rows": rows_by_bucket["machine_audio_clean_pass"],
        "machine_audio_clean_pass_represented_hours": hours(represented_machine_pass),
        "machine_audio_clean_pass_represented_pct": pct(represented_machine_pass, represented_total),
        "human_audio_clean_exception_rows": rows_by_bucket["human_audio_clean_exception"],
        "human_audio_clean_exception_represented_hours": hours(represented_exception),
        "human_audio_clean_exception_represented_pct": pct(represented_exception, represented_total),
        "audio_label_exception_represented_hours": hours(represented_audio_label_exception),
        "metric_gap_rows": sum(1 for row in rows if row["metrics_missing"]),
        "metric_gap_represented_hours": hours(represented_missing_metrics),
        "threshold_exception_represented_hours": hours(represented_threshold_exception),
        "asr_fail_represented_hours": hours(represented_asr_fail),
        "source_metric_families": source_metric_families,
        "automation_tools": automation_tools,
        "hf_fastconformer_provenance": {
            "public_model": "voidash/nepali-fastconformer-hybrid-asr",
            "public_model_pipeline_tag": "automatic-speech-recognition",
            "public_model_library": "nemo",
            "public_model_license": "apache-2.0",
            "public_model_sha_checked": "eb8022f943035f86b4e39d50174567e8bc6351ad",
            "public_space": "voidash/nepali-fastconformer-demo",
            "public_space_runtime_checked": "RUNNING",
            "public_space_hardware_checked": "cpu-basic",
            "ampixa_public_fastconformer_models_checked": 0,
            "checked_at_policy": "HF provenance was checked against the public HF API on 2026-06-14; rerun the check if switching ASR providers.",
        },
        "missing_metric_counts": dict(missing_metric_counts),
        "represented_missing_metric_hours": {
            field: hours(value) for field, value in sorted(represented_missing_metric_hours.items())
        },
        "packs": [
            {
                "pack": pack,
                "represented_hours": hours(counts["represented_hours"]),
                "machine_audio_clean_pass_represented_hours": hours(counts["machine_audio_clean_pass"]),
                "human_audio_clean_exception_represented_hours": hours(counts["human_audio_clean_exception"]),
            }
            for pack, counts in sorted(hours_by_pack.items())
        ],
        "audio_reason_represented_hours": {reason: hours(value) for reason, value in sorted(hours_by_reason.items())},
        "out_tsv": str(args.out_tsv),
        "policy": "Automation coverage only. Machine audio-clean pass can prefill review fields, but clean TTS-base hours are not counted until exception labels, audit sampling, license/policy, packaging, and final acceptance gates pass.",
        "holes": [
            "AST event scores, SNR proxies, and level checks are proxies; they can miss subtle steady noise, room tone, low music beds, clipping perception, and speaker overlap.",
            "ASR or generated-caption agreement helps text matching but does not prove the waveform is clean enough for TTS training.",
            "Rows outside strict thresholds are not automatically rejected here; they stay human-audio-clean exceptions unless a separate acceptance policy is approved.",
        ],
        "source_artifacts": {
            "audio_evidence": str(args.audio_evidence),
            "hour_preview": str(args.hour_preview),
        },
    }

    fields = [
        "pack",
        "row_index",
        "id",
        "represented_duration_hours",
        "audio_bucket",
        "audio_reason",
        "metric_family",
        "metrics_missing",
        "hour_bucket",
        "needs_audio_clean",
        "asr_bucket",
    ]
    args.out_tsv.parent.mkdir(parents=True, exist_ok=True)
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Background-noise automation coverage",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        f"Status: **{summary['status']}**. Rows: **{summary['rows']}**. Represented candidate hours: **{summary['represented_candidate_hours']}**.",
        f"Machine audio-clean pass: **{summary['machine_audio_clean_pass_rows']}** rows / **{summary['machine_audio_clean_pass_represented_hours']}h** ({summary['machine_audio_clean_pass_represented_pct']}%).",
        f"Human audio-clean exceptions: **{summary['human_audio_clean_exception_rows']}** rows / **{summary['human_audio_clean_exception_represented_hours']}h** ({summary['human_audio_clean_exception_represented_pct']}%).",
        f"Metric-gap exposure: **{summary['metric_gap_represented_hours']}h** across **{summary['metric_gap_rows']}** rows. Threshold-exception exposure: **{summary['threshold_exception_represented_hours']}h**.",
        "",
        "## Pack Coverage",
        "",
        *line_table(
            ["Pack", "Represented h", "Machine audio-clean h", "Human audio exception h"],
            [
                [
                    row["pack"],
                    row["represented_hours"],
                    row["machine_audio_clean_pass_represented_hours"],
                    row["human_audio_clean_exception_represented_hours"],
                ]
                for row in summary["packs"]
            ],
        ),
        "",
        "## Missing Metrics",
        "",
        *line_table(
            ["Metric", "Rows", "Represented h"],
            [
                [metric, missing_metric_counts[metric], summary["represented_missing_metric_hours"].get(metric, 0)]
                for metric in sorted(missing_metric_counts)
            ]
            or [["none", 0, 0]],
        ),
        "",
        "## Automated Tools",
        "",
        *line_table(
            ["Tool", "Used for", "Purpose"],
            [[tool["name"], tool["used_for"], tool["purpose"]] for tool in automation_tools],
        ),
        "",
        "## FastConformer Provenance",
        "",
        *line_table(
            ["Check", "Value"],
            [
                ["public model", summary["hf_fastconformer_provenance"]["public_model"]],
                ["public model license", summary["hf_fastconformer_provenance"]["public_model_license"]],
                ["public space", summary["hf_fastconformer_provenance"]["public_space"]],
                ["ampixa public FastConformer models", summary["hf_fastconformer_provenance"]["ampixa_public_fastconformer_models_checked"]],
                ["policy", summary["hf_fastconformer_provenance"]["checked_at_policy"]],
            ],
        ),
        "",
        "## Holes",
        "",
        *[f"- {hole}" for hole in summary["holes"]],
        "",
        f"Coverage TSV: `{summary['out_tsv']}`",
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
