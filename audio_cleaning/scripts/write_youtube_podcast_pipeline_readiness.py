#!/usr/bin/env python3
"""Summarize YouTube/podcast cleaner readiness without launching guarded jobs."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_PIPELINE_MAP = CATALOG / "clean_audio_pipeline_map_20260613.md"
DEFAULT_K2_INVENTORY = CATALOG / "k2_cleaner_deployment_inventory_20260613.json"
DEFAULT_K2_UTILIZATION = CATALOG / "k2_utilization_audit_20260614.json"
DEFAULT_K2_QUEUE = CATALOG / "k2_next_action_queue_20260614.json"
DEFAULT_GUARDED_YOUTUBE = CATALOG / "guarded_youtube_candidate_preflight_20260614.json"
DEFAULT_LEGACY_PODCAST = CATALOG / "legacy_podcast_requeue_preflight_20260614.json"
DEFAULT_OPPORTUNITY = CATALOG / "youtube_podcast_opportunity_rollup_20260614.json"
DEFAULT_BACKGROUND_NOISE = CATALOG / "background_noise_automation_coverage_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "youtube_podcast_pipeline_readiness_20260614.json"
DEFAULT_OUT_MD = CATALOG / "youtube_podcast_pipeline_readiness_20260614.md"
DEFAULT_OUT_TSV = CATALOG / "youtube_podcast_pipeline_readiness_20260614.tsv"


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


def present_count(rows: list[dict[str, Any]]) -> int:
    return sum(1 for row in rows if row.get("status") == "present")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pipeline-map", type=Path, default=DEFAULT_PIPELINE_MAP)
    parser.add_argument("--k2-inventory", type=Path, default=DEFAULT_K2_INVENTORY)
    parser.add_argument("--k2-utilization", type=Path, default=DEFAULT_K2_UTILIZATION)
    parser.add_argument("--k2-queue", type=Path, default=DEFAULT_K2_QUEUE)
    parser.add_argument("--guarded-youtube", type=Path, default=DEFAULT_GUARDED_YOUTUBE)
    parser.add_argument("--legacy-podcast", type=Path, default=DEFAULT_LEGACY_PODCAST)
    parser.add_argument("--opportunity", type=Path, default=DEFAULT_OPPORTUNITY)
    parser.add_argument("--background-noise", type=Path, default=DEFAULT_BACKGROUND_NOISE)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    pipeline_map = args.pipeline_map.read_text(encoding="utf-8")
    k2_inventory = read_json(args.k2_inventory)
    k2_utilization = read_json(args.k2_utilization)
    k2_queue = read_json(args.k2_queue)
    guarded_youtube = read_json(args.guarded_youtube)
    legacy_podcast = read_json(args.legacy_podcast)
    opportunity = read_json(args.opportunity)
    background_noise = read_json(args.background_noise)

    files = k2_inventory.get("files", [])
    handoffs = k2_inventory.get("handoffs", [])
    optional_files = k2_inventory.get("optional_files", [])
    queue_rows = {row["item"]: row for row in k2_queue.get("rows", [])}

    rows = [
        {
            "item": "production_youtube_podcast_cleaner",
            "status": "ready",
            "candidate_hours": 0.0,
            "counted_hours": 0.0,
            "k2_compute_required": True,
            "approval_required": False,
            "guard_env": "",
            "primary_blocker": "none_for_readiness",
            "evidence": str(args.k2_inventory),
            "next_action": "Use the existing k2 cleaner path; do not create a parallel cleaner.",
        },
        {
            "item": "machine_background_noise_triage",
            "status": background_noise["status"],
            "candidate_hours": background_noise["represented_candidate_hours"],
            "counted_hours": 0.0,
            "k2_compute_required": False,
            "approval_required": False,
            "guard_env": "",
            "primary_blocker": "acceptance_policy_and_exception_review",
            "evidence": str(args.background_noise),
            "next_action": "Use basic audio metrics and AST event scores to prefill/risk-route audio-clean labels.",
        },
        {
            "item": "fastconformer_text_match_triage",
            "status": "ready_text_match_only",
            "candidate_hours": background_noise["represented_candidate_hours"],
            "counted_hours": 0.0,
            "k2_compute_required": False,
            "approval_required": False,
            "guard_env": "",
            "primary_blocker": "not_audio_clean_evidence",
            "evidence": str(args.background_noise),
            "next_action": "Use ASR/caption agreement for transcript stability only, not waveform cleanliness.",
        },
        {
            "item": "candidate_after_listening_combined",
            "status": guarded_youtube["status"],
            "candidate_hours": guarded_youtube["estimated_clean_hours"],
            "counted_hours": guarded_youtube["counted_now_hours"],
            "k2_compute_required": True,
            "approval_required": True,
            "guard_env": "ACK_LISTENING_REVIEW",
            "primary_blocker": "explicit_approval",
            "evidence": str(args.guarded_youtube),
            "next_action": queue_rows.get("candidate_after_listening_combined", {}).get("next_action", ""),
        },
        {
            "item": "legacy_podcast_conservative_requeue",
            "status": legacy_podcast["status"],
            "candidate_hours": legacy_podcast["conservative_requeue_hours"],
            "counted_hours": legacy_podcast["counted_clean_hours"],
            "k2_compute_required": True,
            "approval_required": legacy_podcast["approval_required_before_launch"],
            "guard_env": legacy_podcast["ack_env_var"],
            "primary_blocker": "optional_launch_ack",
            "evidence": str(args.legacy_podcast),
            "next_action": queue_rows.get("legacy_podcast_conservative_requeue", {}).get("next_action", ""),
        },
    ]

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_guarded_no_unapproved_launch",
        "pipeline_root": k2_inventory["pipeline_root"],
        "pipeline_root_status": k2_inventory["pipeline_root_status"],
        "venv_python": k2_inventory["venv_python"],
        "venv_status": k2_inventory["venv_status"],
        "required_runtime_files_present": present_count(files),
        "required_runtime_files_expected": k2_inventory["expected_file_count"],
        "optional_missing_files": [row["path"] for row in optional_files if row.get("status") != "present"],
        "handoffs_present": present_count(handoffs),
        "handoffs_expected": k2_inventory["expected_handoff_count"],
        "k2_ready": k2_queue["k2_ready"],
        "k2_utilization_state": k2_utilization["utilization_state"],
        "k2_idle_pct": k2_utilization["cpu"]["idle_pct"],
        "active_clean_audio_job_lines": k2_utilization["process_summary"]["active_clean_audio_job_lines"],
        "immediately_runnable_k2_rows": k2_queue["immediately_runnable_k2_rows"],
        "guarded_k2_rows": k2_queue["guarded_k2_rows"],
        "primary_blocker": "labels_policy_or_explicit_approval_not_compute",
        "verified_youtube_tts_silver_hours": opportunity["verified_youtube_tts_silver_hours"],
        "verified_podcast_extra_silver_hours": opportunity["verified_podcast_extra_silver_hours"],
        "guarded_youtube_status": guarded_youtube["status"],
        "guarded_youtube_selected_videos": guarded_youtube["selected_videos"],
        "guarded_youtube_estimated_clean_hours": guarded_youtube["estimated_clean_hours"],
        "legacy_podcast_status": legacy_podcast["status"],
        "legacy_podcast_conservative_requeue_hours": legacy_podcast["conservative_requeue_hours"],
        "background_noise_machine_pass_hours": background_noise["machine_audio_clean_pass_represented_hours"],
        "background_noise_human_exception_hours": background_noise["human_audio_clean_exception_represented_hours"],
        "fastconformer_public_model": (background_noise.get("hf_fastconformer_provenance") or {}).get("public_model", ""),
        "ampixa_public_fastconformer_models_checked": (background_noise.get("hf_fastconformer_provenance") or {}).get("ampixa_public_fastconformer_models_checked", ""),
        "pipeline_map_mentions_k2_root": k2_inventory["pipeline_root"] in pipeline_map,
        "rows": rows,
        "out_tsv": str(args.out_tsv),
        "known_holes": [
            "Generated or stable captions are useful transcript evidence, but they do not prove clean waveform quality for TTS training.",
            "AST/noise/SNR/level gates are automated proxies; they can miss quiet room tone, music beds, overlap, and perceptual distortion.",
            "FastConformer is deliberately kept as text-match triage, not ASR-base counting and not audio-clean acceptance.",
            "The guarded YouTube and legacy podcast jobs are ready to run on k2 but remain disabled until explicit approval/ACK gates are satisfied.",
            "This artifact proves pipeline readiness and blockers; it does not count any new silver-pair hours.",
        ],
        "source_artifacts": {
            "pipeline_map": str(args.pipeline_map),
            "k2_inventory": str(args.k2_inventory),
            "k2_utilization": str(args.k2_utilization),
            "k2_queue": str(args.k2_queue),
            "guarded_youtube": str(args.guarded_youtube),
            "legacy_podcast": str(args.legacy_podcast),
            "opportunity": str(args.opportunity),
            "background_noise": str(args.background_noise),
        },
    }

    fields = [
        "item",
        "status",
        "candidate_hours",
        "counted_hours",
        "k2_compute_required",
        "approval_required",
        "guard_env",
        "primary_blocker",
        "evidence",
        "next_action",
    ]
    args.out_tsv.parent.mkdir(parents=True, exist_ok=True)
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)

    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# YouTube/podcast pipeline readiness",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        f"Status: **{summary['status']}**. Pipeline root `{summary['pipeline_root']}` is **{summary['pipeline_root_status']}** with runtime files **{summary['required_runtime_files_present']} / {summary['required_runtime_files_expected']}** and handoffs **{summary['handoffs_present']} / {summary['handoffs_expected']}**.",
        f"k2 is ready **{summary['k2_ready']}**, utilization **{summary['k2_utilization_state']}**, idle **{summary['k2_idle_pct']}%**, active clean-audio jobs **{summary['active_clean_audio_job_lines']}**. Immediate runnable k2 rows: **{summary['immediately_runnable_k2_rows']}**; guarded rows: **{summary['guarded_k2_rows']}**.",
        f"Primary blocker: **{summary['primary_blocker']}**.",
        "",
        "## Current Signals",
        "",
        f"Background-noise/audio-clean machine pass: **{summary['background_noise_machine_pass_hours']}h**; human audio-clean exceptions: **{summary['background_noise_human_exception_hours']}h**.",
        f"FastConformer provenance: public model `{summary['fastconformer_public_model']}`; public ampixa FastConformer model count checked: **{summary['ampixa_public_fastconformer_models_checked']}**. This is text-match triage only.",
        f"Verified existing YouTube TTS-silver hours: **{summary['verified_youtube_tts_silver_hours']}h**. Verified podcast-extra silver hours: **{summary['verified_podcast_extra_silver_hours']}h**.",
        "",
        "## Rows",
        "",
        *line_table(
            ["Item", "Status", "Candidate h", "Counted h", "k2", "Approval", "Guard", "Blocker"],
            [
                [
                    row["item"],
                    row["status"],
                    row["candidate_hours"],
                    row["counted_hours"],
                    row["k2_compute_required"],
                    row["approval_required"],
                    row["guard_env"],
                    row["primary_blocker"],
                ]
                for row in rows
            ],
        ),
        "",
        "## Holes",
        "",
        *[f"- {hole}" for hole in summary["known_holes"]],
        "",
        "## Source Artifacts",
        "",
        *[f"- {name}: `{path}`" for name, path in summary["source_artifacts"].items()],
    ]
    args.out_md.write_text("\n".join(md) + "\n", encoding="utf-8")

    print(f"wrote {args.out_json}")
    print(f"wrote {args.out_md}")
    print(f"wrote {args.out_tsv}")


if __name__ == "__main__":
    main()
