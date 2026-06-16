#!/usr/bin/env python3
"""Write an operational runbook for using IndicVoices-R Nepali as gap closure."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_DURATION = CATALOG / "ai4bharat_indicvoices_r_nepali_duration_20260613.json"
DEFAULT_AI4BHARAT = CATALOG / "ai4bharat_speech_leads_audit_20260613.json"
DEFAULT_GAP_QUEUE = CATALOG / "clean_audio_gap_closure_queue_20260613.json"
DEFAULT_AUDIO_ACCESS_PROBE = CATALOG / "ai4bharat_indicvoices_r_audio_access_probe_20260613.json"
DEFAULT_K2_PREFLIGHT = CATALOG / "k2_ai4bharat_indicvoices_r_preflight_20260613.json"
DEFAULT_K2_TEST_MATERIALIZATION = CATALOG / "k2_ai4bharat_indicvoices_r_test_materialization_20260613.json"
DEFAULT_K2_TRAIN_SHARD_MATERIALIZATION = CATALOG / "k2_ai4bharat_indicvoices_r_train_shard0000_materialization_20260613.json"
DEFAULT_K2_MATERIALIZATION_PROGRESS = CATALOG / "k2_ai4bharat_indicvoices_r_materialization_progress_20260613.json"
DEFAULT_K2_FULL_MATERIALIZATION = CATALOG / "k2_ai4bharat_indicvoices_r_full_materialization_reconciliation_20260614.json"
DEFAULT_K2_EXACT_PCM_DEDUPE = CATALOG / "k2_ai4bharat_indicvoices_r_exact_pcm_dedupe_20260614.json"
DEFAULT_K2_TEXT_OVERLAP = CATALOG / "k2_ai4bharat_indicvoices_r_text_overlap_20260614.json"
DEFAULT_K2_TEXT_OVERLAP_DROP_PLAN = CATALOG / "k2_ai4bharat_indicvoices_r_text_overlap_drop_plan_20260614.json"
DEFAULT_K2_FILTERED_MANIFEST_BUILD = CATALOG / "k2_ai4bharat_indicvoices_r_filtered_manifest_build_20260614.json"
DEFAULT_K2_FILTERED_MANIFEST_AUDIT = CATALOG / "k2_ai4bharat_indicvoices_r_filtered_manifest_audit_20260614.json"
DEFAULT_K2_LISTENING_PACK = CATALOG / "k2_ai4bharat_indicvoices_r_listening_review_pack_20260614" / "review_pack_summary.json"
DEFAULT_K2_LISTENING_LABELS = CATALOG / "k2_ai4bharat_indicvoices_r_listening_review_pack_20260614" / "listening_label_summary.json"
DEFAULT_LOCAL_REVIEW_AUDIO = CATALOG / "k2_ai4bharat_indicvoices_r_listening_review_pack_20260614" / "local_audio_mirror_summary.json"
DEFAULT_LOCAL_REVIEW_UI = CATALOG / "k2_ai4bharat_indicvoices_r_listening_review_pack_20260614" / "review_ui_summary.json"
DEFAULT_OUT_JSON = CATALOG / "ai4bharat_indicvoices_r_gap_closure_runbook_20260613.json"
DEFAULT_OUT_MD = CATALOG / "ai4bharat_indicvoices_r_gap_closure_runbook_20260613.md"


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
    parser.add_argument("--duration-audit", type=Path, default=DEFAULT_DURATION)
    parser.add_argument("--ai4bharat-audit", type=Path, default=DEFAULT_AI4BHARAT)
    parser.add_argument("--gap-closure-queue", type=Path, default=DEFAULT_GAP_QUEUE)
    parser.add_argument("--audio-access-probe", type=Path, default=DEFAULT_AUDIO_ACCESS_PROBE)
    parser.add_argument("--k2-preflight", type=Path, default=DEFAULT_K2_PREFLIGHT)
    parser.add_argument("--k2-test-materialization", type=Path, default=DEFAULT_K2_TEST_MATERIALIZATION)
    parser.add_argument("--k2-train-shard-materialization", type=Path, default=DEFAULT_K2_TRAIN_SHARD_MATERIALIZATION)
    parser.add_argument("--k2-materialization-progress", type=Path, default=DEFAULT_K2_MATERIALIZATION_PROGRESS)
    parser.add_argument("--k2-full-materialization", type=Path, default=DEFAULT_K2_FULL_MATERIALIZATION)
    parser.add_argument("--k2-exact-pcm-dedupe", type=Path, default=DEFAULT_K2_EXACT_PCM_DEDUPE)
    parser.add_argument("--k2-text-overlap", type=Path, default=DEFAULT_K2_TEXT_OVERLAP)
    parser.add_argument("--k2-text-overlap-drop-plan", type=Path, default=DEFAULT_K2_TEXT_OVERLAP_DROP_PLAN)
    parser.add_argument("--k2-filtered-manifest-build", type=Path, default=DEFAULT_K2_FILTERED_MANIFEST_BUILD)
    parser.add_argument("--k2-filtered-manifest-audit", type=Path, default=DEFAULT_K2_FILTERED_MANIFEST_AUDIT)
    parser.add_argument("--k2-listening-pack", type=Path, default=DEFAULT_K2_LISTENING_PACK)
    parser.add_argument("--k2-listening-labels", type=Path, default=DEFAULT_K2_LISTENING_LABELS)
    parser.add_argument("--local-review-audio", type=Path, default=DEFAULT_LOCAL_REVIEW_AUDIO)
    parser.add_argument("--local-review-ui", type=Path, default=DEFAULT_LOCAL_REVIEW_UI)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    duration = read_json(args.duration_audit)
    ai4bharat = read_json(args.ai4bharat_audit)
    gap_queue = read_json(args.gap_closure_queue)
    audio_probe = read_json(args.audio_access_probe) if args.audio_access_probe.exists() else {}
    k2_preflight = read_json(args.k2_preflight) if args.k2_preflight.exists() else {}
    k2_test_materialization = (
        read_json(args.k2_test_materialization) if args.k2_test_materialization.exists() else {}
    )
    k2_train_shard_materialization = (
        read_json(args.k2_train_shard_materialization) if args.k2_train_shard_materialization.exists() else {}
    )
    k2_materialization_progress = (
        read_json(args.k2_materialization_progress) if args.k2_materialization_progress.exists() else {}
    )
    k2_full_materialization = (
        read_json(args.k2_full_materialization) if args.k2_full_materialization.exists() else {}
    )
    k2_exact_pcm_dedupe = read_json(args.k2_exact_pcm_dedupe) if args.k2_exact_pcm_dedupe.exists() else {}
    k2_text_overlap = read_json(args.k2_text_overlap) if args.k2_text_overlap.exists() else {}
    k2_text_overlap_drop_plan = (
        read_json(args.k2_text_overlap_drop_plan) if args.k2_text_overlap_drop_plan.exists() else {}
    )
    k2_filtered_manifest_build = (
        read_json(args.k2_filtered_manifest_build) if args.k2_filtered_manifest_build.exists() else {}
    )
    k2_filtered_manifest_audit = (
        read_json(args.k2_filtered_manifest_audit) if args.k2_filtered_manifest_audit.exists() else {}
    )
    k2_listening_pack = read_json(args.k2_listening_pack) if args.k2_listening_pack.exists() else {}
    k2_listening_labels = read_json(args.k2_listening_labels) if args.k2_listening_labels.exists() else {}
    local_review_audio = read_json(args.local_review_audio) if args.local_review_audio.exists() else {}
    local_review_ui = read_json(args.local_review_ui) if args.local_review_ui.exists() else {}
    train_materialization_complete = (
        k2_materialization_progress.get("status") == "train_materialized"
        and k2_materialization_progress.get("remaining_train_shards") == 0
        and k2_materialization_progress.get("remaining_train_rows") == 0
    )
    row = next(item for item in ai4bharat["rows"] if item["source"] == "AI4Bharat_IndicVoices_R_Nepali")
    queue_row = next(item for item in gap_queue["rows"] if item["item"] == "AI4Bharat_IndicVoices_R_Nepali")

    generated_at = datetime.now().astimezone().isoformat(timespec="seconds")
    gates = [
        {
            "gate": "access_and_license",
            "status": "partial_access_probe_ok" if audio_probe.get("status") == "ok" else "open",
            "evidence": f"HF gated={row['gated']}; license_tags={row['license_tags']}; one-row audio probe status={audio_probe.get('status', 'missing')}",
            "required_action": "Decide whether CC-BY-4.0 is compatible with the target training/release policy; access is only a one-row proof until full k2 materialization succeeds.",
        },
        {
            "gate": "audio_materialization",
            "status": "full_train_materialized" if train_materialization_complete else "partial_train_materialized" if k2_materialization_progress.get("status") == "partial_materialized" else "partial_train_shard_materialized" if k2_train_shard_materialization.get("status") == "ok" else "partial_test_split_materialized" if k2_test_materialization.get("status") == "ok" else "partial_k2_preflight_ok" if k2_preflight.get("status") == "ok" else "open",
            "evidence": f"test materialization status={k2_test_materialization.get('status', 'missing')}; rows={k2_test_materialization.get('rows_written', 0)}; hours={k2_test_materialization.get('duration_hours_header', 0)}; train progress status={k2_materialization_progress.get('status', 'missing')}; shards={k2_materialization_progress.get('materialized_train_shards', 0)}/{k2_materialization_progress.get('train_total_shards', 0)}; rows={k2_materialization_progress.get('materialized_train_rows', 0)}; hours={k2_materialization_progress.get('materialized_train_hours_header', 0)}; remaining_train_shards={k2_materialization_progress.get('remaining_train_shards', '')}",
            "required_action": "Preserve the deterministic k2 staging root and manifests; next gates are duration rollup reconciliation, dedupe, random listening, and final packaging before any hours count.",
        },
        {
            "gate": "duration_manifest",
            "status": "closed_header_reconciled" if k2_full_materialization.get("status") == "full_audio_materialized" else "closed_metadata_only",
            "evidence": f"{duration['rows']} rows / {duration['duration_hours']}h from duration column; materialized status={k2_full_materialization.get('status', 'missing')}; rows={k2_full_materialization.get('materialized_rows', 0)}; hours={k2_full_materialization.get('materialized_header_hours', 0)}; delta_seconds={k2_full_materialization.get('duration_delta_seconds', '')}",
            "required_action": "Keep this as decoded audio-header proof; dedupe, random listening, and final packaging remain required before counting hours.",
        },
        {
            "gate": "dedupe",
            "status": "partial_exact_pcm_closed_text_overlap_drop_plan_ready"
            if k2_exact_pcm_dedupe.get("status") == "ok_no_exact_pcm_overlap"
            and k2_text_overlap_drop_plan.get("status") == "ready"
            else "closed_exact_pcm_and_exact_text_scanned"
            if k2_exact_pcm_dedupe.get("status") == "ok_no_exact_pcm_overlap"
            and k2_text_overlap.get("status") == "ok_no_exact_text_overlap"
            else "open",
            "evidence": f"exact PCM status={k2_exact_pcm_dedupe.get('status', 'missing')}; Indic rows={k2_exact_pcm_dedupe.get('indic_rows', 0)}; unique PCM={k2_exact_pcm_dedupe.get('indic_unique_pcm_sha256', 0)}; internal PCM duplicate groups={k2_exact_pcm_dedupe.get('internal_exact_duplicate_groups', 0)}; scanned reference PCM rows={k2_exact_pcm_dedupe.get('reference_fingerprinted_rows', 0)}; PCM overlap rows={k2_exact_pcm_dedupe.get('reference_overlap_rows', 0)}; exact text status={k2_text_overlap.get('status', 'missing')}; text-overlap Indic rows={k2_text_overlap.get('exact_text_overlap_indic_rows', 0)}; text-overlap hours={k2_text_overlap.get('exact_text_overlap_duration_hours', 0)}; text-overlap drop rows={k2_text_overlap_drop_plan.get('drop_rows', 0)}; hours after text drop={k2_text_overlap_drop_plan.get('hours_after_drop', 0)}; internal duplicate text groups={k2_text_overlap.get('internal_duplicate_text_groups', 0)}; internal duplicate text surplus rows={k2_text_overlap.get('internal_duplicate_text_surplus_rows', 0)}",
            "required_action": "Apply the 9-row exact transcript-overlap drop plan before final packaging; repeated short prompt texts remain document-only unless release policy chooses to cap repeated prompts.",
        },
        {
            "gate": "random_listening",
            "status": "review_pack_ready_labels_open"
            if k2_listening_pack.get("status") == "ready_for_human_review"
            and local_review_audio.get("status") == "ok"
            and local_review_ui.get("status") == "ready"
            else "open",
            "evidence": f"pack status={k2_listening_pack.get('status', 'missing')}; sample_rows={k2_listening_pack.get('sample_rows', 0)}; sample_hours={k2_listening_pack.get('sample_hours', 0)}; copied_audio_files={k2_listening_pack.get('copied_audio_files', 0)}; missing_audio_files={k2_listening_pack.get('missing_audio_files', 0)}; local_audio_status={local_review_audio.get('status', 'missing')}; local_audio_files={local_review_audio.get('audio_file_count', 0)}; local_ui_status={local_review_ui.get('status', 'missing')}; labeled_rows={k2_listening_labels.get('labeled_rows', 0)}; unlabeled_rows={k2_listening_labels.get('unlabeled_rows', 0)}; review_html={local_review_ui.get('html', '')}",
            "required_action": "Fill review labels for audio cleanliness, text match, single-speaker status, and TTS speaker suitability; summarize failures before any acceptance decision.",
        },
        {
            "gate": "final_packaging",
            "status": "filtered_candidate_manifests_verified_final_acceptance_open"
            if k2_filtered_manifest_audit.get("status") == "ok_filtered_manifest_verified"
            else "open",
            "evidence": f"filtered manifest status={k2_filtered_manifest_build.get('status', 'missing')}; audit status={k2_filtered_manifest_audit.get('status', 'missing')}; rows={k2_filtered_manifest_audit.get('rows', k2_filtered_manifest_build.get('output_rows', 0))}; hours={k2_filtered_manifest_audit.get('duration_hours', k2_filtered_manifest_build.get('output_hours', 0))}; dropped_ids_present={k2_filtered_manifest_audit.get('dropped_ids_present', '')}; exact_text_overlap_rows={k2_filtered_manifest_audit.get('exact_text_overlap_rows', '')}; missing_audio_files={k2_filtered_manifest_audit.get('missing_audio_files', k2_filtered_manifest_build.get('missing_audio_files', 0))}; combined_manifest={k2_filtered_manifest_build.get('combined_manifest', '')}; counted_clean_hours=0",
            "required_action": "Use the filtered candidate manifests after listening labels pass; only then close final packaging and decide whether to promote rows into clean-base accounting.",
        },
    ]
    summary = {
        "generated_at": generated_at,
        "source": "AI4Bharat_IndicVoices_R_Nepali",
        "repo_id": row["repo_id"],
        "source_url": row["source_url"],
        "status": "fresh_gap_candidate_pending_access_audio_dedupe_listening_packaging",
        "counted_clean_hours": 0.0,
        "audited_source_hours": queue_row["audited_source_hours"],
        "fresh_potential_hours": queue_row["potential_hours"],
        "gap_after_audio_unique_tts_silver_if_accepted_hours": gap_queue["gap_after_audio_unique_tts_silver_if_accepted_hours"],
        "yield_needed_after_audio_unique_silver_pct": queue_row["required_yield_after_audio_unique_silver_pct"],
        "rows": duration["rows"],
        "duration_hours": duration["duration_hours"],
        "train_hours": (duration.get("split_totals", {}).get("train") or {}).get("duration_hours", ""),
        "test_hours": (duration.get("split_totals", {}).get("test") or {}).get("duration_hours", ""),
        "nepali_shards": row["nepali_total_parquet_shards"],
        "nepali_parquet_bytes": row["nepali_parquet_bytes"],
        "license_tags": row["license_tags"],
        "gated": row["gated"],
        "audio_sampling_rate": row["dataset_server_audio_sampling_rate"],
        "audio_access_probe_status": audio_probe.get("status", "missing"),
        "audio_access_probe_duration_delta_seconds": audio_probe.get("duration_delta_seconds", ""),
        "audio_access_probe_info": audio_probe.get("audio_info", {}),
        "k2_preflight_status": k2_preflight.get("status", "missing"),
        "k2_preflight_duration_delta_seconds": k2_preflight.get("duration_delta_seconds", ""),
        "k2_preflight_stored_wav": k2_preflight.get("stored_wav", ""),
        "k2_preflight_t9_available_bytes": k2_preflight.get("t9_available_bytes", ""),
        "k2_test_materialization_status": k2_test_materialization.get("status", "missing"),
        "k2_test_materialization_rows": k2_test_materialization.get("rows_written", 0),
        "k2_test_materialization_hours": k2_test_materialization.get("duration_hours_header", 0),
        "k2_test_materialization_manifest": k2_test_materialization.get("manifest_path", ""),
        "k2_test_materialization_max_duration_delta_seconds": k2_test_materialization.get("max_duration_delta_seconds", ""),
        "k2_train_shard_materialization_status": k2_train_shard_materialization.get("status", "missing"),
        "k2_train_shard_materialization_rows": k2_train_shard_materialization.get("rows_written", 0),
        "k2_train_shard_materialization_hours": k2_train_shard_materialization.get("duration_hours_header", 0),
        "k2_train_shard_materialization_manifest": k2_train_shard_materialization.get("manifest_path", ""),
        "k2_train_shard_materialization_max_duration_delta_seconds": k2_train_shard_materialization.get("max_duration_delta_seconds", ""),
        "k2_materialization_progress_status": k2_materialization_progress.get("status", "missing"),
        "k2_materialized_train_shards": k2_materialization_progress.get("materialized_train_shards", 0),
        "k2_materialized_train_rows": k2_materialization_progress.get("materialized_train_rows", 0),
        "k2_materialized_train_hours": k2_materialization_progress.get("materialized_train_hours_header", 0),
        "k2_remaining_train_shards": k2_materialization_progress.get("remaining_train_shards", ""),
        "k2_remaining_train_hours": k2_materialization_progress.get("remaining_train_hours", ""),
        "k2_full_materialization_status": k2_full_materialization.get("status", "missing"),
        "k2_full_materialization_rows": k2_full_materialization.get("materialized_rows", 0),
        "k2_full_materialization_hours": k2_full_materialization.get("materialized_header_hours", 0),
        "k2_full_materialization_duration_delta_seconds": k2_full_materialization.get("duration_delta_seconds", ""),
        "k2_exact_pcm_dedupe_status": k2_exact_pcm_dedupe.get("status", "missing"),
        "k2_exact_pcm_dedupe_indic_rows": k2_exact_pcm_dedupe.get("indic_rows", 0),
        "k2_exact_pcm_dedupe_indic_hours": k2_exact_pcm_dedupe.get("indic_duration_hours", 0),
        "k2_exact_pcm_dedupe_unique_pcm_sha256": k2_exact_pcm_dedupe.get("indic_unique_pcm_sha256", 0),
        "k2_exact_pcm_dedupe_internal_duplicate_groups": k2_exact_pcm_dedupe.get("internal_exact_duplicate_groups", 0),
        "k2_exact_pcm_dedupe_reference_rows": k2_exact_pcm_dedupe.get("reference_rows", 0),
        "k2_exact_pcm_dedupe_reference_fingerprinted_rows": k2_exact_pcm_dedupe.get("reference_fingerprinted_rows", 0),
        "k2_exact_pcm_dedupe_reference_overlap_rows": k2_exact_pcm_dedupe.get("reference_overlap_rows", 0),
        "k2_exact_pcm_dedupe_reference_overlap_hours": k2_exact_pcm_dedupe.get("reference_overlap_duration_hours", 0),
        "k2_text_overlap_status": k2_text_overlap.get("status", "missing"),
        "k2_text_overlap_rows": k2_text_overlap.get("rows", 0),
        "k2_text_overlap_hours": k2_text_overlap.get("duration_hours", 0),
        "k2_text_overlap_exact_hits": k2_text_overlap.get("exact_text_overlap_hits", 0),
        "k2_text_overlap_exact_indic_rows": k2_text_overlap.get("exact_text_overlap_indic_rows", 0),
        "k2_text_overlap_exact_hours": k2_text_overlap.get("exact_text_overlap_duration_hours", 0),
        "k2_text_overlap_internal_duplicate_groups": k2_text_overlap.get("internal_duplicate_text_groups", 0),
        "k2_text_overlap_internal_duplicate_surplus_rows": k2_text_overlap.get("internal_duplicate_text_surplus_rows", 0),
        "k2_text_overlap_artifact": str(args.k2_text_overlap),
        "k2_text_overlap_drop_plan_status": k2_text_overlap_drop_plan.get("status", "missing"),
        "k2_text_overlap_drop_rows": k2_text_overlap_drop_plan.get("drop_rows", 0),
        "k2_text_overlap_drop_hours": k2_text_overlap_drop_plan.get("drop_hours", 0),
        "k2_text_overlap_rows_after_drop": k2_text_overlap_drop_plan.get("rows_after_drop", 0),
        "k2_text_overlap_hours_after_drop": k2_text_overlap_drop_plan.get("hours_after_drop", 0),
        "k2_text_overlap_drop_plan_artifact": str(args.k2_text_overlap_drop_plan),
        "k2_filtered_manifest_status": k2_filtered_manifest_build.get("status", "missing"),
        "k2_filtered_manifest_remote_root": k2_filtered_manifest_build.get("remote_root", ""),
        "k2_filtered_manifest_combined_manifest": k2_filtered_manifest_build.get("combined_manifest", ""),
        "k2_filtered_manifest_rows": k2_filtered_manifest_build.get("output_rows", 0),
        "k2_filtered_manifest_hours": k2_filtered_manifest_build.get("output_hours", 0),
        "k2_filtered_manifest_dropped_rows": k2_filtered_manifest_build.get("dropped_rows", 0),
        "k2_filtered_manifest_missing_audio_files": k2_filtered_manifest_build.get("missing_audio_files", 0),
        "k2_filtered_manifest_artifact": str(args.k2_filtered_manifest_build),
        "k2_filtered_manifest_audit_status": k2_filtered_manifest_audit.get("status", "missing"),
        "k2_filtered_manifest_audit_rows": k2_filtered_manifest_audit.get("rows", 0),
        "k2_filtered_manifest_audit_hours": k2_filtered_manifest_audit.get("duration_hours", 0),
        "k2_filtered_manifest_audit_dropped_ids_present": k2_filtered_manifest_audit.get("dropped_ids_present", 0),
        "k2_filtered_manifest_audit_exact_text_overlap_rows": k2_filtered_manifest_audit.get("exact_text_overlap_rows", 0),
        "k2_filtered_manifest_audit_missing_audio_files": k2_filtered_manifest_audit.get("missing_audio_files", 0),
        "k2_filtered_manifest_audit_artifact": str(args.k2_filtered_manifest_audit),
        "k2_listening_pack_status": k2_listening_pack.get("status", "missing"),
        "k2_listening_pack_sample_rows": k2_listening_pack.get("sample_rows", 0),
        "k2_listening_pack_sample_hours": k2_listening_pack.get("sample_hours", 0),
        "k2_listening_pack_copied_audio_files": k2_listening_pack.get("copied_audio_files", 0),
        "k2_listening_pack_missing_audio_files": k2_listening_pack.get("missing_audio_files", 0),
        "k2_listening_pack_review_sheet": k2_listening_pack.get("review_sheet", ""),
        "k2_listening_pack_local_summary": str(args.k2_listening_pack),
        "k2_listening_label_summary": str(args.k2_listening_labels),
        "k2_listening_labeled_rows": k2_listening_labels.get("labeled_rows", 0),
        "k2_listening_unlabeled_rows": k2_listening_labels.get("unlabeled_rows", 0),
        "k2_listening_decision_counts": k2_listening_labels.get("decision_counts", {}),
        "local_review_audio_status": local_review_audio.get("status", "missing"),
        "local_review_audio_files": local_review_audio.get("audio_file_count", 0),
        "local_review_audio_bytes": local_review_audio.get("audio_bytes", 0),
        "local_review_sheet": local_review_audio.get("local_review_sheet", ""),
        "local_review_ui_status": local_review_ui.get("status", "missing"),
        "local_review_html": local_review_ui.get("html", ""),
        "local_review_ui_missing_audio_files": local_review_ui.get("missing_audio_files", 0),
        "feature_names": row["dataset_server_feature_names"],
        "scenario_sample_counts": row.get("scenario_sample_counts", {}),
        "gender_sample_counts": row.get("gender_sample_counts", {}),
        "snr_sample_mean_db": row.get("snr_sample_mean_db", ""),
        "gates": gates,
        "recommended_k2_staging_root": "/Volumes/T9/asr_work/ai4bharat_indicvoices_r_nepali_20260613",
        "counting_rule": "IndicVoices-R counts 0 clean hours until every open gate is closed and validation artifacts are regenerated.",
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# AI4Bharat IndicVoices-R Nepali gap closure runbook",
        "",
        f"Generated: {generated_at}",
        "",
        f"IndicVoices-R Nepali is the strongest fresh public fallback after the guarded YouTube candidate: `{summary['duration_hours']}h` over `{summary['rows']}` rows, with `{summary['yield_needed_after_audio_unique_silver_pct']}%` yield needed after audio-unique TTS silver to close the `51.67885h` gap.",
        "",
        *table(
            ["Item", "Value"],
            [
                ["counted clean hours", summary["counted_clean_hours"]],
                ["fresh potential hours", summary["fresh_potential_hours"]],
                ["train/test hours", f"{summary['train_hours']} / {summary['test_hours']}"],
                ["Nepali shards", summary["nepali_shards"]],
                ["Nepali Parquet bytes", summary["nepali_parquet_bytes"]],
                ["gated", summary["gated"]],
                ["license", summary["license_tags"]],
                ["audio sampling rate", summary["audio_sampling_rate"]],
                ["one-row audio probe", f"{summary['audio_access_probe_status']} delta={summary['audio_access_probe_duration_delta_seconds']}s"],
                ["k2 preflight", f"{summary['k2_preflight_status']} delta={summary['k2_preflight_duration_delta_seconds']}s"],
                ["k2 test materialization", f"{summary['k2_test_materialization_status']} rows={summary['k2_test_materialization_rows']} hours={summary['k2_test_materialization_hours']}"],
                ["k2 train shard0 materialization", f"{summary['k2_train_shard_materialization_status']} rows={summary['k2_train_shard_materialization_rows']} hours={summary['k2_train_shard_materialization_hours']}"],
                ["k2 train materialization progress", f"{summary['k2_materialization_progress_status']} shards={summary['k2_materialized_train_shards']} rows={summary['k2_materialized_train_rows']} hours={summary['k2_materialized_train_hours']} remaining_hours={summary['k2_remaining_train_hours']}"],
                ["k2 full materialization", f"{summary['k2_full_materialization_status']} rows={summary['k2_full_materialization_rows']} hours={summary['k2_full_materialization_hours']} delta_seconds={summary['k2_full_materialization_duration_delta_seconds']}"],
                ["k2 exact PCM dedupe", f"{summary['k2_exact_pcm_dedupe_status']} indic_rows={summary['k2_exact_pcm_dedupe_indic_rows']} unique_pcm={summary['k2_exact_pcm_dedupe_unique_pcm_sha256']} reference_rows={summary['k2_exact_pcm_dedupe_reference_fingerprinted_rows']} overlap_rows={summary['k2_exact_pcm_dedupe_reference_overlap_rows']}"],
                ["k2 exact text overlap", f"{summary['k2_text_overlap_status']} rows={summary['k2_text_overlap_rows']} exact_overlap_indic_rows={summary['k2_text_overlap_exact_indic_rows']} exact_overlap_hours={summary['k2_text_overlap_exact_hours']} internal_duplicate_text_groups={summary['k2_text_overlap_internal_duplicate_groups']}"],
                ["k2 text-overlap drop plan", f"{summary['k2_text_overlap_drop_plan_status']} drop_rows={summary['k2_text_overlap_drop_rows']} drop_hours={summary['k2_text_overlap_drop_hours']} rows_after_drop={summary['k2_text_overlap_rows_after_drop']} hours_after_drop={summary['k2_text_overlap_hours_after_drop']}"],
                ["k2 filtered candidate manifests", f"{summary['k2_filtered_manifest_status']} rows={summary['k2_filtered_manifest_rows']} hours={summary['k2_filtered_manifest_hours']} dropped_rows={summary['k2_filtered_manifest_dropped_rows']} missing_audio={summary['k2_filtered_manifest_missing_audio_files']}"],
                ["k2 filtered manifest audit", f"{summary['k2_filtered_manifest_audit_status']} rows={summary['k2_filtered_manifest_audit_rows']} hours={summary['k2_filtered_manifest_audit_hours']} dropped_ids_present={summary['k2_filtered_manifest_audit_dropped_ids_present']} exact_text_overlap_rows={summary['k2_filtered_manifest_audit_exact_text_overlap_rows']} missing_audio={summary['k2_filtered_manifest_audit_missing_audio_files']}"],
                ["k2 filtered combined manifest", summary["k2_filtered_manifest_combined_manifest"]],
                ["k2 listening pack", f"{summary['k2_listening_pack_status']} rows={summary['k2_listening_pack_sample_rows']} hours={summary['k2_listening_pack_sample_hours']} copied={summary['k2_listening_pack_copied_audio_files']} missing={summary['k2_listening_pack_missing_audio_files']}"],
                ["k2 listening labels", f"labeled={summary['k2_listening_labeled_rows']} unlabeled={summary['k2_listening_unlabeled_rows']}"],
                ["k2 listening review sheet", summary["k2_listening_pack_review_sheet"]],
                ["local listening audio mirror", f"{summary['local_review_audio_status']} files={summary['local_review_audio_files']} bytes={summary['local_review_audio_bytes']}"],
                ["local review sheet", summary["local_review_sheet"]],
                ["local review HTML", summary["local_review_html"]],
                ["recommended k2 staging root", summary["recommended_k2_staging_root"]],
            ],
        ),
        "",
        "## Gates",
        "",
        *table(
            ["Gate", "Status", "Evidence", "Required action"],
            [[gate["gate"], gate["status"], gate["evidence"], gate["required_action"]] for gate in gates],
        ),
        "",
        f"Counting rule: {summary['counting_rule']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_md)


if __name__ == "__main__":
    main()
