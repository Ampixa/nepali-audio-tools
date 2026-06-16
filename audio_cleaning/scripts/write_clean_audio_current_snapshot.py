#!/usr/bin/env python3
"""Write a compact current-state snapshot for clean-audio accounting."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_PATH_SUMMARY = CATALOG / "clean_audio_1000h_path_20260613.json"
DEFAULT_GAP_CLOSURE_QUEUE = CATALOG / "clean_audio_gap_closure_queue_20260613.json"
DEFAULT_CANDIDATE_POOL = CATALOG / "tts_candidate_pool_rollup_20260613.json"
DEFAULT_LISTENING_RISK = CATALOG / "tts_listening_review_risk_summary_20260613.json"
DEFAULT_LISTENING_SAMPLING_COVERAGE = CATALOG / "tts_listening_sampling_coverage_audit_20260614.json"
DEFAULT_TTS_HANDOFF_PACKAGING = CATALOG / "tts_silver_handoff_packaging_audit_20260613.json"
DEFAULT_TTS_PREFINAL_PACKAGE = CATALOG / "k2_tts_audio_unique_prefinal_package_20260614.json"
DEFAULT_TTS_PREFINAL_PACKAGE_AUDIT = CATALOG / "k2_tts_audio_unique_prefinal_package_audit_20260614.json"
DEFAULT_TTS_PREFINAL_AUDIO_QUALITY = CATALOG / "k2_tts_audio_unique_prefinal_audio_quality_20260614.json"
DEFAULT_TTS_QC_RISK_LISTENING_PACK = CATALOG / "tts_qc_risk_listening_pack_20260614" / "review_pack_summary.json"
DEFAULT_TTS_QC_RISK_REVIEW_UI = CATALOG / "tts_qc_risk_listening_pack_20260614" / "review_ui_summary.json"
DEFAULT_TTS_FINAL_ACCEPTANCE_GATE = CATALOG / "tts_final_acceptance_gate_audit_20260614.json"
DEFAULT_K2_CLEANER_INVENTORY = CATALOG / "k2_cleaner_deployment_inventory_20260613.json"
DEFAULT_K2_UTILIZATION = CATALOG / "k2_utilization_audit_20260614.json"
DEFAULT_K2_INDICVOICES_FILTERED = CATALOG / "k2_ai4bharat_indicvoices_r_filtered_manifest_audit_20260614.json"
DEFAULT_K2_INDICVOICES_INTERNAL_TEXT_UNIQUE = CATALOG / "k2_ai4bharat_indicvoices_r_internal_text_unique_manifest_20260614.json"
DEFAULT_K2_INDICVOICES_PREFINAL_PACKAGE_AUDIT = CATALOG / "k2_ai4bharat_indicvoices_r_prefinal_package_audit_20260614.json"
DEFAULT_K2_INDICVOICES_PREFINAL_AUDIO_QUALITY = CATALOG / "k2_ai4bharat_indicvoices_r_prefinal_audio_quality_20260614.json"
DEFAULT_K2_INDICVOICES_QC_RISK_PACK = CATALOG / "k2_ai4bharat_indicvoices_r_qc_risk_listening_pack_20260614" / "review_pack_summary.json"
DEFAULT_K2_INDICVOICES_QC_RISK_LABELS = CATALOG / "k2_ai4bharat_indicvoices_r_qc_risk_listening_pack_20260614" / "listening_label_summary.json"
DEFAULT_INDICVOICES_LICENSE_ATTRIBUTION = CATALOG / "ai4bharat_indicvoices_r_license_attribution_20260614.json"
DEFAULT_INDICVOICES_ACCEPTANCE_READINESS = CATALOG / "ai4bharat_indicvoices_r_acceptance_readiness_20260614.json"
DEFAULT_YOUTUBE_PODCAST_OPPORTUNITY = CATALOG / "youtube_podcast_opportunity_rollup_20260614.json"
DEFAULT_GITHUB_AUDIO_OPPORTUNITY = CATALOG / "github_audio_opportunity_rollup_20260614.json"
DEFAULT_HF_NEPALI_AUDIO_LEADS = CATALOG / "hf_nepali_audio_leads_20260614.json"
DEFAULT_HF_PODCAST_CODE_SWITCH_AUDIT = CATALOG / "hf_bijay13_nepali_podcast_code_switch_audit_20260614.json"
DEFAULT_SUSHANT_ACCOUNTING_AUDIT = CATALOG / "sushant_accounting_audit_20260614.json"
DEFAULT_PRIVATE_HF_CLEAN_MANIFEST_ACCOUNTING = CATALOG / "private_hf_clean_manifest_accounting_20260614.json"
DEFAULT_PRIVATE_HF_CLEAN_MANIFEST_METADATA_MIRROR = CATALOG / "private_hf_clean_manifest_metadata_mirror_20260614.json"
DEFAULT_HF_SMALL_PARQUET_AUDIO_AUDIT = CATALOG / "hf_small_parquet_audio_candidates_audit_20260614.json"
DEFAULT_HF_LARGE_PARQUET_AUDIO_SAMPLE = CATALOG / "hf_large_parquet_audio_sample_audit_20260614.json"
DEFAULT_HF_LILGOOSE777_AUDIO_QUALITY = CATALOG / "hf_lilgoose777_full_audio_quality_20260614.json"
DEFAULT_HF_LILGOOSE777_CROSS_PCM_DEDUPE = CATALOG / "hf_lilgoose777_cross_corpus_pcm_dedupe_20260614.json"
DEFAULT_HF_LILGOOSE777_LISTENING_PACK = CATALOG / "hf_lilgoose777_listening_pack_20260614" / "review_pack_summary.json"
DEFAULT_HF_LILGOOSE777_LISTENING_LABELS = CATALOG / "hf_lilgoose777_listening_pack_20260614" / "listening_label_summary.json"
DEFAULT_HF_LILGOOSE777_SOURCE_PROVENANCE = CATALOG / "hf_lilgoose777_source_provenance_20260614.json"
DEFAULT_HF_PUBLIC_FALLBACK_ADDITIVITY = CATALOG / "hf_public_fallback_additivity_audit_20260614.json"
DEFAULT_HF_PUBLIC_FALLBACK_LICENSE = CATALOG / "hf_public_fallback_license_provenance_20260614.json"
DEFAULT_HF_FIROJ_SCHEMA_PREFLIGHT = CATALOG / "hf_firoj_nepali_asr_whisper_schema_preflight_20260614.json"
DEFAULT_HF_FIROJ_DURATION_SAMPLE = CATALOG / "hf_firoj_nepali_asr_whisper_duration_sample_20260614.json"
DEFAULT_HF_FIROJ_SAMPLE_TEXT_OVERLAP = CATALOG / "hf_firoj_nepali_asr_whisper_sample_text_overlap_20260614.json"
DEFAULT_HF_BIPLOV_TTS_STREAMABLE = CATALOG / "hf_biplov_nepali_tts_streamable_candidate_audit_20260614.json"
DEFAULT_HF_BIBEK_NUMBER_SPEECH = CATALOG / "hf_bibek_nepali_number_speech_candidate_audit_20260614.json"
DEFAULT_HF_SHUNYALABS_NEPALI_SPEECH = CATALOG / "hf_shunyalabs_nepali_speech_dataset_candidate_audit_20260614.json"
DEFAULT_K2_INDICVOICES_LISTENING_LABELS = (
    CATALOG / "k2_ai4bharat_indicvoices_r_strict_listening_review_pack_20260614" / "listening_label_summary.json"
)
DEFAULT_RASA_ACCESS = CATALOG / "ai4bharat_rasa_nepali_duration_20260613.json"
DEFAULT_COMMON_VOICE_ACCESS = CATALOG / "common_voice_nepali_download_access_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "clean_audio_current_snapshot_20260614.json"
DEFAULT_OUT_MD = CATALOG / "clean_audio_current_snapshot_20260614.md"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def r6(value: Any) -> float:
    return round(float(value), 6)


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
    parser.add_argument("--path-summary", type=Path, default=DEFAULT_PATH_SUMMARY)
    parser.add_argument("--gap-closure-queue", type=Path, default=DEFAULT_GAP_CLOSURE_QUEUE)
    parser.add_argument("--candidate-pool", type=Path, default=DEFAULT_CANDIDATE_POOL)
    parser.add_argument("--listening-risk", type=Path, default=DEFAULT_LISTENING_RISK)
    parser.add_argument("--listening-sampling-coverage", type=Path, default=DEFAULT_LISTENING_SAMPLING_COVERAGE)
    parser.add_argument("--tts-handoff-packaging", type=Path, default=DEFAULT_TTS_HANDOFF_PACKAGING)
    parser.add_argument("--tts-prefinal-package", type=Path, default=DEFAULT_TTS_PREFINAL_PACKAGE)
    parser.add_argument("--tts-prefinal-package-audit", type=Path, default=DEFAULT_TTS_PREFINAL_PACKAGE_AUDIT)
    parser.add_argument("--tts-prefinal-audio-quality", type=Path, default=DEFAULT_TTS_PREFINAL_AUDIO_QUALITY)
    parser.add_argument("--tts-qc-risk-listening-pack", type=Path, default=DEFAULT_TTS_QC_RISK_LISTENING_PACK)
    parser.add_argument("--tts-qc-risk-review-ui", type=Path, default=DEFAULT_TTS_QC_RISK_REVIEW_UI)
    parser.add_argument("--tts-final-acceptance-gate", type=Path, default=DEFAULT_TTS_FINAL_ACCEPTANCE_GATE)
    parser.add_argument("--k2-cleaner-inventory", type=Path, default=DEFAULT_K2_CLEANER_INVENTORY)
    parser.add_argument("--k2-utilization", type=Path, default=DEFAULT_K2_UTILIZATION)
    parser.add_argument("--k2-indicvoices-filtered", type=Path, default=DEFAULT_K2_INDICVOICES_FILTERED)
    parser.add_argument("--k2-indicvoices-internal-text-unique", type=Path, default=DEFAULT_K2_INDICVOICES_INTERNAL_TEXT_UNIQUE)
    parser.add_argument("--k2-indicvoices-prefinal-package-audit", type=Path, default=DEFAULT_K2_INDICVOICES_PREFINAL_PACKAGE_AUDIT)
    parser.add_argument("--k2-indicvoices-prefinal-audio-quality", type=Path, default=DEFAULT_K2_INDICVOICES_PREFINAL_AUDIO_QUALITY)
    parser.add_argument("--k2-indicvoices-qc-risk-pack", type=Path, default=DEFAULT_K2_INDICVOICES_QC_RISK_PACK)
    parser.add_argument("--k2-indicvoices-qc-risk-labels", type=Path, default=DEFAULT_K2_INDICVOICES_QC_RISK_LABELS)
    parser.add_argument("--indicvoices-license-attribution", type=Path, default=DEFAULT_INDICVOICES_LICENSE_ATTRIBUTION)
    parser.add_argument("--indicvoices-acceptance-readiness", type=Path, default=DEFAULT_INDICVOICES_ACCEPTANCE_READINESS)
    parser.add_argument("--youtube-podcast-opportunity", type=Path, default=DEFAULT_YOUTUBE_PODCAST_OPPORTUNITY)
    parser.add_argument("--github-audio-opportunity", type=Path, default=DEFAULT_GITHUB_AUDIO_OPPORTUNITY)
    parser.add_argument("--hf-nepali-audio-leads", type=Path, default=DEFAULT_HF_NEPALI_AUDIO_LEADS)
    parser.add_argument("--hf-podcast-code-switch-audit", type=Path, default=DEFAULT_HF_PODCAST_CODE_SWITCH_AUDIT)
    parser.add_argument("--sushant-accounting-audit", type=Path, default=DEFAULT_SUSHANT_ACCOUNTING_AUDIT)
    parser.add_argument("--private-hf-clean-manifest-accounting", type=Path, default=DEFAULT_PRIVATE_HF_CLEAN_MANIFEST_ACCOUNTING)
    parser.add_argument("--private-hf-clean-manifest-metadata-mirror", type=Path, default=DEFAULT_PRIVATE_HF_CLEAN_MANIFEST_METADATA_MIRROR)
    parser.add_argument("--hf-small-parquet-audio-audit", type=Path, default=DEFAULT_HF_SMALL_PARQUET_AUDIO_AUDIT)
    parser.add_argument("--hf-large-parquet-audio-sample", type=Path, default=DEFAULT_HF_LARGE_PARQUET_AUDIO_SAMPLE)
    parser.add_argument("--hf-lilgoose777-audio-quality", type=Path, default=DEFAULT_HF_LILGOOSE777_AUDIO_QUALITY)
    parser.add_argument("--hf-lilgoose777-cross-pcm-dedupe", type=Path, default=DEFAULT_HF_LILGOOSE777_CROSS_PCM_DEDUPE)
    parser.add_argument("--hf-lilgoose777-listening-pack", type=Path, default=DEFAULT_HF_LILGOOSE777_LISTENING_PACK)
    parser.add_argument("--hf-lilgoose777-listening-labels", type=Path, default=DEFAULT_HF_LILGOOSE777_LISTENING_LABELS)
    parser.add_argument("--hf-lilgoose777-source-provenance", type=Path, default=DEFAULT_HF_LILGOOSE777_SOURCE_PROVENANCE)
    parser.add_argument("--hf-public-fallback-additivity", type=Path, default=DEFAULT_HF_PUBLIC_FALLBACK_ADDITIVITY)
    parser.add_argument("--hf-public-fallback-license", type=Path, default=DEFAULT_HF_PUBLIC_FALLBACK_LICENSE)
    parser.add_argument("--hf-firoj-schema-preflight", type=Path, default=DEFAULT_HF_FIROJ_SCHEMA_PREFLIGHT)
    parser.add_argument("--hf-firoj-duration-sample", type=Path, default=DEFAULT_HF_FIROJ_DURATION_SAMPLE)
    parser.add_argument("--hf-firoj-sample-text-overlap", type=Path, default=DEFAULT_HF_FIROJ_SAMPLE_TEXT_OVERLAP)
    parser.add_argument("--hf-biplov-tts-streamable", type=Path, default=DEFAULT_HF_BIPLOV_TTS_STREAMABLE)
    parser.add_argument("--hf-bibek-number-speech", type=Path, default=DEFAULT_HF_BIBEK_NUMBER_SPEECH)
    parser.add_argument("--hf-shunyalabs-nepali-speech", type=Path, default=DEFAULT_HF_SHUNYALABS_NEPALI_SPEECH)
    parser.add_argument("--k2-indicvoices-listening-labels", type=Path, default=DEFAULT_K2_INDICVOICES_LISTENING_LABELS)
    parser.add_argument("--rasa-access", type=Path, default=DEFAULT_RASA_ACCESS)
    parser.add_argument("--common-voice-access", type=Path, default=DEFAULT_COMMON_VOICE_ACCESS)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    path_summary = read_json(args.path_summary)
    gap_queue = read_json(args.gap_closure_queue)
    candidate_pool = read_json(args.candidate_pool)
    listening_risk = read_json(args.listening_risk)
    listening_sampling_coverage = read_json(args.listening_sampling_coverage)
    packaging = read_json(args.tts_handoff_packaging)
    prefinal_package = read_json(args.tts_prefinal_package)
    prefinal_package_audit = read_json(args.tts_prefinal_package_audit)
    prefinal_audio_quality = read_json(args.tts_prefinal_audio_quality)
    qc_risk_listening_pack = read_json(args.tts_qc_risk_listening_pack)
    qc_risk_review_ui = read_json(args.tts_qc_risk_review_ui)
    final_acceptance_gate = read_json(args.tts_final_acceptance_gate)
    k2_inventory = read_json(args.k2_cleaner_inventory)
    k2_utilization = read_json(args.k2_utilization)
    indic_filtered = read_json(args.k2_indicvoices_filtered)
    indic_internal_unique = read_json(args.k2_indicvoices_internal_text_unique)
    indic_prefinal_package_audit = read_json(args.k2_indicvoices_prefinal_package_audit)
    indic_prefinal_audio_quality = read_json(args.k2_indicvoices_prefinal_audio_quality)
    indic_qc_risk_pack = read_json(args.k2_indicvoices_qc_risk_pack)
    indic_qc_risk_labels = read_json(args.k2_indicvoices_qc_risk_labels)
    indic_license_attribution = read_json(args.indicvoices_license_attribution)
    indic_readiness = read_json(args.indicvoices_acceptance_readiness)
    youtube_podcast_opportunity = read_json(args.youtube_podcast_opportunity)
    github_audio_opportunity = read_json(args.github_audio_opportunity)
    hf_nepali_audio_leads = read_json(args.hf_nepali_audio_leads)
    hf_podcast_code_switch_audit = read_json(args.hf_podcast_code_switch_audit)
    sushant_accounting_audit = read_json(args.sushant_accounting_audit)
    private_hf_clean_manifest_accounting = read_json(args.private_hf_clean_manifest_accounting)
    private_hf_clean_manifest_metadata_mirror = read_json(args.private_hf_clean_manifest_metadata_mirror)
    hf_small_parquet_audio_audit = read_json(args.hf_small_parquet_audio_audit)
    hf_large_parquet_audio_sample = read_json(args.hf_large_parquet_audio_sample)
    hf_lilgoose777_audio_quality = read_json(args.hf_lilgoose777_audio_quality)
    hf_lilgoose777_cross_pcm_dedupe = read_json(args.hf_lilgoose777_cross_pcm_dedupe)
    hf_lilgoose777_listening_pack = read_json(args.hf_lilgoose777_listening_pack)
    hf_lilgoose777_listening_labels = read_json(args.hf_lilgoose777_listening_labels)
    hf_lilgoose777_source_provenance = read_json(args.hf_lilgoose777_source_provenance)
    hf_public_fallback_additivity = read_json(args.hf_public_fallback_additivity)
    hf_public_fallback_license = read_json(args.hf_public_fallback_license)
    hf_firoj_schema_preflight = read_json(args.hf_firoj_schema_preflight)
    hf_firoj_duration_sample = read_json(args.hf_firoj_duration_sample)
    hf_firoj_sample_text_overlap = read_json(args.hf_firoj_sample_text_overlap)
    hf_biplov_tts_streamable = read_json(args.hf_biplov_tts_streamable)
    hf_bibek_number_speech = read_json(args.hf_bibek_number_speech)
    hf_shunyalabs_nepali_speech = read_json(args.hf_shunyalabs_nepali_speech)
    indic_labels = read_json(args.k2_indicvoices_listening_labels)
    rasa_access = read_json(args.rasa_access)
    common_voice_access = read_json(args.common_voice_access)

    gap_rows = gap_queue["rows"]
    gap_by_item = {row["item"]: row for row in gap_rows}
    guarded = gap_by_item["candidate_after_listening_combined"]
    promote_silver = gap_by_item["promote_audio_unique_tts_silver"]
    indic = gap_by_item["AI4Bharat_IndicVoices_R_Nepali"]

    accepted_asr = r6(path_summary["accepted_asr_hours"])
    audio_unique_silver = r6(path_summary["audio_unique_tts_silver_hours"])
    projected_after_silver = r6(accepted_asr + audio_unique_silver)
    gap_after_silver = r6(path_summary["gap_after_audio_unique_tts_silver_if_accepted_hours"])
    projected_after_guarded = r6(accepted_asr + audio_unique_silver + float(guarded["potential_hours"]))

    final_blockers = [
        {
            "gate": "human_listening_labels",
            "status": "blocking",
            "evidence": (
                f"{final_acceptance_gate['unlabeled_rows']} unlabeled / {final_acceptance_gate['sample_rows']} final acceptance rows "
                f"({final_acceptance_gate.get('base_unlabeled_rows', listening_risk['overall']['unlabeled_rows'])} base + "
                f"{final_acceptance_gate.get('qc_risk_unlabeled_rows', 0)} QC-risk)"
            ),
        },
        {
            "gate": "prefinal_audio_unique_package",
            "status": "staged_not_final",
            "evidence": f"{prefinal_package_audit['manifest_rows']} rows / {prefinal_package_audit['duration_hours']}h; relative_paths={prefinal_package_audit['relative_audio_path_rows']}; absolute_paths={prefinal_package_audit['absolute_audio_path_rows']}; missing={prefinal_package_audit['missing_audio_files']}; duplicates={prefinal_package_audit['exact_pcm_duplicate_groups']}",
        },
        {
            "gate": "final_training_audio_packaging",
            "status": "blocking",
            "evidence": f"{packaging['training_audio_packaged_lanes']} / {packaging['lane_count']} final handoff lanes packaged",
        },
        {
            "gate": "final_packaging_closure",
            "status": "blocking",
            "evidence": f"{packaging['final_packaging_closed_lanes']} / {packaging['lane_count']} lanes closed",
        },
    ]

    candidate_rows = [
        {
            "rank": row["rank"],
            "item": row["item"],
            "potential_hours": r6(row["potential_hours"]),
            "counted_now_hours": r6(row["counted_now_hours"]),
            "can_close_gap_after_silver": row["can_close_remaining_gap_after_audio_unique_silver"],
            "missing_gate": row["primary_missing_gate"],
        }
        for row in gap_rows
        if row["item"]
        in {
            "promote_audio_unique_tts_silver",
            "candidate_after_listening_combined",
            "AI4Bharat_IndicVoices_R_Nepali",
            "OpenSLR_43_high_quality_nepali_tts",
            "Mozilla_Common_Voice_Nepali",
            "AI4Bharat_Rasa_Nepali",
        }
    ]

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "target_hours": 1000.0,
        "accepted_clean_hours_now": accepted_asr,
        "final_tts_base_ready_hours": r6(path_summary["final_tts_base_ready_hours"]),
        "accepted_gap_now_hours": r6(path_summary["accepted_asr_gap_hours"]),
        "staged_audio_unique_tts_silver_hours": audio_unique_silver,
        "staged_audio_unique_tts_silver_rows": path_summary["audio_unique_tts_silver_rows"],
        "projected_hours_after_accepting_audio_unique_silver": projected_after_silver,
        "gap_after_accepting_audio_unique_silver_hours": gap_after_silver,
        "guarded_candidate_hours": r6(guarded["potential_hours"]),
        "guarded_candidate_required_yield_after_silver_pct": guarded["required_yield_after_audio_unique_silver_pct"],
        "projected_hours_after_audio_unique_silver_plus_guarded": projected_after_guarded,
        "candidate_pool": candidate_rows,
        "final_tts_base_blockers": final_blockers,
        "k2_runtime": {
            "pipeline_root_status": k2_inventory["pipeline_root_status"],
            "venv_status": k2_inventory["venv_status"],
            "utilization_status": k2_utilization["status"],
            "utilization_state": k2_utilization["utilization_state"],
            "cpu_count": k2_utilization["cpu"]["cpu_count"],
            "load_1m": k2_utilization["cpu"]["load_1m"],
            "cpu_idle_pct": k2_utilization["cpu"]["idle_pct"],
            "active_clean_audio_job_lines": k2_utilization["process_summary"]["active_clean_audio_job_lines"],
            "required_files_present": k2_inventory["present_file_count"],
            "required_files_expected": k2_inventory["expected_file_count"],
            "optional_files_present": k2_inventory.get("optional_present_file_count", 0),
            "optional_files_expected": k2_inventory.get("optional_file_count", 0),
            "expected_handoffs_present": k2_inventory["present_handoff_count"],
            "expected_handoffs_expected": k2_inventory["expected_handoff_count"],
            "t9_available_kib": k2_inventory["t9_available_kib"],
        },
        "prefinal_tts_package": {
            "status": prefinal_package["status"],
            "remote_root": prefinal_package["remote_root"],
            "rows": prefinal_package["rows"],
            "duration_hours": prefinal_package["duration_hours"],
            "linked_audio_files": prefinal_package["linked_audio_files"],
            "copied_audio_files": prefinal_package["copied_audio_files"],
            "missing_audio_files": prefinal_package["missing_audio_files"],
            "error_rows": prefinal_package["error_rows"],
        },
        "prefinal_tts_package_audit": {
            "status": prefinal_package_audit["status"],
            "manifest_rows": prefinal_package_audit["manifest_rows"],
            "duration_hours": prefinal_package_audit["duration_hours"],
            "relative_audio_path_rows": prefinal_package_audit["relative_audio_path_rows"],
            "absolute_audio_path_rows": prefinal_package_audit["absolute_audio_path_rows"],
            "existing_audio_files": prefinal_package_audit["existing_audio_files"],
            "missing_audio_files": prefinal_package_audit["missing_audio_files"],
            "fingerprinted_rows": prefinal_package_audit["fingerprinted_rows"],
            "unique_pcm_sha256": prefinal_package_audit["unique_pcm_sha256"],
            "exact_pcm_duplicate_groups": prefinal_package_audit["exact_pcm_duplicate_groups"],
        },
        "prefinal_tts_audio_quality": {
            "status": prefinal_audio_quality["status"],
            "audited_rows": prefinal_audio_quality["overall"]["audited_rows"],
            "risk_rows": prefinal_audio_quality["overall"]["risk_rows"],
            "risk_hours": prefinal_audio_quality["overall"]["risk_hours"],
            "risk_row_pct": prefinal_audio_quality["overall"]["risk_row_pct"],
            "missing_audio_files": prefinal_audio_quality["overall"]["missing_audio_files"],
            "decode_error_rows": prefinal_audio_quality["overall"]["decode_error_rows"],
            "sample_rate_bad_rows": prefinal_audio_quality["overall"]["sample_rate_bad_rows"],
            "channels_bad_rows": prefinal_audio_quality["overall"]["channels_bad_rows"],
            "duration_delta_rows": prefinal_audio_quality["overall"]["duration_delta_rows"],
            "clipping_risk_rows": prefinal_audio_quality["overall"]["clipping_risk_rows"],
            "high_near_silence_rows": prefinal_audio_quality["overall"]["high_near_silence_rows"],
            "very_loud_rows": prefinal_audio_quality["overall"]["very_loud_rows"],
            "max_clipping_ratio": prefinal_audio_quality["overall"]["max_clipping_ratio"],
            "known_holes": prefinal_audio_quality["known_holes"],
        },
        "tts_qc_risk_listening_pack": {
            "status": qc_risk_listening_pack["status"],
            "sample_rows": qc_risk_listening_pack["sample_rows"],
            "sample_hours": qc_risk_listening_pack["sample_hours"],
            "labeled_rows": qc_risk_listening_pack["labeled_rows"],
            "unlabeled_rows": qc_risk_listening_pack["unlabeled_rows"],
            "risk_population_rows": qc_risk_listening_pack["risk_population_rows"],
            "master_existing_risk_covered_rows": qc_risk_listening_pack["master_existing_risk_covered_rows"],
            "combined_risk_covered_rows": qc_risk_listening_pack["combined_risk_covered_rows"],
            "combined_risk_coverage_pct": qc_risk_listening_pack["combined_risk_coverage_pct"],
            "copied_audio_files": qc_risk_listening_pack["copied_audio_files"],
            "missing_audio_files": qc_risk_listening_pack["missing_audio_files"],
            "bucket_counts": qc_risk_listening_pack["bucket_counts"],
            "risk_flag_counts": qc_risk_listening_pack["risk_flag_counts"],
            "review_sheet": qc_risk_listening_pack["review_sheet"],
            "review_html": qc_risk_listening_pack["review_html"],
            "review_ui_status": qc_risk_review_ui["status"],
            "review_ui_rows": qc_risk_review_ui["rows"],
            "review_ui_missing_audio_files": qc_risk_review_ui["missing_audio_files"],
        },
        "final_acceptance_gate": {
            "status": final_acceptance_gate["status"],
            "silver_hours": final_acceptance_gate["silver_hours"],
            "silver_rows": final_acceptance_gate["silver_rows"],
            "eligible_audio_unique_hours": final_acceptance_gate["eligible_audio_unique_hours"],
            "eligible_audio_unique_rows": final_acceptance_gate["eligible_audio_unique_rows"],
            "exact_duplicate_surplus_hours_excluded": final_acceptance_gate["exact_duplicate_surplus_hours_excluded"],
            "exact_duplicate_surplus_rows_excluded": final_acceptance_gate["exact_duplicate_surplus_rows_excluded"],
            "base_sample_rows": final_acceptance_gate.get("base_sample_rows"),
            "base_unlabeled_rows": final_acceptance_gate.get("base_unlabeled_rows"),
            "qc_risk_sample_rows": final_acceptance_gate.get("qc_risk_sample_rows"),
            "qc_risk_unlabeled_rows": final_acceptance_gate.get("qc_risk_unlabeled_rows"),
            "sample_rows": final_acceptance_gate["sample_rows"],
            "labeled_rows": final_acceptance_gate["labeled_rows"],
            "unlabeled_rows": final_acceptance_gate["unlabeled_rows"],
            "decision_counts": final_acceptance_gate["decision_counts"],
            "supplemental_review_blockers": final_acceptance_gate.get("supplemental_review_blockers", []),
            "qc_risk_review_pack_status": final_acceptance_gate.get("qc_risk_review_pack_status"),
            "final_packaging_closed_lanes": final_acceptance_gate["final_packaging_closed_lanes"],
            "ready_final_tts_base_hours": final_acceptance_gate["ready_final_tts_base_hours"],
            "acceptance_rule": final_acceptance_gate["acceptance_rule"],
        },
        "listening_sampling_coverage": {
            "status": listening_sampling_coverage["status"],
            "population_rows": listening_sampling_coverage["population_rows"],
            "population_hours": listening_sampling_coverage["population_hours"],
            "sample_rows": listening_sampling_coverage["sample_rows"],
            "sample_duration_hours": listening_sampling_coverage["sample_duration_hours"],
            "sample_fraction_rows_pct": listening_sampling_coverage["sample_fraction_rows_pct"],
            "sample_fraction_hours_pct": listening_sampling_coverage["sample_fraction_hours_pct"],
            "labeled_rows": listening_sampling_coverage["labeled_rows"],
            "unlabeled_rows": listening_sampling_coverage["unlabeled_rows"],
            "flagged_rows": listening_sampling_coverage["flagged_rows"],
            "verification_rule": listening_sampling_coverage["verification_rule"],
            "known_holes": listening_sampling_coverage["known_holes"],
        },
        "youtube_podcast_opportunity": {
            "verified_youtube_tts_silver_hours": youtube_podcast_opportunity["verified_youtube_tts_silver_hours"],
            "verified_youtube_tts_silver_rows": youtube_podcast_opportunity["verified_youtube_tts_silver_rows"],
            "verified_podcast_extra_silver_hours": youtube_podcast_opportunity["verified_podcast_extra_silver_hours"],
            "verified_podcast_extra_silver_rows": youtube_podcast_opportunity["verified_podcast_extra_silver_rows"],
            "podcast_top50_source_hours": youtube_podcast_opportunity["podcast_top50_source_hours"],
            "podcast_top50_residual_hours": youtube_podcast_opportunity["podcast_top50_residual_hours"],
            "guarded_candidate_source_hours": youtube_podcast_opportunity["guarded_candidate_source_hours"],
            "guarded_candidate_estimated_clean_hours": youtube_podcast_opportunity["guarded_candidate_estimated_clean_hours"],
            "legacy_podcast_source_hours": youtube_podcast_opportunity["legacy_podcast_source_hours"],
            "legacy_podcast_channel_adjusted_fresh_ceiling_hours": youtube_podcast_opportunity["legacy_podcast_channel_adjusted_fresh_ceiling_hours"],
            "legacy_podcast_conservative_fresh_ceiling_hours": youtube_podcast_opportunity["legacy_podcast_conservative_fresh_ceiling_hours"],
            "hf_podcast_fresh_ceiling_hours": youtube_podcast_opportunity["hf_podcast_fresh_ceiling_hours"],
            "counting_rule": youtube_podcast_opportunity["counting_rule"],
            "known_holes": youtube_podcast_opportunity["known_holes"],
        },
        "github_audio_opportunity": {
            "repo_count": github_audio_opportunity["repo_count"],
            "total_audio_files": github_audio_opportunity["total_audio_files"],
            "total_readable_audio_files": github_audio_opportunity["total_readable_audio_files"],
            "total_duration_hours": github_audio_opportunity["total_duration_hours"],
            "general_clean_base_candidate_hours": github_audio_opportunity["general_clean_base_candidate_hours"],
            "counted_clean_hours": github_audio_opportunity["counted_clean_hours"],
            "license_counts": github_audio_opportunity["license_counts"],
            "conclusion": github_audio_opportunity["conclusion"],
            "known_holes": github_audio_opportunity["known_holes"],
        },
        "private_hf_clean_manifest_accounting": {
            "accepted_marker_total_hours": private_hf_clean_manifest_accounting["accepted_marker_total_hours"],
            "accepted_marker_dataset_count": private_hf_clean_manifest_accounting["accepted_marker_dataset_count"],
            "local_manifest_count": private_hf_clean_manifest_accounting["local_manifest_count"],
            "local_hour_bearing_manifest_count": private_hf_clean_manifest_accounting["local_hour_bearing_manifest_count"],
            "accepted_counted_local_manifest_count": private_hf_clean_manifest_accounting["accepted_counted_local_manifest_count"],
            "accepted_counted_local_manifest_hours": private_hf_clean_manifest_accounting["accepted_counted_local_manifest_hours"],
            "excluded_not_counted_manifest_count": private_hf_clean_manifest_accounting["excluded_not_counted_manifest_count"],
            "legacy_shard_only_manifest_count": private_hf_clean_manifest_accounting["legacy_shard_only_manifest_count"],
            "unaccounted_hour_bearing_manifest_count": private_hf_clean_manifest_accounting["unaccounted_hour_bearing_manifest_count"],
            "unaccounted_hour_bearing_manifest_hours": private_hf_clean_manifest_accounting["unaccounted_hour_bearing_manifest_hours"],
            "missing_accepted_local_manifest_count": private_hf_clean_manifest_accounting["missing_accepted_local_manifest_count"],
            "missing_accepted_local_manifest_hours": private_hf_clean_manifest_accounting["missing_accepted_local_manifest_hours"],
            "missing_accepted_prefixes": private_hf_clean_manifest_accounting["missing_accepted_prefixes"],
            "metadata_mirror_prefixes": private_hf_clean_manifest_metadata_mirror["prefixes"],
            "metadata_mirror_file_count": len(private_hf_clean_manifest_metadata_mirror["mirrored_files"]),
            "metadata_mirror_skipped_large_files": private_hf_clean_manifest_metadata_mirror["skipped_large_files"],
            "counting_rule": private_hf_clean_manifest_accounting["counting_rule"],
            "known_holes": private_hf_clean_manifest_accounting["known_holes"],
        },
        "fresh_public_fallbacks": {
            "sushant_status": sushant_accounting_audit["status"],
            "sushant_accepted_hours": sushant_accounting_audit["counted_clean_hours"],
            "sushant_accepted_rows": sushant_accounting_audit["accepted_audit_dataset"]["rows"],
            "sushant_additive_hours": sushant_accounting_audit["additive_clean_hours"],
            "sushant_hf_search_rows": sushant_accounting_audit["search_result_rows"],
            "sushant_hf_search_nepali_audio_signal_rows": sushant_accounting_audit["search_nepali_audio_signal_rows"],
            "indicvoices_filtered_hours": r6(indic_filtered["duration_hours"]),
            "indicvoices_filtered_rows": indic_filtered["rows"],
            "indicvoices_internal_text_unique_hours": r6(indic_internal_unique["output_hours"]),
            "indicvoices_internal_text_unique_rows": indic_internal_unique["output_rows"],
            "indicvoices_internal_text_unique_dropped_rows": indic_internal_unique["dropped_rows"],
            "indicvoices_prefinal_package_status": indic_prefinal_package_audit["status"],
            "indicvoices_prefinal_package_rows": indic_prefinal_package_audit["manifest_rows"],
            "indicvoices_prefinal_package_hours": indic_prefinal_package_audit["duration_hours"],
            "indicvoices_prefinal_audio_quality_status": indic_prefinal_audio_quality["status"],
            "indicvoices_prefinal_audio_quality_audited_rows": indic_prefinal_audio_quality["overall"]["audited_rows"],
            "indicvoices_prefinal_audio_quality_risk_rows": indic_prefinal_audio_quality["overall"]["risk_rows"],
            "indicvoices_prefinal_audio_quality_risk_hours": indic_prefinal_audio_quality["overall"]["risk_hours"],
            "indicvoices_prefinal_audio_quality_risk_row_pct": indic_prefinal_audio_quality["overall"]["risk_row_pct"],
            "indicvoices_prefinal_audio_quality_clipping_risk_rows": indic_prefinal_audio_quality["overall"]["clipping_risk_rows"],
            "indicvoices_prefinal_audio_quality_high_near_silence_rows": indic_prefinal_audio_quality["overall"]["high_near_silence_rows"],
            "indicvoices_prefinal_audio_quality_missing_audio_files": indic_prefinal_audio_quality["overall"]["missing_audio_files"],
            "indicvoices_prefinal_audio_quality_decode_error_rows": indic_prefinal_audio_quality["overall"]["decode_error_rows"],
            "indicvoices_qc_risk_pack_status": indic_qc_risk_pack["status"],
            "indicvoices_qc_risk_pack_rows": indic_qc_risk_pack["sample_rows"],
            "indicvoices_qc_risk_pack_hours": indic_qc_risk_pack["sample_hours"],
            "indicvoices_qc_risk_pack_missing_audio_files": indic_qc_risk_pack["missing_audio_files"],
            "indicvoices_qc_risk_pack_review_html": indic_qc_risk_pack["review_html"],
            "indicvoices_qc_risk_unlabeled_rows": indic_qc_risk_labels["unlabeled_rows"],
            "indicvoices_license_attribution_status": indic_license_attribution["status"],
            "indicvoices_license_attribution_ready": indic_license_attribution["attribution_ready"],
            "indicvoices_license_policy_decision_closed": indic_license_attribution["policy_decision_closed"],
            "indicvoices_license_notice": indic_license_attribution["notice_path"],
            "indicvoices_acceptance_status": indic_readiness["status"],
            "indicvoices_blocking_gates": indic_readiness["blocking_gates"],
            "indicvoices_known_holes": indic_readiness["known_holes"],
            "indicvoices_listening_unlabeled_rows": indic_labels["unlabeled_rows"],
            "indicvoices_can_close_gap_after_silver": indic["can_close_remaining_gap_after_audio_unique_silver"],
            "rasa_access_status": rasa_access["status"],
            "common_voice_access_status": common_voice_access["status"],
            "broad_hf_nepali_audio_leads": hf_nepali_audio_leads["lead_rows"],
            "broad_hf_nepali_audio_counted_hours": hf_nepali_audio_leads["counted_clean_hours"],
            "broad_hf_top_lead": hf_nepali_audio_leads["top_priority_rows"][0]["repo_id"],
            "hf_podcast_code_switch_duration_hours": hf_podcast_code_switch_audit["duration_hours"],
            "hf_podcast_code_switch_rows": hf_podcast_code_switch_audit["dataset_rows"],
            "hf_podcast_code_switch_unique_video_ids": hf_podcast_code_switch_audit["unique_video_ids"],
            "hf_podcast_code_switch_catalog_overlap_video_ids": hf_podcast_code_switch_audit["catalog_video_id_overlap"]["all_local_catalog"]["overlap_video_ids"],
            "hf_podcast_code_switch_local_overlap_rows": hf_podcast_code_switch_audit["local_catalog_video_overlap_rows"],
            "hf_podcast_code_switch_local_overlap_hours": hf_podcast_code_switch_audit["local_catalog_video_overlap_hours"],
            "hf_podcast_code_switch_exact_text_overlap_rows": hf_podcast_code_switch_audit["local_catalog_exact_text_overlap_rows"],
            "hf_podcast_code_switch_exact_text_overlap_hours": hf_podcast_code_switch_audit["local_catalog_exact_text_overlap_hours"],
            "hf_podcast_code_switch_locally_fresh_after_video_rows": hf_podcast_code_switch_audit["locally_fresh_after_video_overlap_rows"],
            "hf_podcast_code_switch_locally_fresh_after_video_hours": hf_podcast_code_switch_audit["locally_fresh_after_video_overlap_hours"],
            "hf_podcast_code_switch_locally_fresh_rows": hf_podcast_code_switch_audit["locally_fresh_after_video_or_text_overlap_rows"],
            "hf_podcast_code_switch_locally_fresh_hours": hf_podcast_code_switch_audit["locally_fresh_after_video_or_text_overlap_hours"],
            "hf_podcast_code_switch_counted_hours": hf_podcast_code_switch_audit["counted_clean_hours"],
            "hf_small_parquet_audited_repos": hf_small_parquet_audio_audit["repo_count"],
            "hf_small_parquet_duration_hours": hf_small_parquet_audio_audit["duration_hours"],
            "hf_small_parquet_locally_fresh_hours": hf_small_parquet_audio_audit["locally_fresh_after_text_overlap_hours"],
            "hf_small_parquet_counted_hours": hf_small_parquet_audio_audit["counted_clean_hours"],
            "hf_large_parquet_sampled_repos": hf_large_parquet_audio_sample["repo_count"],
            "hf_large_parquet_sample_rows": hf_large_parquet_audio_sample["sample_rows"],
            "hf_large_parquet_estimated_hours": hf_large_parquet_audio_sample["estimated_duration_hours"],
            "hf_large_parquet_estimated_fresh_hours": hf_large_parquet_audio_sample["estimated_locally_fresh_after_text_overlap_hours"],
            "hf_large_parquet_counted_hours": hf_large_parquet_audio_sample["counted_clean_hours"],
            "hf_lilgoose777_audio_quality_status": hf_lilgoose777_audio_quality["status"],
            "hf_lilgoose777_audio_quality_audited_rows": hf_lilgoose777_audio_quality["audited_rows"],
            "hf_lilgoose777_audio_quality_duration_hours": hf_lilgoose777_audio_quality["duration_hours"],
            "hf_lilgoose777_audio_quality_unique_pcm_sha256": hf_lilgoose777_audio_quality["unique_pcm_sha256"],
            "hf_lilgoose777_audio_quality_internal_duplicate_groups": hf_lilgoose777_audio_quality["internal_exact_pcm_duplicate_groups"],
            "hf_lilgoose777_audio_quality_risk_rows": hf_lilgoose777_audio_quality["risk_rows"],
            "hf_lilgoose777_audio_quality_risk_hours": hf_lilgoose777_audio_quality["risk_hours"],
            "hf_lilgoose777_cross_pcm_status": hf_lilgoose777_cross_pcm_dedupe["status"],
            "hf_lilgoose777_cross_pcm_reference_rows": hf_lilgoose777_cross_pcm_dedupe["reference_rows"],
            "hf_lilgoose777_cross_pcm_reference_fingerprinted_rows": hf_lilgoose777_cross_pcm_dedupe["reference_fingerprinted_rows"],
            "hf_lilgoose777_cross_pcm_reference_duration_hours": hf_lilgoose777_cross_pcm_dedupe["reference_duration_hours"],
            "hf_lilgoose777_cross_pcm_overlap_rows": hf_lilgoose777_cross_pcm_dedupe["overlap_rows"],
            "hf_lilgoose777_cross_pcm_overlap_hf_rows": hf_lilgoose777_cross_pcm_dedupe["overlap_hf_rows"],
            "hf_lilgoose777_listening_pack_status": hf_lilgoose777_listening_pack["status"],
            "hf_lilgoose777_listening_pack_rows": hf_lilgoose777_listening_pack["sample_rows"],
            "hf_lilgoose777_listening_pack_hours": hf_lilgoose777_listening_pack["sample_hours"],
            "hf_lilgoose777_listening_pack_missing_audio_files": hf_lilgoose777_listening_pack["missing_audio_files"],
            "hf_lilgoose777_listening_pack_risk_rows": hf_lilgoose777_listening_pack["selected_risk_rows"],
            "hf_lilgoose777_listening_pack_nonrisk_rows": hf_lilgoose777_listening_pack["selected_nonrisk_rows"],
            "hf_lilgoose777_listening_pack_risk_coverage_pct": hf_lilgoose777_listening_pack["risk_population_coverage_pct"],
            "hf_lilgoose777_listening_unlabeled_rows": hf_lilgoose777_listening_labels["unlabeled_rows"],
            "hf_lilgoose777_listening_review_html": hf_lilgoose777_listening_pack["review_html"],
            "hf_lilgoose777_source_provenance_status": hf_lilgoose777_source_provenance["provenance_status"],
            "hf_lilgoose777_license_evidence_status": hf_lilgoose777_source_provenance["license_evidence_status"],
            "hf_lilgoose777_card_license": hf_lilgoose777_source_provenance["card_license"],
            "hf_lilgoose777_readme_has_named_upstream_source": hf_lilgoose777_source_provenance["readme_has_named_upstream_source"],
            "hf_lilgoose777_readme_has_attribution_detail": hf_lilgoose777_source_provenance["readme_has_attribution_detail"],
            "hf_lilgoose777_source_provenance_blocking_gates": hf_lilgoose777_source_provenance["blocking_gates"],
            "hf_public_fallback_additivity_status": hf_public_fallback_additivity["status"],
            "hf_public_fallback_original_combined_fresh_hours": hf_public_fallback_additivity["combined_original_sample_plus_podcast_fresh_hours"],
            "hf_public_fallback_original_margin_after_silver_hours": hf_public_fallback_additivity["combined_original_sample_margin_after_silver_hours"],
            "hf_public_fallback_deep_combined_fresh_hours": hf_public_fallback_additivity["combined_deep_sample_plus_podcast_fresh_hours"],
            "hf_public_fallback_deep_margin_after_silver_hours": hf_public_fallback_additivity["combined_deep_sample_margin_after_silver_hours"],
            "hf_public_fallback_large_deep_sample_rows": hf_public_fallback_additivity["hf_large_deep_sample_rows"],
            "hf_public_fallback_large_deep_estimated_fresh_hours": hf_public_fallback_additivity["hf_large_deep_estimated_fresh_hours"],
            "hf_public_fallback_cross_text_overlap_hashes": hf_public_fallback_additivity["large_deep_vs_podcast_exact_text_overlap_hashes"],
            "hf_public_fallback_cross_sentence_overlap_hashes": hf_public_fallback_additivity["large_deep_vs_podcast_exact_sentence_overlap_hashes"],
            "hf_public_fallback_can_cover_post_silver_gap_by_estimate": hf_public_fallback_additivity["can_cover_post_silver_gap_by_estimate"],
            "hf_public_fallback_counted_hours": hf_public_fallback_additivity["counted_clean_hours"],
            "hf_public_fallback_license_status": hf_public_fallback_license["status"],
            "hf_public_fallback_license_missing_hours": hf_public_fallback_license["missing_license_fresh_hours"],
            "hf_public_fallback_license_explicit_compatible_hours": hf_public_fallback_license["explicit_compatible_license_tag_fresh_hours"],
            "hf_public_fallback_license_policy_review_hours": hf_public_fallback_license["policy_review_required_license_tag_fresh_hours"],
            "hf_public_fallback_license_countable_hours": hf_public_fallback_license["countable_after_license_policy_hours"],
            "hf_public_fallback_license_gap_after_policy_hours": hf_public_fallback_license["gap_after_license_policy_hours"],
            "hf_public_fallback_license_can_cover_gap": hf_public_fallback_license["can_cover_post_silver_gap_after_license_policy"],
            "hf_public_fallback_license_blocking_gates": hf_public_fallback_license["blocking_gates"],
            "hf_firoj_parquet_files": hf_firoj_schema_preflight["parquet_files"],
            "hf_firoj_parquet_bytes": hf_firoj_schema_preflight["parquet_bytes"],
            "hf_firoj_estimated_rows_from_inspected_file_mean": hf_firoj_schema_preflight["estimated_rows_from_inspected_file_mean"],
            "hf_firoj_duration_sample_rows": hf_firoj_duration_sample["sample_rows"],
            "hf_firoj_estimated_duration_hours": hf_firoj_duration_sample["estimated_duration_hours"],
            "hf_firoj_sample_text_overlap_rate": hf_firoj_sample_text_overlap["local_catalog_exact_text_overlap_row_rate"],
            "hf_firoj_estimated_fresh_hours": hf_firoj_sample_text_overlap["estimated_locally_fresh_hours_by_hour_rate"],
            "hf_firoj_counted_hours": hf_firoj_schema_preflight["counted_clean_hours"],
            "hf_biplov_tts_streamable_status": hf_biplov_tts_streamable["status"],
            "hf_biplov_tts_streamable_license_policy_status": hf_biplov_tts_streamable["license_policy_status"],
            "hf_biplov_tts_streamable_estimated_duration_hours": hf_biplov_tts_streamable["estimated_duration_hours"],
            "hf_biplov_tts_streamable_estimated_fresh_hours": hf_biplov_tts_streamable["estimated_locally_fresh_after_text_overlap_hours"],
            "hf_biplov_tts_streamable_estimated_unique_after_text_audio_hours": hf_biplov_tts_streamable["sample_internal_dedupe_adjusted"]["estimated_unique_after_text_audio_hours"],
            "hf_biplov_tts_streamable_effective_unique_audio_hours": hf_biplov_tts_streamable["effective_unique_audio_hours"],
            "hf_biplov_tts_streamable_effective_unique_audio_rows": hf_biplov_tts_streamable["effective_unique_audio_rows"],
            "hf_biplov_tts_streamable_effective_unique_audio_basis": hf_biplov_tts_streamable["effective_unique_audio_basis"],
            "hf_biplov_tts_streamable_full_materialized_rows": hf_biplov_tts_streamable["k2_full_materialization"].get("rows_written", 0),
            "hf_biplov_tts_streamable_full_materialized_hours": hf_biplov_tts_streamable["k2_full_materialization"].get("duration_hours", 0),
            "hf_biplov_tts_streamable_full_unique_audio_hours": hf_biplov_tts_streamable["k2_full_internal_dedupe"].get("unique_audio_duration_hours", 0),
            "hf_biplov_tts_streamable_full_duplicate_surplus_rows": hf_biplov_tts_streamable["k2_full_internal_dedupe"].get("exact_audio_duplicate_surplus_rows", 0),
            "hf_biplov_tts_streamable_cross_pcm_status": hf_biplov_tts_streamable["k2_cross_corpus_pcm_dedupe"].get("status", ""),
            "hf_biplov_tts_streamable_cross_pcm_reference_rows": hf_biplov_tts_streamable["k2_cross_corpus_pcm_dedupe"].get("reference_rows", 0),
            "hf_biplov_tts_streamable_cross_pcm_reference_fingerprinted_rows": hf_biplov_tts_streamable["k2_cross_corpus_pcm_dedupe"].get("reference_fingerprinted_rows", 0),
            "hf_biplov_tts_streamable_cross_pcm_reference_duration_hours": hf_biplov_tts_streamable["k2_cross_corpus_pcm_dedupe"].get("reference_duration_hours", 0),
            "hf_biplov_tts_streamable_cross_pcm_overlap_rows": hf_biplov_tts_streamable["k2_cross_corpus_pcm_dedupe"].get("overlap_rows", 0),
            "hf_biplov_tts_streamable_cross_pcm_overlap_source_duration_hours": hf_biplov_tts_streamable["k2_cross_corpus_pcm_dedupe"].get("overlap_source_duration_hours", 0),
            "hf_biplov_tts_streamable_listening_pack_status": hf_biplov_tts_streamable["listening_pack"].get("status", ""),
            "hf_biplov_tts_streamable_listening_pack_rows": hf_biplov_tts_streamable["listening_pack"].get("sample_rows", 0),
            "hf_biplov_tts_streamable_listening_pack_hours": hf_biplov_tts_streamable["listening_pack"].get("sample_hours", 0),
            "hf_biplov_tts_streamable_listening_pack_missing_audio_files": hf_biplov_tts_streamable["listening_pack"].get("missing_audio_files", 0),
            "hf_biplov_tts_streamable_listening_unlabeled_rows": hf_biplov_tts_streamable["listening_labels"].get("unlabeled_rows", 0),
            "hf_biplov_tts_streamable_listening_review_html": hf_biplov_tts_streamable["listening_pack"].get("review_html", ""),
            "hf_biplov_tts_streamable_sample_duplicate_surplus_rows": hf_biplov_tts_streamable["sample_internal_dedupe_adjusted"]["sample_duplicate_surplus_rows"],
            "hf_biplov_tts_streamable_counted_hours": hf_biplov_tts_streamable["counted_clean_hours"],
            "hf_bibek_number_speech_status": hf_bibek_number_speech["status"],
            "hf_bibek_number_speech_license_policy_status": hf_bibek_number_speech["license_policy_status"],
            "hf_bibek_number_speech_source_provenance_status": hf_bibek_number_speech["source_provenance_status"],
            "hf_bibek_number_speech_domain_status": hf_bibek_number_speech["domain_status"],
            "hf_bibek_number_speech_metadata_rows": hf_bibek_number_speech["metadata_rows"],
            "hf_bibek_number_speech_sample_rows": hf_bibek_number_speech["sample_rows"],
            "hf_bibek_number_speech_estimated_duration_hours": hf_bibek_number_speech["estimated_duration_hours"],
            "hf_bibek_number_speech_estimated_fresh_hours": hf_bibek_number_speech["estimated_locally_fresh_after_text_overlap_hours"],
            "hf_bibek_number_speech_numeric_transcript_row_pct": hf_bibek_number_speech["transcript_stats"]["numeric_transcript_row_pct"],
            "hf_bibek_number_speech_augmented_filename_row_pct": hf_bibek_number_speech["transcript_stats"]["augmented_filename_row_pct"],
            "hf_bibek_number_speech_sample_duplicate_surplus_rows": hf_bibek_number_speech["sample_duplicate_surplus_rows"],
            "hf_bibek_number_speech_counted_hours": hf_bibek_number_speech["counted_clean_hours"],
            "hf_shunyalabs_nepali_speech_status": hf_shunyalabs_nepali_speech["status"],
            "hf_shunyalabs_nepali_speech_license_policy_status": hf_shunyalabs_nepali_speech["license_policy_status"],
            "hf_shunyalabs_nepali_speech_source_provenance_status": hf_shunyalabs_nepali_speech["source_provenance_status"],
            "hf_shunyalabs_nepali_speech_metadata_rows": hf_shunyalabs_nepali_speech["metadata_rows"],
            "hf_shunyalabs_nepali_speech_sample_rows": hf_shunyalabs_nepali_speech["sample_rows"],
            "hf_shunyalabs_nepali_speech_estimated_duration_hours": hf_shunyalabs_nepali_speech["estimated_duration_hours"],
            "hf_shunyalabs_nepali_speech_estimated_fresh_hours": hf_shunyalabs_nepali_speech["estimated_locally_fresh_after_text_overlap_hours"],
            "hf_shunyalabs_nepali_speech_effective_candidate_hours": hf_shunyalabs_nepali_speech["effective_candidate_hours"],
            "hf_shunyalabs_nepali_speech_effective_candidate_basis": hf_shunyalabs_nepali_speech["effective_candidate_basis"],
            "hf_shunyalabs_nepali_speech_sample_duplicate_surplus_rows": hf_shunyalabs_nepali_speech["sample_internal_dedupe_adjusted"]["sample_duplicate_surplus_rows"],
            "hf_shunyalabs_nepali_speech_audio_quality_status": hf_shunyalabs_nepali_speech["k2_audio_quality"].get("status", ""),
            "hf_shunyalabs_nepali_speech_audio_quality_audited_rows": hf_shunyalabs_nepali_speech["k2_audio_quality"].get("overall", {}).get("audited_rows", 0),
            "hf_shunyalabs_nepali_speech_audio_quality_risk_rows": hf_shunyalabs_nepali_speech["k2_audio_quality"].get("overall", {}).get("risk_rows", 0),
            "hf_shunyalabs_nepali_speech_audio_quality_risk_hours": hf_shunyalabs_nepali_speech["k2_audio_quality"].get("overall", {}).get("risk_hours", 0),
            "hf_shunyalabs_nepali_speech_qc_risk_pack_rows": hf_shunyalabs_nepali_speech["qc_risk_pack"].get("sample_rows", 0),
            "hf_shunyalabs_nepali_speech_qc_risk_unlabeled_rows": hf_shunyalabs_nepali_speech["qc_risk_labels"].get("unlabeled_rows", 0),
            "hf_shunyalabs_nepali_speech_counted_hours": hf_shunyalabs_nepali_speech["counted_clean_hours"],
        },
        "counting_rule": (
            "Accepted hours are only the HF accepted ASR marker today. TTS silver, guarded YouTube, "
            "IndicVoices-R, Rasa, Common Voice, and OpenSLR43 remain 0 final TTS-base hours until their "
            "specific label, license/access, dedupe, packaging, and acceptance gates pass."
        ),
        "source_artifacts": {
            "path_summary": str(args.path_summary),
            "gap_closure_queue": str(args.gap_closure_queue),
            "candidate_pool": str(args.candidate_pool),
            "listening_risk": str(args.listening_risk),
            "listening_sampling_coverage": str(args.listening_sampling_coverage),
            "tts_handoff_packaging": str(args.tts_handoff_packaging),
            "tts_prefinal_package": str(args.tts_prefinal_package),
            "tts_prefinal_package_audit": str(args.tts_prefinal_package_audit),
            "tts_prefinal_audio_quality": str(args.tts_prefinal_audio_quality),
            "tts_qc_risk_listening_pack": str(args.tts_qc_risk_listening_pack),
            "tts_qc_risk_review_ui": str(args.tts_qc_risk_review_ui),
            "tts_final_acceptance_gate": str(args.tts_final_acceptance_gate),
            "k2_cleaner_inventory": str(args.k2_cleaner_inventory),
            "k2_utilization": str(args.k2_utilization),
            "youtube_podcast_opportunity": str(args.youtube_podcast_opportunity),
            "github_audio_opportunity": str(args.github_audio_opportunity),
            "hf_nepali_audio_leads": str(args.hf_nepali_audio_leads),
            "hf_podcast_code_switch_audit": str(args.hf_podcast_code_switch_audit),
            "sushant_accounting_audit": str(args.sushant_accounting_audit),
            "private_hf_clean_manifest_accounting": str(args.private_hf_clean_manifest_accounting),
            "private_hf_clean_manifest_metadata_mirror": str(args.private_hf_clean_manifest_metadata_mirror),
            "hf_small_parquet_audio_audit": str(args.hf_small_parquet_audio_audit),
            "hf_large_parquet_audio_sample": str(args.hf_large_parquet_audio_sample),
            "hf_lilgoose777_audio_quality": str(args.hf_lilgoose777_audio_quality),
            "hf_lilgoose777_cross_pcm_dedupe": str(args.hf_lilgoose777_cross_pcm_dedupe),
            "hf_lilgoose777_listening_pack": str(args.hf_lilgoose777_listening_pack),
            "hf_lilgoose777_listening_labels": str(args.hf_lilgoose777_listening_labels),
            "hf_lilgoose777_source_provenance": str(args.hf_lilgoose777_source_provenance),
            "hf_public_fallback_additivity": str(args.hf_public_fallback_additivity),
            "hf_public_fallback_license": str(args.hf_public_fallback_license),
            "hf_firoj_schema_preflight": str(args.hf_firoj_schema_preflight),
            "hf_firoj_duration_sample": str(args.hf_firoj_duration_sample),
            "hf_firoj_sample_text_overlap": str(args.hf_firoj_sample_text_overlap),
            "hf_biplov_tts_streamable": str(args.hf_biplov_tts_streamable),
            "hf_bibek_number_speech": str(args.hf_bibek_number_speech),
            "hf_shunyalabs_nepali_speech": str(args.hf_shunyalabs_nepali_speech),
            "indicvoices_filtered": str(args.k2_indicvoices_filtered),
            "indicvoices_internal_text_unique": str(args.k2_indicvoices_internal_text_unique),
            "indicvoices_prefinal_package_audit": str(args.k2_indicvoices_prefinal_package_audit),
            "indicvoices_prefinal_audio_quality": str(args.k2_indicvoices_prefinal_audio_quality),
            "indicvoices_qc_risk_pack": str(args.k2_indicvoices_qc_risk_pack),
            "indicvoices_qc_risk_labels": str(args.k2_indicvoices_qc_risk_labels),
            "indicvoices_license_attribution": str(args.indicvoices_license_attribution),
            "indicvoices_acceptance_readiness": str(args.indicvoices_acceptance_readiness),
            "indicvoices_listening_labels": str(args.k2_indicvoices_listening_labels),
        },
    }

    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md_lines = [
        "# Clean audio current snapshot",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        "## Counts",
        "",
        *table(
            ["Counter", "Hours / rows"],
            [
                ["accepted clean hours now", summary["accepted_clean_hours_now"]],
                ["final TTS-base ready", summary["final_tts_base_ready_hours"]],
                ["accepted gap now", summary["accepted_gap_now_hours"]],
                ["staged audio-unique TTS silver", f"{summary['staged_audio_unique_tts_silver_hours']}h / {summary['staged_audio_unique_tts_silver_rows']} rows"],
                ["projected after silver acceptance", summary["projected_hours_after_accepting_audio_unique_silver"]],
                ["gap after silver acceptance", summary["gap_after_accepting_audio_unique_silver_hours"]],
                ["guarded candidate", f"{summary['guarded_candidate_hours']}h; yield needed {summary['guarded_candidate_required_yield_after_silver_pct']}%"],
                ["prefinal audio-unique package", f"{prefinal_package_audit['manifest_rows']} rows / {prefinal_package_audit['duration_hours']}h; audit={prefinal_package_audit['status']}"],
                ["prefinal audio quality", f"{prefinal_audio_quality['status']}; audited={prefinal_audio_quality['overall']['audited_rows']} rows; risk={prefinal_audio_quality['overall']['risk_rows']} rows / {prefinal_audio_quality['overall']['risk_hours']}h; missing={prefinal_audio_quality['overall']['missing_audio_files']}; decode_errors={prefinal_audio_quality['overall']['decode_error_rows']}"],
                ["QC-risk supplemental review", f"{qc_risk_listening_pack['status']}; {qc_risk_listening_pack['sample_rows']} rows / {qc_risk_listening_pack['sample_hours']}h; ui={qc_risk_review_ui['status']}; combined risk coverage={qc_risk_listening_pack['combined_risk_covered_rows']}/{qc_risk_listening_pack['risk_population_rows']} rows; unlabeled={qc_risk_listening_pack['unlabeled_rows']}"],
                ["final acceptance gate", f"{final_acceptance_gate['status']}; {final_acceptance_gate['unlabeled_rows']} unlabeled / {final_acceptance_gate['sample_rows']} sample rows"],
                ["listening sampling coverage", f"{listening_sampling_coverage['sample_rows']} rows / {listening_sampling_coverage['sample_duration_hours']}h; {listening_sampling_coverage['sample_fraction_rows_pct']}% rows; status={listening_sampling_coverage['status']}"],
                ["k2 utilization", f"{k2_utilization['utilization_state']}; load1={k2_utilization['cpu']['load_1m']}; idle={k2_utilization['cpu']['idle_pct']}%; active_clean_jobs={k2_utilization['process_summary']['active_clean_audio_job_lines']}"],
                ["YouTube/podcast opportunity", f"guarded={youtube_podcast_opportunity['guarded_candidate_estimated_clean_hours']}h clean estimate; podcast_top50_residual={youtube_podcast_opportunity['podcast_top50_residual_hours']}h; legacy_podcast={youtube_podcast_opportunity['legacy_podcast_conservative_fresh_ceiling_hours']}h conservative fresh / {youtube_podcast_opportunity['legacy_podcast_source_hours']}h gross"],
                ["GitHub audio opportunity", f"{github_audio_opportunity['repo_count']} repos / {github_audio_opportunity['total_duration_hours']}h decoded / {github_audio_opportunity['general_clean_base_candidate_hours']}h general clean-base candidate"],
                ["IndicVoices-R readiness", f"{indic_readiness['candidate_hours']}h / {indic_readiness['candidate_rows']} rows; status={indic_readiness['status']}; package={indic_prefinal_package_audit['status']}; attribution={indic_license_attribution['status']}; dropped_internal_repeat_rows={indic_internal_unique['dropped_rows']}; blocking={','.join(indic_readiness['blocking_gates'])}"],
                ["private HF clean manifests", f"{private_hf_clean_manifest_accounting['accepted_counted_local_manifest_hours']}h local accepted manifests; {private_hf_clean_manifest_accounting['missing_accepted_local_manifest_hours']}h accepted marker missing local manifest; excluded={private_hf_clean_manifest_accounting['excluded_not_counted_manifest_count']}"],
                ["projected after silver plus guarded", summary["projected_hours_after_audio_unique_silver_plus_guarded"]],
            ],
        ),
        "",
        "## Final TTS-Base Blockers",
        "",
        *table(
            ["Gate", "Status", "Evidence"],
            [[row["gate"], row["status"], row["evidence"]] for row in final_blockers],
        ),
        "",
        "## Candidate Pool",
        "",
        *table(
            ["Rank", "Item", "Potential h", "Counted now", "Can close gap", "Missing gate"],
            [
                [
                    row["rank"],
                    row["item"],
                    row["potential_hours"],
                    row["counted_now_hours"],
                    row["can_close_gap_after_silver"],
                    row["missing_gate"],
                ]
                for row in candidate_rows
            ],
        ),
        "",
        f"Counting rule: {summary['counting_rule']}",
        "",
    ]
    args.out_md.write_text("\n".join(md_lines), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)


if __name__ == "__main__":
    main()
