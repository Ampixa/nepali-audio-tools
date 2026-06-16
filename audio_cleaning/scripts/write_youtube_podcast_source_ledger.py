#!/usr/bin/env python3
"""Write one ledger for mined YouTube/podcast pools and k2 readiness."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_OPPORTUNITY = CATALOG / "youtube_podcast_opportunity_rollup_20260614.json"
DEFAULT_PIPELINE = CATALOG / "youtube_podcast_pipeline_readiness_20260614.json"
DEFAULT_GUARDED = CATALOG / "guarded_youtube_candidate_preflight_20260614.json"
DEFAULT_LEGACY = CATALOG / "legacy_podcast_requeue_preflight_20260614.json"
DEFAULT_K2_INVENTORY = CATALOG / "k2_cleaner_deployment_inventory_20260613.json"
DEFAULT_K2_UTILIZATION = CATALOG / "k2_utilization_audit_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "youtube_podcast_source_ledger_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "youtube_podcast_source_ledger_20260614.tsv"
DEFAULT_OUT_MD = CATALOG / "youtube_podcast_source_ledger_20260614.md"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def clean_cell(value: Any) -> str:
    if isinstance(value, (list, tuple, set)):
        return ",".join(str(item) for item in value)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return "" if value is None else str(value)


def write_tsv(path: Path, rows: list[dict[str, Any]], fields: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, delimiter="\t", fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: clean_cell(row.get(field)) for field in fields})


def table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def fnum(value: Any) -> float:
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--opportunity", type=Path, default=DEFAULT_OPPORTUNITY)
    parser.add_argument("--pipeline", type=Path, default=DEFAULT_PIPELINE)
    parser.add_argument("--guarded", type=Path, default=DEFAULT_GUARDED)
    parser.add_argument("--legacy", type=Path, default=DEFAULT_LEGACY)
    parser.add_argument("--k2-inventory", type=Path, default=DEFAULT_K2_INVENTORY)
    parser.add_argument("--k2-utilization", type=Path, default=DEFAULT_K2_UTILIZATION)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    opportunity = read_json(args.opportunity)
    pipeline = read_json(args.pipeline)
    guarded = read_json(args.guarded)
    legacy = read_json(args.legacy)
    k2_inventory = read_json(args.k2_inventory)
    k2_utilization = read_json(args.k2_utilization)

    rows: list[dict[str, Any]] = []
    for row in opportunity.get("rows", []):
        rows.append(
            {
                "pool": row["pool"],
                "source_class": row["source_class"],
                "status": row["status"],
                "source_hours": row["source_hours"],
                "potential_clean_hours": row["potential_clean_hours"],
                "counted_tts_silver_hours": row["counted_tts_silver_hours"],
                "counted_final_tts_base_hours": row["counted_final_tts_base_hours"],
                "approval_required": row["pool"]
                in {"guarded_candidate_after_listening_combined", "legacy_podcast_native_caption_inventory"},
                "k2_compute_required": row["pool"]
                in {"guarded_candidate_after_listening_combined", "legacy_podcast_native_caption_inventory"},
                "primary_blocker": row["status"],
                "next_action": row["next_action"],
                "evidence": row["evidence"],
            }
        )

    rows.sort(key=lambda row: (-fnum(row["potential_clean_hours"]), row["pool"]))
    pipeline_by_item = {row["item"]: row for row in pipeline.get("rows", [])}
    handoffs = [row["name"] for row in k2_inventory.get("handoffs", []) if row.get("status") == "present"]

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_youtube_podcast_source_ledger_not_acceptance",
        "row_count": len(rows),
        "verified_youtube_tts_silver_hours": opportunity["verified_youtube_tts_silver_hours"],
        "verified_podcast_extra_silver_hours": opportunity["verified_podcast_extra_silver_hours"],
        "guarded_candidate_source_hours": guarded["selected_source_hours"],
        "guarded_candidate_estimated_clean_hours": guarded["estimated_clean_hours"],
        "guarded_candidate_selected_videos": guarded["selected_videos"],
        "guarded_candidate_status": guarded["status"],
        "guarded_required_estimated_clean_yield_after_audio_unique_silver_pct": guarded[
            "required_estimated_clean_yield_after_audio_unique_silver_pct"
        ],
        "legacy_podcast_gross_hours": legacy["gross_legacy_native_caption_hours"],
        "legacy_podcast_conservative_requeue_hours": legacy["conservative_requeue_hours"],
        "legacy_podcast_status": legacy["status"],
        "hf_podcast_fresh_ceiling_hours": opportunity["hf_podcast_fresh_ceiling_hours"],
        "podcast_top50_residual_hours": opportunity["podcast_top50_residual_hours"],
        "counted_final_tts_base_hours": round(sum(fnum(row["counted_final_tts_base_hours"]) for row in rows), 6),
        "potential_clean_hours_total": round(sum(fnum(row["potential_clean_hours"]) for row in rows), 6),
        "potential_clean_hours_without_guarded": round(
            sum(fnum(row["potential_clean_hours"]) for row in rows if not row["approval_required"]),
            6,
        ),
        "k2_pipeline_root": pipeline["pipeline_root"],
        "k2_pipeline_root_status": pipeline["pipeline_root_status"],
        "k2_required_runtime_files_present": pipeline["required_runtime_files_present"],
        "k2_required_runtime_files_expected": pipeline["required_runtime_files_expected"],
        "k2_handoffs_present": pipeline["handoffs_present"],
        "k2_handoffs_expected": pipeline["handoffs_expected"],
        "k2_handoff_names": handoffs,
        "k2_ready": pipeline["k2_ready"],
        "k2_idle_pct": pipeline["k2_idle_pct"],
        "active_clean_audio_job_lines": pipeline["active_clean_audio_job_lines"],
        "immediately_runnable_k2_rows": pipeline["immediately_runnable_k2_rows"],
        "guarded_k2_rows": pipeline["guarded_k2_rows"],
        "machine_background_noise_triage_hours": pipeline_by_item["machine_background_noise_triage"][
            "candidate_hours"
        ],
        "fastconformer_text_match_triage_hours": pipeline_by_item["fastconformer_text_match_triage"][
            "candidate_hours"
        ],
        "fastconformer_public_model": pipeline["fastconformer_public_model"],
        "ampixa_public_fastconformer_models_checked": pipeline["ampixa_public_fastconformer_models_checked"],
        "out_tsv": str(args.out_tsv),
        "out_md": str(args.out_md),
        "rows": rows,
        "counting_rule": "This ledger indexes mined YouTube/podcast pools and k2 readiness only. It counts 0 final TTS-base hours until listening labels, source-caption proof, audio-clean gates, diarization, dedupe, packaging, and final acceptance pass.",
        "known_holes": [
            "Guarded YouTube and legacy podcast requeue remain disabled until explicit approval/ACK gates.",
            "Generated captions are stable once captured but do not prove waveform cleanliness or speaker suitability.",
            "Non-guarded podcast top-50 residual is exhausted; more podcast growth needs guarded requeue, HF podcast policy closure, or new channel mining.",
            "k2 is ready and underused, but current blockers are labels, policy, packaging, or explicit guarded-run approval rather than compute.",
        ],
        "source_artifacts": {
            "opportunity": str(args.opportunity),
            "pipeline": str(args.pipeline),
            "guarded": str(args.guarded),
            "legacy": str(args.legacy),
            "k2_inventory": str(args.k2_inventory),
            "k2_utilization": str(args.k2_utilization),
        },
        "k2_utilization_artifact_status": k2_utilization.get("status", ""),
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    fields = [
        "pool",
        "source_class",
        "status",
        "source_hours",
        "potential_clean_hours",
        "counted_tts_silver_hours",
        "counted_final_tts_base_hours",
        "approval_required",
        "k2_compute_required",
        "primary_blocker",
        "next_action",
        "evidence",
    ]
    write_tsv(args.out_tsv, rows, fields)

    md = [
        "# YouTube/podcast source ledger",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        f"Status: **{summary['status']}**.",
        f"Verified YouTube TTS silver: **{summary['verified_youtube_tts_silver_hours']}h**. Verified podcast-extra silver: **{summary['verified_podcast_extra_silver_hours']}h**. Final TTS-base counted here: **{summary['counted_final_tts_base_hours']}h**.",
        f"Guarded YouTube: **{summary['guarded_candidate_selected_videos']}** videos / **{summary['guarded_candidate_source_hours']}h** source / **{summary['guarded_candidate_estimated_clean_hours']}h** estimated clean; required estimated-clean yield after audio-unique silver **{summary['guarded_required_estimated_clean_yield_after_audio_unique_silver_pct']}%**.",
        f"Legacy podcast conservative requeue: **{summary['legacy_podcast_conservative_requeue_hours']}h** from **{summary['legacy_podcast_gross_hours']}h** gross legacy native-caption metadata.",
        f"k2 readiness: root **{summary['k2_pipeline_root_status']}**, runtime files **{summary['k2_required_runtime_files_present']} / {summary['k2_required_runtime_files_expected']}**, handoffs **{summary['k2_handoffs_present']} / {summary['k2_handoffs_expected']}**, idle **{summary['k2_idle_pct']}%**, active clean jobs **{summary['active_clean_audio_job_lines']}**, guarded rows **{summary['guarded_k2_rows']}**.",
        "",
        "## Pools",
        "",
        *table(
            [
                "Pool",
                "Class",
                "Status",
                "Source h",
                "Potential clean h",
                "TTS silver h",
                "Final TTS-base h",
                "Approval",
            ],
            [
                [
                    row["pool"],
                    row["source_class"],
                    row["status"],
                    row["source_hours"],
                    row["potential_clean_hours"],
                    row["counted_tts_silver_hours"],
                    row["counted_final_tts_base_hours"],
                    row["approval_required"],
                ]
                for row in rows
            ],
        ),
        "",
        "## k2 Handoffs Present",
        "",
        *[f"- {name}" for name in handoffs],
        "",
        "## Holes",
        "",
        *[f"- {hole}" for hole in summary["known_holes"]],
        "",
        f"TSV: `{args.out_tsv}`",
        "",
        f"Counting rule: {summary['counting_rule']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_tsv)
    print(args.out_md)


if __name__ == "__main__":
    main()
