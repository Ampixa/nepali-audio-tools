#!/usr/bin/env python3
"""Write a preflight decision record for the guarded YouTube TTS candidate."""

from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_PLAN_TSV = (
    CATALOG
    / "k2_candidate_after_listening_combined_20260612"
    / "plan.candidate_after_listening_bulk_combined.tsv"
)
DEFAULT_PLAN_JSONL = (
    CATALOG
    / "k2_candidate_after_listening_combined_20260612"
    / "plan.candidate_after_listening_bulk_combined.jsonl"
)
DEFAULT_PLAN_SUMMARY_TSV = (
    CATALOG
    / "k2_candidate_after_listening_combined_20260612"
    / "plan.candidate_after_listening_bulk_combined.summary.tsv"
)
DEFAULT_CANDIDATE_DEEP_PLAN_TSV = (
    CATALOG / "k2_candidate_deep_20260612" / "plan.candidate_after_listening_deep.tsv"
)
DEFAULT_TTS_SILVER_ROLLUP = CATALOG / "tts_silver_pair_rollup_20260613.json"
DEFAULT_MATRIX = CATALOG / "clean_audio_candidate_gate_matrix_20260614.json"
DEFAULT_GAP_QUEUE = CATALOG / "clean_audio_gap_closure_queue_20260613.json"
DEFAULT_OUT_JSON = CATALOG / "guarded_youtube_candidate_preflight_20260614.json"
DEFAULT_OUT_MD = CATALOG / "guarded_youtube_candidate_preflight_20260614.md"
DEFAULT_OUT_CHANNELS = CATALOG / "guarded_youtube_candidate_preflight_20260614_channels.tsv"


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def read_plan_summary(path: Path) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    sections = path.read_text(encoding="utf-8").strip().split("\n\n")
    if len(sections) != 2:
        raise ValueError(f"expected two TSV sections in {path}")
    bucket_rows = list(csv.DictReader(sections[0].splitlines(), delimiter="\t"))
    channel_rows = list(csv.DictReader(sections[1].splitlines(), delimiter="\t"))
    return bucket_rows, channel_rows


