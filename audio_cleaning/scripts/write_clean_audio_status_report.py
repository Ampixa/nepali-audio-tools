#!/usr/bin/env python3
"""Write a compact clean-audio status report from local catalog artifacts."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_LEDGER = ROOT / "catalog" / "clean_audio_1000h_ledger_20260612.tsv"
DEFAULT_HF_ACCEPTED_ASR = ROOT / "catalog" / "hf_accepted_asr_release_audit_20260613.json"
DEFAULT_TTS_ROLLUP = ROOT / "catalog" / "tts_silver_pair_rollup_20260613.json"
DEFAULT_ACCEPT_QUEUE = ROOT / "catalog" / "tts_final_acceptance_queue_20260613.json"
DEFAULT_CANDIDATE_POOL = ROOT / "catalog" / "tts_candidate_pool_rollup_20260613.json"
DEFAULT_PODCAST_EXTRA = ROOT / "catalog" / "podcast_extra_candidate_channels_20260613.tsv"
DEFAULT_HF_VISIBLE_SUMMARY = ROOT / "catalog" / "hf_visible_20260613" / "summary.json"
DEFAULT_HF_AUDIO_CANDIDATES = ROOT / "catalog" / "hf_visible_20260613" / "audio_dataset_candidates.tsv"
DEFAULT_PRIVATE_HF_CLEAN_SOURCE_READINESS = ROOT / "catalog" / "private_hf_clean_source_readiness_20260614.json"
DEFAULT_PRIVATE_HF_VISIBILITY_AUDIT = ROOT / "catalog" / "private_hf_visibility_audit_20260615.json"
DEFAULT_CLEAN_AUDIO_SOURCE_LEDGER = ROOT / "catalog" / "clean_audio_source_ledger_20260614.json"
DEFAULT_HF_NEPALI_AUDIO_LEADS = ROOT / "catalog" / "hf_nepali_audio_leads_20260614.json"
DEFAULT_HF_LEAD_COVERAGE = ROOT / "catalog" / "hf_lead_coverage_matrix_20260614.json"
DEFAULT_HF_MACHINE_CLEAN_CANDIDATE_SUMMARY = ROOT / "catalog" / "hf_machine_clean_candidate_summary_20260614.json"
DEFAULT_HF_MACHINE_CLEAN_UNIQUE_AUDIO_MANIFEST = ROOT / "catalog" / "hf_machine_clean_unique_audio_manifest_20260614.json"
DEFAULT_HF_MACHINE_CLEAN_CROSS_SOURCE_AUDIO_UNIQUE = ROOT / "catalog" / "hf_machine_clean_cross_source_audio_unique_20260614.json"
DEFAULT_HF_MACHINE_CLEAN_PROVENANCE_MATRIX = ROOT / "catalog" / "hf_machine_clean_provenance_matrix_20260614.json"
DEFAULT_HF_MACHINE_CLEAN_UNIQUE_AUDIO_REVIEW_PACK = ROOT / "catalog" / "hf_machine_clean_unique_audio_review_pack_20260614" / "review_pack_summary.json"
DEFAULT_HF_MACHINE_CLEAN_UNIQUE_AUDIO_REVIEW_UI = ROOT / "catalog" / "hf_machine_clean_unique_audio_review_pack_20260614" / "review_ui_summary.json"
DEFAULT_HF_MACHINE_CLEAN_UNIQUE_AUDIO_REVIEW_LABELS = ROOT / "catalog" / "hf_machine_clean_unique_audio_review_pack_20260614" / "listening_label_summary.json"
DEFAULT_HF_INFOBAY_ACCESS = ROOT / "catalog" / "hf_infobay_call_center_access_audit_20260614.json"
DEFAULT_HF_PODCAST_CODE_SWITCH_AUDIT = ROOT / "catalog" / "hf_bijay13_nepali_podcast_code_switch_audit_20260614.json"
DEFAULT_HF_BIJAY13_PODCAST_CODE_SWITCH = ROOT / "catalog" / "hf_bijay13_nepali_podcast_code_switch_candidate_full_20260614.json"
DEFAULT_SUSHANT_ACCOUNTING_AUDIT = ROOT / "catalog" / "sushant_accounting_audit_20260614.json"
DEFAULT_PRIVATE_HF_CLEAN_MANIFEST_ACCOUNTING = ROOT / "catalog" / "private_hf_clean_manifest_accounting_20260614.json"
DEFAULT_PRIVATE_HF_CLEAN_MANIFEST_METADATA_MIRROR = ROOT / "catalog" / "private_hf_clean_manifest_metadata_mirror_20260614.json"
DEFAULT_HF_SMALL_PARQUET_AUDIO_AUDIT = ROOT / "catalog" / "hf_small_parquet_audio_candidates_audit_20260614.json"
DEFAULT_HF_LARGE_PARQUET_AUDIO_SAMPLE = ROOT / "catalog" / "hf_large_parquet_audio_sample_audit_20260614.json"
DEFAULT_HF_LILGOOSE777_FULL_AUDIO = ROOT / "catalog" / "hf_lilgoose777_full_audio_audit_20260614.json"
DEFAULT_HF_LILGOOSE777_AUDIO_QUALITY = ROOT / "catalog" / "hf_lilgoose777_full_audio_quality_20260614.json"
DEFAULT_HF_LILGOOSE777_CROSS_PCM_DEDUPE = ROOT / "catalog" / "hf_lilgoose777_cross_corpus_pcm_dedupe_20260614.json"
DEFAULT_HF_LILGOOSE777_LISTENING_PACK = ROOT / "catalog" / "hf_lilgoose777_listening_pack_20260614" / "review_pack_summary.json"
DEFAULT_HF_LILGOOSE777_LISTENING_LABELS = ROOT / "catalog" / "hf_lilgoose777_listening_pack_20260614" / "listening_label_summary.json"
DEFAULT_HF_LILGOOSE777_SOURCE_PROVENANCE = ROOT / "catalog" / "hf_lilgoose777_source_provenance_20260614.json"
DEFAULT_HF_PUBLIC_FALLBACK_ADDITIVITY = ROOT / "catalog" / "hf_public_fallback_additivity_audit_20260614.json"
DEFAULT_HF_PUBLIC_FALLBACK_LICENSE = ROOT / "catalog" / "hf_public_fallback_license_provenance_20260614.json"
DEFAULT_HF_FIROJ_SCHEMA_PREFLIGHT = ROOT / "catalog" / "hf_firoj_nepali_asr_whisper_schema_preflight_20260614.json"
DEFAULT_HF_FIROJ_DURATION_SAMPLE = ROOT / "catalog" / "hf_firoj_nepali_asr_whisper_duration_sample_20260614.json"
DEFAULT_HF_FIROJ_SAMPLE_TEXT_OVERLAP = ROOT / "catalog" / "hf_firoj_nepali_asr_whisper_sample_text_overlap_20260614.json"
DEFAULT_HF_BIPLOV_TTS_STREAMABLE = ROOT / "catalog" / "hf_biplov_nepali_tts_streamable_candidate_audit_20260614.json"
DEFAULT_HF_BIBEK_NUMBER_SPEECH = ROOT / "catalog" / "hf_bibek_nepali_number_speech_candidate_audit_20260614.json"
DEFAULT_HF_SHUNYALABS_NEPALI_SPEECH = ROOT / "catalog" / "hf_shunyalabs_nepali_speech_dataset_candidate_audit_20260614.json"
DEFAULT_K2_LEGACY = ROOT / "catalog" / "k2_legacy_remote_inventory_rollup_20260613.json"
DEFAULT_YOUTUBE_PODCAST_OPPORTUNITY = ROOT / "catalog" / "youtube_podcast_opportunity_rollup_20260614.json"
DEFAULT_YOUTUBE_PODCAST_SOURCE_LEDGER = ROOT / "catalog" / "youtube_podcast_source_ledger_20260614.json"
DEFAULT_PATH = ROOT / "catalog" / "clean_audio_1000h_path_20260613.json"
DEFAULT_PUBLIC_LEADS = ROOT / "catalog" / "public_audio_source_leads_20260613.json"
DEFAULT_PUBLIC_OPPORTUNITY = ROOT / "catalog" / "public_candidate_opportunity_20260613.json"
DEFAULT_PUBLIC_HF_MIRRORS = ROOT / "catalog" / "public_hf_openslr_mirror_audit_20260613" / "summary.json"
DEFAULT_PUBLIC_HF_METADATA = ROOT / "catalog" / "public_hf_openslr_metadata_samples_20260613" / "summary.json"
DEFAULT_PUBLIC_HF_METADATA_DURATIONS = ROOT / "catalog" / "public_hf_openslr_metadata_duration_audit_20260613.json"
DEFAULT_OPENSLR54_PROXY_ALIGNMENT = ROOT / "catalog" / "openslr54_asr_audit_20260613" / "hf_proxy_alignment.json"
DEFAULT_OPENSLR54 = ROOT / "catalog" / "openslr54_asr_audit_20260613" / "summary.json"
DEFAULT_OPENSLR43 = ROOT / "catalog" / "openslr43_tts_audit_20260613" / "summary.json"
DEFAULT_OPENSLR43_OVERLAP = ROOT / "catalog" / "openslr43_tts_audit_20260613" / "k2_overlap_audit.json"
DEFAULT_OPENSLR43_LISTENING_PACK = ROOT / "catalog" / "openslr43_tts_audit_20260613" / "listening_review_pack_20260614" / "review_pack_summary.json"
DEFAULT_COMMON_VOICE = ROOT / "catalog" / "common_voice_nepali_audit_20260613.json"
DEFAULT_COMMON_VOICE_ACCESS = ROOT / "catalog" / "common_voice_nepali_download_access_20260614.json"
DEFAULT_GITHUB_AUDIO_INDEX = ROOT / "catalog" / "github_audio_index_audit_20260613" / "summary.json"
DEFAULT_GITHUB_AUDIO_OPPORTUNITY = ROOT / "catalog" / "github_audio_opportunity_rollup_20260614.json"
DEFAULT_GITHUB_LOCAL_TOOLING_SCORECARD = ROOT / "catalog" / "github_local_tooling_scorecard_20260615.json"
DEFAULT_AI4BHARAT = ROOT / "catalog" / "ai4bharat_speech_leads_audit_20260613.json"
DEFAULT_AI4BHARAT_INDICVOICES_DURATION = ROOT / "catalog" / "ai4bharat_indicvoices_r_nepali_duration_20260613.json"
DEFAULT_AI4BHARAT_RASA_DURATION = ROOT / "catalog" / "ai4bharat_rasa_nepali_duration_20260613.json"
DEFAULT_AI4BHARAT_INDICVOICES_AUDIO_PROBE = ROOT / "catalog" / "ai4bharat_indicvoices_r_audio_access_probe_20260613.json"
DEFAULT_K2_AI4BHARAT_INDICVOICES_PREFLIGHT = ROOT / "catalog" / "k2_ai4bharat_indicvoices_r_preflight_20260613.json"
DEFAULT_K2_AI4BHARAT_INDICVOICES_TEST_MATERIALIZATION = ROOT / "catalog" / "k2_ai4bharat_indicvoices_r_test_materialization_20260613.json"
DEFAULT_K2_AI4BHARAT_INDICVOICES_TRAIN_SHARD_MATERIALIZATION = ROOT / "catalog" / "k2_ai4bharat_indicvoices_r_train_shard0000_materialization_20260613.json"
DEFAULT_K2_AI4BHARAT_INDICVOICES_MATERIALIZATION_PROGRESS = ROOT / "catalog" / "k2_ai4bharat_indicvoices_r_materialization_progress_20260613.json"
DEFAULT_K2_AI4BHARAT_INDICVOICES_FULL_MATERIALIZATION = ROOT / "catalog" / "k2_ai4bharat_indicvoices_r_full_materialization_reconciliation_20260614.json"
DEFAULT_K2_AI4BHARAT_INDICVOICES_EXACT_PCM_DEDUPE = ROOT / "catalog" / "k2_ai4bharat_indicvoices_r_exact_pcm_dedupe_20260614.json"
DEFAULT_K2_AI4BHARAT_INDICVOICES_TEXT_OVERLAP = ROOT / "catalog" / "k2_ai4bharat_indicvoices_r_text_overlap_20260614.json"
DEFAULT_K2_AI4BHARAT_INDICVOICES_TEXT_OVERLAP_DROP_PLAN = ROOT / "catalog" / "k2_ai4bharat_indicvoices_r_text_overlap_drop_plan_20260614.json"
DEFAULT_K2_AI4BHARAT_INDICVOICES_FILTERED_MANIFEST_BUILD = ROOT / "catalog" / "k2_ai4bharat_indicvoices_r_filtered_manifest_build_20260614.json"
DEFAULT_K2_AI4BHARAT_INDICVOICES_FILTERED_MANIFEST_AUDIT = ROOT / "catalog" / "k2_ai4bharat_indicvoices_r_filtered_manifest_audit_20260614.json"
DEFAULT_K2_AI4BHARAT_INDICVOICES_INTERNAL_TEXT_UNIQUE = ROOT / "catalog" / "k2_ai4bharat_indicvoices_r_internal_text_unique_manifest_20260614.json"
DEFAULT_K2_AI4BHARAT_INDICVOICES_PREFINAL_PACKAGE = ROOT / "catalog" / "k2_ai4bharat_indicvoices_r_prefinal_package_20260614.json"
DEFAULT_K2_AI4BHARAT_INDICVOICES_PREFINAL_PACKAGE_AUDIT = ROOT / "catalog" / "k2_ai4bharat_indicvoices_r_prefinal_package_audit_20260614.json"
DEFAULT_K2_AI4BHARAT_INDICVOICES_PREFINAL_AUDIO_QUALITY = ROOT / "catalog" / "k2_ai4bharat_indicvoices_r_prefinal_audio_quality_20260614.json"
DEFAULT_K2_AI4BHARAT_INDICVOICES_QC_RISK_PACK = ROOT / "catalog" / "k2_ai4bharat_indicvoices_r_qc_risk_listening_pack_20260614" / "review_pack_summary.json"
DEFAULT_K2_AI4BHARAT_INDICVOICES_QC_RISK_LABELS = ROOT / "catalog" / "k2_ai4bharat_indicvoices_r_qc_risk_listening_pack_20260614" / "listening_label_summary.json"
DEFAULT_AI4BHARAT_INDICVOICES_LICENSE_ATTRIBUTION = ROOT / "catalog" / "ai4bharat_indicvoices_r_license_attribution_20260614.json"
DEFAULT_K2_AI4BHARAT_INDICVOICES_LISTENING_PACK = ROOT / "catalog" / "k2_ai4bharat_indicvoices_r_strict_listening_review_pack_20260614" / "review_pack_summary.json"
DEFAULT_K2_AI4BHARAT_INDICVOICES_LISTENING_LABELS = ROOT / "catalog" / "k2_ai4bharat_indicvoices_r_strict_listening_review_pack_20260614" / "listening_label_summary.json"
DEFAULT_K2_AI4BHARAT_INDICVOICES_LOCAL_REVIEW_AUDIO = ROOT / "catalog" / "k2_ai4bharat_indicvoices_r_strict_listening_review_pack_20260614" / "local_audio_mirror_summary.json"
DEFAULT_K2_AI4BHARAT_INDICVOICES_LOCAL_REVIEW_UI = ROOT / "catalog" / "k2_ai4bharat_indicvoices_r_strict_listening_review_pack_20260614" / "review_ui_summary.json"
DEFAULT_K2_AI4BHARAT_INDICVOICES_STRICT_LISTENING_ALIGNMENT = ROOT / "catalog" / "k2_ai4bharat_indicvoices_r_strict_listening_alignment_20260614.json"
DEFAULT_AI4BHARAT_INDICVOICES_RUNBOOK = ROOT / "catalog" / "ai4bharat_indicvoices_r_gap_closure_runbook_20260613.json"
DEFAULT_AI4BHARAT_INDICVOICES_ACCEPTANCE_READINESS = ROOT / "catalog" / "ai4bharat_indicvoices_r_acceptance_readiness_20260614.json"
DEFAULT_AI4BHARAT_INDICVOICES_POLICY_DECISION_PACKET = ROOT / "catalog" / "ai4bharat_indicvoices_r_policy_decision_packet_20260614.json"
DEFAULT_AI4BHARAT_INDICVOICES_POLICY_DECISION_RECORD_TEMPLATE = ROOT / "catalog" / "ai4bharat_indicvoices_r_policy_decision_record_TEMPLATE_20260614.json"
DEFAULT_LISTENING_RISK = ROOT / "catalog" / "tts_listening_review_risk_summary_20260613.json"
DEFAULT_LISTENING_SAMPLING_COVERAGE = ROOT / "catalog" / "tts_listening_sampling_coverage_audit_20260614.json"
DEFAULT_LISTENING_AUDIO = ROOT / "catalog" / "tts_listening_master_audio_20260613" / "audio_bundle_summary.json"
DEFAULT_LISTENING_REVIEW_UI = ROOT / "catalog" / "tts_listening_master_review_20260613.json"
DEFAULT_LISTENING_FINGERPRINTS = ROOT / "catalog" / "tts_listening_audio_fingerprint_audit_20260613.json"
DEFAULT_TTS_HANDOFF_PACKAGING = ROOT / "catalog" / "tts_silver_handoff_packaging_audit_20260613.json"
DEFAULT_TTS_PREFINAL_PACKAGE = ROOT / "catalog" / "k2_tts_audio_unique_prefinal_package_20260614.json"
DEFAULT_TTS_PREFINAL_PACKAGE_AUDIT = ROOT / "catalog" / "k2_tts_audio_unique_prefinal_package_audit_20260614.json"
DEFAULT_TTS_PREFINAL_AUDIO_QUALITY = ROOT / "catalog" / "k2_tts_audio_unique_prefinal_audio_quality_20260614.json"
DEFAULT_TTS_QC_RISK_LISTENING_PACK = ROOT / "catalog" / "tts_qc_risk_listening_pack_20260614" / "review_pack_summary.json"
DEFAULT_TTS_QC_RISK_REVIEW_UI = ROOT / "catalog" / "tts_qc_risk_listening_pack_20260614" / "review_ui_summary.json"
DEFAULT_TTS_FINAL_ACCEPTANCE_GATE = ROOT / "catalog" / "tts_final_acceptance_gate_audit_20260614.json"
DEFAULT_K2_HANDOFF_AUDIO_REFERENCES = ROOT / "catalog" / "k2_tts_handoff_audio_reference_audit_20260613.json"
DEFAULT_K2_HANDOFF_AUDIO_FINGERPRINTS = ROOT / "catalog" / "k2_tts_handoff_audio_fingerprint_audit_20260613.json"
DEFAULT_K2_EXACT_DUPLICATE_DROP_PLAN = ROOT / "catalog" / "k2_tts_exact_duplicate_drop_plan_20260613.json"
DEFAULT_K2_AUDIO_UNIQUE_MANIFEST_BUILD = ROOT / "catalog" / "k2_tts_audio_unique_manifest_build_20260613.json"
DEFAULT_K2_AUDIO_UNIQUE_MANIFEST_AUDIT = ROOT / "catalog" / "k2_tts_audio_unique_manifest_audit_20260613.json"
DEFAULT_LISTENING_AUDIO_UNIQUE_ALIGNMENT = ROOT / "catalog" / "tts_listening_master_audio_unique_alignment_20260613.json"
DEFAULT_LISTENING_AUDIO_UNIQUE_REPAIR = ROOT / "catalog" / "tts_listening_master_audio_unique_repair_20260613.json"
DEFAULT_LISTENING_REVIEW_PACK_INDEX = ROOT / "catalog" / "listening_review_pack_index_20260614.json"
DEFAULT_ACCEPTANCE_YIELD_THRESHOLDS = ROOT / "catalog" / "acceptance_yield_thresholds_20260614.json"
DEFAULT_LABELING_THROUGHPUT_FORECAST = ROOT / "catalog" / "labeling_throughput_forecast_20260614.json"
DEFAULT_SHORTEST_PATH_LABELING_RUNBOOK = ROOT / "catalog" / "shortest_path_labeling_runbook_20260614.md"
DEFAULT_SHORTEST_PATH_LABELING_STATUS = ROOT / "catalog" / "shortest_path_labeling_status_20260614.json"
DEFAULT_SHORTEST_PATH_REVIEW_UI_INTEGRITY = ROOT / "catalog" / "shortest_path_review_ui_integrity_20260614.json"
DEFAULT_LOW_RISK_REVIEW_UI_INTEGRITY = ROOT / "catalog" / "low_risk_review_ui_integrity_20260614.json"
DEFAULT_AVAILABLE_LABEL_APPLY_SUMMARY = ROOT / "catalog" / "available_label_apply_summary_20260614.json"
DEFAULT_CLOSURE_BLOCKER_BOARD = ROOT / "catalog" / "clean_audio_1000h_closure_blocker_board_20260614.json"
DEFAULT_SHORTEST_PATH_LABELING_DASHBOARD = ROOT / "catalog" / "shortest_path_labeling_dashboard_20260614.json"
DEFAULT_POST_LABEL_ACCEPTANCE_CHECKLIST = ROOT / "catalog" / "post_label_acceptance_checklist_20260614.json"
DEFAULT_MACHINE_LOW_RISK_TRIAGE = ROOT / "catalog" / "machine_low_risk_1000h_triage_20260614.json"
DEFAULT_LOW_RISK_BACKFILL = ROOT / "catalog" / "low_risk_backfill_review_packs_20260614" / "low_risk_backfill_summary.json"
DEFAULT_LOW_RISK_BACKFILL_STATUS = ROOT / "catalog" / "low_risk_backfill_review_packs_20260614" / "low_risk_backfill_labeling_status.json"
DEFAULT_LOW_RISK_FOCUSED_REVIEW_PACKS = ROOT / "catalog" / "low_risk_focused_review_packs_20260614" / "low_risk_focused_review_packs_summary.json"
DEFAULT_LOW_RISK_LABELING_HANDOFF = ROOT / "catalog" / "low_risk_labeling_handoff_20260614.json"
DEFAULT_LOW_RISK_LABEL_APPLY_ROUNDTRIP = ROOT / "catalog" / "low_risk_label_apply_roundtrip_audit_20260614.json"
DEFAULT_LOW_RISK_REVIEW_NOW = ROOT / "catalog" / "low_risk_review_now_20260614.json"
DEFAULT_LOW_RISK_REVIEW_SHARDS = ROOT / "catalog" / "low_risk_review_shards_20260614.json"
DEFAULT_LOW_RISK_REVIEWER_ASSIGNMENTS = ROOT / "catalog" / "low_risk_reviewer_assignments_20260614.json"
DEFAULT_LOW_RISK_REVIEWER_PROGRESS = ROOT / "catalog" / "low_risk_reviewer_progress_20260614.json"
DEFAULT_LOW_RISK_REVIEWER_HANDOFFS = ROOT / "catalog" / "low_risk_reviewer_handoffs_20260614" / "summary.json"
DEFAULT_LOW_RISK_SHARD_EXPORT_IMPORT = ROOT / "catalog" / "low_risk_shard_export_import_20260614.json"
DEFAULT_LOW_RISK_SHARD_EXPORT_IMPORT_ROUNDTRIP = ROOT / "catalog" / "low_risk_shard_export_import_roundtrip_audit_20260614.json"
DEFAULT_LOW_RISK_REVIEW_SHARD_MERGE = ROOT / "catalog" / "low_risk_review_shard_merge_20260614.json"
DEFAULT_LOW_RISK_SHARD_MERGE_ROUNDTRIP = ROOT / "catalog" / "low_risk_shard_merge_roundtrip_audit_20260614.json"
DEFAULT_LOW_RISK_LABEL_EXPORT_PROCESS = ROOT / "catalog" / "low_risk_label_export_process_20260614.json"
DEFAULT_RISK_EXCLUSION_ACCEPTANCE_CHECKLIST = ROOT / "catalog" / "risk_exclusion_acceptance_checklist_20260614.json"
DEFAULT_RISK_EXCLUDED_PACKAGE = ROOT / "catalog" / "risk_excluded_low_risk_package_20260614.json"
DEFAULT_RISK_EXCLUDED_PACKAGE_AUDIT = ROOT / "catalog" / "risk_excluded_low_risk_package_audit_20260614.json"
DEFAULT_RISK_EXCLUDED_SPEAKER_SEPARATION_AUDIT = ROOT / "catalog" / "risk_excluded_low_risk_package_speaker_separation_audit_20260614.json"
DEFAULT_RISK_EXCLUSION_ACCOUNTING_PREVIEW = ROOT / "catalog" / "risk_exclusion_accounting_preview_20260614.json"
DEFAULT_RISK_EXCLUSION_LABEL_YIELD_FORECAST = ROOT / "catalog" / "risk_exclusion_label_yield_forecast_20260614.json"
DEFAULT_RISK_EXCLUSION_POST_LABEL_DECISION = ROOT / "catalog" / "risk_exclusion_post_label_decision_20260614.json"
DEFAULT_LOW_RISK_YIELD_SHORTFALL_FALLBACK_PLAN = ROOT / "catalog" / "low_risk_yield_shortfall_fallback_plan_20260614.json"
DEFAULT_MACHINE_LABEL_PREFILL = ROOT / "catalog" / "machine_label_prefill_plan_20260614.json"
DEFAULT_ASR_ASSISTED_MACHINE_LABEL_PREFILL = ROOT / "catalog" / "asr_assisted_machine_label_prefill_20260614.json"
DEFAULT_MACHINE_PREFILL_EXCEPTION_REVIEW = ROOT / "catalog" / "machine_prefill_exception_review_20260614.json"
DEFAULT_ASR_ASSISTED_EXCEPTION_REVIEW = ROOT / "catalog" / "asr_assisted_exception_review_20260614.json"
DEFAULT_MACHINE_PREFILL_EXCEPTION_EXPORT_PROCESS = ROOT / "catalog" / "machine_prefill_exception_export_process_20260614.json"
DEFAULT_MACHINE_PREFILL_EXCEPTION_ROUNDTRIP = ROOT / "catalog" / "machine_prefill_exception_roundtrip_20260614.json"
DEFAULT_ASR_ASSISTED_EXCEPTION_EXPORT_PROCESS = ROOT / "catalog" / "asr_assisted_exception_export_process_20260614.json"
DEFAULT_ASR_ASSISTED_EXCEPTION_ROUNDTRIP = ROOT / "catalog" / "asr_assisted_exception_roundtrip_20260614.json"
DEFAULT_TTS_EXISTING_LOW_RISK_SNR_BACKFILL = ROOT / "catalog" / "tts_existing_low_risk_snr_backfill_20260614.json"
DEFAULT_LOW_RISK_MACHINE_AUDIO_EVIDENCE = ROOT / "catalog" / "low_risk_machine_audio_evidence_20260614.json"
DEFAULT_BACKGROUND_NOISE_AUTOMATION_COVERAGE = ROOT / "catalog" / "background_noise_automation_coverage_20260614.json"
DEFAULT_SECONDARY_NOISE_PROXY_AUDIT = ROOT / "catalog" / "secondary_noise_proxy_audit_20260614.json"
DEFAULT_STRONGER_NOISE_AUTOMATION_DECISION = ROOT / "catalog" / "stronger_noise_automation_decision_20260614.json"
DEFAULT_STOP_GO_STRONGER_NOISE_PROBE = ROOT / "catalog" / "stop_go_stronger_noise_probe_20260614.json"
DEFAULT_STOP_GO_PROMISING_ENHANCEMENT_PACKAGE = ROOT / "catalog" / "stop_go_promising_enhancement_package_20260614.json"
DEFAULT_STOP_GO_PROMISING_ENHANCEMENT_K2_DEPLOY = ROOT / "catalog" / "stop_go_promising_enhancement_k2_deploy_20260614.json"
DEFAULT_STOP_GO_NOISEREDUCE_PROBE_SUMMARY = ROOT / "catalog" / "stop_go_noisereduce_probe_summary_20260614.json"
DEFAULT_STOP_GO_NOISEREDUCE_ASR_COMPARISON = ROOT / "catalog" / "stop_go_noisereduce_asr_comparison_20260614.json"
DEFAULT_STOP_GO_NOISEREDUCE_ASR_COMPARISON_SUMMARY = ROOT / "catalog" / "stop_go_noisereduce_asr_comparison_summary_20260614.json"
DEFAULT_DEEPFILTER_NOISE_PROBE = ROOT / "catalog" / "deepfilter_noise_probe_allflagged_20260615.json"
DEFAULT_DEEPFILTER_ASR_COMPARISON = ROOT / "catalog" / "deepfilter_asr_comparison_allflagged_20260615.json"
DEFAULT_DEEPFILTER_ASR_COMPARISON_SUMMARY = ROOT / "catalog" / "deepfilter_asr_comparison_allflagged_summary_20260615.json"
DEFAULT_DEEPFILTER_STABLE_REVIEW_PACKET = ROOT / "catalog" / "deepfilter_stable_review_packet_allflagged_20260615.json"
DEFAULT_STOP_GO_ENHANCED_CANDIDATE_REVIEW_PACKET = ROOT / "catalog" / "stop_go_enhanced_candidate_review_packet_20260614.json"
DEFAULT_ENHANCED_AUDIO_REVIEW_INDEX = ROOT / "catalog" / "enhanced_audio_review_index_20260615.json"
DEFAULT_TTS_LOW_RISK_BACKFILL_SCORE_MERGE = ROOT / "catalog" / "tts_low_risk_backfill_machine_audio_score_merge_20260614.json"
DEFAULT_MACHINE_ACCEPTANCE_FRONTIER = ROOT / "catalog" / "machine_acceptance_frontier_20260614.json"
DEFAULT_MACHINE_ACCEPTANCE_POLICY_PACKET = ROOT / "catalog" / "machine_acceptance_policy_packet_20260614.json"
DEFAULT_ASR_ASSISTED_SINGLE_HUMAN_DASHBOARD = ROOT / "catalog" / "asr_assisted_single_human_dashboard_20260614.json"
DEFAULT_ASR_ASSISTED_HOUR_ACCOUNTING_PREVIEW = ROOT / "catalog" / "asr_assisted_hour_accounting_preview_20260614.json"
DEFAULT_ASR_FAIL_AUDIT_DECISION_PACKET = ROOT / "catalog" / "asr_fail_audit_decision_packet_20260614.json"
DEFAULT_ASR_FAIL_PRIORITY_AUDIT_REVIEW = ROOT / "catalog" / "asr_fail_priority_audit_review_20260614.json"
DEFAULT_SINGLE_HUMAN_REVIEW_SEQUENCE = ROOT / "catalog" / "single_human_review_sequence_20260614.json"
DEFAULT_SINGLE_HUMAN_STAGED_EXPORT_PROCESS = ROOT / "catalog" / "single_human_staged_review_export_process_20260614.json"
DEFAULT_SINGLE_HUMAN_STAGED_ROUNDTRIP = ROOT / "catalog" / "single_human_staged_review_roundtrip_20260614.json"
DEFAULT_SINGLE_HUMAN_POST_EXPORT_ACCOUNTING = ROOT / "catalog" / "single_human_post_export_accounting_preview_20260614.json"
DEFAULT_SINGLE_HUMAN_RESIDUAL_DECISION_PACKET = ROOT / "catalog" / "single_human_residual_decision_packet_20260614.json"
DEFAULT_SINGLE_HUMAN_STOP_GO_QUEUE = ROOT / "catalog" / "single_human_stop_go_queue_20260614.json"
DEFAULT_SINGLE_HUMAN_STOP_GO_REVIEW = ROOT / "catalog" / "single_human_stop_go_review_20260614.json"
DEFAULT_SINGLE_HUMAN_STOP_GO_PROGRESS = ROOT / "catalog" / "single_human_stop_go_progress_20260614.json"
DEFAULT_SINGLE_HUMAN_STOP_GO_EXPORT_PROCESS = ROOT / "catalog" / "single_human_stop_go_review_export_process_20260614.json"
DEFAULT_SINGLE_HUMAN_STOP_GO_ROUNDTRIP = ROOT / "catalog" / "single_human_stop_go_review_roundtrip_20260614.json"
DEFAULT_SINGLE_HUMAN_STOP_GO_OPERATOR_RUNBOOK = ROOT / "catalog" / "single_human_stop_go_operator_runbook_20260614.json"
DEFAULT_CAPTION_STABILITY_POLICY_IMPACT = ROOT / "catalog" / "caption_stability_policy_impact_20260614.json"
DEFAULT_CAPTION_POLICY_REDUCED_STOP_GO_REVIEW = ROOT / "catalog" / "caption_policy_reduced_stop_go_review_20260614.json"
DEFAULT_CAPTION_POLICY_REDUCED_EXPORT_COMBINE = ROOT / "catalog" / "caption_policy_reduced_export_combine_20260614.json"
DEFAULT_CAPTION_POLICY_REDUCED_ROUNDTRIP = ROOT / "catalog" / "caption_policy_reduced_roundtrip_20260614.json"
DEFAULT_CAPTION_STABILITY_POLICY_DECISION_PACKET = ROOT / "catalog" / "caption_stability_policy_decision_packet_20260614.json"
DEFAULT_CAPTION_STABILITY_POLICY_DECISION_RECORD_TEMPLATE = ROOT / "catalog" / "caption_stability_policy_decision_record_TEMPLATE_20260614.json"
DEFAULT_FASTCONFORMER_SPACE_TEXT_MATCH_SAMPLE = ROOT / "catalog" / "fastconformer_space_text_match_sample_20260614.json"
DEFAULT_FASTCONFORMER_SPACE_TEXT_MATCH_FULL = ROOT / "catalog" / "fastconformer_space_text_match_full_20260614.json"
DEFAULT_LEGACY_PODCAST_REQUEUE_PREFLIGHT = ROOT / "catalog" / "legacy_podcast_requeue_preflight_20260614.json"
DEFAULT_GAP_CLOSURE_QUEUE = ROOT / "catalog" / "clean_audio_gap_closure_queue_20260613.json"
DEFAULT_LISTENING_RUNBOOK = ROOT / "catalog" / "tts_listening_review_runbook_20260613.md"
DEFAULT_PIPELINE_MAP = ROOT / "catalog" / "clean_audio_pipeline_map_20260613.md"
DEFAULT_K2_CLEANER_INVENTORY = ROOT / "catalog" / "k2_cleaner_deployment_inventory_20260613.json"
DEFAULT_K2_UTILIZATION = ROOT / "catalog" / "k2_utilization_audit_20260614.json"
DEFAULT_K2_NEXT_ACTION_QUEUE = ROOT / "catalog" / "k2_next_action_queue_20260614.json"
DEFAULT_CLEAN_AUDIO_FALLBACK_READINESS_BOARD = ROOT / "catalog" / "clean_audio_fallback_readiness_board_20260614.json"
DEFAULT_YOUTUBE_PODCAST_PIPELINE_READINESS = ROOT / "catalog" / "youtube_podcast_pipeline_readiness_20260614.json"
DEFAULT_POLICY_EXPORT_GATE_BOARD = ROOT / "catalog" / "policy_export_gate_board_20260615.json"
DEFAULT_AUDIO_CLEAN_AUTOMATION_SCORECARD = ROOT / "catalog" / "audio_clean_automation_scorecard_20260615.json"
DEFAULT_AUDIO_TOOL_RUNTIME_AUDIT = ROOT / "catalog" / "audio_tool_runtime_audit_20260615.json"
DEFAULT_BACKGROUND_NOISE_HOLES_BOARD = ROOT / "catalog" / "background_noise_holes_board_20260615.json"
DEFAULT_CLOSURE_ACTION_BOARD = ROOT / "catalog" / "clean_audio_1000h_closure_action_board_20260615.json"
DEFAULT_CURRENT_SNAPSHOT = ROOT / "catalog" / "clean_audio_current_snapshot_20260614.json"
DEFAULT_CANDIDATE_GATE_MATRIX = ROOT / "catalog" / "clean_audio_candidate_gate_matrix_20260614.json"
DEFAULT_OUT = ROOT / "catalog" / "clean_audio_status_report_20260613.md"


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def ledger_item(rows: list[dict[str, str]], name: str) -> dict[str, str]:
    for row in rows:
        if row.get("ledger_item") == name:
            return row
    raise KeyError(name)


def line_table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    parser.add_argument("--hf-accepted-asr", type=Path, default=DEFAULT_HF_ACCEPTED_ASR)
    parser.add_argument("--tts-rollup", type=Path, default=DEFAULT_TTS_ROLLUP)
    parser.add_argument("--acceptance-queue", type=Path, default=DEFAULT_ACCEPT_QUEUE)
    parser.add_argument("--candidate-pool", type=Path, default=DEFAULT_CANDIDATE_POOL)
    parser.add_argument("--podcast-extra", type=Path, default=DEFAULT_PODCAST_EXTRA)
    parser.add_argument("--hf-visible-summary", type=Path, default=DEFAULT_HF_VISIBLE_SUMMARY)
    parser.add_argument("--hf-audio-candidates", type=Path, default=DEFAULT_HF_AUDIO_CANDIDATES)
    parser.add_argument("--private-hf-clean-source-readiness", type=Path, default=DEFAULT_PRIVATE_HF_CLEAN_SOURCE_READINESS)
    parser.add_argument("--private-hf-visibility-audit", type=Path, default=DEFAULT_PRIVATE_HF_VISIBILITY_AUDIT)
    parser.add_argument("--clean-audio-source-ledger", type=Path, default=DEFAULT_CLEAN_AUDIO_SOURCE_LEDGER)
    parser.add_argument("--hf-nepali-audio-leads", type=Path, default=DEFAULT_HF_NEPALI_AUDIO_LEADS)
    parser.add_argument("--hf-lead-coverage", type=Path, default=DEFAULT_HF_LEAD_COVERAGE)
    parser.add_argument("--hf-machine-clean-candidate-summary", type=Path, default=DEFAULT_HF_MACHINE_CLEAN_CANDIDATE_SUMMARY)
    parser.add_argument("--hf-machine-clean-unique-audio-manifest", type=Path, default=DEFAULT_HF_MACHINE_CLEAN_UNIQUE_AUDIO_MANIFEST)
    parser.add_argument("--hf-machine-clean-cross-source-audio-unique", type=Path, default=DEFAULT_HF_MACHINE_CLEAN_CROSS_SOURCE_AUDIO_UNIQUE)
    parser.add_argument("--hf-machine-clean-provenance-matrix", type=Path, default=DEFAULT_HF_MACHINE_CLEAN_PROVENANCE_MATRIX)
    parser.add_argument("--hf-machine-clean-unique-audio-review-pack", type=Path, default=DEFAULT_HF_MACHINE_CLEAN_UNIQUE_AUDIO_REVIEW_PACK)
    parser.add_argument("--hf-machine-clean-unique-audio-review-ui", type=Path, default=DEFAULT_HF_MACHINE_CLEAN_UNIQUE_AUDIO_REVIEW_UI)
    parser.add_argument("--hf-machine-clean-unique-audio-review-labels", type=Path, default=DEFAULT_HF_MACHINE_CLEAN_UNIQUE_AUDIO_REVIEW_LABELS)
    parser.add_argument("--hf-infobay-access", type=Path, default=DEFAULT_HF_INFOBAY_ACCESS)
    parser.add_argument("--hf-podcast-code-switch-audit", type=Path, default=DEFAULT_HF_PODCAST_CODE_SWITCH_AUDIT)
    parser.add_argument("--hf-bijay13-podcast-code-switch", type=Path, default=DEFAULT_HF_BIJAY13_PODCAST_CODE_SWITCH)
    parser.add_argument("--sushant-accounting-audit", type=Path, default=DEFAULT_SUSHANT_ACCOUNTING_AUDIT)
    parser.add_argument("--private-hf-clean-manifest-accounting", type=Path, default=DEFAULT_PRIVATE_HF_CLEAN_MANIFEST_ACCOUNTING)
    parser.add_argument("--private-hf-clean-manifest-metadata-mirror", type=Path, default=DEFAULT_PRIVATE_HF_CLEAN_MANIFEST_METADATA_MIRROR)
    parser.add_argument("--hf-small-parquet-audio-audit", type=Path, default=DEFAULT_HF_SMALL_PARQUET_AUDIO_AUDIT)
    parser.add_argument("--hf-large-parquet-audio-sample", type=Path, default=DEFAULT_HF_LARGE_PARQUET_AUDIO_SAMPLE)
    parser.add_argument("--hf-lilgoose777-full-audio", type=Path, default=DEFAULT_HF_LILGOOSE777_FULL_AUDIO)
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
    parser.add_argument("--k2-legacy", type=Path, default=DEFAULT_K2_LEGACY)
    parser.add_argument("--youtube-podcast-opportunity", type=Path, default=DEFAULT_YOUTUBE_PODCAST_OPPORTUNITY)
    parser.add_argument("--youtube-podcast-source-ledger", type=Path, default=DEFAULT_YOUTUBE_PODCAST_SOURCE_LEDGER)
    parser.add_argument("--path-summary", type=Path, default=DEFAULT_PATH)
    parser.add_argument("--public-leads", type=Path, default=DEFAULT_PUBLIC_LEADS)
    parser.add_argument("--public-opportunity", type=Path, default=DEFAULT_PUBLIC_OPPORTUNITY)
    parser.add_argument("--public-hf-mirrors", type=Path, default=DEFAULT_PUBLIC_HF_MIRRORS)
    parser.add_argument("--public-hf-metadata", type=Path, default=DEFAULT_PUBLIC_HF_METADATA)
    parser.add_argument("--public-hf-metadata-durations", type=Path, default=DEFAULT_PUBLIC_HF_METADATA_DURATIONS)
    parser.add_argument("--openslr54-proxy-alignment", type=Path, default=DEFAULT_OPENSLR54_PROXY_ALIGNMENT)
    parser.add_argument("--openslr54", type=Path, default=DEFAULT_OPENSLR54)
    parser.add_argument("--openslr43", type=Path, default=DEFAULT_OPENSLR43)
    parser.add_argument("--openslr43-overlap", type=Path, default=DEFAULT_OPENSLR43_OVERLAP)
    parser.add_argument("--openslr43-listening-pack", type=Path, default=DEFAULT_OPENSLR43_LISTENING_PACK)
    parser.add_argument("--common-voice", type=Path, default=DEFAULT_COMMON_VOICE)
    parser.add_argument("--common-voice-access", type=Path, default=DEFAULT_COMMON_VOICE_ACCESS)
    parser.add_argument("--github-audio-index", type=Path, default=DEFAULT_GITHUB_AUDIO_INDEX)
    parser.add_argument("--github-audio-opportunity", type=Path, default=DEFAULT_GITHUB_AUDIO_OPPORTUNITY)
    parser.add_argument("--github-local-tooling-scorecard", type=Path, default=DEFAULT_GITHUB_LOCAL_TOOLING_SCORECARD)
    parser.add_argument("--ai4bharat", type=Path, default=DEFAULT_AI4BHARAT)
    parser.add_argument("--ai4bharat-indicvoices-duration", type=Path, default=DEFAULT_AI4BHARAT_INDICVOICES_DURATION)
    parser.add_argument("--ai4bharat-rasa-duration", type=Path, default=DEFAULT_AI4BHARAT_RASA_DURATION)
    parser.add_argument("--ai4bharat-indicvoices-audio-probe", type=Path, default=DEFAULT_AI4BHARAT_INDICVOICES_AUDIO_PROBE)
    parser.add_argument("--k2-ai4bharat-indicvoices-preflight", type=Path, default=DEFAULT_K2_AI4BHARAT_INDICVOICES_PREFLIGHT)
    parser.add_argument("--k2-ai4bharat-indicvoices-test-materialization", type=Path, default=DEFAULT_K2_AI4BHARAT_INDICVOICES_TEST_MATERIALIZATION)
    parser.add_argument("--k2-ai4bharat-indicvoices-train-shard-materialization", type=Path, default=DEFAULT_K2_AI4BHARAT_INDICVOICES_TRAIN_SHARD_MATERIALIZATION)
    parser.add_argument("--k2-ai4bharat-indicvoices-materialization-progress", type=Path, default=DEFAULT_K2_AI4BHARAT_INDICVOICES_MATERIALIZATION_PROGRESS)
    parser.add_argument("--k2-ai4bharat-indicvoices-full-materialization", type=Path, default=DEFAULT_K2_AI4BHARAT_INDICVOICES_FULL_MATERIALIZATION)
    parser.add_argument("--k2-ai4bharat-indicvoices-exact-pcm-dedupe", type=Path, default=DEFAULT_K2_AI4BHARAT_INDICVOICES_EXACT_PCM_DEDUPE)
    parser.add_argument("--k2-ai4bharat-indicvoices-text-overlap", type=Path, default=DEFAULT_K2_AI4BHARAT_INDICVOICES_TEXT_OVERLAP)
    parser.add_argument("--k2-ai4bharat-indicvoices-text-overlap-drop-plan", type=Path, default=DEFAULT_K2_AI4BHARAT_INDICVOICES_TEXT_OVERLAP_DROP_PLAN)
    parser.add_argument("--k2-ai4bharat-indicvoices-filtered-manifest-build", type=Path, default=DEFAULT_K2_AI4BHARAT_INDICVOICES_FILTERED_MANIFEST_BUILD)
    parser.add_argument("--k2-ai4bharat-indicvoices-filtered-manifest-audit", type=Path, default=DEFAULT_K2_AI4BHARAT_INDICVOICES_FILTERED_MANIFEST_AUDIT)
    parser.add_argument("--k2-ai4bharat-indicvoices-internal-text-unique", type=Path, default=DEFAULT_K2_AI4BHARAT_INDICVOICES_INTERNAL_TEXT_UNIQUE)
    parser.add_argument("--k2-ai4bharat-indicvoices-prefinal-package", type=Path, default=DEFAULT_K2_AI4BHARAT_INDICVOICES_PREFINAL_PACKAGE)
    parser.add_argument("--k2-ai4bharat-indicvoices-prefinal-package-audit", type=Path, default=DEFAULT_K2_AI4BHARAT_INDICVOICES_PREFINAL_PACKAGE_AUDIT)
    parser.add_argument("--k2-ai4bharat-indicvoices-prefinal-audio-quality", type=Path, default=DEFAULT_K2_AI4BHARAT_INDICVOICES_PREFINAL_AUDIO_QUALITY)
    parser.add_argument("--k2-ai4bharat-indicvoices-qc-risk-pack", type=Path, default=DEFAULT_K2_AI4BHARAT_INDICVOICES_QC_RISK_PACK)
    parser.add_argument("--k2-ai4bharat-indicvoices-qc-risk-labels", type=Path, default=DEFAULT_K2_AI4BHARAT_INDICVOICES_QC_RISK_LABELS)
    parser.add_argument("--ai4bharat-indicvoices-license-attribution", type=Path, default=DEFAULT_AI4BHARAT_INDICVOICES_LICENSE_ATTRIBUTION)
    parser.add_argument("--k2-ai4bharat-indicvoices-listening-pack", type=Path, default=DEFAULT_K2_AI4BHARAT_INDICVOICES_LISTENING_PACK)
    parser.add_argument("--k2-ai4bharat-indicvoices-listening-labels", type=Path, default=DEFAULT_K2_AI4BHARAT_INDICVOICES_LISTENING_LABELS)
    parser.add_argument("--k2-ai4bharat-indicvoices-local-review-audio", type=Path, default=DEFAULT_K2_AI4BHARAT_INDICVOICES_LOCAL_REVIEW_AUDIO)
    parser.add_argument("--k2-ai4bharat-indicvoices-local-review-ui", type=Path, default=DEFAULT_K2_AI4BHARAT_INDICVOICES_LOCAL_REVIEW_UI)
    parser.add_argument("--k2-ai4bharat-indicvoices-strict-listening-alignment", type=Path, default=DEFAULT_K2_AI4BHARAT_INDICVOICES_STRICT_LISTENING_ALIGNMENT)
    parser.add_argument("--ai4bharat-indicvoices-runbook", type=Path, default=DEFAULT_AI4BHARAT_INDICVOICES_RUNBOOK)
    parser.add_argument("--ai4bharat-indicvoices-acceptance-readiness", type=Path, default=DEFAULT_AI4BHARAT_INDICVOICES_ACCEPTANCE_READINESS)
    parser.add_argument("--ai4bharat-indicvoices-policy-decision-packet", type=Path, default=DEFAULT_AI4BHARAT_INDICVOICES_POLICY_DECISION_PACKET)
    parser.add_argument("--ai4bharat-indicvoices-policy-decision-record-template", type=Path, default=DEFAULT_AI4BHARAT_INDICVOICES_POLICY_DECISION_RECORD_TEMPLATE)
    parser.add_argument("--listening-risk", type=Path, default=DEFAULT_LISTENING_RISK)
    parser.add_argument("--listening-sampling-coverage", type=Path, default=DEFAULT_LISTENING_SAMPLING_COVERAGE)
    parser.add_argument("--listening-audio", type=Path, default=DEFAULT_LISTENING_AUDIO)
    parser.add_argument("--listening-review-ui", type=Path, default=DEFAULT_LISTENING_REVIEW_UI)
    parser.add_argument("--listening-fingerprints", type=Path, default=DEFAULT_LISTENING_FINGERPRINTS)
    parser.add_argument("--tts-handoff-packaging", type=Path, default=DEFAULT_TTS_HANDOFF_PACKAGING)
    parser.add_argument("--tts-prefinal-package", type=Path, default=DEFAULT_TTS_PREFINAL_PACKAGE)
    parser.add_argument("--tts-prefinal-package-audit", type=Path, default=DEFAULT_TTS_PREFINAL_PACKAGE_AUDIT)
    parser.add_argument("--tts-prefinal-audio-quality", type=Path, default=DEFAULT_TTS_PREFINAL_AUDIO_QUALITY)
    parser.add_argument("--tts-qc-risk-listening-pack", type=Path, default=DEFAULT_TTS_QC_RISK_LISTENING_PACK)
    parser.add_argument("--tts-qc-risk-review-ui", type=Path, default=DEFAULT_TTS_QC_RISK_REVIEW_UI)
    parser.add_argument("--tts-final-acceptance-gate", type=Path, default=DEFAULT_TTS_FINAL_ACCEPTANCE_GATE)
    parser.add_argument("--k2-handoff-audio-references", type=Path, default=DEFAULT_K2_HANDOFF_AUDIO_REFERENCES)
    parser.add_argument("--k2-handoff-audio-fingerprints", type=Path, default=DEFAULT_K2_HANDOFF_AUDIO_FINGERPRINTS)
    parser.add_argument("--k2-exact-duplicate-drop-plan", type=Path, default=DEFAULT_K2_EXACT_DUPLICATE_DROP_PLAN)
    parser.add_argument("--k2-audio-unique-manifest-build", type=Path, default=DEFAULT_K2_AUDIO_UNIQUE_MANIFEST_BUILD)
    parser.add_argument("--k2-audio-unique-manifest-audit", type=Path, default=DEFAULT_K2_AUDIO_UNIQUE_MANIFEST_AUDIT)
    parser.add_argument("--listening-audio-unique-alignment", type=Path, default=DEFAULT_LISTENING_AUDIO_UNIQUE_ALIGNMENT)
    parser.add_argument("--listening-audio-unique-repair", type=Path, default=DEFAULT_LISTENING_AUDIO_UNIQUE_REPAIR)
    parser.add_argument("--listening-review-pack-index", type=Path, default=DEFAULT_LISTENING_REVIEW_PACK_INDEX)
    parser.add_argument("--acceptance-yield-thresholds", type=Path, default=DEFAULT_ACCEPTANCE_YIELD_THRESHOLDS)
    parser.add_argument("--labeling-throughput-forecast", type=Path, default=DEFAULT_LABELING_THROUGHPUT_FORECAST)
    parser.add_argument("--shortest-path-labeling-runbook", type=Path, default=DEFAULT_SHORTEST_PATH_LABELING_RUNBOOK)
    parser.add_argument("--shortest-path-labeling-status", type=Path, default=DEFAULT_SHORTEST_PATH_LABELING_STATUS)
    parser.add_argument("--shortest-path-review-ui-integrity", type=Path, default=DEFAULT_SHORTEST_PATH_REVIEW_UI_INTEGRITY)
    parser.add_argument("--low-risk-review-ui-integrity", type=Path, default=DEFAULT_LOW_RISK_REVIEW_UI_INTEGRITY)
    parser.add_argument("--available-label-apply-summary", type=Path, default=DEFAULT_AVAILABLE_LABEL_APPLY_SUMMARY)
    parser.add_argument("--closure-blocker-board", type=Path, default=DEFAULT_CLOSURE_BLOCKER_BOARD)
    parser.add_argument("--shortest-path-labeling-dashboard", type=Path, default=DEFAULT_SHORTEST_PATH_LABELING_DASHBOARD)
    parser.add_argument("--post-label-acceptance-checklist", type=Path, default=DEFAULT_POST_LABEL_ACCEPTANCE_CHECKLIST)
    parser.add_argument("--machine-low-risk-triage", type=Path, default=DEFAULT_MACHINE_LOW_RISK_TRIAGE)
    parser.add_argument("--low-risk-backfill", type=Path, default=DEFAULT_LOW_RISK_BACKFILL)
    parser.add_argument("--low-risk-backfill-status", type=Path, default=DEFAULT_LOW_RISK_BACKFILL_STATUS)
    parser.add_argument("--low-risk-focused-review-packs", type=Path, default=DEFAULT_LOW_RISK_FOCUSED_REVIEW_PACKS)
    parser.add_argument("--low-risk-labeling-handoff", type=Path, default=DEFAULT_LOW_RISK_LABELING_HANDOFF)
    parser.add_argument("--low-risk-label-apply-roundtrip", type=Path, default=DEFAULT_LOW_RISK_LABEL_APPLY_ROUNDTRIP)
    parser.add_argument("--low-risk-review-now", type=Path, default=DEFAULT_LOW_RISK_REVIEW_NOW)
    parser.add_argument("--low-risk-review-shards", type=Path, default=DEFAULT_LOW_RISK_REVIEW_SHARDS)
    parser.add_argument("--low-risk-reviewer-assignments", type=Path, default=DEFAULT_LOW_RISK_REVIEWER_ASSIGNMENTS)
    parser.add_argument("--low-risk-reviewer-progress", type=Path, default=DEFAULT_LOW_RISK_REVIEWER_PROGRESS)
    parser.add_argument("--low-risk-reviewer-handoffs", type=Path, default=DEFAULT_LOW_RISK_REVIEWER_HANDOFFS)
    parser.add_argument("--low-risk-shard-export-import", type=Path, default=DEFAULT_LOW_RISK_SHARD_EXPORT_IMPORT)
    parser.add_argument("--low-risk-shard-export-import-roundtrip", type=Path, default=DEFAULT_LOW_RISK_SHARD_EXPORT_IMPORT_ROUNDTRIP)
    parser.add_argument("--low-risk-review-shard-merge", type=Path, default=DEFAULT_LOW_RISK_REVIEW_SHARD_MERGE)
    parser.add_argument("--low-risk-shard-merge-roundtrip", type=Path, default=DEFAULT_LOW_RISK_SHARD_MERGE_ROUNDTRIP)
    parser.add_argument("--low-risk-label-export-process", type=Path, default=DEFAULT_LOW_RISK_LABEL_EXPORT_PROCESS)
    parser.add_argument("--risk-exclusion-acceptance-checklist", type=Path, default=DEFAULT_RISK_EXCLUSION_ACCEPTANCE_CHECKLIST)
    parser.add_argument("--risk-excluded-package", type=Path, default=DEFAULT_RISK_EXCLUDED_PACKAGE)
    parser.add_argument("--risk-excluded-package-audit", type=Path, default=DEFAULT_RISK_EXCLUDED_PACKAGE_AUDIT)
    parser.add_argument("--risk-excluded-speaker-separation-audit", type=Path, default=DEFAULT_RISK_EXCLUDED_SPEAKER_SEPARATION_AUDIT)
    parser.add_argument("--risk-exclusion-accounting-preview", type=Path, default=DEFAULT_RISK_EXCLUSION_ACCOUNTING_PREVIEW)
    parser.add_argument("--risk-exclusion-label-yield-forecast", type=Path, default=DEFAULT_RISK_EXCLUSION_LABEL_YIELD_FORECAST)
    parser.add_argument("--risk-exclusion-post-label-decision", type=Path, default=DEFAULT_RISK_EXCLUSION_POST_LABEL_DECISION)
    parser.add_argument("--low-risk-yield-shortfall-fallback-plan", type=Path, default=DEFAULT_LOW_RISK_YIELD_SHORTFALL_FALLBACK_PLAN)
    parser.add_argument("--machine-label-prefill", type=Path, default=DEFAULT_MACHINE_LABEL_PREFILL)
    parser.add_argument("--asr-assisted-machine-label-prefill", type=Path, default=DEFAULT_ASR_ASSISTED_MACHINE_LABEL_PREFILL)
    parser.add_argument("--machine-prefill-exception-review", type=Path, default=DEFAULT_MACHINE_PREFILL_EXCEPTION_REVIEW)
    parser.add_argument("--asr-assisted-exception-review", type=Path, default=DEFAULT_ASR_ASSISTED_EXCEPTION_REVIEW)
    parser.add_argument("--machine-prefill-exception-export-process", type=Path, default=DEFAULT_MACHINE_PREFILL_EXCEPTION_EXPORT_PROCESS)
    parser.add_argument("--machine-prefill-exception-roundtrip", type=Path, default=DEFAULT_MACHINE_PREFILL_EXCEPTION_ROUNDTRIP)
    parser.add_argument("--asr-assisted-exception-export-process", type=Path, default=DEFAULT_ASR_ASSISTED_EXCEPTION_EXPORT_PROCESS)
    parser.add_argument("--asr-assisted-exception-roundtrip", type=Path, default=DEFAULT_ASR_ASSISTED_EXCEPTION_ROUNDTRIP)
    parser.add_argument("--tts-existing-low-risk-snr-backfill", type=Path, default=DEFAULT_TTS_EXISTING_LOW_RISK_SNR_BACKFILL)
    parser.add_argument("--low-risk-machine-audio-evidence", type=Path, default=DEFAULT_LOW_RISK_MACHINE_AUDIO_EVIDENCE)
    parser.add_argument("--background-noise-automation-coverage", type=Path, default=DEFAULT_BACKGROUND_NOISE_AUTOMATION_COVERAGE)
    parser.add_argument("--secondary-noise-proxy-audit", type=Path, default=DEFAULT_SECONDARY_NOISE_PROXY_AUDIT)
    parser.add_argument("--stronger-noise-automation-decision", type=Path, default=DEFAULT_STRONGER_NOISE_AUTOMATION_DECISION)
    parser.add_argument("--stop-go-stronger-noise-probe", type=Path, default=DEFAULT_STOP_GO_STRONGER_NOISE_PROBE)
    parser.add_argument("--stop-go-promising-enhancement-package", type=Path, default=DEFAULT_STOP_GO_PROMISING_ENHANCEMENT_PACKAGE)
    parser.add_argument("--stop-go-promising-enhancement-k2-deploy", type=Path, default=DEFAULT_STOP_GO_PROMISING_ENHANCEMENT_K2_DEPLOY)
    parser.add_argument("--stop-go-noisereduce-probe-summary", type=Path, default=DEFAULT_STOP_GO_NOISEREDUCE_PROBE_SUMMARY)
    parser.add_argument("--stop-go-noisereduce-asr-comparison", type=Path, default=DEFAULT_STOP_GO_NOISEREDUCE_ASR_COMPARISON)
    parser.add_argument("--stop-go-noisereduce-asr-comparison-summary", type=Path, default=DEFAULT_STOP_GO_NOISEREDUCE_ASR_COMPARISON_SUMMARY)
    parser.add_argument("--deepfilter-noise-probe", type=Path, default=DEFAULT_DEEPFILTER_NOISE_PROBE)
    parser.add_argument("--deepfilter-asr-comparison", type=Path, default=DEFAULT_DEEPFILTER_ASR_COMPARISON)
    parser.add_argument("--deepfilter-asr-comparison-summary", type=Path, default=DEFAULT_DEEPFILTER_ASR_COMPARISON_SUMMARY)
    parser.add_argument("--deepfilter-stable-review-packet", type=Path, default=DEFAULT_DEEPFILTER_STABLE_REVIEW_PACKET)
    parser.add_argument("--stop-go-enhanced-candidate-review-packet", type=Path, default=DEFAULT_STOP_GO_ENHANCED_CANDIDATE_REVIEW_PACKET)
    parser.add_argument("--tts-low-risk-backfill-score-merge", type=Path, default=DEFAULT_TTS_LOW_RISK_BACKFILL_SCORE_MERGE)
    parser.add_argument("--machine-acceptance-frontier", type=Path, default=DEFAULT_MACHINE_ACCEPTANCE_FRONTIER)
    parser.add_argument("--machine-acceptance-policy-packet", type=Path, default=DEFAULT_MACHINE_ACCEPTANCE_POLICY_PACKET)
    parser.add_argument("--asr-assisted-single-human-dashboard", type=Path, default=DEFAULT_ASR_ASSISTED_SINGLE_HUMAN_DASHBOARD)
    parser.add_argument("--asr-assisted-hour-accounting-preview", type=Path, default=DEFAULT_ASR_ASSISTED_HOUR_ACCOUNTING_PREVIEW)
    parser.add_argument("--asr-fail-audit-decision-packet", type=Path, default=DEFAULT_ASR_FAIL_AUDIT_DECISION_PACKET)
    parser.add_argument("--asr-fail-priority-audit-review", type=Path, default=DEFAULT_ASR_FAIL_PRIORITY_AUDIT_REVIEW)
    parser.add_argument("--single-human-review-sequence", type=Path, default=DEFAULT_SINGLE_HUMAN_REVIEW_SEQUENCE)
    parser.add_argument("--single-human-staged-export-process", type=Path, default=DEFAULT_SINGLE_HUMAN_STAGED_EXPORT_PROCESS)
    parser.add_argument("--single-human-staged-roundtrip", type=Path, default=DEFAULT_SINGLE_HUMAN_STAGED_ROUNDTRIP)
    parser.add_argument("--single-human-post-export-accounting", type=Path, default=DEFAULT_SINGLE_HUMAN_POST_EXPORT_ACCOUNTING)
    parser.add_argument("--single-human-residual-decision-packet", type=Path, default=DEFAULT_SINGLE_HUMAN_RESIDUAL_DECISION_PACKET)
    parser.add_argument("--single-human-stop-go-queue", type=Path, default=DEFAULT_SINGLE_HUMAN_STOP_GO_QUEUE)
    parser.add_argument("--single-human-stop-go-review", type=Path, default=DEFAULT_SINGLE_HUMAN_STOP_GO_REVIEW)
    parser.add_argument("--single-human-stop-go-progress", type=Path, default=DEFAULT_SINGLE_HUMAN_STOP_GO_PROGRESS)
    parser.add_argument("--single-human-stop-go-export-process", type=Path, default=DEFAULT_SINGLE_HUMAN_STOP_GO_EXPORT_PROCESS)
    parser.add_argument("--single-human-stop-go-roundtrip", type=Path, default=DEFAULT_SINGLE_HUMAN_STOP_GO_ROUNDTRIP)
    parser.add_argument("--single-human-stop-go-operator-runbook", type=Path, default=DEFAULT_SINGLE_HUMAN_STOP_GO_OPERATOR_RUNBOOK)
    parser.add_argument("--caption-stability-policy-impact", type=Path, default=DEFAULT_CAPTION_STABILITY_POLICY_IMPACT)
    parser.add_argument("--caption-policy-reduced-stop-go-review", type=Path, default=DEFAULT_CAPTION_POLICY_REDUCED_STOP_GO_REVIEW)
    parser.add_argument("--caption-policy-reduced-export-combine", type=Path, default=DEFAULT_CAPTION_POLICY_REDUCED_EXPORT_COMBINE)
    parser.add_argument("--caption-policy-reduced-roundtrip", type=Path, default=DEFAULT_CAPTION_POLICY_REDUCED_ROUNDTRIP)
    parser.add_argument("--caption-stability-policy-decision-packet", type=Path, default=DEFAULT_CAPTION_STABILITY_POLICY_DECISION_PACKET)
    parser.add_argument("--caption-stability-policy-decision-record-template", type=Path, default=DEFAULT_CAPTION_STABILITY_POLICY_DECISION_RECORD_TEMPLATE)
    parser.add_argument("--fastconformer-space-text-match-sample", type=Path, default=DEFAULT_FASTCONFORMER_SPACE_TEXT_MATCH_SAMPLE)
    parser.add_argument("--fastconformer-space-text-match-full", type=Path, default=DEFAULT_FASTCONFORMER_SPACE_TEXT_MATCH_FULL)
    parser.add_argument("--legacy-podcast-requeue-preflight", type=Path, default=DEFAULT_LEGACY_PODCAST_REQUEUE_PREFLIGHT)
    parser.add_argument("--gap-closure-queue", type=Path, default=DEFAULT_GAP_CLOSURE_QUEUE)
    parser.add_argument("--listening-runbook", type=Path, default=DEFAULT_LISTENING_RUNBOOK)
    parser.add_argument("--pipeline-map", type=Path, default=DEFAULT_PIPELINE_MAP)
    parser.add_argument("--k2-cleaner-inventory", type=Path, default=DEFAULT_K2_CLEANER_INVENTORY)
    parser.add_argument("--k2-utilization", type=Path, default=DEFAULT_K2_UTILIZATION)
    parser.add_argument("--k2-next-action-queue", type=Path, default=DEFAULT_K2_NEXT_ACTION_QUEUE)
    parser.add_argument("--clean-audio-fallback-readiness-board", type=Path, default=DEFAULT_CLEAN_AUDIO_FALLBACK_READINESS_BOARD)
    parser.add_argument("--youtube-podcast-pipeline-readiness", type=Path, default=DEFAULT_YOUTUBE_PODCAST_PIPELINE_READINESS)
    parser.add_argument("--policy-export-gate-board", type=Path, default=DEFAULT_POLICY_EXPORT_GATE_BOARD)
    parser.add_argument("--audio-clean-automation-scorecard", type=Path, default=DEFAULT_AUDIO_CLEAN_AUTOMATION_SCORECARD)
    parser.add_argument("--audio-tool-runtime-audit", type=Path, default=DEFAULT_AUDIO_TOOL_RUNTIME_AUDIT)
    parser.add_argument("--background-noise-holes-board", type=Path, default=DEFAULT_BACKGROUND_NOISE_HOLES_BOARD)
    parser.add_argument("--closure-action-board", type=Path, default=DEFAULT_CLOSURE_ACTION_BOARD)
    parser.add_argument("--enhanced-audio-review-index", type=Path, default=DEFAULT_ENHANCED_AUDIO_REVIEW_INDEX)
    parser.add_argument("--current-snapshot", type=Path, default=DEFAULT_CURRENT_SNAPSHOT)
    parser.add_argument("--candidate-gate-matrix", type=Path, default=DEFAULT_CANDIDATE_GATE_MATRIX)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    ledger = read_tsv(args.ledger)
    hf_accepted_asr = read_json(args.hf_accepted_asr) if args.hf_accepted_asr.exists() else {}
    tts = read_json(args.tts_rollup)
    queue = read_json(args.acceptance_queue)
    candidate_pool = read_json(args.candidate_pool) if args.candidate_pool.exists() else {}
    podcast_extra = read_tsv(args.podcast_extra) if args.podcast_extra.exists() else []
    hf_summary = read_json(args.hf_visible_summary) if args.hf_visible_summary.exists() else {}
    hf_audio_candidates = read_tsv(args.hf_audio_candidates) if args.hf_audio_candidates.exists() else []
    private_hf_clean_source_readiness = (
        read_json(args.private_hf_clean_source_readiness)
        if args.private_hf_clean_source_readiness.exists()
        else {}
    )
    private_hf_visibility_audit = (
        read_json(args.private_hf_visibility_audit)
        if args.private_hf_visibility_audit.exists()
        else {}
    )
    clean_audio_source_ledger = (
        read_json(args.clean_audio_source_ledger)
        if args.clean_audio_source_ledger.exists()
        else {}
    )
    hf_nepali_audio_leads = read_json(args.hf_nepali_audio_leads) if args.hf_nepali_audio_leads.exists() else {}
    hf_lead_coverage = read_json(args.hf_lead_coverage) if args.hf_lead_coverage.exists() else {}
    hf_machine_clean_candidate_summary = (
        read_json(args.hf_machine_clean_candidate_summary)
        if args.hf_machine_clean_candidate_summary.exists()
        else {}
    )
    hf_machine_clean_unique_audio_manifest = (
        read_json(args.hf_machine_clean_unique_audio_manifest)
        if args.hf_machine_clean_unique_audio_manifest.exists()
        else {}
    )
    hf_machine_clean_cross_source_audio_unique = (
        read_json(args.hf_machine_clean_cross_source_audio_unique)
        if args.hf_machine_clean_cross_source_audio_unique.exists()
        else {}
    )
    hf_machine_clean_provenance_matrix = (
        read_json(args.hf_machine_clean_provenance_matrix)
        if args.hf_machine_clean_provenance_matrix.exists()
        else {}
    )
    hf_machine_clean_unique_audio_review_pack = (
        read_json(args.hf_machine_clean_unique_audio_review_pack)
        if args.hf_machine_clean_unique_audio_review_pack.exists()
        else {}
    )
    hf_machine_clean_unique_audio_review_ui = (
        read_json(args.hf_machine_clean_unique_audio_review_ui)
        if args.hf_machine_clean_unique_audio_review_ui.exists()
        else {}
    )
    hf_machine_clean_unique_audio_review_labels = (
        read_json(args.hf_machine_clean_unique_audio_review_labels)
        if args.hf_machine_clean_unique_audio_review_labels.exists()
        else {}
    )
    hf_infobay_access = read_json(args.hf_infobay_access) if args.hf_infobay_access.exists() else {}
    hf_podcast_code_switch_audit = (
        read_json(args.hf_podcast_code_switch_audit) if args.hf_podcast_code_switch_audit.exists() else {}
    )
    hf_bijay13_podcast_code_switch = (
        read_json(args.hf_bijay13_podcast_code_switch) if args.hf_bijay13_podcast_code_switch.exists() else {}
    )
    sushant_accounting_audit = read_json(args.sushant_accounting_audit) if args.sushant_accounting_audit.exists() else {}
    private_hf_clean_manifest_accounting = (
        read_json(args.private_hf_clean_manifest_accounting)
        if args.private_hf_clean_manifest_accounting.exists()
        else {}
    )
    private_hf_clean_manifest_metadata_mirror = (
        read_json(args.private_hf_clean_manifest_metadata_mirror)
        if args.private_hf_clean_manifest_metadata_mirror.exists()
        else {}
    )
    hf_small_parquet_audio_audit = (
        read_json(args.hf_small_parquet_audio_audit) if args.hf_small_parquet_audio_audit.exists() else {}
    )
    hf_large_parquet_audio_sample = (
        read_json(args.hf_large_parquet_audio_sample) if args.hf_large_parquet_audio_sample.exists() else {}
    )
    hf_lilgoose777_full_audio = (
        read_json(args.hf_lilgoose777_full_audio) if args.hf_lilgoose777_full_audio.exists() else {}
    )
    hf_lilgoose777_audio_quality = (
        read_json(args.hf_lilgoose777_audio_quality) if args.hf_lilgoose777_audio_quality.exists() else {}
    )
    hf_lilgoose777_cross_pcm_dedupe = (
        read_json(args.hf_lilgoose777_cross_pcm_dedupe) if args.hf_lilgoose777_cross_pcm_dedupe.exists() else {}
    )
    hf_lilgoose777_listening_pack = (
        read_json(args.hf_lilgoose777_listening_pack) if args.hf_lilgoose777_listening_pack.exists() else {}
    )
    hf_lilgoose777_listening_labels = (
        read_json(args.hf_lilgoose777_listening_labels) if args.hf_lilgoose777_listening_labels.exists() else {}
    )
    hf_lilgoose777_source_provenance = (
        read_json(args.hf_lilgoose777_source_provenance) if args.hf_lilgoose777_source_provenance.exists() else {}
    )
    hf_public_fallback_additivity = (
        read_json(args.hf_public_fallback_additivity) if args.hf_public_fallback_additivity.exists() else {}
    )
    hf_public_fallback_license = (
        read_json(args.hf_public_fallback_license) if args.hf_public_fallback_license.exists() else {}
    )
    hf_firoj_schema_preflight = read_json(args.hf_firoj_schema_preflight) if args.hf_firoj_schema_preflight.exists() else {}
    hf_firoj_duration_sample = read_json(args.hf_firoj_duration_sample) if args.hf_firoj_duration_sample.exists() else {}
    hf_firoj_sample_text_overlap = (
        read_json(args.hf_firoj_sample_text_overlap) if args.hf_firoj_sample_text_overlap.exists() else {}
    )
    hf_biplov_tts_streamable = (
        read_json(args.hf_biplov_tts_streamable) if args.hf_biplov_tts_streamable.exists() else {}
    )
    hf_bibek_number_speech = (
        read_json(args.hf_bibek_number_speech) if args.hf_bibek_number_speech.exists() else {}
    )
    hf_shunyalabs_nepali_speech = (
        read_json(args.hf_shunyalabs_nepali_speech) if args.hf_shunyalabs_nepali_speech.exists() else {}
    )
    k2_legacy = read_json(args.k2_legacy) if args.k2_legacy.exists() else {}
    youtube_podcast_opportunity = (
        read_json(args.youtube_podcast_opportunity) if args.youtube_podcast_opportunity.exists() else {}
    )
    path_summary = read_json(args.path_summary) if args.path_summary.exists() else {}
    public_leads = read_json(args.public_leads) if args.public_leads.exists() else {}
    public_opportunity = read_json(args.public_opportunity) if args.public_opportunity.exists() else {}
    public_hf_mirrors = read_json(args.public_hf_mirrors) if args.public_hf_mirrors.exists() else {}
    public_hf_metadata = read_json(args.public_hf_metadata) if args.public_hf_metadata.exists() else {}
    public_hf_metadata_durations = read_json(args.public_hf_metadata_durations) if args.public_hf_metadata_durations.exists() else {}
    openslr54 = read_json(args.openslr54) if args.openslr54.exists() else {}
    openslr43 = read_json(args.openslr43) if args.openslr43.exists() else {}
    openslr43_overlap = read_json(args.openslr43_overlap) if args.openslr43_overlap.exists() else {}
    openslr43_listening_pack = read_json(args.openslr43_listening_pack) if args.openslr43_listening_pack.exists() else {}
    common_voice = read_json(args.common_voice) if args.common_voice.exists() else {}
    common_voice_access = read_json(args.common_voice_access) if args.common_voice_access.exists() else {}
    github_audio_index = read_json(args.github_audio_index) if args.github_audio_index.exists() else {}
    github_audio_opportunity = read_json(args.github_audio_opportunity) if args.github_audio_opportunity.exists() else {}
    github_local_tooling_scorecard = (
        read_json(args.github_local_tooling_scorecard)
        if args.github_local_tooling_scorecard.exists()
        else {}
    )
    listening_risk = read_json(args.listening_risk) if args.listening_risk.exists() else {}
    listening_sampling_coverage = (
        read_json(args.listening_sampling_coverage) if args.listening_sampling_coverage.exists() else {}
    )
    listening_audio = read_json(args.listening_audio) if args.listening_audio.exists() else {}
    listening_review_ui = read_json(args.listening_review_ui) if args.listening_review_ui.exists() else {}
    ai4bharat_rasa_duration = read_json(args.ai4bharat_rasa_duration) if args.ai4bharat_rasa_duration.exists() else {}
    indicvoices_audio_probe = (
        read_json(args.ai4bharat_indicvoices_audio_probe) if args.ai4bharat_indicvoices_audio_probe.exists() else {}
    )
    k2_indicvoices_preflight = (
        read_json(args.k2_ai4bharat_indicvoices_preflight) if args.k2_ai4bharat_indicvoices_preflight.exists() else {}
    )
    k2_indicvoices_test_materialization = (
        read_json(args.k2_ai4bharat_indicvoices_test_materialization)
        if args.k2_ai4bharat_indicvoices_test_materialization.exists()
        else {}
    )
    k2_indicvoices_train_shard_materialization = (
        read_json(args.k2_ai4bharat_indicvoices_train_shard_materialization)
        if args.k2_ai4bharat_indicvoices_train_shard_materialization.exists()
        else {}
    )
    k2_indicvoices_materialization_progress = (
        read_json(args.k2_ai4bharat_indicvoices_materialization_progress)
        if args.k2_ai4bharat_indicvoices_materialization_progress.exists()
        else {}
    )
    k2_indicvoices_full_materialization = (
        read_json(args.k2_ai4bharat_indicvoices_full_materialization)
        if args.k2_ai4bharat_indicvoices_full_materialization.exists()
        else {}
    )
    k2_indicvoices_exact_pcm_dedupe = (
        read_json(args.k2_ai4bharat_indicvoices_exact_pcm_dedupe)
        if args.k2_ai4bharat_indicvoices_exact_pcm_dedupe.exists()
        else {}
    )
    k2_indicvoices_text_overlap = (
        read_json(args.k2_ai4bharat_indicvoices_text_overlap)
        if args.k2_ai4bharat_indicvoices_text_overlap.exists()
        else {}
    )
    k2_indicvoices_text_overlap_drop_plan = (
        read_json(args.k2_ai4bharat_indicvoices_text_overlap_drop_plan)
        if args.k2_ai4bharat_indicvoices_text_overlap_drop_plan.exists()
        else {}
    )
    k2_indicvoices_filtered_manifest_build = (
        read_json(args.k2_ai4bharat_indicvoices_filtered_manifest_build)
        if args.k2_ai4bharat_indicvoices_filtered_manifest_build.exists()
        else {}
    )
    k2_indicvoices_filtered_manifest_audit = (
        read_json(args.k2_ai4bharat_indicvoices_filtered_manifest_audit)
        if args.k2_ai4bharat_indicvoices_filtered_manifest_audit.exists()
        else {}
    )
    k2_indicvoices_internal_text_unique = (
        read_json(args.k2_ai4bharat_indicvoices_internal_text_unique)
        if args.k2_ai4bharat_indicvoices_internal_text_unique.exists()
        else {}
    )
    k2_indicvoices_prefinal_package = (
        read_json(args.k2_ai4bharat_indicvoices_prefinal_package)
        if args.k2_ai4bharat_indicvoices_prefinal_package.exists()
        else {}
    )
    k2_indicvoices_prefinal_package_audit = (
        read_json(args.k2_ai4bharat_indicvoices_prefinal_package_audit)
        if args.k2_ai4bharat_indicvoices_prefinal_package_audit.exists()
        else {}
    )
    k2_indicvoices_prefinal_audio_quality = (
        read_json(args.k2_ai4bharat_indicvoices_prefinal_audio_quality)
        if args.k2_ai4bharat_indicvoices_prefinal_audio_quality.exists()
        else {}
    )
    k2_indicvoices_qc_risk_pack = (
        read_json(args.k2_ai4bharat_indicvoices_qc_risk_pack)
        if args.k2_ai4bharat_indicvoices_qc_risk_pack.exists()
        else {}
    )
    k2_indicvoices_qc_risk_labels = (
        read_json(args.k2_ai4bharat_indicvoices_qc_risk_labels)
        if args.k2_ai4bharat_indicvoices_qc_risk_labels.exists()
        else {}
    )
    indicvoices_license_attribution = (
        read_json(args.ai4bharat_indicvoices_license_attribution)
        if args.ai4bharat_indicvoices_license_attribution.exists()
        else {}
    )
    k2_indicvoices_listening_pack = (
        read_json(args.k2_ai4bharat_indicvoices_listening_pack)
        if args.k2_ai4bharat_indicvoices_listening_pack.exists()
        else {}
    )
    k2_indicvoices_listening_labels = (
        read_json(args.k2_ai4bharat_indicvoices_listening_labels)
        if args.k2_ai4bharat_indicvoices_listening_labels.exists()
        else {}
    )
    k2_indicvoices_local_review_audio = (
        read_json(args.k2_ai4bharat_indicvoices_local_review_audio)
        if args.k2_ai4bharat_indicvoices_local_review_audio.exists()
        else {}
    )
    k2_indicvoices_local_review_ui = (
        read_json(args.k2_ai4bharat_indicvoices_local_review_ui)
        if args.k2_ai4bharat_indicvoices_local_review_ui.exists()
        else {}
    )
    k2_indicvoices_strict_listening_alignment = (
        read_json(args.k2_ai4bharat_indicvoices_strict_listening_alignment)
        if args.k2_ai4bharat_indicvoices_strict_listening_alignment.exists()
        else {}
    )
    indicvoices_runbook = read_json(args.ai4bharat_indicvoices_runbook) if args.ai4bharat_indicvoices_runbook.exists() else {}
    indicvoices_acceptance_readiness = (
        read_json(args.ai4bharat_indicvoices_acceptance_readiness)
        if args.ai4bharat_indicvoices_acceptance_readiness.exists()
        else {}
    )
    indicvoices_policy_decision_packet = (
        read_json(args.ai4bharat_indicvoices_policy_decision_packet)
        if args.ai4bharat_indicvoices_policy_decision_packet.exists()
        else {}
    )
    indicvoices_policy_decision_record_template = (
        read_json(args.ai4bharat_indicvoices_policy_decision_record_template)
        if args.ai4bharat_indicvoices_policy_decision_record_template.exists()
        else {}
    )
    candidate_gate_matrix = read_json(args.candidate_gate_matrix) if args.candidate_gate_matrix.exists() else {}
    listening_fingerprints = read_json(args.listening_fingerprints) if args.listening_fingerprints.exists() else {}
    tts_handoff_packaging = read_json(args.tts_handoff_packaging) if args.tts_handoff_packaging.exists() else {}
    tts_prefinal_package = read_json(args.tts_prefinal_package) if args.tts_prefinal_package.exists() else {}
    tts_prefinal_package_audit = (
        read_json(args.tts_prefinal_package_audit) if args.tts_prefinal_package_audit.exists() else {}
    )
    tts_prefinal_audio_quality = (
        read_json(args.tts_prefinal_audio_quality) if args.tts_prefinal_audio_quality.exists() else {}
    )
    tts_qc_risk_listening_pack = (
        read_json(args.tts_qc_risk_listening_pack) if args.tts_qc_risk_listening_pack.exists() else {}
    )
    tts_qc_risk_review_ui = (
        read_json(args.tts_qc_risk_review_ui) if args.tts_qc_risk_review_ui.exists() else {}
    )
    tts_final_acceptance_gate = (
        read_json(args.tts_final_acceptance_gate) if args.tts_final_acceptance_gate.exists() else {}
    )
    k2_handoff_audio_references = (
        read_json(args.k2_handoff_audio_references) if args.k2_handoff_audio_references.exists() else {}
    )
    k2_handoff_audio_fingerprints = (
        read_json(args.k2_handoff_audio_fingerprints) if args.k2_handoff_audio_fingerprints.exists() else {}
    )
    k2_exact_duplicate_drop_plan = (
        read_json(args.k2_exact_duplicate_drop_plan) if args.k2_exact_duplicate_drop_plan.exists() else {}
    )
    k2_audio_unique_manifest_build = (
        read_json(args.k2_audio_unique_manifest_build) if args.k2_audio_unique_manifest_build.exists() else {}
    )
    k2_audio_unique_manifest_audit = (
        read_json(args.k2_audio_unique_manifest_audit) if args.k2_audio_unique_manifest_audit.exists() else {}
    )
    listening_audio_unique_alignment = (
        read_json(args.listening_audio_unique_alignment) if args.listening_audio_unique_alignment.exists() else {}
    )
    listening_review_pack_index = (
        read_json(args.listening_review_pack_index) if args.listening_review_pack_index.exists() else {}
    )
    acceptance_yield_thresholds = (
        read_json(args.acceptance_yield_thresholds) if args.acceptance_yield_thresholds.exists() else {}
    )
    labeling_throughput_forecast = (
        read_json(args.labeling_throughput_forecast) if args.labeling_throughput_forecast.exists() else {}
    )
    shortest_path_labeling_status = (
        read_json(args.shortest_path_labeling_status) if args.shortest_path_labeling_status.exists() else {}
    )
    shortest_path_review_ui_integrity = (
        read_json(args.shortest_path_review_ui_integrity) if args.shortest_path_review_ui_integrity.exists() else {}
    )
    low_risk_review_ui_integrity = (
        read_json(args.low_risk_review_ui_integrity) if args.low_risk_review_ui_integrity.exists() else {}
    )
    available_label_apply_summary = (
        read_json(args.available_label_apply_summary) if args.available_label_apply_summary.exists() else {}
    )
    closure_blocker_board = read_json(args.closure_blocker_board) if args.closure_blocker_board.exists() else {}
    shortest_path_labeling_dashboard = (
        read_json(args.shortest_path_labeling_dashboard) if args.shortest_path_labeling_dashboard.exists() else {}
    )
    post_label_acceptance_checklist = (
        read_json(args.post_label_acceptance_checklist) if args.post_label_acceptance_checklist.exists() else {}
    )
    machine_low_risk_triage = read_json(args.machine_low_risk_triage) if args.machine_low_risk_triage.exists() else {}
    low_risk_backfill = read_json(args.low_risk_backfill) if args.low_risk_backfill.exists() else {}
    low_risk_backfill_status = read_json(args.low_risk_backfill_status) if args.low_risk_backfill_status.exists() else {}
    low_risk_focused_review_packs = (
        read_json(args.low_risk_focused_review_packs) if args.low_risk_focused_review_packs.exists() else {}
    )
    low_risk_labeling_handoff = (
        read_json(args.low_risk_labeling_handoff) if args.low_risk_labeling_handoff.exists() else {}
    )
    low_risk_label_apply_roundtrip = (
        read_json(args.low_risk_label_apply_roundtrip) if args.low_risk_label_apply_roundtrip.exists() else {}
    )
    low_risk_review_now = read_json(args.low_risk_review_now) if args.low_risk_review_now.exists() else {}
    low_risk_review_shards = read_json(args.low_risk_review_shards) if args.low_risk_review_shards.exists() else {}
    low_risk_reviewer_assignments = (
        read_json(args.low_risk_reviewer_assignments) if args.low_risk_reviewer_assignments.exists() else {}
    )
    low_risk_reviewer_progress = (
        read_json(args.low_risk_reviewer_progress) if args.low_risk_reviewer_progress.exists() else {}
    )
    low_risk_reviewer_handoffs = (
        read_json(args.low_risk_reviewer_handoffs) if args.low_risk_reviewer_handoffs.exists() else {}
    )
    low_risk_shard_export_import = (
        read_json(args.low_risk_shard_export_import) if args.low_risk_shard_export_import.exists() else {}
    )
    low_risk_shard_export_import_roundtrip = (
        read_json(args.low_risk_shard_export_import_roundtrip)
        if args.low_risk_shard_export_import_roundtrip.exists()
        else {}
    )
    low_risk_review_shard_merge = (
        read_json(args.low_risk_review_shard_merge) if args.low_risk_review_shard_merge.exists() else {}
    )
    low_risk_shard_merge_roundtrip = (
        read_json(args.low_risk_shard_merge_roundtrip) if args.low_risk_shard_merge_roundtrip.exists() else {}
    )
    low_risk_label_export_process = (
        read_json(args.low_risk_label_export_process) if args.low_risk_label_export_process.exists() else {}
    )
    risk_exclusion_acceptance_checklist = (
        read_json(args.risk_exclusion_acceptance_checklist)
        if args.risk_exclusion_acceptance_checklist.exists()
        else {}
    )
    risk_excluded_package = read_json(args.risk_excluded_package) if args.risk_excluded_package.exists() else {}
    risk_excluded_package_audit = (
        read_json(args.risk_excluded_package_audit) if args.risk_excluded_package_audit.exists() else {}
    )
    risk_excluded_speaker_separation_audit = (
        read_json(args.risk_excluded_speaker_separation_audit)
        if args.risk_excluded_speaker_separation_audit.exists()
        else {}
    )
    risk_exclusion_accounting_preview = (
        read_json(args.risk_exclusion_accounting_preview)
        if args.risk_exclusion_accounting_preview.exists()
        else {}
    )
    risk_exclusion_label_yield_forecast = (
        read_json(args.risk_exclusion_label_yield_forecast)
        if args.risk_exclusion_label_yield_forecast.exists()
        else {}
    )
    risk_exclusion_post_label_decision = (
        read_json(args.risk_exclusion_post_label_decision)
        if args.risk_exclusion_post_label_decision.exists()
        else {}
    )
    low_risk_yield_shortfall_fallback_plan = (
        read_json(args.low_risk_yield_shortfall_fallback_plan)
        if args.low_risk_yield_shortfall_fallback_plan.exists()
        else {}
    )
    machine_label_prefill = read_json(args.machine_label_prefill) if args.machine_label_prefill.exists() else {}
    asr_assisted_machine_label_prefill = (
        read_json(args.asr_assisted_machine_label_prefill)
        if args.asr_assisted_machine_label_prefill.exists()
        else {}
    )
    machine_prefill_exception_review = (
        read_json(args.machine_prefill_exception_review) if args.machine_prefill_exception_review.exists() else {}
    )
    asr_assisted_exception_review = (
        read_json(args.asr_assisted_exception_review) if args.asr_assisted_exception_review.exists() else {}
    )
    machine_prefill_exception_export_process = (
        read_json(args.machine_prefill_exception_export_process)
        if args.machine_prefill_exception_export_process.exists()
        else {}
    )
    machine_prefill_exception_roundtrip = (
        read_json(args.machine_prefill_exception_roundtrip) if args.machine_prefill_exception_roundtrip.exists() else {}
    )
    asr_assisted_exception_export_process = (
        read_json(args.asr_assisted_exception_export_process)
        if args.asr_assisted_exception_export_process.exists()
        else {}
    )
    asr_assisted_exception_roundtrip = (
        read_json(args.asr_assisted_exception_roundtrip) if args.asr_assisted_exception_roundtrip.exists() else {}
    )
    tts_existing_low_risk_snr_backfill = (
        read_json(args.tts_existing_low_risk_snr_backfill)
        if args.tts_existing_low_risk_snr_backfill.exists()
        else {}
    )
    low_risk_machine_audio_evidence = (
        read_json(args.low_risk_machine_audio_evidence) if args.low_risk_machine_audio_evidence.exists() else {}
    )
    background_noise_automation_coverage = (
        read_json(args.background_noise_automation_coverage)
        if args.background_noise_automation_coverage.exists()
        else {}
    )
    secondary_noise_proxy_audit = (
        read_json(args.secondary_noise_proxy_audit)
        if args.secondary_noise_proxy_audit.exists()
        else {}
    )
    stronger_noise_automation_decision = (
        read_json(args.stronger_noise_automation_decision)
        if args.stronger_noise_automation_decision.exists()
        else {}
    )
    stop_go_stronger_noise_probe = (
        read_json(args.stop_go_stronger_noise_probe)
        if args.stop_go_stronger_noise_probe.exists()
        else {}
    )
    stop_go_promising_enhancement_package = (
        read_json(args.stop_go_promising_enhancement_package)
        if args.stop_go_promising_enhancement_package.exists()
        else {}
    )
    stop_go_promising_enhancement_k2_deploy = (
        read_json(args.stop_go_promising_enhancement_k2_deploy)
        if args.stop_go_promising_enhancement_k2_deploy.exists()
        else {}
    )
    stop_go_noisereduce_probe_summary = (
        read_json(args.stop_go_noisereduce_probe_summary)
        if args.stop_go_noisereduce_probe_summary.exists()
        else {}
    )
    stop_go_noisereduce_asr_comparison = (
        read_json(args.stop_go_noisereduce_asr_comparison)
        if args.stop_go_noisereduce_asr_comparison.exists()
        else {}
    )
    stop_go_noisereduce_asr_comparison_summary = (
        read_json(args.stop_go_noisereduce_asr_comparison_summary)
        if args.stop_go_noisereduce_asr_comparison_summary.exists()
        else {}
    )
    deepfilter_noise_probe = read_json(args.deepfilter_noise_probe) if args.deepfilter_noise_probe.exists() else {}
    deepfilter_asr_comparison = read_json(args.deepfilter_asr_comparison) if args.deepfilter_asr_comparison.exists() else {}
    deepfilter_asr_comparison_summary = (
        read_json(args.deepfilter_asr_comparison_summary)
        if args.deepfilter_asr_comparison_summary.exists()
        else {}
    )
    deepfilter_stable_review_packet = (
        read_json(args.deepfilter_stable_review_packet)
        if args.deepfilter_stable_review_packet.exists()
        else {}
    )
    stop_go_enhanced_candidate_review_packet = (
        read_json(args.stop_go_enhanced_candidate_review_packet)
        if args.stop_go_enhanced_candidate_review_packet.exists()
        else {}
    )
    enhanced_audio_review_index = (
        read_json(args.enhanced_audio_review_index)
        if args.enhanced_audio_review_index.exists()
        else {}
    )
    tts_low_risk_backfill_score_merge = (
        read_json(args.tts_low_risk_backfill_score_merge)
        if args.tts_low_risk_backfill_score_merge.exists()
        else {}
    )
    machine_acceptance_frontier = (
        read_json(args.machine_acceptance_frontier) if args.machine_acceptance_frontier.exists() else {}
    )
    machine_acceptance_policy_packet = (
        read_json(args.machine_acceptance_policy_packet) if args.machine_acceptance_policy_packet.exists() else {}
    )
    asr_assisted_single_human_dashboard = (
        read_json(args.asr_assisted_single_human_dashboard)
        if args.asr_assisted_single_human_dashboard.exists()
        else {}
    )
    asr_assisted_hour_accounting_preview = (
        read_json(args.asr_assisted_hour_accounting_preview)
        if args.asr_assisted_hour_accounting_preview.exists()
        else {}
    )
    asr_fail_audit_decision_packet = (
        read_json(args.asr_fail_audit_decision_packet)
        if args.asr_fail_audit_decision_packet.exists()
        else {}
    )
    asr_fail_priority_audit_review = (
        read_json(args.asr_fail_priority_audit_review)
        if args.asr_fail_priority_audit_review.exists()
        else {}
    )
    single_human_review_sequence = (
        read_json(args.single_human_review_sequence)
        if args.single_human_review_sequence.exists()
        else {}
    )
    single_human_staged_export_process = (
        read_json(args.single_human_staged_export_process)
        if args.single_human_staged_export_process.exists()
        else {}
    )
    single_human_staged_roundtrip = (
        read_json(args.single_human_staged_roundtrip)
        if args.single_human_staged_roundtrip.exists()
        else {}
    )
    single_human_post_export_accounting = (
        read_json(args.single_human_post_export_accounting)
        if args.single_human_post_export_accounting.exists()
        else {}
    )
    single_human_residual_decision_packet = (
        read_json(args.single_human_residual_decision_packet)
        if args.single_human_residual_decision_packet.exists()
        else {}
    )
    single_human_stop_go_queue = (
        read_json(args.single_human_stop_go_queue)
        if args.single_human_stop_go_queue.exists()
        else {}
    )
    single_human_stop_go_review = (
        read_json(args.single_human_stop_go_review)
        if args.single_human_stop_go_review.exists()
        else {}
    )
    single_human_stop_go_progress = (
        read_json(args.single_human_stop_go_progress)
        if args.single_human_stop_go_progress.exists()
        else {}
    )
    single_human_stop_go_export_process = (
        read_json(args.single_human_stop_go_export_process)
        if args.single_human_stop_go_export_process.exists()
        else {}
    )
    single_human_stop_go_roundtrip = (
        read_json(args.single_human_stop_go_roundtrip)
        if args.single_human_stop_go_roundtrip.exists()
        else {}
    )
    single_human_stop_go_operator_runbook = (
        read_json(args.single_human_stop_go_operator_runbook)
        if args.single_human_stop_go_operator_runbook.exists()
        else {}
    )
    caption_stability_policy_impact = (
        read_json(args.caption_stability_policy_impact)
        if args.caption_stability_policy_impact.exists()
        else {}
    )
    caption_policy_reduced_stop_go_review = (
        read_json(args.caption_policy_reduced_stop_go_review)
        if args.caption_policy_reduced_stop_go_review.exists()
        else {}
    )
    caption_policy_reduced_export_combine = (
        read_json(args.caption_policy_reduced_export_combine)
        if args.caption_policy_reduced_export_combine.exists()
        else {}
    )
    caption_policy_reduced_roundtrip = (
        read_json(args.caption_policy_reduced_roundtrip)
        if args.caption_policy_reduced_roundtrip.exists()
        else {}
    )
    caption_stability_policy_decision_packet = (
        read_json(args.caption_stability_policy_decision_packet)
        if args.caption_stability_policy_decision_packet.exists()
        else {}
    )
    caption_stability_policy_decision_record_template = (
        read_json(args.caption_stability_policy_decision_record_template)
        if args.caption_stability_policy_decision_record_template.exists()
        else {}
    )
    fastconformer_space_text_match_sample = (
        read_json(args.fastconformer_space_text_match_sample)
        if args.fastconformer_space_text_match_sample.exists()
        else {}
    )
    fastconformer_space_text_match_full = (
        read_json(args.fastconformer_space_text_match_full)
        if args.fastconformer_space_text_match_full.exists()
        else {}
    )
    k2_utilization = read_json(args.k2_utilization) if args.k2_utilization.exists() else {}
    k2_next_action_queue = read_json(args.k2_next_action_queue) if args.k2_next_action_queue.exists() else {}
    clean_audio_fallback_readiness_board = (
        read_json(args.clean_audio_fallback_readiness_board)
        if args.clean_audio_fallback_readiness_board.exists()
        else {}
    )
    policy_export_gate_board = (
        read_json(args.policy_export_gate_board)
        if args.policy_export_gate_board.exists()
        else {}
    )
    audio_clean_automation_scorecard = (
        read_json(args.audio_clean_automation_scorecard)
        if args.audio_clean_automation_scorecard.exists()
        else {}
    )
    audio_tool_runtime_audit = read_json(args.audio_tool_runtime_audit) if args.audio_tool_runtime_audit.exists() else {}
    background_noise_holes_board = (
        read_json(args.background_noise_holes_board)
        if args.background_noise_holes_board.exists()
        else {}
    )
    closure_action_board = read_json(args.closure_action_board) if args.closure_action_board.exists() else {}
    youtube_podcast_pipeline_readiness = (
        read_json(args.youtube_podcast_pipeline_readiness)
        if args.youtube_podcast_pipeline_readiness.exists()
        else {}
    )
    youtube_podcast_source_ledger = (
        read_json(args.youtube_podcast_source_ledger)
        if args.youtube_podcast_source_ledger.exists()
        else {}
    )
    gap_closure_queue = read_json(args.gap_closure_queue) if args.gap_closure_queue.exists() else {}
    gap_closure_rows = {row["item"]: row for row in gap_closure_queue.get("rows", [])}
    indicvoices_gap_row = gap_closure_rows.get("AI4Bharat_IndicVoices_R_Nepali", {})

    asr = ledger_item(ledger, "hf_asr_accepted_base")
    asr_gap = ledger_item(ledger, "current_verified_asr_gap_to_1000")
    sushant = ledger_item(ledger, "hf_sushant_reviewed_subset")
    podcast_extra_hours = round(sum(float(row.get("caption_candidate_hours") or 0.0) for row in podcast_extra), 6)
    podcast_extra_videos = sum(int(row.get("caption_candidate_videos") or 0) for row in podcast_extra)
    podcast_verified = next((lane for lane in tts["lanes"] if lane["lane"] == "podcast_extra_20260613"), None)
    duplicate_surplus_hours = float(k2_handoff_audio_fingerprints.get("exact_pcm_duplicate_surplus_duration_hours") or 0.0)
    fingerprint_adjusted_silver_hours = round(float(tts["verified_nonoverlap_tts_silver_hours"]) - duplicate_surplus_hours, 6)

    generated_at = datetime.now().astimezone().isoformat(timespec="seconds")
    lines = [
        "# Clean audio status report",
        "",
        f"Generated: {generated_at}",
        "",
        "## Headline counts",
        "",
        f"Short answer: **{tts['verified_nonoverlap_tts_silver_hours']}h** are verified TTS silver-pair manifest hours, with an exact-PCM duplicate surplus of **{duplicate_surplus_hours}h** found by the full k2 audio fingerprint audit. The fingerprint-adjusted unique-audio upper bound is **{fingerprint_adjusted_silver_hours}h**, but **{queue['ready_final_tts_base_hours']}h** are final TTS-base-ready because listening labels and final promotion closure are still open. The accepted ASR base is separate at **{asr['hours']}h**.",
        "",
        *line_table(
            ["Counter", "Hours", "Rows / videos", "Meaning"],
            [
                [
                    "Accepted ASR base",
                    asr["hours"],
                    asr["rows_or_videos"],
                    f"HF marker {hf_accepted_asr.get('marker_path_in_repo', 'clean/releases/nepali_asr_clean_accepted_20260511.json')} status={hf_accepted_asr.get('status', 'unknown')}; TTS accounting is separate.",
                ],
                ["ASR gap to 1000h", asr_gap["hours"], asr_gap["rows_or_videos"], "Remaining accepted ASR hours needed."],
                ["Verified TTS silver manifest pairs", tts["verified_nonoverlap_tts_silver_hours"], tts["verified_nonoverlap_tts_silver_rows"], "Non-overlap audio-text pairs passing verifier gates before full audio-fingerprint duplicate removal."],
                ["Fingerprint-adjusted TTS silver upper bound", fingerprint_adjusted_silver_hours, f"{int(tts['verified_nonoverlap_tts_silver_rows']) - int(k2_handoff_audio_fingerprints.get('exact_pcm_duplicate_surplus_rows') or 0)} rows", "Subtracts exact PCM duplicate surplus found in k2 handoff WAVs; still not final TTS base."],
                ["Final TTS-base ready", queue["ready_final_tts_base_hours"], "n/a", "Requires listening labels plus final promotion closure."],
                [
                    "Sushant reviewed subset",
                    sushant_accounting_audit.get("counted_clean_hours", sushant["hours"]),
                    sushant_accounting_audit.get("accepted_audit_dataset", {}).get("rows", sushant["rows_or_videos"]),
                    f"Already uploaded/accepted in ASR base; status={sushant_accounting_audit.get('status', 'known_from_release_marker')}; additive={sushant_accounting_audit.get('additive_clean_hours', 0.0)}h.",
                ],
                [
                    "Podcast extra verified increment",
                    podcast_verified["deduped_new_hours"] if podcast_verified else 0,
                    f"{podcast_verified['deduped_new_rows']} rows" if podcast_verified else "0 rows",
                    f"Verified from {podcast_extra_hours}h / {podcast_extra_videos} native-caption source videos; final TTS-base still needs listening/final promotion.",
                ],
            ],
        ),
        "",
        "## TTS base promotion gate matrix",
        "",
        "This is the current reason the TTS silver pool is still **0h** final TTS base. Machine gates, local review access, and the prefinal audio-unique training package are ready, but human labels plus explicit final promotion closure are still open.",
        "",
        *line_table(
            ["Gate", "Current evidence", "Status for final TTS base"],
            [
                ["silver manifest verifier", f"{tts['verified_nonoverlap_tts_silver_rows']} rows / {tts['verified_nonoverlap_tts_silver_hours']}h", "passed for silver only"],
                ["k2 audio path audit", f"{k2_handoff_audio_references.get('existing_audio_files', 0)} existing / {k2_handoff_audio_references.get('missing_audio_files', 0)} missing files", "passed"],
                ["full-corpus exact PCM dedupe", f"{k2_handoff_audio_fingerprints.get('exact_pcm_duplicate_surplus_rows', 0)} surplus rows removed -> {k2_audio_unique_manifest_build.get('output_rows', 0)} rows / {k2_audio_unique_manifest_build.get('output_hours', 0)}h", "use audio-unique pool"],
                ["listening review pack", f"{listening_review_ui.get('rows', 0)} UI rows; local missing audio={listening_audio.get('missing_audio_files', '')}", "ready"],
                [
                    "human listening labels",
                    f"{tts_final_acceptance_gate.get('unlabeled_rows', '')} unlabeled / {tts_final_acceptance_gate.get('sample_rows', '')} final acceptance rows ({tts_final_acceptance_gate.get('base_unlabeled_rows', '')} base + {tts_final_acceptance_gate.get('qc_risk_unlabeled_rows', '')} QC-risk)",
                    "blocking",
                ],
                ["audio-unique listening alignment", f"{listening_audio_unique_alignment.get('valid_master_rows_against_audio_unique', '')} valid / {listening_audio_unique_alignment.get('stale_master_rows', '')} stale rows", "passed"],
                ["prefinal audio-unique package", f"{tts_prefinal_package_audit.get('manifest_rows', 0)} rows / {tts_prefinal_package_audit.get('duration_hours', 0)}h; relative_paths={tts_prefinal_package_audit.get('relative_audio_path_rows', '')}; absolute_paths={tts_prefinal_package_audit.get('absolute_audio_path_rows', '')}; missing={tts_prefinal_package_audit.get('missing_audio_files', '')}; duplicates={tts_prefinal_package_audit.get('exact_pcm_duplicate_groups', '')}", "staged and audited"],
                ["prefinal machine audio QC", f"{(tts_prefinal_audio_quality.get('overall') or {}).get('audited_rows', '')} rows scanned; {(tts_prefinal_audio_quality.get('overall') or {}).get('risk_rows', '')} machine-risk rows / {(tts_prefinal_audio_quality.get('overall') or {}).get('risk_hours', '')}h; missing={(tts_prefinal_audio_quality.get('overall') or {}).get('missing_audio_files', '')}; decode_errors={(tts_prefinal_audio_quality.get('overall') or {}).get('decode_error_rows', '')}", "review-priority signal"],
                ["supplemental QC-risk review pack", f"{tts_qc_risk_listening_pack.get('sample_rows', '')} rows / {tts_qc_risk_listening_pack.get('sample_hours', '')}h; severe={tts_qc_risk_listening_pack.get('bucket_counts', {}).get('qc_severe_risk', '')}; clipping={tts_qc_risk_listening_pack.get('bucket_counts', {}).get('qc_clipping_risk_balanced', '')}; ui={tts_qc_risk_review_ui.get('status', '')}; missing={tts_qc_risk_listening_pack.get('missing_audio_files', '')}", "ready, labels open"],
                ["final acceptance gate", f"{tts_final_acceptance_gate.get('status', '')}; labels={tts_final_acceptance_gate.get('labeled_rows', '')}/{tts_final_acceptance_gate.get('sample_rows', '')}; final_promotion_closed_lanes={tts_final_acceptance_gate.get('final_packaging_closed_lanes', '')}", "blocking"],
                ["prefinal training audio package", f"{tts_final_acceptance_gate.get('prefinal_training_package_ready_lanes', '')} / {tts_final_acceptance_gate.get('lane_count', '')} lanes; {tts_final_acceptance_gate.get('prefinal_training_package_ready_rows', '')} rows / {tts_final_acceptance_gate.get('prefinal_training_package_ready_hours', '')}h", "ready"],
                ["final promotion closure", f"{tts_handoff_packaging.get('final_packaging_closed_lanes', '')} / {tts_handoff_packaging.get('lane_count', '')} lanes; ready hours={tts_handoff_packaging.get('ready_final_tts_base_hours', '')}", "blocking"],
            ],
        ),
        "",
        "### Listening review pack index",
        "",
        f"Unified review-pack index: **{listening_review_pack_index.get('active_pack_rows', 0)}** active acceptance packs, **{listening_review_pack_index.get('active_required_label_rows', 0)}** required label rows, **{listening_review_pack_index.get('active_labeled_rows', 0)}** labeled, **{listening_review_pack_index.get('active_unlabeled_rows', 0)}** unlabeled, **{listening_review_pack_index.get('active_missing_audio_files', 0)}** missing audio files, **{listening_review_pack_index.get('active_missing_review_html_files', 0)}** missing review HTML files, **{listening_review_pack_index.get('active_missing_review_sheet_files', 0)}** missing sheets, and **{listening_review_pack_index.get('active_missing_label_summary_files', 0)}** missing label summaries. The shortest practical path currently needs **{listening_review_pack_index.get('shortest_path_unlabeled_rows', 0)}** labels across `{', '.join(listening_review_pack_index.get('shortest_path_groups', []))}` and covers **{listening_review_pack_index.get('shortest_path_unlockable_hours', 0)}h** of staged/candidate audio before policy and acceptance decisions.",
        "",
        *line_table(
            ["Group", "Packs", "Unlockable h", "Rows", "Labeled", "Unlabeled", "Missing audio", "Blockers"],
            [
                [
                    row.get("group", ""),
                    row.get("pack_count", 0),
                    row.get("unlockable_hours", 0),
                    row.get("required_label_rows", 0),
                    row.get("labeled_rows", 0),
                    row.get("unlabeled_rows", 0),
                    row.get("missing_audio_files", 0),
                    row.get("blocker_class", ""),
                ]
                for row in listening_review_pack_index.get("group_rows", [])
            ],
        ),
        "",
        "### Acceptance yield thresholds",
        "",
        f"Threshold view: current accepted clean audio is **{acceptance_yield_thresholds.get('accepted_clean_hours', 0)}h**, so the base gap is **{acceptance_yield_thresholds.get('base_gap_hours', 0)}h**. The shortest active label path covers **{acceptance_yield_thresholds.get('shortest_path_hours', 0)}h** across **{acceptance_yield_thresholds.get('shortest_path_label_rows', 0)}** labels; if silver and IndicVoices realize the same keep rate, the required yield is **{acceptance_yield_thresholds.get('shortest_path_equal_yield_required_pct', 0)}%**, about **{acceptance_yield_thresholds.get('shortest_path_equal_yield_approx_label_rows', 0)}** keep labels out of that 960-row path.",
        "",
        *line_table(
            ["Scenario", "Required yield", "Approx labels", "Can reach", "Note"],
            [
                [
                    row.get("scenario", ""),
                    f"{row.get('required_yield_pct', '')}%" if row.get("required_yield_pct", "") != "" else "",
                    row.get("approx_required_label_rows", ""),
                    row.get("can_reach_1000", ""),
                    row.get("note", ""),
                ]
                for row in acceptance_yield_thresholds.get("rows", [])
            ],
        ),
        "",
        "### 1000h closure blocker board",
        "",
        f"Closure board: accepted clean audio is **{closure_blocker_board.get('accepted_clean_hours', 0)}h** against the 1000h target. Full audio-unique TTS silver would bring the total to **{closure_blocker_board.get('projected_after_full_audio_unique_tts_silver_hours', 0)}h**, leaving **{closure_blocker_board.get('gap_after_full_audio_unique_tts_silver_hours', 0)}h**; the shortest-path labels are **{(closure_blocker_board.get('shortest_path_label_status') or {}).get('labeled_rows', 0)} / {(closure_blocker_board.get('shortest_path_label_status') or {}).get('total_rows', 0)}** with **{(closure_blocker_board.get('shortest_path_label_status') or {}).get('exported_files_present', 0)}** exported label files present.",
        "",
        *line_table(
            ["Rank", "Item", "Hours", "Owner", "Status", "Blocking gates", "Labels", "Next action"],
            [
                [
                    row.get("rank", ""),
                    row.get("item", ""),
                    row.get("hours", ""),
                    row.get("owner", ""),
                    row.get("status", ""),
                    ",".join(row.get("blocking_gates", [])),
                    f"{row.get('labeled_rows', '')}/{row.get('label_rows', '')}" if row.get("label_rows", "") != "" else "",
                    row.get("next_action", ""),
                ]
                for row in closure_blocker_board.get("rows", [])
            ],
        ),
        "",
        "### Machine low-risk 1000h triage",
        "",
        f"Machine-QC triage status: **{machine_low_risk_triage.get('status', '')}**. The no-risk-flag slices total **{machine_low_risk_triage.get('combined_machine_low_risk_hours', 0)}h**; if those slices were accepted after labels/policy/final accounting, projected clean audio would be **{machine_low_risk_triage.get('projected_hours_if_machine_low_risk_accepted', 0)}h**, a **{machine_low_risk_triage.get('projected_surplus_if_machine_low_risk_accepted', 0)}h** surplus over 1000. Counted hours added by this triage remain **{machine_low_risk_triage.get('counted_clean_hours_added', 0)}h**.",
        "",
        *line_table(
            ["Source", "Candidate h", "Risk h", "Low-risk h", "Low-risk rows", "Blockers"],
            [
                [
                    row.get("source", ""),
                    row.get("candidate_hours", ""),
                    row.get("machine_risk_hours", ""),
                    row.get("machine_low_risk_hours", ""),
                    row.get("machine_low_risk_rows", ""),
                    ",".join(row.get("acceptance_blockers", [])),
                ]
                for row in machine_low_risk_triage.get("sources", [])
            ],
        ),
        "",
        f"Decision implication: {machine_low_risk_triage.get('decision_implication', '')}",
        "",
        "### Low-risk backfill review packs",
        "",
        f"Backfill status: **{low_risk_backfill.get('status', '')}**. Existing random review already has **{low_risk_backfill.get('tts_existing_low_risk_rows', 0)} / {low_risk_backfill.get('tts_existing_random_rows', 0)}** TTS low-risk rows and **{low_risk_backfill.get('indic_existing_low_risk_rows', 0)} / {low_risk_backfill.get('indic_existing_random_rows', 0)}** IndicVoices low-risk rows. To preserve the original sample depth while excluding machine-risk rows, the new focused backfill adds **{low_risk_backfill.get('total_backfill_rows', 0)}** labels: **{low_risk_backfill.get('tts_backfill_rows', 0)}** TTS and **{low_risk_backfill.get('indic_backfill_rows', 0)}** IndicVoices.",
        f"Backfill label status: **{low_risk_backfill_status.get('overall_status', 'unknown')}**, **{low_risk_backfill_status.get('labeled_rows', 0)} / {low_risk_backfill_status.get('total_rows', 0)}** labeled, **{low_risk_backfill_status.get('exported_files_present', 0)}** exported label files present, **{low_risk_backfill_status.get('missing_audio_files', 0)}** missing audio files.",
        f"Focused low-risk review packs: **{low_risk_focused_review_packs.get('status', '')}**, focused rows **{low_risk_focused_review_packs.get('total_focused_rows', 0)}**, machine-risk rows excluded from these UIs **{low_risk_focused_review_packs.get('total_risk_rows_excluded', 0)}**, missing audio **{low_risk_focused_review_packs.get('total_missing_audio_files', 0)}**.",
        f"Focused low-risk labeling handoff: **{low_risk_labeling_handoff.get('status', '')}**, **{low_risk_labeling_handoff.get('labeled_low_risk_rows', 0)} / {low_risk_labeling_handoff.get('required_low_risk_label_rows', 0)}** low-risk rows labeled, expected candidate hours **{low_risk_labeling_handoff.get('candidate_hours', 0)}h**, required keep rate **{low_risk_labeling_handoff.get('required_keep_pct', 0)}%**, exported files present **{low_risk_labeling_handoff.get('exported_files_present', 0)}**.",
        f"Focused low-risk label-apply roundtrip: **{low_risk_label_apply_roundtrip.get('status', '')}**, **{low_risk_label_apply_roundtrip.get('ok_job_rows', 0)} / {low_risk_label_apply_roundtrip.get('job_rows', 0)}** jobs ok, synthetic rows to update **{low_risk_label_apply_roundtrip.get('rows_to_update', 0)} / {low_risk_label_apply_roundtrip.get('expected_label_rows', 0)}**, missing label rows **{low_risk_label_apply_roundtrip.get('missing_label_rows', 0)}**, duplicate label keys **{low_risk_label_apply_roundtrip.get('duplicate_label_keys', 0)}**.",
        f"Review-now index: **{low_risk_review_now.get('status', '')}**, **{low_risk_review_now.get('labeled_rows', 0)} / {low_risk_review_now.get('review_rows', 0)}** rows labeled, HTML `{str(args.low_risk_review_now).replace('.json', '.html')}`.",
        f"Parallel review shards: **{low_risk_review_shards.get('status', '')}**, **{low_risk_review_shards.get('shard_rows', 0)}** shard pages over **{low_risk_review_shards.get('review_rows', 0)}** rows. Shard merge status: **{low_risk_review_shard_merge.get('status', '')}**, missing shard exports **{low_risk_review_shard_merge.get('missing_shard_exports', 0)}**.",
        f"Reviewer assignments: **{low_risk_reviewer_assignments.get('status', '')}**, **{low_risk_reviewer_assignments.get('reviewers', 0)}** reviewers, estimated parallel clock time **{low_risk_reviewer_assignments.get('estimated_clock_hours_if_parallel_at_90s_per_row', 0)}h** at 90s/row.",
        f"Reviewer progress: **{low_risk_reviewer_progress.get('status', '')}**, **{low_risk_reviewer_progress.get('labeled_rows', 0)} / {low_risk_reviewer_progress.get('assigned_rows', 0)}** rows labeled, missing shard exports **{low_risk_reviewer_progress.get('missing_shard_exports', 0)}**, remaining reviewer-hours **{low_risk_reviewer_progress.get('estimated_remaining_reviewer_hours_at_90s_per_row', 0)}** at 90s/row.",
        f"Reviewer handoff pages: **{low_risk_reviewer_handoffs.get('status', '')}**, index `{low_risk_reviewer_handoffs.get('index_html', '')}`.",
        f"Downloaded export import helper: **{low_risk_shard_export_import.get('status', '')}**, expected exports **{low_risk_shard_export_import.get('expected_exports', 0)}**, ready to copy **{low_risk_shard_export_import.get('ready_to_copy', 0)}**, missing source **{low_risk_shard_export_import.get('missing_source', 0)}**, ambiguous exact sources **{low_risk_shard_export_import.get('ambiguous_multiple_sources', 0)}**, renamed duplicate sources **{low_risk_shard_export_import.get('renamed_duplicate_sources', 0)}**.",
        f"Safe label export processor: **{low_risk_label_export_process.get('status', '')}**, expected exports **{low_risk_label_export_process.get('expected_exports', 0)}**, destination present **{low_risk_label_export_process.get('destination_present', 0)}**, complete set **{low_risk_label_export_process.get('complete_export_set', '')}**, apply returncode **{low_risk_label_export_process.get('apply_returncode', '')}**.",
        f"Downloaded export import roundtrip: **{low_risk_shard_export_import_roundtrip.get('status', '')}**, synthetic copied exports **{low_risk_shard_export_import_roundtrip.get('import_copied', 0)}**, synthetic apply rows **{low_risk_shard_export_import_roundtrip.get('apply_rows_to_update', 0)}**.",
        f"Shard merge roundtrip: **{low_risk_shard_merge_roundtrip.get('status', '')}**, synthetic merge rows **{low_risk_shard_merge_roundtrip.get('merge_merged_rows', 0)}**, synthetic apply rows to update **{low_risk_shard_merge_roundtrip.get('apply_rows_to_update', 0)}**.",
        f"Machine label prefill: **{machine_label_prefill.get('status', '')}**, all-pass proposals **{machine_label_prefill.get('machine_all_pass_rows', 0)} / {machine_label_prefill.get('rows', 0)}** rows, human-required rows **{machine_label_prefill.get('human_required_rows', 0)}**, human-required fields **{machine_label_prefill.get('human_required_fields', 0)}**. Field pass counts: audio_clean **{(machine_label_prefill.get('field_pass_counts') or {}).get('label_audio_clean', 0)}**, text_match **{(machine_label_prefill.get('field_pass_counts') or {}).get('label_text_match', 0)}**, single_speaker **{(machine_label_prefill.get('field_pass_counts') or {}).get('label_single_speaker', 0)}**, speaker_suitable_tts **{(machine_label_prefill.get('field_pass_counts') or {}).get('label_speaker_suitable_tts', 0)}**. Policy: proposal only; not auto-applied.",
        f"ASR-assisted machine prefill: **{asr_assisted_machine_label_prefill.get('status', '')}**, ASR pass applied **{asr_assisted_machine_label_prefill.get('asr_text_match_pass_applied', 0)}**, ASR fail flagged **{asr_assisted_machine_label_prefill.get('asr_text_match_fail_flagged', 0)}**, ASR uncertain **{asr_assisted_machine_label_prefill.get('asr_text_match_uncertain', 0)}**, all-pass proposals **{asr_assisted_machine_label_prefill.get('machine_all_pass_rows', 0)} / {asr_assisted_machine_label_prefill.get('rows', 0)}**, human-required rows **{asr_assisted_machine_label_prefill.get('human_required_rows', 0)}**, human-required fields **{asr_assisted_machine_label_prefill.get('human_required_fields', 0)}**.",
        f"Machine-prefill exception review: **{machine_prefill_exception_review.get('status', '')}**, exception rows **{machine_prefill_exception_review.get('human_exception_rows', 0)}**, all-pass audit sample **{machine_prefill_exception_review.get('audit_sample_rows', 0)}**, missing audio **{machine_prefill_exception_review.get('exception_missing_audio_files', 0)} + {machine_prefill_exception_review.get('audit_missing_audio_files', 0)}**, exception HTML `{machine_prefill_exception_review.get('exception_html', '')}`.",
        f"ASR-assisted exception review: **{asr_assisted_exception_review.get('status', '')}**, exception rows **{asr_assisted_exception_review.get('human_exception_rows', 0)}**, all-pass proposals **{asr_assisted_exception_review.get('machine_all_pass_rows', 0)}**, human fields **{asr_assisted_exception_review.get('human_required_fields', 0)}**, missing audio **{asr_assisted_exception_review.get('exception_missing_audio_files', 0)} + {asr_assisted_exception_review.get('audit_missing_audio_files', 0)}**, exception HTML `{asr_assisted_exception_review.get('exception_html', '')}`.",
        f"Machine-prefill exception export process: **{machine_prefill_exception_export_process.get('status', '')}**, real exception export exists **{machine_prefill_exception_export_process.get('exception_export_exists', '')}**, output rows **{machine_prefill_exception_export_process.get('output_rows', 0)}**, missing exception rows **{machine_prefill_exception_export_process.get('missing_exception_rows', 0)}**, missing human fields **{machine_prefill_exception_export_process.get('missing_human_fields', 0)}**.",
        f"Machine-prefill roundtrip audit: **{machine_prefill_exception_roundtrip.get('status', '')}**, synthetic rows **{machine_prefill_exception_roundtrip.get('synthetic_rows', 0)}**, synthetic fields **{machine_prefill_exception_roundtrip.get('synthetic_filled_fields', 0)}**, process status **{machine_prefill_exception_roundtrip.get('process_status', '')}**, preview files missing **{len(machine_prefill_exception_roundtrip.get('missing_preview_files', []))}**.",
        f"ASR-assisted exception export process: **{asr_assisted_exception_export_process.get('status', '')}**, real exception export exists **{asr_assisted_exception_export_process.get('exception_export_exists', '')}**, output rows **{asr_assisted_exception_export_process.get('output_rows', 0)}**, missing exception rows **{asr_assisted_exception_export_process.get('missing_exception_rows', 0)}**, missing human fields **{asr_assisted_exception_export_process.get('missing_human_fields', 0)}**.",
        f"ASR-assisted roundtrip audit: **{asr_assisted_exception_roundtrip.get('status', '')}**, synthetic rows **{asr_assisted_exception_roundtrip.get('synthetic_rows', 0)}**, synthetic fields **{asr_assisted_exception_roundtrip.get('synthetic_filled_fields', 0)}**, process status **{asr_assisted_exception_roundtrip.get('process_status', '')}**, preview files missing **{len(asr_assisted_exception_roundtrip.get('missing_preview_files', []))}**.",
        f"TTS existing low-risk SNR backfill: **{tts_existing_low_risk_snr_backfill.get('status', '')}**, input missing SNR rows **{tts_existing_low_risk_snr_backfill.get('missing_snr_rows_in_input', 0)}**, score rows **{tts_existing_low_risk_snr_backfill.get('basic_score_rows', 0)}**, unavailable/no-silent-frame rows **{tts_existing_low_risk_snr_backfill.get('snr_unavailable_no_silent_frames_rows', 0)}**, unresolved **{tts_existing_low_risk_snr_backfill.get('unresolved_snr_rows', 0)}**.",
        f"Low-risk machine audio evidence: **{low_risk_machine_audio_evidence.get('status', '')}**, rows **{low_risk_machine_audio_evidence.get('rows', 0)}**, machine audio-clean pass **{low_risk_machine_audio_evidence.get('machine_audio_clean_pass_rows', 0)}**, human audio-clean exceptions **{low_risk_machine_audio_evidence.get('human_audio_clean_exception_rows', 0)}**, missing prefill rows **{low_risk_machine_audio_evidence.get('missing_prefill_rows', 0)}**.",
        f"Background-noise automation coverage: **{background_noise_automation_coverage.get('status', '')}**, represented candidate hours **{background_noise_automation_coverage.get('represented_candidate_hours', 0)}**, machine audio-clean represented hours **{background_noise_automation_coverage.get('machine_audio_clean_pass_represented_hours', 0)}** (**{background_noise_automation_coverage.get('machine_audio_clean_pass_represented_pct', 0)}%**), human audio-clean exception represented hours **{background_noise_automation_coverage.get('human_audio_clean_exception_represented_hours', 0)}**, metric-gap exposure **{background_noise_automation_coverage.get('metric_gap_represented_hours', 0)}h**, threshold-exception exposure **{background_noise_automation_coverage.get('threshold_exception_represented_hours', 0)}h**.",
        f"Secondary noise proxy audit: **{secondary_noise_proxy_audit.get('status', '')}**, rows **{secondary_noise_proxy_audit.get('rows', 0)}**, read errors **{secondary_noise_proxy_audit.get('read_error_rows', 0)}**, flagged rows **{secondary_noise_proxy_audit.get('secondary_proxy_flagged_rows', 0)}**, flagged represented hours **{secondary_noise_proxy_audit.get('secondary_proxy_flagged_represented_hours', 0)}h** (**{secondary_noise_proxy_audit.get('secondary_proxy_flagged_represented_pct', 0)}%**), machine-pass flagged hours **{secondary_noise_proxy_audit.get('machine_audio_clean_pass_flagged_represented_hours', 0)}h**, exception flagged hours **{secondary_noise_proxy_audit.get('human_audio_exception_flagged_represented_hours', 0)}h**.",
        f"Stronger noise automation decision: **{stronger_noise_automation_decision.get('status', '')}**, next automated target **{(stronger_noise_automation_decision.get('recommended_next_run') or {}).get('rows', 0)}** stop/go rows / **{(stronger_noise_automation_decision.get('recommended_next_run') or {}).get('represented_hours', 0)}h**, current stronger queue secondary-flag exposure **{(stronger_noise_automation_decision.get('stronger_queue') or {}).get('stop_go_secondary_flagged_represented_hours', 0)}h**. Usable env audit: local DeepFilter **{((stronger_noise_automation_decision.get('module_availability') or {}).get('usable_env_audit') or {}).get('local_deepfilter_ready', '')}**, k2 noisereduce **{((stronger_noise_automation_decision.get('module_availability') or {}).get('usable_env_audit') or {}).get('k2_noisereduce_ready', '')}**, k2 pyannote **{((stronger_noise_automation_decision.get('module_availability') or {}).get('usable_env_audit') or {}).get('k2_pyannote_ready', '')}**; counted clean hours remain **{stronger_noise_automation_decision.get('counted_clean_hours', 0)}h**.",
        f"Stop/go stronger-noise probe: **{stop_go_stronger_noise_probe.get('status', '')}**, probed **{stop_go_stronger_noise_probe.get('rows', 0)}** secondary-flagged rows / **{stop_go_stronger_noise_probe.get('represented_hours', 0)}h**, promising enhancement follow-up **{stop_go_stronger_noise_probe.get('promising_rows', 0)}** rows / **{stop_go_stronger_noise_probe.get('promising_hours', 0)}h**, raw-preferred by probe **{stop_go_stronger_noise_probe.get('raw_preferred_rows', 0)}** rows / **{stop_go_stronger_noise_probe.get('raw_preferred_hours', 0)}h**, read errors **{stop_go_stronger_noise_probe.get('read_error_rows', 0)}**. Counted clean hours remain **{stop_go_stronger_noise_probe.get('counted_clean_hours', 0)}h**.",
        f"Stop/go promising enhancement package: **{stop_go_promising_enhancement_package.get('status', '')}**, packaged **{stop_go_promising_enhancement_package.get('rows', 0)}** rows / **{stop_go_promising_enhancement_package.get('represented_hours', 0)}h**, missing audio **{stop_go_promising_enhancement_package.get('missing_audio_files', 0)}**, remote root `{stop_go_promising_enhancement_package.get('remote_root', '')}`.",
        f"k2 noisereduce deployment/run: **{stop_go_promising_enhancement_k2_deploy.get('status', '')}**, remote manifest rows **{(stop_go_promising_enhancement_k2_deploy.get('remote') or {}).get('manifest_rows', 0)}**, remote audio files **{(stop_go_promising_enhancement_k2_deploy.get('remote') or {}).get('audio_files', 0)}**, output summary exists **{(stop_go_promising_enhancement_k2_deploy.get('remote') or {}).get('expected_summary_exists', False)}**, counted clean hours **{stop_go_promising_enhancement_k2_deploy.get('counted_clean_hours', 0)}h**.",
        f"k2 noisereduce result summary: **{stop_go_noisereduce_probe_summary.get('status', '')}**, candidate for ASR/artifact follow-up **{stop_go_noisereduce_probe_summary.get('candidate_rows', 0)}** rows / **{stop_go_noisereduce_probe_summary.get('candidate_hours', 0)}h**, artifact-risk raw-preferred **{stop_go_noisereduce_probe_summary.get('artifact_risk_rows', 0)}** rows / **{stop_go_noisereduce_probe_summary.get('artifact_risk_hours', 0)}h**. Counted clean hours remain **{stop_go_noisereduce_probe_summary.get('counted_clean_hours', 0)}h**.",
        f"DeepFilter noise probe: **{deepfilter_noise_probe.get('status', '')}**, top flagged rows **{deepfilter_noise_probe.get('input_rows', 0)}** / **{deepfilter_noise_probe.get('represented_hours', 0)}h**, candidates for ASR/artifact follow-up **{deepfilter_noise_probe.get('candidate_rows', 0)}** rows / **{deepfilter_noise_probe.get('candidate_hours', 0)}h**, raw preferred/no clear gain **{deepfilter_noise_probe.get('no_clear_gain_rows', 0)}** rows / **{deepfilter_noise_probe.get('no_clear_gain_hours', 0)}h**, counted clean hours **{deepfilter_noise_probe.get('counted_clean_hours', 0)}h**.",
        f"DeepFilter raw-vs-enhanced ASR comparison: sheet **{deepfilter_asr_comparison.get('status', '')}**, **{deepfilter_asr_comparison.get('candidate_rows', 0)}** candidate pairs / **{deepfilter_asr_comparison.get('represented_hours', 0)}h**, missing audio **{deepfilter_asr_comparison.get('missing_audio_files', 0)}**. FastConformer summary **{deepfilter_asr_comparison_summary.get('status', '')}**, DeepFilter ASR better **{deepfilter_asr_comparison_summary.get('enhanced_asr_better_rows', 0)}** rows / **{deepfilter_asr_comparison_summary.get('enhanced_asr_better_hours', 0)}h**, raw ASR better **{deepfilter_asr_comparison_summary.get('raw_asr_better_rows', 0)}** rows / **{deepfilter_asr_comparison_summary.get('raw_asr_better_hours', 0)}h**, ties **{deepfilter_asr_comparison_summary.get('asr_tie_rows', 0)}** rows / **{deepfilter_asr_comparison_summary.get('asr_tie_hours', 0)}h**. Counted clean hours remain **{deepfilter_asr_comparison_summary.get('counted_clean_hours', 0)}h**.",
        f"DeepFilter stable side-by-side review packet: **{deepfilter_stable_review_packet.get('status', '')}**, **{deepfilter_stable_review_packet.get('rows', 0)}** rows / **{deepfilter_stable_review_packet.get('represented_hours', 0)}h**, excluded raw-better **{deepfilter_stable_review_packet.get('excluded_rows', 0)}** rows / **{deepfilter_stable_review_packet.get('excluded_hours', 0)}h**, missing audio **{deepfilter_stable_review_packet.get('missing_audio_files', 0)}**, counted clean hours **{deepfilter_stable_review_packet.get('counted_clean_hours', 0)}h**.",
        f"Noisereduce raw-vs-enhanced ASR comparison: sheet **{stop_go_noisereduce_asr_comparison.get('status', '')}**, **{stop_go_noisereduce_asr_comparison.get('candidate_rows', 0)}** candidate pairs / **{stop_go_noisereduce_asr_comparison.get('represented_hours', 0)}h**, missing audio **{stop_go_noisereduce_asr_comparison.get('missing_audio_files', 0)}**. FastConformer summary **{stop_go_noisereduce_asr_comparison_summary.get('status', '')}**, enhanced ASR better **{stop_go_noisereduce_asr_comparison_summary.get('enhanced_asr_better_rows', 0)}** rows / **{stop_go_noisereduce_asr_comparison_summary.get('enhanced_asr_better_hours', 0)}h**, raw ASR better **{stop_go_noisereduce_asr_comparison_summary.get('raw_asr_better_rows', 0)}** rows / **{stop_go_noisereduce_asr_comparison_summary.get('raw_asr_better_hours', 0)}h**, ties **{stop_go_noisereduce_asr_comparison_summary.get('asr_tie_rows', 0)}** rows / **{stop_go_noisereduce_asr_comparison_summary.get('asr_tie_hours', 0)}h**. Counted clean hours remain **{stop_go_noisereduce_asr_comparison_summary.get('counted_clean_hours', 0)}h**.",
        f"Enhanced candidate review packet: **{stop_go_enhanced_candidate_review_packet.get('status', '')}**, side-by-side rows **{stop_go_enhanced_candidate_review_packet.get('rows', 0)}** / **{stop_go_enhanced_candidate_review_packet.get('represented_hours', 0)}h**, ready review **{stop_go_enhanced_candidate_review_packet.get('review_ready_rows', 0)}** rows / **{stop_go_enhanced_candidate_review_packet.get('review_ready_hours', 0)}h**, still text-fail **{stop_go_enhanced_candidate_review_packet.get('enhanced_still_text_fail_rows', 0)}** rows / **{stop_go_enhanced_candidate_review_packet.get('enhanced_still_text_fail_hours', 0)}h**, missing audio **{stop_go_enhanced_candidate_review_packet.get('missing_audio_files', 0)}**, counted clean hours **{stop_go_enhanced_candidate_review_packet.get('counted_clean_hours', 0)}h**.",
        f"Enhanced audio review index: **{enhanced_audio_review_index.get('status', '')}**, lanes **{enhanced_audio_review_index.get('lanes', 0)}**, primary side-by-side review **{enhanced_audio_review_index.get('total_primary_review_rows', 0)}** rows / **{enhanced_audio_review_index.get('total_primary_review_hours', 0)}h**, candidate exposure **{enhanced_audio_review_index.get('total_candidate_rows', 0)}** rows / **{enhanced_audio_review_index.get('total_candidate_hours', 0)}h**, missing audio **{enhanced_audio_review_index.get('missing_audio_files', 0)}**, counted clean hours **{enhanced_audio_review_index.get('counted_clean_hours', 0)}h**.",
        f"TTS low-risk backfill score merge: **{tts_low_risk_backfill_score_merge.get('status', '')}**, rows **{tts_low_risk_backfill_score_merge.get('rows', 0)}**, missing basic rows **{tts_low_risk_backfill_score_merge.get('missing_basic_rows', 0)}**, missing AST event rows **{tts_low_risk_backfill_score_merge.get('missing_event_rows', 0)}**, audio-clean pass under threshold **{tts_low_risk_backfill_score_merge.get('audio_clean_pass_rows_under_prefill_threshold', 0)}**, exceptions **{tts_low_risk_backfill_score_merge.get('audio_clean_exception_rows_under_prefill_threshold', 0)}**.",
        f"Machine acceptance frontier: **{machine_acceptance_frontier.get('status', '')}**, machine-proposed keep **{machine_acceptance_frontier.get('machine_proposed_keep_rows', 0)}** rows / **{machine_acceptance_frontier.get('machine_proposed_keep_represented_hours', 0)}h**, human exceptions **{machine_acceptance_frontier.get('human_exception_rows', 0)}** rows / **{machine_acceptance_frontier.get('human_exception_represented_hours', 0)}h**, exception keep needed **{machine_acceptance_frontier.get('exception_keep_needed_after_machine_proposed_hours', 0)}h**, success checkpoint **{machine_acceptance_frontier.get('success_stop_index_if_all_reviewed_keep', 0)}** rows / **{machine_acceptance_frontier.get('queue_review_fields_through_success_stop', 0)}** fields, counted final TTS-base **{machine_acceptance_frontier.get('counted_final_tts_base_hours', 0)}h**.",
        f"Machine acceptance policy packet: **{machine_acceptance_policy_packet.get('status', '')}**, audit sample **{machine_acceptance_policy_packet.get('audit_sample_rows', 0)}** rows / **{machine_acceptance_policy_packet.get('audit_sample_hours', 0)}h**, missing audio **{machine_acceptance_policy_packet.get('audit_missing_audio_files', 0)}**, decision closed **{machine_acceptance_policy_packet.get('policy_decision_closed', '')}**, counted final TTS-base **{machine_acceptance_policy_packet.get('counted_final_tts_base_hours', 0)}h**, template `{machine_acceptance_policy_packet.get('decision_record_template', '')}`.",
        f"ASR-assisted single-human dashboard: **{asr_assisted_single_human_dashboard.get('status', '')}**, exception rows **{asr_assisted_single_human_dashboard.get('exception_rows', 0)}**, field decisions **{asr_assisted_single_human_dashboard.get('human_required_fields', 0)}**, machine-prefilled fields **{asr_assisted_single_human_dashboard.get('machine_prefilled_field_decisions', 0)} / {asr_assisted_single_human_dashboard.get('total_possible_field_decisions', 0)}** (**{asr_assisted_single_human_dashboard.get('machine_prefilled_field_decision_pct', 0)}%**), policy-unset fields **{asr_assisted_single_human_dashboard.get('policy_unset_field_decisions', 0)}**, represented route **{asr_assisted_single_human_dashboard.get('represented_candidate_hours', 0)}h**, ASR-fail priority **{asr_assisted_single_human_dashboard.get('asr_fail_priority_rows', 0)}** rows / **{asr_assisted_single_human_dashboard.get('asr_fail_priority_represented_hours', 0)}h**, audio-clean human exception exposure **{asr_assisted_single_human_dashboard.get('human_audio_clean_exception_represented_hours', 0)}h**, normal row+audit estimate **{(asr_assisted_single_human_dashboard.get('time_estimates_hours') or {}).get('normal_row_plus_audit', 0)}h**, dashboard `{asr_assisted_single_human_dashboard.get('dashboard_html', '')}`.",
        f"ASR-assisted hour accounting preview: **{asr_assisted_hour_accounting_preview.get('status', '')}**, represented candidate hours **{asr_assisted_hour_accounting_preview.get('represented_candidate_hours', 0)}**, estimated machine all-pass hours **{asr_assisted_hour_accounting_preview.get('machine_all_pass_represented_hours', 0)}**, estimated human-exception hours **{asr_assisted_hour_accounting_preview.get('human_exception_represented_hours', 0)}**, all-keep total **{asr_assisted_hour_accounting_preview.get('preview_total_if_all_keep', 0)}h**, ASR-fail-rejected total **{asr_assisted_hour_accounting_preview.get('preview_total_if_asr_fail_rejected', 0)}h**.",
        f"ASR-fail audit decision packet: **{asr_fail_audit_decision_packet.get('status', '')}**, fail rows **{asr_fail_audit_decision_packet.get('fail_rows', 0)}**, fail represented hours **{asr_fail_audit_decision_packet.get('fail_represented_hours', 0)}**, minimum ASR-fail hours to keep **{asr_fail_audit_decision_packet.get('minimum_asr_fail_hours_to_keep', 0)}** (**{asr_fail_audit_decision_packet.get('minimum_asr_fail_keep_rate_pct', 0)}%**), priority audit rows **{asr_fail_audit_decision_packet.get('first_audit_rows_needed_by_priority', 0)}**.",
        f"ASR-fail priority audit review: **{asr_fail_priority_audit_review.get('status', '')}**, review rows **{asr_fail_priority_audit_review.get('review_rows', 0)}**, represented hours **{asr_fail_priority_audit_review.get('represented_hours', 0)}**, margin over keep target **{asr_fail_priority_audit_review.get('represented_hours_margin', 0)}**, missing audio **{asr_fail_priority_audit_review.get('missing_audio_files', 0)}**, review HTML `{asr_fail_priority_audit_review.get('review_html', '')}`.",
        f"Single-human review sequence: **{single_human_review_sequence.get('status', '')}**, total rows **{single_human_review_sequence.get('total_rows', 0)}**, total fields **{single_human_review_sequence.get('total_field_decisions', 0)}**, stage 1 **{(single_human_review_sequence.get('stage_1') or {}).get('rows', 0)}** rows / **{(single_human_review_sequence.get('stage_1') or {}).get('field_decisions', 0)}** fields / **{(single_human_review_sequence.get('stage_1') or {}).get('represented_hours', 0)}h**, stage 2 **{(single_human_review_sequence.get('stage_2') or {}).get('rows', 0)}** rows / **{(single_human_review_sequence.get('stage_2') or {}).get('field_decisions', 0)}** fields, duplicate keys **{single_human_review_sequence.get('duplicate_exception_keys', 0)}**, staged review missing audio **{single_human_review_sequence.get('review_missing_audio_files', 0)}**, HTML `{single_human_review_sequence.get('review_html', '')}`.",
        f"Single-human staged export process: **{single_human_staged_export_process.get('status', '')}**, real export exists **{single_human_staged_export_process.get('exception_export_exists', '')}**, output rows **{single_human_staged_export_process.get('output_rows', 0)}**, missing rows **{single_human_staged_export_process.get('missing_exception_rows', 0)}**, missing fields **{single_human_staged_export_process.get('missing_human_fields', 0)}**.",
        f"Single-human staged roundtrip: **{single_human_staged_roundtrip.get('status', '')}**, synthetic rows **{single_human_staged_roundtrip.get('synthetic_rows', 0)}**, synthetic fields **{single_human_staged_roundtrip.get('synthetic_filled_fields', 0)}**, process status **{single_human_staged_roundtrip.get('process_status', '')}**, preview files missing **{len(single_human_staged_roundtrip.get('missing_preview_files', []))}**.",
        f"Single-human post-export accounting preview: **{single_human_post_export_accounting.get('status', '')}**, real export exists **{single_human_post_export_accounting.get('exception_export_exists', '')}**, keep **{single_human_post_export_accounting.get('keep_represented_hours', 0)}h**, reject **{single_human_post_export_accounting.get('reject_represented_hours', 0)}h**, undecided **{single_human_post_export_accounting.get('undecided_represented_hours', 0)}h**, keep-only total **{single_human_post_export_accounting.get('preview_total_if_keep_only', 0)}h**.",
        f"Single-human residual decision packet: **{single_human_residual_decision_packet.get('status', '')}**, open decisions **{single_human_residual_decision_packet.get('open_field_decisions', 0)}**, stage 1 **{single_human_residual_decision_packet.get('stage_1_open_decisions', 0)}**, stage 2 **{single_human_residual_decision_packet.get('stage_2_open_decisions', 0)}**, text-match **{(single_human_residual_decision_packet.get('field_counts') or {}).get('label_text_match', 0)}** / audio-clean **{(single_human_residual_decision_packet.get('field_counts') or {}).get('label_audio_clean', 0)}** / TTS-speaker **{(single_human_residual_decision_packet.get('field_counts') or {}).get('label_speaker_suitable_tts', 0)}**. ASR-fail text decisions **{next((row.get('open_decisions', 0) for row in single_human_residual_decision_packet.get('residual_groups', []) if row.get('reason') == 'asr_fail_text_mismatch_policy_or_listen'), 0)}**, ASR-uncertain text decisions **{next((row.get('open_decisions', 0) for row in single_human_residual_decision_packet.get('residual_groups', []) if row.get('reason') == 'asr_uncertain_text_match_listen'), 0)}**, YouTube audio-threshold decisions **{next((row.get('open_decisions', 0) for row in single_human_residual_decision_packet.get('residual_groups', []) if row.get('reason') == 'youtube acoustic metrics are present but outside low-risk pass threshold'), 0)}**.",
        f"Single-human stop/go queue: **{single_human_stop_go_queue.get('status', '')}**, machine all-pass **{single_human_stop_go_queue.get('machine_all_pass_represented_hours', 0)}h**, exception keep needed **{single_human_stop_go_queue.get('exception_keep_needed_after_machine_all_pass_hours', 0)}h**, success checkpoint row **{single_human_stop_go_queue.get('success_stop_index_if_all_reviewed_keep', 0)}** / **{single_human_stop_go_queue.get('queue_review_fields_through_success_stop', 0)}** fields, fallback trigger row **{single_human_stop_go_queue.get('fallback_trigger_index_if_all_reviewed_reject', 0)}** if rejects reach **{single_human_stop_go_queue.get('fallback_trigger_cumulative_reject_hours', 0)}h** over the **{single_human_stop_go_queue.get('reject_budget_hours', 0)}h** reject budget, secondary-noise flagged queue rows **{(single_human_stop_go_queue.get('secondary_noise_proxy_counts') or {}).get('secondary_proxy_flagged', 0)}** / **{single_human_stop_go_queue.get('secondary_noise_flagged_represented_hours', 0)}h**.",
        f"Single-human stop/go review UI: **{single_human_stop_go_review.get('status', '')}**, rows **{single_human_stop_go_review.get('review_rows', 0)}**, open decisions **{single_human_stop_go_review.get('open_field_decisions', 0)}**, missing audio **{single_human_stop_go_review.get('ui_missing_audio_files', 0)}**, HTML `{single_human_stop_go_review.get('review_html', '')}`, expected export `{single_human_stop_go_review.get('expected_review_export', '')}`.",
        f"Single-human stop/go progress: **{single_human_stop_go_progress.get('status', '')}**, export exists **{single_human_stop_go_progress.get('exception_export_exists', '')}**, filled fields **{single_human_stop_go_progress.get('filled_human_fields', 0)}**, missing fields **{single_human_stop_go_progress.get('missing_human_fields', 0)}**, kept exception hours **{single_human_stop_go_progress.get('keep_exception_represented_hours', 0)}h**, rejected exception hours **{single_human_stop_go_progress.get('reject_exception_represented_hours', 0)}h**, keep remaining **{single_human_stop_go_progress.get('keep_exception_hours_remaining_to_target', 0)}h**, reject budget remaining **{single_human_stop_go_progress.get('reject_budget_hours_remaining', 0)}h**, fallback required **{single_human_stop_go_progress.get('fallback_required_now', '')}**.",
        f"Single-human stop/go export process: **{single_human_stop_go_export_process.get('status', '')}**, real export exists **{single_human_stop_go_export_process.get('exception_export_exists', '')}**, output rows **{single_human_stop_go_export_process.get('output_rows', 0)}**, missing rows **{single_human_stop_go_export_process.get('missing_exception_rows', 0)}**, missing fields **{single_human_stop_go_export_process.get('missing_human_fields', 0)}**.",
        f"Single-human stop/go roundtrip: **{single_human_stop_go_roundtrip.get('status', '')}**, synthetic rows **{single_human_stop_go_roundtrip.get('synthetic_rows', 0)}**, synthetic fields **{single_human_stop_go_roundtrip.get('synthetic_filled_fields', 0)}**, process status **{single_human_stop_go_roundtrip.get('process_status', '')}**, preview files missing **{len(single_human_stop_go_roundtrip.get('missing_preview_files', []))}**.",
        f"Single-human stop/go operator runbook: **{single_human_stop_go_operator_runbook.get('status', '')}**, operator **{single_human_stop_go_operator_runbook.get('operator', '')}**, workflow **{single_human_stop_go_operator_runbook.get('workflow', '')}**, review rows **{(single_human_stop_go_operator_runbook.get('review_scope') or {}).get('review_rows', 0)}**, open fields **{(single_human_stop_go_operator_runbook.get('review_scope') or {}).get('open_field_decisions', 0)}**, export exists **{(single_human_stop_go_operator_runbook.get('current_state') or {}).get('real_export_exists', '')}**, runbook `audio_cleaning/catalog/single_human_stop_go_operator_runbook_20260614.md`.",
        f"Caption-stability policy impact: **{caption_stability_policy_impact.get('status', '')}**, text-only rows waivable if policy accepted **{caption_stability_policy_impact.get('text_only_rows_waivable_if_policy_accepted', 0)}** / **{caption_stability_policy_impact.get('text_only_represented_hours_waivable_if_policy_accepted', 0)}h**, remaining rows **{caption_stability_policy_impact.get('remaining_review_rows_after_policy', 0)}** / **{caption_stability_policy_impact.get('remaining_field_decisions_after_policy', 0)}** fields / **{caption_stability_policy_impact.get('remaining_represented_hours_after_policy', 0)}h**, keep needed after policy **{caption_stability_policy_impact.get('exception_keep_needed_after_caption_policy_hours', 0)}h**. This is policy impact only, not applied.",
        f"Caption-policy reduced stop/go review: **{caption_policy_reduced_stop_go_review.get('status', '')}**, reduced rows **{caption_policy_reduced_stop_go_review.get('reduced_review_rows', 0)}**, remaining fields **{caption_policy_reduced_stop_go_review.get('remaining_field_decisions', 0)}**, text-match seed rows **{caption_policy_reduced_stop_go_review.get('waived_text_match_seed_rows', 0)}**, missing audio **{caption_policy_reduced_stop_go_review.get('ui_missing_audio_files', 0)}**, HTML `{caption_policy_reduced_stop_go_review.get('review_html', '')}`, expected reduced export `{caption_policy_reduced_stop_go_review.get('expected_reduced_export', '')}`.",
        f"Caption-policy reduced export combine: **{caption_policy_reduced_export_combine.get('status', '')}**, reduced export exists **{caption_policy_reduced_export_combine.get('reduced_export_exists', '')}**, seed rows **{caption_policy_reduced_export_combine.get('seed_rows', 0)}**, reduced export rows **{caption_policy_reduced_export_combine.get('reduced_export_rows', 0)}**, combined rows **{caption_policy_reduced_export_combine.get('combined_rows', 0)} / {caption_policy_reduced_export_combine.get('expected_combined_rows', 0)}**, combined export `{caption_policy_reduced_export_combine.get('combined_export', '')}`.",
        f"Caption-policy reduced roundtrip audit: **{caption_policy_reduced_roundtrip.get('status', '')}**, synthetic reduced rows **{caption_policy_reduced_roundtrip.get('synthetic_reduced_rows', 0)}**, synthetic fields **{caption_policy_reduced_roundtrip.get('synthetic_filled_fields', 0)}**, combine status **{caption_policy_reduced_roundtrip.get('combine_status', '')}**, combined rows **{caption_policy_reduced_roundtrip.get('combine_combined_rows', 0)} / {caption_policy_reduced_roundtrip.get('combine_expected_combined_rows', 0)}**, process status **{caption_policy_reduced_roundtrip.get('process_status', '')}**, process missing fields **{caption_policy_reduced_roundtrip.get('process_missing_human_fields', 0)}**.",
        f"Caption-stability policy decision packet: **{caption_stability_policy_decision_packet.get('status', '')}**, decision closed **{caption_stability_policy_decision_packet.get('policy_decision_closed', '')}**, counted hours **{caption_stability_policy_decision_packet.get('counted_clean_hours', 0)}**, allowed decisions **{len(caption_stability_policy_decision_packet.get('decision_options', []))}**, template `{caption_stability_policy_decision_packet.get('decision_record_template', '')}`.",
        f"Caption-stability policy decision record template: **{caption_stability_policy_decision_record_template.get('status', '')}**, policy **{caption_stability_policy_decision_record_template.get('policy_name', '')}**, allowed decisions **{', '.join(caption_stability_policy_decision_record_template.get('allowed_decisions', []))}**.",
        "Background-noise automation status: machine gates already use SNR where present, music/noise/speech event scores, silence/clipping/level checks, VAD/speech-ratio proxies, and speaker-separation metadata. These can prefill `label_audio_clean` and route risk rows; counted TTS-base hours still need explicit acceptance policy plus exception/audit review because subtle noise, music beds, and overlap can escape classifiers.",
        f"Automation tool split: audio-clean triage uses `score_audio_basic.py` plus `score_audio_events_ast.py`; FastConformer is kept separate for text-match triage only. HF check found public model `{(background_noise_automation_coverage.get('hf_fastconformer_provenance') or {}).get('public_model', '')}` and public space `{(background_noise_automation_coverage.get('hf_fastconformer_provenance') or {}).get('public_space', '')}`; public ampixa FastConformer model count was **{(background_noise_automation_coverage.get('hf_fastconformer_provenance') or {}).get('ampixa_public_fastconformer_models_checked', '')}**.",
        f"Audio-clean automation scorecard: **{audio_clean_automation_scorecard.get('status', '')}**, tools **{audio_clean_automation_scorecard.get('tool_count', 0)}**, represented route **{audio_clean_automation_scorecard.get('represented_candidate_hours', 0)}h**, automated audio-clean pass evidence **{audio_clean_automation_scorecard.get('machine_audio_clean_pass_hours', 0)}h**, machine all-pass keep candidates **{audio_clean_automation_scorecard.get('machine_proposed_keep_hours', 0)}h**, automation countable now **{audio_clean_automation_scorecard.get('automation_countable_clean_hours_now', 0)}h**. Labels here mean `{audio_clean_automation_scorecard.get('what_labels_mean_here', '')}`.",
        f"FastConformer Space text-match sample: **{fastconformer_space_text_match_sample.get('status', '')}**, completed **{fastconformer_space_text_match_sample.get('completed_rows', 0)} / {fastconformer_space_text_match_sample.get('selected_rows', 0)}** rows from **{fastconformer_space_text_match_sample.get('eligible_text_match_rows', 0)}** eligible text-match exceptions in **{fastconformer_space_text_match_sample.get('elapsed_seconds', 0)}s**; pass **{fastconformer_space_text_match_sample.get('machine_pass_text_match', 0)}**, uncertain **{fastconformer_space_text_match_sample.get('uncertain_human_text_check', 0)}**, fail **{fastconformer_space_text_match_sample.get('machine_fail_text_mismatch', 0)}**.",
        f"FastConformer Space text-match full run: **{fastconformer_space_text_match_full.get('status', '')}**, completed **{fastconformer_space_text_match_full.get('completed_rows', 0)} / {fastconformer_space_text_match_full.get('eligible_text_match_rows', 0)}** eligible text-match exceptions in **{fastconformer_space_text_match_full.get('elapsed_seconds', 0)}s**; pass **{fastconformer_space_text_match_full.get('machine_pass_text_match', 0)}**, uncertain **{fastconformer_space_text_match_full.get('uncertain_human_text_check', 0)}**, fail **{fastconformer_space_text_match_full.get('machine_fail_text_mismatch', 0)}**. If policy accepts CER<=0.08 ASR-pass rows, text-match human decisions drop by **{fastconformer_space_text_match_full.get('machine_pass_text_match', 0)}**; fail rows still need reject/audit policy.",
        "",
        "### Risk-exclusion post-label decision",
        "",
        f"Post-label decision: **{risk_exclusion_post_label_decision.get('status', '')}**, decision **{risk_exclusion_post_label_decision.get('decision', '')}**, labels **{risk_exclusion_post_label_decision.get('labeled_rows', 0)} / {risk_exclusion_post_label_decision.get('total_rows', 0)}**, approximate required keep rows **{risk_exclusion_post_label_decision.get('approximate_required_keep_rows', 0)}**, required keep rate **{risk_exclusion_post_label_decision.get('required_keep_pct', 0)}%**, projected all-keep total **{risk_exclusion_post_label_decision.get('projected_total_if_all_keep', 0)}h**, all-keep surplus **{risk_exclusion_post_label_decision.get('surplus_if_all_keep', 0)}h**.",
        "",
        *line_table(
            ["Item", "Candidate h", "Required keep %", "Approx keep rows", "Labels", "Keep", "Reject", "Review", "Decision"],
            [
                [
                    row.get("item", ""),
                    row.get("candidate_hours", ""),
                    row.get("required_keep_pct", ""),
                    row.get("approx_required_keep_rows", ""),
                    f"{row.get('labeled_rows', '')} / {row.get('total_rows', '')}" if row.get("total_rows", "") != "" else "",
                    row.get("keep_rows", ""),
                    row.get("reject_rows", ""),
                    row.get("review_rows", ""),
                    row.get("decision", ""),
                ]
                for row in risk_exclusion_post_label_decision.get("rows", [])
            ],
        ),
        "",
        "### k2 next-action queue",
        "",
        f"k2 queue status: **{k2_next_action_queue.get('status', '')}**. k2 ready **{k2_next_action_queue.get('k2_ready', '')}**, utilization **{k2_next_action_queue.get('k2_utilization_state', '')}**, idle **{k2_next_action_queue.get('k2_idle_pct', '')}%**, active clean jobs **{k2_next_action_queue.get('active_clean_audio_job_lines', '')}**. Low-risk labels are **{k2_next_action_queue.get('low_risk_labeled_rows', 0)} / {k2_next_action_queue.get('low_risk_total_rows', 0)}**, missing shard exports **{k2_next_action_queue.get('missing_shard_exports', 0)}**. Immediately runnable k2 fallback rows **{k2_next_action_queue.get('immediately_runnable_k2_rows', 0)}**, guarded k2 rows **{k2_next_action_queue.get('guarded_k2_rows', 0)}**, label-blocked rows **{k2_next_action_queue.get('label_blocked_rows', 0)}**, policy-blocked rows **{k2_next_action_queue.get('policy_blocked_rows', 0)}**.",
        "",
        *line_table(
            ["Rank", "Item", "Class", "Candidate h", "k2 compute", "Approval", "Status", "Blocking gates", "Next action"],
            [
                [
                    row.get("rank", ""),
                    row.get("item", ""),
                    row.get("class", ""),
                    row.get("candidate_hours", ""),
                    row.get("k2_compute_required", ""),
                    row.get("approval_required", ""),
                    row.get("status", ""),
                    ",".join(row.get("blocking_gates", [])),
                    row.get("next_action", ""),
                ]
                for row in k2_next_action_queue.get("rows", [])
            ],
        ),
        "",
        f"Clean-audio fallback readiness board: **{clean_audio_fallback_readiness_board.get('status', '')}**. Recommended order: `{', '.join(clean_audio_fallback_readiness_board.get('recommended_order', []))}`. HF estimated fallback **{clean_audio_fallback_readiness_board.get('hf_estimated_combined_fresh_hours', 0)}h** can cover post-silver gap by estimate **{clean_audio_fallback_readiness_board.get('hf_estimate_can_cover_post_silver_gap', '')}**, but countable after current license policy is **{clean_audio_fallback_readiness_board.get('hf_countable_after_license_policy_hours', 0)}h** and can cover **{clean_audio_fallback_readiness_board.get('hf_can_cover_post_silver_gap_after_license_policy', '')}**.",
        f"Policy/export gate board: **{policy_export_gate_board.get('status', '')}**, real exports present **{policy_export_gate_board.get('real_exports_present', 0)} / {policy_export_gate_board.get('expected_real_exports', 0)}**, policy decisions closed **{policy_export_gate_board.get('policy_decisions_closed', 0)} / {policy_export_gate_board.get('policy_decisions_expected', 0)}**, synthetic exports present **{policy_export_gate_board.get('synthetic_exports_present', 0)}**, synthetic exports counted **{policy_export_gate_board.get('synthetic_exports_counted', 0)}**, final TTS-base ready **{policy_export_gate_board.get('final_tts_base_ready_hours', 0)}h**.",
        f"Audio-tool runtime audit: **{audio_tool_runtime_audit.get('status', '')}**, OK runtimes **{audio_tool_runtime_audit.get('ok_runtime_count', 0)} / {audio_tool_runtime_audit.get('runtime_count', 0)}**, k2 checked **{audio_tool_runtime_audit.get('k2_checked', '')}**, local DeepFilter ready **{audio_tool_runtime_audit.get('local_deepfilter_ready', '')}**, k2 noisereduce ready **{audio_tool_runtime_audit.get('k2_noisereduce_ready', '')}**, k2 pyannote ready **{audio_tool_runtime_audit.get('k2_pyannote_ready', '')}**, local Silero/ONNX ready **{audio_tool_runtime_audit.get('local_silero_onnx_ready', '')}**, counted clean **{audio_tool_runtime_audit.get('counted_clean_hours', 0)}h**.",
        f"Background-noise holes board: **{background_noise_holes_board.get('status', '')}**, route **{background_noise_holes_board.get('represented_candidate_hours', 0)}h**, full-route secondary flagged **{background_noise_holes_board.get('full_route_secondary_flagged_hours', 0)}h**, stop/go flagged **{background_noise_holes_board.get('stop_go_secondary_flagged_rows', 0)} rows / {background_noise_holes_board.get('stop_go_secondary_flagged_hours', 0)}h**, machine-pass-but-flagged **{background_noise_holes_board.get('stop_go_machine_pass_but_flagged_hours', 0)}h**, counted clean **{background_noise_holes_board.get('current_counted_clean_hours', 0)}h**.",
        f"1000h closure action board: **{closure_action_board.get('status', '')}**, accepted clean now **{closure_action_board.get('accepted_clean_hours_now', 0)}h**, gap **{closure_action_board.get('accepted_gap_now_hours', 0)}h**, ranked actions **{closure_action_board.get('ranked_action_count', 0)}**, single-human review **{closure_action_board.get('single_human_review_rows', 0)} rows / {closure_action_board.get('single_human_open_fields', 0)} fields**, estimated **{closure_action_board.get('single_human_estimated_hours', 0)}h**, all-keep total **{closure_action_board.get('single_human_all_keep_total_hours', 0)}h**, countable from actions now **{closure_action_board.get('counted_clean_hours_from_actions_now', 0)}h**.",
        f"YouTube/podcast pipeline readiness: **{youtube_podcast_pipeline_readiness.get('status', '')}**. Cleaner root `{youtube_podcast_pipeline_readiness.get('pipeline_root', '')}` is **{youtube_podcast_pipeline_readiness.get('pipeline_root_status', '')}**, runtime files **{youtube_podcast_pipeline_readiness.get('required_runtime_files_present', 0)} / {youtube_podcast_pipeline_readiness.get('required_runtime_files_expected', 0)}**, handoffs **{youtube_podcast_pipeline_readiness.get('handoffs_present', 0)} / {youtube_podcast_pipeline_readiness.get('handoffs_expected', 0)}**, k2 idle **{youtube_podcast_pipeline_readiness.get('k2_idle_pct', '')}%**, immediate runnable k2 rows **{youtube_podcast_pipeline_readiness.get('immediately_runnable_k2_rows', '')}**, guarded rows **{youtube_podcast_pipeline_readiness.get('guarded_k2_rows', '')}**. Primary blocker: **{youtube_podcast_pipeline_readiness.get('primary_blocker', '')}**.",
        f"YouTube/podcast guarded fallback: guarded YouTube **{youtube_podcast_pipeline_readiness.get('guarded_youtube_status', '')}**, **{youtube_podcast_pipeline_readiness.get('guarded_youtube_selected_videos', 0)}** videos / **{youtube_podcast_pipeline_readiness.get('guarded_youtube_estimated_clean_hours', 0)}h** estimated clean; legacy podcast **{youtube_podcast_pipeline_readiness.get('legacy_podcast_status', '')}**, conservative **{youtube_podcast_pipeline_readiness.get('legacy_podcast_conservative_requeue_hours', 0)}h**. Generated/stable captions and FastConformer text agreement remain transcript evidence, not audio-clean acceptance.",
        f"YouTube/podcast source ledger: **{youtube_podcast_source_ledger.get('status', '')}**, **{youtube_podcast_source_ledger.get('row_count', 0)}** pools, potential clean hours **{youtube_podcast_source_ledger.get('potential_clean_hours_total', 0)}h**, potential clean hours without guarded approval **{youtube_podcast_source_ledger.get('potential_clean_hours_without_guarded', 0)}h**, counted final TTS-base **{youtube_podcast_source_ledger.get('counted_final_tts_base_hours', 0)}h**. k2 ready **{youtube_podcast_source_ledger.get('k2_ready', '')}**, handoffs **{youtube_podcast_source_ledger.get('k2_handoffs_present', 0)} / {youtube_podcast_source_ledger.get('k2_handoffs_expected', 0)}**, active clean jobs **{youtube_podcast_source_ledger.get('active_clean_audio_job_lines', 0)}**.",
        "",
        *line_table(
            ["Pack", "Rows", "Labeled", "Unlabeled", "Export exists", "Missing audio", "Review HTML"],
            [
                [
                    row.get("pack", ""),
                    row.get("rows", ""),
                    row.get("labeled_rows", ""),
                    row.get("unlabeled_rows", ""),
                    row.get("exported_labels_exists", ""),
                    row.get("missing_audio_files", ""),
                    row.get("review_html", ""),
                ]
                for row in low_risk_backfill_status.get("rows", [])
            ],
        ),
        "",
        *line_table(
            ["Apply job", "Expected rows", "Rows to update", "Missing", "Duplicates", "Status"],
            [
                [
                    row.get("name", ""),
                    row.get("expected_rows", ""),
                    row.get("rows_to_update", ""),
                    len(row.get("missing_label_rows", [])),
                    len(row.get("duplicate_label_keys", [])),
                    row.get("status", ""),
                ]
                for row in low_risk_label_apply_roundtrip.get("jobs", [])
            ],
        ),
        "",
        *line_table(
            ["Focused pack", "Rows", "Excluded risk rows", "Missing audio", "Review HTML", "Expected export"],
            [
                [
                    row.get("name", ""),
                    row.get("focused_rows", ""),
                    row.get("risk_rows_excluded", ""),
                    row.get("missing_audio_files", ""),
                    row.get("review_html", ""),
                    row.get("expected_export", ""),
                ]
                for row in (low_risk_focused_review_packs.get("packs", {}) or {}).values()
            ],
        ),
        "",
        *line_table(
            ["Low-risk order", "Pack", "Required rows", "Non-low-risk rows in sheet", "Labeled", "Export exists", "Status", "Expected export"],
            [
                [
                    row.get("order", ""),
                    row.get("name", ""),
                    row.get("low_risk_rows_required", ""),
                    row.get("non_low_risk_rows_in_sheet", ""),
                    row.get("labeled_low_risk_rows", ""),
                    row.get("export_exists", ""),
                    row.get("status", ""),
                    row.get("expected_export", ""),
                ]
                for row in low_risk_labeling_handoff.get("rows", [])
            ],
        ),
        "",
        "### Risk-exclusion acceptance checklist",
        "",
        f"Risk-exclusion acceptance status: **{risk_exclusion_acceptance_checklist.get('status', '')}**. Strategy `{risk_exclusion_acceptance_checklist.get('strategy', '')}` would project **{risk_exclusion_acceptance_checklist.get('projected_hours_if_accepted', 0)}h** if all low-risk slices pass, but counted hours added remain **{risk_exclusion_acceptance_checklist.get('counted_clean_hours_added', 0)}h**.",
        f"Risk-excluded package audit: **{risk_excluded_package_audit.get('status', '')}**, package status **{risk_excluded_package.get('status', '')}**, rows **{risk_excluded_package_audit.get('manifest_rows', 0)}**, hours **{risk_excluded_package_audit.get('duration_hours', 0)}**, missing audio **{risk_excluded_package_audit.get('missing_audio_files', 0)}**, duplicate groups **{risk_excluded_package_audit.get('exact_pcm_duplicate_groups', 0)}**.",
        f"Speaker separation audit: **{risk_excluded_speaker_separation_audit.get('status', '')}**, speaker-id rows **{risk_excluded_speaker_separation_audit.get('speaker_id_rows', 0)} / {risk_excluded_speaker_separation_audit.get('rows', 0)}**, diarized-span rows **{risk_excluded_speaker_separation_audit.get('diarized_span_rows', 0)}**, corpus-speaker rows **{risk_excluded_speaker_separation_audit.get('indicvoices_rows', 0)}**, human single-speaker labels still required **{risk_excluded_speaker_separation_audit.get('human_single_speaker_label_required_rows', 0)}**.",
        f"Accounting preview: **{risk_exclusion_accounting_preview.get('status', '')}**, counted added now **{risk_exclusion_accounting_preview.get('counted_clean_hours_added_now', 0)}h**, preview total if gates close **{risk_exclusion_accounting_preview.get('preview_total_hours_if_all_gates_close', 0)}h**, preview surplus **{risk_exclusion_accounting_preview.get('preview_surplus_hours_if_all_gates_close', 0)}h**.",
        f"Label-yield forecast: **{risk_exclusion_label_yield_forecast.get('status', '')}**, required aggregate keep rate **{risk_exclusion_label_yield_forecast.get('aggregate_required_keep_pct', 0)}%**, low-risk review rows **{sum(row.get('review_rows', 0) for row in risk_exclusion_label_yield_forecast.get('groups', []))}**, projected total from labeled rate **{risk_exclusion_label_yield_forecast.get('projected_total_from_labeled_rate', 0)}h**.",
        f"Low-risk shortfall fallback plan: **{low_risk_yield_shortfall_fallback_plan.get('status', '')}**, all-keep surplus **{low_risk_yield_shortfall_fallback_plan.get('all_keep_surplus_hours', 0)}h**, required keep rate **{low_risk_yield_shortfall_fallback_plan.get('required_low_risk_keep_pct', 0)}%**, fallback pools remain **{low_risk_yield_shortfall_fallback_plan.get('counted_clean_hours_added_now', 0)}h counted**.",
        "",
        *line_table(
            ["Keep %", "Projected h", "Shortfall h", "Recommended fallback"],
            [
                [
                    row.get("low_risk_keep_pct", ""),
                    row.get("projected_total_hours", ""),
                    row.get("shortfall_hours", ""),
                    row.get("recommended_fallback", ""),
                ]
                for row in low_risk_yield_shortfall_fallback_plan.get("scenarios", [])
                if row.get("low_risk_keep_pct") in {100.0, 97.422, 95.0, 90.0}
            ],
        ),
        "",
        *line_table(
            ["Item", "Hours", "State", "Open gates"],
            [
                [
                    row.get("item", ""),
                    row.get("candidate_hours", ""),
                    row.get("state", ""),
                    ",".join(row.get("open_gates", [])),
                ]
                for row in risk_exclusion_acceptance_checklist.get("items", [])
            ],
        ),
        "",
        "### Post-label acceptance checklist",
        "",
        f"Post-label acceptance status: **{post_label_acceptance_checklist.get('status', 'unknown')}**. This checklist is the promotion guard after labels are exported/applied; it does not count hours by itself.",
        "",
        *line_table(
            ["Item", "Hours", "State", "Open gates", "Accept if"],
            [
                [
                    row.get("item", ""),
                    row.get("candidate_hours", ""),
                    row.get("post_label_acceptance_state", ""),
                    ",".join(row.get("open_gates", [])),
                    row.get("accept_if", ""),
                ]
                for row in post_label_acceptance_checklist.get("items", [])
            ],
        ),
        "",
        "### Labeling throughput forecast",
        "",
        f"Reviewer-time view: the current best low-risk route is **{labeling_throughput_forecast.get('current_best_low_risk_unlabeled_rows', 0)}** unlabeled rows over **{labeling_throughput_forecast.get('current_best_low_risk_candidate_hours', 0)}h**, but it needs **{labeling_throughput_forecast.get('current_best_low_risk_required_keep_pct', 0)}%** aggregate keep rate and has only **{labeling_throughput_forecast.get('current_best_low_risk_preview_surplus_if_all_keep', 0)}h** surplus if every low-risk row passes. The broader shortest non-guarded path is **{labeling_throughput_forecast.get('shortest_path_unlabeled_rows', 0)}** unlabeled rows across `{', '.join(labeling_throughput_forecast.get('shortest_path_groups', []))}`, covering **{labeling_throughput_forecast.get('shortest_path_unlockable_hours', 0)}h** before policy and final acceptance. At equal yield it needs **{labeling_throughput_forecast.get('equal_yield_required_pct', 0)}%** keep rate, about **{labeling_throughput_forecast.get('approx_keep_labels_needed_at_equal_yield', 0)}** keep labels; if silver is fully accepted first, IndicVoices needs **{labeling_throughput_forecast.get('silver_full_then_indicvoices_required_pct', 0)}%**, about **{labeling_throughput_forecast.get('silver_full_then_indicvoices_approx_labels', 0)}** keep labels.",
        f"Action queue with per-pack export/apply commands: `{args.shortest_path_labeling_runbook}`.",
        f"Local reviewer dashboard: `{shortest_path_labeling_dashboard.get('dashboard_html', '')}`.",
        "",
        "Current shortest-path labeling status: "
        f"**{shortest_path_labeling_status.get('overall_status', 'unknown')}**, "
        f"**{shortest_path_labeling_status.get('labeled_rows', 0)}** labeled / "
        f"**{shortest_path_labeling_status.get('total_rows', 0)}** rows, "
        f"**{shortest_path_labeling_status.get('exported_files_present', 0)}** exported label files present, "
        f"**{shortest_path_labeling_status.get('missing_review_html_files', 0)}** missing review HTML files, "
        f"**{shortest_path_labeling_status.get('missing_review_sheet_files', 0)}** missing review sheets.",
        f"Batch label apply status: **{available_label_apply_summary.get('status', 'unknown')}**, available exports **{available_label_apply_summary.get('available_label_exports', 0)} / {available_label_apply_summary.get('total_jobs', 0)}**, missing exports **{available_label_apply_summary.get('missing_label_exports', 0)}**, shard merge **{available_label_apply_summary.get('shard_merge_status', 'unknown')}** with missing shard exports **{available_label_apply_summary.get('shard_merge_missing_exports', 0)}**. Safe processor after all 10 shard exports exist: `python3 audio_cleaning/scripts/process_low_risk_label_exports.py --write`. Low-level apply helper: `python3 audio_cleaning/scripts/apply_available_shortest_path_labels.py --write --refresh`.",
        "",
        "Review UI integrity: "
        f"**{shortest_path_review_ui_integrity.get('status', 'unknown')}**, "
        f"**{shortest_path_review_ui_integrity.get('ok_pack_rows', 0)} / {shortest_path_review_ui_integrity.get('pack_rows', 0)}** packs ok, "
        f"**{shortest_path_review_ui_integrity.get('embedded_review_rows', 0)}** embedded rows, "
        f"**{shortest_path_review_ui_integrity.get('audio_files_checked', 0)}** audio files checked, "
        f"**{shortest_path_review_ui_integrity.get('missing_audio_files', 0)}** missing audio files, "
        f"**{shortest_path_review_ui_integrity.get('export_control_failures', 0)}** export-control failures, "
        f"**{shortest_path_review_ui_integrity.get('label_control_failures', 0)}** label-control failures.",
        "Focused low-risk UI integrity: "
        f"**{low_risk_review_ui_integrity.get('status', 'unknown')}**, "
        f"**{low_risk_review_ui_integrity.get('ok_pack_rows', 0)} / {low_risk_review_ui_integrity.get('pack_rows', 0)}** packs ok, "
        f"**{low_risk_review_ui_integrity.get('embedded_review_rows', 0)}** embedded rows, "
        f"**{low_risk_review_ui_integrity.get('audio_files_checked', 0)}** audio files checked, "
        f"**{low_risk_review_ui_integrity.get('missing_audio_files', 0)}** missing audio files, "
        f"**{low_risk_review_ui_integrity.get('export_control_failures', 0)}** export-control failures, "
        f"**{low_risk_review_ui_integrity.get('storage_scope_failures', 0)}** storage-scope failures, "
        f"**{low_risk_review_ui_integrity.get('fast_pass_control_failures', 0)}** fast-pass-control failures, "
        f"**{low_risk_review_ui_integrity.get('label_control_failures', 0)}** label-control failures.",
        "",
        *line_table(
            ["Order", "Group", "Pack", "Labeled", "Unlabeled", "Export exists", "Status", "Next action"],
            [
                [
                    row.get("order", ""),
                    row.get("group", ""),
                    row.get("pack_kind", ""),
                    row.get("labeled_rows", ""),
                    row.get("unlabeled_rows", ""),
                    row.get("exported_labels_exists", ""),
                    row.get("status", ""),
                    row.get("next_action", ""),
                ]
                for row in shortest_path_labeling_status.get("rows", [])
            ],
        ),
        "",
        *line_table(
            ["Low-risk sec/row", "Reviewers", "Focused h/day/reviewer", "Reviewer h", "Calendar days", "Rounded days"],
            [
                [
                    row.get("seconds_per_row", ""),
                    row.get("reviewers", ""),
                    row.get("focused_hours_per_reviewer_day", ""),
                    row.get("reviewer_hours", ""),
                    row.get("calendar_days", ""),
                    row.get("rounded_working_days", ""),
                ]
                for row in labeling_throughput_forecast.get("current_best_low_risk_reviewer_time_assumptions", [])
                if row.get("seconds_per_row") == 90
            ],
        ),
        "",
        *line_table(
            ["Sec/row", "Reviewers", "Focused h/day/reviewer", "Reviewer h", "Calendar days", "Rounded days"],
            [
                [
                    row.get("seconds_per_row", ""),
                    row.get("reviewers", ""),
                    row.get("focused_hours_per_reviewer_day", ""),
                    row.get("reviewer_hours", ""),
                    row.get("calendar_days", ""),
                    row.get("rounded_working_days", ""),
                ]
                for row in labeling_throughput_forecast.get("reviewer_time_assumptions", [])
                if row.get("seconds_per_row") == 90
            ],
        ),
        "",
        *line_table(
            ["Rows/day", "Calendar days", "Rounded days"],
            [
                [
                    row.get("rows_per_day", ""),
                    row.get("calendar_days", ""),
                    row.get("rounded_working_days", ""),
                ]
                for row in labeling_throughput_forecast.get("rows_per_day_assumptions", [])
            ],
        ),
        "",
        "## Candidate pool source of truth",
        "",
        "These rows are intentionally separated by accounting class. `counted_verified_silver` is progress toward TTS silver only. `counted_final_tts_base` is what can be used as final TTS base now. Guarded estimates and public/source inventories remain **0 counted hours** until their gates pass.",
        "",
        *line_table(
            ["Class", "Pool", "Hours", "Rows / videos", "Counted TTS silver", "Final TTS base", "Next action"],
            [
                [
                    row["class"],
                    row["pool"],
                    row["hours"],
                    row["rows_or_videos"],
                    row["counted_tts_silver_hours"],
                    row["counted_final_tts_base_hours"],
                    (
                        "fill human listening labels and close final promotion/acceptance before final TTS-base credit"
                        if row["pool"] == "verified_tts_silver_pairs"
                        else row["next_action"]
                    ),
                ]
                for row in candidate_pool.get("pools", [])
                if row.get("class")
                in {
                    "counted_verified_silver",
                    "counted_final_tts_base",
                    "guarded_estimated_candidate",
                    "broad_raw_inventory_not_counted",
                    "legacy_native_caption_inventory_not_counted",
                }
            ],
        ),
        "",
        f"Candidate-pool rule: {candidate_pool.get('counting_rule', 'Only final accepted rows count.')}",
        "",
        "## Accepted ASR marker",
        "",
        "The accepted ASR base is taken from the private HF release marker, not by adding component rows in this report. Component sums are diagnostic because older components can have independent rounding/source conventions.",
        "",
        *line_table(
            ["Field", "Value"],
            [
                ["repo", hf_accepted_asr.get("repo_id", "")],
                ["marker", hf_accepted_asr.get("marker_path_in_repo", "")],
                ["status", hf_accepted_asr.get("status", "")],
                ["marker total hours", hf_accepted_asr.get("marker_total_hours", "")],
                ["ledger delta hours", hf_accepted_asr.get("marker_vs_ledger_hours_delta", "")],
                ["dataset count", hf_accepted_asr.get("dataset_count", "")],
                ["component sum delta hours", hf_accepted_asr.get("component_sum_vs_marker_hours_delta", "")],
                ["excluded prefixes", len(hf_accepted_asr.get("excluded_prefixes") or [])],
            ],
        ),
        "",
        "### Private HF clean manifest accounting",
        "",
        "This audit resolves the local `hf_manifests/clean` scatteredness. The accepted ASR marker remains the counting source; local manifests are used to explain what is accepted, quarantined, legacy-only, or missing from the local mirror.",
        "",
        *line_table(
            ["Metric", "Value"],
            [
                ["accepted marker total hours", private_hf_clean_manifest_accounting.get("accepted_marker_total_hours", "")],
                ["accepted marker datasets", private_hf_clean_manifest_accounting.get("accepted_marker_dataset_count", "")],
                ["local clean manifests", private_hf_clean_manifest_accounting.get("local_manifest_count", "")],
                ["local hour-bearing manifests", private_hf_clean_manifest_accounting.get("local_hour_bearing_manifest_count", "")],
                ["accepted local manifest hours", private_hf_clean_manifest_accounting.get("accepted_counted_local_manifest_hours", "")],
                ["excluded/quarantined manifests", private_hf_clean_manifest_accounting.get("excluded_not_counted_manifest_count", "")],
                ["legacy shard-only manifests", private_hf_clean_manifest_accounting.get("legacy_shard_only_manifest_count", "")],
                ["unaccounted hour-bearing manifests", private_hf_clean_manifest_accounting.get("unaccounted_hour_bearing_manifest_count", "")],
                ["unaccounted hour-bearing hours", private_hf_clean_manifest_accounting.get("unaccounted_hour_bearing_manifest_hours", "")],
                ["accepted marker hours missing local manifest", private_hf_clean_manifest_accounting.get("missing_accepted_local_manifest_hours", "")],
                ["metadata mirror files", len(private_hf_clean_manifest_metadata_mirror.get("mirrored_files", []))],
                ["metadata mirror skipped", ", ".join(private_hf_clean_manifest_metadata_mirror.get("skipped_large_files", []))],
            ],
        ),
        "",
        *line_table(
            ["Prefix", "Status", "Manifest h", "Counted h", "Reason"],
            [
                [
                    row["hf_prefix"],
                    row["status"],
                    row["manifest_hours"],
                    row["counted_clean_hours"],
                    row["reason"],
                ]
                for row in private_hf_clean_manifest_accounting.get("rows", [])
                if row["status"] != "legacy_shard_only_not_hour_countable"
            ],
        ),
        "",
        *line_table(
            ["Missing accepted prefix", "Rows", "Hours", "Reason"],
            [
                [
                    row["hf_prefix"],
                    row["rows"],
                    row["hours"],
                    row["reason"],
                ]
                for row in private_hf_clean_manifest_accounting.get("missing_accepted_prefixes", [])
            ],
        ),
        "",
        f"Private-HF manifest rule: {private_hf_clean_manifest_accounting.get('counting_rule', '')}",
        "",
        "### Sushant accounting audit",
        "",
        f"Sushant is already uploaded and accepted as `{sushant_accounting_audit.get('accepted_audit_dataset', {}).get('name', 'sushant_vad_source_reviewed_le30_v1')}` with **{sushant_accounting_audit.get('counted_clean_hours', 0)}h** / **{sushant_accounting_audit.get('accepted_audit_dataset', {}).get('rows', 0)}** rows in the accepted ASR base. Token-authenticated HF search found **{sushant_accounting_audit.get('search_result_rows', 0)}** generic Sushant dataset matches but **{sushant_accounting_audit.get('search_nepali_audio_signal_rows', 0)}** separate Nepali-audio signal repos, so Sushant contributes **{sushant_accounting_audit.get('additive_clean_hours', 0)}h** new TTS/silver hours right now.",
        "",
        f"Sushant rule: {sushant_accounting_audit.get('counting_rule', '')}",
        "",
        "## TTS silver lanes",
        "",
        *line_table(
            ["Lane", "Counted", "Hours", "Rows", "Gate pass", "Final ready", "Blockers"],
            [
                [
                    lane["lane"],
                    lane["counted"],
                    lane["deduped_new_hours"],
                    lane["deduped_new_rows"],
                    lane["gate_pass"],
                    lane["final_tts_base_ready"],
                    "<br>".join(lane.get("final_tts_base_blockers") or []),
                ]
                for lane in tts["lanes"]
            ],
        ),
        "",
        "## Final acceptance queue",
        "",
        *line_table(
            ["Priority", "Lane", "Hours", "Next action"],
            [
                [row["priority"], row["lane"], row["verified_silver_hours"], row["next_action"]]
                for row in queue["queue"]
            ],
        ),
        "",
        "## TTS handoff packaging",
        "",
        "Compact handoff manifests are registered for the six verified silver lanes, and the review WAV bundle is ready. The k2 reference audit confirms the full manifest audio paths currently resolve on T9. Final TTS-base packaging is still open because the training audio has not been closed into a portable final package and human labels are missing.",
        "",
        *line_table(
            ["Metric", "Value"],
            [
                ["silver hours", tts_handoff_packaging.get("silver_hours", "")],
                ["silver rows", tts_handoff_packaging.get("silver_rows", "")],
                ["lanes", tts_handoff_packaging.get("lane_count", "")],
                ["manifest registered lanes", tts_handoff_packaging.get("manifest_registered_lanes", "")],
                ["review audio packaged lanes", tts_handoff_packaging.get("review_audio_packaged_lanes", "")],
                ["training audio packaged lanes", tts_handoff_packaging.get("training_audio_packaged_lanes", "")],
                ["final packaging closed lanes", tts_handoff_packaging.get("final_packaging_closed_lanes", "")],
                ["ready final TTS-base hours", tts_handoff_packaging.get("ready_final_tts_base_hours", "")],
                ["prefinal package status", tts_prefinal_package.get("status", "")],
                ["prefinal package remote root", tts_prefinal_package.get("remote_root", "")],
                ["prefinal package rows", tts_prefinal_package.get("rows", "")],
                ["prefinal package hours", tts_prefinal_package.get("duration_hours", "")],
                ["prefinal package linked audio files", tts_prefinal_package.get("linked_audio_files", "")],
                ["prefinal package copied audio files", tts_prefinal_package.get("copied_audio_files", "")],
                ["prefinal package missing audio files", tts_prefinal_package.get("missing_audio_files", "")],
                ["prefinal package error rows", tts_prefinal_package.get("error_rows", "")],
                ["prefinal package audit status", tts_prefinal_package_audit.get("status", "")],
                ["prefinal package audit relative audio rows", tts_prefinal_package_audit.get("relative_audio_path_rows", "")],
                ["prefinal package audit absolute audio rows", tts_prefinal_package_audit.get("absolute_audio_path_rows", "")],
                ["prefinal package audit fingerprinted rows", tts_prefinal_package_audit.get("fingerprinted_rows", "")],
                ["prefinal package audit unique PCM hashes", tts_prefinal_package_audit.get("unique_pcm_sha256", "")],
                ["prefinal package audit exact duplicate groups", tts_prefinal_package_audit.get("exact_pcm_duplicate_groups", "")],
                ["prefinal audio QC status", tts_prefinal_audio_quality.get("status", "")],
                ["prefinal audio QC audited rows", (tts_prefinal_audio_quality.get("overall") or {}).get("audited_rows", "")],
                ["prefinal audio QC risk rows", (tts_prefinal_audio_quality.get("overall") or {}).get("risk_rows", "")],
                ["prefinal audio QC risk hours", (tts_prefinal_audio_quality.get("overall") or {}).get("risk_hours", "")],
                ["prefinal audio QC clipping-risk rows", (tts_prefinal_audio_quality.get("overall") or {}).get("clipping_risk_rows", "")],
                ["prefinal audio QC high-near-silence rows", (tts_prefinal_audio_quality.get("overall") or {}).get("high_near_silence_rows", "")],
                ["prefinal audio QC duration-delta rows", (tts_prefinal_audio_quality.get("overall") or {}).get("duration_delta_rows", "")],
                ["prefinal audio QC missing/decode errors", f"{(tts_prefinal_audio_quality.get('overall') or {}).get('missing_audio_files', '')}/{(tts_prefinal_audio_quality.get('overall') or {}).get('decode_error_rows', '')}"],
                ["prefinal audio QC max clipping ratio", (tts_prefinal_audio_quality.get("overall") or {}).get("max_clipping_ratio", "")],
                ["prefinal audio QC artifact", args.tts_prefinal_audio_quality],
                ["QC-risk review pack status", tts_qc_risk_listening_pack.get("status", "")],
                ["QC-risk review pack rows", tts_qc_risk_listening_pack.get("sample_rows", "")],
                ["QC-risk review pack hours", tts_qc_risk_listening_pack.get("sample_hours", "")],
                ["QC-risk review pack unlabeled rows", tts_qc_risk_listening_pack.get("unlabeled_rows", "")],
                ["QC-risk severe rows", tts_qc_risk_listening_pack.get("bucket_counts", {}).get("qc_severe_risk", "")],
                ["QC-risk clipping rows", tts_qc_risk_listening_pack.get("bucket_counts", {}).get("qc_clipping_risk_balanced", "")],
                ["QC-risk combined coverage", f"{tts_qc_risk_listening_pack.get('combined_risk_covered_rows', '')}/{tts_qc_risk_listening_pack.get('risk_population_rows', '')} rows ({tts_qc_risk_listening_pack.get('combined_risk_coverage_pct', '')}%)"],
                ["QC-risk copied/missing audio", f"{tts_qc_risk_listening_pack.get('copied_audio_files', '')}/{tts_qc_risk_listening_pack.get('missing_audio_files', '')}"],
                ["QC-risk review sheet", tts_qc_risk_listening_pack.get("review_sheet", "")],
                ["QC-risk review HTML", tts_qc_risk_listening_pack.get("review_html", "")],
                ["QC-risk review UI status", tts_qc_risk_review_ui.get("status", "")],
                ["QC-risk review UI rows", tts_qc_risk_review_ui.get("rows", "")],
                ["QC-risk review UI missing audio", tts_qc_risk_review_ui.get("missing_audio_files", "")],
                ["QC-risk review pack artifact", args.tts_qc_risk_listening_pack],
                ["QC-risk review UI artifact", args.tts_qc_risk_review_ui],
                ["final acceptance gate status", tts_final_acceptance_gate.get("status", "")],
                ["final acceptance silver hours", tts_final_acceptance_gate.get("silver_hours", "")],
                ["final acceptance eligible audio-unique hours", tts_final_acceptance_gate.get("eligible_audio_unique_hours", "")],
                ["final acceptance exact duplicate surplus excluded", tts_final_acceptance_gate.get("exact_duplicate_surplus_hours_excluded", "")],
                ["final acceptance base sample rows", tts_final_acceptance_gate.get("base_sample_rows", "")],
                ["final acceptance base unlabeled rows", tts_final_acceptance_gate.get("base_unlabeled_rows", "")],
                ["final acceptance QC-risk sample rows", tts_final_acceptance_gate.get("qc_risk_sample_rows", "")],
                ["final acceptance QC-risk unlabeled rows", tts_final_acceptance_gate.get("qc_risk_unlabeled_rows", "")],
                ["final acceptance sample rows", tts_final_acceptance_gate.get("sample_rows", "")],
                ["final acceptance labeled rows", tts_final_acceptance_gate.get("labeled_rows", "")],
                ["final acceptance unlabeled rows", tts_final_acceptance_gate.get("unlabeled_rows", "")],
                ["final acceptance supplemental blockers", "; ".join(tts_final_acceptance_gate.get("supplemental_review_blockers", []))],
                ["listening sampling coverage", f"{listening_sampling_coverage.get('sample_rows', '')} rows / {listening_sampling_coverage.get('sample_duration_hours', '')}h sampled from {listening_sampling_coverage.get('population_rows', '')} rows / {listening_sampling_coverage.get('population_hours', '')}h"],
                ["prefinal training package ready lanes", tts_final_acceptance_gate.get("prefinal_training_package_ready_lanes", "")],
                ["prefinal training package ready rows", tts_final_acceptance_gate.get("prefinal_training_package_ready_rows", "")],
                ["prefinal training package ready hours", tts_final_acceptance_gate.get("prefinal_training_package_ready_hours", "")],
                ["final acceptance ready hours", tts_final_acceptance_gate.get("ready_final_tts_base_hours", "")],
                ["k2 audio reference status", k2_handoff_audio_references.get("status", "")],
                ["k2 manifest rows", k2_handoff_audio_references.get("manifest_rows", "")],
                ["k2 existing audio files", k2_handoff_audio_references.get("existing_audio_files", "")],
                ["k2 missing audio files", k2_handoff_audio_references.get("missing_audio_files", "")],
                ["k2 sampled header rows", k2_handoff_audio_references.get("sampled_header_rows", "")],
                ["k2 unexpected header rows", k2_handoff_audio_references.get("unexpected_header_rows", "")],
                ["k2 referenced audio GiB", round(float(k2_handoff_audio_references.get("total_audio_bytes") or 0) / (1024**3), 3)],
                ["full-corpus fingerprint status", k2_handoff_audio_fingerprints.get("status", "")],
                ["full-corpus fingerprinted rows", k2_handoff_audio_fingerprints.get("fingerprinted_rows", "")],
                ["exact PCM duplicate groups", k2_handoff_audio_fingerprints.get("exact_pcm_duplicate_groups", "")],
                ["exact PCM duplicate surplus rows", k2_handoff_audio_fingerprints.get("exact_pcm_duplicate_surplus_rows", "")],
                ["exact PCM duplicate surplus hours", k2_handoff_audio_fingerprints.get("exact_pcm_duplicate_surplus_duration_hours", "")],
                ["cross-lane exact duplicate groups", k2_handoff_audio_fingerprints.get("exact_pcm_cross_lane_duplicate_groups", "")],
                ["duplicate drop plan status", k2_exact_duplicate_drop_plan.get("status", "")],
                ["duplicate drop rows planned", k2_exact_duplicate_drop_plan.get("drop_rows", "")],
                ["silver rows after duplicate drop", k2_exact_duplicate_drop_plan.get("manifest_rows_after_drop", "")],
                ["silver hours after duplicate drop", k2_exact_duplicate_drop_plan.get("manifest_hours_after_drop", "")],
                ["audio-unique manifest build status", k2_audio_unique_manifest_build.get("status", "")],
                ["audio-unique remote root", k2_audio_unique_manifest_build.get("remote_root", "")],
                ["audio-unique output rows", k2_audio_unique_manifest_build.get("output_rows", "")],
                ["audio-unique output hours", k2_audio_unique_manifest_build.get("output_hours", "")],
                ["audio-unique audit status", k2_audio_unique_manifest_audit.get("status", "")],
                ["audio-unique existing audio files", k2_audio_unique_manifest_audit.get("existing_audio_files", "")],
                ["audio-unique missing audio files", k2_audio_unique_manifest_audit.get("missing_audio_files", "")],
                ["audio-unique fingerprinted rows", k2_audio_unique_manifest_audit.get("fingerprinted_rows", "")],
                ["audio-unique exact duplicate groups", k2_audio_unique_manifest_audit.get("exact_pcm_duplicate_groups", "")],
                ["listening/audio-unique alignment", listening_audio_unique_alignment.get("status", "")],
                ["aligned listening rows", listening_audio_unique_alignment.get("valid_master_rows_against_audio_unique", "")],
                ["stale listening rows needing replacement", listening_audio_unique_alignment.get("stale_master_rows", "")],
            ],
        ),
        "",
        f"The full-corpus duplicate surplus is currently isolated to `podcast_extra_20260613`. The manifest silver total is kept visible for traceability, and k2 now has audited audio-unique staging manifests with **{k2_audio_unique_manifest_build.get('output_rows', k2_exact_duplicate_drop_plan.get('manifest_rows_after_drop', 0))}** rows / **{k2_audio_unique_manifest_build.get('output_hours', k2_exact_duplicate_drop_plan.get('manifest_hours_after_drop', 0))}h** for final packaging after listening labels pass.",
        "",
        "## k2 utilization",
        "",
        f"Current k2 utilization is **{k2_utilization.get('utilization_state', '')}**: load1={k2_utilization.get('cpu', {}).get('load_1m', '')} on {k2_utilization.get('cpu', {}).get('cpu_count', '')} CPU cores, CPU idle={k2_utilization.get('cpu', {}).get('idle_pct', '')}%, and active clean-audio job lines={k2_utilization.get('process_summary', {}).get('active_clean_audio_job_lines', '')}. This means the machine has spare capacity, but the current high-impact blockers are not compute-bound: listening labels, policy decisions, final packaging, or explicit approval for the guarded YouTube run.",
        "",
        *line_table(
            ["Metric", "Value"],
            [
                ["audit status", k2_utilization.get("status", "")],
                ["utilization state", k2_utilization.get("utilization_state", "")],
                ["cpu cores", k2_utilization.get("cpu", {}).get("cpu_count", "")],
                ["load 1m / 5m / 15m", f"{k2_utilization.get('cpu', {}).get('load_1m', '')} / {k2_utilization.get('cpu', {}).get('load_5m', '')} / {k2_utilization.get('cpu', {}).get('load_15m', '')}"],
                ["cpu idle pct", k2_utilization.get("cpu", {}).get("idle_pct", "")],
                ["gpu summary", "<br>".join(k2_utilization.get("gpu_summary", "").splitlines())],
                ["active clean-audio job lines", k2_utilization.get("process_summary", {}).get("active_clean_audio_job_lines", "")],
                ["token redaction ok", not k2_utilization.get("sanitization", {}).get("hf_token_present_after_redaction", True)],
                ["next action", k2_utilization.get("next_action", "")],
            ],
        ),
        "",
        "## YouTube and podcast opportunity",
        "",
        "This section separates source inventory, verified TTS silver, guarded estimates, and ungated podcast leads. It is the current answer to which mined YouTube/podcast pools still have usable headroom.",
        "",
        *line_table(
            ["Metric", "Value"],
            [
                ["verified YouTube TTS silver", f"{youtube_podcast_opportunity.get('verified_youtube_tts_silver_hours', '')}h / {youtube_podcast_opportunity.get('verified_youtube_tts_silver_rows', '')} rows"],
                ["verified podcast-extra silver subset", f"{youtube_podcast_opportunity.get('verified_podcast_extra_silver_hours', '')}h / {youtube_podcast_opportunity.get('verified_podcast_extra_silver_rows', '')} rows"],
                ["podcast top-50 source inventory", f"{youtube_podcast_opportunity.get('podcast_top50_source_hours', '')}h"],
                ["podcast top-50 residual", f"{youtube_podcast_opportunity.get('podcast_top50_residual_hours', '')}h"],
                ["guarded YouTube source hours", f"{youtube_podcast_opportunity.get('guarded_candidate_source_hours', '')}h"],
                ["guarded YouTube clean estimate", f"{youtube_podcast_opportunity.get('guarded_candidate_estimated_clean_hours', '')}h"],
                ["legacy podcast metadata source", f"{youtube_podcast_opportunity.get('legacy_podcast_source_hours', '')}h gross"],
                ["legacy podcast channel-adjusted ceiling", f"{youtube_podcast_opportunity.get('legacy_podcast_channel_adjusted_fresh_ceiling_hours', '')}h"],
                ["legacy podcast conservative ceiling", f"{youtube_podcast_opportunity.get('legacy_podcast_conservative_fresh_ceiling_hours', '')}h"],
                ["HF podcast fresh ceiling", f"{youtube_podcast_opportunity.get('hf_podcast_fresh_ceiling_hours', '')}h"],
            ],
        ),
        "",
        *line_table(
            ["Pool", "Source class", "Source h", "Potential clean h", "TTS silver h", "Final TTS-base h", "Status", "Next action"],
            [
                [
                    row["pool"],
                    row["source_class"],
                    row["source_hours"],
                    row["potential_clean_hours"],
                    row["counted_tts_silver_hours"],
                    row["counted_final_tts_base_hours"],
                    row["status"],
                    (
                        "blocked until listening labels and final promotion/acceptance pass for verified lanes"
                        if row["pool"] == "final_tts_base_ready"
                        else row["next_action"]
                    ),
                ]
                for row in youtube_podcast_opportunity.get("rows", [])
            ],
        ),
        "",
        f"YouTube/podcast rule: {youtube_podcast_opportunity.get('counting_rule', '')}",
        "",
        "## TTS listening review access",
        "",
        "The silver-pair listening review is runnable locally. Labels are stored in the browser until exported as a TSV, then synced back into the six source review sheets with the sync script in the runbook. This still counts **0h** final TTS-base until every row has pass/fail/review labels and the final handoff is closed.",
        "",
        *line_table(
            ["Item", "Value"],
            [
                ["review UI status", listening_review_ui.get("status", "")],
                ["review UI rows", listening_review_ui.get("rows", "")],
                ["review UI HTML", listening_review_ui.get("html", "")],
                ["review UI export filename", listening_review_ui.get("export_filename", "")],
                ["local audio bundle status", listening_audio.get("status", "")],
                ["local audio master rows", listening_audio.get("master_rows", "")],
                ["missing local audio files", listening_audio.get("missing_audio_files", "")],
                ["audio bundle manifest", listening_audio.get("manifest", "")],
                ["expected labeled TSV", str(ROOT / "catalog" / "tts_listening_master_queue_20260613.labeled.tsv")],
                ["label sync script", str(ROOT / "scripts" / "sync_tts_master_labels_to_source_sheets.py")],
                ["review runbook", str(args.listening_runbook)],
                ["open labels", (listening_risk.get("overall") or {}).get("unlabeled_rows", 0)],
            ],
        ),
        "",
        "## Listening review triage",
        "",
        "The triage artifact is only a review ordering aid. It does **not** promote or reject any sample; final TTS-base acceptance still requires human labels for audio cleanliness, transcript match, and single-speaker status.",
        "",
        *line_table(
            ["Metric", "Value"],
            [
                ["review rows", listening_risk.get("review_rows", 0)],
                ["unlabeled rows", (listening_risk.get("overall") or {}).get("unlabeled_rows", 0)],
                ["audio-unique aligned rows", listening_audio_unique_alignment.get("valid_master_rows_against_audio_unique", "")],
                ["audio-unique stale rows", listening_audio_unique_alignment.get("stale_master_rows", "")],
                ["flagged rows", (listening_risk.get("overall") or {}).get("flagged_rows", 0)],
                ["top risk TSV", listening_risk.get("top_rows_tsv", "")],
                ["fingerprinted rows", listening_fingerprints.get("fingerprinted_rows", 0)],
                ["exact PCM duplicate groups", listening_fingerprints.get("exact_pcm_duplicate_groups", 0)],
                ["coarse shape duplicate groups", listening_fingerprints.get("coarse_shape_duplicate_groups", 0)],
            ],
        ),
        "",
        "## TTS listening sampling coverage",
        "",
        "The listening queue is a gate and a risk estimator over the audio-unique TTS silver pool. It does not prove every row is clean; final TTS-base promotion remains blocked until the sampled rows are labeled and final packaging closes.",
        "",
        *line_table(
            ["Metric", "Value"],
            [
                ["status", listening_sampling_coverage.get("status", "")],
                ["population", f"{listening_sampling_coverage.get('population_rows', '')} rows / {listening_sampling_coverage.get('population_hours', '')}h"],
                ["sample", f"{listening_sampling_coverage.get('sample_rows', '')} rows / {listening_sampling_coverage.get('sample_duration_hours', '')}h"],
                ["row coverage", f"{listening_sampling_coverage.get('sample_fraction_rows_pct', '')}%"],
                ["hour coverage", f"{listening_sampling_coverage.get('sample_fraction_hours_pct', '')}%"],
                ["labeled rows", listening_sampling_coverage.get("labeled_rows", "")],
                ["unlabeled rows", listening_sampling_coverage.get("unlabeled_rows", "")],
                ["risk-flagged sample rows", listening_sampling_coverage.get("flagged_rows", "")],
                ["minimum lane row coverage", f"{listening_sampling_coverage.get('min_lane_sample_fraction_rows_pct', '')}%"],
                ["maximum lane row coverage", f"{listening_sampling_coverage.get('max_lane_sample_fraction_rows_pct', '')}%"],
            ],
        ),
        "",
        *line_table(
            ["Lane", "Hours", "Flagged", "High music", "High noise", "Low speech", "Missing SNR", "P90 risk"],
            [
                [
                    row["lane"],
                    row["lane_verified_silver_hours"],
                    row["flagged_rows"],
                    row["high_music_rows"],
                    row["high_noise_rows"],
                    row["low_speech_rows"],
                    row["missing_snr_rows"],
                    row["risk_score_p90"],
                ]
                for row in listening_risk.get("lanes", [])
            ],
        ),
        "",
        "## Path to 1000h",
        "",
        f"Current accepted ASR is **{path_summary.get('accepted_asr_hours', asr['hours'])}h** with **{path_summary.get('accepted_asr_gap_hours', asr_gap['hours'])}h** remaining. If the current **{path_summary.get('audio_unique_tts_silver_hours', path_summary.get('verified_tts_silver_hours', tts['verified_nonoverlap_tts_silver_hours']))}h** audio-unique TTS silver is labeled, packaged, and accepted into clean-base accounting, the remaining gap becomes **{path_summary.get('gap_after_audio_unique_tts_silver_if_accepted_hours', path_summary.get('gap_after_verified_tts_silver_if_accepted_hours', 'n/a'))}h**. The guarded **{path_summary.get('guarded_candidate_hours', 0)}h** candidate pool would then need about **{round(float(path_summary.get('guarded_candidate_yield_needed_after_audio_unique_silver', path_summary.get('guarded_candidate_yield_needed_after_silver') or 0)) * 100, 3)}%** realized yield to cross 1000h.",
        "",
        *line_table(
            ["Scenario", "Projected hours", "Gap", "Status", "Blocker"],
            [
                [
                    row["scenario"],
                    row["projected_hours"],
                    row["gap_to_1000h"],
                    row["status"],
                    row["blocker"],
                ]
                for row in path_summary.get("scenarios", [])
            ],
        ),
        "",
        "### Gap closure queue",
        "",
        f"After the audio-unique TTS silver pool is accepted, the remaining gap is **{gap_closure_queue.get('gap_after_audio_unique_tts_silver_if_accepted_hours', path_summary.get('gap_after_audio_unique_tts_silver_if_accepted_hours', 'n/a'))}h**. The queue below ranks fresh gap-closure candidates and keeps their missing gates explicit. Public corpora already represented in the accepted ASR release, such as OpenSLR 54 via `slr54_gold_v1`, have **0h** fresh potential here.",
        "",
        *line_table(
            ["Rank", "Item", "Audited/source hours", "Fresh potential hours", "Yield needed after silver", "Can close gap", "Counted now", "Missing gate"],
            [
                [
                    row["rank"],
                    row["item"],
                    row.get("audited_source_hours", row["potential_hours"]),
                    row["potential_hours"],
                    row["required_yield_after_audio_unique_silver_pct"],
                    row["can_close_remaining_gap_after_audio_unique_silver"],
                    row["counted_now_hours"],
                    row["primary_missing_gate"],
                ]
                for row in gap_closure_queue.get("rows", [])
            ],
        ),
        "",
        "### Candidate gate matrix",
        "",
        f"The generated gate matrix is the compact index for what counts, what is staged, and what is blocked: `{args.candidate_gate_matrix}`.",
        "",
        *line_table(
            ["Rank", "Item", "Class", "Hours", "Counted now", "Can close post-silver gap", "Blocking gates"],
            [
                [
                    row["rank"],
                    row["item"],
                    row["class"],
                    row["hours"],
                    row["counted_now_hours"],
                    row["can_close_post_silver_gap"],
                    ",".join(row["blocking_gates"]),
                ]
                for row in candidate_gate_matrix.get("rows", [])
            ],
        ),
        "",
        "## Podcast source inventory",
        "",
        *line_table(
            ["Channel", "Caption candidate hours", "Videos", "Next action"],
            [
                [
                    row["channel"],
                    row["caption_candidate_hours"],
                    row["caption_candidate_videos"],
                    row["next_action"],
                ]
                for row in podcast_extra[:8]
            ],
        ),
        "",
        "## HF-visible dataset inventory",
        "",
        f"Authenticated HF inventory found **{hf_summary.get('visible_dataset_repos', 0)}** visible dataset repos and **{hf_summary.get('audio_candidate_repos', 0)}** audio-related repos, with **{hf_summary.get('total_audio_files_listed', 0)}** listed audio files and **{round(float(hf_summary.get('total_audio_bytes_listed') or 0) / (1024**3), 3)}GiB** listed audio payload. These add **0 new clean hours** right now: `voidash/nepali-asr-staging` is already represented by the accepted ASR base, and `ampixa/neptts-bench` is a TTS benchmark/evaluation repo rather than clean human speech for training.",
        f"Private-HF visibility audit: **{private_hf_visibility_audit.get('status', '')}**. Targeted token-authenticated searches found **{private_hf_visibility_audit.get('search_hit_repos', 0)}** repos, **{private_hf_visibility_audit.get('private_search_hit_repos', 0)}** private search-hit repos, and **{private_hf_visibility_audit.get('private_audio_search_hit_repos_needing_access_audit', 0)}** private audio search hits needing access audit. Owner/org inventory still has **{private_hf_visibility_audit.get('owner_private_audio_repos', 0)}** private audio repo, already non-additive; additive private-HF clean hours remain **{private_hf_visibility_audit.get('additive_private_hf_clean_hours_now', 0)}h**.",
        "",
        *line_table(
            ["Repo", "Classification", "Files", "Audio files", "Audio GiB", "Next action"],
            [
                [
                    row["id"],
                    row["classification"],
                    row["file_count"],
                    row["audio_file_count"],
                    round(float(row.get("audio_bytes") or 0) / (1024**3), 3),
                    row["next_action"],
                ]
                for row in hf_audio_candidates
            ],
        ),
        "",
        f"Private-HF clean-source readiness: **{private_hf_clean_source_readiness.get('status', '')}**. Private audio repos **{private_hf_clean_source_readiness.get('private_audio_repos', 0)}**, accepted ASR marker **{private_hf_clean_source_readiness.get('accepted_asr_marker_hours', 0)}h**, additive private-HF clean hours now **{private_hf_clean_source_readiness.get('additive_private_hf_clean_hours_now', 0)}h**. The only private clean-audio repo in the owner/org inventory is already non-additive through the accepted ASR marker.",
        "",
        "### Scattered source ledger",
        "",
        f"Clean-audio source ledger: **{clean_audio_source_ledger.get('status', '')}**. It indexes **{clean_audio_source_ledger.get('row_count', 0)}** source classes across accepted base, staged silver, private HF, broad HF leads, k2/HF machine-clean routing, stop/go review, guarded YouTube, enhancement probes, cached HF hints, and local pipeline repos. Counted final TTS-base remains **{clean_audio_source_ledger.get('final_tts_base_ready_hours', 0)}h**; private-HF additive hours remain **{clean_audio_source_ledger.get('private_hf_additive_hours_now', 0)}h**; HF lead fresh-but-uncounted ceiling is **{clean_audio_source_ledger.get('hf_lead_fresh_hours_not_counted', 0)}h**; HF machine-clean cross-source selected routing candidate is **{clean_audio_source_ledger.get('hf_machine_clean_cross_source_selected_hours', 0)}h**.",
        f"Source-ledger TSV: `{clean_audio_source_ledger.get('out_tsv', '')}`. Source-ledger markdown: `{clean_audio_source_ledger.get('out_md', '')}`.",
        "",
        *line_table(
            ["Class", "Source", "Status", "Candidate h", "Machine-clean h", "Counted h", "Open gates"],
            [
                [
                    row.get("source_class", ""),
                    row.get("source_id", ""),
                    row.get("status", ""),
                    row.get("candidate_hours", 0),
                    row.get("machine_clean_hours", 0),
                    row.get("counted_clean_hours", 0),
                    ",".join(row.get("blocking_gates", [])),
                ]
                for row in clean_audio_source_ledger.get("rows", [])
            ],
        ),
        "",
        "### Broad HF Nepali audio discovery",
        "",
        f"Token-authenticated broad HF search found **{hf_nepali_audio_leads.get('lead_rows', 0)}** Nepali speech/audio leads outside the owner-scoped inventory. The high-priority coverage matrix now tracks **{hf_lead_coverage.get('lead_rows', 0)}** rows: **{hf_lead_coverage.get('audited_or_sampled_rows', 0)}** have at least an access/schema/sample/full audit, **{hf_lead_coverage.get('lead_only_rows', 0)}** remain lead-only, and **{hf_lead_coverage.get('counted_clean_hours', 0)}h** count as clean TTS-base today. The measured-or-sampled fresh ceiling is **{hf_lead_coverage.get('full_or_sample_fresh_hours_not_counted', 0)}h**, blocked by source/license, full materialization where needed, dedupe, machine QC, listening, and packaging gates.",
        "",
        *line_table(
            ["Repo", "Coverage", "Fresh h", "Rows", "Counted", "Primary blockers"],
            [
                [
                    row["repo_id"],
                    row.get("coverage_status", ""),
                    row.get("fresh_hours", 0),
                    row.get("rows", 0),
                    row.get("counted_clean_hours", 0),
                    row.get("primary_blockers", ""),
                ]
                for row in hf_lead_coverage.get("rows", [])[:20]
            ],
        ),
        "",
        "### HF machine-clean automation",
        "",
        f"HF machine-clean candidate summary: **{hf_machine_clean_candidate_summary.get('status', '')}**. k2 audio-quality audits cover **{hf_machine_clean_candidate_summary.get('audio_quality_audited_sources', 0)} / {hf_machine_clean_candidate_summary.get('source_rows', 0)}** materialized HF sources. Gross audited duration is **{hf_machine_clean_candidate_summary.get('gross_duration_hours', 0)}h**; machine non-risk duration is **{hf_machine_clean_candidate_summary.get('gross_machine_nonrisk_hours', 0)}h**. Exact source-local unique-audio machine non-risk after risk propagation across duplicate hashes is **{hf_machine_clean_candidate_summary.get('unique_machine_nonrisk_hours', 0)}h** / **{hf_machine_clean_candidate_summary.get('unique_machine_nonrisk_hashes', 0)}** hashes; cross-source audio-unique additive candidate is **{hf_machine_clean_candidate_summary.get('cross_source_audio_unique_selected_hours', 0)}h** / **{hf_machine_clean_candidate_summary.get('cross_source_audio_unique_selected_rows', 0)}** rows; the older source-ceiling proxy is **{hf_machine_clean_candidate_summary.get('effective_machine_nonrisk_hours', 0)}h**. Counted clean hours remain **{hf_machine_clean_candidate_summary.get('counted_clean_hours', 0)}h**.",
        f"HF machine-clean source-local unique-audio manifest: **{hf_machine_clean_unique_audio_manifest.get('status', '')}**, **{hf_machine_clean_unique_audio_manifest.get('selected_rows', 0)}** rows / **{hf_machine_clean_unique_audio_manifest.get('selected_hours', 0)}h**, combined JSONL `{hf_machine_clean_unique_audio_manifest.get('combined_jsonl', '')}`, combined TSV `{hf_machine_clean_unique_audio_manifest.get('combined_tsv', '')}`. Counted clean hours remain **{hf_machine_clean_unique_audio_manifest.get('counted_clean_hours', 0)}h**.",
        f"HF machine-clean cross-source audio-unique manifest: **{hf_machine_clean_cross_source_audio_unique.get('status', '')}**, **{hf_machine_clean_cross_source_audio_unique.get('selected_rows', 0)}** rows / **{hf_machine_clean_cross_source_audio_unique.get('selected_hours', 0)}h** after dropping **{hf_machine_clean_cross_source_audio_unique.get('dropped_duplicate_rows', 0)}** exact duplicate rows / **{hf_machine_clean_cross_source_audio_unique.get('dropped_duplicate_hours', 0)}h**. Combined JSONL `{hf_machine_clean_cross_source_audio_unique.get('combined_jsonl', '')}`.",
        f"HF machine-clean provenance matrix: **{hf_machine_clean_provenance_matrix.get('status', '')}**, selected **{hf_machine_clean_provenance_matrix.get('selected_rows', 0)}** rows / **{hf_machine_clean_provenance_matrix.get('selected_hours', 0)}h**, missing-license selected hours **{hf_machine_clean_provenance_matrix.get('missing_license_selected_hours', 0)}h**, upstream-source-incomplete selected hours **{hf_machine_clean_provenance_matrix.get('upstream_source_incomplete_selected_hours', 0)}h**, source/license-evidence-present selected hours **{hf_machine_clean_provenance_matrix.get('source_license_evidence_present_selected_hours', 0)}h**, counted clean hours **{hf_machine_clean_provenance_matrix.get('counted_clean_hours', 0)}h**.",
        f"HF machine-clean unique-audio review pack: **{hf_machine_clean_unique_audio_review_pack.get('status', '')}**, sample **{hf_machine_clean_unique_audio_review_pack.get('sample_rows', 0)}** rows / **{hf_machine_clean_unique_audio_review_pack.get('sample_hours', 0)}h**, copied audio **{hf_machine_clean_unique_audio_review_pack.get('copied_audio_files', 0)}**, missing audio **{hf_machine_clean_unique_audio_review_pack.get('missing_audio_files', 0)}**, UI status **{hf_machine_clean_unique_audio_review_ui.get('status', '')}**, labels open **{hf_machine_clean_unique_audio_review_labels.get('unlabeled_rows', 0)} / {hf_machine_clean_unique_audio_review_labels.get('review_rows', 0)}**. Review HTML `{hf_machine_clean_unique_audio_review_ui.get('html', '')}`.",
        "",
        *line_table(
            ["Repo", "Effective h", "Unique non-risk h", "Proxy non-risk h", "Risk h", "Blockers"],
            [
                [
                    row.get("repo_id", ""),
                    row.get("effective_candidate_hours", 0),
                    row.get("unique_machine_nonrisk_hours", 0),
                    row.get("effective_machine_nonrisk_hours", 0),
                    row.get("risk_hours", 0),
                    row.get("blocking_gates", ""),
                ]
                for row in hf_machine_clean_candidate_summary.get("rows", [])
            ],
        ),
        "",
        f"InfoBay call-center access check: **{hf_infobay_access.get('repo_count', 0)}** gated repos expose metadata/card listings, but current token access downloads **{hf_infobay_access.get('payload_access_ok_rows', 0)}** payload rows and blocks **{hf_infobay_access.get('payload_access_blocked_rows', 0)}** rows. README/card claims total **{hf_infobay_access.get('claimed_hours_total_metadata_only', 0)}h** metadata-only; verified fresh/clean counted hours remain **{hf_infobay_access.get('counted_clean_hours', 0)}h** because no decoded duration, transcript suitability, dedupe, listening, privacy/domain, or packaging gate can run until payload access is approved.",
        "",
        "### HF podcast code-switch lead audit",
        "",
        f"The top broad-HF podcast lead `{hf_podcast_code_switch_audit.get('repo_id', '')}` has **{hf_podcast_code_switch_audit.get('dataset_rows', 0)}** rows / **{hf_podcast_code_switch_audit.get('duration_hours', 0)}h** from a full embedded-audio duration audit. It has **{hf_podcast_code_switch_audit.get('unique_video_ids', 0)}** source video IDs; local catalog video overlap is **{(hf_podcast_code_switch_audit.get('catalog_video_id_overlap') or {}).get('all_local_catalog', {}).get('overlap_video_ids', 0)}** video IDs covering **{hf_podcast_code_switch_audit.get('local_catalog_video_overlap_rows', 0)}** rows / **{hf_podcast_code_switch_audit.get('local_catalog_video_overlap_hours', 0)}h**. Exact normalized text overlap against local catalog references is **{hf_podcast_code_switch_audit.get('local_catalog_exact_text_overlap_rows', 0)}** rows / **{hf_podcast_code_switch_audit.get('local_catalog_exact_text_overlap_hours', 0)}h**. The stricter local-fresh ceiling after video-or-text overlap is **{hf_podcast_code_switch_audit.get('locally_fresh_after_video_or_text_overlap_rows', 0)}** rows / **{hf_podcast_code_switch_audit.get('locally_fresh_after_video_or_text_overlap_hours', 0)}h** before exact PCM dedupe. Guarded-candidate overlap is **{hf_podcast_code_switch_audit.get('guarded_candidate_video_overlap_rows', 0)}** rows / **{hf_podcast_code_switch_audit.get('guarded_candidate_video_overlap_hours', 0)}h** and podcast-extra overlap is **{hf_podcast_code_switch_audit.get('podcast_extra_video_overlap_rows', 0)}** rows / **{hf_podcast_code_switch_audit.get('podcast_extra_video_overlap_hours', 0)}h**. It remains **{hf_podcast_code_switch_audit.get('counted_clean_hours', 0)}h counted** because source/license, exact dedupe, listening, and packaging are still open.",
        "",
        *line_table(
            ["Split", "Rows", "Audited rows", "Hours", "Mean sec", "Unique videos", "Decode errors"],
            [
                [
                    row.get("split", ""),
                    row.get("dataset_rows", ""),
                    row.get("audited_rows", ""),
                    row.get("duration_hours", ""),
                    row.get("mean_duration_sec", ""),
                    row.get("unique_video_ids", ""),
                    row.get("decode_error_rows", ""),
                ]
                for row in hf_podcast_code_switch_audit.get("split_summaries", [])
            ],
        ),
        "",
        f"Podcast lead rule: {hf_podcast_code_switch_audit.get('counting_rule', '')}",
        "",
        f"`Bijay13/nepali-podcast-code-switch-asr-dataset` is now fully measured on k2 as a TTS-base candidate, but remains **{hf_bijay13_podcast_code_switch.get('counted_clean_hours', 0)}h counted**. Raw materialized audio is **{(hf_bijay13_podcast_code_switch.get('k2_full_materialization') or {}).get('rows_written', 0)}** rows / **{hf_bijay13_podcast_code_switch.get('duration_hours', 0)}h**; after local video-or-text overlap the effective candidate pool is **{hf_bijay13_podcast_code_switch.get('effective_candidate_hours', 0)}h** / **{((hf_bijay13_podcast_code_switch.get('source_video_text_overlap_audit') or {}).get('locally_fresh_after_video_or_text_overlap_rows', 0))}** rows. Full internal exact-audio dedupe leaves **{((hf_bijay13_podcast_code_switch.get('k2_full_internal_dedupe') or {}).get('unique_audio_duration_hours', 0))}h** unique audio, and cross-corpus exact PCM dedupe is `{(hf_bijay13_podcast_code_switch.get('k2_cross_corpus_pcm_dedupe') or {}).get('status', '')}` with overlap rows **{(hf_bijay13_podcast_code_switch.get('k2_cross_corpus_pcm_dedupe') or {}).get('overlap_rows', 0)}**. Machine audio QC is `{(hf_bijay13_podcast_code_switch.get('k2_audio_quality') or {}).get('status', '')}`: **{((hf_bijay13_podcast_code_switch.get('k2_audio_quality') or {}).get('overall') or {}).get('risk_rows', 0)}** risk rows / **{((hf_bijay13_podcast_code_switch.get('k2_audio_quality') or {}).get('overall') or {}).get('risk_hours', 0)}h**, mostly clipping risk. Random and QC-risk listening packs are ready with open labels **{(hf_bijay13_podcast_code_switch.get('listening_labels') or {}).get('unlabeled_rows', 0)} + {(hf_bijay13_podcast_code_switch.get('qc_risk_labels') or {}).get('unlabeled_rows', 0)}**. It remains blocked by `{', '.join(hf_bijay13_podcast_code_switch.get('blocking_gates', []))}`.",
        "",
        "### Small HF parquet audio candidate audit",
        "",
        f"Full embedded-audio decode of **{hf_small_parquet_audio_audit.get('repo_count', 0)}** small HF parquet repos found **{hf_small_parquet_audio_audit.get('audited_rows', 0)}** rows / **{hf_small_parquet_audio_audit.get('duration_hours', 0)}h**. Exact normalized local-text overlap removes **{hf_small_parquet_audio_audit.get('local_catalog_exact_text_overlap_rows', 0)}** rows / **{hf_small_parquet_audio_audit.get('local_catalog_exact_text_overlap_hours', 0)}h**, leaving a local-fresh ceiling of **{hf_small_parquet_audio_audit.get('locally_fresh_after_text_overlap_rows', 0)}** rows / **{hf_small_parquet_audio_audit.get('locally_fresh_after_text_overlap_hours', 0)}h** before cross-corpus PCM dedupe. Counted clean hours remain **{hf_small_parquet_audio_audit.get('counted_clean_hours', 0)}h**.",
        "",
        *line_table(
            ["Repo", "Rows", "Hours", "Fresh h", "Format", "Channels", "Decode errors", "Counted"],
            [
                [
                    row.get("repo_id", ""),
                    row.get("audited_rows", 0),
                    row.get("duration_hours", 0),
                    row.get("locally_fresh_after_text_overlap_hours", 0),
                    ",".join(str(item) for item in row.get("formats", [])),
                    ",".join(str(item) for item in row.get("channels", [])),
                    row.get("decode_error_rows", 0),
                    row.get("counted_clean_hours", 0),
                ]
                for row in hf_small_parquet_audio_audit.get("repo_summaries", [])
            ],
        ),
        "",
        f"Small HF parquet rule: {hf_small_parquet_audio_audit.get('counting_rule', '')}",
        "",
        "### Large HF parquet sampled audio audit",
        "",
        f"Deterministic row-group sampling of **{hf_large_parquet_audio_sample.get('repo_count', 0)}** larger HF parquet repos decoded **{hf_large_parquet_audio_sample.get('sample_rows', 0)}** rows / **{hf_large_parquet_audio_sample.get('sample_duration_hours', 0)}h**. Extrapolated from metadata row counts, this estimates **{hf_large_parquet_audio_sample.get('estimated_duration_hours', 0)}h** gross and **{hf_large_parquet_audio_sample.get('estimated_locally_fresh_after_text_overlap_hours', 0)}h** local-fresh after sampled exact text overlap. Counted clean hours remain **{hf_large_parquet_audio_sample.get('counted_clean_hours', 0)}h** because this is only a sample estimate.",
        "",
        *line_table(
            ["Repo", "Rows", "Sample h", "Est h", "Fresh est h", "Text overlap", "Formats", "Counted"],
            [
                [
                    row.get("repo_id", ""),
                    row.get("metadata_rows", 0),
                    row.get("sample_duration_hours", 0),
                    row.get("estimated_duration_hours", 0),
                    row.get("estimated_locally_fresh_after_text_overlap_hours", 0),
                    row.get("local_catalog_text_overlap_sample_rows", 0),
                    ",".join(str(item) for item in row.get("formats", [])),
                    row.get("counted_clean_hours", 0),
                ]
                for row in hf_large_parquet_audio_sample.get("repo_summaries", [])
            ],
        ),
        "",
        f"Large HF parquet rule: {hf_large_parquet_audio_sample.get('counting_rule', '')}",
        "",
        "### HF public fallback additivity",
        "",
        f"The non-guarded HF fallback combination is only an estimate, but it is now quantified against the post-silver gap. Original large-parquet sample plus HF podcast gives **{hf_public_fallback_additivity.get('combined_original_sample_plus_podcast_fresh_hours', 0)}h** fresh estimate, margin **{hf_public_fallback_additivity.get('combined_original_sample_margin_after_silver_hours', 0)}h** over the **{hf_public_fallback_additivity.get('gap_after_audio_unique_tts_silver_if_accepted_hours', 0)}h** post-silver gap. The deeper **{hf_public_fallback_additivity.get('hf_large_deep_sample_rows', 0)}-row** large-parquet sample raises the combined estimate to **{hf_public_fallback_additivity.get('combined_deep_sample_plus_podcast_fresh_hours', 0)}h**, margin **{hf_public_fallback_additivity.get('combined_deep_sample_margin_after_silver_hours', 0)}h**. Cross-pool exact text/sentence hash overlap between the deep large-parquet sample and full HF podcast rows is **{hf_public_fallback_additivity.get('large_deep_vs_podcast_exact_text_overlap_hashes', 0)} / {hf_public_fallback_additivity.get('large_deep_vs_podcast_exact_sentence_overlap_hashes', 0)}** hashes. Counted clean hours remain **{hf_public_fallback_additivity.get('counted_clean_hours', 0)}h**.",
        "",
        f"HF fallback additivity rule: {hf_public_fallback_additivity.get('counting_rule', '')}",
        "",
        "### HF public fallback license/provenance",
        "",
        f"License/provenance is the current blocker for using the non-guarded HF fallback to close the post-silver gap. The combined deep estimate is **{hf_public_fallback_license.get('estimated_combined_fresh_hours', 0)}h**, but only **{hf_public_fallback_license.get('explicit_compatible_license_tag_fresh_hours', 0)}h** has an explicit compatible license tag under the conservative policy used here. Missing-license fresh hours are **{hf_public_fallback_license.get('missing_license_fresh_hours', 0)}h**, and **{hf_public_fallback_license.get('policy_review_required_license_tag_fresh_hours', 0)}h** is policy-review-required. After license policy, countable estimated fallback is **{hf_public_fallback_license.get('countable_after_license_policy_hours', 0)}h**, leaving **{hf_public_fallback_license.get('gap_after_license_policy_hours', 0)}h** of the post-silver gap uncovered. Counted clean hours remain **{hf_public_fallback_license.get('counted_clean_hours', 0)}h**.",
        "",
        f"The compatible `lilgoose777/nepali_speech_english_translation_shuffle_dataset` slice now has a full embedded-audio audit: **{hf_lilgoose777_full_audio.get('sample_rows', 0)} / {((hf_lilgoose777_full_audio.get('repo_summaries') or [{}])[0]).get('metadata_rows', 0)}** rows, **{hf_lilgoose777_full_audio.get('estimated_locally_fresh_after_text_overlap_hours', 0)}h** fresh after exact local text overlap, full coverage=`{hf_lilgoose777_full_audio.get('full_row_coverage', False)}`, decode/missing errors=`{sum(row.get('decode_error_rows', 0) for row in hf_lilgoose777_full_audio.get('repo_summaries', []))}/{sum(row.get('missing_audio_rows', 0) for row in hf_lilgoose777_full_audio.get('repo_summaries', []))}`. It is still 0 counted until source provenance, PCM dedupe, listening, and packaging pass.",
        "",
        "A second compatible full-audited HF slice is now in the license rollup: `lilgoose777/nepali-english-speech-data` contributes **0.178403h** fresh after exact local text overlap from **93** fully decoded rows. It also remains 0 counted pending upstream-source review, listening labels, and packaging.",
        "",
        f"Full internal exact-PCM and machine audio QC for that slice scanned **{hf_lilgoose777_audio_quality.get('audited_rows', 0)}** rows / **{hf_lilgoose777_audio_quality.get('duration_hours', 0)}h**: unique PCM hashes **{hf_lilgoose777_audio_quality.get('unique_pcm_sha256', 0)}**, internal exact duplicate groups **{hf_lilgoose777_audio_quality.get('internal_exact_pcm_duplicate_groups', 0)}**, risk rows **{hf_lilgoose777_audio_quality.get('risk_rows', 0)}** / **{hf_lilgoose777_audio_quality.get('risk_hours', 0)}h**. Current machine risk is only `very_quiet`.",
        "",
        f"Cross-corpus exact-PCM dedupe for lilgoose777 is now **{hf_lilgoose777_cross_pcm_dedupe.get('status', '')}**: **{hf_lilgoose777_cross_pcm_dedupe.get('reference_fingerprinted_rows', 0)} / {hf_lilgoose777_cross_pcm_dedupe.get('reference_rows', 0)}** k2 reference rows fingerprinted across **{hf_lilgoose777_cross_pcm_dedupe.get('reference_duration_hours', 0)}h**, missing/decode errors **{hf_lilgoose777_cross_pcm_dedupe.get('reference_missing_audio_files', 0)}/{hf_lilgoose777_cross_pcm_dedupe.get('reference_decode_error_rows', 0)}**, exact overlap rows **{hf_lilgoose777_cross_pcm_dedupe.get('overlap_rows', 0)}**. It still does not count until source provenance, listening, risk policy, and final packaging pass.",
        "",
        f"A lilgoose777 local listening pack is ready at `{hf_lilgoose777_listening_pack.get('review_html', '')}`: **{hf_lilgoose777_listening_pack.get('sample_rows', 0)}** rows / **{hf_lilgoose777_listening_pack.get('sample_hours', 0)}h**, copied audio **{hf_lilgoose777_listening_pack.get('copied_audio_files', 0)}**, missing audio **{hf_lilgoose777_listening_pack.get('missing_audio_files', 0)}**. It includes **{hf_lilgoose777_listening_pack.get('selected_risk_rows', 0)} / {hf_lilgoose777_listening_pack.get('risk_population_rows', 0)}** machine-risk rows plus **{hf_lilgoose777_listening_pack.get('selected_nonrisk_rows', 0)}** deterministic non-risk rows; labels remain **{hf_lilgoose777_listening_labels.get('unlabeled_rows', 0)} / {hf_lilgoose777_listening_labels.get('review_rows', 0)}** open.",
        "",
        f"Focused source-provenance audit for lilgoose777 is **{hf_lilgoose777_source_provenance.get('provenance_status', '')}**: HF card license evidence is **{hf_lilgoose777_source_provenance.get('license_evidence_status', '')}** / `{hf_lilgoose777_source_provenance.get('card_license', '')}`, but the README named-upstream-source flag is `{hf_lilgoose777_source_provenance.get('readme_has_named_upstream_source', False)}` and attribution-detail flag is `{hf_lilgoose777_source_provenance.get('readme_has_attribution_detail', False)}`. This keeps source policy open rather than silently treating the compatible license tag as final TTS acceptance.",
        "",
        f"`biplov-thapa/nepali-tts-streamable` is now full-materialized on k2 but remains 0 counted: full decode wrote **{(hf_biplov_tts_streamable.get('k2_full_materialization') or {}).get('rows_written', 0)}** rows / **{(hf_biplov_tts_streamable.get('k2_full_materialization') or {}).get('duration_hours', 0)}h** with missing/decode errors **{(hf_biplov_tts_streamable.get('k2_full_materialization') or {}).get('missing_audio_rows', 0)}/{(hf_biplov_tts_streamable.get('k2_full_materialization') or {}).get('decode_error_rows', 0)}**. Full internal exact-audio dedupe leaves **{hf_biplov_tts_streamable.get('effective_unique_audio_hours', 0)}h** / **{hf_biplov_tts_streamable.get('effective_unique_audio_rows', 0)}** unique audio rows, versus the earlier sampled duplicate-adjusted estimate **{(hf_biplov_tts_streamable.get('sample_internal_dedupe_adjusted') or {}).get('estimated_unique_after_text_audio_hours', 0)}h**. Cross-corpus exact PCM dedupe is `{(hf_biplov_tts_streamable.get('k2_cross_corpus_pcm_dedupe') or {}).get('status', '')}` against **{(hf_biplov_tts_streamable.get('k2_cross_corpus_pcm_dedupe') or {}).get('reference_fingerprinted_rows', 0)}** reference rows / **{(hf_biplov_tts_streamable.get('k2_cross_corpus_pcm_dedupe') or {}).get('reference_duration_hours', 0)}h**, with overlap rows **{(hf_biplov_tts_streamable.get('k2_cross_corpus_pcm_dedupe') or {}).get('overlap_rows', 0)}**. A unique-audio listening pack is ready at `{(hf_biplov_tts_streamable.get('listening_pack') or {}).get('review_html', '')}`: **{(hf_biplov_tts_streamable.get('listening_pack') or {}).get('sample_rows', 0)}** rows / **{(hf_biplov_tts_streamable.get('listening_pack') or {}).get('sample_hours', 0)}h**, missing audio **{(hf_biplov_tts_streamable.get('listening_pack') or {}).get('missing_audio_files', 0)}**, labels open **{(hf_biplov_tts_streamable.get('listening_labels') or {}).get('unlabeled_rows', 0)}**. License status is `{hf_biplov_tts_streamable.get('license_policy_status', '')}`; source provenance is `{hf_biplov_tts_streamable.get('source_provenance_status', '')}`; duplicate surplus rows are **{(hf_biplov_tts_streamable.get('k2_full_internal_dedupe') or {}).get('exact_audio_duplicate_surplus_rows', 0)}**.",
        "",
        f"`Bibek1129/nepali-number-speech-to-text` is quantified but treated as a narrow-domain candidate, not broad TTS-base hours: sampled estimate **{hf_bibek_number_speech.get('estimated_duration_hours', 0)}h** raw/fresh from **{hf_bibek_number_speech.get('sample_rows', 0)}** sampled rows, duplicate surplus **{hf_bibek_number_speech.get('sample_duplicate_surplus_rows', 0)}**, numeric transcript rows **{(hf_bibek_number_speech.get('transcript_stats') or {}).get('numeric_transcript_row_pct', 0)}%**, and augmented filename rows **{(hf_bibek_number_speech.get('transcript_stats') or {}).get('augmented_filename_row_pct', 0)}%**. Domain status is `{hf_bibek_number_speech.get('domain_status', '')}`; license status is `{hf_bibek_number_speech.get('license_policy_status', '')}`; source provenance is `{hf_bibek_number_speech.get('source_provenance_status', '')}`. Counted clean hours remain **{hf_bibek_number_speech.get('counted_clean_hours', 0)}h**.",
        "",
        f"`shunyalabs/nepali-speech-dataset` is now full-materialized on k2: **{(hf_shunyalabs_nepali_speech.get('k2_full_materialization') or {}).get('rows_written', 0)}** rows / **{(hf_shunyalabs_nepali_speech.get('k2_full_materialization') or {}).get('duration_hours', 0)}h** raw with missing/decode errors **{(hf_shunyalabs_nepali_speech.get('k2_full_materialization') or {}).get('missing_audio_rows', 0)}/{(hf_shunyalabs_nepali_speech.get('k2_full_materialization') or {}).get('decode_error_rows', 0)}**. Full internal exact-audio dedupe leaves **{hf_shunyalabs_nepali_speech.get('effective_candidate_hours', 0)}h** / **{(hf_shunyalabs_nepali_speech.get('k2_full_internal_dedupe') or {}).get('unique_audio_sha256', 0)}** unique audio rows, and cross-corpus exact PCM dedupe is `{(hf_shunyalabs_nepali_speech.get('k2_cross_corpus_pcm_dedupe') or {}).get('status', '')}` with overlap rows **{(hf_shunyalabs_nepali_speech.get('k2_cross_corpus_pcm_dedupe') or {}).get('overlap_rows', 0)}**. Machine audio QC is `{(hf_shunyalabs_nepali_speech.get('k2_audio_quality') or {}).get('status', '')}`: **{((hf_shunyalabs_nepali_speech.get('k2_audio_quality') or {}).get('overall') or {}).get('risk_rows', 0)}** risk rows / **{((hf_shunyalabs_nepali_speech.get('k2_audio_quality') or {}).get('overall') or {}).get('risk_hours', 0)}h**. Random listening and QC-risk packs are ready with open labels **{(hf_shunyalabs_nepali_speech.get('listening_labels') or {}).get('unlabeled_rows', 0)} + {(hf_shunyalabs_nepali_speech.get('qc_risk_labels') or {}).get('unlabeled_rows', 0)}**. It remains 0 counted because license is `{hf_shunyalabs_nepali_speech.get('license_policy_status', '')}`, source provenance is `{hf_shunyalabs_nepali_speech.get('source_provenance_status', '')}`, machine-audio risk labels are open, and final packaging/acceptance are open.",
        "",
        *line_table(
            ["Repo", "Fresh h", "License", "Status", "Countable after policy", "Hole"],
            [
                [
                    row.get("repo_id", ""),
                    row.get("fresh_hours", 0),
                    row.get("license", "") or "missing",
                    row.get("status", ""),
                    row.get("countable_after_license_policy_hours", 0),
                    row.get("hole", ""),
                ]
                for row in hf_public_fallback_license.get("rows", [])
            ],
        ),
        "",
        f"HF fallback license rule: {hf_public_fallback_license.get('counting_rule', '')}",
        "",
        "### Firoj large HF schema preflight",
        "",
        f"k2 metadata preflight for `{hf_firoj_schema_preflight.get('repo_id', 'Firoj112/nepali-asr-whisper')}` found **{hf_firoj_schema_preflight.get('parquet_files', 0)}** parquet shards / **{hf_firoj_schema_preflight.get('parquet_bytes', 0)}** bytes. The first **{hf_firoj_schema_preflight.get('inspected_files', 0)}** files contain **{hf_firoj_schema_preflight.get('inspected_file_rows', 0)}** rows, giving an inspected-file-mean row estimate of **{hf_firoj_schema_preflight.get('estimated_rows_from_inspected_file_mean', 0)}** rows across the repo. A bounded k2 duration sample decoded **{hf_firoj_duration_sample.get('sample_rows', 0)}** rows / **{hf_firoj_duration_sample.get('sample_duration_hours', 0)}h** with **{hf_firoj_duration_sample.get('decode_error_rows', 0)}** decode errors; extrapolated from the row estimate, this suggests **{hf_firoj_duration_sample.get('estimated_duration_hours', 0)}h** gross. Exact normalized text overlap on the decoded sample is **{hf_firoj_sample_text_overlap.get('local_catalog_exact_text_overlap_rows', 0)} / {hf_firoj_sample_text_overlap.get('sample_rows', 0)}** rows, so sampled local-fresh estimate is **{hf_firoj_sample_text_overlap.get('estimated_locally_fresh_hours_by_hour_rate', 0)}h**. Schema includes embedded `audio` plus `sentence`, but counted clean hours remain **{hf_firoj_duration_sample.get('counted_clean_hours', hf_firoj_schema_preflight.get('counted_clean_hours', 0))}h**.",
        "",
        f"Firoj rule: {hf_firoj_schema_preflight.get('counting_rule', '')}",
        "",
        "## Public source leads",
        "",
        f"Public GitHub/HF/web search produced **{public_leads.get('lead_rows', 0)}** source leads, with **{public_leads.get('candidate_rows', 0)}** candidate rows and **{public_leads.get('counted_clean_hours', 0)}h** counted. The strongest leads are OpenSLR-derived ASR/TTS corpora, but they are not additive until license, manifest, dedupe, and listening checks pass.",
        "",
        *line_table(
            ["Source", "Class", "Size", "Status", "Next action"],
            [
                [
                    row["source"],
                    row["class"],
                    row["hours_or_size"],
                    row["status"],
                    row["next_action"],
                ]
                for row in public_leads.get("top_candidates", [])[:8]
            ],
        ),
        "",
        "### Public opportunity rollup",
        "",
        f"Audited public leads expose about **{public_opportunity.get('estimated_public_opportunity_hours_nonadditive', 0)}h** of non-counted opportunity from hour/proxy/metadata estimates: **{public_opportunity.get('estimated_public_tts_opportunity_hours_nonadditive', 0)}h** TTS-like and **{public_opportunity.get('estimated_public_asr_opportunity_hours_nonadditive', 0)}h** ASR-like. This is a ceiling/lead ledger, not additive clean data; counted public clean hours remain **{public_opportunity.get('counted_clean_hours', 0)}h**.",
        "",
        *line_table(
            ["Source", "Kind", "Opportunity hours", "Estimate", "Status"],
            [
                [
                    row["source"],
                    row["kind"],
                    row["opportunity_hours"],
                    row["estimate_method"],
                    row["status"],
                ]
                for row in public_opportunity.get("rows", [])[:8]
            ],
        ),
        "",
        "### AI4Bharat Rasa Nepali access audit",
        "",
        f"Rasa Nepali remains **0h counted** and has no usable duration estimate yet. The repo inventory confirms **{ai4bharat_rasa_duration.get('shards', 0)}** Nepali Parquet shards / **{round(float(ai4bharat_rasa_duration.get('repo_file_bytes') or 0) / (1024**3), 3)}GiB**, but the current HF token is not authorized to read the gated payload, so no duration/schema/dedupe/listening work can proceed from this machine.",
        "",
        *line_table(
            ["Probe", "Value"],
            [
                ["duration audit status", ai4bharat_rasa_duration.get("status", "")],
                ["dataset-server endpoint", (ai4bharat_rasa_duration.get("errors") or [{}])[0].get("error", "")],
                ["repo shards inventoried", ai4bharat_rasa_duration.get("shards", "")],
                ["repo bytes inventoried", ai4bharat_rasa_duration.get("repo_file_bytes", "")],
                ["readable shards", ai4bharat_rasa_duration.get("ok_shards", "")],
                ["unreadable shards", ai4bharat_rasa_duration.get("error_shards", "")],
                ["duration hours counted", ai4bharat_rasa_duration.get("duration_hours", "")],
                ["next action", "request/approve gated HF access, then rerun duration/schema/dedupe/listening gates"],
            ],
        ),
        "",
        "### IndicVoices-R Nepali gap closure runbook",
        "",
        f"IndicVoices-R Nepali remains **0h counted**, but it is the strongest fresh public fallback after the guarded YouTube pool: **{indicvoices_gap_row.get('potential_hours', k2_indicvoices_internal_text_unique.get('output_hours', k2_indicvoices_filtered_manifest_audit.get('duration_hours', 0)))}h** strict potential over **{k2_indicvoices_internal_text_unique.get('output_rows', k2_indicvoices_filtered_manifest_audit.get('rows', k2_indicvoices_filtered_manifest_build.get('output_rows', 0)))}** rows. The gross duration-column source is **{indicvoices_gap_row.get('audited_source_hours', indicvoices_runbook.get('fresh_potential_hours', 0))}h** before exact text-overlap and internal repeated-text removal. After audio-unique TTS silver is accepted, the strict candidate would need **{indicvoices_gap_row.get('required_yield_after_audio_unique_silver_pct', indicvoices_runbook.get('yield_needed_after_audio_unique_silver_pct', ''))}%** realized yield to close the remaining gap. Audio is fully materialized and exact-PCM dedupe is closed against the scanned k2/TTS references. Exact accepted-text overlap found **{k2_indicvoices_text_overlap.get('exact_text_overlap_indic_rows', 0)}** rows / **{k2_indicvoices_text_overlap.get('exact_text_overlap_duration_hours', 0)}h**; the filtered k2 candidate manifest has zero remaining accepted-text overlap and zero missing audio. A stricter internal-text-unique package drops **{k2_indicvoices_internal_text_unique.get('dropped_rows', 0)}** repeated-text rows / **{k2_indicvoices_internal_text_unique.get('dropped_hours', 0)}h**, leaving zero exact internal transcript duplicates. Full-package machine audio QC scanned **{(k2_indicvoices_prefinal_audio_quality.get('overall') or {}).get('audited_rows', 0)}** rows and found **{(k2_indicvoices_prefinal_audio_quality.get('overall') or {}).get('risk_rows', 0)}** risk rows / **{(k2_indicvoices_prefinal_audio_quality.get('overall') or {}).get('risk_hours', 0)}h**. A **{k2_indicvoices_listening_pack.get('sample_rows', 0)}-row** listening pack is ready locally at `{k2_indicvoices_local_review_ui.get('html', '')}`; **{k2_indicvoices_listening_labels.get('unlabeled_rows', 0)}/{k2_indicvoices_listening_labels.get('review_rows', 0)}** labels remain open plus final acceptance.",
        "",
        *line_table(
            ["Probe", "Value"],
            [
                ["one-row audio access status", indicvoices_audio_probe.get("status", "")],
                ["probe duration delta seconds", indicvoices_audio_probe.get("duration_delta_seconds", "")],
                ["probe audio format", (indicvoices_audio_probe.get("audio_info") or {}).get("format", "")],
                ["probe samplerate", (indicvoices_audio_probe.get("audio_info") or {}).get("samplerate", "")],
                ["probe channels", (indicvoices_audio_probe.get("audio_info") or {}).get("channels", "")],
                ["k2 preflight status", k2_indicvoices_preflight.get("status", "")],
                ["k2 preflight duration delta seconds", k2_indicvoices_preflight.get("duration_delta_seconds", "")],
                ["k2 preflight stored WAV", k2_indicvoices_preflight.get("stored_wav", "")],
                ["k2 T9 available GiB", round(float(k2_indicvoices_preflight.get("t9_available_bytes") or 0) / (1024**3), 3)],
                ["k2 test materialization status", k2_indicvoices_test_materialization.get("status", "")],
                ["k2 test materialization rows", k2_indicvoices_test_materialization.get("rows_written", "")],
                ["k2 test materialization hours", k2_indicvoices_test_materialization.get("duration_hours_header", "")],
                ["k2 test materialization max duration delta", k2_indicvoices_test_materialization.get("max_duration_delta_seconds", "")],
                ["k2 test materialization manifest", k2_indicvoices_test_materialization.get("manifest_path", "")],
                ["k2 train shard0 materialization status", k2_indicvoices_train_shard_materialization.get("status", "")],
                ["k2 train shard0 materialization rows", k2_indicvoices_train_shard_materialization.get("rows_written", "")],
                ["k2 train shard0 materialization hours", k2_indicvoices_train_shard_materialization.get("duration_hours_header", "")],
                ["k2 train shard0 max duration delta", k2_indicvoices_train_shard_materialization.get("max_duration_delta_seconds", "")],
                ["k2 train shard0 materialization manifest", k2_indicvoices_train_shard_materialization.get("manifest_path", "")],
                ["k2 train materialized shards", k2_indicvoices_materialization_progress.get("materialized_train_shards", "")],
                ["k2 train materialized rows", k2_indicvoices_materialization_progress.get("materialized_train_rows", "")],
                ["k2 train materialized hours", k2_indicvoices_materialization_progress.get("materialized_train_hours_header", "")],
                ["k2 train remaining shards", k2_indicvoices_materialization_progress.get("remaining_train_shards", "")],
                ["k2 train remaining hours", k2_indicvoices_materialization_progress.get("remaining_train_hours", "")],
                ["k2 train materialization progress artifact", args.k2_ai4bharat_indicvoices_materialization_progress],
                ["k2 full materialization status", k2_indicvoices_full_materialization.get("status", "")],
                ["k2 full materialization rows", k2_indicvoices_full_materialization.get("materialized_rows", "")],
                ["k2 full materialization hours", k2_indicvoices_full_materialization.get("materialized_header_hours", "")],
                ["k2 full materialization duration delta seconds", k2_indicvoices_full_materialization.get("duration_delta_seconds", "")],
                ["k2 full materialization artifact", args.k2_ai4bharat_indicvoices_full_materialization],
                ["k2 exact PCM dedupe status", k2_indicvoices_exact_pcm_dedupe.get("status", "")],
                ["k2 exact PCM dedupe Indic rows", k2_indicvoices_exact_pcm_dedupe.get("indic_rows", "")],
                ["k2 exact PCM dedupe unique PCM hashes", k2_indicvoices_exact_pcm_dedupe.get("indic_unique_pcm_sha256", "")],
                ["k2 exact PCM dedupe reference fingerprinted rows", k2_indicvoices_exact_pcm_dedupe.get("reference_fingerprinted_rows", "")],
                ["k2 exact PCM dedupe overlap rows", k2_indicvoices_exact_pcm_dedupe.get("reference_overlap_rows", "")],
                ["k2 exact PCM dedupe artifact", args.k2_ai4bharat_indicvoices_exact_pcm_dedupe],
                ["k2 exact text overlap status", k2_indicvoices_text_overlap.get("status", "")],
                ["k2 exact text overlap Indic rows", k2_indicvoices_text_overlap.get("exact_text_overlap_indic_rows", "")],
                ["k2 exact text overlap hours", k2_indicvoices_text_overlap.get("exact_text_overlap_duration_hours", "")],
                ["k2 internal duplicate text groups", k2_indicvoices_text_overlap.get("internal_duplicate_text_groups", "")],
                ["k2 internal duplicate text surplus rows", k2_indicvoices_text_overlap.get("internal_duplicate_text_surplus_rows", "")],
                ["k2 exact text overlap artifact", args.k2_ai4bharat_indicvoices_text_overlap],
                ["k2 text-overlap drop plan status", k2_indicvoices_text_overlap_drop_plan.get("status", "")],
                ["k2 text-overlap drop rows", k2_indicvoices_text_overlap_drop_plan.get("drop_rows", "")],
                ["k2 text-overlap drop hours", k2_indicvoices_text_overlap_drop_plan.get("drop_hours", "")],
                ["k2 text-overlap rows after drop", k2_indicvoices_text_overlap_drop_plan.get("rows_after_drop", "")],
                ["k2 text-overlap hours after drop", k2_indicvoices_text_overlap_drop_plan.get("hours_after_drop", "")],
                ["k2 text-overlap drop plan artifact", args.k2_ai4bharat_indicvoices_text_overlap_drop_plan],
                ["k2 filtered manifest status", k2_indicvoices_filtered_manifest_build.get("status", "")],
                ["k2 filtered manifest rows", k2_indicvoices_filtered_manifest_build.get("output_rows", "")],
                ["k2 filtered manifest hours", k2_indicvoices_filtered_manifest_build.get("output_hours", "")],
                ["k2 filtered manifest dropped rows", k2_indicvoices_filtered_manifest_build.get("dropped_rows", "")],
                ["k2 filtered manifest missing audio files", k2_indicvoices_filtered_manifest_build.get("missing_audio_files", "")],
                ["k2 filtered combined manifest", k2_indicvoices_filtered_manifest_build.get("combined_manifest", "")],
                ["k2 filtered manifest build artifact", args.k2_ai4bharat_indicvoices_filtered_manifest_build],
                ["k2 filtered manifest audit status", k2_indicvoices_filtered_manifest_audit.get("status", "")],
                ["k2 filtered manifest audit rows", k2_indicvoices_filtered_manifest_audit.get("rows", "")],
                ["k2 filtered manifest audit hours", k2_indicvoices_filtered_manifest_audit.get("duration_hours", "")],
                ["k2 filtered manifest dropped IDs present", k2_indicvoices_filtered_manifest_audit.get("dropped_ids_present", "")],
                ["k2 filtered manifest exact text overlap rows", k2_indicvoices_filtered_manifest_audit.get("exact_text_overlap_rows", "")],
                ["k2 filtered manifest audit missing audio files", k2_indicvoices_filtered_manifest_audit.get("missing_audio_files", "")],
                ["k2 filtered manifest audit artifact", args.k2_ai4bharat_indicvoices_filtered_manifest_audit],
                ["k2 internal-text-unique status", k2_indicvoices_internal_text_unique.get("status", "")],
                ["k2 internal-text-unique rows", k2_indicvoices_internal_text_unique.get("output_rows", "")],
                ["k2 internal-text-unique hours", k2_indicvoices_internal_text_unique.get("output_hours", "")],
                ["k2 internal repeated text rows dropped", k2_indicvoices_internal_text_unique.get("dropped_rows", "")],
                ["k2 internal repeated text hours dropped", k2_indicvoices_internal_text_unique.get("dropped_hours", "")],
                ["k2 internal duplicate text surplus after", k2_indicvoices_internal_text_unique.get("internal_duplicate_text_surplus_rows_after", "")],
                ["k2 internal-text-unique manifest", k2_indicvoices_internal_text_unique.get("output_manifest", "")],
                ["k2 internal-text-unique artifact", args.k2_ai4bharat_indicvoices_internal_text_unique],
                ["k2 strict prefinal package status", k2_indicvoices_prefinal_package.get("status", "")],
                ["k2 strict prefinal package rows", k2_indicvoices_prefinal_package.get("rows", "")],
                ["k2 strict prefinal package hours", k2_indicvoices_prefinal_package.get("duration_hours", "")],
                ["k2 strict prefinal package remote root", k2_indicvoices_prefinal_package.get("remote_root", "")],
                ["k2 strict prefinal package audit status", k2_indicvoices_prefinal_package_audit.get("status", "")],
                ["k2 strict prefinal package audit rows", k2_indicvoices_prefinal_package_audit.get("manifest_rows", "")],
                ["k2 strict prefinal package audit hours", k2_indicvoices_prefinal_package_audit.get("duration_hours", "")],
                ["k2 strict prefinal package audit missing audio", k2_indicvoices_prefinal_package_audit.get("missing_audio_files", "")],
                ["k2 strict prefinal package audit exact PCM duplicate groups", k2_indicvoices_prefinal_package_audit.get("exact_pcm_duplicate_groups", "")],
                ["k2 strict prefinal package artifact", args.k2_ai4bharat_indicvoices_prefinal_package],
                ["k2 strict prefinal package audit artifact", args.k2_ai4bharat_indicvoices_prefinal_package_audit],
                ["k2 strict prefinal audio QC status", k2_indicvoices_prefinal_audio_quality.get("status", "")],
                ["k2 strict prefinal audio QC audited rows", (k2_indicvoices_prefinal_audio_quality.get("overall") or {}).get("audited_rows", "")],
                ["k2 strict prefinal audio QC risk rows", (k2_indicvoices_prefinal_audio_quality.get("overall") or {}).get("risk_rows", "")],
                ["k2 strict prefinal audio QC risk hours", (k2_indicvoices_prefinal_audio_quality.get("overall") or {}).get("risk_hours", "")],
                ["k2 strict prefinal audio QC clipping-risk rows", (k2_indicvoices_prefinal_audio_quality.get("overall") or {}).get("clipping_risk_rows", "")],
                ["k2 strict prefinal audio QC high-near-silence rows", (k2_indicvoices_prefinal_audio_quality.get("overall") or {}).get("high_near_silence_rows", "")],
                ["k2 strict prefinal audio QC missing/decode errors", f"{(k2_indicvoices_prefinal_audio_quality.get('overall') or {}).get('missing_audio_files', '')}/{(k2_indicvoices_prefinal_audio_quality.get('overall') or {}).get('decode_error_rows', '')}"],
                ["k2 strict prefinal audio QC artifact", args.k2_ai4bharat_indicvoices_prefinal_audio_quality],
                ["k2 strict QC-risk review pack status", k2_indicvoices_qc_risk_pack.get("status", "")],
                ["k2 strict QC-risk review pack rows", k2_indicvoices_qc_risk_pack.get("sample_rows", "")],
                ["k2 strict QC-risk review pack hours", k2_indicvoices_qc_risk_pack.get("sample_hours", "")],
                ["k2 strict QC-risk review pack unlabeled", k2_indicvoices_qc_risk_labels.get("unlabeled_rows", "")],
                ["k2 strict QC-risk review HTML", k2_indicvoices_qc_risk_pack.get("review_html", "")],
                ["k2 strict QC-risk review pack artifact", args.k2_ai4bharat_indicvoices_qc_risk_pack],
                ["license attribution status", indicvoices_license_attribution.get("status", "")],
                ["license attribution ready", indicvoices_license_attribution.get("attribution_ready", "")],
                ["license policy decision closed", indicvoices_license_attribution.get("policy_decision_closed", "")],
                ["license attribution source URL", indicvoices_license_attribution.get("source_url", "")],
                ["license attribution SPDX", indicvoices_license_attribution.get("license_spdx", "")],
                ["license attribution notice", indicvoices_license_attribution.get("notice_path", "")],
                ["license attribution artifact", args.ai4bharat_indicvoices_license_attribution],
                ["policy decision packet status", indicvoices_policy_decision_packet.get("status", "")],
                ["policy decision packet action", indicvoices_policy_decision_packet.get("recommended_current_action", "")],
                ["policy decision packet artifact", args.ai4bharat_indicvoices_policy_decision_packet],
                ["policy decision record template status", indicvoices_policy_decision_record_template.get("status", "")],
                ["policy decision record template artifact", args.ai4bharat_indicvoices_policy_decision_record_template],
                ["k2 listening pack status", k2_indicvoices_listening_pack.get("status", "")],
                ["k2 listening pack sample rows", k2_indicvoices_listening_pack.get("sample_rows", "")],
                ["k2 listening pack sample hours", k2_indicvoices_listening_pack.get("sample_hours", "")],
                ["k2 listening pack copied audio files", k2_indicvoices_listening_pack.get("copied_audio_files", "")],
                ["k2 listening pack missing audio files", k2_indicvoices_listening_pack.get("missing_audio_files", "")],
                ["k2 listening pack review sheet", k2_indicvoices_listening_pack.get("review_sheet", "")],
                ["k2 listening pack local summary", args.k2_ai4bharat_indicvoices_listening_pack],
                ["k2 strict listening alignment status", k2_indicvoices_strict_listening_alignment.get("status", "")],
                ["k2 strict listening valid rows", k2_indicvoices_strict_listening_alignment.get("valid_review_rows", "")],
                ["k2 strict listening stale rows", k2_indicvoices_strict_listening_alignment.get("stale_review_rows", "")],
                ["k2 strict listening missing audio rows", k2_indicvoices_strict_listening_alignment.get("missing_local_audio_rows", "")],
                ["k2 strict listening alignment artifact", args.k2_ai4bharat_indicvoices_strict_listening_alignment],
                ["k2 listening labeled rows", k2_indicvoices_listening_labels.get("labeled_rows", "")],
                ["k2 listening unlabeled rows", k2_indicvoices_listening_labels.get("unlabeled_rows", "")],
                ["k2 listening label summary", args.k2_ai4bharat_indicvoices_listening_labels],
                ["local review audio status", k2_indicvoices_local_review_audio.get("status", "")],
                ["local review audio files", k2_indicvoices_local_review_audio.get("audio_file_count", "")],
                ["local review audio bytes", k2_indicvoices_local_review_audio.get("audio_bytes", "")],
                ["local review sheet", k2_indicvoices_local_review_audio.get("local_review_sheet", "")],
                ["local review UI status", k2_indicvoices_local_review_ui.get("status", "")],
                ["local review HTML", k2_indicvoices_local_review_ui.get("html", "")],
            ],
        ),
        "",
        *line_table(
            ["Gate", "Status", "Evidence"],
            [
                [gate["gate"], gate["status"], gate["evidence"]]
                for gate in indicvoices_runbook.get("gates", [])
            ],
        ),
        "",
        "### IndicVoices-R acceptance readiness",
        "",
        f"Canonical readiness status: **{indicvoices_acceptance_readiness.get('status', '')}**. The filtered candidate remains **{indicvoices_acceptance_readiness.get('counted_clean_hours', 0)}h counted** with **{indicvoices_acceptance_readiness.get('candidate_hours', 0)}h / {indicvoices_acceptance_readiness.get('candidate_rows', 0)} rows** available only after the remaining gates close. Blocking gates are: `{', '.join(indicvoices_acceptance_readiness.get('blocking_gates', []))}`.",
        "",
        *line_table(
            ["Gate", "State", "Evidence", "Hole"],
            [
                [gate["gate"], gate["state"], gate["evidence"], gate["hole"]]
                for gate in indicvoices_acceptance_readiness.get("gates", [])
            ],
        ),
        "",
        "### IndicVoices-R policy decision packet",
        "",
        f"Policy packet status: **{indicvoices_policy_decision_packet.get('status', '')}**. It keeps IndicVoices-R at **{indicvoices_policy_decision_packet.get('counted_clean_hours', 0)}h counted** and recommends `{indicvoices_policy_decision_packet.get('recommended_current_action', '')}` until labels and a policy-owner decision close. License source: `{indicvoices_policy_decision_packet.get('license_spdx', '')}` at {indicvoices_policy_decision_packet.get('license_url', '')}.",
        f"Policy decision record template: **{indicvoices_policy_decision_record_template.get('status', '')}** at `{args.ai4bharat_indicvoices_policy_decision_record_template}`. Fill this with one of `{', '.join(indicvoices_policy_decision_record_template.get('allowed_decisions', []))}` to make the license-policy decision auditable; this template itself does not close the gate.",
        "",
        *line_table(
            ["Decision option", "Meaning"],
            [
                [option["decision"], option["meaning"]]
                for option in indicvoices_policy_decision_packet.get("decision_options", [])
            ],
        ),
        "",
        *line_table(
            ["Required attribution target"],
            [[target] for target in indicvoices_policy_decision_packet.get("required_attribution_targets", [])],
        ),
        "",
        "### OpenSLR 54 ASR audit",
        "",
        f"OpenSLR 54 is a large public ASR source with **{openslr54.get('candidate_asr_hours_proxy', 0)}h** aligned HF-mirror metadata duration over **{openslr54.get('rows', [{}])[0].get('manifest_rows', 0) if openslr54.get('rows') else 0}** official manifest rows. It is already represented in the accepted ASR base as `slr54_gold_v1` (**{gap_closure_queue.get('openslr54_accepted_asr_hours', 0)}h** in the release marker), so it is not fresh gap closure unless a later dedupe audit proves non-overlapping audio.",
        "",
        *line_table(
            ["Source", "Proxy hours", "Alignment", "Rows", "Speakers", "Private overlap", "License"],
            [
                [
                    row["source"],
                    row["duration_hours_proxy"],
                    row.get("duration_proxy_alignment", ""),
                    row["manifest_rows"],
                    row["unique_speaker_ids"],
                    row["private_staging_stem_overlap"],
                    row["license"],
                ]
                for row in openslr54.get("rows", [])
            ],
        ),
        "",
        "### OpenSLR 43 TTS audit",
        "",
        f"OpenSLR 43 is a human Nepali TTS source candidate with **{openslr43.get('candidate_tts_base_hours', 0)}h** measured from WAV headers on k2, still **{openslr43.get('counted_clean_hours', 0)}h counted** until CC BY-SA compatibility, dedupe, listening, and packaging pass.",
        "",
        *line_table(
            ["Source", "Hours", "WAVs", "Manifest rows", "License", "Status"],
            [
                [
                    row["source"],
                    row["duration_hours"],
                    row["wav_files"],
                    row["manifest_rows"],
                    row["license"],
                    row["status"],
                ]
                for row in openslr43.get("rows", [])
            ],
        ),
        "",
        *line_table(
            ["Gate", "Value"],
            [
                ["k2 overlap audit status", openslr43_overlap.get("status", "")],
                ["reference rows scanned", openslr43_overlap.get("reference_rows", "")],
                ["reference fingerprinted rows", openslr43_overlap.get("reference_fingerprinted_rows", "")],
                ["OpenSLR fingerprinted rows", openslr43_overlap.get("openslr_fingerprinted_rows", "")],
                ["exact PCM overlap OpenSLR rows", openslr43_overlap.get("exact_pcm_overlap_openslr_rows", "")],
                ["exact text overlap OpenSLR rows", openslr43_overlap.get("exact_text_overlap_openslr_rows", "")],
                ["internal exact PCM duplicate groups", openslr43_overlap.get("internal_pcm_duplicate_groups", "")],
                ["internal duplicate text groups", openslr43_overlap.get("internal_text_duplicate_groups", "")],
                ["listening pack status", openslr43_listening_pack.get("status", "")],
                ["listening review rows", openslr43_listening_pack.get("review_rows", "")],
                ["listening missing audio files", openslr43_listening_pack.get("missing_audio_files", "")],
                ["local review HTML", openslr43_listening_pack.get("review_html", "")],
            ],
        ),
        "",
        "### Common Voice Nepali audit",
        "",
        f"Official Common Voice Nepali metadata shows **{common_voice.get('candidate_validated_hours', 0)}h validated** out of **{common_voice.get('candidate_recorded_hours', 0)}h recorded**, still **{common_voice.get('counted_clean_hours', 0)}h counted** until download, dedupe, listening, and packaging pass.",
        "",
        *line_table(
            ["Release", "Locale", "Validated hours", "Recorded hours", "Validated clips", "Speakers", "License"],
            [
                [
                    row["release"],
                    row["locale"],
                    row["validated_hours"],
                    row["recorded_hours"],
                    row["validated_clips"],
                    row["speakers"],
                    row["license"],
                ]
                for row in common_voice.get("rows", [])
            ],
        ),
        "",
        *line_table(
            ["Access gate", "Value"],
            [
                ["download access status", common_voice_access.get("status", "")],
                ["MDC API key present", common_voice_access.get("api_key_present", "")],
                ["dataset endpoint status", (common_voice_access.get("dataset_probe") or {}).get("status_code", "")],
                ["download endpoint status", (common_voice_access.get("download_probe") or {}).get("status_code", "")],
                ["dataset id", common_voice_access.get("dataset_id", "")],
                ["download endpoint", common_voice_access.get("download_endpoint", "")],
                ["next action", "create/use MDC API key, accept dataset terms in the web UI, rerun download/access probe"],
            ],
        ),
        "",
        "### GitHub audio index audit",
        "",
        f"The GitHub index rows resolve to **{github_audio_opportunity.get('repo_count', len(github_audio_index.get('rows', [])))}** concrete audio repos with **{github_audio_opportunity.get('total_duration_hours', github_audio_index.get('total_duration_hours', 0))}h** directly decodable audio in local archive checks. General clean-base candidate hours are **{github_audio_opportunity.get('general_clean_base_candidate_hours', 0)}h**, and counted clean hours remain **{github_audio_opportunity.get('counted_clean_hours', github_audio_index.get('counted_clean_hours', 0))}h**. {github_audio_opportunity.get('conclusion', 'These are not a serious path to the 1000h gap.')}",
        f"GitHub/local tooling scorecard: **{github_local_tooling_scorecard.get('status', '')}**. GitHub indexed audio source hours **{github_local_tooling_scorecard.get('github_audio_source_hours', 0)}h**, GitHub counted clean hours **{github_local_tooling_scorecard.get('github_audio_counted_clean_hours', 0)}h**, local tooling ready **{github_local_tooling_scorecard.get('local_tooling_ready', '')}**, k2 deployment ready **{github_local_tooling_scorecard.get('k2_deployment_ready', '')}**. This separates usable tools from countable audio sources.",
        "",
        *line_table(
            ["Repo", "Class", "Hours", "Audio files", "Readable", "License", "Status"],
            [
                [
                    row["repo"],
                    row.get("source_class", row.get("class", "")),
                    row["duration_hours"],
                    row["audio_files"],
                    row["readable_audio_files"],
                    row["github_license"],
                    row["status"],
                ]
                for row in github_audio_opportunity.get("rows", github_audio_index.get("rows", []))
            ],
        ),
        "",
        f"GitHub rule: {github_audio_opportunity.get('counting_rule', github_audio_index.get('counting_rule', ''))}",
        "",
        "### Public HF OpenSLR mirror audit",
        "",
        "The OpenSLR-style HF mirrors expose metadata/zips/parquet rather than loose audio files, so path-stem overlap is not enough. Metadata samples confirm useful manifest scale, but still count **0h** until full license, duration, dedupe, listening, and packaging checks pass.",
        "",
        *line_table(
            ["Repo", "Files", "Audio files", "Manifest files", "Private-stem overlap", "Status"],
            [
                [
                    row["repo_id"],
                    row["file_count"],
                    row["audio_file_count"],
                    row["manifest_file_count"],
                    row["private_audio_stem_overlap"],
                    row["status"],
                ]
                for row in public_hf_mirrors.get("repos", [])
            ],
        ),
        "",
        *line_table(
            ["Repo", "File", "Rows", "Status"],
            [
                [
                    row["repo_id"],
                    row["file"],
                    row["rows"],
                    row["status"],
                ]
                for row in public_hf_metadata.get("rows", [])
            ],
        ),
        "",
        f"Duration audit of these public metadata files shows **{public_hf_metadata_durations.get('unique_non_augmented_public_manifest_hours', 0)}h** in non-augmented manifests, but **{public_hf_metadata_durations.get('counted_clean_hours', 0)}h** counted. Direct private-staging stem overlap is already present, so these remain source leads rather than additive clean hours.",
        "",
        *line_table(
            ["Repo", "File", "Hours", "Private overlap", "Method"],
            [
                [
                    row["repo_id"],
                    row["file"],
                    row["duration_hours"],
                    row["private_stem_overlap"],
                    row["duration_method"],
                ]
                for row in public_hf_metadata_durations.get("rows", [])
            ],
        ),
        "",
        "## k2 legacy remote inventory",
        "",
        f"Older k2 summaries list **{k2_legacy.get('historical_nonadditive_hours_listed', 0)}h** of historical selected/text-clean/source-policy hours. These are **not additive** to the current totals because the accepted subsets are already represented in the ASR ledger, strict TTS handoffs, or current dedupe/silver rollups. The only actionable item repeated here is the same guarded **{k2_legacy.get('guarded_estimated_candidate_hours', 0)}h** candidate pool already shown in `tts_candidate_pool_rollup_20260613`.",
        "",
        *line_table(
            ["Pool", "Class", "Hours", "Next action"],
            [
                [row["pool"], row["class"], row["hours"], row["next_action"]]
                for row in k2_legacy.get("pools", [])
            ],
        ),
        "",
        "## Verification holes still acknowledged",
        "",
    ]
    for item in tts["holes"]:
        if item == "Current dedupe uses metadata keys, video/time, video/text, and audio path where available; it is not a full audio fingerprint pass.":
            lines.append(
                "- TTS silver handoff has an exact-PCM k2 fingerprint pass and audio-unique staging manifests, but broader public/HF/YouTube candidates are still not deduped against every accepted packaged waveform."
            )
        else:
            lines.append(f"- {item}")
    if k2_handoff_audio_fingerprints.get("exact_pcm_duplicate_groups"):
        lines.append(
            f"- Full k2 handoff audio fingerprinting found {k2_handoff_audio_fingerprints.get('exact_pcm_duplicate_groups')} exact PCM duplicate groups; use the audio-unique manifests that remove the {k2_handoff_audio_fingerprints.get('exact_pcm_duplicate_surplus_rows')} surplus rows before final TTS-base acceptance."
        )
    if listening_audio_unique_alignment.get("stale_master_rows"):
        stale_ids = ", ".join(row.get("master_review_id", "") for row in listening_audio_unique_alignment.get("stale_rows", []))
        lines.append(
            f"- Current listening master has {listening_audio_unique_alignment.get('stale_master_rows')} stale row after exact duplicate removal ({stale_ids}); replace it before using a 480-row listening result for audio-unique final acceptance."
        )
    lines.extend(
        [
            "",
            "## Source artifacts",
            "",
            f"- ASR/TTS planning ledger: `{args.ledger}`",
            f"- HF accepted ASR release audit: `{args.hf_accepted_asr}`",
            f"- TTS silver rollup: `{args.tts_rollup}`",
            f"- TTS final acceptance queue: `{args.acceptance_queue}`",
            f"- TTS candidate pool rollup: `{args.candidate_pool}`",
            f"- TTS listening review runbook: `{args.listening_runbook}`",
            f"- TTS listening local audio bundle summary: `{args.listening_audio}`",
            f"- TTS listening local review UI summary: `{args.listening_review_ui}`",
            f"- TTS listening review risk summary: `{args.listening_risk}`",
            f"- TTS listening sampling coverage audit: `{args.listening_sampling_coverage}`",
            f"- TTS listening audio fingerprint audit: `{args.listening_fingerprints}`",
            f"- TTS silver handoff packaging audit: `{args.tts_handoff_packaging}`",
            f"- k2 TTS audio-unique prefinal package: `{args.tts_prefinal_package}`",
            f"- k2 TTS audio-unique prefinal package audit: `{args.tts_prefinal_package_audit}`",
            f"- k2 TTS audio-unique prefinal audio quality audit: `{args.tts_prefinal_audio_quality}`",
            f"- TTS QC-risk supplemental listening pack: `{args.tts_qc_risk_listening_pack}`",
            f"- TTS QC-risk supplemental review UI: `{args.tts_qc_risk_review_ui}`",
            f"- TTS final acceptance gate audit: `{args.tts_final_acceptance_gate}`",
            f"- k2 TTS handoff audio reference audit: `{args.k2_handoff_audio_references}`",
            f"- k2 TTS handoff audio fingerprint audit: `{args.k2_handoff_audio_fingerprints}`",
            f"- k2 TTS exact duplicate drop plan: `{args.k2_exact_duplicate_drop_plan}`",
            f"- k2 TTS audio-unique manifest build: `{args.k2_audio_unique_manifest_build}`",
            f"- k2 TTS audio-unique manifest audit: `{args.k2_audio_unique_manifest_audit}`",
            f"- TTS listening/audio-unique alignment audit: `{args.listening_audio_unique_alignment}`",
            f"- TTS listening/audio-unique repair: `{args.listening_audio_unique_repair}`",
            f"- Listening review pack index: `{args.listening_review_pack_index}`",
            f"- Acceptance yield thresholds: `{args.acceptance_yield_thresholds}`",
            f"- Labeling throughput forecast: `{args.labeling_throughput_forecast}`",
            f"- Shortest-path labeling runbook: `{args.shortest_path_labeling_runbook}`",
            f"- Shortest-path labeling status: `{args.shortest_path_labeling_status}`",
            f"- Shortest-path review UI integrity: `{args.shortest_path_review_ui_integrity}`",
            f"- Low-risk review UI integrity: `{args.low_risk_review_ui_integrity}`",
            f"- Available label apply summary: `{args.available_label_apply_summary}`",
            f"- 1000h closure blocker board: `{args.closure_blocker_board}`",
            f"- Shortest-path labeling dashboard: `{args.shortest_path_labeling_dashboard}`",
            f"- Post-label acceptance checklist: `{args.post_label_acceptance_checklist}`",
            f"- Machine low-risk 1000h triage: `{args.machine_low_risk_triage}`",
            f"- Low-risk backfill review packs: `{args.low_risk_backfill}`",
            f"- Low-risk backfill labeling status: `{args.low_risk_backfill_status}`",
            f"- Low-risk focused review packs: `{args.low_risk_focused_review_packs}`",
            f"- Low-risk labeling handoff: `{args.low_risk_labeling_handoff}`",
            f"- Low-risk label apply roundtrip audit: `{args.low_risk_label_apply_roundtrip}`",
            f"- Low-risk review-now index: `{args.low_risk_review_now}`",
            f"- Low-risk review shards: `{args.low_risk_review_shards}`",
            f"- Low-risk reviewer assignments: `{args.low_risk_reviewer_assignments}`",
            f"- Low-risk reviewer progress: `{args.low_risk_reviewer_progress}`",
            f"- Low-risk reviewer handoffs: `{args.low_risk_reviewer_handoffs}`",
            f"- Low-risk shard export import: `{args.low_risk_shard_export_import}`",
            f"- Low-risk shard export import roundtrip audit: `{args.low_risk_shard_export_import_roundtrip}`",
            f"- Low-risk review shard merge: `{args.low_risk_review_shard_merge}`",
            f"- Low-risk shard merge roundtrip audit: `{args.low_risk_shard_merge_roundtrip}`",
            f"- Low-risk label export process: `{args.low_risk_label_export_process}`",
            f"- Machine label prefill proposal: `{args.machine_label_prefill}`",
            f"- ASR-assisted machine label prefill proposal: `{args.asr_assisted_machine_label_prefill}`",
            f"- Machine-prefill exception review: `{args.machine_prefill_exception_review}`",
            f"- ASR-assisted exception review: `{args.asr_assisted_exception_review}`",
            f"- Machine-prefill exception export process: `{args.machine_prefill_exception_export_process}`",
            f"- Machine-prefill exception roundtrip audit: `{args.machine_prefill_exception_roundtrip}`",
            f"- ASR-assisted exception export process: `{args.asr_assisted_exception_export_process}`",
            f"- ASR-assisted exception roundtrip audit: `{args.asr_assisted_exception_roundtrip}`",
            f"- TTS existing low-risk SNR backfill: `{args.tts_existing_low_risk_snr_backfill}`",
            f"- Low-risk machine audio evidence: `{args.low_risk_machine_audio_evidence}`",
            f"- Background-noise automation coverage: `{args.background_noise_automation_coverage}`",
            f"- Secondary noise proxy audit: `{args.secondary_noise_proxy_audit}`",
            f"- Stronger noise automation decision: `{args.stronger_noise_automation_decision}`",
            f"- Stop/go stronger noise probe: `{args.stop_go_stronger_noise_probe}`",
            f"- Stop/go promising enhancement package: `{args.stop_go_promising_enhancement_package}`",
            f"- Stop/go promising enhancement k2 deploy: `{args.stop_go_promising_enhancement_k2_deploy}`",
            f"- Stop/go noisereduce probe summary: `{args.stop_go_noisereduce_probe_summary}`",
            f"- DeepFilter noise probe: `{args.deepfilter_noise_probe}`",
            f"- DeepFilter ASR comparison sheet: `{args.deepfilter_asr_comparison}`",
            f"- DeepFilter ASR comparison summary: `{args.deepfilter_asr_comparison_summary}`",
            f"- DeepFilter stable review packet: `{args.deepfilter_stable_review_packet}`",
            f"- Stop/go noisereduce ASR comparison sheet: `{args.stop_go_noisereduce_asr_comparison}`",
            f"- Stop/go noisereduce ASR comparison summary: `{args.stop_go_noisereduce_asr_comparison_summary}`",
            f"- Stop/go enhanced candidate review packet: `{args.stop_go_enhanced_candidate_review_packet}`",
            f"- Enhanced audio review index: `{args.enhanced_audio_review_index}`",
            f"- TTS low-risk backfill score merge: `{args.tts_low_risk_backfill_score_merge}`",
            f"- Machine acceptance frontier: `{args.machine_acceptance_frontier}`",
            f"- Machine acceptance policy packet: `{args.machine_acceptance_policy_packet}`",
            f"- ASR-assisted single-human dashboard: `{args.asr_assisted_single_human_dashboard}`",
            f"- ASR-assisted hour accounting preview: `{args.asr_assisted_hour_accounting_preview}`",
            f"- ASR-fail audit decision packet: `{args.asr_fail_audit_decision_packet}`",
            f"- ASR-fail priority audit review: `{args.asr_fail_priority_audit_review}`",
            f"- Single-human review sequence: `{args.single_human_review_sequence}`",
            f"- Single-human staged export process: `{args.single_human_staged_export_process}`",
            f"- Single-human staged roundtrip: `{args.single_human_staged_roundtrip}`",
            f"- Single-human post-export accounting preview: `{args.single_human_post_export_accounting}`",
            f"- Single-human residual decision packet: `{args.single_human_residual_decision_packet}`",
            f"- Single-human stop/go queue: `{args.single_human_stop_go_queue}`",
            f"- Single-human stop/go review UI: `{args.single_human_stop_go_review}`",
            f"- Single-human stop/go progress: `{args.single_human_stop_go_progress}`",
            f"- Single-human stop/go export process: `{args.single_human_stop_go_export_process}`",
            f"- Single-human stop/go roundtrip: `{args.single_human_stop_go_roundtrip}`",
            f"- Single-human stop/go operator runbook: `{args.single_human_stop_go_operator_runbook}`",
            f"- Caption-stability policy impact: `{args.caption_stability_policy_impact}`",
            f"- Caption-policy reduced stop/go review: `{args.caption_policy_reduced_stop_go_review}`",
            f"- Caption-policy reduced export combine: `{args.caption_policy_reduced_export_combine}`",
            f"- Caption-policy reduced roundtrip audit: `{args.caption_policy_reduced_roundtrip}`",
            f"- Caption-stability policy decision packet: `{args.caption_stability_policy_decision_packet}`",
            f"- Caption-stability policy decision record template: `{args.caption_stability_policy_decision_record_template}`",
            f"- FastConformer Space text-match sample: `{args.fastconformer_space_text_match_sample}`",
            f"- FastConformer Space text-match full run: `{args.fastconformer_space_text_match_full}`",
            f"- Risk-exclusion acceptance checklist: `{args.risk_exclusion_acceptance_checklist}`",
            f"- Risk-excluded low-risk package: `{args.risk_excluded_package}`",
            f"- Risk-excluded low-risk package audit: `{args.risk_excluded_package_audit}`",
            f"- Risk-excluded speaker separation audit: `{args.risk_excluded_speaker_separation_audit}`",
            f"- Risk-exclusion accounting preview: `{args.risk_exclusion_accounting_preview}`",
            f"- Risk-exclusion label yield forecast: `{args.risk_exclusion_label_yield_forecast}`",
            f"- Risk-exclusion post-label decision: `{args.risk_exclusion_post_label_decision}`",
            f"- Low-risk yield shortfall fallback plan: `{args.low_risk_yield_shortfall_fallback_plan}`",
            f"- Legacy podcast requeue preflight: `{args.legacy_podcast_requeue_preflight}`",
            f"- Clean audio pipeline map: `{args.pipeline_map}`",
            f"- k2 cleaner deployment inventory: `{args.k2_cleaner_inventory}`",
            f"- k2 utilization audit: `{args.k2_utilization}`",
            f"- k2 next-action queue: `{args.k2_next_action_queue}`",
            f"- Clean audio fallback readiness board: `{args.clean_audio_fallback_readiness_board}`",
            f"- Policy/export gate board: `{args.policy_export_gate_board}`",
            f"- Audio-clean automation scorecard: `{args.audio_clean_automation_scorecard}`",
            f"- Audio-tool runtime audit: `{args.audio_tool_runtime_audit}`",
            f"- Background-noise holes board: `{args.background_noise_holes_board}`",
            f"- 1000h closure action board: `{args.closure_action_board}`",
            f"- YouTube/podcast pipeline readiness: `{args.youtube_podcast_pipeline_readiness}`",
            f"- YouTube/podcast source ledger: `{args.youtube_podcast_source_ledger}`",
            f"- Podcast extra candidate channels: `{args.podcast_extra}`",
            f"- HF-visible inventory: `{args.hf_visible_summary}`",
            f"- Private HF clean-source readiness: `{args.private_hf_clean_source_readiness}`",
            f"- Private HF visibility audit: `{args.private_hf_visibility_audit}`",
            f"- Clean audio source ledger: `{args.clean_audio_source_ledger}`",
            f"- Broad HF Nepali audio leads: `{args.hf_nepali_audio_leads}`",
            f"- HF lead coverage matrix: `{args.hf_lead_coverage}`",
            f"- HF machine-clean candidate summary: `{args.hf_machine_clean_candidate_summary}`",
            f"- HF machine-clean unique-audio manifest: `{args.hf_machine_clean_unique_audio_manifest}`",
            f"- HF machine-clean cross-source audio-unique manifest: `{args.hf_machine_clean_cross_source_audio_unique}`",
            f"- HF machine-clean provenance matrix: `{args.hf_machine_clean_provenance_matrix}`",
            f"- HF machine-clean unique-audio review pack: `{args.hf_machine_clean_unique_audio_review_pack}`",
            f"- HF machine-clean unique-audio review UI: `{args.hf_machine_clean_unique_audio_review_ui}`",
            f"- HF machine-clean unique-audio review labels: `{args.hf_machine_clean_unique_audio_review_labels}`",
            f"- HF InfoBay call-center access audit: `{args.hf_infobay_access}`",
            f"- HF podcast code-switch lead audit: `{args.hf_podcast_code_switch_audit}`",
            f"- Bijay13 HF podcast code-switch full candidate audit: `{args.hf_bijay13_podcast_code_switch}`",
            f"- Sushant accounting audit: `{args.sushant_accounting_audit}`",
            f"- Private HF clean manifest accounting: `{args.private_hf_clean_manifest_accounting}`",
            f"- Private HF clean manifest metadata mirror: `{args.private_hf_clean_manifest_metadata_mirror}`",
            f"- Small HF parquet audio candidate audit: `{args.hf_small_parquet_audio_audit}`",
            f"- Large HF parquet sampled audio audit: `{args.hf_large_parquet_audio_sample}`",
            f"- HF lilgoose777 full embedded-audio audit: `{args.hf_lilgoose777_full_audio}`",
            f"- HF lilgoose777 full audio quality/dedupe audit: `{args.hf_lilgoose777_audio_quality}`",
            f"- HF lilgoose777 cross-corpus PCM dedupe audit: `{args.hf_lilgoose777_cross_pcm_dedupe}`",
            f"- HF lilgoose777 listening pack: `{args.hf_lilgoose777_listening_pack}`",
            f"- HF lilgoose777 listening labels: `{args.hf_lilgoose777_listening_labels}`",
            f"- HF lilgoose777 source provenance audit: `{args.hf_lilgoose777_source_provenance}`",
            f"- HF public fallback additivity audit: `{args.hf_public_fallback_additivity}`",
            f"- HF public fallback license/provenance audit: `{args.hf_public_fallback_license}`",
            f"- Firoj HF schema preflight: `{args.hf_firoj_schema_preflight}`",
            f"- Firoj HF duration sample: `{args.hf_firoj_duration_sample}`",
            f"- Firoj HF sample text overlap: `{args.hf_firoj_sample_text_overlap}`",
            f"- Biplov HF TTS streamable candidate audit: `{args.hf_biplov_tts_streamable}`",
            f"- Bibek HF numeric speech candidate audit: `{args.hf_bibek_number_speech}`",
            f"- Shunyalabs HF Nepali speech candidate audit: `{args.hf_shunyalabs_nepali_speech}`",
            f"- k2 legacy remote inventory: `{args.k2_legacy}`",
            f"- YouTube/podcast opportunity rollup: `{args.youtube_podcast_opportunity}`",
            f"- Legacy podcast fresh ceiling audit: `{ROOT / 'catalog' / 'legacy_podcast_fresh_ceiling_audit_20260614.json'}`",
            f"- 1000h path summary: `{args.path_summary}`",
            f"- Clean audio gap closure queue: `{args.gap_closure_queue}`",
            f"- Clean audio current snapshot: `{args.current_snapshot}`",
            f"- Clean audio candidate gate matrix: `{args.candidate_gate_matrix}`",
            f"- Public source leads: `{args.public_leads}`",
            f"- Public candidate opportunity rollup: `{args.public_opportunity}`",
            f"- Public HF OpenSLR mirror audit: `{args.public_hf_mirrors}`",
            f"- Public HF OpenSLR metadata samples: `{args.public_hf_metadata}`",
            f"- Public HF OpenSLR duration audit: `{args.public_hf_metadata_durations}`",
            f"- OpenSLR 54 HF proxy alignment: `{args.openslr54_proxy_alignment}`",
            f"- OpenSLR 54 ASR audit: `{args.openslr54}`",
            f"- OpenSLR 43 TTS audit: `{args.openslr43}`",
            f"- OpenSLR 43 k2 overlap audit: `{args.openslr43_overlap}`",
            f"- OpenSLR 43 listening review pack: `{args.openslr43_listening_pack}`",
            f"- Common Voice Nepali audit: `{args.common_voice}`",
            f"- Common Voice Nepali download access probe: `{args.common_voice_access}`",
            f"- GitHub audio index audit: `{args.github_audio_index}`",
            f"- GitHub audio opportunity rollup: `{args.github_audio_opportunity}`",
            f"- GitHub/local tooling scorecard: `{args.github_local_tooling_scorecard}`",
            f"- AI4Bharat speech leads audit: `{args.ai4bharat}`",
            f"- AI4Bharat IndicVoices-R Nepali duration audit: `{args.ai4bharat_indicvoices_duration}`",
            f"- AI4Bharat IndicVoices-R audio access probe: `{args.ai4bharat_indicvoices_audio_probe}`",
            f"- k2 AI4Bharat IndicVoices-R preflight: `{args.k2_ai4bharat_indicvoices_preflight}`",
            f"- k2 AI4Bharat IndicVoices-R test materialization: `{args.k2_ai4bharat_indicvoices_test_materialization}`",
            f"- k2 AI4Bharat IndicVoices-R train shard0 materialization: `{args.k2_ai4bharat_indicvoices_train_shard_materialization}`",
            f"- k2 AI4Bharat IndicVoices-R materialization progress: `{args.k2_ai4bharat_indicvoices_materialization_progress}`",
            f"- k2 AI4Bharat IndicVoices-R full materialization reconciliation: `{args.k2_ai4bharat_indicvoices_full_materialization}`",
            f"- k2 AI4Bharat IndicVoices-R exact PCM dedupe: `{args.k2_ai4bharat_indicvoices_exact_pcm_dedupe}`",
            f"- k2 AI4Bharat IndicVoices-R exact text overlap: `{args.k2_ai4bharat_indicvoices_text_overlap}`",
            f"- k2 AI4Bharat IndicVoices-R exact text-overlap drop plan: `{args.k2_ai4bharat_indicvoices_text_overlap_drop_plan}`",
            f"- k2 AI4Bharat IndicVoices-R filtered manifest build: `{args.k2_ai4bharat_indicvoices_filtered_manifest_build}`",
            f"- k2 AI4Bharat IndicVoices-R filtered manifest audit: `{args.k2_ai4bharat_indicvoices_filtered_manifest_audit}`",
            f"- k2 AI4Bharat IndicVoices-R internal text unique manifest: `{args.k2_ai4bharat_indicvoices_internal_text_unique}`",
            f"- k2 AI4Bharat IndicVoices-R strict prefinal package: `{args.k2_ai4bharat_indicvoices_prefinal_package}`",
            f"- k2 AI4Bharat IndicVoices-R strict prefinal package audit: `{args.k2_ai4bharat_indicvoices_prefinal_package_audit}`",
            f"- k2 AI4Bharat IndicVoices-R strict prefinal audio quality audit: `{args.k2_ai4bharat_indicvoices_prefinal_audio_quality}`",
            f"- k2 AI4Bharat IndicVoices-R QC-risk review pack: `{args.k2_ai4bharat_indicvoices_qc_risk_pack}`",
            f"- k2 AI4Bharat IndicVoices-R QC-risk label summary: `{args.k2_ai4bharat_indicvoices_qc_risk_labels}`",
            f"- AI4Bharat IndicVoices-R license attribution audit: `{args.ai4bharat_indicvoices_license_attribution}`",
            f"- k2 AI4Bharat IndicVoices-R listening review pack: `{args.k2_ai4bharat_indicvoices_listening_pack}`",
            f"- k2 AI4Bharat IndicVoices-R listening label summary: `{args.k2_ai4bharat_indicvoices_listening_labels}`",
            f"- k2 AI4Bharat IndicVoices-R local review audio mirror: `{args.k2_ai4bharat_indicvoices_local_review_audio}`",
            f"- k2 AI4Bharat IndicVoices-R local review UI: `{args.k2_ai4bharat_indicvoices_local_review_ui}`",
            f"- k2 AI4Bharat IndicVoices-R strict listening alignment: `{args.k2_ai4bharat_indicvoices_strict_listening_alignment}`",
            f"- AI4Bharat IndicVoices-R gap closure runbook: `{args.ai4bharat_indicvoices_runbook}`",
            f"- AI4Bharat IndicVoices-R acceptance readiness: `{args.ai4bharat_indicvoices_acceptance_readiness}`",
            f"- AI4Bharat IndicVoices-R policy decision packet: `{args.ai4bharat_indicvoices_policy_decision_packet}`",
            f"- AI4Bharat IndicVoices-R policy decision record template: `{args.ai4bharat_indicvoices_policy_decision_record_template}`",
            f"- AI4Bharat Rasa Nepali duration audit: `{args.ai4bharat_rasa_duration}`",
            "- Candidate-deep remote verifier runbook: `audio_cleaning/catalog/k2_candidate_deep_20260612/verification_runbook_20260613.md`",
            "- Batch2 listening/handoff runbook: `audio_cleaning/catalog/k2_broader_review_batch2_after_active90_20260612/listening_handoff_runbook_20260613.md`",
            "",
        ]
    )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text("\n".join(lines), encoding="utf-8")
    print(args.out)


if __name__ == "__main__":
    main()
