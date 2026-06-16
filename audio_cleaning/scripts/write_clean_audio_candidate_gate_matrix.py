#!/usr/bin/env python3
"""Write a consolidated candidate gate matrix for clean-audio accounting."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_SNAPSHOT = CATALOG / "clean_audio_current_snapshot_20260614.json"
DEFAULT_GAP_QUEUE = CATALOG / "clean_audio_gap_closure_queue_20260613.json"
DEFAULT_CANDIDATE_POOL = CATALOG / "tts_candidate_pool_rollup_20260613.json"
DEFAULT_INDIC_READINESS = CATALOG / "ai4bharat_indicvoices_r_acceptance_readiness_20260614.json"
DEFAULT_HF_FALLBACK_LICENSE = CATALOG / "hf_public_fallback_license_provenance_20260614.json"
DEFAULT_HF_BIPLOV_TTS_STREAMABLE = CATALOG / "hf_biplov_nepali_tts_streamable_candidate_audit_20260614.json"
DEFAULT_HF_BIBEK_NUMBER_SPEECH = CATALOG / "hf_bibek_nepali_number_speech_candidate_audit_20260614.json"
DEFAULT_HF_SHUNYALABS_NEPALI_SPEECH = CATALOG / "hf_shunyalabs_nepali_speech_dataset_candidate_audit_20260614.json"
DEFAULT_HF_PUJANPAUDEL_NEPALI_SPEECH = CATALOG / "hf_pujanpaudel_nepali_speech_to_text_candidate_audit_20260614.json"
DEFAULT_HF_BIJAY13_PODCAST_CODE_SWITCH = CATALOG / "hf_bijay13_nepali_podcast_code_switch_candidate_full_20260614.json"
DEFAULT_HF_AMITPANT7_NEPALI_SPEECH = CATALOG / "hf_amitpant7_nepali_speech_to_text_candidate_audit_20260614.json"
DEFAULT_HF_KSHITIZ_NEPALI_ASR_DATA = CATALOG / "hf_kshitiz_nepali_asr_data_candidate_audit_20260614.json"
DEFAULT_HF_LILGOOSE777_SOURCE_PROVENANCE = CATALOG / "hf_lilgoose777_source_provenance_20260614.json"
DEFAULT_HF_LILGOOSE777_AUDIO_QUALITY = CATALOG / "hf_lilgoose777_full_audio_quality_20260614.json"
DEFAULT_HF_LILGOOSE777_LISTENING_LABELS = CATALOG / "hf_lilgoose777_listening_pack_20260614" / "listening_label_summary.json"
DEFAULT_HF_LILGOOSE777_NE_EN_FULL_AUDIO = CATALOG / "hf_lilgoose777_nepali_english_speech_full_audio_audit_20260614.json"
DEFAULT_HF_LILGOOSE777_NE_EN_SOURCE_PROVENANCE = CATALOG / "hf_lilgoose777_nepali_english_speech_source_provenance_20260614.json"
DEFAULT_HF_LILGOOSE777_NE_EN_AUDIO_QUALITY = CATALOG / "hf_lilgoose777_nepali_english_speech_full_audio_quality_20260614.json"
DEFAULT_HF_LILGOOSE777_NE_EN_LISTENING_LABELS = CATALOG / "hf_lilgoose777_nepali_english_speech_listening_pack_20260614" / "listening_label_summary.json"
DEFAULT_HF_MAHARJANABEERAL_AUDIO_AUDIT = CATALOG / "hf_maharjanabeeral_parquet_audio_candidates_audit_20260614.json"
DEFAULT_HF_MAHARJANABEERAL_CLUSTER_UNIQUENESS = CATALOG / "hf_maharjanabeeral_cluster_uniqueness_20260614.json"
DEFAULT_HF_MAHARJANABEERAL_CROSS_PCM = CATALOG / "hf_maharjanabeeral_cross_corpus_pcm_dedupe_20260614.json"
DEFAULT_HF_MAHARJANABEERAL_SOURCE_PROVENANCE = CATALOG / "hf_maharjanabeeral_source_provenance_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "clean_audio_candidate_gate_matrix_20260614.json"
DEFAULT_OUT_MD = CATALOG / "clean_audio_candidate_gate_matrix_20260614.md"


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
    parser.add_argument("--snapshot", type=Path, default=DEFAULT_SNAPSHOT)
    parser.add_argument("--gap-queue", type=Path, default=DEFAULT_GAP_QUEUE)
    parser.add_argument("--candidate-pool", type=Path, default=DEFAULT_CANDIDATE_POOL)
    parser.add_argument("--indic-readiness", type=Path, default=DEFAULT_INDIC_READINESS)
    parser.add_argument("--hf-fallback-license", type=Path, default=DEFAULT_HF_FALLBACK_LICENSE)
    parser.add_argument("--hf-biplov-tts-streamable", type=Path, default=DEFAULT_HF_BIPLOV_TTS_STREAMABLE)
    parser.add_argument("--hf-bibek-number-speech", type=Path, default=DEFAULT_HF_BIBEK_NUMBER_SPEECH)
    parser.add_argument("--hf-shunyalabs-nepali-speech", type=Path, default=DEFAULT_HF_SHUNYALABS_NEPALI_SPEECH)
    parser.add_argument("--hf-pujanpaudel-nepali-speech", type=Path, default=DEFAULT_HF_PUJANPAUDEL_NEPALI_SPEECH)
    parser.add_argument("--hf-bijay13-podcast-code-switch", type=Path, default=DEFAULT_HF_BIJAY13_PODCAST_CODE_SWITCH)
    parser.add_argument("--hf-amitpant7-nepali-speech", type=Path, default=DEFAULT_HF_AMITPANT7_NEPALI_SPEECH)
    parser.add_argument("--hf-kshitiz-nepali-asr-data", type=Path, default=DEFAULT_HF_KSHITIZ_NEPALI_ASR_DATA)
    parser.add_argument("--hf-lilgoose777-source-provenance", type=Path, default=DEFAULT_HF_LILGOOSE777_SOURCE_PROVENANCE)
    parser.add_argument("--hf-lilgoose777-audio-quality", type=Path, default=DEFAULT_HF_LILGOOSE777_AUDIO_QUALITY)
    parser.add_argument("--hf-lilgoose777-listening-labels", type=Path, default=DEFAULT_HF_LILGOOSE777_LISTENING_LABELS)
    parser.add_argument("--hf-lilgoose777-ne-en-full-audio", type=Path, default=DEFAULT_HF_LILGOOSE777_NE_EN_FULL_AUDIO)
    parser.add_argument("--hf-lilgoose777-ne-en-source-provenance", type=Path, default=DEFAULT_HF_LILGOOSE777_NE_EN_SOURCE_PROVENANCE)
    parser.add_argument("--hf-lilgoose777-ne-en-audio-quality", type=Path, default=DEFAULT_HF_LILGOOSE777_NE_EN_AUDIO_QUALITY)
    parser.add_argument("--hf-lilgoose777-ne-en-listening-labels", type=Path, default=DEFAULT_HF_LILGOOSE777_NE_EN_LISTENING_LABELS)
    parser.add_argument("--hf-maharjanabeeral-audio-audit", type=Path, default=DEFAULT_HF_MAHARJANABEERAL_AUDIO_AUDIT)
    parser.add_argument("--hf-maharjanabeeral-cluster-uniqueness", type=Path, default=DEFAULT_HF_MAHARJANABEERAL_CLUSTER_UNIQUENESS)
    parser.add_argument("--hf-maharjanabeeral-cross-pcm", type=Path, default=DEFAULT_HF_MAHARJANABEERAL_CROSS_PCM)
    parser.add_argument("--hf-maharjanabeeral-source-provenance", type=Path, default=DEFAULT_HF_MAHARJANABEERAL_SOURCE_PROVENANCE)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    snapshot = read_json(args.snapshot)
    gap_queue = read_json(args.gap_queue)
    candidate_pool = read_json(args.candidate_pool)
    indic = read_json(args.indic_readiness)
    hf_license = read_json(args.hf_fallback_license)
    hf_biplov = read_json(args.hf_biplov_tts_streamable)
    hf_bibek = read_json(args.hf_bibek_number_speech)
    hf_shunyalabs = read_json(args.hf_shunyalabs_nepali_speech)
    hf_pujanpaudel = read_json(args.hf_pujanpaudel_nepali_speech)
    hf_bijay13 = read_json(args.hf_bijay13_podcast_code_switch)
    hf_amitpant7 = read_json(args.hf_amitpant7_nepali_speech)
    hf_kshitiz = read_json(args.hf_kshitiz_nepali_asr_data)
    hf_lilgoose777 = read_json(args.hf_lilgoose777_source_provenance)
    hf_lilgoose777_audio_quality = read_json(args.hf_lilgoose777_audio_quality)
    hf_lilgoose777_listening_labels = read_json(args.hf_lilgoose777_listening_labels)
    hf_lilgoose777_ne_en_full = read_json(args.hf_lilgoose777_ne_en_full_audio)
    hf_lilgoose777_ne_en = read_json(args.hf_lilgoose777_ne_en_source_provenance)
    hf_lilgoose777_ne_en_audio_quality = read_json(args.hf_lilgoose777_ne_en_audio_quality)
    hf_lilgoose777_ne_en_listening_labels = read_json(args.hf_lilgoose777_ne_en_listening_labels)
    hf_maharjanabeeral = read_json(args.hf_maharjanabeeral_audio_audit)
    hf_maharjanabeeral_unique = read_json(args.hf_maharjanabeeral_cluster_uniqueness)
    hf_maharjanabeeral_cross_pcm = read_json(args.hf_maharjanabeeral_cross_pcm)
    hf_maharjanabeeral_source = read_json(args.hf_maharjanabeeral_source_provenance)

    gap_rows = {row["item"]: row for row in gap_queue["rows"]}
    candidate_rows = {row["pool"]: row for row in candidate_pool["pools"]}
    indic_gate_state = {gate["gate"]: gate["state"] for gate in indic["gates"]}
    indic_blocking_holes = [gate["hole"] for gate in indic["gates"] if gate["state"] == "blocking" and gate["hole"]]

    rows: list[dict[str, Any]] = [
        {
            "rank": 0,
            "item": "accepted_clean_base_now",
            "class": "accepted_clean_base",
            "status": "accepted_for_training_base",
            "hours": snapshot["accepted_clean_hours_now"],
            "rows": "",
            "counted_now_hours": snapshot["accepted_clean_hours_now"],
            "counted_final_tts_base_hours": 0.0,
            "can_close_post_silver_gap": "",
            "blocking_gates": [],
            "primary_hole": "",
            "next_action": "None for accounting; preserve accepted marker and manifest audit.",
            "evidence": str(args.snapshot),
        },
        {
            "rank": 1,
            "item": "promote_audio_unique_tts_silver",
            "class": "staged_audio_unique_tts_silver",
            "status": gap_rows["promote_audio_unique_tts_silver"]["status"],
            "hours": snapshot["staged_audio_unique_tts_silver_hours"],
            "rows": snapshot["staged_audio_unique_tts_silver_rows"],
            "counted_now_hours": 0.0,
            "counted_final_tts_base_hours": snapshot["final_tts_base_ready_hours"],
            "can_close_post_silver_gap": "n/a_first_gate",
            "blocking_gates": ["human_listening_labels", "final_promotion_closure", "acceptance_decision"],
            "primary_hole": "640/640 final acceptance labels (480 base + 160 QC-risk) plus explicit final promotion/acceptance decision",
            "next_action": "Finish the indexed listening packs, sync labels, then decide whether to promote the ready audio-unique prefinal package into clean-base accounting.",
            "evidence": gap_rows["promote_audio_unique_tts_silver"]["evidence"],
        },
        {
            "rank": 2,
            "item": "candidate_after_listening_combined",
            "class": "guarded_youtube_candidate",
            "status": gap_rows["candidate_after_listening_combined"]["status"],
            "hours": gap_rows["candidate_after_listening_combined"]["potential_hours"],
            "rows": candidate_rows["candidate_after_listening_combined"]["rows_or_videos"],
            "counted_now_hours": 0.0,
            "counted_final_tts_base_hours": 0.0,
            "can_close_post_silver_gap": gap_rows["candidate_after_listening_combined"]["can_close_remaining_gap_after_audio_unique_silver"],
            "blocking_gates": ["explicit_approval", "full_cleaning_run", "dedupe", "listening", "handoff"],
            "primary_hole": gap_rows["candidate_after_listening_combined"]["primary_missing_gate"],
            "next_action": gap_rows["candidate_after_listening_combined"]["next_action"],
            "evidence": gap_rows["candidate_after_listening_combined"]["evidence"],
        },
        {
            "rank": 3,
            "item": "AI4Bharat_IndicVoices_R_Nepali",
            "class": "public_hf_gated_tts_corpus",
            "status": indic["status"],
            "hours": indic["candidate_hours"],
            "rows": indic["candidate_rows"],
            "counted_now_hours": indic["counted_clean_hours"],
            "counted_final_tts_base_hours": 0.0,
            "can_close_post_silver_gap": indic["can_close_gap_after_audio_unique_silver"],
            "blocking_gates": indic["blocking_gates"],
            "primary_hole": "; ".join(indic_blocking_holes),
            "next_action": gap_rows["AI4Bharat_IndicVoices_R_Nepali"]["next_action"],
            "evidence": str(args.indic_readiness),
            "gate_state": indic_gate_state,
        },
        {
            "rank": 4,
            "item": "hf_bijay13_podcast_code_switch",
            "class": "public_hf_podcast_code_switch_candidate",
            "status": hf_bijay13["status"],
            "hours": hf_bijay13["effective_candidate_hours"],
            "rows": hf_bijay13["source_video_text_overlap_audit"]["locally_fresh_after_video_or_text_overlap_rows"],
            "counted_now_hours": hf_bijay13["counted_clean_hours"],
            "counted_final_tts_base_hours": 0.0,
            "can_close_post_silver_gap": False,
            "blocking_gates": hf_bijay13["blocking_gates"],
            "primary_hole": "; ".join(hf_bijay13["known_holes"]),
            "next_action": "Resolve missing license/source provenance, then label the random and QC-risk packs before any packaging or clean-base count.",
            "evidence": str(args.hf_bijay13_podcast_code_switch),
            "raw_duration_hours": hf_bijay13["duration_hours"],
            "local_video_text_overlap_hours": round(
                hf_bijay13["duration_hours"] - hf_bijay13["effective_candidate_hours"],
                6,
            ),
            "effective_candidate_basis": hf_bijay13["effective_candidate_basis"],
            "full_materialized_rows": hf_bijay13["k2_full_materialization"].get("rows_written", 0),
            "full_materialized_hours": hf_bijay13["k2_full_materialization"].get("duration_hours", 0),
            "full_unique_audio_rows": hf_bijay13["k2_full_internal_dedupe"].get("unique_audio_sha256", 0),
            "full_unique_audio_hours": hf_bijay13["k2_full_internal_dedupe"].get("unique_audio_duration_hours", 0),
            "full_text_duplicate_surplus_rows": hf_bijay13["k2_full_internal_dedupe"].get("exact_text_duplicate_surplus_rows", 0),
            "cross_corpus_pcm_status": hf_bijay13["k2_cross_corpus_pcm_dedupe"].get("status", ""),
            "cross_corpus_pcm_reference_rows": hf_bijay13["k2_cross_corpus_pcm_dedupe"].get("reference_rows", 0),
            "cross_corpus_pcm_overlap_rows": hf_bijay13["k2_cross_corpus_pcm_dedupe"].get("overlap_rows", 0),
            "audio_quality_status": hf_bijay13["k2_audio_quality"].get("status", ""),
            "audio_quality_audited_rows": hf_bijay13["k2_audio_quality"].get("overall", {}).get("audited_rows", 0),
            "audio_quality_risk_rows": hf_bijay13["k2_audio_quality"].get("overall", {}).get("risk_rows", 0),
            "audio_quality_risk_hours": hf_bijay13["k2_audio_quality"].get("overall", {}).get("risk_hours", 0),
            "audio_quality_clipping_risk_rows": hf_bijay13["k2_audio_quality"].get("overall", {}).get("clipping_risk_rows", 0),
            "audio_quality_very_loud_rows": hf_bijay13["k2_audio_quality"].get("overall", {}).get("very_loud_rows", 0),
            "audio_quality_high_near_silence_rows": hf_bijay13["k2_audio_quality"].get("overall", {}).get("high_near_silence_rows", 0),
            "listening_pack_status": hf_bijay13["listening_pack"].get("status", ""),
            "listening_pack_rows": hf_bijay13["listening_pack"].get("sample_rows", 0),
            "listening_pack_missing_audio_files": hf_bijay13["listening_pack"].get("missing_audio_files", 0),
            "listening_unlabeled_rows": hf_bijay13["listening_labels"].get("unlabeled_rows", 0),
            "qc_risk_pack_status": hf_bijay13["qc_risk_pack"].get("status", ""),
            "qc_risk_pack_rows": hf_bijay13["qc_risk_pack"].get("sample_rows", 0),
            "qc_risk_pack_missing_audio_files": hf_bijay13["qc_risk_pack"].get("missing_audio_files", 0),
            "qc_risk_unlabeled_rows": hf_bijay13["qc_risk_labels"].get("unlabeled_rows", 0),
        },
        {
            "rank": 5,
            "item": "hf_amitpant7_nepali_speech_to_text",
            "class": "public_hf_nonadditive_sample_candidate",
            "status": hf_amitpant7["status"],
            "hours": hf_amitpant7["effective_candidate_hours"],
            "rows": hf_amitpant7["effective_candidate_rows"],
            "counted_now_hours": hf_amitpant7["counted_clean_hours"],
            "counted_final_tts_base_hours": 0.0,
            "can_close_post_silver_gap": False,
            "blocking_gates": hf_amitpant7["blocking_gates"],
            "primary_hole": "; ".join(hf_amitpant7["known_holes"]),
            "next_action": "Treat as documented non-additive unless the 6-row remainder is specifically needed; license/source, QC, listening, and packaging remain open.",
            "evidence": str(args.hf_amitpant7_nepali_speech),
            "raw_duration_hours": hf_amitpant7["duration_hours"],
            "full_unique_audio_hours": hf_amitpant7["effective_unique_audio_hours"],
            "text_overlap_hours": hf_amitpant7["k2_text_overlap"]["local_catalog_exact_text_overlap_hours"],
            "text_overlap_rows": hf_amitpant7["k2_text_overlap"]["local_catalog_exact_text_overlap_rows"],
            "cross_corpus_pcm_status": hf_amitpant7["k2_cross_corpus_pcm_dedupe"].get("status", ""),
            "cross_corpus_pcm_overlap_rows": hf_amitpant7["k2_cross_corpus_pcm_dedupe"].get("overlap_rows", 0),
            "audio_quality_status": hf_amitpant7["k2_audio_quality"].get("status", ""),
            "audio_quality_risk_rows": hf_amitpant7["k2_audio_quality"].get("overall", {}).get("risk_rows", 0),
            "audio_quality_risk_hours": hf_amitpant7["k2_audio_quality"].get("overall", {}).get("risk_hours", 0),
            "audio_quality_sample_rate_bad_rows": hf_amitpant7["k2_audio_quality"].get("overall", {}).get("sample_rate_bad_rows", 0),
            "audio_quality_high_near_silence_rows": hf_amitpant7["k2_audio_quality"].get("overall", {}).get("high_near_silence_rows", 0),
            "listening_pack_status": hf_amitpant7["listening_pack"].get("status", ""),
            "listening_pack_rows": hf_amitpant7["listening_pack"].get("sample_rows", 0),
            "listening_unlabeled_rows": hf_amitpant7["listening_labels"].get("unlabeled_rows", 0),
            "qc_risk_pack_status": hf_amitpant7["qc_risk_pack"].get("status", ""),
            "qc_risk_pack_rows": hf_amitpant7["qc_risk_pack"].get("sample_rows", 0),
            "qc_risk_unlabeled_rows": hf_amitpant7["qc_risk_labels"].get("unlabeled_rows", 0),
        },
        {
            "rank": 6,
            "item": "hf_kshitiz_nepali_asr_data",
            "class": "public_hf_nonadditive_sample_candidate",
            "status": hf_kshitiz["status"],
            "hours": hf_kshitiz["effective_candidate_hours"],
            "rows": hf_kshitiz["effective_candidate_rows"],
            "counted_now_hours": hf_kshitiz["counted_clean_hours"],
            "counted_final_tts_base_hours": 0.0,
            "can_close_post_silver_gap": False,
            "blocking_gates": hf_kshitiz["blocking_gates"],
            "primary_hole": "; ".join(hf_kshitiz["known_holes"]),
            "next_action": "Do not use for gap closure; full exact text overlap leaves zero additive rows.",
            "evidence": str(args.hf_kshitiz_nepali_asr_data),
            "raw_duration_hours": hf_kshitiz["duration_hours"],
            "full_unique_audio_hours": hf_kshitiz["effective_unique_audio_hours"],
            "text_overlap_hours": hf_kshitiz["k2_text_overlap"]["local_catalog_exact_text_overlap_hours"],
            "text_overlap_rows": hf_kshitiz["k2_text_overlap"]["local_catalog_exact_text_overlap_rows"],
            "cross_corpus_pcm_status": hf_kshitiz["k2_cross_corpus_pcm_dedupe"].get("status", ""),
            "cross_corpus_pcm_overlap_rows": hf_kshitiz["k2_cross_corpus_pcm_dedupe"].get("overlap_rows", 0),
            "audio_quality_status": hf_kshitiz["k2_audio_quality"].get("status", ""),
            "audio_quality_risk_rows": hf_kshitiz["k2_audio_quality"].get("overall", {}).get("risk_rows", 0),
            "audio_quality_risk_hours": hf_kshitiz["k2_audio_quality"].get("overall", {}).get("risk_hours", 0),
            "audio_quality_sample_rate_bad_rows": hf_kshitiz["k2_audio_quality"].get("overall", {}).get("sample_rate_bad_rows", 0),
            "audio_quality_high_near_silence_rows": hf_kshitiz["k2_audio_quality"].get("overall", {}).get("high_near_silence_rows", 0),
            "listening_pack_status": hf_kshitiz["listening_pack"].get("status", ""),
            "listening_pack_rows": hf_kshitiz["listening_pack"].get("sample_rows", 0),
            "listening_unlabeled_rows": hf_kshitiz["listening_labels"].get("unlabeled_rows", 0),
            "qc_risk_pack_status": hf_kshitiz["qc_risk_pack"].get("status", ""),
            "qc_risk_pack_rows": hf_kshitiz["qc_risk_pack"].get("sample_rows", 0),
            "qc_risk_unlabeled_rows": hf_kshitiz["qc_risk_labels"].get("unlabeled_rows", 0),
        },
        {
            "rank": 7,
            "item": "hf_lilgoose777_nepali_speech_english_translation_shuffle",
            "class": "public_hf_cc_by_full_audio_candidate",
            "status": hf_lilgoose777["provenance_status"],
            "hours": hf_lilgoose777["audited_audio_hours"],
            "rows": hf_lilgoose777["audited_audio_rows"],
            "counted_now_hours": hf_lilgoose777["counted_clean_hours"],
            "counted_final_tts_base_hours": 0.0,
            "can_close_post_silver_gap": False,
            "blocking_gates": hf_lilgoose777["blocking_gates"],
            "primary_hole": "; ".join(hf_lilgoose777["known_holes"]),
            "next_action": "Decide whether the CC-BY HF card is sufficient for upstream audio rights, then label the existing 160-row pack and package only if accepted.",
            "evidence": str(args.hf_lilgoose777_source_provenance),
            "license_tag": hf_lilgoose777["license_tag"],
            "card_license": hf_lilgoose777["card_license"],
            "full_row_coverage": hf_lilgoose777["full_row_coverage"],
            "cross_corpus_pcm_status": hf_lilgoose777["cross_pcm_status"],
            "audio_quality_audited_rows": hf_lilgoose777_audio_quality["audited_rows"],
            "audio_quality_risk_rows": hf_lilgoose777_audio_quality["risk_rows"],
            "audio_quality_risk_hours": hf_lilgoose777_audio_quality["risk_hours"],
            "audio_quality_risk_row_pct": hf_lilgoose777_audio_quality["risk_row_pct"],
            "audio_quality_risk_flag_counts": hf_lilgoose777_audio_quality["risk_flag_counts"],
            "internal_exact_pcm_duplicate_surplus_rows": hf_lilgoose777_audio_quality["internal_exact_pcm_duplicate_surplus_rows"],
            "listening_pack_status": hf_lilgoose777["listening_pack_status"],
            "listening_pack_rows": hf_lilgoose777["listening_pack_rows"],
            "listening_unlabeled_rows": hf_lilgoose777_listening_labels["unlabeled_rows"],
            "readme_has_named_upstream_source": hf_lilgoose777["readme_has_named_upstream_source"],
            "readme_has_attribution_detail": hf_lilgoose777["readme_has_attribution_detail"],
            "readme_has_consent_or_rights_detail": hf_lilgoose777["readme_has_consent_or_rights_detail"],
        },
        {
            "rank": 8,
            "item": "hf_lilgoose777_nepali_english_speech_data",
            "class": "public_hf_cc_by_full_audio_candidate",
            "status": hf_lilgoose777_ne_en["provenance_status"],
            "hours": hf_lilgoose777_ne_en_full["estimated_locally_fresh_after_text_overlap_hours"],
            "rows": hf_lilgoose777_ne_en_full["repo_summaries"][0]["sample_rows"]
            - hf_lilgoose777_ne_en_full["repo_summaries"][0]["local_catalog_text_overlap_sample_rows"],
            "counted_now_hours": hf_lilgoose777_ne_en["counted_clean_hours"],
            "counted_final_tts_base_hours": 0.0,
            "can_close_post_silver_gap": False,
            "blocking_gates": hf_lilgoose777_ne_en["blocking_gates"],
            "primary_hole": "; ".join(hf_lilgoose777_ne_en["known_holes"]),
            "next_action": "Treat as a small compatible-license remainder; source policy and all listening labels remain open before packaging.",
            "evidence": str(args.hf_lilgoose777_ne_en_source_provenance),
            "raw_duration_hours": hf_lilgoose777_ne_en["audited_audio_hours"],
            "raw_rows": hf_lilgoose777_ne_en["audited_audio_rows"],
            "text_overlap_rows": hf_lilgoose777_ne_en_full["repo_summaries"][0]["local_catalog_text_overlap_sample_rows"],
            "text_overlap_hours": round(
                hf_lilgoose777_ne_en["audited_audio_hours"]
                - hf_lilgoose777_ne_en_full["estimated_locally_fresh_after_text_overlap_hours"],
                6,
            ),
            "license_tag": hf_lilgoose777_ne_en["license_tag"],
            "card_license": hf_lilgoose777_ne_en["card_license"],
            "full_row_coverage": hf_lilgoose777_ne_en["full_row_coverage"],
            "cross_corpus_pcm_status": hf_lilgoose777_ne_en["cross_pcm_status"],
            "audio_quality_audited_rows": hf_lilgoose777_ne_en_audio_quality["audited_rows"],
            "audio_quality_risk_rows": hf_lilgoose777_ne_en_audio_quality["risk_rows"],
            "audio_quality_risk_hours": hf_lilgoose777_ne_en_audio_quality["risk_hours"],
            "audio_quality_risk_row_pct": hf_lilgoose777_ne_en_audio_quality["risk_row_pct"],
            "audio_quality_risk_flag_counts": hf_lilgoose777_ne_en_audio_quality["risk_flag_counts"],
            "internal_exact_pcm_duplicate_surplus_rows": hf_lilgoose777_ne_en_audio_quality["internal_exact_pcm_duplicate_surplus_rows"],
            "listening_pack_status": hf_lilgoose777_ne_en["listening_pack_status"],
            "listening_pack_rows": hf_lilgoose777_ne_en["listening_pack_rows"],
            "listening_unlabeled_rows": hf_lilgoose777_ne_en_listening_labels["unlabeled_rows"],
            "readme_has_named_upstream_source": hf_lilgoose777_ne_en["readme_has_named_upstream_source"],
            "readme_has_attribution_detail": hf_lilgoose777_ne_en["readme_has_attribution_detail"],
            "readme_has_consent_or_rights_detail": hf_lilgoose777_ne_en["readme_has_consent_or_rights_detail"],
        },
        {
            "rank": 9,
            "item": "hf_maharjanabeeral_nepali_asr_cluster",
            "class": "public_hf_duplicate_cluster_candidate",
            "status": hf_maharjanabeeral_source["status"],
            "hours": hf_maharjanabeeral_unique["unique_pcm_fresh_after_text_overlap_hours_first_seen"],
            "rows": hf_maharjanabeeral_unique["unique_pcm_fresh_after_text_overlap_hashes"],
            "counted_now_hours": hf_maharjanabeeral_unique["counted_clean_hours"],
            "counted_final_tts_base_hours": 0.0,
            "can_close_post_silver_gap": False,
            "blocking_gates": hf_maharjanabeeral_source["blocking_gates"],
            "primary_hole": "; ".join(hf_maharjanabeeral_source["known_holes"]),
            "next_action": "Do not use the raw 6.1h figure; if this small remainder matters, resolve source/license policy, build listening labels, and package the 0.61h unique-fresh ceiling.",
            "evidence": str(args.hf_maharjanabeeral_source_provenance),
            "raw_duration_hours": hf_maharjanabeeral_unique["raw_duration_hours"],
            "raw_rows": hf_maharjanabeeral_unique["raw_rows"],
            "row_level_fresh_after_text_overlap_hours": hf_maharjanabeeral_unique["row_level_fresh_after_text_overlap_hours"],
            "row_level_fresh_after_text_overlap_rows": hf_maharjanabeeral_unique["row_level_fresh_after_text_overlap_rows"],
            "local_catalog_text_overlap_hours": hf_maharjanabeeral_unique["local_catalog_text_overlap_hours"],
            "local_catalog_text_overlap_rows": hf_maharjanabeeral_unique["local_catalog_text_overlap_rows"],
            "unique_pcm_hashes_cluster": hf_maharjanabeeral_unique["unique_pcm_hashes_cluster"],
            "unique_pcm_duration_hours_cluster_first_seen": hf_maharjanabeeral_unique["unique_pcm_duration_hours_cluster_first_seen"],
            "unique_text_hashes_cluster": hf_maharjanabeeral_unique["unique_text_hashes_cluster"],
            "repo_count": hf_maharjanabeeral["repo_count"],
            "repo_pair_overlaps": hf_maharjanabeeral_unique["repo_pair_overlaps"],
            "cross_corpus_pcm_status": hf_maharjanabeeral_cross_pcm["status"],
            "cross_corpus_pcm_reference_rows": hf_maharjanabeeral_cross_pcm["reference_rows"],
            "cross_corpus_pcm_reference_fingerprinted_rows": hf_maharjanabeeral_cross_pcm["reference_fingerprinted_rows"],
            "cross_corpus_pcm_overlap_rows": hf_maharjanabeeral_cross_pcm["overlap_rows"],
            "cross_corpus_pcm_overlap_hf_rows": hf_maharjanabeeral_cross_pcm["overlap_hf_rows"],
            "license_evidence_counts": hf_maharjanabeeral_source["license_evidence_counts"],
            "provenance_status_counts": hf_maharjanabeeral_source["provenance_status_counts"],
            "source_readme_named_source_any": any(row["readme_has_named_upstream_source"] for row in hf_maharjanabeeral_source["repos"]),
        },
        {
            "rank": 10,
            "item": "hf_public_fallback_after_license_policy",
            "class": "public_hf_fallback_estimate",
            "status": hf_license["status"],
            "hours": hf_license["countable_after_license_policy_hours"],
            "rows": "",
            "counted_now_hours": hf_license["counted_clean_hours"],
            "counted_final_tts_base_hours": 0.0,
            "can_close_post_silver_gap": hf_license["can_cover_post_silver_gap_after_license_policy"],
            "blocking_gates": hf_license["blocking_gates"],
            "primary_hole": "; ".join(hf_license["known_holes"]),
            "next_action": "Resolve source/audio rights, then run full materialization, exact PCM/text dedupe, listening, and packaging.",
            "evidence": str(args.hf_fallback_license),
            "estimated_combined_fresh_hours": hf_license["estimated_combined_fresh_hours"],
            "license_missing_hours": hf_license["missing_license_fresh_hours"],
            "license_policy_review_hours": hf_license["policy_review_required_license_tag_fresh_hours"],
            "gap_after_license_policy_hours": hf_license["gap_after_license_policy_hours"],
        },
        {
            "rank": 11,
            "item": "hf_biplov_nepali_tts_streamable",
            "class": "public_hf_tts_sample_candidate",
            "status": hf_biplov["status"],
            "hours": hf_biplov["effective_unique_audio_hours"],
            "rows": hf_biplov["metadata_rows"],
            "counted_now_hours": hf_biplov["counted_clean_hours"],
            "counted_final_tts_base_hours": 0.0,
            "can_close_post_silver_gap": False,
            "blocking_gates": hf_biplov["blocking_gates"],
            "primary_hole": "; ".join(hf_biplov["known_holes"]),
            "next_action": "Resolve license/source policy, then full materialization, cross-corpus dedupe, listening, and packaging before any clean-base count.",
            "evidence": str(args.hf_biplov_tts_streamable),
            "estimated_raw_hours": hf_biplov["estimated_duration_hours"],
            "estimated_text_fresh_hours": hf_biplov["estimated_locally_fresh_after_text_overlap_hours"],
            "sample_estimated_unique_after_text_audio_hours": hf_biplov["sample_internal_dedupe_adjusted"]["estimated_unique_after_text_audio_hours"],
            "effective_unique_audio_basis": hf_biplov["effective_unique_audio_basis"],
            "full_materialized_hours": hf_biplov["k2_full_materialization"].get("duration_hours", 0),
            "full_materialized_rows": hf_biplov["k2_full_materialization"].get("rows_written", 0),
            "full_unique_audio_rows": hf_biplov["effective_unique_audio_rows"],
            "sample_duplicate_surplus_rows": hf_biplov["sample_internal_dedupe_adjusted"]["sample_duplicate_surplus_rows"],
            "full_duplicate_surplus_rows": hf_biplov["k2_full_internal_dedupe"].get("exact_audio_duplicate_surplus_rows", 0),
            "cross_corpus_pcm_status": hf_biplov["k2_cross_corpus_pcm_dedupe"].get("status", ""),
            "cross_corpus_pcm_reference_rows": hf_biplov["k2_cross_corpus_pcm_dedupe"].get("reference_rows", 0),
            "cross_corpus_pcm_overlap_rows": hf_biplov["k2_cross_corpus_pcm_dedupe"].get("overlap_rows", 0),
            "listening_pack_status": hf_biplov["listening_pack"].get("status", ""),
            "listening_pack_rows": hf_biplov["listening_pack"].get("sample_rows", 0),
            "listening_pack_missing_audio_files": hf_biplov["listening_pack"].get("missing_audio_files", 0),
            "listening_unlabeled_rows": hf_biplov["listening_labels"].get("unlabeled_rows", 0),
            "listening_review_html": hf_biplov["listening_pack"].get("review_html", ""),
        },
        {
            "rank": 12,
            "item": "hf_shunyalabs_nepali_speech_dataset",
            "class": "public_hf_sample_candidate",
            "status": hf_shunyalabs["status"],
            "hours": hf_shunyalabs["effective_candidate_hours"],
            "rows": hf_shunyalabs["metadata_rows"],
            "counted_now_hours": hf_shunyalabs["counted_clean_hours"],
            "counted_final_tts_base_hours": 0.0,
            "can_close_post_silver_gap": hf_shunyalabs["effective_candidate_hours"] >= snapshot["gap_after_accepting_audio_unique_silver_hours"],
            "blocking_gates": hf_shunyalabs["blocking_gates"],
            "primary_hole": "; ".join(hf_shunyalabs["known_holes"]),
            "next_action": "Resolve license/source provenance first; if acceptable, full-materialize on k2, run exact cross-corpus dedupe, build listening pack, then package before counting.",
            "evidence": str(args.hf_shunyalabs_nepali_speech),
            "effective_candidate_basis": hf_shunyalabs["effective_candidate_basis"],
            "sample_rows": hf_shunyalabs["sample_rows"],
            "sample_duplicate_surplus_rows": hf_shunyalabs["sample_internal_dedupe_adjusted"]["sample_duplicate_surplus_rows"],
            "sample_missing_audio_rows": hf_shunyalabs["sample_missing_audio_rows"],
            "sample_decode_error_rows": hf_shunyalabs["sample_decode_error_rows"],
            "full_materialized_hours": hf_shunyalabs["k2_full_materialization"].get("duration_hours", 0),
            "full_materialized_rows": hf_shunyalabs["k2_full_materialization"].get("rows_written", 0),
            "full_unique_audio_rows": hf_shunyalabs["k2_full_internal_dedupe"].get("unique_audio_sha256", 0),
            "full_duplicate_surplus_rows": hf_shunyalabs["k2_full_internal_dedupe"].get("exact_audio_duplicate_surplus_rows", 0),
            "full_unique_text_rows": hf_shunyalabs["k2_full_internal_dedupe"].get("unique_text_sha1", 0),
            "full_text_duplicate_surplus_rows": hf_shunyalabs["k2_full_internal_dedupe"].get("exact_text_duplicate_surplus_rows", 0),
            "cross_corpus_pcm_status": hf_shunyalabs["k2_cross_corpus_pcm_dedupe"].get("status", ""),
            "cross_corpus_pcm_reference_rows": hf_shunyalabs["k2_cross_corpus_pcm_dedupe"].get("reference_rows", 0),
            "cross_corpus_pcm_overlap_rows": hf_shunyalabs["k2_cross_corpus_pcm_dedupe"].get("overlap_rows", 0),
            "audio_quality_status": hf_shunyalabs["k2_audio_quality"].get("status", ""),
            "audio_quality_audited_rows": hf_shunyalabs["k2_audio_quality"].get("overall", {}).get("audited_rows", 0),
            "audio_quality_risk_rows": hf_shunyalabs["k2_audio_quality"].get("overall", {}).get("risk_rows", 0),
            "audio_quality_risk_hours": hf_shunyalabs["k2_audio_quality"].get("overall", {}).get("risk_hours", 0),
            "audio_quality_very_quiet_rows": hf_shunyalabs["k2_audio_quality"].get("overall", {}).get("very_quiet_rows", 0),
            "audio_quality_high_near_silence_rows": hf_shunyalabs["k2_audio_quality"].get("overall", {}).get("high_near_silence_rows", 0),
            "audio_quality_clipping_risk_rows": hf_shunyalabs["k2_audio_quality"].get("overall", {}).get("clipping_risk_rows", 0),
            "listening_pack_status": hf_shunyalabs["listening_pack"].get("status", ""),
            "listening_pack_rows": hf_shunyalabs["listening_pack"].get("sample_rows", 0),
            "listening_pack_missing_audio_files": hf_shunyalabs["listening_pack"].get("missing_audio_files", 0),
            "listening_unlabeled_rows": hf_shunyalabs["listening_labels"].get("unlabeled_rows", 0),
            "listening_review_html": hf_shunyalabs["listening_pack"].get("review_html", ""),
            "qc_risk_pack_status": hf_shunyalabs["qc_risk_pack"].get("status", ""),
            "qc_risk_pack_rows": hf_shunyalabs["qc_risk_pack"].get("sample_rows", 0),
            "qc_risk_pack_missing_audio_files": hf_shunyalabs["qc_risk_pack"].get("missing_audio_files", 0),
            "qc_risk_unlabeled_rows": hf_shunyalabs["qc_risk_labels"].get("unlabeled_rows", 0),
            "qc_risk_review_html": hf_shunyalabs["qc_risk_pack"].get("review_html", ""),
        },
        {
            "rank": 13,
            "item": "hf_pujanpaudel_nepali_speech_to_text",
            "class": "public_hf_nonadditive_sample_candidate",
            "status": hf_pujanpaudel["status"],
            "hours": hf_pujanpaudel["effective_candidate_hours"],
            "rows": hf_pujanpaudel["k2_full_materialization"].get("rows_written", 0),
            "counted_now_hours": hf_pujanpaudel["counted_clean_hours"],
            "counted_final_tts_base_hours": 0.0,
            "can_close_post_silver_gap": False,
            "blocking_gates": hf_pujanpaudel["blocking_gates"],
            "primary_hole": "; ".join(hf_pujanpaudel["known_holes"]),
            "next_action": "Do not treat raw 22h as additive to Shunyalabs; resolve license/source policy and QC/listening only if the 7.55h fresh remainder is worth packaging.",
            "evidence": str(args.hf_pujanpaudel_nepali_speech),
            "effective_candidate_basis": hf_pujanpaudel["effective_candidate_basis"],
            "full_unique_audio_hours": hf_pujanpaudel["effective_unique_audio_hours"],
            "additive_after_shunyalabs_hours": hf_pujanpaudel["effective_candidate_hours"],
            "shunyalabs_overlap_hours": hf_pujanpaudel["shunyalabs_direct_overlap"]["audio_or_text_overlap_hours"],
            "cross_corpus_pcm_status": hf_pujanpaudel["k2_cross_corpus_pcm_dedupe"].get("status", ""),
            "cross_corpus_pcm_reference_rows": hf_pujanpaudel["k2_cross_corpus_pcm_dedupe"].get("reference_rows", 0),
            "cross_corpus_pcm_overlap_rows": hf_pujanpaudel["k2_cross_corpus_pcm_dedupe"].get("overlap_rows", 0),
            "audio_quality_status": hf_pujanpaudel["k2_audio_quality"].get("status", ""),
            "audio_quality_audited_rows": hf_pujanpaudel["k2_audio_quality"].get("overall", {}).get("audited_rows", 0),
            "audio_quality_risk_rows": hf_pujanpaudel["k2_audio_quality"].get("overall", {}).get("risk_rows", 0),
            "audio_quality_risk_hours": hf_pujanpaudel["k2_audio_quality"].get("overall", {}).get("risk_hours", 0),
            "full_text_duplicate_surplus_rows": hf_pujanpaudel["k2_full_internal_dedupe"].get("exact_text_duplicate_surplus_rows", 0),
        },
        {
            "rank": 14,
            "item": "hf_bibek_nepali_number_speech",
            "class": "public_hf_narrow_numeric_speech_candidate",
            "status": hf_bibek["status"],
            "hours": hf_bibek["estimated_locally_fresh_after_text_overlap_hours"],
            "rows": hf_bibek["metadata_rows"],
            "counted_now_hours": hf_bibek["counted_clean_hours"],
            "counted_final_tts_base_hours": 0.0,
            "can_close_post_silver_gap": False,
            "blocking_gates": hf_bibek["blocking_gates"],
            "primary_hole": "; ".join(hf_bibek["known_holes"]),
            "next_action": "Do not use as broad TTS-base hours unless domain policy explicitly accepts numeric-only speech; otherwise keep as separate narrow-domain material.",
            "evidence": str(args.hf_bibek_number_speech),
            "numeric_transcript_row_pct": hf_bibek["transcript_stats"]["numeric_transcript_row_pct"],
            "augmented_filename_row_pct": hf_bibek["transcript_stats"]["augmented_filename_row_pct"],
        },
    ]

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "target_hours": snapshot["target_hours"],
        "accepted_clean_hours_now": snapshot["accepted_clean_hours_now"],
        "final_tts_base_ready_hours": snapshot["final_tts_base_ready_hours"],
        "staged_audio_unique_tts_silver_hours": snapshot["staged_audio_unique_tts_silver_hours"],
        "projected_hours_after_accepting_audio_unique_silver": snapshot["projected_hours_after_accepting_audio_unique_silver"],
        "gap_after_accepting_audio_unique_silver_hours": snapshot["gap_after_accepting_audio_unique_silver_hours"],
        "rows": rows,
        "counting_rule": (
            "Only accepted_clean_base_now is counted today. Staged silver and candidates remain 0 final "
            "TTS-base hours until their listed blocking gates close and generated reports validate."
        ),
        "source_artifacts": {
            "snapshot": str(args.snapshot),
            "gap_queue": str(args.gap_queue),
            "candidate_pool": str(args.candidate_pool),
            "indic_readiness": str(args.indic_readiness),
            "hf_fallback_license": str(args.hf_fallback_license),
            "hf_biplov_tts_streamable": str(args.hf_biplov_tts_streamable),
            "hf_bibek_number_speech": str(args.hf_bibek_number_speech),
            "hf_shunyalabs_nepali_speech": str(args.hf_shunyalabs_nepali_speech),
            "hf_pujanpaudel_nepali_speech": str(args.hf_pujanpaudel_nepali_speech),
            "hf_bijay13_podcast_code_switch": str(args.hf_bijay13_podcast_code_switch),
            "hf_amitpant7_nepali_speech": str(args.hf_amitpant7_nepali_speech),
            "hf_kshitiz_nepali_asr_data": str(args.hf_kshitiz_nepali_asr_data),
            "hf_lilgoose777_source_provenance": str(args.hf_lilgoose777_source_provenance),
            "hf_lilgoose777_audio_quality": str(args.hf_lilgoose777_audio_quality),
            "hf_lilgoose777_listening_labels": str(args.hf_lilgoose777_listening_labels),
            "hf_lilgoose777_ne_en_full_audio": str(args.hf_lilgoose777_ne_en_full_audio),
            "hf_lilgoose777_ne_en_source_provenance": str(args.hf_lilgoose777_ne_en_source_provenance),
            "hf_lilgoose777_ne_en_audio_quality": str(args.hf_lilgoose777_ne_en_audio_quality),
            "hf_lilgoose777_ne_en_listening_labels": str(args.hf_lilgoose777_ne_en_listening_labels),
            "hf_maharjanabeeral_audio_audit": str(args.hf_maharjanabeeral_audio_audit),
            "hf_maharjanabeeral_cluster_uniqueness": str(args.hf_maharjanabeeral_cluster_uniqueness),
            "hf_maharjanabeeral_cross_pcm": str(args.hf_maharjanabeeral_cross_pcm),
            "hf_maharjanabeeral_source_provenance": str(args.hf_maharjanabeeral_source_provenance),
        },
    }

    md = [
        "# Clean audio candidate gate matrix",
        "",
        f"Generated: `{summary['generated_at']}`",
        "",
        f"Accepted clean now: **{summary['accepted_clean_hours_now']}h**. Final TTS-base ready: **{summary['final_tts_base_ready_hours']}h**. Audio-unique TTS silver staged: **{summary['staged_audio_unique_tts_silver_hours']}h**. Gap after accepting that silver: **{summary['gap_after_accepting_audio_unique_silver_hours']}h**.",
        "",
        *table(
            ["Rank", "Item", "Class", "Hours", "Counted now", "Can close post-silver gap", "Blocking gates", "Primary hole"],
            [
                [
                    row["rank"],
                    row["item"],
                    row["class"],
                    row["hours"],
                    row["counted_now_hours"],
                    row["can_close_post_silver_gap"],
                    ",".join(row["blocking_gates"]),
                    row["primary_hole"],
                ]
                for row in rows
            ],
        ),
        "",
        "Counting rule: " + summary["counting_rule"],
        "",
    ]

    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)


if __name__ == "__main__":
    main()
