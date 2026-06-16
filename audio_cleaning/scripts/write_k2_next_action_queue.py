#!/usr/bin/env python3
"""Write the current k2 execution queue for clean-audio closure."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_K2_UTILIZATION = CATALOG / "k2_utilization_audit_20260614.json"
DEFAULT_K2_INVENTORY = CATALOG / "k2_cleaner_deployment_inventory_20260613.json"
DEFAULT_SNAPSHOT = CATALOG / "clean_audio_current_snapshot_20260614.json"
DEFAULT_LABEL_PROGRESS = CATALOG / "low_risk_reviewer_progress_20260614.json"
DEFAULT_LABEL_APPLY = CATALOG / "available_label_apply_summary_20260614.json"
DEFAULT_FALLBACK_PLAN = CATALOG / "low_risk_yield_shortfall_fallback_plan_20260614.json"
DEFAULT_PIPELINE_MAP = CATALOG / "clean_audio_pipeline_map_20260613.md"
DEFAULT_OUT_JSON = CATALOG / "k2_next_action_queue_20260614.json"
DEFAULT_OUT_MD = CATALOG / "k2_next_action_queue_20260614.md"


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
    parser.add_argument("--k2-utilization", type=Path, default=DEFAULT_K2_UTILIZATION)
    parser.add_argument("--k2-inventory", type=Path, default=DEFAULT_K2_INVENTORY)
    parser.add_argument("--snapshot", type=Path, default=DEFAULT_SNAPSHOT)
    parser.add_argument("--label-progress", type=Path, default=DEFAULT_LABEL_PROGRESS)
    parser.add_argument("--label-apply", type=Path, default=DEFAULT_LABEL_APPLY)
    parser.add_argument("--fallback-plan", type=Path, default=DEFAULT_FALLBACK_PLAN)
    parser.add_argument("--pipeline-map", type=Path, default=DEFAULT_PIPELINE_MAP)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    k2 = read_json(args.k2_utilization)
    inventory = read_json(args.k2_inventory)
    snapshot = read_json(args.snapshot)
    label_progress = read_json(args.label_progress)
    label_apply = read_json(args.label_apply)
    fallback = read_json(args.fallback_plan)

    fallback_by_name = {row["name"]: row for row in fallback.get("fallback_pools", [])}
    low_risk_unlabeled = int(label_progress.get("assigned_rows", 0)) - int(label_progress.get("labeled_rows", 0))
    active_clean_jobs = int((k2.get("process_summary") or {}).get("active_clean_audio_job_lines") or 0)
    k2_ready = (
        k2.get("status") == "ok"
        and inventory.get("pipeline_root_status") == "present"
        and inventory.get("venv_status") == "present_executable"
        and int(inventory.get("present_file_count") or 0) == int(inventory.get("expected_file_count") or 0)
    )

    rows: list[dict[str, Any]] = [
        {
            "rank": 1,
            "item": "import_and_apply_low_risk_reviewer_exports",
            "class": "label_blocked_local_apply",
            "candidate_hours": fallback.get("combined_low_risk_candidate_hours", 0),
            "counted_now_hours": 0.0,
            "k2_compute_required": False,
            "approval_required": False,
            "status": "waiting_for_reviewer_exports",
            "blocking_gates": ["human_listening_labels"],
            "evidence": str(args.label_progress),
            "next_action": "Wait for the 10 shard exports, import them, merge, apply, refresh reports, then evaluate promotion.",
        },
        {
            "rank": 2,
            "item": "legacy_podcast_conservative_requeue",
            "class": "small_ack_guarded_k2_fallback",
            "candidate_hours": (fallback_by_name.get("legacy_podcast_conservative_requeue") or {}).get(
                "candidate_hours", 0
            ),
            "counted_now_hours": 0.0,
            "k2_compute_required": True,
            "approval_required": True,
            "status": (fallback_by_name.get("legacy_podcast_conservative_requeue") or {}).get(
                "status", "unknown"
            ),
            "blocking_gates": (fallback_by_name.get("legacy_podcast_conservative_requeue") or {}).get(
                "blocking_gates", []
            ),
            "evidence": (fallback_by_name.get("legacy_podcast_conservative_requeue") or {}).get(
                "source_artifact", ""
            ),
            "next_action": "Prepared but not launched; use only as shortfall fallback after label yield is known and ACK_LEGACY_PODCAST_REQUEUE is explicitly set.",
        },
        {
            "rank": 3,
            "item": "candidate_after_listening_combined",
            "class": "guarded_youtube_k2_fallback",
            "candidate_hours": (fallback_by_name.get("guarded_candidate_after_listening_combined") or {}).get(
                "candidate_hours", snapshot.get("guarded_candidate_hours", 0)
            ),
            "counted_now_hours": 0.0,
            "k2_compute_required": True,
            "approval_required": True,
            "status": (fallback_by_name.get("guarded_candidate_after_listening_combined") or {}).get(
                "status", "guarded_not_run"
            ),
            "blocking_gates": (fallback_by_name.get("guarded_candidate_after_listening_combined") or {}).get(
                "blocking_gates", []
            ),
            "evidence": (fallback_by_name.get("guarded_candidate_after_listening_combined") or {}).get(
                "source_artifact", ""
            ),
            "next_action": "Do not launch unless explicit approval is given; then run the production k2 cleaner path with its guard enabled.",
        },
        {
            "rank": 4,
            "item": "hf_shunyalabs_nepali_speech_dataset",
            "class": "policy_blocked_hf_fallback",
            "candidate_hours": (fallback_by_name.get("hf_shunyalabs_nepali_speech_dataset") or {}).get(
                "candidate_hours", 0
            ),
            "counted_now_hours": 0.0,
            "k2_compute_required": False,
            "approval_required": False,
            "status": (fallback_by_name.get("hf_shunyalabs_nepali_speech_dataset") or {}).get(
                "status", "unknown"
            ),
            "blocking_gates": (fallback_by_name.get("hf_shunyalabs_nepali_speech_dataset") or {}).get(
                "blocking_gates", []
            ),
            "evidence": (fallback_by_name.get("hf_shunyalabs_nepali_speech_dataset") or {}).get("source_artifact", ""),
            "next_action": "Resolve license/source provenance and listening/QC gates before spending packaging effort.",
        },
    ]

    immediately_runnable = [
        row
        for row in rows
        if row["k2_compute_required"]
        and not row["approval_required"]
        and row["status"] not in {"waiting_for_reviewer_exports", "full_materialized_policy_review_required"}
    ]
    guarded = [row for row in rows if row["approval_required"]]
    label_blocked = [row for row in rows if "human_listening_labels" in row["blocking_gates"]]
    policy_blocked = [row for row in rows if any("policy" in gate or "provenance" in gate for gate in row["blocking_gates"])]

    summary_status = "k2_ready_but_clean_hours_blocked"
    if not k2_ready:
        summary_status = "k2_runtime_not_ready"
    elif active_clean_jobs:
        summary_status = "k2_clean_audio_jobs_active"

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": summary_status,
        "k2_ready": k2_ready,
        "k2_utilization_state": k2.get("utilization_state"),
        "k2_cpu_count": (k2.get("cpu") or {}).get("cpu_count"),
        "k2_idle_pct": (k2.get("cpu") or {}).get("idle_pct"),
        "k2_load_1m": (k2.get("cpu") or {}).get("load_1m"),
        "active_clean_audio_job_lines": active_clean_jobs,
        "required_runtime_files": f"{inventory.get('present_file_count')} / {inventory.get('expected_file_count')}",
        "expected_handoffs": f"{inventory.get('present_handoff_count')} / {inventory.get('expected_handoff_count')}",
        "accepted_clean_hours_now": snapshot.get("accepted_clean_hours_now"),
        "final_tts_base_ready_hours": snapshot.get("final_tts_base_ready_hours"),
        "low_risk_candidate_hours": fallback.get("combined_low_risk_candidate_hours"),
        "low_risk_labeled_rows": label_progress.get("labeled_rows"),
        "low_risk_total_rows": label_progress.get("assigned_rows"),
        "low_risk_unlabeled_rows": low_risk_unlabeled,
        "missing_shard_exports": label_progress.get("missing_shard_exports"),
        "available_label_exports": label_apply.get("available_label_exports"),
        "shard_merge_missing_exports": label_apply.get("shard_merge_missing_exports"),
        "immediately_runnable_k2_rows": len(immediately_runnable),
        "guarded_k2_rows": len(guarded),
        "label_blocked_rows": len(label_blocked),
        "policy_blocked_rows": len(policy_blocked),
        "rows": rows,
        "known_holes": [
            "This queue does not launch jobs; it records what is safe or blocked from the current artifacts.",
            "The small legacy podcast fallback should only be launched after the low-risk label yield is known and ACK_LEGACY_PODCAST_REQUEUE is explicitly set.",
            "The guarded YouTube candidate remains disabled until explicit approval is given.",
            "Generated captions being stable is not treated as sufficient TTS-base evidence without listening labels.",
        ],
        "source_artifacts": {
            "k2_utilization": str(args.k2_utilization),
            "k2_inventory": str(args.k2_inventory),
            "snapshot": str(args.snapshot),
            "label_progress": str(args.label_progress),
            "label_apply": str(args.label_apply),
            "fallback_plan": str(args.fallback_plan),
            "pipeline_map": str(args.pipeline_map),
        },
    }

    args.out_json.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    lines = [
        "# k2 next-action queue",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        *table(
            ["Metric", "Value"],
            [
                ["status", summary["status"]],
                ["k2 ready", summary["k2_ready"]],
                ["k2 utilization", summary["k2_utilization_state"]],
                ["k2 idle pct", summary["k2_idle_pct"]],
                ["active clean jobs", summary["active_clean_audio_job_lines"]],
                ["accepted clean hours now", summary["accepted_clean_hours_now"]],
                ["final TTS-base ready", summary["final_tts_base_ready_hours"]],
                ["low-risk label progress", f"{summary['low_risk_labeled_rows']} / {summary['low_risk_total_rows']}"],
                ["missing shard exports", summary["missing_shard_exports"]],
                ["immediately runnable k2 rows", summary["immediately_runnable_k2_rows"]],
                ["guarded k2 rows", summary["guarded_k2_rows"]],
                ["label-blocked rows", summary["label_blocked_rows"]],
                ["policy-blocked rows", summary["policy_blocked_rows"]],
            ],
        ),
        "",
        "## Queue",
        "",
        *table(
            [
                "Rank",
                "Item",
                "Class",
                "Candidate h",
                "k2 compute",
                "Approval",
                "Status",
                "Blocking gates",
                "Next action",
            ],
            [
                [
                    row["rank"],
                    row["item"],
                    row["class"],
                    row["candidate_hours"],
                    row["k2_compute_required"],
                    row["approval_required"],
                    row["status"],
                    ",".join(row["blocking_gates"]),
                    row["next_action"],
                ]
                for row in rows
            ],
        ),
        "",
        "## Known Holes",
        "",
        *[f"- {hole}" for hole in summary["known_holes"]],
        "",
        "Counting rule: this queue adds 0 clean hours. It only states which k2 work is blocked, guarded, or available as fallback.",
    ]
    args.out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(args.out_json)
    print(args.out_md)


if __name__ == "__main__":
    main()
