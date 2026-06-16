#!/usr/bin/env python3
"""Rank clean-audio fallback pools by current readiness and remaining gates."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_GATE_MATRIX = CATALOG / "clean_audio_candidate_gate_matrix_20260614.json"
DEFAULT_LISTENING_INDEX = CATALOG / "listening_review_pack_index_20260614.json"
DEFAULT_K2_QUEUE = CATALOG / "k2_next_action_queue_20260614.json"
DEFAULT_SHORTFALL_PLAN = CATALOG / "low_risk_yield_shortfall_fallback_plan_20260614.json"
DEFAULT_HF_ADDITIVITY = CATALOG / "hf_public_fallback_additivity_audit_20260614.json"
DEFAULT_HF_LICENSE = CATALOG / "hf_public_fallback_license_provenance_20260614.json"
DEFAULT_POST_EXPORT = CATALOG / "single_human_post_export_accounting_preview_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "clean_audio_fallback_readiness_board_20260614.json"
DEFAULT_OUT_MD = CATALOG / "clean_audio_fallback_readiness_board_20260614.md"
DEFAULT_OUT_TSV = CATALOG / "clean_audio_fallback_readiness_board_20260614.tsv"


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


def freshness(row: dict[str, Any]) -> str:
    item = str(row.get("item") or "")
    if item == "accepted_clean_base_now":
        return "counted_base"
    if item == "promote_audio_unique_tts_silver":
        return "staged_not_counted"
    if row.get("hours", 0) and row.get("can_close_post_silver_gap") is True:
        return "fresh_can_close_gap"
    if row.get("hours", 0):
        return "fresh_small_or_estimated"
    return "nonadditive_or_zero"


def readiness_bucket(row: dict[str, Any]) -> str:
    gates = set(row.get("blocking_gates") or [])
    item = str(row.get("item") or "")
    if item == "accepted_clean_base_now":
        return "counted"
    if item == "promote_audio_unique_tts_silver":
        return "label_and_acceptance_blocked"
    if "explicit_approval" in gates:
        return "guarded_requires_approval"
    if "license_policy" in gates or "source_provenance" in gates or "upstream_source_review" in gates:
        return "policy_source_blocked"
    if "human_listening_labels" in gates or "human_listening" in gates or "listening" in gates:
        return "label_blocked"
    if "machine_audio_quality" in gates or "full_cleaning_run" in gates or "dedupe" in gates:
        return "machine_gate_blocked"
    return "needs_review"


def first_gate(row: dict[str, Any]) -> str:
    gates = list(row.get("blocking_gates") or [])
    return gates[0] if gates else ""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--gate-matrix", type=Path, default=DEFAULT_GATE_MATRIX)
    parser.add_argument("--listening-index", type=Path, default=DEFAULT_LISTENING_INDEX)
    parser.add_argument("--k2-queue", type=Path, default=DEFAULT_K2_QUEUE)
    parser.add_argument("--shortfall-plan", type=Path, default=DEFAULT_SHORTFALL_PLAN)
    parser.add_argument("--hf-additivity", type=Path, default=DEFAULT_HF_ADDITIVITY)
    parser.add_argument("--hf-license", type=Path, default=DEFAULT_HF_LICENSE)
    parser.add_argument("--post-export", type=Path, default=DEFAULT_POST_EXPORT)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    gate_matrix = read_json(args.gate_matrix)
    listening_index = read_json(args.listening_index)
    k2_queue = read_json(args.k2_queue)
    shortfall_plan = read_json(args.shortfall_plan)
    hf_additivity = read_json(args.hf_additivity)
    hf_license = read_json(args.hf_license)
    post_export = read_json(args.post_export) if args.post_export.exists() else {}

    active_groups = {
        row.get("group"): row for row in listening_index.get("group_rows", []) if row.get("group")
    }
    rows: list[dict[str, Any]] = []
    for row in gate_matrix.get("rows", []):
        item = row.get("item")
        if item == "accepted_clean_base_now":
            continue
        group = active_groups.get(item) or {}
        board_row = {
            "rank": row.get("rank", ""),
            "item": item,
            "class": row.get("class", ""),
            "status": row.get("status", ""),
            "readiness_bucket": readiness_bucket(row),
            "freshness": freshness(row),
            "candidate_hours": row.get("hours", 0.0),
            "counted_now_hours": row.get("counted_now_hours", 0.0),
            "can_close_post_silver_gap": row.get("can_close_post_silver_gap", ""),
            "first_gate": first_gate(row),
            "blocking_gates": ",".join(row.get("blocking_gates") or []),
            "label_rows_open": group.get("unlabeled_rows", ""),
            "review_files_ready": group.get("all_review_files_ready", ""),
            "audio_ready": group.get("all_audio_ready", ""),
            "k2_compute_required": "",
            "approval_required": "explicit_approval" in set(row.get("blocking_gates") or []),
            "next_action": row.get("next_action", ""),
            "evidence": row.get("evidence", ""),
        }
        for k2_row in k2_queue.get("rows", []):
            if k2_row.get("item") == item:
                board_row["k2_compute_required"] = k2_row.get("k2_compute_required", "")
                board_row["approval_required"] = k2_row.get("approval_required", board_row["approval_required"])
                break
        rows.append(board_row)

    priority_order = {
        "label_and_acceptance_blocked": 0,
        "label_blocked": 1,
        "policy_source_blocked": 2,
        "guarded_requires_approval": 3,
        "machine_gate_blocked": 4,
        "needs_review": 5,
    }
    actionable_rows = sorted(
        [row for row in rows if row["freshness"] != "nonadditive_or_zero"],
        key=lambda row: (
            priority_order.get(str(row["readiness_bucket"]), 99),
            not bool(row["can_close_post_silver_gap"] is True),
            -float(row["candidate_hours"] or 0.0),
        ),
    )

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_not_counting",
        "accepted_clean_hours_now": gate_matrix["accepted_clean_hours_now"],
        "target_hours": gate_matrix["target_hours"],
        "final_tts_base_ready_hours": gate_matrix["final_tts_base_ready_hours"],
        "post_export_status": post_export.get("status", ""),
        "post_export_undecided_hours": post_export.get("undecided_represented_hours", 0.0),
        "low_risk_all_keep_surplus_hours": shortfall_plan["all_keep_surplus_hours"],
        "low_risk_required_keep_pct": shortfall_plan["required_low_risk_keep_pct"],
        "k2_status": k2_queue["status"],
        "k2_ready": k2_queue["k2_ready"],
        "k2_idle_pct": k2_queue["k2_idle_pct"],
        "immediately_runnable_k2_rows": k2_queue["immediately_runnable_k2_rows"],
        "guarded_k2_rows": k2_queue["guarded_k2_rows"],
        "hf_estimated_combined_fresh_hours": hf_additivity["combined_deep_sample_plus_podcast_fresh_hours"],
        "hf_estimate_can_cover_post_silver_gap": hf_additivity["can_cover_post_silver_gap_by_estimate"],
        "hf_countable_after_license_policy_hours": hf_license["countable_after_license_policy_hours"],
        "hf_can_cover_post_silver_gap_after_license_policy": hf_license["can_cover_post_silver_gap_after_license_policy"],
        "rows": rows,
        "actionable_rows": actionable_rows,
        "recommended_order": [row["item"] for row in actionable_rows[:6]],
        "next_actions": [
            "Finish/export the single-human staged low-risk labels first; this is the only current route that can cross 1000h without launching guarded extraction.",
            "If low-risk keep rate falls below 97.422%, use the post-export preview to size the shortfall before spending k2 or policy time.",
            "For fallback without new YouTube extraction, resolve HF license/source provenance for Shunyalabs/Bijay13/Biplov before more packaging work.",
            "Do not launch guarded YouTube or legacy podcast k2 jobs without explicit approval; k2 is available but compute is not the current blocker.",
        ],
        "known_holes": [
            "HF combined fallback can cover the post-silver gap only as an estimate; license/source policy reduces currently countable HF fallback to 2.533181h.",
            "Shunyalabs and Bijay13 are full-materialized candidates, but both remain 0 counted because license/source, machine-risk review, listening, and packaging are open.",
            "The guarded 114.5277h YouTube candidate could close a shortfall, but it requires explicit approval and a full cleaner/dedupe/listening/handoff run.",
            "This board ranks fallback readiness; it does not count clean hours or apply labels.",
        ],
        "out_tsv": str(args.out_tsv),
        "source_artifacts": {
            "gate_matrix": str(args.gate_matrix),
            "listening_index": str(args.listening_index),
            "k2_queue": str(args.k2_queue),
            "shortfall_plan": str(args.shortfall_plan),
            "hf_additivity": str(args.hf_additivity),
            "hf_license": str(args.hf_license),
            "post_export": str(args.post_export),
        },
    }

    fields = [
        "rank",
        "item",
        "class",
        "status",
        "readiness_bucket",
        "freshness",
        "candidate_hours",
        "counted_now_hours",
        "can_close_post_silver_gap",
        "first_gate",
        "blocking_gates",
        "label_rows_open",
        "review_files_ready",
        "audio_ready",
        "k2_compute_required",
        "approval_required",
        "next_action",
        "evidence",
    ]
    args.out_tsv.parent.mkdir(parents=True, exist_ok=True)
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Clean-audio fallback readiness board",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        f"Status: **{summary['status']}**. Accepted clean hours: **{summary['accepted_clean_hours_now']}h**. Final TTS-base ready hours: **{summary['final_tts_base_ready_hours']}h**.",
        f"Single-human post-export status: **{summary['post_export_status']}** with **{summary['post_export_undecided_hours']}h** still undecided. Low-risk all-keep surplus: **{summary['low_risk_all_keep_surplus_hours']}h**; required keep rate: **{summary['low_risk_required_keep_pct']}%**.",
        f"k2: **{summary['k2_status']}**, ready **{summary['k2_ready']}**, idle **{summary['k2_idle_pct']}%**, immediately runnable k2 rows **{summary['immediately_runnable_k2_rows']}**, guarded k2 rows **{summary['guarded_k2_rows']}**.",
        f"HF fallback estimate: **{summary['hf_estimated_combined_fresh_hours']}h** can cover post-silver gap by estimate: **{summary['hf_estimate_can_cover_post_silver_gap']}**. After current license policy, countable HF fallback is **{summary['hf_countable_after_license_policy_hours']}h**, can cover: **{summary['hf_can_cover_post_silver_gap_after_license_policy']}**.",
        "",
        "## Recommended Order",
        "",
        *line_table(
            ["Order", "Item"],
            [[idx, item] for idx, item in enumerate(summary["recommended_order"], start=1)],
        ),
        "",
        "## Actionable Rows",
        "",
        *line_table(
            ["Item", "Hours", "Readiness", "First gate", "Can close", "Open labels", "Approval", "Next action"],
            [
                [
                    row["item"],
                    row["candidate_hours"],
                    row["readiness_bucket"],
                    row["first_gate"],
                    row["can_close_post_silver_gap"],
                    row["label_rows_open"],
                    row["approval_required"],
                    row["next_action"],
                ]
                for row in actionable_rows[:10]
            ],
        ),
        "",
        "## Next Actions",
        "",
        *[f"- {action}" for action in summary["next_actions"]],
        "",
        "## Holes",
        "",
        *[f"- {hole}" for hole in summary["known_holes"]],
        "",
        f"Board TSV: `{summary['out_tsv']}`",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)
    print(args.out_tsv)


if __name__ == "__main__":
    main()
