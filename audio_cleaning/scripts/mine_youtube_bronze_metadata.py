#!/usr/bin/env python3
"""Build a bronze YouTube metadata manifest without downloading audio/video."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import socket
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
PIPELINE_VERSION = "youtube_bronze_metadata_v2"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run_json(cmd: list[str], timeout: int) -> dict[str, Any]:
    raw = subprocess.check_output(cmd, text=True, stderr=subprocess.PIPE, timeout=timeout)
    return json.loads(raw)


def flat_entries(channel_url: str, limit: int, timeout: int) -> list[dict[str, Any]]:
    data = run_json(
        [
            "yt-dlp",
            "--flat-playlist",
            "--playlist-end",
            str(limit),
            "--dump-single-json",
            channel_url.rstrip("/") + "/videos",
        ],
        timeout=timeout,
    )
    return [entry for entry in data.get("entries", []) if entry]


def video_info(video_id: str, timeout: int) -> dict[str, Any]:
    return run_json(
        [
            "yt-dlp",
            "--skip-download",
            "--dump-single-json",
            "--no-playlist",
            "https://www.youtube.com/watch?v=" + video_id,
        ],
        timeout=timeout,
    )


def caption_langs(mapping: dict[str, Any] | None) -> str:
    if not mapping:
        return ""
    return ",".join(sorted(mapping.keys()))


def has_native_caption_track(info: dict[str, Any], lang: str) -> bool:
    for item in (info.get("automatic_captions") or {}).get(lang, []):
        url = item.get("url") or ""
        name = (item.get("name") or "").lower()
        if f"lang={lang}" in url and f"tlang={lang}" not in url:
            return True
        if name in {"nepali", "नेपाली"} and f"tlang={lang}" not in url:
            return True
    return False


def translated_caption_langs(mapping: dict[str, Any] | None) -> set[str]:
    langs: set[str] = set()
    for lang, tracks in (mapping or {}).items():
        for item in tracks:
            if f"tlang={lang}" in (item.get("url") or ""):
                langs.add(lang)
    return langs


def native_auto_caption_langs(mapping: dict[str, Any] | None) -> set[str]:
    langs: set[str] = set()
    for lang, tracks in (mapping or {}).items():
        for item in tracks:
            url = item.get("url") or ""
            if f"lang={lang}" in url and f"tlang={lang}" not in url:
                langs.add(lang)
    return langs


def has_nepali_caption(info: dict[str, Any]) -> bool:
    manual = info.get("subtitles") or {}
    return any(lang in manual or has_native_caption_track(info, lang) for lang in ("ne", "ne-NP", "ne-IN"))


def row_from_info(source: dict[str, str], flat: dict[str, Any], info: dict[str, Any] | None, error: str = "") -> dict[str, Any]:
    info = info or {}
    video_id = info.get("id") or flat.get("id")
    duration = info.get("duration", flat.get("duration"))
    title = info.get("title", flat.get("title"))
    channel = info.get("channel") or source.get("name")
    channel_id = info.get("channel_id") or source.get("channel_id")
    manual = info.get("subtitles") or {}
    auto = info.get("automatic_captions") or {}
    native_auto = native_auto_caption_langs(auto)
    translated_auto = translated_caption_langs(auto)
    nepali_manual = any(lang in manual for lang in ("ne", "ne-NP", "ne-IN"))
    nepali_auto = any(has_native_caption_track(info, lang) for lang in ("ne", "ne-NP", "ne-IN"))
    has_nepali = nepali_manual or nepali_auto
    return {
        "bronze_id": f"yt_{video_id}",
        "video_id": video_id,
        "source_url": f"https://www.youtube.com/watch?v={video_id}" if video_id else "",
        "channel": channel,
        "channel_id": channel_id,
        "candidate_source": source.get("name", ""),
        "candidate_priority": source.get("priority", ""),
        "candidate_type": source.get("type", ""),
        "title": title,
        "duration_sec": duration,
        "duration_hours": round(float(duration or 0.0) / 3600.0, 6),
        "upload_date": info.get("upload_date", flat.get("upload_date")),
        "view_count": info.get("view_count"),
        "availability": info.get("availability"),
        "live_status": info.get("live_status"),
        "was_live": info.get("was_live"),
        "is_live": info.get("is_live"),
        "manual_caption_langs": caption_langs(manual),
        "auto_caption_langs": caption_langs(auto),
        "native_auto_caption_langs": ",".join(sorted(native_auto)),
        "translated_auto_caption_langs": ",".join(sorted(translated_auto)),
        "has_nepali_caption": has_nepali,
        "transcript_source": (
            "youtube_manual_caption"
            if nepali_manual
            else "youtube_auto_caption" if nepali_auto else "none"
        ),
        "transcript_language": "ne" if has_nepali else "",
        "transcript_status": "available_unretrieved" if has_nepali else "missing",
        "video_language": info.get("language"),
        "extractor": info.get("extractor", flat.get("extractor")),
        "webpage_url": info.get("webpage_url"),
        "speaker_structure": source.get("speaker_structure", ""),
        "primary_voice_gender": source.get("primary_voice_gender", ""),
        "speaker_global_id": None,
        "speaker_identity_quality": "unassigned_metadata_stage",
        "license": source.get("license") or None,
        "rights_status": source.get("rights_status", "unknown_do_not_train"),
        "rights_evidence_url": source.get("rights_evidence_url") or None,
        "audio_available": False,
        "audio_ref": None,
        "sample_rate": None,
        "audio_fingerprint": None,
        "cleanliness": None,
        "snr_proxy_db": None,
        "music_score": None,
        "noise_score": None,
        "clipping_fraction": None,
        "silence_fraction": None,
        "notes": source.get("notes", ""),
        "error": error,
    }


def read_sources(
    path: Path,
    priorities: set[str] | None,
    include_channel_ids: set[str] | None,
    exclude_channel_ids: set[str] | None,
) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    if priorities:
        rows = [row for row in rows if row.get("priority") in priorities]
    if include_channel_ids:
        rows = [row for row in rows if row.get("channel_id") in include_channel_ids]
    if exclude_channel_ids:
        rows = [row for row in rows if row.get("channel_id") not in exclude_channel_ids]
    return rows


def read_excluded_video_ids(paths: list[Path]) -> set[str]:
    ids: set[str] = set()
    for path in paths:
        if path.suffix.lower() == ".jsonl":
            with path.open(encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        video_id = json.loads(line).get("video_id")
                        if video_id:
                            ids.add(str(video_id))
        else:
            with path.open(encoding="utf-8") as f:
                for line in f:
                    value = line.strip().split()[-1] if line.strip() else ""
                    if value:
                        ids.add(value)
    return ids


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def write_summary(path: Path, rows: list[dict[str, Any]]) -> None:
    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        key = (row.get("channel_id") or "", row.get("channel") or "")
        item = grouped.setdefault(
            key,
            {
                "channel_id": key[0],
                "channel": key[1],
                "rows": 0,
                "gross_hours": 0.0,
                "nepali_caption_rows": 0,
                "nepali_caption_hours": 0.0,
                "error_rows": 0,
            },
        )
        item["rows"] += 1
        hours = float(row.get("duration_hours") or 0.0)
        item["gross_hours"] += hours
        if row.get("has_nepali_caption"):
            item["nepali_caption_rows"] += 1
            item["nepali_caption_hours"] += hours
        if row.get("error"):
            item["error_rows"] += 1

    out = []
    for item in grouped.values():
        item["gross_hours"] = round(item["gross_hours"], 3)
        item["nepali_caption_hours"] = round(item["nepali_caption_hours"], 3)
        out.append(item)
    out.sort(key=lambda row: -row["gross_hours"])

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        fields = ["channel_id", "channel", "rows", "gross_hours", "nepali_caption_rows", "nepali_caption_hours", "error_rows"]
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows(out)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sources", default=str(ROOT / "sources" / "podcast_channel_candidates.tsv"))
    parser.add_argument("--out", default=str(ROOT / "manifests" / "bronze" / "youtube_podcast_bronze_metadata.jsonl"))
    parser.add_argument("--summary", default=str(ROOT / "manifests" / "bronze" / "youtube_podcast_bronze_summary.tsv"))
    parser.add_argument("--run-metadata", type=Path)
    parser.add_argument("--per-channel", type=int, default=25)
    parser.add_argument("--priorities", default="high")
    parser.add_argument("--include-channel-ids", default="")
    parser.add_argument("--exclude-channel-ids", default="")
    parser.add_argument(
        "--exclude-video-ids",
        type=Path,
        action="append",
        default=[],
        help="JSONL ledgers or text/yt-dlp archive files containing prior video IDs",
    )
    parser.add_argument("--flat-timeout", type=int, default=90)
    parser.add_argument("--video-timeout", type=int, default=90)
    args = parser.parse_args()

    priorities = {p.strip() for p in args.priorities.split(",") if p.strip()} if args.priorities else None
    include_channel_ids = {p.strip() for p in args.include_channel_ids.split(",") if p.strip()} or None
    exclude_channel_ids = {p.strip() for p in args.exclude_channel_ids.split(",") if p.strip()} or None
    sources = read_sources(Path(args.sources), priorities, include_channel_ids, exclude_channel_ids)
    excluded_video_ids = read_excluded_video_ids(args.exclude_video_ids)
    source_revision = sha256_file(Path(args.sources))
    exclusion_revisions = [
        {"path": str(path.resolve()), "sha256": sha256_file(path)} for path in args.exclude_video_ids
    ]
    rows: list[dict[str, Any]] = []
    seen: set[str] = set(excluded_video_ids)
    excluded_prior = 0
    excluded_prior_ids: set[str] = set()
    now = datetime.now(timezone.utc).isoformat()

    def add_contract_fields(row: dict[str, Any], source: dict[str, str]) -> None:
        row.update(
            {
                "retrieved_at": now,
                "mined_at": now,
                "pipeline_version": PIPELINE_VERSION,
                "source_manifest_revision": f"sha256:{source_revision}",
                "rights_status": source.get("rights_status", "unknown_do_not_train"),
                "rights_evidence_url": source.get("rights_evidence_url") or None,
            }
        )

    for source in sources:
        print(f"source={source.get('name')} limit={args.per_channel}", file=sys.stderr)
        try:
            entries = flat_entries(source["url"], args.per_channel, args.flat_timeout)
        except Exception as exc:
            row = {
                    "bronze_id": "",
                    "video_id": "",
                    "source_url": source.get("url", ""),
                    "channel": source.get("name", ""),
                    "channel_id": source.get("channel_id", ""),
                    "candidate_source": source.get("name", ""),
                    "candidate_priority": source.get("priority", ""),
                    "candidate_type": source.get("type", ""),
                    "title": "",
                    "duration_sec": "",
                    "duration_hours": 0.0,
                    "manual_caption_langs": "",
                    "auto_caption_langs": "",
                    "native_auto_caption_langs": "",
                    "translated_auto_caption_langs": "",
                    "has_nepali_caption": False,
                    "video_language": "",
                    "speaker_structure": source.get("speaker_structure", ""),
                    "primary_voice_gender": source.get("primary_voice_gender", ""),
                    "notes": source.get("notes", ""),
                    "error": f"flat_playlist:{type(exc).__name__}:{exc}",
                }
            add_contract_fields(row, source)
            rows.append(row)
            continue

        for flat in entries:
            video_id = flat.get("id")
            if not video_id or video_id in seen:
                if video_id in excluded_video_ids:
                    excluded_prior += 1
                    excluded_prior_ids.add(video_id)
                continue
            seen.add(video_id)
            try:
                info = video_info(video_id, args.video_timeout)
                row = row_from_info(source, flat, info)
            except Exception as exc:
                row = row_from_info(source, flat, None, f"video_info:{type(exc).__name__}:{exc}")
            add_contract_fields(row, source)
            rows.append(row)

    write_jsonl(Path(args.out), rows)
    write_summary(Path(args.summary), rows)
    run_metadata = args.run_metadata or Path(str(args.out) + ".run.json")
    run_record = {
        "status": "complete_with_row_errors" if any(row.get("error") for row in rows) else "complete",
        "pipeline_version": PIPELINE_VERSION,
        "host": socket.gethostname(),
        "started_at": now,
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "source_manifest": str(Path(args.sources).resolve()),
        "source_manifest_sha256": source_revision,
        "exclusion_ledgers": exclusion_revisions,
        "exclusion_ids_loaded": len(excluded_video_ids),
        "prior_videos_excluded": len(excluded_prior_ids),
        "prior_video_ids_excluded": sorted(excluded_prior_ids),
        "selected_channel_ids": sorted(source.get("channel_id", "") for source in sources),
        "per_channel_limit": args.per_channel,
        "output_rows": len(rows),
        "error_rows": sum(bool(row.get("error")) for row in rows),
        "out": str(Path(args.out).resolve()),
        "summary": str(Path(args.summary).resolve()),
    }
    run_metadata.parent.mkdir(parents=True, exist_ok=True)
    run_metadata.write_text(json.dumps(run_record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(
        f"wrote {len(rows)} rows to {args.out}; "
        f"excluded_prior={excluded_prior} exclusion_ids={len(excluded_video_ids)}"
    )
    print(f"wrote summary to {args.summary}")
    print(f"wrote run metadata to {run_metadata}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