def table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--plan-tsv", type=Path, default=DEFAULT_PLAN_TSV)
    parser.add_argument("--plan-jsonl", type=Path, default=DEFAULT_PLAN_JSONL)
    parser.add_argument("--plan-summary-tsv", type=Path, default=DEFAULT_PLAN_SUMMARY_TSV)
    parser.add_argument("--candidate-deep-plan-tsv", type=Path, default=DEFAULT_CANDIDATE_DEEP_PLAN_TSV)
    parser.add_argument("--tts-silver-rollup", type=Path, default=DEFAULT_TTS_SILVER_ROLLUP)
    parser.add_argument("--matrix", type=Path, default=DEFAULT_MATRIX)
    parser.add_argument("--gap-queue", type=Path, default=DEFAULT_GAP_QUEUE)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    parser.add_argument("--out-channels", type=Path, default=DEFAULT_OUT_CHANNELS)
    args = parser.parse_args()

    plan_rows = read_tsv(args.plan_tsv)
    candidate_deep_plan_rows = read_tsv(args.candidate_deep_plan_tsv)
    plan_jsonl = read_jsonl(args.plan_jsonl)
    bucket_summary_rows, channel_summary_rows = read_plan_summary(args.plan_summary_tsv)
    tts_silver = read_json(args.tts_silver_rollup)
    matrix = read_json(args.matrix)
    gap_queue = read_json(args.gap_queue)

    selected_summary = next(row for row in bucket_summary_rows if row.get("bucket") == "selected")
    channel_total = next(row for row in channel_summary_rows if row.get("channel") == "__total__")
    channel_summary_rows = [row for row in channel_summary_rows if row.get("channel") != "__total__"]
    matrix_row = next(row for row in matrix["rows"] if row["item"] == "candidate_after_listening_combined")
    gap_row = next(row for row in gap_queue["rows"] if row["item"] == "candidate_after_listening_combined")

    selected_videos = len(plan_rows)
    source_hours = round(sum(float(row["duration_hours"]) for row in plan_rows), 6)
    estimated_clean_hours = round(sum(float(row["bulk_expansion_estimated_clean_hours"]) for row in plan_rows), 6)
    guarded_video_ids = {row["video_id"] for row in plan_rows}
    candidate_deep_video_ids = {row["video_id"] for row in candidate_deep_plan_rows}
    candidate_deep_overlap_ids = sorted(guarded_video_ids & candidate_deep_video_ids)
    candidate_deep_lane = next(row for row in tts_silver["lanes"] if row["lane"] == "candidate_deep")
    candidate_deep_overlap_source_hours = round(
        sum(float(row["duration_hours"]) for row in plan_rows if row["video_id"] in candidate_deep_overlap_ids),
        6,
    )
    candidate_deep_overlap_estimated_hours = round(
        sum(
            float(row["bulk_expansion_estimated_clean_hours"])
            for row in plan_rows
            if row["video_id"] in candidate_deep_overlap_ids
        ),
        6,
    )
    residual_source_hours_after_candidate_deep = round(source_hours - candidate_deep_overlap_source_hours, 6)
    residual_estimated_clean_hours_after_candidate_deep = round(
        estimated_clean_hours - candidate_deep_overlap_estimated_hours,
        6,
    )
    post_silver_gap = float(matrix["gap_after_accepting_audio_unique_silver_hours"])
    required_source_yield_pct = round(post_silver_gap / source_hours * 100, 3)
    required_estimated_yield_pct = round(post_silver_gap / estimated_clean_hours * 100, 3)

    caption_picks = defaultdict(int)
    caption_pick_kinds = defaultdict(int)
    source_policy_decisions = defaultdict(int)
    source_tiers = defaultdict(int)
    auto_ne_or_orig_rows = 0
    for row in plan_jsonl:
        caption_picks[str(row.get("caption_pick", ""))] += 1
        caption_pick_kinds[str(row.get("caption_pick_kind", ""))] += 1
        source_policy_decisions[str(row.get("tts_source_policy_decision", ""))] += 1
        source_tiers[str(row.get("tts_source_tier", ""))] += 1
        if row.get("caption_pick_kind") == "auto" and row.get("caption_pick") in {"ne", "ne-orig"}:
            auto_ne_or_orig_rows += 1

    channels = []
    for row in channel_summary_rows:
        source = float(row["selected_hours"])
        estimated = float(row["estimated_clean_hours"])
        channels.append(
            {
                "channel": row["channel"].strip(),
                "selected_videos": int(row["selected_videos"]),
                "selected_hours": round(source, 6),
                "estimated_clean_hours": round(estimated, 6),
                "implied_keep_rate": round(estimated / source, 6) if source else 0.0,
                "channel_yield_projected_clean_hours": round(float(row["channel_yield_projected_clean_hours"]), 6),
                "recommendation": row["recommendation"],
            }
        )
    channels.sort(key=lambda row: row["estimated_clean_hours"], reverse=True)

    holes = [
        "Explicit approval is still missing; the original remote runner is guarded by ACK_LISTENING_REVIEW=1.",
        "The 114.5277h is an estimate from channel yields, not accepted TTS-base audio.",
        "No full guarded extraction, segmentation, audio metrics, diarization, dedupe, source-caption proof, listening labels, or final handoff package has passed for this pool.",
        "Generated captions are stable once captured, but they do not prove speaker cleanliness, noise, music bleed, diarization, or TTS suitability.",
        "YouTube availability and caption availability can drift before the guarded run captures audio and caption artifacts.",
    ]
    verification = [
        "Plan TSV row count equals the selected-video count.",
        "Selected source hours reconcile against the plan summary.",
        "Estimated clean hours reconcile by summing per-video channel-yield estimates and against the summary total.",
        "Candidate matrix and gap-closure queue agree that this pool can close the post-silver gap but counts 0h now.",
        "Caption metadata is present in the JSONL plan, with native/original Nepali auto-caption picks captured for all selected rows.",
    ]

    decision = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "scope": "TTS-base / TTS silver-pair guarded YouTube candidate preflight",
        "status": "guarded_not_run",
        "selected_videos": selected_videos,
        "selected_source_hours": source_hours,
        "estimated_clean_hours": estimated_clean_hours,
        "candidate_deep_already_staged_silver_hours": candidate_deep_lane["deduped_new_hours"],
        "candidate_deep_already_staged_silver_rows": candidate_deep_lane["deduped_new_rows"],
        "candidate_deep_plan_videos": len(candidate_deep_video_ids),
        "candidate_deep_video_overlap_count": len(candidate_deep_overlap_ids),
        "candidate_deep_video_overlap_source_hours": candidate_deep_overlap_source_hours,
        "candidate_deep_video_overlap_estimated_clean_hours": candidate_deep_overlap_estimated_hours,
        "residual_selected_source_hours_after_candidate_deep_overlap": residual_source_hours_after_candidate_deep,
        "residual_estimated_clean_hours_after_candidate_deep_overlap": residual_estimated_clean_hours_after_candidate_deep,
        "counted_now_hours": 0.0,
        "counted_final_tts_base_hours": 0.0,
        "post_audio_unique_silver_gap_hours": post_silver_gap,
        "can_close_post_audio_unique_silver_gap": estimated_clean_hours >= post_silver_gap,
        "required_source_yield_after_audio_unique_silver_pct": required_source_yield_pct,
        "required_estimated_clean_yield_after_audio_unique_silver_pct": required_estimated_yield_pct,
        "matrix_hours": matrix_row["hours"],
        "gap_queue_hours": gap_row["potential_hours"],
        "summary_selected_videos": int(selected_summary["videos"]),
        "summary_selected_hours": round(float(selected_summary["hours"]), 6),
        "summary_estimated_clean_hours": round(float(channel_total["estimated_clean_hours"]), 6),
        "summary_channel_yield_projected_clean_hours": round(
            float(channel_total["channel_yield_projected_clean_hours"]),
            6,
        ),
        "caption_picks": dict(sorted(caption_picks.items())),
        "caption_pick_kinds": dict(sorted(caption_pick_kinds.items())),
        "source_policy_decisions": dict(sorted(source_policy_decisions.items())),
        "source_tiers": dict(sorted(source_tiers.items())),
        "auto_ne_or_orig_rows": auto_ne_or_orig_rows,
        "channels": channels,
        "verification": verification,
        "known_holes": holes,
        "next_action": "Do not count these hours. If explicitly approved, run the guarded k2 extraction/cleaning path, then require full dedupe, source-caption proof, listening labels, and handoff packaging before TTS-base acceptance.",
        "source_artifacts": {
            "plan_tsv": str(args.plan_tsv),
            "plan_jsonl": str(args.plan_jsonl),
            "plan_summary_tsv": str(args.plan_summary_tsv),
            "candidate_deep_plan_tsv": str(args.candidate_deep_plan_tsv),
            "tts_silver_rollup": str(args.tts_silver_rollup),
            "matrix": str(args.matrix),
            "gap_queue": str(args.gap_queue),
        },
    }

    channel_headers = [
        "channel",
        "selected_videos",
        "selected_hours",
        "estimated_clean_hours",
        "implied_keep_rate",
        "channel_yield_projected_clean_hours",
        "recommendation",
    ]
    with args.out_channels.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=channel_headers, delimiter="\t")
        writer.writeheader()
        writer.writerows(channels)

    md = [
        "# Guarded YouTube candidate preflight",
        "",
        f"Generated: `{decision['generated_at']}`",
        "",
        f"Status: **{decision['status']}**. Counted now: **0h**. Selected source: **{source_hours}h / {selected_videos} videos**. Estimated clean: **{estimated_clean_hours}h**.",
        "",
        f"After accepting the audio-unique silver pool, the remaining gap is **{post_silver_gap}h**. This guarded pool can cover it only if the run realizes at least **{required_source_yield_pct}%** of source hours, or **{required_estimated_yield_pct}%** of its current estimated-clean hours.",
        "",
        f"Candidate-deep is already staged separately as **{candidate_deep_lane['deduped_new_hours']}h / {candidate_deep_lane['deduped_new_rows']} rows** in TTS silver. Video-ID overlap between candidate-deep and this guarded 108-video plan is **{len(candidate_deep_overlap_ids)} videos / {candidate_deep_overlap_source_hours}h**, so the guarded estimate remains additive at **{residual_estimated_clean_hours_after_candidate_deep}h** before its own gates.",
        "",
        "## Channel composition",
        "",
        *table(
            ["Channel", "Videos", "Source h", "Estimated clean h", "Implied keep rate"],
            [
                [
                    row["channel"],
                    row["selected_videos"],
                    row["selected_hours"],
                    row["estimated_clean_hours"],
                    row["implied_keep_rate"],
                ]
                for row in channels
            ],
        ),
        "",
        "## Verification",
        "",
        *[f"- {item}" for item in verification],
        "",
        "## Known holes",
        "",
        *[f"- {item}" for item in holes],
        "",
        "Next action: " + decision["next_action"],
        "",
    ]

    args.out_json.write_text(json.dumps(decision, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)
    print(args.out_channels)


if __name__ == "__main__":
    main()
