#!/usr/bin/env python3
"""Consolidate YouTube and podcast source opportunity accounting."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_TTS = CATALOG / "tts_silver_pair_rollup_20260613.json"
DEFAULT_RESIDUAL = CATALOG / "tts_residual_source_pools_20260613.json"
DEFAULT_GUARDED = CATALOG / "k2_candidate_after_listening_combined_20260612" / "plan.candidate_after_listening_bulk_combined.summary.tsv"
DEFAULT_PODCAST_CHANNELS = CATALOG / "podcast_extra_candidate_channels_20260613.tsv"
DEFAULT_PODCAST_INCREMENTAL = (
    CATALOG / "k2_podcast_extra_incremental_dabali_20260613" / "plan.podcast_extra_incremental_dabali.summary.tsv"
)
DEFAULT_LEGACY_PODCAST = CATALOG / "legacy_podcast_native_caption_inventory_20260613.tsv"
DEFAULT_LEGACY_PODCAST_FRESH_CEILING = CATALOG / "legacy_podcast_fresh_ceiling_audit_20260614.json"
DEFAULT_HF_PODCAST = CATALOG / "hf_bijay13_nepali_podcast_code_switch_audit_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "youtube_podcast_opportunity_rollup_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "youtube_podcast_opportunity_rollup_20260614.tsv"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def tsv_total_row(path: Path) -> dict[str, str]:
    rows = read_tsv(path)
    for row in rows:
        if row.get("channel") == "__total__" or row.get("bucket") == "__total__":
            return row
    return {}


def guarded_estimated_clean_hours(row: dict[str, Any]) -> float:
    if row.get("estimated_clean_hours"):
        return r6(row.get("estimated_clean_hours"))
    extras = row.get(None) or []
    if extras:
        return r6(extras[0])
    return 0.0


def sum_tsv(path: Path, field: str) -> float:
    return round(sum(float(row.get(field) or 0.0) for row in read_tsv(path)), 6)


def r6(value: Any) -> float:
    return round(float(value or 0.0), 6)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tts-rollup", type=Path, default=DEFAULT_TTS)
    parser.add_argument("--residual", type=Path, default=DEFAULT_RESIDUAL)
    parser.add_argument("--guarded-summary", type=Path, default=DEFAULT_GUARDED)
    parser.add_argument("--podcast-channels", type=Path, default=DEFAULT_PODCAST_CHANNELS)
    parser.add_argument("--podcast-incremental-summary", type=Path, default=DEFAULT_PODCAST_INCREMENTAL)
    parser.add_argument("--legacy-podcast", type=Path, default=DEFAULT_LEGACY_PODCAST)
    parser.add_argument("--legacy-podcast-fresh-ceiling", type=Path, default=DEFAULT_LEGACY_PODCAST_FRESH_CEILING)
    parser.add_argument("--hf-podcast", type=Path, default=DEFAULT_HF_PODCAST)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    tts = read_json(args.tts_rollup)
    residual = read_json(args.residual)
    hf_podcast = read_json(args.hf_podcast)
    lanes = {row["lane"]: row for row in tts["lanes"]}
    residual_by_pool = {row["pool"]: row for row in residual["pools"]}
    guarded_total = tsv_total_row(args.guarded_summary)
    podcast_incremental_total = tsv_total_row(args.podcast_incremental_summary)
    podcast_channel_rows = read_tsv(args.podcast_channels)
    legacy_rows = read_tsv(args.legacy_podcast)
    legacy_fresh = read_json(args.legacy_podcast_fresh_ceiling)
    guarded_estimated_clean = guarded_estimated_clean_hours(guarded_total)

    podcast_silver_hours = r6(
        lanes["podcast_extra_20260613"]["deduped_new_hours"]
        + lanes["podcast_extra_incremental_dabali_20260613"]["deduped_new_hours"]
    )
    podcast_silver_rows = int(lanes["podcast_extra_20260613"]["deduped_new_rows"]) + int(
        lanes["podcast_extra_incremental_dabali_20260613"]["deduped_new_rows"]
    )

    rows = [
        {
            "pool": "current_verified_tts_silver_youtube",
            "source_class": "verified_silver_not_final_tts_base",
            "source_hours": tts["verified_nonoverlap_tts_silver_hours"],
            "potential_clean_hours": tts["verified_nonoverlap_tts_silver_hours"],
            "counted_tts_silver_hours": tts["verified_nonoverlap_tts_silver_hours"],
            "counted_final_tts_base_hours": 0.0,
            "status": "staged_requires_listening_and_final_packaging",
            "evidence": str(args.tts_rollup),
            "next_action": "Finish 480-row listening labels and final audio-unique packaging closure before TTS-base counting.",
        },
        {
            "pool": "current_verified_podcast_extra_lanes",
            "source_class": "verified_silver_podcast_subset_not_final_tts_base",
            "source_hours": r6(residual_by_pool["podcast_extra_top50_native_residual"]["source_hours"]),
            "potential_clean_hours": podcast_silver_hours,
            "counted_tts_silver_hours": podcast_silver_hours,
            "counted_final_tts_base_hours": 0.0,
            "status": "podcast_top50_exhausted_by_verified_gates",
            "evidence": f"{args.podcast_channels}; {args.tts_rollup}",
            "next_action": "No non-guarded top-50 podcast residual remains; finish global listening/final packaging.",
        },
        {
            "pool": "guarded_candidate_after_listening_combined",
            "source_class": "guarded_youtube_candidate_estimate",
            "source_hours": r6(guarded_total.get("hours") or guarded_total.get("selected_hours")),
            "potential_clean_hours": guarded_estimated_clean,
            "counted_tts_silver_hours": 0.0,
            "counted_final_tts_base_hours": 0.0,
            "status": "guarded_requires_explicit_approval",
            "evidence": str(args.guarded_summary),
            "next_action": "Run only with explicit approval/ACK_LISTENING_REVIEW=1, then full gates.",
        },
        {
            "pool": "broad_policy_review_neorig_residual",
            "source_class": "non_guarded_youtube_residual",
            "source_hours": r6(residual_by_pool["broader_policy_review_neorig_residual"]["source_hours"]),
            "potential_clean_hours": r6(residual_by_pool["broader_policy_review_neorig_residual"]["residual_hours"]),
            "counted_tts_silver_hours": 0.0,
            "counted_final_tts_base_hours": 0.0,
            "status": residual_by_pool["broader_policy_review_neorig_residual"]["status"],
            "evidence": residual_by_pool["broader_policy_review_neorig_residual"]["evidence"],
            "next_action": residual_by_pool["broader_policy_review_neorig_residual"]["next_action"],
        },
        {
            "pool": "podcast_extra_top50_native_residual",
            "source_class": "non_guarded_podcast_residual",
            "source_hours": r6(residual_by_pool["podcast_extra_top50_native_residual"]["source_hours"]),
            "potential_clean_hours": r6(residual_by_pool["podcast_extra_top50_native_residual"]["residual_hours"]),
            "counted_tts_silver_hours": 0.0,
            "counted_final_tts_base_hours": 0.0,
            "status": residual_by_pool["podcast_extra_top50_native_residual"]["status"],
            "evidence": residual_by_pool["podcast_extra_top50_native_residual"]["evidence"],
            "next_action": residual_by_pool["podcast_extra_top50_native_residual"]["next_action"],
        },
        {
            "pool": "legacy_podcast_native_caption_inventory",
            "source_class": "legacy_metadata_ungated",
            "source_hours": legacy_fresh["gross_legacy_native_caption_hours"],
            "potential_clean_hours": legacy_fresh["conservative_fresh_ceiling_hours"],
            "counted_tts_silver_hours": 0.0,
            "counted_final_tts_base_hours": 0.0,
            "status": "needs_current_k2_gate_and_dedupe",
            "evidence": str(args.legacy_podcast_fresh_ceiling),
            "next_action": "Requeue only the conservative fresh channels first; Paradygm needs video-level old-strict dedupe before counting.",
        },
        {
            "pool": "hf_bijay13_podcast_code_switch",
            "source_class": "public_hf_podcast_candidate",
            "source_hours": hf_podcast["duration_hours"],
            "potential_clean_hours": hf_podcast["locally_fresh_after_video_or_text_overlap_hours"],
            "counted_tts_silver_hours": 0.0,
            "counted_final_tts_base_hours": 0.0,
            "status": "candidate_not_counted",
            "evidence": str(args.hf_podcast),
            "next_action": "Resolve source/license and run exact PCM/text dedupe plus stricter code-switch listening before counting.",
        },
    ]

    report = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "verified_youtube_tts_silver_hours": tts["verified_nonoverlap_tts_silver_hours"],
        "verified_youtube_tts_silver_rows": tts["verified_nonoverlap_tts_silver_rows"],
        "verified_podcast_extra_silver_hours": podcast_silver_hours,
        "verified_podcast_extra_silver_rows": podcast_silver_rows,
        "podcast_top50_source_hours": r6(residual_by_pool["podcast_extra_top50_native_residual"]["source_hours"]),
        "podcast_top50_residual_hours": r6(residual_by_pool["podcast_extra_top50_native_residual"]["residual_hours"]),
        "guarded_candidate_source_hours": r6(guarded_total.get("hours") or guarded_total.get("selected_hours")),
        "guarded_candidate_estimated_clean_hours": guarded_estimated_clean,
        "legacy_podcast_source_hours": legacy_fresh["gross_legacy_native_caption_hours"],
        "legacy_podcast_channel_adjusted_fresh_ceiling_hours": legacy_fresh["channel_adjusted_fresh_ceiling_hours"],
        "legacy_podcast_conservative_fresh_ceiling_hours": legacy_fresh["conservative_fresh_ceiling_hours"],
        "hf_podcast_fresh_ceiling_hours": hf_podcast["locally_fresh_after_video_or_text_overlap_hours"],
        "source_channel_counts": {
            "podcast_extra_channels": len(podcast_channel_rows),
            "legacy_podcast_channels": len(legacy_rows),
        },
        "top_podcast_extra_channels": podcast_channel_rows[:5],
        "top_legacy_podcast_channels": legacy_rows[:5],
        "rows": rows,
        "counting_rule": "Only verified silver lanes count as TTS silver, and 0h count as final TTS base until listening labels plus final packaging pass. Guarded, legacy, and HF podcast pools remain 0 counted hours.",
        "known_holes": [
            "The guarded YouTube candidate has a clean-hour estimate, not an accepted manifest.",
            "Legacy podcast metadata has not been re-run through the current k2 source-proof/dedupe/listening pipeline.",
            "Legacy podcast gross hours include Sushant and The Doers; the conservative requeue ceiling is much smaller.",
            "Podcast top-50 native-caption residual is exhausted, so more podcast growth needs new channel mining or legacy re-gating.",
            "HF podcast code-switch rows need license/source confirmation and code-switch-specific listening before counting.",
        ],
    }

    args.out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        fieldnames = [
            "pool",
            "source_class",
            "source_hours",
            "potential_clean_hours",
            "counted_tts_silver_hours",
            "counted_final_tts_base_hours",
            "status",
            "evidence",
            "next_action",
        ]
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)
    print(args.out_json)
    print(args.out_tsv)


if __name__ == "__main__":
    main()
