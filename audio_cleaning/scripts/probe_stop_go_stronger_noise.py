#!/usr/bin/env python3
"""Run a dependency-light raw-vs-enhanced noise probe on stop/go rows."""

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
DEFAULT_STOP_GO_REVIEW = CATALOG / "single_human_stop_go_review_20260614" / "single_human_stop_go_review_sheet.tsv"
DEFAULT_DECISION = CATALOG / "stronger_noise_automation_decision_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "stop_go_stronger_noise_probe_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "stop_go_stronger_noise_probe_20260614.tsv"
DEFAULT_OUT_MD = CATALOG / "stop_go_stronger_noise_probe_20260614.md"


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def dbfs(value: float) -> float:
    if value <= 1e-12:
        return -120.0
    return 20.0 * math.log10(value)


def fnum(row: dict[str, str], field: str) -> float:
    value = str(row.get(field) or "").strip()
    return float(value) if value else 0.0


def h(value: float) -> float:
    return round(value, 6)


def pct(part: float, total: float) -> float:
    return round((part / total) * 100.0, 3) if total else 0.0


def load_audio(path: Path) -> tuple[np.ndarray, int]:
    data, sr = sf.read(path, dtype="float32", always_2d=False)
    if data.ndim > 1:
        data = data.mean(axis=1)
    return np.asarray(data, dtype=np.float32), int(sr)


def frame_rms(data: np.ndarray, frame: int, hop: int) -> np.ndarray:
    if len(data) == 0:
        return np.asarray([0.0], dtype=np.float32)
    if len(data) < frame:
        return np.asarray([float(np.sqrt(np.mean(np.square(data))))], dtype=np.float32)
    values = []
    for start in range(0, len(data) - frame + 1, hop):
        chunk = data[start : start + frame]
        values.append(float(np.sqrt(np.mean(np.square(chunk)))))
    return np.asarray(values or [0.0], dtype=np.float32)


def stft_frames(data: np.ndarray, frame: int, hop: int) -> tuple[np.ndarray, int]:
    if len(data) == 0:
        return np.zeros((1, frame), dtype=np.float32), 0
    original_len = len(data)
    if len(data) < frame:
        padded = np.zeros(frame, dtype=np.float32)
        padded[: len(data)] = data
        return padded[None, :], original_len
    tail = (len(data) - frame) % hop
    pad_len = 0 if tail == 0 else hop - tail
    if pad_len:
        data = np.pad(data, (0, pad_len), mode="constant")
    frames = [data[start : start + frame] for start in range(0, len(data) - frame + 1, hop)]
    return np.asarray(frames, dtype=np.float32), original_len


def overlap_add(frames: np.ndarray, frame: int, hop: int, original_len: int) -> np.ndarray:
    out_len = hop * (len(frames) - 1) + frame
    out = np.zeros(out_len, dtype=np.float32)
    weight = np.zeros(out_len, dtype=np.float32)
    window = np.hanning(frame).astype(np.float32)
    for index, chunk in enumerate(frames):
        start = index * hop
        out[start : start + frame] += chunk * window
        weight[start : start + frame] += window * window
    weight[weight < 1e-8] = 1.0
    out = out / weight
    return out[:original_len].astype(np.float32)


def spectral_subtract(data: np.ndarray, sr: int) -> np.ndarray:
    frame = max(512, int(round(sr * 0.032)))
    hop = max(256, int(round(sr * 0.016)))
    frames, original_len = stft_frames(data, frame, hop)
    window = np.hanning(frame).astype(np.float32)
    specs = np.fft.rfft(frames * window[None, :], axis=1)
    mag = np.abs(specs)
    phase = np.exp(1j * np.angle(specs))
    rms = np.sqrt(np.mean(np.square(frames), axis=1))
    quiet_count = max(1, int(round(len(frames) * 0.15)))
    quiet_idx = np.argsort(rms)[:quiet_count]
    noise_mag = np.median(mag[quiet_idx], axis=0)
    cleaned_mag = np.maximum(mag - (1.25 * noise_mag[None, :]), mag * 0.12)
    cleaned_specs = cleaned_mag * phase
    cleaned_frames = np.fft.irfft(cleaned_specs, n=frame, axis=1).astype(np.float32)
    enhanced = overlap_add(cleaned_frames, frame, hop, original_len)
    peak = float(np.max(np.abs(enhanced))) if len(enhanced) else 0.0
    if peak > 0.999:
        enhanced = enhanced / peak * 0.98
    return enhanced


