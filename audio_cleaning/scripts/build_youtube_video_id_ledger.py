#!/usr/bin/env python3
"""Build a provenance-preserving exclusion ledger for prior YouTube videos."""

from __future__ import annotations

import argparse
import csv
import fnmatch
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import parse_qs, urlparse


VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
URL_FIELDS = ("source_url", "webpage_url", "url")
SUPPORTED_SUFFIXES = {".archive", ".csv", ".json", ".jsonl", ".parquet", ".tsv"}


def valid_video_id(value: Any) -> str | None:
    candidate = str(value or "").strip()
    return candidate if VIDEO_ID_RE.fullmatch(candidate) else None


def video_id_from_url(value: Any) -> str | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    parsed = urlparse(raw)
    host = parsed.netloc.lower().removeprefix("www.")
    candidate: str | None = None
    if host in {"youtube.com", "m.youtube.com", "music.youtube.com"}:
        if parsed.path == "/watch":
            candidate = (parse_qs(parsed.query).get("v") or [None])[0]
        elif parsed.path.startswith(("/shorts/", "/live/", "/embed/")):
            candidate = parsed.path.split("/", 2)[2].split("/", 1)[0]
    elif host == "youtu.be":
        candidate = parsed.path.lstrip("/").split("/", 1)[0]
    return valid_video_id(candidate)


def ids_from_mapping(row: dict[str, Any]) -> set[str]:
    ids: set[str] = set()
    direct = valid_video_id(row.get("video_id"))
    if direct:
        ids.add(direct)
    for field in URL_FIELDS:
        parsed = video_id_from_url(row.get(field))
        if parsed:
            ids.add(parsed)
    return ids


def iter_nested_mappings(value: Any) -> Iterable[dict[str, Any]]:
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from iter_nested_mappings(child)
    elif isinstance(value, list):
        for child in value:
            yield from iter_nested_mappings(child)


def read_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    with path.open(encoding="utf-8") as f:
        for line_number, line in enumerate(f, 1):
            if not line.strip():
                continue
            value = json.loads(line)
            if not isinstance(value, dict):
                raise ValueError(f"{path}:{line_number}: expected a JSON object")
            yield value


def read_json(path: Path) -> Iterable[dict[str, Any]]:
    with path.open(encoding="utf-8") as f:
        yield from iter_nested_mappings(json.load(f))


def read_delimited(path: Path) -> Iterable[dict[str, Any]]:
    delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    with path.open(encoding="utf-8", newline="") as f:
        yield from csv.DictReader(f, delimiter=delimiter)


def read_archive(path: Path) -> Iterable[dict[str, Any]]:
    with path.open(encoding="utf-8") as f:
        for line in f:
            parts = line.strip().split()
            if not parts:
                continue
            candidate = parts[-1]
            yield {"video_id": candidate}


def read_parquet(path: Path) -> Iterable[dict[str, Any]]:
    try:
        import pyarrow.parquet as pq
    except ImportError as exc:
        raise RuntimeError("pyarrow is required to scan parquet inputs") from exc

    parquet = pq.ParquetFile(path)
    columns = [name for name in ("video_id", *URL_FIELDS) if name in parquet.schema_arrow.names]
    if not columns:
        return
    for batch in parquet.iter_batches(columns=columns):
        yield from batch.to_pylist()


def input_files(inputs: list[Path], exclude_path_globs: list[str]) -> tuple[list[Path], list[Path]]:
    files: set[Path] = set()
    for item in inputs:
        if item.is_file() and item.suffix.lower() in SUPPORTED_SUFFIXES:
            files.add(item.resolve())
        elif item.is_dir():
            files.update(
                path.resolve()
                for path in item.rglob("*")
                if path.suffix.lower() in SUPPORTED_SUFFIXES and path.is_file()
            )
        else:
            raise FileNotFoundError(f"input does not exist or is unsupported: {item}")
    excluded = sorted(
        path for path in files if any(fnmatch.fnmatch(str(path), pattern) for pattern in exclude_path_globs)
    )
    return sorted(files - set(excluded)), excluded


def rows_for_file(path: Path) -> Iterable[dict[str, Any]]:
    suffix = path.suffix.lower()
    if suffix == ".jsonl":
        return read_jsonl(path)
    if suffix == ".json":
        return read_json(path)
    if suffix in {".csv", ".tsv"}:
        return read_delimited(path)
    if suffix == ".archive":
        return read_archive(path)
    if suffix == ".parquet":
        return read_parquet(path)
    raise ValueError(f"unsupported file: {path}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, action="append", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--summary", type=Path, required=True)
    parser.add_argument(
        "--exclude-path-glob",
        action="append",
        default=[],
        help="Exclude discovery-only or otherwise non-authoritative inputs by full-path glob",
    )
    parser.add_argument("--strict", action="store_true", help="Fail if any input cannot be parsed")
    args = parser.parse_args()

    ledger: dict[str, dict[str, Any]] = {}
    file_counts: Counter[str] = Counter()
    errors: list[dict[str, str]] = []
    files, excluded_files = input_files(args.input, args.exclude_path_glob)

    for path in files:
        try:
            for row in rows_for_file(path):
                row_ids = ids_from_mapping(row)
                if not row_ids:
                    continue
                channel_id = str(row.get("channel_id") or "").strip()
                for video_id in row_ids:
                    entry = ledger.setdefault(
                        video_id,
                        {"occurrences": 0, "source_files": set(), "channel_ids": set()},
                    )
                    entry["occurrences"] += 1
                    entry["source_files"].add(str(path))
                    if channel_id:
                        entry["channel_ids"].add(channel_id)
                    file_counts[str(path)] += 1
        except Exception as exc:
            errors.append({"path": str(path), "error": f"{type(exc).__name__}: {exc}"})

    generated_at = datetime.now(timezone.utc).isoformat()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as f:
        for video_id in sorted(ledger):
            entry = ledger[video_id]
            row = {
                "video_id": video_id,
                "exclusion_reason": "present_in_prior_manifest",
                "occurrences": entry["occurrences"],
                "source_file_count": len(entry["source_files"]),
                "source_files": sorted(entry["source_files"]),
                "channel_ids": sorted(entry["channel_ids"]),
                "generated_at": generated_at,
            }
            f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")

    summary = {
        "status": "complete" if not errors else "complete_with_errors",
        "generated_at": generated_at,
        "input_roots": [str(path.resolve()) for path in args.input],
        "exclude_path_globs": args.exclude_path_glob,
        "input_files_excluded": [str(path) for path in excluded_files],
        "input_files_scanned": len(files),
        "input_files_with_video_ids": len(file_counts),
        "unique_video_ids": len(ledger),
        "video_id_occurrences": sum(item["occurrences"] for item in ledger.values()),
        "parse_errors": errors,
        "top_files_by_occurrence": [
            {"path": path, "occurrences": count} for path, count in file_counts.most_common(25)
        ],
        "ledger": str(args.out.resolve()),
    }
    args.summary.parent.mkdir(parents=True, exist_ok=True)
    args.summary.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    print(
        f"files={len(files)} unique_video_ids={len(ledger)} "
        f"occurrences={summary['video_id_occurrences']} errors={len(errors)}"
    )
    print(f"out={args.out}")
    print(f"summary={args.summary}")
    return 1 if args.strict and errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
