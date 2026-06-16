#!/usr/bin/env python3
"""Build one review queue spanning all verified TTS silver listening packs."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_ROLLUP = CATALOG / "tts_silver_pair_rollup_20260613.json"
DEFAULT_OUT_TSV = CATALOG / "tts_listening_master_queue_20260613.tsv"
DEFAULT_OUT_JSON = CATALOG / "tts_listening_master_queue_20260613.json"
DEFAULT_AUDIO_BUNDLE = CATALOG / "tts_listening_master_audio_20260613"

LABEL_FIELDS = ["label_audio_clean", "label_text_match", "label_single_speaker", "notes"]


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def is_unlabeled(row: dict[str, str]) -> bool:
    return not any((row.get(field) or "").strip() for field in LABEL_FIELDS)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rollup", type=Path, default=DEFAULT_ROLLUP)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--audio-bundle", type=Path, default=DEFAULT_AUDIO_BUNDLE)
    args = parser.parse_args()

    rollup = read_json(args.rollup)
    lanes = [
        lane
        for lane in rollup.get("lanes", [])
        if lane.get("counted") and lane.get("listening_pack_status") == "ready_for_human_review"
    ]
    lanes.sort(key=lambda lane: (-float(lane.get("deduped_new_hours") or 0.0), str(lane.get("lane") or "")))

    rows: list[dict[str, Any]] = []
    lane_summaries: list[dict[str, Any]] = []
    for lane_rank, lane in enumerate(lanes, start=1):
        lane_name = str(lane["lane"])
        sheet_path = Path(str(lane["listening_pack_summary"])).with_name("review_sheet.tsv")
        sheet_rows = read_tsv(sheet_path)
        unlabeled = sum(1 for row in sheet_rows if is_unlabeled(row))
        lane_summaries.append(
            {
                "lane": lane_name,
                "priority": lane_rank,
                "verified_silver_hours": float(lane.get("deduped_new_hours") or 0.0),
                "verified_silver_rows": int(lane.get("deduped_new_rows") or 0),
                "review_rows": len(sheet_rows),
                "unlabeled_rows": unlabeled,
                "review_sheet": str(sheet_path),
            }
        )
        for row in sheet_rows:
            master_review_id = f"{lane_rank:02d}_{lane_name}_{int(row.get('review_index') or 0):03d}"
            out = {
                "master_review_id": master_review_id,
                "lane_priority": lane_rank,
                "lane": lane_name,
                "lane_verified_silver_hours": lane.get("deduped_new_hours"),
                "lane_verified_silver_rows": lane.get("deduped_new_rows"),
                "source_review_sheet": str(sheet_path),
                "source_review_index": row.get("review_index") or "",
                "source_row_id": row.get("id") or "",
                "local_audio_file": str(args.audio_bundle / "audio" / f"{master_review_id}.wav"),
            }
            out.update(row)
            rows.append(out)

    fieldnames = [
        "master_review_id",
        "lane_priority",
        "lane",
        "lane_verified_silver_hours",
        "lane_verified_silver_rows",
        "source_review_sheet",
        "source_review_index",
        "source_row_id",
        "local_audio_file",
    ]
    if rows:
        for key in rows[0]:
            if key not in fieldnames:
                fieldnames.append(key)

    args.out_tsv.parent.mkdir(parents=True, exist_ok=True)
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, delimiter="\t", fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_rollup": str(args.rollup),
        "status": "ready_for_human_review" if rows else "empty",
        "master_review_rows": len(rows),
        "master_unlabeled_rows": sum(1 for row in rows if is_unlabeled(row)),
        "lanes": lane_summaries,
        "out_tsv": str(args.out_tsv),
        "audio_bundle": str(args.audio_bundle),
        "label_fields": LABEL_FIELDS,
        "acceptance_rule": "A row is keep only if label_audio_clean, label_text_match, and label_single_speaker are all pass-like. Any fail-like label rejects the row. Review/unknown labels block final acceptance.",
        "usage_note": "Listen with local_audio_file, fill labels in this master queue, run sync_tts_master_labels_to_source_sheets.py as dry-run, rerun with --write, then refresh reports.",
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