def spectral_metrics(data: np.ndarray, sr: int) -> dict[str, float]:
    frame = max(512, int(round(sr * 0.032)))
    hop = max(256, int(round(sr * 0.016)))
    frames, _ = stft_frames(data, frame, hop)
    window = np.hanning(frame).astype(np.float32)
    freqs = np.fft.rfftfreq(frame, 1.0 / sr)
    low_mask = (freqs >= 20.0) & (freqs <= 300.0)
    high_mask = freqs >= min(6000.0, sr * 0.35)
    flatness_values = []
    low_values = []
    high_values = []
    eps = 1e-12
    for chunk in frames:
        spec = np.abs(np.fft.rfft(chunk * window)) ** 2
        total = float(np.sum(spec) + eps)
        flatness_values.append(float(np.exp(np.mean(np.log(spec + eps))) / np.mean(spec + eps)))
        low_values.append(float(np.sum(spec[low_mask]) / total) if np.any(low_mask) else 0.0)
        high_values.append(float(np.sum(spec[high_mask]) / total) if np.any(high_mask) else 0.0)
    return {
        "spectral_flatness": round(float(np.median(flatness_values)), 6),
        "low_band_ratio": round(float(np.median(low_values)), 6),
        "high_band_ratio": round(float(np.median(high_values)), 6),
    }


def metrics(data: np.ndarray, sr: int) -> dict[str, float]:
    abs_data = np.abs(data)
    frame = max(512, int(round(sr * 0.032)))
    hop = max(256, int(round(sr * 0.016)))
    rms_frames = frame_rms(data, frame, hop)
    rms = float(np.sqrt(np.mean(np.square(data)))) if len(data) else 0.0
    peak = float(np.max(abs_data)) if len(data) else 0.0
    noise_floor = float(np.percentile(rms_frames, 10))
    speech_floor = float(np.percentile(rms_frames, 90))
    out = {
        "duration_sec_probe": round(len(data) / sr, 4) if sr else 0.0,
        "rms_dbfs": round(dbfs(rms), 3),
        "peak_dbfs": round(dbfs(peak), 3),
        "noise_floor_dbfs_p10": round(dbfs(noise_floor), 3),
        "frame_dynamic_range_db_p90_p10": round(dbfs(speech_floor) - dbfs(noise_floor), 3),
        "silence_ratio": round(float(np.mean(abs_data < 1e-4)) if len(data) else 1.0, 6),
        "clipping_ratio": round(float(np.mean(abs_data >= 0.999)) if len(data) else 0.0, 8),
    }
    out.update(spectral_metrics(data, sr))
    return out


