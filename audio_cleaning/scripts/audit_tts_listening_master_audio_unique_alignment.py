#!/usr/bin/env python3
"""Audit whether the TTS listening master queue still aligns after duplicate drops."""

from __future__ import annotations

import argparse
import csv
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_MASTER = CATALOG / "tts_listening_master_queue_20260613.tsv"
DEFAULT_DROP_PLAN = CATALOG / "k2_tts_exact_duplicate_drop_plan_20260613.json"
DEFAULT_AUDIO_UNIQUE_AUDIT = CATALOG / "k2_tts_audio_unique_manifest_audit_20260613.json"
DEFAULT_OUT_JSON = CATALOG / "tts_listening_master_audio_unique_alignment_20260613.json"
DEFAULT_OUT_TSV = CATALOG / "tts_listening_master_audio_unique_alignment_20260613.tsv"

CHUNK_RE = re.compile(r"/([^/_]+)_(\d+)_(\d+(?:\.\d+)?)_(\d+(?:\.\d+)?)\.wav$")


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def parse_chunk_key(lane: str, audio_path: str) -> tuple[str, str, float, float] | None:
    match = CHUNK_RE.search(audio_path)
    if not match:
        return None
    video_id, _index, start, end = match.groups()
    return (lane, video_id, round(float(start), 3), round(float(end), 3))


def master_key(row: dict[str, str]) -> tuple[str, str, float, float] | None:
    try:
        return (
            row["lane"],
            row["video_id"],
            round(float(row["segment_start_sec"]), 3),
            round(float(row["segment_end_sec"]), 3),
        )
    except (KeyError, TypeError, ValueError):
        return None


def write_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = [
        "master_review_id",
        "lane",
        "source_row_id",
        "video_id",
        "segment_start_sec",
        "segment_end_sec",
        "drop_audio_path",
        "kept_audio_path",
        "reason",
    ]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows([{field: row.get(field, "") for field in fields} for row in rows])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--master", type=Path, default=DEFAULT_MASTER)
    parser.add_argument("--drop-plan", type=Path, default=DEFAULT_DROP_PLAN)
    parser.add_argument("--audio-unique-audit", type=Path, default=DEFAULT_AUDIO_UNIQUE_AUDIT)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    master_rows = read_tsv(args.master)
    drop_plan = read_json(args.drop_plan)
    audio_unique = read_json(args.audio_unique_audit)
    drop_by_key: dict[tuple[str, str, float, float], dict[str, Any]] = {}
    for row in drop_plan.get("rows", []):
        if row.get("action") != "drop_exact_pcm_duplicate":
            continue
        key = parse_chunk_key(str(row.get("lane") or ""), str(row.get("audio_path") or ""))
        if key is not None:
            drop_by_key[key] = row

    stale_rows: list[dict[str, Any]] = []
    for row in master_rows:
        key = master_key(row)
        if key is None or key not in drop_by_key:
            continue
        drop_row = drop_by_key[key]
        stale_rows.append(
            {
                "master_review_id": row.get("master_review_id", ""),
                "lane": row.get("lane", ""),
                "source_row_id": row.get("source_row_id", ""),
                "video_id": row.get("video_id", ""),
                "segment_start_sec": row.get("segment_start_sec", ""),
                "segment_end_sec": row.get("segment_end_sec", ""),
                "drop_audio_path": drop_row.get("audio_path", ""),
                "kept_audio_path": drop_row.get("kept_audio_path", ""),
                "reason": "sample_points_to_exact_pcm_duplicate_surplus_row_dropped_from_audio_unique_manifest",
            }
        )

    status = "needs_replacement_rows" if stale_rows else "aligned"
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_master": str(args.master),
        "source_drop_plan": str(args.drop_plan),
        "source_audio_unique_audit": str(args.audio_unique_audit),
        "status": status,
        "master_rows": len(master_rows),
        "audio_unique_manifest_rows": audio_unique.get("manifest_rows"),
        "stale_master_rows": len(stale_rows),
        "valid_master_rows_against_audio_unique": len(master_rows) - len(stale_rows),
        "stale_rows": stale_rows,
        "out_tsv": str(args.out_tsv),
        "counted_clean_hours": 0.0,
        "next_action": (
            "Listening master is aligned with audio-unique manifests; proceed to human labels."
            if status == "aligned"
            else "Replace stale master review rows before relying on the 480-row listening result for final audio-unique TTS-base acceptance."
        ),
        "counting_rule": "This is a review-queue alignment audit only. It does not count or reject clean hours by itself.",
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, stale_rows)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
