#!/usr/bin/env python3
"""Run a small DeepFilterNet raw-vs-enhanced probe for flagged review rows."""

from __future__ import annotations

import argparse
import csv
import json
import math
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_HOLES = CATALOG / "background_noise_holes_board_20260615.json"
DEFAULT_RUNTIME = CATALOG / "audio_tool_runtime_audit_20260615.json"
DEFAULT_WORKER = Path("/Users/cdjk/github/llm/g2p/scripts/dfn3_denoise_batch.py")
DEFAULT_OUT_DIR = CATALOG / "deepfilter_noise_probe_20260615"
DEFAULT_OUT_JSON = CATALOG / "deepfilter_noise_probe_20260615.json"
DEFAULT_OUT_TSV = CATALOG / "deepfilter_noise_probe_20260615.tsv"
DEFAULT_OUT_MD = CATALOG / "deepfilter_noise_probe_20260615.md"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def h(value: Any) -> float:
    try:
        return round(float(value), 6)
    except (TypeError, ValueError):
        return 0.0


def db(value: float) -> float:
    return 20.0 * math.log10(max(value, 1e-12))


def audio_metrics(path: Path) -> dict[str, float]:
    data, sr = sf.read(path, always_2d=False)
    if data.ndim > 1:
        data = data.mean(axis=1)
    data = data.astype(np.float32)
    abs_data = np.abs(data)
    frame = max(256, int(sr * 0.025))
    hop = max(128, int(sr * 0.010))
    if len(data) < frame:
        frames = data.reshape(1, -1)
    else:
        starts = np.arange(0, len(data) - frame + 1, hop)
        frames = np.stack([data[start : start + frame] for start in starts])
    frame_rms = np.sqrt(np.mean(frames * frames, axis=1) + 1e-12)
    spectra = np.abs(np.fft.rfft(frames * np.hanning(frames.shape[1]), axis=1)) + 1e-12
    freqs = np.fft.rfftfreq(frames.shape[1], 1 / sr)
    total_energy = float(np.sum(spectra))
    low = float(np.sum(spectra[:, freqs <= 250.0]) / total_energy) if total_energy else 0.0
    high = float(np.sum(spectra[:, freqs >= 6000.0]) / total_energy) if total_energy else 0.0
    flatness = float(np.mean(np.exp(np.mean(np.log(spectra), axis=1)) / np.mean(spectra, axis=1)))
    return {
        "duration_sec": round(len(data) / sr, 6) if sr else 0.0,
        "sample_rate": float(sr),
        "rms_dbfs": round(db(float(np.sqrt(np.mean(data * data) + 1e-12))), 6),
        "peak_dbfs": round(db(float(np.max(abs_data) if len(abs_data) else 0.0)), 6),
        "clipping_ratio": round(float(np.mean(abs_data >= 0.999)) if len(abs_data) else 0.0, 8),
        "silence_ratio": round(float(np.mean(abs_data < 1e-4)) if len(abs_data) else 1.0, 6),
        "noise_floor_dbfs_p10": round(db(float(np.quantile(frame_rms, 0.10))), 6),
        "frame_dynamic_range_db_p90_p10": round(db(float(np.quantile(frame_rms, 0.90))) - db(float(np.quantile(frame_rms, 0.10))), 6),
        "low_band_ratio": round(low, 6),
        "high_band_ratio": round(high, 6),
        "spectral_flatness": round(flatness, 6),
    }


