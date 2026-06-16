#!/usr/bin/env python3
"""Audit compact handoff and packaging status for verified TTS silver lanes."""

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
DEFAULT_LISTENING_AUDIO = CATALOG / "tts_listening_master_audio_20260613" / "audio_bundle_summary.json"
DEFAULT_OUT_JSON = CATALOG / "tts_silver_handoff_packaging_audit_20260613.json"
DEFAULT_OUT_TSV = CATALOG / "tts_silver_handoff_packaging_audit_20260613.tsv"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def write_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = [
        "lane",
        "hours",
        "rows",
        "handoff_id",
        "handoff_status",
        "manifest_registered",
        "review_audio_packaged",
        "training_audio_packaged",
        "final_packaging_closed",
        "handoff_summary",
    ]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows([{field: row.get(field, "") for field in fields} for row in rows])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rollup", type=Path, default=DEFAULT_ROLLUP)
    parser.add_argument("--listening-audio", type=Path, default=DEFAULT_LISTENING_AUDIO)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    rollup = read_json(args.rollup)
    listening_audio = read_json(args.listening_audio)
    rows: list[dict[str, Any]] = []
    for lane in rollup.get("lanes", []):
        if not lane.get("counted"):
            continue
        handoff_path = Path(str(lane.get("handoff_summary") or ""))
        handoff = read_json(handoff_path) if handoff_path.exists() else {}
        audio_storage = str(handoff.get("audio_storage") or "")
        manifest_copy = str(handoff.get("manifest_copy") or "")
        status = str(handoff.get("status") or "missing")
        manifest_registered = bool(manifest_copy and "missing" not in status)
        review_audio_packaged = (
            listening_audio.get("status") == "ready"
            and int(listening_audio.get("missing_audio_files") or 0) == 0
            and int(listening_audio.get("mismatched_audio_files") or 0) == 0
        )
        training_audio_packaged = "remain referenced" not in audio_storage and "absolute" not in audio_storage
        final_packaging_closed = status in {"ready_final_tts_base", "final_packaged"} and training_audio_packaged
        rows.append(
            {
                "lane": lane["lane"],
                "hours": float(lane.get("deduped_new_hours") or 0.0),
                "rows": int(lane.get("deduped_new_rows") or 0),
                "handoff_id": handoff.get("handoff_id", ""),
                "handoff_status": status,
                "manifest_registered": manifest_registered,
                "review_audio_packaged": review_audio_packaged,
                "training_audio_packaged": training_audio_packaged,
                "final_packaging_closed": final_packaging_closed,
                "audio_storage": audio_storage,
                "manifest_copy": manifest_copy,
                "handoff_summary": str(handoff_path),
            }
        )

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_rollup": str(args.rollup),
        "source_listening_audio": str(args.listening_audio),
        "lane_count": len(rows),
        "silver_hours": round(sum(float(row["hours"]) for row in rows), 6),
        "silver_rows": sum(int(row["rows"]) for row in rows),
        "manifest_registered_lanes": sum(1 for row in rows if row["manifest_registered"]),
        "review_audio_packaged_lanes": sum(1 for row in rows if row["review_audio_packaged"]),
        "training_audio_packaged_lanes": sum(1 for row in rows if row["training_audio_packaged"]),
        "final_packaging_closed_lanes": sum(1 for row in rows if row["final_packaging_closed"]),
        "ready_final_tts_base_hours": round(
            sum(float(row["hours"]) for row in rows if row["final_packaging_closed"]),
            6,
        ),
        "rows": rows,
        "out_tsv": str(args.out_tsv),
        "counted_clean_hours": 0.0,
        "counting_rule": "This audits handoff/packaging state only. Review audio packaging is complete for listening, but final TTS-base packaging remains open while training audio is referenced by absolute T9 paths and human labels are missing.",
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, rows)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
