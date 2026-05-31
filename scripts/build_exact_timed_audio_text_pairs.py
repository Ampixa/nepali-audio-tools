#!/usr/bin/env python3
"""Cut cleaned chapter audio into exact Bible Brain timestamped text chunks."""

from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
from pathlib import Path
from typing import Any


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def append_jsonl(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def append_table(path: Path, fieldnames: list[str], row: dict[str, Any], delimiter: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    write_header = not path.exists() or path.stat().st_size == 0
    with path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=fieldnames,
            delimiter=delimiter,
            lineterminator="\n",
            extrasaction="ignore",
        )
        if write_header:
            writer.writeheader()
        writer.writerow(row)


def safe_name(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("_") or "item"


def infer_book_chapter(path: Path) -> tuple[str, int]:
    match = re.search(r"([A-Z0-9]+)_([A-Z0-9]{3})_(\d{3})", str(path))
    if not match:
        raise SystemExit(f"could not infer book/chapter from {path}")
    return match.group(2), int(match.group(3))


def ffprobe_duration(path: Path) -> float:
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        check=True,
        text=True,
        capture_output=True,
    )
    return float(result.stdout.strip())


def ffmpeg_cut(source: Path, target: Path, start: float, duration: float, sample_rate: int) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-nostdin",
            "-ss",
            f"{start:.3f}",
            "-t",
            f"{duration:.3f}",
            "-i",
            str(source),
            "-ac",
            "1",
            "-ar",
            str(sample_rate),
            str(target),
        ],
        check=True,
    )


def find_text_row(text_manifest: Path, book_id: str, chapter: int) -> dict[str, Any]:
    for row in load_jsonl(text_manifest):
        if row.get("book_id") == book_id and int(row.get("chapter")) == chapter:
            return row
    raise SystemExit(f"no text row found for {book_id} {chapter} in {text_manifest}")


def verse_text_map(text_row: dict[str, Any]) -> dict[str, str]:
    grouped: dict[str, list[str]] = {}
    for item in text_row.get("verses") or []:
        verse = str(item.get("verse") or "").strip()
        text = " ".join(str(item.get("text") or "").split())
        if not verse or not text:
            continue
        grouped.setdefault(verse, []).append(text)
    return {verse: " ".join(parts) for verse, parts in grouped.items()}


def normalized_verse(value: Any) -> str:
    text = str(value or "").strip()
    if "." in text:
        text = text.split(".", 1)[0]
    return text


def timing_intervals(timing_rows: list[dict[str, Any]], chapter_duration: float) -> list[dict[str, Any]]:
    starts: list[dict[str, Any]] = []
    for row in timing_rows:
        timestamp = row.get("timestamp")
        if timestamp is None:
            continue
        try:
            start = float(timestamp)
        except (TypeError, ValueError):
            continue
        verse = normalized_verse(row.get("verse_start") or row.get("verse_start_alt"))
        if not verse:
            continue
        starts.append({"verse": verse, "start": start, "raw": row})

    starts.sort(key=lambda item: (item["start"], item["verse"]))
    intervals: list[dict[str, Any]] = []
    for index, item in enumerate(starts):
        next_start = starts[index + 1]["start"] if index + 1 < len(starts) else chapter_duration
        end = min(max(next_start, item["start"]), chapter_duration)
        if end > item["start"]:
            item["end"] = end
            item["duration"] = end - item["start"]
            intervals.append(item)
    return intervals


def overlap(a_start: float, a_end: float, b_start: float, b_end: float) -> float:
    return max(0.0, min(a_end, b_end) - max(a_start, b_start))


