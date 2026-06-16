#!/usr/bin/env python3
"""Audit acoustic risk metrics for a k2-materialized HF manifest."""

from __future__ import annotations

import argparse
import csv
import json
import shlex
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_HOST = "k2@100.97.238.103"
DEFAULT_PASSWORD = "codingjokers"
DEFAULT_REMOTE_PYTHON = "/Volumes/T9/asr_work/conda/youtube_ingest/bin/python"
DEFAULT_OUT_JSON = CATALOG / "k2_hf_manifest_audio_quality_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "k2_hf_manifest_audio_quality_20260614.tsv"
DEFAULT_OUT_RISK_TSV = CATALOG / "k2_hf_manifest_audio_quality_risk_rows_20260614.tsv"


def ssh_command(host: str, password: str, remote_script: str) -> list[str]:
    remote = "bash -lc " + shlex.quote(remote_script)
    return [
        "sshpass",
        "-p",
        password,
        "ssh",
        "-o",
        "PubkeyAuthentication=no",
        "-o",
        "PreferredAuthentications=password",
        "-o",
        "StrictHostKeyChecking=no",
        "-o",
        "UserKnownHostsFile=/dev/null",
        host,
        remote,
    ]


def run_remote(host: str, password: str, remote_script: str) -> str:
    proc = subprocess.run(
        ssh_command(host, password, remote_script),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"k2 HF manifest audio quality audit failed with code {proc.returncode}: {proc.stderr.strip()}")
    return proc.stdout


