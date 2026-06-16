#!/usr/bin/env python3
"""Summarize counted TTS silver and uncounted candidate pools."""

from __future__ import annotations

import csv
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
ROLLUP_JSON = CATALOG / "tts_silver_pair_rollup_20260613.json"
FINAL_QUEUE_TSV = CATALOG / "tts_final_acceptance_queue_20260613.tsv"
NEXT_QUEUE_TSV = CATALOG / "clean_audio_next_queue_20260612.tsv"
SCATTERED_INVENTORY_TSV = CATALOG / "scattered_state_inventory.tsv"
LEGACY_PODCAST_TSV = CATALOG / "legacy_podcast_native_caption_inventory_20260613.tsv"
RESIDUAL_POOLS_JSON = CATALOG / "tts_residual_source_pools_20260613.json"
OUT_JSON = CATALOG / "tts_candidate_pool_rollup_20260613.json"
OUT_TSV = CATALOG / "tts_candidate_pool_rollup_20260613.tsv"


FLOAT_RE = re.compile(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)")


def numeric_prefix(value: Any) -> float:
    match = FLOAT_RE.search(str(value or ""))
    return float(match.group(0)) if match else 0.0


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def write_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = [
        "pool",
        "class",
        "status",
        "hours",
        "rows_or_videos",
        "counted_tts_silver_hours",
        "counted_final_tts_base_hours",
        "evidence",
        "next_action",
    ]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    silver = json.loads(ROLLUP_JSON.read_text(encoding="utf-8"))
    final_queue = read_tsv(FINAL_QUEUE_TSV)
    next_queue = read_tsv(NEXT_QUEUE_TSV)
    inventory = read_tsv(SCATTERED_INVENTORY_TSV)
    legacy_podcast = read_tsv(LEGACY_PODCAST_TSV) if LEGACY_PODCAST_TSV.exists() else []
    residual = json.loads(RESIDUAL_POOLS_JSON.read_text(encoding="utf-8")) if RESIDUAL_POOLS_JSON.exists() else {}

    verified_silver_hours = float(silver.get("verified_nonoverlap_tts_silver_hours") or 0.0)
    verified_silver_rows = int(silver.get("verified_nonoverlap_tts_silver_rows") or 0)
    counted_lane_names = {str(lane.get("lane") or "") for lane in silver.get("lanes", []) if lane.get("counted")}
    final_ready_hours = sum(
        float(row.get("verified_silver_hours") or 0.0)
        for row in final_queue
        if str(row.get("final_tts_base_ready") or "").lower() == "true"
    )

    rows: list[dict[str, Any]] = [
        {
            "pool": "verified_tts_silver_pairs",
            "class": "counted_verified_silver",
            "status": "verified_nonoverlap_pending_final_listening_packaging",
            "hours": round(verified_silver_hours, 6),
            "rows_or_videos": f"{verified_silver_rows} rows",
            "counted_tts_silver_hours": round(verified_silver_hours, 6),
            "counted_final_tts_base_hours": 0,
            "evidence": str(ROLLUP_JSON),
            "next_action": "fill human listening labels and close final audio packaging/handoff status before final TTS-base credit",
        },
        {
            "pool": "final_tts_base_ready",
            "class": "counted_final_tts_base",
            "status": "ready_for_tts_base_training",
            "hours": round(final_ready_hours, 6),
            "rows_or_videos": "0 rows" if final_ready_hours == 0 else "",
            "counted_tts_silver_hours": 0,
            "counted_final_tts_base_hours": round(final_ready_hours, 6),
            "evidence": str(FINAL_QUEUE_TSV),
            "next_action": "blocked until listening labels and packaging status pass for verified lanes",
        },
    ]

    candidate_rows: list[dict[str, Any]] = []
    for row in next_queue:
        queue = row.get("queue") or ""
        status = row.get("status") or ""
        if queue in {
            "hf_upload_youtube_caption_source_audited_k2_20260612",
            "broader_active_review_sample_v1",
            "candidate_deep",
            "broader_batch2_after_active90",
        }:
            continue
        if queue in counted_lane_names:
            continue
        if status.startswith("verified_deduped_text_clean_tts_silver_pairs"):
            continue

        raw_hours = numeric_prefix(row.get("raw_hours"))
        estimate_hours = numeric_prefix(row.get("estimated_clean_hours"))
        if status == "guarded_candidate_plan":
            klass = "guarded_estimated_candidate"
            hours = estimate_hours or raw_hours
        elif "running_k2" in status:
            klass = "active_gate_candidate"
            hours = raw_hours
        elif "metadata_ready" in status:
            klass = "metadata_ready_candidate"
            hours = raw_hours
        else:
            klass = "broad_or_other_candidate"
            hours = estimate_hours or raw_hours

        item = {
            "pool": queue,
            "class": klass,
            "status": status,
            "hours": round(hours, 6),
            "rows_or_videos": row.get("rows_or_videos") or "",
            "counted_tts_silver_hours": 0,
            "counted_final_tts_base_hours": 0,
            "evidence": row.get("evidence") or "",
            "next_action": row.get("next_action") or "",
        }
        candidate_rows.append(item)

    rows.extend(candidate_rows)

    broad_inventory_names = {
        "broader_discovery_review_pool",
        "broader_discovery_review_eligible_after_excludes",
    }
    broad_next_action = "Mine/select native-caption subsets and run isolated k2 gates before treating any of this as TTS candidate credit."
    if float(residual.get("residual_candidate_hours") or 0.0) == 0.0:
        broad_next_action = (
            "Current broad/podcast native-caption residual audit is exhausted for non-guarded gates; "
            "next movement is listening labels or explicit approval for guarded candidate_after_listening_combined."
        )
    for row in inventory:
        area = row.get("area") or ""
        if area not in broad_inventory_names:
            continue
        rows.append(
            {
                "pool": area,
                "class": "broad_raw_inventory_not_counted",
                "status": row.get("status") or "",
                "hours": round(numeric_prefix(row.get("hours")), 6),
                "rows_or_videos": row.get("rows_or_videos") or "",
                "counted_tts_silver_hours": 0,
                "counted_final_tts_base_hours": 0,
                "evidence": row.get("location") or "",
                "next_action": broad_next_action,
            }
        )

    for row in legacy_podcast:
        rows.append(
            {
                "pool": f"legacy_podcast_native_caption:{row.get('channel') or ''}",
                "class": "legacy_native_caption_inventory_not_counted",
                "status": row.get("status") or "",
                "hours": round(numeric_prefix(row.get("native_caption_hours")), 6),
                "rows_or_videos": f"{row.get('native_caption_videos') or 0} videos",
                "counted_tts_silver_hours": 0,
                "counted_final_tts_base_hours": 0,
                "evidence": str(LEGACY_PODCAST_TSV),
                "next_action": row.get("next_action") or "",
            }
        )

    actionable_uncounted = sum(
        float(row["hours"])
        for row in candidate_rows
        if row["class"] in {"active_gate_candidate", "metadata_ready_candidate", "guarded_estimated_candidate"}
    )
    active_gate = sum(float(row["hours"]) for row in candidate_rows if row["class"] == "active_gate_candidate")
    metadata_ready = sum(float(row["hours"]) for row in candidate_rows if row["class"] == "metadata_ready_candidate")
    guarded_estimated = sum(float(row["hours"]) for row in candidate_rows if row["class"] == "guarded_estimated_candidate")

    out = {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "scope": "TTS base / TTS silver-pair accounting. ASR accepted base is separate.",
        "verified_tts_silver_hours": round(verified_silver_hours, 6),
        "verified_tts_silver_rows": verified_silver_rows,
        "final_tts_base_ready_hours": round(final_ready_hours, 6),
        "active_gate_candidate_hours": round(active_gate, 6),
        "metadata_ready_candidate_hours": round(metadata_ready, 6),
        "guarded_estimated_candidate_hours": round(guarded_estimated, 6),
        "actionable_uncounted_candidate_hours": round(actionable_uncounted, 6),
        "broad_raw_inventory_listed_hours_nonadditive": round(
            sum(float(row["hours"]) for row in rows if row["class"] == "broad_raw_inventory_not_counted"),
            6,
        ),
        "broad_raw_inventory_note": "Broad raw inventory rows are not additive; broader_discovery_review_eligible_after_excludes is a narrowed subset of broader_discovery_review_pool.",
        "legacy_native_caption_inventory_listed_hours_nonadditive": round(
            sum(float(row["hours"]) for row in rows if row["class"] == "legacy_native_caption_inventory_not_counted"),
            6,
        ),
        "legacy_native_caption_inventory_note": "Legacy podcast metadata rows are source inventory only; several overlap existing Sushant/The Doers work and are not additive without fresh dedupe and gates.",
        "pools": rows,
        "counting_rule": "Only verified_nonoverlap_tts_silver_hours count as TTS silver. Candidate pools count 0 until their audio/text/dedupe/listening/handoff gates pass.",
    }

    OUT_JSON.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(OUT_TSV, rows)
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