def speaker_for_interval(interval: dict[str, Any], diarization_rows: list[dict[str, Any]]) -> dict[str, Any]:
    scores: dict[str, float] = {}
    for row in diarization_rows:
        speaker = str(row.get("speaker_id") or "")
        if not speaker:
            continue
        amount = overlap(
            float(interval["start"]),
            float(interval["end"]),
            float(row.get("start") or 0.0),
            float(row.get("end") or 0.0),
        )
        if amount > 0:
            scores[speaker] = scores.get(speaker, 0.0) + amount
    if not scores:
        return {"speaker_id": "", "speaker_ids": "", "speaker_overlap": 0.0, "speaker_count": 0}
    speaker_id, speaker_overlap = max(scores.items(), key=lambda item: item[1])
    return {
        "speaker_id": speaker_id,
        "speaker_ids": ",".join(sorted(scores)),
        "speaker_overlap": round(speaker_overlap, 3),
        "speaker_count": len(scores),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cleaned-audio", type=Path, required=True)
    parser.add_argument("--text-manifest", type=Path, required=True)
    parser.add_argument("--timing-json", type=Path, required=True)
    parser.add_argument("--diarization-manifest", type=Path)
    parser.add_argument("--segments-dir", type=Path, required=True)
    parser.add_argument("--chunk-jsonl", type=Path, required=True)
    parser.add_argument("--chunk-tsv", type=Path, required=True)
    parser.add_argument("--chunk-csv", type=Path, required=True)
    parser.add_argument("--sample-rate", type=int, default=24000)
    parser.add_argument("--min-duration", type=float, default=0.2)
    args = parser.parse_args()

    cleaned = args.cleaned_audio.expanduser().resolve()
    text_manifest = args.text_manifest.expanduser().resolve()
    timing_json = args.timing_json.expanduser().resolve()
    diarization_manifest = args.diarization_manifest.expanduser().resolve() if args.diarization_manifest else None

    book_id, chapter = infer_book_chapter(cleaned)
    text_row = find_text_row(text_manifest, book_id, chapter)
    text_by_verse = verse_text_map(text_row)
    chapter_duration = ffprobe_duration(cleaned)
    timing_rows = load_json(timing_json)
    if not isinstance(timing_rows, list) or not timing_rows:
        raise SystemExit(f"no timing rows in {timing_json}")

    diarization_rows = load_jsonl(diarization_manifest) if diarization_manifest else []
    intervals = timing_intervals(timing_rows, chapter_duration)
    stem = safe_name(cleaned.stem)
    fields = [
        "audio_filepath",
        "text",
        "speaker_id",
        "speaker_ids",
        "speaker_count",
        "speaker_overlap",
        "duration",
        "start",
        "end",
        "source_audio",
        "bible_id",
        "book_id",
        "chapter",
        "verse",
        "text_source",
        "timing_source",
        "text_status",
    ]

    written = 0
    for interval in intervals:
        verse = interval["verse"]
        text = text_by_verse.get(verse, "")
        if not text:
            continue
        duration = float(interval["duration"])
        if duration < args.min_duration:
            continue
        filename = f"{stem}_verse_{int(chapter):03d}_{safe_name(verse)}_{int(interval['start'] * 1000):010d}_{int(interval['end'] * 1000):010d}.wav"
        target = args.segments_dir / f"{book_id}_{int(chapter):03d}" / filename
        ffmpeg_cut(cleaned, target, float(interval["start"]), duration, args.sample_rate)
        speaker = speaker_for_interval(interval, diarization_rows)
        row = {
            "audio_filepath": str(target.resolve()),
            "text": text,
            **speaker,
            "duration": round(duration, 3),
            "start": round(float(interval["start"]), 3),
            "end": round(float(interval["end"]), 3),
            "source_audio": str(cleaned),
            "bible_id": text_row.get("bible_id"),
            "book_id": book_id,
            "chapter": int(chapter),
            "verse": verse,
            "text_source": text_row.get("text_path"),
            "timing_source": str(timing_json),
            "text_status": "exact_verse_timing_from_bible_brain",
        }
        append_jsonl(args.chunk_jsonl, row)
        append_table(args.chunk_tsv, fields, row, "\t")
        append_table(args.chunk_csv, fields, row, ",")
        written += 1

    if written == 0:
        raise SystemExit(f"no exact timed chunks written for {cleaned}")
    print(f"wrote {written} exact timed chunks from {cleaned}")


if __name__ == "__main__":
    main()
