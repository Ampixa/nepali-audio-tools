#!/usr/bin/env python3
"""Convert YouTube json3 captions into cleaned timed transcript segments."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
SPACE_RE = re.compile(r"\s+")
SPEAKER_RE = re.compile(r"^\s*(?:>>+|[A-Zअ-ह०-९][^:]{0,30}:)\s*")
BRACKET_RE = re.compile(r"\[[^\]]+\]|\([^\)]*(?:music|applause|laughter|संगीत|ताली)[^\)]*\)", re.I)


def normalize_text(text: str) -> str:
    text = text.replace("\u200b", "")
    text = BRACKET_RE.sub(" ", text)
    text = SPEAKER_RE.sub("", text)
    text = SPACE_RE.sub(" ", text).strip()
    return text


def devanagari_ratio(text: str) -> float:
    chars = [c for c in text if not c.isspace()]
    if not chars:
        return 0.0
    return sum(1 for c in chars if DEVANAGARI_RE.match(c)) / len(chars)


def caption_events(path: Path):
    data = json.loads(path.read_text(encoding="utf-8"))
    for event in data.get("events", []):
        segs = event.get("segs") or []
        text = normalize_text("".join(seg.get("utf8", "") for seg in segs))
        if not text:
            continue
        start_ms = event.get("tStartMs")
        if start_ms is None:
            continue
        dur_ms = event.get("dDurationMs")
        start = float(start_ms) / 1000.0
        end = start + (float(dur_ms) / 1000.0 if dur_ms else 0.0)
        yield {"start": start, "end": end, "text": text}


def chunk_events(events: list[dict], max_sec: float, max_chars: int, min_chars: int):
    chunk: list[dict] = []

    def flush():
        if not chunk:
            return None
        text = normalize_text(" ".join(item["text"] for item in chunk))
        if len(text) < min_chars or devanagari_ratio(text) < 0.55:
            return None
        start = chunk[0]["start"]
        end = max(item["end"] or item["start"] for item in chunk)
        if end <= start:
            end = chunk[-1]["start"]
        return {
            "segment_start_sec": round(start, 3),
            "segment_end_sec": round(end, 3),
            "duration_sec": round(end - start, 3),
            "text": text,
            "chars": len(text),
            "devanagari_ratio": round(devanagari_ratio(text), 4),
        }

    for event in events:
        candidate = chunk + [event]
        start = candidate[0]["start"]
        end = max(item["end"] or item["start"] for item in candidate)
        text = normalize_text(" ".join(item["text"] for item in candidate))
        if chunk and ((end - start) > max_sec or len(text) > max_chars):
            item = flush()
            if item:
                yield item
            chunk = [event]
        else:
            chunk = candidate
    item = flush()
    if item:
        yield item


def cap_overlaps(rows: list[dict]) -> list[dict]:
    capped: list[dict] = []
    rows = sorted(rows, key=lambda row: (row["video_id"], row["segment_start_sec"], row["segment_end_sec"]))
    by_video: dict[str, list[dict]] = {}
    for row in rows:
        by_video.setdefault(row["video_id"], []).append(row)
    for video_rows in by_video.values():
        for idx, row in enumerate(video_rows):
            row = dict(row)
            start = float(row["segment_start_sec"])
            end = float(row["segment_end_sec"])
            if idx + 1 < len(video_rows):
                end = min(end, float(video_rows[idx + 1]["segment_start_sec"]))
            row["raw_caption_duration_sec"] = row["duration_sec"]
            row["segment_end_sec"] = round(end, 3)
            row["duration_sec"] = round(max(0.0, end - start), 3)
            if row["duration_sec"] > 0:
                capped.append(row)
    return capped


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--caption-dir", required=True)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--max-sec", type=float, default=12.0)
    parser.add_argument("--max-chars", type=int, default=120)
    parser.add_argument("--min-chars", type=int, default=8)
    parser.add_argument("--allow-overlap", action="store_true")
    args = parser.parse_args()

    metadata = {}
    with open(args.manifest, encoding="utf-8") as f:
        for line in f:
            row = json.loads(line)
            metadata[row["video_id"]] = row

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    raw_hours = 0.0
    caption_files = 0
    files_with_segments = set()
    missing_metadata = 0
    empty_segment_files = []
    for caption_path in sorted(Path(args.caption_dir).glob("*.ne.json3")):
        caption_files += 1
        video_id = caption_path.name.split(".ne.json3")[0]
        meta = metadata.get(video_id, {})
        if not meta:
            missing_metadata += 1
        events = list(caption_events(caption_path))
        file_count = 0
        for idx, seg in enumerate(chunk_events(events, args.max_sec, args.max_chars, args.min_chars)):
            row = {
                "id": f"yt_{video_id}_{idx:06d}",
                "video_id": video_id,
                "source_url": meta.get("source_url") or f"https://www.youtube.com/watch?v={video_id}",
                "channel": meta.get("channel"),
                "channel_id": meta.get("channel_id"),
                "title": meta.get("title"),
                "caption_path": str(caption_path),
                "caption_kind": "native_auto_json3",
                "source": "youtube",
                "tier": "bronze_caption_segment",
                **seg,
            }
            rows.append(row)
            raw_hours += max(0.0, float(seg["duration_sec"])) / 3600.0
            file_count += 1
        if file_count:
            files_with_segments.add(video_id)
        else:
            empty_segment_files.append(video_id)

    if not args.allow_overlap:
        rows = cap_overlaps(rows)

    count = len(rows)
    hours = sum(max(0.0, float(row["duration_sec"])) for row in rows) / 3600.0
    with out.open("w", encoding="utf-8") as w:
        for row in rows:
            w.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    print(
        "wrote "
        f"segments={count} hours={hours:.3f} raw_caption_hours={raw_hours:.3f} "
        f"caption_files={caption_files} files_with_segments={len(files_with_segments)} "
        f"missing_metadata={missing_metadata} empty_segment_files={len(empty_segment_files)} out={out}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
