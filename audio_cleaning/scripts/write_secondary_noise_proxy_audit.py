#!/usr/bin/env python3
"""Compute secondary local noise proxies for low-risk review audio files."""

from __future__ import annotations

import argparse
import csv
import json
import math
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_AUDIO_EVIDENCE = CATALOG / "low_risk_machine_audio_evidence_20260614.tsv"
DEFAULT_HOUR_PREVIEW = CATALOG / "asr_assisted_hour_accounting_preview_20260614.tsv"
DEFAULT_OUT_JSON = CATALOG / "secondary_noise_proxy_audit_20260614.json"
DEFAULT_OUT_MD = CATALOG / "secondary_noise_proxy_audit_20260614.md"
DEFAULT_OUT_TSV = CATALOG / "secondary_noise_proxy_audit_20260614.tsv"


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def key(row: dict[str, str]) -> tuple[str, str, str]:
    return (str(row.get("pack") or ""), str(row.get("row_index") or ""), str(row.get("id") or ""))


def fnum(row: dict[str, str], field: str) -> float:
    value = str(row.get(field) or "").strip()
    return float(value) if value else 0.0


def dbfs(value: float) -> float:
    if value <= 1e-12:
        return -120.0
    return 20.0 * math.log10(value)


def h(value: float) -> float:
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


def load_audio(path: Path) -> tuple[np.ndarray, int]:
    data, sr = sf.read(path, dtype="float32", always_2d=False)
    if data.ndim > 1:
        data = data.mean(axis=1)
    return np.asarray(data, dtype=np.float32), int(sr)


def frame_rms(data: np.ndarray, frame: int, hop: int) -> np.ndarray:
    if len(data) < frame:
        if len(data) == 0:
            return np.asarray([0.0], dtype=np.float32)
        return np.asarray([float(np.sqrt(np.mean(np.square(data))))], dtype=np.float32)
    values = []
    for start in range(0, len(data) - frame + 1, hop):
        chunk = data[start : start + frame]
        values.append(float(np.sqrt(np.mean(np.square(chunk)))))
    return np.asarray(values or [0.0], dtype=np.float32)


def spectral_metrics(data: np.ndarray, sr: int, frame: int, hop: int) -> dict[str, float]:
    if len(data) < frame:
        pad = np.zeros(frame, dtype=np.float32)
        pad[: len(data)] = data
        frames = [pad]
    else:
        frames = [data[start : start + frame] for start in range(0, len(data) - frame + 1, hop)]
    if not frames:
        return {"spectral_flatness": 0.0, "low_band_ratio": 0.0, "high_band_ratio": 0.0, "zcr": 0.0}

    window = np.hanning(frame).astype(np.float32)
    freqs = np.fft.rfftfreq(frame, 1.0 / sr)
    low_mask = (freqs >= 20.0) & (freqs <= 300.0)
    high_mask = freqs >= min(6000.0, sr * 0.35)
    flatness_values = []
    low_values = []
    high_values = []
    zcr_values = []
    eps = 1e-12
    for chunk in frames:
        spec = np.abs(np.fft.rfft(chunk * window)) ** 2
        total = float(np.sum(spec) + eps)
        flatness_values.append(float(np.exp(np.mean(np.log(spec + eps))) / (np.mean(spec + eps))))
        low_values.append(float(np.sum(spec[low_mask]) / total) if np.any(low_mask) else 0.0)
        high_values.append(float(np.sum(spec[high_mask]) / total) if np.any(high_mask) else 0.0)
        signs = np.signbit(chunk)
        zcr_values.append(float(np.mean(signs[1:] != signs[:-1])) if len(chunk) > 1 else 0.0)
    return {
        "spectral_flatness": round(float(np.median(flatness_values)), 6),
        "low_band_ratio": round(float(np.median(low_values)), 6),
        "high_band_ratio": round(float(np.median(high_values)), 6),
        "zcr": round(float(np.median(zcr_values)), 6),
    }