def remote_python(
    source_label: str,
    source_manifest: str,
    max_examples: int,
    expected_sample_rate: int,
    expected_channels: int,
    expected_sample_width: int,
) -> str:
    code = f"""
import json
import math
from pathlib import Path

import soundfile as sf

source_label = {source_label!r}
source_manifest = Path({source_manifest!r})
max_examples = {int(max_examples)}
expected_sample_rate = {int(expected_sample_rate)}
expected_channels = {int(expected_channels)}
expected_sample_width = {int(expected_sample_width)}

def row_duration(row):
    for key in ("duration_sec", "duration", "audio_duration", "header_duration"):
        value = row.get(key)
        if value in (None, ""):
            continue
        try:
            return float(value)
        except (TypeError, ValueError):
            pass
    return 0.0

def dbfs(value):
    if value <= 1e-12:
        return -120.0
    return 20.0 * math.log10(value)

def audio_metrics(path):
    with sf.SoundFile(str(path)) as audio:
        channels = audio.channels
        sample_rate = audio.samplerate
        frames = len(audio)
        subtype = str(audio.subtype or "")
        sample_width = 2 if "16" in subtype else 3 if "24" in subtype else 4 if "32" in subtype else 0
        total_samples = 0
        sum_sq = 0.0
        peak = 0.0
        sampled_abs = []
        sample_value_limit = min(max(sample_rate * channels // 2, 1), 8000)
        while True:
            data = audio.read(65536, dtype="float32", always_2d=True)
            if data.size == 0:
                break
            abs_data = abs(data)
            chunk_samples = int(data.size)
            chunk_rms = math.sqrt(float((data * data).mean())) if chunk_samples else 0.0
            chunk_peak = float(abs_data.max()) if chunk_samples else 0.0
            total_samples += chunk_samples
            sum_sq += chunk_rms * chunk_rms * float(chunk_samples)
            peak = max(peak, chunk_peak)
            if len(sampled_abs) < sample_value_limit:
                needed = sample_value_limit - len(sampled_abs)
                sampled_abs.extend(float(v) for v in abs_data.reshape(-1)[:needed])
        duration = frames / float(sample_rate) if sample_rate else 0.0
        rms = math.sqrt(sum_sq / total_samples) if total_samples else 0.0
        peak_norm = peak
        silence_ratio = (
            sum(1 for value in sampled_abs if value <= 1e-4) / float(len(sampled_abs))
            if sampled_abs
            else 1.0
        )
        return {{
            "header_duration_sec": duration,
            "sample_rate": sample_rate,
            "channels": channels,
            "sample_width": sample_width,
            "subtype": subtype,
            "rms_dbfs": dbfs(rms),
            "peak_dbfs": dbfs(peak_norm),
            "silence_ratio": silence_ratio,
            "clipping_ratio": 1.0 / float(total_samples) if peak_norm >= 0.999 else 0.0,
            "total_samples": total_samples,
        }}

def risk_flags(metrics, manifest_duration):
    flags = []
    if metrics["sample_rate"] != expected_sample_rate:
        flags.append("sample_rate")
    if metrics["channels"] != expected_channels:
        flags.append("channels")
    if metrics["sample_width"] not in (0, expected_sample_width):
        flags.append("sample_width")
    if abs(metrics["header_duration_sec"] - manifest_duration) > 0.12:
        flags.append("duration_delta")
    if metrics["header_duration_sec"] < 0.5:
        flags.append("too_short")
    if metrics["header_duration_sec"] > 30.0:
        flags.append("too_long")
    if metrics["rms_dbfs"] < -45.0:
        flags.append("very_quiet")
    if metrics["rms_dbfs"] > -8.0:
        flags.append("very_loud")
    if metrics["peak_dbfs"] > -0.1 or metrics["clipping_ratio"] > 0.001:
        flags.append("clipping_risk")
    if metrics["silence_ratio"] > 0.60:
        flags.append("high_near_silence")
    return flags

def empty_summary(lane):
    return {{
        "lane": lane,
        "manifest_rows": 0,
        "audited_rows": 0,
        "missing_audio_files": 0,
        "decode_error_rows": 0,
        "duration_hours": 0.0,
        "risk_rows": 0,
        "risk_hours": 0.0,
        "sample_rate_bad_rows": 0,
        "channels_bad_rows": 0,
        "duration_delta_rows": 0,
        "very_quiet_rows": 0,
        "very_loud_rows": 0,
        "clipping_risk_rows": 0,
        "high_near_silence_rows": 0,
        "too_short_rows": 0,
        "too_long_rows": 0,
        "min_rms_dbfs": None,
        "max_rms_dbfs": None,
        "min_peak_dbfs": None,
        "max_peak_dbfs": None,
        "max_silence_ratio": 0.0,
        "max_clipping_ratio": 0.0,
    }}

def update_minmax(summary, metrics):
    for key in ("rms_dbfs", "peak_dbfs"):
        min_key = "min_" + key
        max_key = "max_" + key
        value = metrics[key]
        summary[min_key] = value if summary[min_key] is None else min(summary[min_key], value)
        summary[max_key] = value if summary[max_key] is None else max(summary[max_key], value)
    summary["max_silence_ratio"] = max(summary["max_silence_ratio"], metrics["silence_ratio"])
    summary["max_clipping_ratio"] = max(summary["max_clipping_ratio"], metrics["clipping_ratio"])

summary = empty_summary(source_label)
examples = []
risk_details = []

with source_manifest.open("r", encoding="utf-8") as f:
    for line_no, line in enumerate(f, 1):
        if not line.strip():
            continue
        rec = json.loads(line)
        manifest_duration = row_duration(rec)
        audio_value = rec.get("audio_path") or rec.get("audio_filepath") or rec.get("path")
        audio_path = Path(str(audio_value)) if audio_value else Path("")
        resolved = audio_path if audio_path.is_absolute() else source_manifest.parent / audio_path
        summary["manifest_rows"] += 1
        summary["duration_hours"] += manifest_duration / 3600.0
        if not audio_value or not resolved.exists():
            summary["missing_audio_files"] += 1
            continue
        try:
            metrics = audio_metrics(resolved)
        except Exception as exc:
            summary["decode_error_rows"] += 1
            if len(examples) < max_examples:
                examples.append({{"lane": source_label, "line": line_no, "id": rec.get("id"), "audio_path": str(audio_path), "risk_flags": "decode_error", "error": str(exc)[:240]}})
            continue
        flags = risk_flags(metrics, manifest_duration)
        summary["audited_rows"] += 1
        update_minmax(summary, metrics)
        for flag, count_key in (
            ("sample_rate", "sample_rate_bad_rows"),
            ("channels", "channels_bad_rows"),
            ("duration_delta", "duration_delta_rows"),
            ("very_quiet", "very_quiet_rows"),
            ("very_loud", "very_loud_rows"),
            ("clipping_risk", "clipping_risk_rows"),
            ("high_near_silence", "high_near_silence_rows"),
            ("too_short", "too_short_rows"),
            ("too_long", "too_long_rows"),
        ):
            if flag in flags:
                summary[count_key] += 1
        if flags:
            summary["risk_rows"] += 1
            summary["risk_hours"] += manifest_duration / 3600.0
            detail = {{
                "lane": source_label,
                "line": line_no,
                "id": rec.get("id"),
                "video_id": "",
                "channel": "",
                "title": rec.get("parquet_file") or "",
                "speaker_id": "",
                "source_url": "",
                "audio_path": str(audio_path),
                "resolved_audio_path": str(resolved),
                "manifest_duration_sec": round(manifest_duration, 6),
                "segment_start_sec": "",
                "segment_end_sec": "",
                "rms_dbfs": round(metrics["rms_dbfs"], 3),
                "peak_dbfs": round(metrics["peak_dbfs"], 3),
                "silence_ratio": round(metrics["silence_ratio"], 6),
                "clipping_ratio": round(metrics["clipping_ratio"], 8),
                "risk_flags": ",".join(flags),
                "text": rec.get("text") or rec.get("reference_text") or "",
            }}
            risk_details.append(detail)
            if len(examples) < max_examples:
                example = dict(detail)
                example["header_duration_sec"] = round(metrics["header_duration_sec"], 6)
                example["duration_delta_sec"] = round(metrics["header_duration_sec"] - manifest_duration, 6)
                examples.append(example)

summary["duration_hours"] = round(summary["duration_hours"], 6)
summary["risk_hours"] = round(summary["risk_hours"], 6)
summary["risk_row_pct"] = round((summary["risk_rows"] / summary["manifest_rows"] * 100.0), 6) if summary["manifest_rows"] else 0.0
for key in ("min_rms_dbfs", "max_rms_dbfs", "min_peak_dbfs", "max_peak_dbfs"):
    if summary[key] is not None:
        summary[key] = round(summary[key], 3)
summary["max_silence_ratio"] = round(summary["max_silence_ratio"], 6)
summary["max_clipping_ratio"] = round(summary["max_clipping_ratio"], 8)
status = "ok_no_machine_audio_risk" if summary["risk_rows"] == 0 and summary["missing_audio_files"] == 0 and summary["decode_error_rows"] == 0 else "risk_rows_found"
print(json.dumps({{
    "source_manifest": str(source_manifest),
    "status": status,
    "overall": dict(summary, lane="ALL"),
    "rows": [summary],
    "risk_examples": examples,
    "risk_details": risk_details,
}}, ensure_ascii=False, indent=2))
"""
    return shlex.quote(remote_python_bin := DEFAULT_REMOTE_PYTHON) + " - <<'PY'\n" + code + "\nPY"


