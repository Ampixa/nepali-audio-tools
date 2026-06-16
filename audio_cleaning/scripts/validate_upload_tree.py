#!/usr/bin/env python3
"""Validate the built upload tree before/during upload."""
from __future__ import annotations

import json
import statistics
from collections import Counter
from pathlib import Path

UPLOAD_DIR = Path("/Volumes/T9/asr_work/tts_ready_upload_20260615")
INFO = UPLOAD_DIR / "dataset_info.json"
MANIFEST = UPLOAD_DIR / "manifest.jsonl"


def main() -> None:
    info = json.loads(INFO.read_text(encoding="utf-8"))
    print("dataset_info:")
    print(json.dumps(info, indent=2))

    total_duration = 0.0
    rows = 0
    missing_audio = 0
    snrs: list[float] = []
    emotion_counts: Counter[str] = Counter()
    sources: Counter[str] = Counter()
    lane_counts: Counter[str] = Counter()
    with MANIFEST.open(encoding="utf-8") as f:
        for line in f:
            row = json.loads(line)
            rows += 1
            total_duration += row.get("duration_sec", 0) or 0
            snr = row.get("estimated_snr_db")
            if snr is not None:
                snrs.append(snr)
            emotion = row.get("emotion_top")
            if emotion:
                emotion_counts[emotion] += 1
            sources[row.get("source", "unknown")] += 1
            lane_counts[row.get("package_lane", "unknown")] += 1
            audio_path = UPLOAD_DIR / row.get("audio", "")
            if not audio_path.exists():
                missing_audio += 1
                if missing_audio <= 5:
                    print(f"MISSING audio: {audio_path}")

    hours = total_duration / 3600.0
    print(f"\nmanifest rows: {rows}")
    print(f"manifest hours: {hours:.2f}")
    print(f"missing audio files: {missing_audio}")
    if snrs:
        print(f"SNR mean: {statistics.mean(snrs):.2f}, min: {min(snrs):.2f}, max: {max(snrs):.2f}")
    print(f"\nemotion distribution ({sum(emotion_counts.values())} labeled):")
    for k, v in emotion_counts.most_common():
        print(f"  {k}: {v}")
    print(f"\ntop sources:")
    for k, v in sources.most_common(10):
        print(f"  {k}: {v}")
    print(f"\ntop lanes:")
    for k, v in lane_counts.most_common(10):
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