def classify(raw: dict[str, float], enhanced: dict[str, float]) -> tuple[str, list[str]]:
    reasons: list[str] = []
    noise_floor_delta = enhanced["noise_floor_dbfs_p10"] - raw["noise_floor_dbfs_p10"]
    rms_delta = enhanced["rms_dbfs"] - raw["rms_dbfs"]
    dyn_delta = enhanced["frame_dynamic_range_db_p90_p10"] - raw["frame_dynamic_range_db_p90_p10"]
    high_delta = enhanced["high_band_ratio"] - raw["high_band_ratio"]
    low_delta = enhanced["low_band_ratio"] - raw["low_band_ratio"]
    silence_delta = enhanced["silence_ratio"] - raw["silence_ratio"]

    if noise_floor_delta <= -3.0:
        reasons.append("noise_floor_improved_ge3db")
    if low_delta <= -0.08:
        reasons.append("low_band_reduced")
    if enhanced["clipping_ratio"] > raw["clipping_ratio"] + 0.0001:
        reasons.append("artifact_clipping_increase")
    if rms_delta < -7.0:
        reasons.append("artifact_speech_energy_drop")
    if dyn_delta < -4.0:
        reasons.append("artifact_dynamic_range_drop")
    if high_delta < -0.12:
        reasons.append("artifact_high_band_loss")
    if silence_delta > 0.12:
        reasons.append("artifact_vad_gap_risk")

    artifact = any(reason.startswith("artifact_") for reason in reasons)
    improved = "noise_floor_improved_ge3db" in reasons or "low_band_reduced" in reasons
    if artifact:
        return "raw_preferred_artifact_risk", reasons
    if improved:
        return "enhancement_probe_promising_needs_asr_artifact_check", reasons
    return "raw_preferred_no_clear_proxy_improvement", reasons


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
    parser.add_argument("--stop-go-review", type=Path, default=DEFAULT_STOP_GO_REVIEW)
    parser.add_argument("--decision", type=Path, default=DEFAULT_DECISION)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    decision = read_json(args.decision)
    rows = [
        row
        for row in read_tsv(args.stop_go_review)
        if row.get("secondary_noise_bucket") == "secondary_proxy_flagged"
    ]
    out_rows: list[dict[str, Any]] = []
    read_errors = 0
    class_counts: Counter[str] = Counter()
    class_hours: Counter[str] = Counter()
    flag_counts: Counter[str] = Counter()
    flag_hours: Counter[str] = Counter()
    risk_counts: dict[str, Counter[str]] = defaultdict(Counter)

    for row in rows:
        represented_hours = fnum(row, "represented_duration_hours")
        out: dict[str, Any] = {
            "queue_rank": row.get("queue_rank", ""),
            "risk_bucket": row.get("risk_bucket", ""),
            "pack": row.get("pack", ""),
            "row_index": row.get("row_index", ""),
            "id": row.get("id", ""),
            "represented_duration_hours": f"{represented_hours:.9f}",
            "secondary_noise_flags": row.get("secondary_noise_flags", ""),
            "audio_bucket": row.get("audio_bucket", ""),
            "audio_reason": row.get("audio_reason", ""),
            "asr_bucket": row.get("asr_bucket", ""),
            "audio_file": row.get("audio_file", ""),
        }
        try:
            data, sr = load_audio(Path(row["audio_file"]))
            raw = metrics(data, sr)
            enhanced = metrics(spectral_subtract(data, sr), sr)
            classification, reasons = classify(raw, enhanced)
            out.update(
                {
                    "sample_rate": sr,
                    "classification": classification,
                    "probe_reasons": ",".join(reasons),
                    "raw_noise_floor_dbfs_p10": raw["noise_floor_dbfs_p10"],
                    "enhanced_noise_floor_dbfs_p10": enhanced["noise_floor_dbfs_p10"],
                    "noise_floor_delta_db": round(enhanced["noise_floor_dbfs_p10"] - raw["noise_floor_dbfs_p10"], 3),
                    "raw_rms_dbfs": raw["rms_dbfs"],
                    "enhanced_rms_dbfs": enhanced["rms_dbfs"],
                    "rms_delta_db": round(enhanced["rms_dbfs"] - raw["rms_dbfs"], 3),
                    "raw_dynamic_range_db": raw["frame_dynamic_range_db_p90_p10"],
                    "enhanced_dynamic_range_db": enhanced["frame_dynamic_range_db_p90_p10"],
                    "dynamic_range_delta_db": round(enhanced["frame_dynamic_range_db_p90_p10"] - raw["frame_dynamic_range_db_p90_p10"], 3),
                    "raw_low_band_ratio": raw["low_band_ratio"],
                    "enhanced_low_band_ratio": enhanced["low_band_ratio"],
                    "low_band_delta": round(enhanced["low_band_ratio"] - raw["low_band_ratio"], 6),
                    "raw_high_band_ratio": raw["high_band_ratio"],
                    "enhanced_high_band_ratio": enhanced["high_band_ratio"],
                    "high_band_delta": round(enhanced["high_band_ratio"] - raw["high_band_ratio"], 6),
                    "raw_silence_ratio": raw["silence_ratio"],
                    "enhanced_silence_ratio": enhanced["silence_ratio"],
                    "silence_delta": round(enhanced["silence_ratio"] - raw["silence_ratio"], 6),
                    "read_error": "",
                }
            )
        except Exception as exc:
            read_errors += 1
            classification = "probe_read_error"
            out.update(
                {
                    "sample_rate": "",
                    "classification": classification,
                    "probe_reasons": f"{type(exc).__name__}: {exc}",
                    "read_error": f"{type(exc).__name__}: {exc}",
                }
            )
        class_counts[classification] += 1
        class_hours[classification] += represented_hours
        risk_counts[row.get("risk_bucket", "")][classification] += 1
        for flag in [part for part in row.get("secondary_noise_flags", "").split(",") if part]:
            flag_counts[flag] += 1
            flag_hours[flag] += represented_hours
        out_rows.append(out)

    fields = [
        "queue_rank",
        "risk_bucket",
        "pack",
        "row_index",
        "id",
        "represented_duration_hours",
        "secondary_noise_flags",
        "audio_bucket",
        "audio_reason",
        "asr_bucket",
        "sample_rate",
        "classification",
        "probe_reasons",
        "raw_noise_floor_dbfs_p10",
        "enhanced_noise_floor_dbfs_p10",
        "noise_floor_delta_db",
        "raw_rms_dbfs",
        "enhanced_rms_dbfs",
        "rms_delta_db",
        "raw_dynamic_range_db",
        "enhanced_dynamic_range_db",
        "dynamic_range_delta_db",
        "raw_low_band_ratio",
        "enhanced_low_band_ratio",
        "low_band_delta",
        "raw_high_band_ratio",
        "enhanced_high_band_ratio",
        "high_band_delta",
        "raw_silence_ratio",
        "enhanced_silence_ratio",
        "silence_delta",
        "read_error",
        "audio_file",
    ]
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        for row in out_rows:
            writer.writerow({field: row.get(field, "") for field in fields})

    total_hours = sum(fnum(row, "represented_duration_hours") for row in rows)
    promising = "enhancement_probe_promising_needs_asr_artifact_check"
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_probe_routing_only_not_acceptance",
        "input_stop_go_review": str(args.stop_go_review),
        "decision_artifact": str(args.decision),
        "target_policy": decision["recommended_next_run"],
        "rows": len(rows),
        "represented_hours": h(total_hours),
        "read_error_rows": read_errors,
        "classification_counts": dict(class_counts),
        "classification_hours": {key: h(value) for key, value in sorted(class_hours.items())},
        "promising_rows": class_counts[promising],
        "promising_hours": h(class_hours[promising]),
        "promising_pct_rows": pct(class_counts[promising], len(rows)),
        "promising_pct_hours": pct(class_hours[promising], total_hours),
        "raw_preferred_rows": sum(count for key, count in class_counts.items() if key.startswith("raw_preferred")),
        "raw_preferred_hours": h(sum(value for key, value in class_hours.items() if key.startswith("raw_preferred"))),
        "secondary_flag_counts": dict(flag_counts),
        "secondary_flag_hours": {key: h(value) for key, value in sorted(flag_hours.items())},
        "risk_bucket_classification_counts": {
            bucket: dict(counts) for bucket, counts in sorted(risk_counts.items())
        },
        "out_tsv": str(args.out_tsv),
        "counted_clean_hours": 0.0,
        "policy": (
            "This is an in-memory spectral-subtraction probe for routing only. It does not save enhanced audio, "
            "does not replace DeepFilterNet/Demucs, and does not accept or reject TTS-base rows without ASR, "
            "artifact, speaker, and human/policy gates."
        ),
        "holes": [
            "Spectral subtraction is a cheap proxy and can create artifacts; promising rows still need ASR and artifact checks.",
            "Rows classified raw-preferred may still be clean enough as raw audio after human/policy review.",
            "The probe is intentionally limited to secondary-flagged stop/go rows; it does not rescore the whole corpus.",
        ],
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Stop/go stronger noise probe",
        "",
        f"Generated: `{summary['generated_at']}`",
        "",
        f"Status: **{summary['status']}**. Rows: **{summary['rows']}** / **{summary['represented_hours']}h**. Read errors: **{summary['read_error_rows']}**. Counted clean hours: **0.0h**.",
        f"Promising for stronger enhancement follow-up: **{summary['promising_rows']}** rows / **{summary['promising_hours']}h** ({summary['promising_pct_rows']}% rows, {summary['promising_pct_hours']}% hours). Raw preferred by this probe: **{summary['raw_preferred_rows']}** rows / **{summary['raw_preferred_hours']}h**.",
        "",
        "## Classifications",
        "",
        *table(
            ["Classification", "Rows", "Hours"],
            [
                [name, class_counts[name], summary["classification_hours"][name]]
                for name in sorted(class_counts)
            ],
        ),
        "",
        "## Secondary Flags",
        "",
        *table(
            ["Flag", "Rows", "Hours"],
            [
                [name, flag_counts[name], summary["secondary_flag_hours"][name]]
                for name in sorted(flag_counts)
            ],
        ),
        "",
        f"Rows TSV: `{args.out_tsv}`",
        "",
        "Policy: " + summary["policy"],
        "",
        "Holes:",
        *[f"- {hole}" for hole in summary["holes"]],
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_tsv)
    print(args.out_md)


if __name__ == "__main__":
    main()