def write_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = [
        "lane",
        "manifest_rows",
        "audited_rows",
        "duration_hours",
        "risk_rows",
        "risk_hours",
        "risk_row_pct",
        "missing_audio_files",
        "decode_error_rows",
        "sample_rate_bad_rows",
        "channels_bad_rows",
        "duration_delta_rows",
        "very_quiet_rows",
        "very_loud_rows",
        "clipping_risk_rows",
        "high_near_silence_rows",
        "too_short_rows",
        "too_long_rows",
        "min_rms_dbfs",
        "max_rms_dbfs",
        "min_peak_dbfs",
        "max_peak_dbfs",
        "max_silence_ratio",
        "max_clipping_ratio",
    ]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows([{field: row.get(field, "") for field in fields} for row in rows])


def write_risk_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = [
        "lane",
        "line",
        "id",
        "video_id",
        "channel",
        "title",
        "speaker_id",
        "source_url",
        "audio_path",
        "resolved_audio_path",
        "manifest_duration_sec",
        "segment_start_sec",
        "segment_end_sec",
        "rms_dbfs",
        "peak_dbfs",
        "silence_ratio",
        "clipping_ratio",
        "risk_flags",
        "text",
    ]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows([{field: row.get(field, "") for field in fields} for row in rows])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-label", required=True)
    parser.add_argument("--source-manifest", required=True)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    parser.add_argument("--remote-python", default=DEFAULT_REMOTE_PYTHON)
    parser.add_argument("--max-examples", type=int, default=80)
    parser.add_argument("--expected-sample-rate", type=int, default=16000)
    parser.add_argument("--expected-channels", type=int, default=1)
    parser.add_argument("--expected-sample-width", type=int, default=2)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    parser.add_argument("--out-risk-tsv", type=Path, default=DEFAULT_OUT_RISK_TSV)
    args = parser.parse_args()

    remote_script = remote_python(
        args.source_label,
        args.source_manifest,
        args.max_examples,
        args.expected_sample_rate,
        args.expected_channels,
        args.expected_sample_width,
    ).replace(shlex.quote(DEFAULT_REMOTE_PYTHON), shlex.quote(args.remote_python), 1)
    remote = json.loads(run_remote(args.host, args.password, remote_script))
    out = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_label": args.source_label,
        "source_manifest": args.source_manifest,
        "host": args.host,
        "status": remote["status"],
        "overall": remote["overall"],
        "rows": remote["rows"],
        "risk_examples": remote["risk_examples"],
        "risk_details": remote["risk_details"],
        "out_tsv": str(args.out_tsv),
        "out_risk_tsv": str(args.out_risk_tsv),
        "counted_clean_hours": 0.0,
        "thresholds": {
            "expected_sample_rate_hz": args.expected_sample_rate,
            "expected_channels": args.expected_channels,
            "expected_sample_width_bytes": args.expected_sample_width,
            "max_duration_delta_sec": 0.12,
            "very_quiet_rms_dbfs_lt": -45.0,
            "very_loud_rms_dbfs_gt": -8.0,
            "clipping_peak_dbfs_gt": -0.1,
            "clipping_ratio_gt": 0.001,
            "high_near_silence_ratio_gt": 0.60,
            "too_short_sec_lt": 0.5,
            "too_long_sec_gt": 30.0,
        },
        "known_holes": [
            "Machine audio QC catches gross acoustic/path/header risks only; it does not prove transcript match, speaker identity, naturalness, or absence of subtle noise/music.",
            "Rows flagged here need label/review prioritization, not automatic deletion without human or stronger model evidence.",
        ],
        "counting_rule": "This is a full-manifest machine audio risk audit. It does not count final TTS-base hours without listening labels, source/license policy, packaging, and acceptance.",
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, [out["overall"], *out["rows"]])
    write_risk_tsv(args.out_risk_tsv, out["risk_details"])
    print(
        f"wrote {args.out_json} status={out['status']} "
        f"audited_rows={out['overall']['audited_rows']} risk_rows={out['overall']['risk_rows']}"
    )


if __name__ == "__main__":
    main()
