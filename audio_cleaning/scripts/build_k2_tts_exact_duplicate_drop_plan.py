#!/usr/bin/env python3
"""Build a deterministic drop plan for exact PCM duplicates in k2 TTS handoffs."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_FINGERPRINTS = CATALOG / "k2_tts_handoff_audio_fingerprint_audit_20260613.json"
DEFAULT_OUT_JSON = CATALOG / "k2_tts_exact_duplicate_drop_plan_20260613.json"
DEFAULT_OUT_TSV = CATALOG / "k2_tts_exact_duplicate_drop_plan_20260613.tsv"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def duration_sec(item: dict[str, Any]) -> float:
    try:
        return float(item.get("duration_sec") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def item_sort_key(item: dict[str, Any]) -> tuple[str, int, str]:
    return (str(item.get("lane") or ""), int(item.get("line") or 0), str(item.get("audio_path") or ""))


def write_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = [
        "action",
        "pcm_sha256",
        "group_rows",
        "lane",
        "manifest_line",
        "duration_sec",
        "source_url",
        "audio_path",
        "kept_audio_path",
    ]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows([{field: row.get(field, "") for field in fields} for row in rows])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fingerprints", type=Path, default=DEFAULT_FINGERPRINTS)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    fingerprints = read_json(args.fingerprints)
    rows: list[dict[str, Any]] = []
    lane_drop_rows: dict[str, int] = {}
    lane_drop_seconds: dict[str, float] = {}
    for group in fingerprints.get("exact_pcm_duplicates", []):
        items = sorted(group.get("items") or [], key=item_sort_key)
        if len(items) < 2:
            continue
        keeper = items[0]
        rows.append(
            {
                "action": "keep",
                "pcm_sha256": group["pcm_sha256"],
                "group_rows": group["rows"],
                "lane": keeper.get("lane", ""),
                "manifest_line": keeper.get("line", ""),
                "duration_sec": duration_sec(keeper),
                "source_url": keeper.get("source_url", ""),
                "audio_path": keeper.get("audio_path", ""),
                "kept_audio_path": keeper.get("audio_path", ""),
            }
        )
        for item in items[1:]:
            lane = str(item.get("lane") or "")
            seconds = duration_sec(item)
            lane_drop_rows[lane] = lane_drop_rows.get(lane, 0) + 1
            lane_drop_seconds[lane] = lane_drop_seconds.get(lane, 0.0) + seconds
            rows.append(
                {
                    "action": "drop_exact_pcm_duplicate",
                    "pcm_sha256": group["pcm_sha256"],
                    "group_rows": group["rows"],
                    "lane": lane,
                    "manifest_line": item.get("line", ""),
                    "duration_sec": seconds,
                    "source_url": item.get("source_url", ""),
                    "audio_path": item.get("audio_path", ""),
                    "kept_audio_path": keeper.get("audio_path", ""),
                }
            )

    drop_rows = [row for row in rows if row["action"] == "drop_exact_pcm_duplicate"]
    keep_rows = [row for row in rows if row["action"] == "keep"]
    lane_summary = [
        {
            "lane": lane,
            "drop_rows": lane_drop_rows[lane],
            "drop_hours": round(lane_drop_seconds[lane] / 3600.0, 6),
        }
        for lane in sorted(lane_drop_rows)
    ]
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_fingerprints": str(args.fingerprints),
        "status": "ready",
        "duplicate_groups": len(keep_rows),
        "keep_rows": len(keep_rows),
        "drop_rows": len(drop_rows),
        "drop_hours": round(sum(duration_sec(row) for row in drop_rows) / 3600.0, 6),
        "manifest_rows_before_drop": fingerprints.get("manifest_rows"),
        "manifest_rows_after_drop": int(fingerprints.get("manifest_rows") or 0) - len(drop_rows),
        "manifest_hours_before_drop": 190.390228,
        "manifest_hours_after_drop": round(190.390228 - (sum(duration_sec(row) for row in drop_rows) / 3600.0), 6),
        "lane_summary": lane_summary,
        "rows": rows,
        "out_tsv": str(args.out_tsv),
        "counted_clean_hours": 0.0,
        "counting_rule": "Drop rows are exact PCM duplicate surplus rows only. This plan does not itself promote TTS-base hours; it must be applied before final packaging and after listening acceptance.",
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, rows)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