def audio_metrics(path: Path) -> dict[str, Any]:
    data, sr = load_audio(path)
    abs_data = np.abs(data)
    duration = len(data) / float(sr) if sr else 0.0
    rms = float(np.sqrt(np.mean(np.square(data)))) if len(data) else 0.0
    peak = float(np.max(abs_data)) if len(data) else 0.0
    frame = max(512, int(round(sr * 0.032)))
    hop = max(256, int(round(sr * 0.016)))
    rms_frames = frame_rms(data, frame, hop)
    noise_floor = float(np.percentile(rms_frames, 10))
    speech_floor = float(np.percentile(rms_frames, 90))
    dynamic_range_db = dbfs(speech_floor) - dbfs(noise_floor)
    out = {
        "probe_duration_sec": round(duration, 4),
        "sample_rate": sr,
        "rms_dbfs": round(dbfs(rms), 3),
        "peak_dbfs": round(dbfs(peak), 3),
        "silence_ratio": round(float(np.mean(abs_data < 1e-4)) if len(data) else 1.0, 6),
        "clipping_ratio": round(float(np.mean(abs_data >= 0.999)) if len(data) else 0.0, 8),
        "noise_floor_dbfs_p10": round(dbfs(noise_floor), 3),
        "frame_dynamic_range_db_p90_p10": round(dynamic_range_db, 3),
    }
    out.update(spectral_metrics(data, sr, frame, hop))
    return out


