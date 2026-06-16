#!/usr/bin/env python3
"""
Stage 3: merge aligned transcript segments with detected paralinguistic events.

Outputs final annotation JSONL records that contain the spoken text, word timings,
and any events (laughter, filler, pause, etc.) that overlap the segment.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from utils import load_config


def merge_annotations(
    aligned_segments_path: Path,
    events_path: Path,
    output_jsonl: Path,
) -> list[dict]:
    with aligned_segments_path.open("r", encoding="utf-8") as f:
        segments = [json.loads(line) for line in f if line.strip()]
    with events_path.open("r", encoding="utf-8") as f:
        events = [json.loads(line) for line in f if line.strip()]

    # Attach events to segments by audio_id + time overlap
    merged = []
    for seg in segments:
        seg_events = [
            ev
            for ev in events
            if ev["audio_id"] == seg["audio_id"]
            and ev["end"] > seg["start"]
            and ev["start"] < seg["end"]
        ]
        # Stable sort: by start time, then by event type
        seg_events.sort(key=lambda e: (e["start"], e["type"]))

        merged_seg = dict(seg)
        merged_seg["events"] = seg_events
        merged_seg["event_types"] = sorted({ev["type"] for ev in seg_events})
        merged.append(merged_seg)

    output_jsonl.parent.mkdir(parents=True, exist_ok=True)
    with output_jsonl.open("w", encoding="utf-8") as f:
        for rec in merged:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    print(f"[03] Merged {len(merged)} segments into {output_jsonl}")
    return merged


def main():
    parser = argparse.ArgumentParser(
        description="Stage 3: merge aligned segments and events into final annotations."
    )
    parser.add_argument("--config", type=Path, default="config/default.yaml")
    parser.add_argument(
        "--aligned",
        type=Path,
        default=None,
        help="Aligned segments JSONL (overrides config)",
    )
    parser.add_argument(
        "--events",
        type=Path,
        default=None,
        help="Events JSONL (overrides config)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Final annotations JSONL (overrides config)",
    )
    args = parser.parse_args()

    cfg = load_config(args.config)
    merge_cfg = cfg["merge_annotations"]

    merge_annotations(
        aligned_segments_path=args.aligned or Path(merge_cfg["aligned_segments"]),
        events_path=args.events or Path(merge_cfg["events"]),
        output_jsonl=args.output or Path(merge_cfg["output_jsonl"]),
    )


if __name__ == "__main__":
    main()
