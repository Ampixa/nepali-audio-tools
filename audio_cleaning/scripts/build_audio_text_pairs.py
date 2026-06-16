#!/usr/bin/env python3
"""Build chapter/pending-chunk audio-text manifests from cleaned audio.

Bible Brain chapter text JSON does not include audio timestamps for the files
we have seen. This script does not invent chunk text; exact chunk text should
come from `build_exact_timed_audio_text_pairs.py` or a forced-aligner pass.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
from pathlib import Path
from typing import Any


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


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


def infer_book_chapter(path: Path) -> tuple[str, int]:
    match = re.search(r"([A-Z0-9]+)_([A-Z0-9]{3})_(\d{3})", str(path))
    if not match:
        raise SystemExit(f"could not infer book/chapter from {path}")
    return match.group(2), int(match.group(3))


def ffprobe_duration(path: Path) -> float | None:
    try:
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
    except Exception:
        return None


def find_text_row(text_manifest: Path, book_id: str, chapter: int) -> dict[str, Any]:
    for row in load_jsonl(text_manifest):
        if row.get("book_id") == book_id and int(row.get("chapter")) == chapter:
            return row
    raise SystemExit(f"no text row found for {book_id} {chapter} in {text_manifest}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cleaned-audio", type=Path, required=True)
    parser.add_argument("--text-manifest", type=Path, required=True)
    parser.add_argument("--chunk-manifest", type=Path, required=True)
    parser.add_argument("--chapter-jsonl", type=Path, required=True)
    parser.add_argument("--chapter-tsv", type=Path, required=True)
    parser.add_argument("--chapter-csv", type=Path, required=True)
    parser.add_argument("--chunk-jsonl", type=Path, required=True)
    parser.add_argument("--chunk-tsv", type=Path, required=True)
    parser.add_argument("--chunk-csv", type=Path, required=True)
    parser.add_argument("--chapter-only", action="store_true")
    args = parser.parse_args()

    cleaned = args.cleaned_audio.expanduser().resolve()
    book_id, chapter = infer_book_chapter(cleaned)
    text_row = find_text_row(args.text_manifest.expanduser(), book_id, chapter)
    chapter_text = text_row.get("chapter_text", "")
    duration = ffprobe_duration(cleaned)

    chapter_item = {
        "audio_filepath": str(cleaned),
        "text": chapter_text,
        "bible_id": text_row.get("bible_id"),
        "book_id": book_id,
        "chapter": chapter,
        "duration": duration,
        "text_source": text_row.get("text_path"),
        "pair_granularity": "chapter",
        "text_status": "exact_chapter_text_without_audio_timing",
    }
    chapter_fields = [
        "audio_filepath",
        "text",
        "bible_id",
        "book_id",
        "chapter",
        "duration",
        "text_source",
        "text_status",
    ]
    append_jsonl(args.chapter_jsonl, chapter_item)
    append_table(args.chapter_tsv, chapter_fields, chapter_item, "\t")
    append_table(args.chapter_csv, chapter_fields, chapter_item, ",")

    if args.chapter_only:
        return

    chunks = load_jsonl(args.chunk_manifest.expanduser())
    chunks.sort(key=lambda row: (float(row.get("start") or 0.0), float(row.get("end") or 0.0)))

    chunk_fields = [
        "audio_filepath",
        "text",
        "speaker_id",
        "duration",
        "start",
        "end",
        "source_audio",
        "bible_id",
        "book_id",
        "chapter",
        "text_source",
        "text_status",
    ]
    for row in chunks:
        row["text"] = ""
        row["text_status"] = "pending_timing_alignment"
        row["bible_id"] = text_row.get("bible_id")
        row["book_id"] = book_id
        row["chapter"] = chapter
        row["text_source"] = text_row.get("text_path")
        row["chapter_text"] = chapter_text
        append_jsonl(args.chunk_jsonl, row)
        append_table(args.chunk_tsv, chunk_fields, row, "\t")
        append_table(args.chunk_csv, chunk_fields, row, ",")


if __name__ == "__main__":
    main()
