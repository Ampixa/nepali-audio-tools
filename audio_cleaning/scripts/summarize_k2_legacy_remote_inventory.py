#!/usr/bin/env python3
"""Summarize older k2 remote inventory/gate artifacts and their counting status."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_IN = CATALOG / "k2_legacy_remote_inventory_20260613"
DEFAULT_OUT_JSON = CATALOG / "k2_legacy_remote_inventory_rollup_20260613.json"
DEFAULT_OUT_TSV = CATALOG / "k2_legacy_remote_inventory_rollup_20260613.tsv"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def bucket_hours(path: Path, bucket: str) -> tuple[int, float]:
    for row in read_tsv(path):
        if row.get("bucket") == bucket:
            return int(row.get("videos") or 0), round(float(row.get("hours") or 0.0), 6)
    return 0, 0.0


def text_keep(path: Path) -> tuple[int, float]:
    data = read_json(path)
    return int(data.get("accepted_rows") or 0), round(float((data.get("hours") or {}).get("keep") or 0.0), 6)


def candidate_combined(path: Path) -> tuple[int, float, float]:
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split("\t")
        if parts and parts[0] == "__total__" and len(parts) >= 4:
            return int(parts[1]), round(float(parts[2]), 6), round(float(parts[3]), 6)
    return 0, 0.0, 0.0


def podcast_rules(path: Path) -> tuple[int, float]:
    videos = 0
    hours = 0.0
    for row in read_tsv(path):
        if row.get("kind") == "accepted":
            videos += int(row.get("videos") or 0)
            hours += float(row.get("hours") or 0.0)
    return videos, round(hours, 6)


def row(
    pool: str,
    class_: str,
    status: str,
    hours: float,
    rows_or_videos: str,
    evidence: Path,
    next_action: str,
    counted_clean_hours: float = 0.0,
) -> dict[str, Any]:
    return {
        "pool": pool,
        "class": class_,
        "status": status,
        "hours": round(hours, 6),
        "rows_or_videos": rows_or_videos,
        "counted_clean_hours": round(counted_clean_hours, 6),
        "evidence": str(evidence),
        "next_action": next_action,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-dir", type=Path, default=DEFAULT_IN)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    base = args.input_dir
    pools: list[dict[str, Any]] = []

    clean500_videos, clean500_selected_hours = bucket_hours(
        base / "tts_youtube_clean_500h_20260602/inventory_v1/plan.tts_policy.summary.tsv",
        "selected",
    )
    clean500_rows, clean500_keep_hours = text_keep(
        base
        / "tts_youtube_clean_500h_20260602/download_v1_neorig_wordtimed_fixed120/manifests/youtube_caption_segments.tts_source_filtered.clean_summary.json"
    )
    pools.append(
        row(
            "legacy_clean500_selected_and_text_clean",
            "historical_gate_not_additive",
            "superseded_by_strict_tts_and_hf_asr_ledger_components",
            clean500_keep_hours,
            f"{clean500_rows} text-clean rows from {clean500_videos} selected videos / {clean500_selected_hours}h source",
            base
            / "tts_youtube_clean_500h_20260602/download_v1_neorig_wordtimed_fixed120/manifests/youtube_caption_segments.tts_source_filtered.clean_summary.json",
            "Do not add raw text-clean hours; strict accepted subset is already represented in clean_audio_1000h_ledger_20260612.tsv.",
        )
    )

    tierb_videos, tierb_selected_hours = bucket_hours(
        base / "tts_youtube_tierb_candidates_20260602/inventory_v1/plan.tts_policy.summary.tsv",
        "selected",
    )
    tierb_rows, tierb_keep_hours = text_keep(
        base
        / "tts_youtube_tierb_candidates_20260602/download_v1_neorig_wordtimed_fixed120/manifests/youtube_caption_segments.tts_source_filtered.clean_summary.json"
    )
    pools.append(
        row(
            "legacy_tierb_selected_and_text_clean",
            "historical_gate_not_additive",
            "superseded_by_strict_tts_and_hf_asr_ledger_components",
            tierb_keep_hours,
            f"{tierb_rows} text-clean rows from {tierb_videos} selected videos / {tierb_selected_hours}h source",
            base
            / "tts_youtube_tierb_candidates_20260602/download_v1_neorig_wordtimed_fixed120/manifests/youtube_caption_segments.tts_source_filtered.clean_summary.json",
            "Do not add raw text-clean hours; strict accepted subset is already represented in clean_audio_1000h_ledger_20260612.tsv.",
        )
    )

    discovery_videos, discovery_review_hours = bucket_hours(
        base / "tts_youtube_discovery_20260602/inventory_v1/plan.tts_policy.summary.tsv",
        "review",
    )
    discovery_rows, discovery_keep_hours = text_keep(
        base
        / "tts_youtube_discovery_20260602/review_sample_v1_neorig_wordtimed_fixed120/manifests/youtube_caption_segments.tts_source_filtered.clean_summary.json"
    )
    pools.append(
        row(
            "legacy_discovery_review_sample_text_clean",
            "historical_review_sample_not_additive",
            "covered_by_older_progress_or_current_dedupe_accounting",
            discovery_keep_hours,
            f"{discovery_rows} text-clean rows from review pool {discovery_videos} videos / {discovery_review_hours}h",
            base
            / "tts_youtube_discovery_20260602/review_sample_v1_neorig_wordtimed_fixed120/manifests/youtube_caption_segments.tts_source_filtered.clean_summary.json",
            "Use only for traceability; current TTS silver rollup and residual audit are the source of record for new countable hours.",
        )
    )

    extra_videos, extra_review_hours = bucket_hours(
        base / "tts_youtube_discovery_extra_20260602/inventory_v1/plan.tts_policy.summary.tsv",
        "review",
    )
    extra_rows, extra_keep_hours = text_keep(
        base
        / "tts_youtube_discovery_extra_20260602/review_sample_v1_neorig_wordtimed_fixed120/manifests/youtube_caption_segments.tts_source_filtered.clean_summary.json"
    )
    pools.append(
        row(
            "legacy_discovery_extra_review_sample_text_clean",
            "historical_review_sample_not_additive",
            "covered_by_older_progress_or_current_dedupe_accounting",
            extra_keep_hours,
            f"{extra_rows} text-clean rows from review pool {extra_videos} videos / {extra_review_hours}h",
            base
            / "tts_youtube_discovery_extra_20260602/review_sample_v1_neorig_wordtimed_fixed120/manifests/youtube_caption_segments.tts_source_filtered.clean_summary.json",
            "Use only for traceability; current guarded combined candidate row is the actionable remainder from this work.",
        )
    )

    cand_videos, cand_selected_hours, cand_est_clean = candidate_combined(
        base / "tts_youtube_discovery_extra_20260602/candidate_after_listening_bulk_combined_v1/plan.candidate_after_listening_bulk_combined.summary.tsv"
    )
    pools.append(
        row(
            "legacy_discovery_extra_candidate_after_listening_combined",
            "guarded_estimated_candidate",
            "same_as_current_candidate_after_listening_combined",
            cand_est_clean,
            f"{cand_videos} selected videos / {cand_selected_hours}h source",
            base / "tts_youtube_discovery_extra_20260602/candidate_after_listening_bulk_combined_v1/plan.candidate_after_listening_bulk_combined.summary.tsv",
            "Same guarded 114.5277h estimate already in tts_candidate_pool_rollup_20260613; run only with explicit ACK_LISTENING_REVIEW=1 approval.",
        )
    )

    podcast_videos, podcast_hours = podcast_rules(
        base / "podcast_youtube_1000h_20260601/batch_001/rules_v2/plan.accepted.rules_v2.neorig.summary.tsv"
    )
    pools.append(
        row(
            "legacy_podcast1000_rules_v2_neorig_accepted",
            "historical_source_policy_not_additive",
            "strict_no_girish_subset_and_later_hf_asr_upload_already_accounted",
            podcast_hours,
            f"{podcast_videos} accepted videos before later strict/no-girish/dedupe handling",
            base / "podcast_youtube_1000h_20260601/batch_001/rules_v2/plan.accepted.rules_v2.neorig.summary.tsv",
            "Do not count raw accepted-policy hours; use ledger/handoff summaries and current dedupe rollups.",
        )
    )

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "scope": "Older k2 remote summaries mirrored for traceability. These are not additive unless explicitly marked guarded_estimated_candidate.",
        "pools": pools,
        "historical_nonadditive_hours_listed": round(
            sum(float(item["hours"]) for item in pools if item["class"] != "guarded_estimated_candidate"),
            6,
        ),
        "guarded_estimated_candidate_hours": round(
            sum(float(item["hours"]) for item in pools if item["class"] == "guarded_estimated_candidate"),
            6,
        ),
        "counting_rule": "Raw selected/text-clean/history-policy hours are traceability only. Count only current verified silver/final-ready rollups, or guarded candidates after explicit approval and full gates.",
    }

    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    fieldnames = ["pool", "class", "status", "hours", "rows_or_videos", "counted_clean_hours", "evidence", "next_action"]
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, delimiter="\t", fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(pools)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
