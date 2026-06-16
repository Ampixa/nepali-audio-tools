#!/usr/bin/env python3
"""Write the post-label decision state for the active 640-row low-risk route."""

from __future__ import annotations

import argparse
import json
import math
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_YIELD_FORECAST = CATALOG / "risk_exclusion_label_yield_forecast_20260614.json"
DEFAULT_ACCEPTANCE_CHECKLIST = CATALOG / "risk_exclusion_acceptance_checklist_20260614.json"
DEFAULT_FALLBACK_PLAN = CATALOG / "low_risk_yield_shortfall_fallback_plan_20260614.json"
DEFAULT_REVIEWER_PROGRESS = CATALOG / "low_risk_reviewer_progress_20260614.json"
DEFAULT_LABEL_APPLY = CATALOG / "available_label_apply_summary_20260614.json"
DEFAULT_K2_QUEUE = CATALOG / "k2_next_action_queue_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "risk_exclusion_post_label_decision_20260614.json"
DEFAULT_OUT_MD = CATALOG / "risk_exclusion_post_label_decision_20260614.md"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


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
    parser.add_argument("--yield-forecast", type=Path, default=DEFAULT_YIELD_FORECAST)
    parser.add_argument("--acceptance-checklist", type=Path, default=DEFAULT_ACCEPTANCE_CHECKLIST)
    parser.add_argument("--fallback-plan", type=Path, default=DEFAULT_FALLBACK_PLAN)
    parser.add_argument("--reviewer-progress", type=Path, default=DEFAULT_REVIEWER_PROGRESS)
    parser.add_argument("--label-apply", type=Path, default=DEFAULT_LABEL_APPLY)
    parser.add_argument("--k2-queue", type=Path, default=DEFAULT_K2_QUEUE)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    forecast = read_json(args.yield_forecast)
    checklist = read_json(args.acceptance_checklist)
    fallback = read_json(args.fallback_plan)
    reviewer_progress = read_json(args.reviewer_progress)
    label_apply = read_json(args.label_apply)
    k2_queue = read_json(args.k2_queue)

    total_rows = sum(int(group["review_rows"]) for group in forecast["groups"])
    labeled_rows = sum(int(group["labeled_rows"]) for group in forecast["groups"])
    unlabeled_rows = sum(int(group["unlabeled_rows"]) for group in forecast["groups"])
    keep_rows = sum(int(group["keep_rows"]) for group in forecast["groups"])
    reject_rows = sum(int(group["reject_rows"]) for group in forecast["groups"])
    review_rows = sum(int(group["review_rows_needing_resolution"]) for group in forecast["groups"])
    required_keep_rate = float(forecast["aggregate_required_keep_rate"])
    approximate_required_keep_rows = math.ceil(total_rows * required_keep_rate)

    all_labels_complete = bool(forecast["all_groups_complete_for_accounting"])
    enough_by_labeled_rate = bool(forecast["enough_by_labeled_rate"])
    checklist_open_gates = sorted({gate for item in checklist["items"] for gate in item["open_gates"]})
    non_accounting_open_gates = [gate for gate in checklist_open_gates if gate != "final_acceptance_accounting"]
    fallback_by_name = {row["name"]: row for row in fallback["fallback_pools"]}

    if not all_labels_complete:
        status = "waiting_for_640_label_exports"
        decision = "wait_for_labels"
        next_action = "Import/merge/apply the 10 low-risk shard exports, then refresh this decision."
    elif not enough_by_labeled_rate:
        status = "fallback_required_after_labels"
        decision = "do_not_accept_without_fallback"
        next_action = "Use the fallback plan according to the realized shortfall before updating accepted-clean accounting."
    elif non_accounting_open_gates:
        status = "labels_sufficient_gates_open"
        decision = "hold_for_policy_or_package_gates"
        next_action = "Close non-accounting gates, especially IndicVoices policy if needed, then rerun validation."
    else:
        status = "ready_for_final_acceptance_accounting"
        decision = "can_accept_after_final_accounting_record"
        next_action = "Record accepted-clean accounting for the low-risk slices and rerun full validation."

    rows = [
        {
            "item": "risk_exclusion_low_risk_route",
            "candidate_hours": forecast["combined_low_risk_candidate_hours"],
            "projected_total_if_all_keep": forecast["preview_total_if_all_keep"],
            "projected_total_from_labeled_rate": forecast["projected_total_from_labeled_rate"],
            "required_keep_pct": forecast["aggregate_required_keep_pct"],
            "approx_required_keep_rows": approximate_required_keep_rows,
            "labeled_rows": labeled_rows,
            "total_rows": total_rows,
            "keep_rows": keep_rows,
            "reject_rows": reject_rows,
            "review_rows": review_rows,
            "unlabeled_rows": unlabeled_rows,
            "decision": decision,
        },
        {
            "item": "legacy_podcast_conservative_requeue",
            "candidate_hours": fallback_by_name["legacy_podcast_conservative_requeue"]["candidate_hours"],
            "projected_total_if_all_keep": "",
            "projected_total_from_labeled_rate": "",
            "required_keep_pct": "",
            "approx_required_keep_rows": "",
            "labeled_rows": "",
            "total_rows": "",
            "keep_rows": "",
            "reject_rows": "",
            "review_rows": "",
            "unlabeled_rows": "",
            "decision": "only_if_shortfall_lte_2.990834h_and_ack_explicit",
        },
        {
            "item": "guarded_candidate_after_listening_combined",
            "candidate_hours": fallback_by_name["guarded_candidate_after_listening_combined"]["candidate_hours"],
            "projected_total_if_all_keep": "",
            "projected_total_from_labeled_rate": "",
            "required_keep_pct": "",
            "approx_required_keep_rows": "",
            "labeled_rows": "",
            "total_rows": "",
            "keep_rows": "",
            "reject_rows": "",
            "review_rows": "",
            "unlabeled_rows": "",
            "decision": "fallback_for_larger_shortfall_requires_explicit_approval",
        },
    ]

    out = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": status,
        "decision": decision,
        "accepted_clean_hours_now": forecast["accepted_clean_hours_now"],
        "target_hours": 1000.0,
        "gap_hours": forecast["gap_hours"],
        "candidate_hours": forecast["combined_low_risk_candidate_hours"],
        "required_keep_rate": required_keep_rate,
        "required_keep_pct": forecast["aggregate_required_keep_pct"],
        "approximate_required_keep_rows": approximate_required_keep_rows,
        "labeled_rows": labeled_rows,
        "total_rows": total_rows,
        "unlabeled_rows": unlabeled_rows,
        "keep_rows": keep_rows,
        "reject_rows": reject_rows,
        "review_rows": review_rows,
        "all_labels_complete": all_labels_complete,
        "enough_by_labeled_rate": enough_by_labeled_rate,
        "projected_total_from_labeled_rate": forecast["projected_total_from_labeled_rate"],
        "projected_total_if_all_keep": forecast["preview_total_if_all_keep"],
        "surplus_if_all_keep": forecast["preview_surplus_if_all_keep"],
        "checklist_status": checklist["status"],
        "checklist_open_gates": checklist_open_gates,
        "non_accounting_open_gates": non_accounting_open_gates,
        "missing_shard_exports": reviewer_progress["missing_shard_exports"],
        "available_label_exports": label_apply["available_label_exports"],
        "shard_merge_missing_exports": label_apply["shard_merge_missing_exports"],
        "k2_queue_status": k2_queue["status"],
        "next_action": next_action,
        "rows": rows,
        "known_holes": [
            "This decision uses the active 640-row low-risk route, not the older 960-row broad shortest path.",
            "Approximate required keep rows assume uniform row weighting; final acceptance still uses source-hour accounting.",
            "IndicVoices hours still require the policy gate before they can count.",
            "Fallback rows remain 0 counted hours until their own launch, gate, label, and acceptance paths close.",
        ],
        "counting_rule": "Decision aid only. It does not change accepted clean hours.",
        "source_artifacts": {
            "yield_forecast": str(args.yield_forecast),
            "acceptance_checklist": str(args.acceptance_checklist),
            "fallback_plan": str(args.fallback_plan),
            "reviewer_progress": str(args.reviewer_progress),
            "label_apply": str(args.label_apply),
            "k2_queue": str(args.k2_queue),
        },
    }
    args.out_json.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    lines = [
        "# Risk-exclusion post-label decision",
        "",
        f"Generated: {out['generated_at']}",
        "",
        *table(
            ["Metric", "Value"],
            [
                ["status", out["status"]],
                ["decision", out["decision"]],
                ["accepted clean hours now", out["accepted_clean_hours_now"]],
                ["gap hours", out["gap_hours"]],
                ["candidate hours", out["candidate_hours"]],
                ["required keep rate", f"{out['required_keep_pct']}%"],
                ["approx required keep rows", out["approximate_required_keep_rows"]],
                ["label progress", f"{out['labeled_rows']} / {out['total_rows']}"],
                ["missing shard exports", out["missing_shard_exports"]],
                ["projected total if all keep", out["projected_total_if_all_keep"]],
                ["projected total from labeled rate", out["projected_total_from_labeled_rate"]],
                ["checklist open gates", ",".join(out["checklist_open_gates"])],
                ["next action", out["next_action"]],
            ],
        ),
        "",
        "## Rows",
        "",
        *table(
            [
                "Item",
                "Candidate h",
                "Required keep %",
                "Approx keep rows",
                "Labels",
                "Keep",
                "Reject",
                "Review",
                "Decision",
            ],
            [
                [
                    row["item"],
                    row["candidate_hours"],
                    row["required_keep_pct"],
                    row["approx_required_keep_rows"],
                    f"{row['labeled_rows']} / {row['total_rows']}" if row["total_rows"] != "" else "",
                    row["keep_rows"],
                    row["reject_rows"],
                    row["review_rows"],
                    row["decision"],
                ]
                for row in rows
            ],
        ),
        "",
        "## Known Holes",
        "",
        *[f"- {hole}" for hole in out["known_holes"]],
        "",
        f"Counting rule: {out['counting_rule']}",
        "",
    ]
    args.out_md.write_text("\n".join(lines), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)


if __name__ == "__main__":
    main()
