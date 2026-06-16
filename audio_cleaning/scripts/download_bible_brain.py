#!/usr/bin/env python3
"""Download Bible Brain audio/text by language or Bible id.

The script is intentionally conservative: it uses the public Bible Brain API,
downloads chapter files one at a time by default, and skips files that already
exist with the expected size.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Iterable


DEFAULT_API_BASE = "https://4.dbt.io/api"
DEFAULT_API_KEY = os.environ.get("BIBLE_BRAIN_API_KEY", "e4a78850aaa914bea244b6482d6a0cc2")
USER_AGENT = "noiseremover-bible-brain-downloader/0.1"


def log(message: str) -> None:
    print(message, flush=True)


def safe_name(value: str) -> str:
    cleaned = []
    for char in value:
        if char.isalnum() or char in ("-", "_", "."):
            cleaned.append(char)
        elif char.isspace():
            cleaned.append("_")
        else:
            cleaned.append("_")
    result = "".join(cleaned).strip("._")
    return result or "unknown"


def request_json(url: str, retries: int, sleep: float) -> Any:
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(request, timeout=60) as response:
                return json.loads(response.read().decode("utf-8"))
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            last_error = exc
            if isinstance(exc, urllib.error.HTTPError) and exc.code == 404:
                raise
            wait = sleep * attempt
            log(f"retry {attempt}/{retries} after API error: {exc}; sleeping {wait:.1f}s")
            time.sleep(wait)
    assert last_error is not None
    raise last_error


def api_url(base: str, path: str, key: str, params: dict[str, Any] | None = None) -> str:
    query = {"key": key, "v": 4}
    if params:
        query.update({name: value for name, value in params.items() if value is not None})
    return f"{base.rstrip('/')}/{path.lstrip('/')}?{urllib.parse.urlencode(query)}"


def fetch_bibles(base: str, key: str, iso: str, media: str, retries: int, sleep: float) -> list[dict[str, Any]]:
    url = api_url(base, "/bibles", key, {"language_code": iso, "media": media, "limit": 100})
    data = request_json(url, retries, sleep)
    return data.get("data", [])


def fetch_bible(base: str, key: str, bible_id: str, retries: int, sleep: float) -> dict[str, Any]:
    url = api_url(base, f"/bibles/{bible_id}", key)
    data = request_json(url, retries, sleep)
    return data["data"]


def fetch_chapter(base: str, key: str, fileset_id: str, book_id: str, chapter: int, retries: int, sleep: float) -> Any:
    url = api_url(base, f"/bibles/filesets/{fileset_id}/{book_id}/{chapter}", key)
    data = request_json(url, retries, sleep)
    return data


def fetch_timestamps(
    base: str, key: str, fileset_id: str, book_id: str, chapter: int, retries: int, sleep: float
) -> list[dict[str, Any]]:
    url = api_url(base, f"/timestamps/{fileset_id}/{book_id}/{chapter}", key)
    data = request_json(url, retries, sleep)
    if isinstance(data, dict):
        rows = data.get("data") or []
    else:
        rows = data or []
    return rows if isinstance(rows, list) else []


def fetch_timestamp_filesets(base: str, key: str, retries: int, sleep: float) -> set[str]:
    url = api_url(base, "/timestamps", key)
    data = request_json(url, retries, sleep)
    if isinstance(data, dict):
        rows = data.get("data") or []
    else:
        rows = data or []
    filesets: set[str] = set()
    for row in rows:
        if isinstance(row, str):
            filesets.add(row)
        elif isinstance(row, dict):
            fileset_id = row.get("fileset_id") or row.get("id") or row.get("fileset")
            if fileset_id:
                filesets.add(str(fileset_id))
    return filesets


def download_file(url: str, destination: Path, expected_size: int | None, retries: int, sleep: float) -> str:
    if destination.exists() and destination.stat().st_size > 0:
        if expected_size and destination.stat().st_size != expected_size:
            log(
                f"warning: keeping existing {destination.name}; "
                f"size {destination.stat().st_size} differs from API expected {expected_size}"
            )
        return "skipped"

    destination.parent.mkdir(parents=True, exist_ok=True)
    part_path = destination.with_suffix(destination.suffix + ".part")
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(request, timeout=120) as response, part_path.open("wb") as handle:
                content_length = response.headers.get("Content-Length")
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    handle.write(chunk)
            actual_size = part_path.stat().st_size
            if content_length and actual_size != int(content_length):
                raise IOError(f"content-length mismatch: got {actual_size}, expected {content_length}")
            if expected_size and actual_size != expected_size:
                log(f"warning: API size mismatch for {destination.name}: got {actual_size}, API expected {expected_size}")
            part_path.replace(destination)
            return "downloaded"
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, IOError) as exc:
            last_error = exc
            wait = sleep * attempt
            log(f"retry {attempt}/{retries} after download error: {exc}; sleeping {wait:.1f}s")
            time.sleep(wait)
    assert last_error is not None
    raise last_error


def iter_dbp_filesets(bible: dict[str, Any]) -> Iterable[dict[str, Any]]:
    filesets = bible.get("filesets", {})
    if isinstance(filesets, dict):
        for fileset in filesets.get("dbp-prod", []):
            yield fileset
    elif isinstance(filesets, list):
        yield from filesets


def preferred_audio_filesets(bible: dict[str, Any]) -> list[dict[str, Any]]:
    filesets = []
    for fileset in iter_dbp_filesets(bible):
        fileset_type = str(fileset.get("type", ""))
        codec = str(fileset.get("codec", "")).lower()
        bitrate = str(fileset.get("bitrate", "")).lower()
        if fileset_type not in {"audio", "audio_drama"}:
            continue
        if codec != "mp3" or bitrate == "16kbps":
            continue
        filesets.append(fileset)
    return filesets


def preferred_text_filesets(bible: dict[str, Any], wanted: set[str]) -> list[dict[str, Any]]:
    return [fileset for fileset in iter_dbp_filesets(bible) if fileset.get("type") in wanted]


def parse_chapter_filter(spec: str | None) -> set[int] | None:
    if not spec:
        return None
    chapters: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            start_text, end_text = part.split("-", 1)
            start = int(start_text)
            end = int(end_text)
            if end < start:
                raise ValueError(f"invalid chapter range: {part}")
            chapters.update(range(start, end + 1))
        else:
            chapters.add(int(part))
    return chapters


def read_country_rows(tsv_path: Path, country: str, iso: str | None) -> list[dict[str, str]]:
    with tsv_path.open("r", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle, delimiter="\t"))
    rows = [row for row in rows if row.get("country") == country]
    if iso:
        rows = [row for row in rows if row.get("iso") == iso]
    return rows


def append_jsonl(path: Path, item: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n")


def save_json(path: Path, item: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(item, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")


def chapter_stem(book: dict[str, Any], chapter: int) -> str:
    order = str(book.get("book_seq") or book.get("book_order") or "")
    book_id = book["book_id"]
    if order:
        return f"{safe_name(order)}_{book_id}_{chapter:03d}"
    return f"{book_id}_{chapter:03d}"


def books_for_fileset(books: list[dict[str, Any]], fileset: dict[str, Any]) -> list[dict[str, Any]]:
    size = str(fileset.get("size") or "").upper()
    if size.startswith("NT"):
        return [book for book in books if book.get("testament") == "NT"]
    if size.startswith("OT"):
        return [book for book in books if book.get("testament") == "OT"]
    return books


def collect_targets(args: argparse.Namespace) -> list[str]:
    if args.bible:
        return args.bible
    rows = read_country_rows(Path(args.tsv), args.country, args.iso)
    bible_ids = []
    for row in rows:
        bible_id = row.get("bible_id")
        if bible_id and bible_id not in bible_ids:
            bible_ids.append(bible_id)
    return bible_ids


def download_bible(args: argparse.Namespace, bible_id: str) -> None:
    out_root = Path(args.out).expanduser()
    bible = fetch_bible(args.api_base, args.api_key, bible_id, args.retries, args.sleep)
    book_filter = {book.upper() for book in args.books} if args.books else None
    chapter_filter = parse_chapter_filter(args.chapters)
    audio_fileset_filter = {fileset.upper() for fileset in args.audio_filesets} if args.audio_filesets else None

    iso = bible.get("iso") or args.iso or "unknown"
    language = safe_name(bible.get("language") or iso)
    bible_dir = out_root / iso / f"{bible_id}_{language}"
    meta_dir = bible_dir / "metadata"
    save_json(meta_dir / "bible.json", bible)

    books = bible.get("books", [])
    audio_filesets = preferred_audio_filesets(bible)
    text_filesets = preferred_text_filesets(bible, set(args.text_types))
    timed_filesets: set[str] = set()
    if args.prefer_timed_audio_filesets:
        try:
            timed_filesets = fetch_timestamp_filesets(args.api_base, args.api_key, args.retries, args.sleep)
        except Exception as exc:
            log(f"warning: could not fetch timestamp fileset list: {exc}")
    if args.prefer_timed_audio_filesets:
        audio_filesets = sorted(
            audio_filesets,
            key=lambda item: (
                item.get("id") not in timed_filesets,
                item.get("type") != "audio_drama",
                item.get("id", ""),
            ),
        )
    if args.max_audio_filesets and args.max_audio_filesets > 0:
        audio_filesets = audio_filesets[: args.max_audio_filesets]

    if args.audio:
        log(f"{bible_id}: {len(audio_filesets)} audio fileset(s), {len(books)} book(s)")
        for fileset in audio_filesets:
            fileset_id = fileset["id"]
            if audio_fileset_filter and fileset_id.upper() not in audio_fileset_filter:
                continue
            ext = fileset.get("container") or "mp3"
            for book in books_for_fileset(books, fileset):
                if book_filter and book["book_id"].upper() not in book_filter:
                    continue
                for chapter in book.get("chapters", []):
                    chapter_int = int(chapter)
                    if chapter_filter and chapter_int not in chapter_filter:
                        continue
                    stem = chapter_stem(book, int(chapter))
                    dest = bible_dir / "audio" / fileset_id / book["book_id"] / f"{stem}.{ext}"
                    try:
                        chapter_info = fetch_chapter(
                            args.api_base, args.api_key, fileset_id, book["book_id"], int(chapter), args.retries, args.sleep
                        )
                        rows = chapter_info.get("data") or []
                        if not rows:
                            raise RuntimeError("empty chapter response")
                        row = rows[0]
                        status = download_file(
                            row["path"], dest, row.get("filesize_in_bytes"), args.retries, args.sleep
                        )
                        append_jsonl(
                            meta_dir / "audio_manifest.jsonl",
                            {
                                "status": status,
                                "bible_id": bible_id,
                                "fileset_id": fileset_id,
                                "book_id": book["book_id"],
                                "chapter": int(chapter),
                                "duration": row.get("duration"),
                                "filesize_in_bytes": row.get("filesize_in_bytes"),
                                "path": str(dest),
                            },
                        )
                        if args.timestamps:
                            timing_dest = bible_dir / "timing" / fileset_id / book["book_id"] / f"{stem}.json"
                            try:
                                if timing_dest.exists() and timing_dest.stat().st_size > 0:
                                    timing_status = "skipped"
                                else:
                                    timing_rows = fetch_timestamps(
                                        args.api_base,
                                        args.api_key,
                                        fileset_id,
                                        book["book_id"],
                                        int(chapter),
                                        args.retries,
                                        args.sleep,
                                    )
                                    timing_status = "downloaded" if timing_rows else "empty"
                                    save_json(timing_dest, timing_rows)
                            except Exception as exc:
                                timing_status = "unavailable"
                                append_jsonl(
                                    meta_dir / "errors.jsonl",
                                    {
                                        "kind": "timing",
                                        "bible_id": bible_id,
                                        "fileset_id": fileset_id,
                                        "book_id": book["book_id"],
                                        "chapter": int(chapter),
                                        "error": str(exc),
                                    },
                                )
                            append_jsonl(
                                meta_dir / "timing_manifest.jsonl",
                                {
                                    "status": timing_status,
                                    "bible_id": bible_id,
                                    "fileset_id": fileset_id,
                                    "book_id": book["book_id"],
                                    "chapter": int(chapter),
                                    "path": str(timing_dest),
                                },
                            )
                        if status == "downloaded":
                            log(f"audio {bible_id}/{fileset_id} {book['book_id']} {chapter}: {dest.name}")
                        if args.sleep:
                            time.sleep(args.sleep)
                    except Exception as exc:
                        append_jsonl(
                            meta_dir / "errors.jsonl",
                            {
                                "kind": "audio",
                                "bible_id": bible_id,
                                "fileset_id": fileset_id,
                                "book_id": book["book_id"],
                                "chapter": int(chapter),
                                "error": str(exc),
                            },
                        )
                        log(f"ERROR audio {bible_id}/{fileset_id} {book['book_id']} {chapter}: {exc}")

    if args.text:
        log(f"{bible_id}: {len(text_filesets)} text fileset(s), {len(books)} book(s)")
        for fileset in text_filesets:
            fileset_id = fileset["id"]
            fileset_type = fileset.get("type")
            for book in books_for_fileset(books, fileset):
                if book_filter and book["book_id"].upper() not in book_filter:
                    continue
                for chapter in book.get("chapters", []):
                    chapter_int = int(chapter)
                    if chapter_filter and chapter_int not in chapter_filter:
                        continue
                    stem = chapter_stem(book, int(chapter))
                    ext = "json" if fileset_type in {"text_plain", "text_json"} else "xml"
                    dest = bible_dir / "text" / fileset_id / book["book_id"] / f"{stem}.{ext}"
                    if dest.exists() and dest.stat().st_size > 0:
                        continue
                    try:
                        chapter_info = fetch_chapter(
                            args.api_base, args.api_key, fileset_id, book["book_id"], int(chapter), args.retries, args.sleep
                        )
                        rows = chapter_info.get("data") or []
                        if fileset_type == "text_plain":
                            save_json(dest, rows)
                        else:
                            if not rows:
                                raise RuntimeError("empty chapter response")
                            row = rows[0]
                            status = download_file(
                                row["path"], dest, row.get("filesize_in_bytes"), args.retries, args.sleep
                            )
                            if status == "skipped":
                                continue
                        append_jsonl(
                            meta_dir / "text_manifest.jsonl",
                            {
                                "status": "downloaded",
                                "bible_id": bible_id,
                                "fileset_id": fileset_id,
                                "fileset_type": fileset_type,
                                "book_id": book["book_id"],
                                "chapter": int(chapter),
                                "path": str(dest),
                            },
                        )
                        log(f"text {bible_id}/{fileset_id} {book['book_id']} {chapter}: {dest.name}")
                        if args.sleep:
                            time.sleep(args.sleep)
                    except Exception as exc:
                        append_jsonl(
                            meta_dir / "errors.jsonl",
                            {
                                "kind": "text",
                                "bible_id": bible_id,
                                "fileset_id": fileset_id,
                                "book_id": book["book_id"],
                                "chapter": int(chapter),
                                "error": str(exc),
                            },
                        )
                        log(f"ERROR text {bible_id}/{fileset_id} {book['book_id']} {chapter}: {exc}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tsv", default="/Users/cdjk/Downloads/bible_recordings.tsv")
    parser.add_argument("--out", default="/Volumes/TRANSCEND/bible_brain_nepal")
    parser.add_argument("--iso", default=None, help="ISO language code from the TSV, e.g. lif")
    parser.add_argument("--bible", nargs="*", default=None, help="Specific Bible ids, e.g. LIFWBT LIFDPI")
    parser.add_argument(
        "--all-nepal",
        action="store_true",
        help="Download every Nepal Bible id from the TSV. Equivalent to --country Nepal without --iso/--bible.",
    )
    parser.add_argument("--country", default="Nepal", help="Country filter used with --all-nepal or --iso")
    parser.add_argument("--books", nargs="*", default=None, help="Optional book id filter, e.g. MAT JHN REV")
    parser.add_argument("--chapters", default=None, help="Optional chapter filter, e.g. 1,2,5-8")
    parser.add_argument(
        "--audio-filesets",
        nargs="*",
        default=None,
        help="Optional audio fileset id filter, e.g. LIFWBTN2DA",
    )
    parser.add_argument(
        "--max-audio-filesets",
        type=int,
        default=0,
        help="Cap the number of preferred audio filesets per Bible after sorting. 0 means no cap.",
    )
    parser.add_argument(
        "--prefer-timed-audio-filesets",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Prefer audio filesets advertised by Bible Brain's /timestamps endpoint.",
    )
    parser.add_argument("--api-base", default=DEFAULT_API_BASE)
    parser.add_argument("--api-key", default=DEFAULT_API_KEY)
    parser.add_argument("--retries", type=int, default=5)
    parser.add_argument("--sleep", type=float, default=0.2, help="Seconds between API/download operations")
    parser.add_argument("--audio", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--text", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument(
        "--timestamps",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Download Bible Brain verse-timing JSON for audio filesets when available.",
    )
    parser.add_argument(
        "--text-types",
        nargs="+",
        default=["text_json", "text_plain"],
        choices=["text_json", "text_plain", "text_usx"],
        help="Text fileset types to download when available",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.all_nepal:
        args.country = "Nepal"
    if not args.iso and not args.bible and not args.all_nepal:
        raise SystemExit("Use --iso, --bible, or --all-nepal.")
    targets = collect_targets(args)
    if not targets:
        raise SystemExit("No Bible ids matched.")
    log(f"target bibles: {', '.join(targets)}")
    for bible_id in targets:
        download_bible(args, bible_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
