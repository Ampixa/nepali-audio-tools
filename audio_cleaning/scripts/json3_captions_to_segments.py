#!/usr/bin/env python3
"""Convert YouTube json3 captions into cleaned timed transcript segments."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path


DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
SPACE_RE = re.compile(r"\s+")
SPEAKER_RE = re.compile(r"^\s*(?:>>+|[A-Zअ-ह०-९][^:]{0,30}:)\s*")
BRACKET_RE = re.compile(r"\[[^\]]+\]|\([^\)]*(?:music|applause|laughter|संगीत|ताली)[^\)]*\)", re.I)
PIPELINE_VERSION = "youtube_json3_segments_v2"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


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
    parser.add_argument("--summary")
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
    raw_hours_by_video: dict[str, float] = defaultdict(float)
    caption_files = 0
    caption_file_records = []
    files_with_segments = set()
    missing_metadata = 0
    empty_segment_files = []
    generated_at = datetime.now(timezone.utc).isoformat()
    for caption_path in sorted(Path(args.caption_dir).glob("*.ne.json3")):
        caption_files += 1
        video_id = caption_path.name.split(".ne.json3")[0]
        meta = metadata.get(video_id, {})
        caption_sha256 = sha256_file(caption_path)
        caption_file_records.append(
            {
                "video_id": video_id,
                "path": str(caption_path.resolve()),
                "bytes": caption_path.stat().st_size,
                "sha256": caption_sha256,
            }
        )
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
                "caption_sha256": caption_sha256,
                "caption_lang": "ne",
                "caption_kind": "native_auto_json3",
                "transcript_source": meta.get("transcript_source") or "youtube_auto_caption",
                "transcript_language": "ne",
                "transcript_status": "segmented_unverified",
                "source": "youtube",
                "tier": "bronze_caption_segment",
                "speaker_global_id": None,
                "speaker_identity_quality": "unassigned_metadata_stage",
                "primary_voice_gender": meta.get("primary_voice_gender"),
                "speaker_structure": meta.get("speaker_structure"),
                "license": meta.get("license"),
                "rights_status": meta.get("rights_status", "unknown_do_not_train"),
                "rights_evidence_url": meta.get("rights_evidence_url"),
                "audio_available": False,
                "audio_ref": None,
                "retrieved_at": meta.get("retrieved_at"),
                "segmented_at": generated_at,
                "source_manifest_revision": meta.get("source_manifest_revision"),
                "metadata_pipeline_version": meta.get("pipeline_version"),
                "pipeline_version": PIPELINE_VERSION,
                **seg,
            }
            rows.append(row)
            raw_hours += max(0.0, float(seg["duration_sec"])) / 3600.0
            raw_hours_by_video[video_id] += max(0.0, float(seg["duration_sec"])) / 3600.0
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
    if args.summary:
        by_video: dict[str, list[dict]] = defaultdict(list)
        for row in rows:
            by_video[row["video_id"]].append(row)
        per_video = []
        for video_id, video_rows in sorted(by_video.items()):
            segment_hours = sum(float(row["duration_sec"]) for row in video_rows) / 3600.0
            source_hours = float(metadata.get(video_id, {}).get("duration_sec") or 0.0) / 3600.0
            per_video.append(
                {
                    "video_id": video_id,
                    "segments": len(video_rows),
                    "segment_hours": round(segment_hours, 6),
                    "raw_caption_hours": round(raw_hours_by_video[video_id], 6),
                    "source_hours": round(source_hours, 6),
                    "timed_coverage": round(segment_hours / source_hours, 6) if source_hours else None,
                    "exact_duplicate_rows": sum(
                        count - 1
                        for count in Counter(row["text"] for row in video_rows).values()
                        if count > 1
                    ),
                }
            )
        text_counts = Counter(row["text"] for row in rows)
        summary = {
            "status": "complete" if not missing_metadata and not empty_segment_files else "complete_with_gaps",
            "pipeline_version": PIPELINE_VERSION,
            "generated_at": generated_at,
            "manifest": str(Path(args.manifest).resolve()),
            "manifest_sha256": sha256_file(Path(args.manifest)),
            "caption_files": caption_file_records,
            "caption_file_count": caption_files,
            "files_with_segments": len(files_with_segments),
            "missing_metadata": missing_metadata,
            "empty_segment_video_ids": sorted(empty_segment_files),
            "segments": count,
            "segment_hours": round(hours, 6),
            "raw_caption_hours": round(raw_hours, 6),
            "exact_duplicate_rows": sum(count - 1 for count in text_counts.values() if count > 1),
            "rights_status_counts": dict(sorted(Counter(row["rights_status"] for row in rows).items())),
            "per_video": per_video,
            "out": str(out.resolve()),
            "out_sha256": sha256_file(out),
        }
        summary_path = Path(args.summary)
        summary_path.parent.mkdir(parents=True, exist_ok=True)
        summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(
        "wrote "
        f"segments={count} hours={hours:.3f} raw_caption_hours={raw_hours:.3f} "
        f"caption_files={caption_files} files_with_segments={len(files_with_segments)} "
        f"missing_metadata={missing_metadata} empty_segment_files={len(empty_segment_files)} out={out}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