def classify(raw: dict[str, float], enhanced: dict[str, float]) -> tuple[str, list[str]]:
    reasons: list[str] = []
    noise_delta = enhanced["noise_floor_dbfs_p10"] - raw["noise_floor_dbfs_p10"]
    rms_delta = enhanced["rms_dbfs"] - raw["rms_dbfs"]
    clipping_delta = enhanced["clipping_ratio"] - raw["clipping_ratio"]
    silence_delta = enhanced["silence_ratio"] - raw["silence_ratio"]
    low_delta = enhanced["low_band_ratio"] - raw["low_band_ratio"]
    if noise_delta <= -3.0:
        reasons.append("noise_floor_improved_ge3db")
    if low_delta <= -0.05:
        reasons.append("low_band_reduced")
    if rms_delta <= -8.0:
        reasons.append("speech_energy_drop_gt8db")
    if silence_delta >= 0.12:
        reasons.append("silence_gap_increase_gt0.12")
    if clipping_delta > 0:
        reasons.append("clipping_increased")
    if abs(enhanced["duration_sec"] - raw["duration_sec"]) > 0.05:
        reasons.append("duration_changed")
    artifact = any(reason in reasons for reason in ["speech_energy_drop_gt8db", "silence_gap_increase_gt0.12", "clipping_increased", "duration_changed"])
    improvement = any(reason in reasons for reason in ["noise_floor_improved_ge3db", "low_band_reduced"])
    if artifact:
        return "deepfilter_artifact_risk_raw_preferred", reasons
    if improvement:
        return "deepfilter_candidate_needs_asr_artifact_check", reasons
    return "deepfilter_no_clear_gain_raw_preferred", reasons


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
    parser.add_argument("--holes", type=Path, default=DEFAULT_HOLES)
    parser.add_argument("--runtime", type=Path, default=DEFAULT_RUNTIME)
    parser.add_argument("--worker", type=Path, default=DEFAULT_WORKER)
    parser.add_argument("--limit", type=int, default=12)
    parser.add_argument("--priority-rows-key", default="priority_rows")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    holes = read_json(args.holes)
    runtime = read_json(args.runtime)
    deepfilter = next(
        (row for row in runtime.get("recommendations", []) if row.get("task") == "DeepFilterNet denoise/residual probe"),
        {},
    )
    python = deepfilter.get("executor") or "/Users/cdjk/.venvs/deepfilter/bin/python"
    priority_rows = [row for row in holes.get(args.priority_rows_key, []) if Path(row.get("audio_file", "")).exists()]
    selected = priority_rows[: args.limit]
    args.out_dir.mkdir(parents=True, exist_ok=True)
    jobs = []
    for index, row in enumerate(selected, start=1):
        dst = args.out_dir / f"{index:03d}_{row['id']}.deepfilter.wav"
        jobs.append({"src": row["audio_file"], "dst": str(dst)})
    proc = subprocess.run(
        [python, str(args.worker)],
        input=json.dumps(jobs),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    output_summary = {}
    if proc.returncode == 0 and proc.stdout.strip():
        output_summary = json.loads(proc.stdout)

    rows: list[dict[str, Any]] = []
    for row, job in zip(selected, jobs):
        raw_path = Path(job["src"])
        enhanced_path = Path(job["dst"])
        raw = audio_metrics(raw_path)
        enhanced = audio_metrics(enhanced_path) if enhanced_path.exists() else {}
        if enhanced:
            classification, reasons = classify(raw, enhanced)
            noise_delta = h(enhanced["noise_floor_dbfs_p10"] - raw["noise_floor_dbfs_p10"])
            rms_delta = h(enhanced["rms_dbfs"] - raw["rms_dbfs"])
            low_delta = h(enhanced["low_band_ratio"] - raw["low_band_ratio"])
        else:
            classification, reasons = ("deepfilter_missing_output", [])
            noise_delta = rms_delta = low_delta = 0.0
        rows.append(
            {
                "id": row["id"],
                "represented_duration_hours": h(row.get("represented_duration_hours")),
                "audio_bucket": row.get("audio_bucket", ""),
                "secondary_noise_flags": row.get("secondary_noise_flags", ""),
                "raw_audio": str(raw_path),
                "enhanced_audio": str(enhanced_path),
                "enhanced_exists": enhanced_path.exists(),
                "raw_rms_dbfs": raw.get("rms_dbfs", ""),
                "enhanced_rms_dbfs": enhanced.get("rms_dbfs", ""),
                "raw_noise_floor_dbfs_p10": raw.get("noise_floor_dbfs_p10", ""),
                "enhanced_noise_floor_dbfs_p10": enhanced.get("noise_floor_dbfs_p10", ""),
                "noise_floor_delta_db": noise_delta,
                "rms_delta_db": rms_delta,
                "low_band_delta": low_delta,
                "classification": classification,
                "reasons": ",".join(reasons),
            }
        )

    counts: dict[str, int] = {}
    hours: dict[str, float] = {}
    for row in rows:
        classification = row["classification"]
        counts[classification] = counts.get(classification, 0) + 1
        hours[classification] = h(hours.get(classification, 0.0) + row["represented_duration_hours"])
    candidate = "deepfilter_candidate_needs_asr_artifact_check"
    artifact = "deepfilter_artifact_risk_raw_preferred"
    no_gain = "deepfilter_no_clear_gain_raw_preferred"
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_deepfilter_probe_not_acceptance" if proc.returncode == 0 else "deepfilter_probe_failed",
        "executor": python,
        "worker": str(args.worker),
        "input_rows": len(selected),
        "denoised_rows": output_summary.get("denoised", 0),
        "model_sample_rate": output_summary.get("sample_rate", ""),
        "represented_hours": h(sum(row["represented_duration_hours"] for row in rows)),
        "candidate_rows": counts.get(candidate, 0),
        "candidate_hours": h(hours.get(candidate, 0.0)),
        "artifact_risk_rows": counts.get(artifact, 0),
        "artifact_risk_hours": h(hours.get(artifact, 0.0)),
        "no_clear_gain_rows": counts.get(no_gain, 0),
        "no_clear_gain_hours": h(hours.get(no_gain, 0.0)),
        "classification_counts": counts,
        "classification_hours": hours,
        "counted_clean_hours": 0.0,
        "policy": "DeepFilter output is diagnostic only. It must pass ASR/text, artifact, speaker, and acceptance gates before any TTS-base counting.",
        "stderr_tail": proc.stderr.strip()[-2000:],
        "rows": rows,
        "source_artifacts": {
            "holes": str(args.holes),
            "runtime": str(args.runtime),
        },
        "out_tsv": str(args.out_tsv),
        "out_md": str(args.out_md),
    }
    fields = [
        "id",
        "represented_duration_hours",
        "audio_bucket",
        "secondary_noise_flags",
        "raw_audio",
        "enhanced_audio",
        "enhanced_exists",
        "raw_rms_dbfs",
        "enhanced_rms_dbfs",
        "raw_noise_floor_dbfs_p10",
        "enhanced_noise_floor_dbfs_p10",
        "noise_floor_delta_db",
        "rms_delta_db",
        "low_band_delta",
        "classification",
        "reasons",
    ]
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fields, delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)
    md = [
        "# DeepFilter noise probe",
        "",
        f"Status: **{summary['status']}**. Rows: **{summary['input_rows']}**. Represented hours: **{summary['represented_hours']}h**.",
        f"Candidates needing ASR/artifact follow-up: **{summary['candidate_rows']}** rows / **{summary['candidate_hours']}h**. Artifact-risk raw preferred: **{summary['artifact_risk_rows']}** rows / **{summary['artifact_risk_hours']}h**. No clear gain: **{summary['no_clear_gain_rows']}** rows / **{summary['no_clear_gain_hours']}h**.",
        "",
        *line_table(
            ["Class", "Rows", "Hours"],
            [[name, counts.get(name, 0), hours.get(name, 0.0)] for name in sorted(counts)],
        ),
        "",
        f"Policy: {summary['policy']}",
    ]
    args.out_md.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(json.dumps({"out_json": str(args.out_json), "status": summary["status"], "rows": len(rows)}, indent=2))


if __name__ == "__main__":
    main()
