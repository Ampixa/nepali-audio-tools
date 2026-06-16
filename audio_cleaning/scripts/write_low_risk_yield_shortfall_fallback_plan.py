#!/usr/bin/env python3
"""Write fallback triggers for low-risk yield shortfalls."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_YIELD_FORECAST = CATALOG / "risk_exclusion_label_yield_forecast_20260614.json"
DEFAULT_GUARDED_YOUTUBE = CATALOG / "guarded_youtube_candidate_preflight_20260614.json"
DEFAULT_YOUTUBE_ROLLUP = CATALOG / "youtube_podcast_opportunity_rollup_20260614.json"
DEFAULT_LEGACY_PODCAST_REQUEUE_PREFLIGHT = CATALOG / "legacy_podcast_requeue_preflight_20260614.json"
DEFAULT_SHUNYALABS = CATALOG / "hf_shunyalabs_nepali_speech_dataset_candidate_audit_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "low_risk_yield_shortfall_fallback_plan_20260614.json"
DEFAULT_OUT_MD = CATALOG / "low_risk_yield_shortfall_fallback_plan_20260614.md"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def line_table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def choose_fallback(shortfall: float, fallback_pools: list[dict[str, Any]]) -> str:
    if shortfall <= 0:
        return "none"
    for pool in fallback_pools:
        if pool["candidate_hours"] >= shortfall:
            return pool["name"]
    return "multiple_or_new_source_required"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--yield-forecast", type=Path, default=DEFAULT_YIELD_FORECAST)
    parser.add_argument("--guarded-youtube", type=Path, default=DEFAULT_GUARDED_YOUTUBE)
    parser.add_argument("--youtube-rollup", type=Path, default=DEFAULT_YOUTUBE_ROLLUP)
    parser.add_argument("--legacy-podcast-requeue-preflight", type=Path, default=DEFAULT_LEGACY_PODCAST_REQUEUE_PREFLIGHT)
    parser.add_argument("--shunyalabs", type=Path, default=DEFAULT_SHUNYALABS)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    forecast = read_json(args.yield_forecast)
    guarded = read_json(args.guarded_youtube)
    youtube_rollup = read_json(args.youtube_rollup)
    legacy_preflight = read_json(args.legacy_podcast_requeue_preflight)
    shunyalabs = read_json(args.shunyalabs)

    accepted = float(forecast["accepted_clean_hours_now"])
    candidate = float(forecast["combined_low_risk_candidate_hours"])
    target = 1000.0
    scenarios = []
    fallback_pools = [
        {
            "name": "legacy_podcast_conservative_requeue",
            "candidate_hours": round(float(legacy_preflight["conservative_requeue_hours"]), 6),
            "status": legacy_preflight["status"],
            "blocking_gates": legacy_preflight["blocking_gates_before_counting"],
            "approval_required_before_run": legacy_preflight["approval_required_before_launch"],
            "source_artifact": str(args.legacy_podcast_requeue_preflight),
            "plan_jsonl": legacy_preflight["plan_jsonl"],
            "run_script": legacy_preflight["run_script"],
            "channel_adjusted_ceiling_hours": legacy_preflight["channel_adjusted_ceiling_hours"],
            "blocked_old_strict_overlap_hours": legacy_preflight["blocked_old_strict_overlap_hours"],
        },
        {
            "name": "guarded_candidate_after_listening_combined",
            "candidate_hours": round(float(guarded["estimated_clean_hours"]), 6),
            "status": guarded["status"],
            "blocking_gates": [
                "explicit_approval",
                "full_cleaning_run",
                "dedupe",
                "source_caption_proof",
                "listening_labels",
                "handoff_packaging",
            ],
            "approval_required_before_run": True,
            "source_artifact": str(args.guarded_youtube),
        },
        {
            "name": "hf_shunyalabs_nepali_speech_dataset",
            "candidate_hours": round(float(shunyalabs["effective_candidate_hours"]), 6),
            "status": shunyalabs["status"],
            "blocking_gates": shunyalabs.get("blocking_gates", []),
            "approval_required_before_run": False,
            "source_artifact": str(args.shunyalabs),
        },
    ]

    scenario_specs = [
        (100.0, 1.0),
        (99.0, 0.99),
        (98.0, 0.98),
        (forecast["aggregate_required_keep_pct"], forecast["aggregate_required_keep_rate"]),
        (97.0, 0.97),
        (95.0, 0.95),
        (90.0, 0.90),
        (80.0, 0.80),
    ]
    for keep_pct, keep_rate in scenario_specs:
        kept_hours = round(candidate * keep_rate, 6)
        projected_total = round(accepted + kept_hours, 6)
        shortfall = round(max(0.0, target - projected_total), 6)
        scenarios.append(
            {
                "low_risk_keep_pct": keep_pct,
                "kept_low_risk_hours": kept_hours,
                "projected_total_hours": projected_total,
                "shortfall_hours": shortfall,
                "fallback_needed": shortfall > 0,
                "recommended_fallback": choose_fallback(shortfall, fallback_pools),
            }
        )

    out = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "fallback_planning_only",
        "accepted_clean_hours_now": round(accepted, 6),
        "target_hours": target,
        "base_gap_hours": round(target - accepted, 6),
        "combined_low_risk_candidate_hours": round(candidate, 6),
        "required_low_risk_keep_pct": forecast["aggregate_required_keep_pct"],
        "all_keep_total_hours": forecast["preview_total_if_all_keep"],
        "all_keep_surplus_hours": forecast["preview_surplus_if_all_keep"],
        "review_rows": sum(row["review_rows"] for row in forecast["groups"]),
        "labeled_rows": sum(row["labeled_rows"] for row in forecast["groups"]),
        "unlabeled_rows": sum(row["unlabeled_rows"] for row in forecast["groups"]),
        "scenarios": scenarios,
        "fallback_pools": fallback_pools,
        "counted_clean_hours_added_now": 0.0,
        "known_holes": [
            "Fallback pools remain 0 counted hours until their own gates close.",
            "The guarded YouTube pool must not be run without explicit approval.",
            "Legacy podcast conservative requeue is small and still needs launch ACK, current k2 gate, dedupe, labels, and final accounting.",
            "Shunyalabs has enough hours for large shortfalls but is blocked by missing license/source provenance plus listening and QC gates.",
        ],
        "counting_rule": "Planning only. This file does not accept, count, or launch fallback extraction.",
        "source_artifacts": {
            "yield_forecast": str(args.yield_forecast),
            "guarded_youtube": str(args.guarded_youtube),
            "youtube_rollup": str(args.youtube_rollup),
            "legacy_podcast_requeue_preflight": str(args.legacy_podcast_requeue_preflight),
            "shunyalabs": str(args.shunyalabs),
        },
    }
    args.out_json.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Low-risk yield shortfall fallback plan",
        "",
        f"Generated: {out['generated_at']}",
        "",
        *line_table(
            ["Metric", "Value"],
            [
                ["status", out["status"]],
                ["accepted clean hours now", out["accepted_clean_hours_now"]],
                ["base gap hours", out["base_gap_hours"]],
                ["combined low-risk candidate hours", out["combined_low_risk_candidate_hours"]],
                ["required low-risk keep rate", f"{out['required_low_risk_keep_pct']}%"],
                ["all-keep total", out["all_keep_total_hours"]],
                ["all-keep surplus", out["all_keep_surplus_hours"]],
                ["low-risk review rows", out["review_rows"]],
                ["unlabeled rows", out["unlabeled_rows"]],
                ["counted clean hours added now", out["counted_clean_hours_added_now"]],
            ],
        ),
        "",
        "## Keep-rate scenarios",
        "",
        *line_table(
            ["Keep %", "Kept h", "Projected total h", "Shortfall h", "Fallback", "Recommended pool"],
            [
                [
                    row["low_risk_keep_pct"],
                    row["kept_low_risk_hours"],
                    row["projected_total_hours"],
                    row["shortfall_hours"],
                    row["fallback_needed"],
                    row["recommended_fallback"],
                ]
                for row in scenarios
            ],
        ),
        "",
        "## Fallback pools",
        "",
        *line_table(
            ["Pool", "Candidate h", "Status", "Approval required", "Blocking gates"],
            [
                [
                    row["name"],
                    row["candidate_hours"],
                    row["status"],
                    row["approval_required_before_run"],
                    ",".join(row["blocking_gates"]),
                ]
                for row in fallback_pools
            ],
        ),
        "",
        "## Known holes",
        "",
        *(f"- {item}" for item in out["known_holes"]),
        "",
        f"Counting rule: {out['counting_rule']}",
    ]
    args.out_md.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"wrote {args.out_json}")
    print(f"wrote {args.out_md}")


if __name__ == "__main__":
    main()
