#!/usr/bin/env python3
import argparse
import json
from collections import defaultdict
from pathlib import Path
from typing import Any


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def append_text(parts: list[str], value: str) -> None:
    value = " ".join(value.split())
    if value:
        parts.append(value)


def collect_text(obj: Any, parts: list[str]) -> None:
    if isinstance(obj, str):
        append_text(parts, obj)
        return
    if isinstance(obj, list):
        for item in obj:
            collect_text(item, parts)
        return
    if not isinstance(obj, dict):
        return

    if obj.get("type") == "mark":
        return
    if obj.get("type") == "graft":
        sequence = obj.get("sequence", {})
        if isinstance(sequence, dict) and sequence.get("type") in {"footnote", "crossReference"}:
            return

    collect_text(obj.get("content"), parts)
    collect_text(obj.get("sequence"), parts)
    collect_text(obj.get("blocks"), parts)


def iter_verse_wrappers(obj: Any):
    if isinstance(obj, list):
        for item in obj:
            yield from iter_verse_wrappers(item)
        return
    if not isinstance(obj, dict):
        return

    if obj.get("subtype") == "verses" and isinstance(obj.get("atts"), dict):
        number = obj["atts"].get("number")
        if number:
            yield obj
            return

    for key in ("content", "sequence", "blocks"):
        yield from iter_verse_wrappers(obj.get(key))


def extract_verses(data: Any) -> list[dict[str, str]]:
    if isinstance(data, list):
        verses = []
        for row in data:
            if not isinstance(row, dict):
                continue
            verse = row.get("verse_start") or row.get("verse") or row.get("verse_id")
            text = row.get("verse_text") or row.get("text") or row.get("content")
            if verse is not None and text:
                verses.append({"verse": str(verse), "text": " ".join(str(text).split())})
        if verses:
            return verses

    verses = []
    for wrapper in iter_verse_wrappers(data):
        parts: list[str] = []
        collect_text(wrapper.get("content"), parts)
        text = " ".join(parts)
        if text:
            verses.append({"verse": str(wrapper["atts"]["number"]), "text": text})
    return verses


def read_text_file(path: Path) -> tuple[list[dict[str, str]], str]:
    data = json.loads(path.read_text(encoding="utf-8"))
    verses = extract_verses(data)
    chapter_text = " ".join(f'{item["verse"]}. {item["text"]}' for item in verses)
    return verses, chapter_text


def text_preference(row: dict[str, Any]) -> tuple[int, str]:
    fileset_type = row.get("fileset_type", "")
    rank = {"text_json": 0, "text_plain": 1, "text_usx": 2}.get(fileset_type, 9)
    return rank, row.get("fileset_id", "")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build chapter-level plain-text manifests from a Bible Brain download directory."
    )
    parser.add_argument("bible_dir", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()

    bible_dir = args.bible_dir.expanduser().resolve()
    meta_dir = bible_dir / "metadata"
    text_rows = load_jsonl(meta_dir / "text_manifest.jsonl")
    audio_rows = load_jsonl(meta_dir / "audio_manifest.jsonl")
    out_path = args.out or (meta_dir / "chapter_text_manifest.jsonl")

    by_chapter: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
    for row in text_rows:
        path = Path(row.get("path", ""))
        if not path.exists():
            continue
        by_chapter[(row["book_id"], int(row["chapter"]))].append(row)

    audio_by_chapter: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
    for row in audio_rows:
        audio_by_chapter[(row["book_id"], int(row["chapter"]))].append(row)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with out_path.open("w", encoding="utf-8") as handle:
        for key in sorted(by_chapter):
            candidates = sorted(by_chapter[key], key=text_preference)
            row = candidates[0]
            text_path = Path(row["path"]).resolve()
            verses, chapter_text = read_text_file(text_path)
            item = {
                "bible_id": row.get("bible_id"),
                "book_id": row.get("book_id"),
                "chapter": int(row.get("chapter")),
                "fileset_id": row.get("fileset_id"),
                "fileset_type": row.get("fileset_type"),
                "text_path": str(text_path),
                "verse_count": len(verses),
                "chapter_text": chapter_text,
                "verses": verses,
                "audio": audio_by_chapter.get(key, []),
            }
            handle.write(json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n")
            count += 1

    print(f"wrote {count} chapter text rows to {out_path}")


if __name__ == "__main__":
    main()
