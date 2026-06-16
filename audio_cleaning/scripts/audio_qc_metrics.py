#!/usr/bin/env python3
"""Compute lightweight audio QC metrics for a JSONL manifest with audio paths."""

from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path

import numpy as np
import soundfile as sf


def iter_rows(path: Path):
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                yield json.loads(line)


def dbfs(value: float) -> float:
    if value <= 1e-12:
        return -120.0
    return 20.0 * math.log10(value)


def metrics(path: Path) -> dict:
    data, sr = sf.read(path, dtype="float32", always_2d=False)
    if data.ndim > 1:
        data = data.mean(axis=1)
    abs_data = np.abs(data)
    duration = len(data) / float(sr)
    rms = float(np.sqrt(np.mean(np.square(data)))) if len(data) else 0.0
    peak = float(np.max(abs_data)) if len(data) else 0.0
    silence_ratio = float(np.mean(abs_data < 1e-4)) if len(data) else 1.0
    clipping_ratio = float(np.mean(abs_data >= 0.999)) if len(data) else 0.0
    return {
        "probe_duration_sec": round(duration, 4),
        "sample_rate": sr,
        "rms_dbfs": round(dbfs(rms), 3),
        "peak_dbfs": round(dbfs(peak), 3),
        "silence_ratio": round(silence_ratio, 6),
        "clipping_ratio": round(clipping_ratio, 8),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest")
    parser.add_argument("--out", required=True)
    parser.add_argument("--max-duration-delta", type=float, default=0.12)
    args = parser.parse_args()

    rows = []
    for row in iter_rows(Path(args.manifest)):
        out = {
            "id": row.get("id"),
            "video_id": row.get("video_id"),
            "audio_filepath": row.get("audio_filepath"),
            "manifest_duration_sec": row.get("duration_sec"),
            "text": row.get("text"),
        }
        try:
            out.update(metrics(Path(row["audio_filepath"])))
            want = float(row.get("duration_sec") or 0.0)
            got = float(out["probe_duration_sec"])
            out["duration_delta_sec"] = round(got - want, 4)
            out["duration_ok"] = abs(got - want) <= args.max_duration_delta
            out["audio_exists"] = True
            out["qc_error"] = ""
        except Exception as exc:
            out.update(
                {
                    "probe_duration_sec": "",
                    "sample_rate": "",
                    "rms_dbfs": "",
                    "peak_dbfs": "",
                    "silence_ratio": "",
                    "clipping_ratio": "",
                    "duration_delta_sec": "",
                    "duration_ok": False,
                    "audio_exists": False,
                    "qc_error": f"{type(exc).__name__}: {exc}",
                }
            )
        rows.append(out)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="") as f:
        fields = list(rows[0].keys()) if rows else []
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)

    ok = sum(1 for row in rows if row.get("duration_ok") and not row.get("qc_error"))
    print(f"wrote rows={len(rows)} duration_ok={ok} out={out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