def proxy_flags(metrics: dict[str, Any]) -> list[str]:
    flags = []
    if float(metrics["clipping_ratio"]) > 0.0001 or float(metrics["peak_dbfs"]) > -0.2:
        flags.append("clipping_or_near_full_scale")
    if float(metrics["silence_ratio"]) > 0.45:
        flags.append("high_silence_or_dropout")
    if float(metrics["noise_floor_dbfs_p10"]) > -42.0 and float(metrics["frame_dynamic_range_db_p90_p10"]) < 12.0:
        flags.append("steady_background_noise_proxy")
    if float(metrics["low_band_ratio"]) > 0.55:
        flags.append("low_frequency_rumble_proxy")
    if float(metrics["high_band_ratio"]) > 0.22 and float(metrics["spectral_flatness"]) > 0.08:
        flags.append("high_frequency_hiss_proxy")
    if float(metrics["rms_dbfs"]) < -38.0 or float(metrics["rms_dbfs"]) > -8.0:
        flags.append("level_outside_tts_proxy_band")
    return flags


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--audio-evidence", type=Path, default=DEFAULT_AUDIO_EVIDENCE)
    parser.add_argument("--hour-preview", type=Path, default=DEFAULT_HOUR_PREVIEW)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    audio_rows = read_tsv(args.audio_evidence)
    hour_by_key = {key(row): row for row in read_tsv(args.hour_preview)}
    rows: list[dict[str, str]] = []
    flag_counts: Counter[str] = Counter()
    flag_hours: Counter[str] = Counter()
    pack_counts: dict[str, Counter[str]] = defaultdict(Counter)
    represented_hours_total = 0.0
    flagged_represented_hours = 0.0
    machine_pass_flagged_hours = 0.0
    exception_flagged_hours = 0.0
    read_error_rows = 0

    for audio in audio_rows:
        joined = hour_by_key.get(key(audio), {})
        represented_hours = fnum(joined, "represented_duration_hours")
        represented_hours_total += represented_hours
        out = {
            "pack": audio["pack"],
            "row_index": audio["row_index"],
            "id": audio["id"],
            "represented_duration_hours": f"{represented_hours:.9f}",
            "audio_bucket": audio["audio_bucket"],
            "audio_reason": audio["audio_reason"],
            "metric_family": audio["metric_family"],
            "audio_file": audio["audio_file"],
        }
        try:
            metrics = audio_metrics(Path(audio["audio_file"]))
            flags = proxy_flags(metrics)
            out.update({field: str(value) for field, value in metrics.items()})
            out["secondary_noise_flags"] = ",".join(flags)
            out["secondary_noise_bucket"] = "secondary_proxy_flagged" if flags else "secondary_proxy_clear"
            out["read_error"] = ""
        except Exception as exc:
            flags = ["audio_read_error"]
            read_error_rows += 1
            out.update(
                {
                    "probe_duration_sec": "",
                    "sample_rate": "",
                    "rms_dbfs": "",
                    "peak_dbfs": "",
                    "silence_ratio": "",
                    "clipping_ratio": "",
                    "noise_floor_dbfs_p10": "",
                    "frame_dynamic_range_db_p90_p10": "",
                    "spectral_flatness": "",
                    "low_band_ratio": "",
                    "high_band_ratio": "",
                    "zcr": "",
                    "secondary_noise_flags": ",".join(flags),
                    "secondary_noise_bucket": "secondary_proxy_flagged",
                    "read_error": f"{type(exc).__name__}: {exc}",
                }
            )
        if flags:
            flagged_represented_hours += represented_hours
            if audio["audio_bucket"] == "machine_audio_clean_pass":
                machine_pass_flagged_hours += represented_hours
            else:
                exception_flagged_hours += represented_hours
        pack_counts[audio["pack"]]["rows"] += 1
        pack_counts[audio["pack"]][out["secondary_noise_bucket"]] += 1
        pack_counts[audio["pack"]]["represented_hours"] += represented_hours
        if flags:
            pack_counts[audio["pack"]]["flagged_represented_hours"] += represented_hours
        for flag in flags:
            flag_counts[flag] += 1
            flag_hours[flag] += represented_hours
        rows.append(out)

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_secondary_proxy_not_acceptance",
        "rows": len(rows),
        "read_error_rows": read_error_rows,
        "represented_candidate_hours": h(represented_hours_total),
        "secondary_proxy_flagged_rows": sum(row["secondary_noise_bucket"] == "secondary_proxy_flagged" for row in rows),
        "secondary_proxy_flagged_represented_hours": h(flagged_represented_hours),
        "secondary_proxy_flagged_represented_pct": pct(flagged_represented_hours, represented_hours_total),
        "machine_audio_clean_pass_flagged_represented_hours": h(machine_pass_flagged_hours),
        "human_audio_exception_flagged_represented_hours": h(exception_flagged_hours),
        "flag_counts": dict(flag_counts),
        "flag_represented_hours": {flag: h(value) for flag, value in sorted(flag_hours.items())},
        "packs": [
            {
                "pack": pack,
                "rows": int(counts["rows"]),
                "represented_hours": h(counts["represented_hours"]),
                "secondary_proxy_flagged_rows": int(counts["secondary_proxy_flagged"]),
                "secondary_proxy_clear_rows": int(counts["secondary_proxy_clear"]),
                "secondary_proxy_flagged_represented_hours": h(counts["flagged_represented_hours"]),
            }
            for pack, counts in sorted(pack_counts.items())
        ],
        "out_tsv": str(args.out_tsv),
        "policy": "Secondary proxies are routing evidence only. They can reveal background-noise holes but cannot by themselves accept or reject TTS-base hours.",
        "holes": [
            "Spectral flatness, band-energy, and frame-dynamic-range proxies are not source-separation models and can mistake phonetics for noise.",
            "A clear secondary proxy does not override AST/SNR/text/speaker gates; it only reduces acoustic suspicion for prioritization.",
            "A flagged secondary proxy should be listened to or processed by a stronger enhancement/separation model before changing acceptance policy.",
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
        "secondary_noise_bucket",
        "secondary_noise_flags",
        "probe_duration_sec",
        "sample_rate",
        "rms_dbfs",
        "peak_dbfs",
        "silence_ratio",
        "clipping_ratio",
        "noise_floor_dbfs_p10",
        "frame_dynamic_range_db_p90_p10",
        "spectral_flatness",
        "low_band_ratio",
        "high_band_ratio",
        "zcr",
        "read_error",
        "audio_file",
    ]
    args.out_tsv.parent.mkdir(parents=True, exist_ok=True)
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Secondary noise proxy audit",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        f"Status: **{summary['status']}**. Rows: **{summary['rows']}**. Represented candidate hours: **{summary['represented_candidate_hours']}h**.",
        f"Secondary proxy flagged: **{summary['secondary_proxy_flagged_rows']}** rows / **{summary['secondary_proxy_flagged_represented_hours']}h** ({summary['secondary_proxy_flagged_represented_pct']}%).",
        f"Machine audio-clean pass hours with secondary flags: **{summary['machine_audio_clean_pass_flagged_represented_hours']}h**. Human audio-exception hours with secondary flags: **{summary['human_audio_exception_flagged_represented_hours']}h**.",
        "",
        "## Flags",
        "",
        *line_table(
            ["Flag", "Rows", "Represented h"],
            [[flag, flag_counts[flag], summary["flag_represented_hours"][flag]] for flag in sorted(flag_counts)],
        ),
        "",
        "## Packs",
        "",
        *line_table(
            ["Pack", "Rows", "Flagged rows", "Clear rows", "Flagged h"],
            [
                [
                    row["pack"],
                    row["rows"],
                    row["secondary_proxy_flagged_rows"],
                    row["secondary_proxy_clear_rows"],
                    row["secondary_proxy_flagged_represented_hours"],
                ]
                for row in summary["packs"]
            ],
        ),
        "",
        "## Holes",
        "",
        *[f"- {item}" for item in summary["holes"]],
        "",
        f"Detail TSV: `{summary['out_tsv']}`",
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
