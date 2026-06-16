#!/usr/bin/env python3
"""Refresh local clean-audio generated reports in dependency order."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable
LABEL_RUNS = [
    (
        "broader_review_v1",
        ROOT / "catalog" / "k2_broader_review_audio_v1_20260612" / "listening_review_pack_20260613_seed20260613",
        "55.878006",
    ),
    (
        "broader_batch2_after_active90",
        ROOT / "catalog" / "k2_broader_review_batch2_after_active90_20260612" / "listening_review_pack_20260613_seed20260613",
        "3.339366",
    ),
    (
        "candidate_deep",
        ROOT / "catalog" / "k2_candidate_deep_20260612" / "listening_review_pack_20260613_seed20260613",
        "41.489409",
    ),
    (
        "podcast_extra_20260613",
        ROOT / "catalog" / "k2_podcast_extra_gate_20260613" / "listening_review_pack_20260613_seed20260613",
        "26.634385",
    ),
    (
        "podcast_extra_incremental_dabali_20260613",
        ROOT
        / "catalog"
        / "k2_podcast_extra_incremental_dabali_20260613"
        / "listening_review_pack_20260613_seed20260613",
        "4.379471",
    ),
    (
        "broader_remaining_after_batch2_20260613",
        ROOT
        / "catalog"
        / "k2_broader_remaining_after_batch2_20260613"
        / "listening_review_pack_20260613_seed20260613",
        "58.669591",
    ),
]


def run(cmd: list[str]) -> None:
    print("+ " + " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-listening-labels", action="store_true", help="Skip regenerating listening-label summaries.")
    args = parser.parse_args()

    if not args.skip_listening_labels:
        for _lane, pack_dir, total_hours in LABEL_RUNS:
            review_sheet = pack_dir / "review_sheet.tsv"
            if not review_sheet.exists():
                continue
            run(
                [
                    PY,
                    str(ROOT / "scripts" / "summarize_tts_listening_labels.py"),
                    "--review-sheet",
                    str(review_sheet),
                    "--total-hours",
                    total_hours,
                    "--out-json",
                    str(pack_dir / "listening_label_summary.json"),
                ]
            )

    run([PY, str(ROOT / "scripts" / "audit_hf_accepted_asr_release.py")])
    run([PY, str(ROOT / "scripts" / "audit_sushant_accounting.py")])
    run([PY, str(ROOT / "scripts" / "mirror_private_hf_clean_manifest_metadata.py")])
    run([PY, str(ROOT / "scripts" / "audit_private_hf_clean_manifest_accounting.py")])
    run([PY, str(ROOT / "scripts" / "summarize_tts_silver_pairs.py")])
    run([PY, str(ROOT / "scripts" / "summarize_tts_final_acceptance_queue.py")])
    run([PY, str(ROOT / "scripts" / "build_tts_listening_master_queue.py")])
    run([PY, str(ROOT / "scripts" / "summarize_tts_listening_review_risk.py")])
    run([PY, str(ROOT / "scripts" / "verify_tts_listening_audio_bundle.py")])
    run([PY, str(ROOT / "scripts" / "audit_tts_listening_audio_fingerprints.py")])
    run([PY, str(ROOT / "scripts" / "audit_tts_silver_handoff_packaging.py")])
    run([PY, str(ROOT / "scripts" / "audit_k2_tts_handoff_audio_references.py")])
    run([PY, str(ROOT / "scripts" / "audit_k2_tts_handoff_audio_fingerprints.py")])
    run([PY, str(ROOT / "scripts" / "build_k2_tts_exact_duplicate_drop_plan.py")])
    run([PY, str(ROOT / "scripts" / "build_k2_tts_audio_unique_manifests.py")])
    run([PY, str(ROOT / "scripts" / "audit_k2_tts_audio_unique_manifests.py")])
    run([PY, str(ROOT / "scripts" / "build_k2_tts_audio_unique_prefinal_package.py")])
    run([PY, str(ROOT / "scripts" / "audit_k2_tts_audio_unique_prefinal_package.py")])
    run([PY, str(ROOT / "scripts" / "audit_k2_tts_audio_unique_prefinal_audio_quality.py")])
    run([PY, str(ROOT / "scripts" / "build_tts_qc_risk_listening_pack.py")])
    run(
        [
            PY,
            str(ROOT / "scripts" / "build_tts_listening_review_ui.py"),
            "--master",
            str(ROOT / "catalog" / "tts_qc_risk_listening_pack_20260614" / "review_sheet.tsv"),
            "--out-html",
            str(ROOT / "catalog" / "tts_qc_risk_listening_pack_20260614" / "review.html"),
            "--out-json",
            str(ROOT / "catalog" / "tts_qc_risk_listening_pack_20260614" / "review_ui_summary.json"),
            "--title",
            "TTS QC-Risk Listening Review",
            "--export-filename",
            "tts_qc_risk_listening_pack_20260614.labeled.tsv",
        ]
    )
    run(
        [
            PY,
            str(ROOT / "scripts" / "summarize_tts_listening_labels.py"),
            "--review-sheet",
            str(ROOT / "catalog" / "tts_qc_risk_listening_pack_20260614" / "review_sheet.tsv"),
            "--total-hours",
            "20.771058",
            "--out-json",
            str(ROOT / "catalog" / "tts_qc_risk_listening_pack_20260614" / "listening_label_summary.json"),
        ]
    )
    run([PY, str(ROOT / "scripts" / "audit_tts_final_acceptance_gate.py")])
    run([PY, str(ROOT / "scripts" / "audit_tts_listening_sampling_coverage.py")])
    run([PY, str(ROOT / "scripts" / "audit_tts_listening_master_audio_unique_alignment.py")])
    run([PY, str(ROOT / "scripts" / "build_tts_listening_review_ui.py")])
    run([PY, str(ROOT / "scripts" / "inventory_hf_visible_audio_datasets.py"), "--deep-tree"])
    run([PY, str(ROOT / "scripts" / "write_private_hf_visibility_audit.py")])
    run([PY, str(ROOT / "scripts" / "write_private_hf_clean_source_readiness.py")])
    run([PY, str(ROOT / "scripts" / "discover_hf_nepali_audio_leads.py")])
    run([PY, str(ROOT / "scripts" / "audit_hf_podcast_code_switch_candidate.py")])
    run([PY, str(ROOT / "scripts" / "audit_hf_small_parquet_audio_candidates.py")])
    run([PY, str(ROOT / "scripts" / "audit_hf_large_parquet_audio_sample.py")])
    run(
        [
            PY,
            str(ROOT / "scripts" / "audit_hf_large_parquet_audio_sample.py"),
            "--max-row-groups",
            "8",
            "--max-rows-per-repo",
            "1000",
            "--seed",
            "20260614",
            "--out-json",
            str(ROOT / "catalog" / "hf_large_parquet_audio_sample_audit_20260614_deep.json"),
            "--out-tsv",
            str(ROOT / "catalog" / "hf_large_parquet_audio_sample_rows_20260614_deep.tsv"),
        ]
    )
    run(
        [
            PY,
            str(ROOT / "scripts" / "audit_hf_large_parquet_audio_sample.py"),
            "--repo",
            "lilgoose777/nepali_speech_english_translation_shuffle_dataset",
            "--max-row-groups",
            "100",
            "--max-rows-per-repo",
            "2000",
            "--seed",
            "20260614",
            "--out-json",
            str(ROOT / "catalog" / "hf_lilgoose777_full_audio_audit_20260614.json"),
            "--out-tsv",
            str(ROOT / "catalog" / "hf_lilgoose777_full_audio_rows_20260614.tsv"),
        ]
    )
    run([PY, str(ROOT / "scripts" / "audit_hf_lilgoose777_full_audio_quality.py")])
    run([PY, str(ROOT / "scripts" / "audit_hf_lilgoose777_cross_corpus_pcm_dedupe.py")])
    lilgoose_pack = ROOT / "catalog" / "hf_lilgoose777_listening_pack_20260614"
    run([PY, str(ROOT / "scripts" / "build_hf_lilgoose777_listening_pack.py")])
    run(
        [
            PY,
            str(ROOT / "scripts" / "build_tts_listening_review_ui.py"),
            "--master",
            str(lilgoose_pack / "review_sheet.tsv"),
            "--out-html",
            str(lilgoose_pack / "review.html"),
            "--out-json",
            str(lilgoose_pack / "review_ui_summary.json"),
            "--title",
            "HF Lilgoose777 Listening Review",
            "--export-filename",
            "hf_lilgoose777_listening_pack_20260614.labeled.tsv",
        ]
    )
    run(
        [
            PY,
            str(ROOT / "scripts" / "summarize_tts_listening_labels.py"),
            "--review-sheet",
            str(lilgoose_pack / "review_sheet.tsv"),
            "--total-hours",
            "2.354778",
            "--out-json",
            str(lilgoose_pack / "listening_label_summary.json"),
        ]
    )
    run([PY, str(ROOT / "scripts" / "audit_hf_lilgoose777_source_provenance.py")])
    run(
        [
            PY,
            str(ROOT / "scripts" / "audit_hf_large_parquet_audio_sample.py"),
            "--repo",
            "biplov-thapa/nepali-tts-streamable",
            "--max-row-groups",
            "12",
            "--max-rows-per-repo",
            "1200",
            "--seed",
            "20260614",
            "--out-json",
            str(ROOT / "catalog" / "hf_biplov_nepali_tts_streamable_sample_audit_20260614.json"),
            "--out-tsv",
            str(ROOT / "catalog" / "hf_biplov_nepali_tts_streamable_sample_rows_20260614.tsv"),
        ]
    )
    run(
        [
            PY,
            str(ROOT / "scripts" / "materialize_k2_hf_parquet_audio_repo.py"),
            "--repo",
            "biplov-thapa/nepali-tts-streamable",
            "--out-json",
            str(ROOT / "catalog" / "k2_hf_biplov_nepali_tts_streamable_materialization_20260614.json"),
        ]
    )
    run(
        [
            PY,
            "-c",
            (
                "import json, subprocess, sys; "
                "code = r'''import json\\nfrom pathlib import Path\\nroot=Path('/Volumes/T9/asr_work/hf_parquet_audio_materialized_20260614/biplov-thapa__nepali-tts-streamable')\\nmanifest=root/'manifest.jsonl'\\nsummary_path=root/'full_internal_dedupe_summary.json'\\nby_audio={}\\nby_text={}\\nrows=0\\ntotal_sec=0.0\\nfor line in manifest.open(encoding='utf-8'):\\n    if not line.strip():\\n        continue\\n    row=json.loads(line)\\n    rows+=1\\n    dur=float(row.get('duration_sec') or 0.0)\\n    total_sec+=dur\\n    a=row.get('audio_sha256') or ''\\n    if a and a not in by_audio:\\n        by_audio[a]={'id':row.get('id'),'audio_path':row.get('audio_path'),'duration_sec':dur,'text':row.get('text','')}\\n    t=row.get('text_norm_sha1') or ''\\n    if t and t not in by_text:\\n        by_text[t]={'id':row.get('id'),'duration_sec':dur,'text':row.get('text','')}\\nunique_audio_sec=sum(v['duration_sec'] for v in by_audio.values())\\nunique_text_sec=sum(v['duration_sec'] for v in by_text.values())\\nout={'status':'ok_full_internal_dedupe_measured','repo_id':'biplov-thapa/nepali-tts-streamable','manifest_path':str(manifest),'rows':rows,'duration_sec':round(total_sec,6),'duration_hours':round(total_sec/3600,6),'unique_audio_sha256':len(by_audio),'unique_audio_duration_sec':round(unique_audio_sec,6),'unique_audio_duration_hours':round(unique_audio_sec/3600,6),'exact_audio_duplicate_surplus_rows':rows-len(by_audio),'unique_text_sha1':len(by_text),'unique_text_duration_sec':round(unique_text_sec,6),'unique_text_duration_hours':round(unique_text_sec/3600,6),'exact_text_duplicate_surplus_rows':rows-len(by_text),'counted_clean_hours':0.0,'counting_rule':'Full internal dedupe measurement only; no clean hours counted without license/source policy, cross-corpus dedupe, listening, and packaging.'}\\nsummary_path.write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\\\\n',encoding='utf-8')\\nprint(json.dumps(out,ensure_ascii=False,indent=2))\\n''' ; "
                "proc=subprocess.run(['sshpass','-p','codingjokers','ssh','-o','PubkeyAuthentication=no','-o','PreferredAuthentications=password','-o','StrictHostKeyChecking=no','-o','UserKnownHostsFile=/dev/null','k2@100.97.238.103','/Volumes/T9/asr_work/conda/youtube_ingest/bin/python','-'],input=code,text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE); "
                "sys.stderr.write(proc.stderr); "
                "sys.exit(proc.returncode) if proc.returncode else open('"
                + str(ROOT / "catalog" / "k2_hf_biplov_nepali_tts_streamable_full_internal_dedupe_20260614.json")
                + "','w',encoding='utf-8').write(proc.stdout)"
            ),
        ]
    )
    run(
        [
            PY,
            str(ROOT / "scripts" / "audit_k2_hf_manifest_cross_corpus_pcm_dedupe.py"),
            "--source-label",
            "biplov-thapa/nepali-tts-streamable",
            "--source-manifest",
            "/Volumes/T9/asr_work/hf_parquet_audio_materialized_20260614/biplov-thapa__nepali-tts-streamable/manifest.jsonl",
            "--out-json",
            str(ROOT / "catalog" / "k2_hf_biplov_nepali_tts_streamable_cross_corpus_pcm_dedupe_20260614.json"),
            "--out-tsv",
            str(ROOT / "catalog" / "k2_hf_biplov_nepali_tts_streamable_cross_corpus_pcm_dedupe_20260614.tsv"),
        ]
    )
    run(
        [
            PY,
            str(ROOT / "scripts" / "audit_k2_hf_manifest_audio_quality.py"),
            "--source-label",
            "biplov-thapa/nepali-tts-streamable",
            "--source-manifest",
            "/Volumes/T9/asr_work/hf_parquet_audio_materialized_20260614/biplov-thapa__nepali-tts-streamable/manifest.jsonl",
            "--expected-sample-rate",
            "24000",
            "--expected-channels",
            "1",
            "--expected-sample-width",
            "2",
            "--out-json",
            str(ROOT / "catalog" / "k2_hf_biplov_nepali_tts_streamable_audio_quality_20260614.json"),
            "--out-tsv",
            str(ROOT / "catalog" / "k2_hf_biplov_nepali_tts_streamable_audio_quality_20260614.tsv"),
            "--out-risk-tsv",
            str(ROOT / "catalog" / "k2_hf_biplov_nepali_tts_streamable_audio_quality_risk_rows_20260614.tsv"),
        ]
    )
    biplov_pack = ROOT / "catalog" / "k2_hf_biplov_nepali_tts_streamable_listening_pack_20260614"
    run([PY, str(ROOT / "scripts" / "build_k2_hf_biplov_listening_pack.py")])
    run(
        [
            PY,
            str(ROOT / "scripts" / "build_tts_listening_review_ui.py"),
            "--master",
            str(biplov_pack / "review_sheet.tsv"),
            "--out-html",
            str(biplov_pack / "review.html"),
            "--out-json",
            str(biplov_pack / "review_ui_summary.json"),
            "--title",
            "Biplov HF TTS Listening Review",
            "--export-filename",
            "k2_hf_biplov_nepali_tts_streamable_listening_pack_20260614.labeled.tsv",
        ]
    )
    run(
        [
            PY,
            str(ROOT / "scripts" / "summarize_tts_listening_labels.py"),
            "--review-sheet",
            str(biplov_pack / "review_sheet.tsv"),
            "--total-hours",
            "6.292685",
            "--out-json",
            str(biplov_pack / "listening_label_summary.json"),
        ]
    )
    run([PY, str(ROOT / "scripts" / "audit_hf_biplov_tts_streamable_candidate.py")])
    run(
        [
            PY,
            str(ROOT / "scripts" / "audit_hf_large_parquet_audio_sample.py"),
            "--repo",
            "shunyalabs/nepali-speech-dataset",
            "--max-row-groups",
            "12",
            "--max-rows-per-repo",
            "1200",
            "--seed",
            "20260614",
            "--out-json",
            str(ROOT / "catalog" / "hf_shunyalabs_nepali_speech_dataset_sample_audit_20260614.json"),
            "--out-tsv",
            str(ROOT / "catalog" / "hf_shunyalabs_nepali_speech_dataset_sample_rows_20260614.tsv"),
        ]
    )
    run([PY, str(ROOT / "scripts" / "audit_hf_shunyalabs_nepali_speech_candidate.py")])
    run(
        [
            PY,
            str(ROOT / "scripts" / "audit_hf_large_parquet_audio_sample.py"),
            "--repo",
            "Bibek1129/nepali-number-speech-to-text",
            "--max-row-groups",
            "12",
            "--max-rows-per-repo",
            "1200",
            "--seed",
            "20260614",
            "--out-json",
            str(ROOT / "catalog" / "hf_bibek_nepali_number_speech_sample_audit_20260614.json"),
            "--out-tsv",
            str(ROOT / "catalog" / "hf_bibek_nepali_number_speech_sample_rows_20260614.tsv"),
        ]
    )
    run([PY, str(ROOT / "scripts" / "audit_hf_bibek_number_speech_candidate.py")])
    run([PY, str(ROOT / "scripts" / "audit_hf_public_fallback_additivity.py")])
    run([PY, str(ROOT / "scripts" / "audit_hf_public_fallback_license_provenance.py")])
    run([PY, str(ROOT / "scripts" / "summarize_podcast_extra_candidates.py")])
    run([PY, str(ROOT / "scripts" / "summarize_legacy_podcast_native_caption_inventory.py")])
    run([PY, str(ROOT / "scripts" / "audit_legacy_podcast_fresh_ceiling.py")])
    run([PY, str(ROOT / "scripts" / "audit_public_hf_openslr_mirrors.py")])
    run([PY, str(ROOT / "scripts" / "sample_public_hf_openslr_metadata.py")])
    run([PY, str(ROOT / "scripts" / "summarize_public_hf_openslr_metadata_durations.py")])
    run([PY, str(ROOT / "scripts" / "audit_openslr54_hf_proxy_alignment.py")])
    run([PY, str(ROOT / "scripts" / "audit_openslr54_asr.py")])
    run([PY, str(ROOT / "scripts" / "audit_openslr43_tts.py")])
    run([PY, str(ROOT / "scripts" / "audit_common_voice_nepali.py")])
    run([PY, str(ROOT / "scripts" / "audit_github_audio_index_sources.py")])
    run([PY, str(ROOT / "scripts" / "summarize_github_audio_opportunity.py")])
    run([PY, str(ROOT / "scripts" / "extract_ai4bharat_indicvoices_r_nepali_duration.py")])
    run(
        [
            PY,
            str(ROOT / "scripts" / "extract_ai4bharat_indicvoices_r_nepali_duration.py"),
            "--dataset",
            "ai4bharat/Rasa",
            "--config",
            "Nepali",
            "--out-json",
            str(ROOT / "catalog" / "ai4bharat_rasa_nepali_duration_20260613.json"),
            "--out-tsv",
            str(ROOT / "catalog" / "ai4bharat_rasa_nepali_duration_20260613.tsv"),
        ]
    )
    run([PY, str(ROOT / "scripts" / "audit_ai4bharat_speech_leads.py")])
    run([PY, str(ROOT / "scripts" / "summarize_public_audio_source_leads.py")])
    run([PY, str(ROOT / "scripts" / "summarize_public_candidate_opportunity.py")])
    run([PY, str(ROOT / "scripts" / "summarize_k2_legacy_remote_inventory.py")])
    run([PY, str(ROOT / "scripts" / "summarize_tts_residual_source_pools.py")])
    run([PY, str(ROOT / "scripts" / "summarize_youtube_podcast_opportunity.py")])
    run([PY, str(ROOT / "scripts" / "summarize_tts_candidate_pool.py")])
    run([PY, str(ROOT / "scripts" / "summarize_clean_audio_1000h_path.py")])
    run([PY, str(ROOT / "scripts" / "summarize_clean_audio_gap_closure_queue.py")])
    run([PY, str(ROOT / "scripts" / "probe_ai4bharat_indicvoices_r_audio_access.py")])
    run([PY, str(ROOT / "scripts" / "probe_k2_ai4bharat_indicvoices_r_preflight.py")])
    run([PY, str(ROOT / "scripts" / "materialize_k2_ai4bharat_indicvoices_r_split.py"), "--split", "test", "--limit", "300"])
    run([PY, str(ROOT / "scripts" / "materialize_k2_ai4bharat_indicvoices_r_parquet_shards.py"), "--split", "train", "--shard-offset", "0", "--shard-limit", "1"])
    run([PY, str(ROOT / "scripts" / "summarize_k2_ai4bharat_indicvoices_r_materialization_progress.py")])
    run([PY, str(ROOT / "scripts" / "summarize_k2_ai4bharat_indicvoices_r_full_materialization.py")])
    run([PY, str(ROOT / "scripts" / "audit_k2_ai4bharat_indicvoices_r_exact_pcm_dedupe.py")])
    run([PY, str(ROOT / "scripts" / "audit_k2_ai4bharat_indicvoices_r_text_overlap.py")])
    run([PY, str(ROOT / "scripts" / "build_k2_ai4bharat_indicvoices_r_text_overlap_drop_plan.py")])
    run([PY, str(ROOT / "scripts" / "build_k2_ai4bharat_indicvoices_r_filtered_manifests.py")])
    run([PY, str(ROOT / "scripts" / "audit_k2_ai4bharat_indicvoices_r_filtered_manifest.py")])
    run([PY, str(ROOT / "scripts" / "build_k2_ai4bharat_indicvoices_r_internal_text_unique_manifest.py")])
    run([PY, str(ROOT / "scripts" / "summarize_clean_audio_gap_closure_queue.py")])
    strict_pack = ROOT / "catalog" / "k2_ai4bharat_indicvoices_r_strict_listening_review_pack_20260614"
    run(
        [
            PY,
            str(ROOT / "scripts" / "build_k2_ai4bharat_indicvoices_r_listening_pack.py"),
            "--source-manifest",
            "/Volumes/T9/asr_work/ai4bharat_indicvoices_r_nepali_20260613/final_candidate_internal_text_unique_20260614/manifest_internal_text_unique.jsonl",
            "--remote-pack-dir",
            "/Volumes/T9/asr_work/ai4bharat_indicvoices_r_nepali_20260613/strict_listening_review_pack_20260614_seed20260614",
            "--out-dir",
            str(strict_pack),
        ]
    )
    run(
        [
            PY,
            str(ROOT / "scripts" / "mirror_k2_ai4bharat_indicvoices_r_review_audio.py"),
            "--review-sheet",
            str(strict_pack / "review_sheet.tsv"),
            "--out-dir",
            str(strict_pack / "audio"),
            "--out-json",
            str(strict_pack / "local_audio_mirror_summary.json"),
        ]
    )
    run(
        [
            PY,
            str(ROOT / "scripts" / "build_ai4bharat_indicvoices_r_local_review_ui.py"),
            "--review-sheet",
            str(strict_pack / "review_sheet.local_audio.tsv"),
            "--out-html",
            str(strict_pack / "review.html"),
            "--out-json",
            str(strict_pack / "review_ui_summary.json"),
        ]
    )
    run(
        [
            PY,
            str(ROOT / "scripts" / "summarize_tts_listening_labels.py"),
            "--review-sheet",
            str(strict_pack / "review_sheet.tsv"),
            "--total-hours",
            "103.999369",
            "--out-json",
            str(strict_pack / "listening_label_summary.json"),
        ]
    )
    run(
        [
            PY,
            str(ROOT / "scripts" / "audit_k2_ai4bharat_indicvoices_r_strict_listening_alignment.py"),
            "--review-sheet",
            str(strict_pack / "review_sheet.local_audio.tsv"),
        ]
    )
    run([PY, str(ROOT / "scripts" / "build_k2_ai4bharat_indicvoices_r_prefinal_package.py")])
    run(
        [
            PY,
            str(ROOT / "scripts" / "audit_k2_tts_audio_unique_prefinal_package.py"),
            "--package",
            str(ROOT / "catalog" / "k2_ai4bharat_indicvoices_r_prefinal_package_20260614.json"),
            "--out-json",
            str(ROOT / "catalog" / "k2_ai4bharat_indicvoices_r_prefinal_package_audit_20260614.json"),
            "--out-tsv",
            str(ROOT / "catalog" / "k2_ai4bharat_indicvoices_r_prefinal_package_audit_20260614.tsv"),
        ]
    )
    run(
        [
            PY,
            str(ROOT / "scripts" / "audit_k2_tts_audio_unique_prefinal_audio_quality.py"),
            "--package",
            str(ROOT / "catalog" / "k2_ai4bharat_indicvoices_r_prefinal_package_20260614.json"),
            "--expected-sample-rate",
            "48000",
            "--expected-channels",
            "2",
            "--expected-sample-width",
            "2",
            "--out-json",
            str(ROOT / "catalog" / "k2_ai4bharat_indicvoices_r_prefinal_audio_quality_20260614.json"),
            "--out-tsv",
            str(ROOT / "catalog" / "k2_ai4bharat_indicvoices_r_prefinal_audio_quality_20260614.tsv"),
            "--out-risk-tsv",
            str(ROOT / "catalog" / "k2_ai4bharat_indicvoices_r_prefinal_audio_quality_risk_rows_20260614.tsv"),
        ]
    )
    indic_qc_risk_pack = ROOT / "catalog" / "k2_ai4bharat_indicvoices_r_qc_risk_listening_pack_20260614"
    run(
        [
            PY,
            str(ROOT / "scripts" / "build_tts_qc_risk_listening_pack.py"),
            "--risk-tsv",
            str(ROOT / "catalog" / "k2_ai4bharat_indicvoices_r_prefinal_audio_quality_risk_rows_20260614.tsv"),
            "--master-tsv",
            str(ROOT / "catalog" / "tts_listening_master_queue_20260613.tsv"),
            "--out-dir",
            str(indic_qc_risk_pack),
            "--target-rows",
            "160",
        ]
    )
    run(
        [
            PY,
            str(ROOT / "scripts" / "build_tts_listening_review_ui.py"),
            "--master",
            str(indic_qc_risk_pack / "review_sheet.tsv"),
            "--out-html",
            str(indic_qc_risk_pack / "review.html"),
            "--out-json",
            str(indic_qc_risk_pack / "review_ui_summary.json"),
            "--title",
            "IndicVoices-R QC-Risk Listening Review",
            "--export-filename",
            "k2_ai4bharat_indicvoices_r_qc_risk_listening_pack_20260614.labeled.tsv",
        ]
    )
    run(
        [
            PY,
            str(ROOT / "scripts" / "summarize_tts_listening_labels.py"),
            "--review-sheet",
            str(indic_qc_risk_pack / "review_sheet.tsv"),
            "--total-hours",
            "25.15145",
            "--out-json",
            str(indic_qc_risk_pack / "listening_label_summary.json"),
        ]
    )
    run([PY, str(ROOT / "scripts" / "write_ai4bharat_indicvoices_r_gap_closure_runbook.py")])
    run([PY, str(ROOT / "scripts" / "audit_ai4bharat_indicvoices_r_license_attribution.py")])
    run([PY, str(ROOT / "scripts" / "audit_ai4bharat_indicvoices_r_acceptance_readiness.py")])
    run([PY, str(ROOT / "scripts" / "write_indicvoices_policy_decision_packet.py")])
    run([PY, str(ROOT / "scripts" / "write_indicvoices_policy_decision_record_template.py")])
    run([PY, str(ROOT / "scripts" / "write_tts_listening_review_runbook.py")])
    run([PY, str(ROOT / "scripts" / "inventory_k2_cleaner_deployment.py")])
    run([PY, str(ROOT / "scripts" / "audit_k2_utilization.py")])
    run([PY, str(ROOT / "scripts" / "write_clean_audio_pipeline_map.py")])
    run([PY, str(ROOT / "scripts" / "write_clean_audio_current_snapshot.py")])
    run([PY, str(ROOT / "scripts" / "write_clean_audio_candidate_gate_matrix.py")])
    run([PY, str(ROOT / "scripts" / "audit_hf_machine_clean_unique_audio.py")])
    run([PY, str(ROOT / "scripts" / "build_hf_machine_clean_unique_audio_manifest.py")])
    run([PY, str(ROOT / "scripts" / "dedupe_hf_machine_clean_unique_audio_manifest.py")])
    run([PY, str(ROOT / "scripts" / "build_hf_machine_clean_unique_audio_review_pack.py")])
    hf_machine_clean_pack = ROOT / "catalog" / "hf_machine_clean_unique_audio_review_pack_20260614"
    run(
        [
            PY,
            str(ROOT / "scripts" / "build_tts_listening_review_ui.py"),
            "--master",
            str(hf_machine_clean_pack / "review_sheet.tsv"),
            "--out-html",
            str(hf_machine_clean_pack / "review.html"),
            "--out-json",
            str(hf_machine_clean_pack / "review_ui_summary.json"),
            "--title",
            "HF Machine-Clean Unique Audio Review",
            "--export-filename",
            "hf_machine_clean_unique_audio_review_pack_20260614.labeled.tsv",
        ]
    )
    run(
        [
            PY,
            str(ROOT / "scripts" / "summarize_tts_listening_labels.py"),
            "--review-sheet",
            str(hf_machine_clean_pack / "review_sheet.tsv"),
            "--total-hours",
            "75.627721",
            "--out-json",
            str(hf_machine_clean_pack / "listening_label_summary.json"),
        ]
    )
    run([PY, str(ROOT / "scripts" / "write_hf_machine_clean_candidate_summary.py")])
    run([PY, str(ROOT / "scripts" / "write_hf_machine_clean_provenance_matrix.py")])
    run([PY, str(ROOT / "scripts" / "write_listening_review_pack_index.py")])
    run([PY, str(ROOT / "scripts" / "write_acceptance_yield_thresholds.py")])
    run([PY, str(ROOT / "scripts" / "write_labeling_throughput_forecast.py")])
    run([PY, str(ROOT / "scripts" / "write_shortest_path_labeling_runbook.py")])
    run([PY, str(ROOT / "scripts" / "write_shortest_path_labeling_status.py")])
    run([PY, str(ROOT / "scripts" / "audit_shortest_path_review_ui_integrity.py")])
    run([PY, str(ROOT / "scripts" / "write_1000h_closure_blocker_board.py")])
    run([PY, str(ROOT / "scripts" / "write_shortest_path_labeling_dashboard.py")])
    run([PY, str(ROOT / "scripts" / "write_post_label_acceptance_checklist.py")])
    run([PY, str(ROOT / "scripts" / "write_machine_low_risk_1000h_triage.py")])
    run([PY, str(ROOT / "scripts" / "build_low_risk_backfill_review_packs.py")])
    low_risk_root = ROOT / "catalog" / "low_risk_backfill_review_packs_20260614"
    run(
        [
            PY,
            str(ROOT / "scripts" / "build_tts_listening_review_ui.py"),
            "--master",
            str(low_risk_root / "tts_low_risk_backfill" / "review_sheet.tsv"),
            "--out-html",
            str(low_risk_root / "tts_low_risk_backfill" / "review.html"),
            "--out-json",
            str(low_risk_root / "tts_low_risk_backfill" / "review_ui_summary.json"),
            "--title",
            "TTS Low-Risk Backfill Review",
            "--export-filename",
            "tts_low_risk_backfill_20260614.labeled.tsv",
        ]
    )
    run(
        [
            PY,
            str(ROOT / "scripts" / "summarize_tts_listening_labels.py"),
            "--review-sheet",
            str(low_risk_root / "tts_low_risk_backfill" / "review_sheet.tsv"),
            "--total-hours",
            "0.138378",
            "--out-json",
            str(low_risk_root / "tts_low_risk_backfill" / "listening_label_summary.json"),
        ]
    )
    run(
        [
            PY,
            str(ROOT / "scripts" / "build_tts_listening_review_ui.py"),
            "--master",
            str(low_risk_root / "indicvoices_low_risk_backfill" / "review_sheet.tsv"),
            "--out-html",
            str(low_risk_root / "indicvoices_low_risk_backfill" / "review.html"),
            "--out-json",
            str(low_risk_root / "indicvoices_low_risk_backfill" / "review_ui_summary.json"),
            "--title",
            "IndicVoices Low-Risk Backfill Review",
            "--export-filename",
            "indicvoices_low_risk_backfill_20260614.labeled.tsv",
        ]
    )
    run(
        [
            PY,
            str(ROOT / "scripts" / "summarize_tts_listening_labels.py"),
            "--review-sheet",
            str(low_risk_root / "indicvoices_low_risk_backfill" / "review_sheet.tsv"),
            "--total-hours",
            "0.085087",
            "--out-json",
            str(low_risk_root / "indicvoices_low_risk_backfill" / "listening_label_summary.json"),
        ]
    )
    run([PY, str(ROOT / "scripts" / "write_low_risk_backfill_labeling_status.py")])
    run([PY, str(ROOT / "scripts" / "apply_available_shortest_path_labels.py")])
    run([PY, str(ROOT / "scripts" / "build_risk_excluded_low_risk_package.py")])
    run(
        [
            PY,
            str(ROOT / "scripts" / "audit_k2_tts_audio_unique_prefinal_package.py"),
            "--package",
            str(ROOT / "catalog" / "risk_excluded_low_risk_package_20260614.json"),
            "--out-json",
            str(ROOT / "catalog" / "risk_excluded_low_risk_package_audit_20260614.json"),
            "--out-tsv",
            str(ROOT / "catalog" / "risk_excluded_low_risk_package_audit_20260614.tsv"),
        ]
    )
    run([PY, str(ROOT / "scripts" / "audit_risk_excluded_package_speaker_separation.py")])
    run([PY, str(ROOT / "scripts" / "write_risk_exclusion_acceptance_checklist.py")])
    run([PY, str(ROOT / "scripts" / "write_risk_exclusion_accounting_preview.py")])
    run([PY, str(ROOT / "scripts" / "write_risk_exclusion_label_yield_forecast.py")])
    run([PY, str(ROOT / "scripts" / "build_low_risk_focused_review_packs.py")])
    run([PY, str(ROOT / "scripts" / "write_low_risk_labeling_handoff.py")])
    run([PY, str(ROOT / "scripts" / "audit_low_risk_review_ui_integrity.py")])
    run([PY, str(ROOT / "scripts" / "audit_low_risk_label_apply_roundtrip.py")])
    run([PY, str(ROOT / "scripts" / "build_low_risk_review_shards.py")])
    run([PY, str(ROOT / "scripts" / "merge_low_risk_review_shard_exports.py")])
    run([PY, str(ROOT / "scripts" / "audit_low_risk_shard_merge_roundtrip.py")])
    run([PY, str(ROOT / "scripts" / "write_low_risk_review_now_index.py")])
    run([PY, str(ROOT / "scripts" / "write_low_risk_yield_shortfall_fallback_plan.py")])
    run([PY, str(ROOT / "scripts" / "build_tts_existing_low_risk_snr_backfilled_sheet.py")])
    run(
        [
            PY,
            "/Users/cdjk/github/llm/nepal-asr/scripts/score_audio_basic.py",
            "--manifest",
            str(ROOT / "catalog" / "tts_existing_low_risk_missing_snr_manifest_20260614.jsonl"),
            "--out-jsonl",
            str(ROOT / "catalog" / "tts_existing_low_risk_missing_snr_basic_scores_20260614.jsonl"),
        ]
    )
    run([PY, str(ROOT / "scripts" / "build_tts_existing_low_risk_snr_backfilled_sheet.py")])
    run([PY, str(ROOT / "scripts" / "write_machine_label_prefill_plan.py")])
    run([PY, str(ROOT / "scripts" / "write_asr_assisted_machine_label_prefill.py")])
    run([PY, str(ROOT / "scripts" / "write_low_risk_machine_audio_evidence.py")])
    run([PY, str(ROOT / "scripts" / "write_asr_assisted_hour_accounting_preview.py")])
    run([PY, str(ROOT / "scripts" / "write_secondary_noise_proxy_audit.py")])
    run([PY, str(ROOT / "scripts" / "write_asr_fail_audit_decision_packet.py")])
    run([PY, str(ROOT / "scripts" / "build_asr_fail_priority_audit_review.py")])
    run([PY, str(ROOT / "scripts" / "write_background_noise_automation_coverage.py")])
    run([PY, str(ROOT / "scripts" / "write_single_human_review_sequence.py")])
    run(
        [
            PY,
            str(ROOT / "scripts" / "process_machine_prefill_exception_export.py"),
            "--prefill",
            str(ROOT / "catalog" / "asr_assisted_machine_label_prefill_20260614.tsv"),
            "--exception-export",
            str(ROOT / "catalog" / "single_human_review_sequence_20260614" / "single_human_staged_review.labeled.tsv"),
            "--out-dir",
            str(ROOT / "catalog" / "single_human_staged_review_export_preview_20260614"),
            "--out-json",
            str(ROOT / "catalog" / "single_human_staged_review_export_process_20260614.json"),
            "--out-md",
            str(ROOT / "catalog" / "single_human_staged_review_export_process_20260614.md"),
        ]
    )
    run(
        [
            PY,
            str(ROOT / "scripts" / "audit_machine_prefill_exception_roundtrip.py"),
            "--exception-sheet",
            str(ROOT / "catalog" / "single_human_review_sequence_20260614" / "single_human_staged_review_sheet.tsv"),
            "--prefill",
            str(ROOT / "catalog" / "asr_assisted_machine_label_prefill_20260614.tsv"),
            "--out-dir",
            str(ROOT / "catalog" / "single_human_staged_review_roundtrip_20260614"),
            "--out-json",
            str(ROOT / "catalog" / "single_human_staged_review_roundtrip_20260614.json"),
            "--out-md",
            str(ROOT / "catalog" / "single_human_staged_review_roundtrip_20260614.md"),
        ]
    )
    run([PY, str(ROOT / "scripts" / "write_single_human_residual_decision_packet.py")])
    run([PY, str(ROOT / "scripts" / "write_single_human_stop_go_queue.py")])
    run([PY, str(ROOT / "scripts" / "write_machine_acceptance_frontier.py")])
    run([PY, str(ROOT / "scripts" / "write_machine_acceptance_policy_packet.py")])
    run([PY, str(ROOT / "scripts" / "build_single_human_stop_go_review.py")])
    run([PY, str(ROOT / "scripts" / "write_single_human_stop_go_progress.py")])
    run(
        [
            PY,
            str(ROOT / "scripts" / "process_machine_prefill_exception_export.py"),
            "--prefill",
            str(ROOT / "catalog" / "asr_assisted_machine_label_prefill_20260614.tsv"),
            "--exception-export",
            str(ROOT / "catalog" / "single_human_stop_go_review_20260614" / "single_human_stop_go_review.labeled.tsv"),
            "--out-dir",
            str(ROOT / "catalog" / "single_human_stop_go_review_export_preview_20260614"),
            "--out-json",
            str(ROOT / "catalog" / "single_human_stop_go_review_export_process_20260614.json"),
            "--out-md",
            str(ROOT / "catalog" / "single_human_stop_go_review_export_process_20260614.md"),
        ]
    )
    run(
        [
            PY,
            str(ROOT / "scripts" / "audit_machine_prefill_exception_roundtrip.py"),
            "--exception-sheet",
            str(ROOT / "catalog" / "single_human_stop_go_review_20260614" / "single_human_stop_go_review_sheet.tsv"),
            "--prefill",
            str(ROOT / "catalog" / "asr_assisted_machine_label_prefill_20260614.tsv"),
            "--out-dir",
            str(ROOT / "catalog" / "single_human_stop_go_review_roundtrip_20260614"),
            "--out-json",
            str(ROOT / "catalog" / "single_human_stop_go_review_roundtrip_20260614.json"),
            "--out-md",
            str(ROOT / "catalog" / "single_human_stop_go_review_roundtrip_20260614.md"),
        ]
    )
    run([PY, str(ROOT / "scripts" / "write_single_human_post_export_accounting_preview.py")])
    run([PY, str(ROOT / "scripts" / "write_caption_stability_policy_impact.py")])
    run([PY, str(ROOT / "scripts" / "build_caption_policy_reduced_stop_go_review.py")])
    run([PY, str(ROOT / "scripts" / "combine_caption_policy_reduced_export.py")])
    run([PY, str(ROOT / "scripts" / "audit_caption_policy_reduced_roundtrip.py")])
    run([PY, str(ROOT / "scripts" / "write_caption_stability_policy_decision_packet.py")])
    run([PY, str(ROOT / "scripts" / "write_caption_stability_policy_decision_record_template.py")])
    run([PY, str(ROOT / "scripts" / "write_stronger_noise_automation_decision.py")])
    run([PY, str(ROOT / "scripts" / "probe_stop_go_stronger_noise.py")])
    run([PY, str(ROOT / "scripts" / "build_stop_go_promising_enhancement_package.py")])
    run([PY, str(ROOT / "scripts" / "audit_stop_go_promising_enhancement_k2_deploy.py")])
    run([PY, str(ROOT / "scripts" / "summarize_stop_go_noisereduce_probe.py")])
    run([PY, str(ROOT / "scripts" / "build_stop_go_noisereduce_asr_comparison_sheet.py")])
    run([PY, str(ROOT / "scripts" / "summarize_stop_go_noisereduce_asr_comparison.py")])
    run([PY, str(ROOT / "scripts" / "build_stop_go_enhanced_candidate_review_packet.py")])
    run([PY, str(ROOT / "scripts" / "write_enhanced_audio_review_index.py")])
    run([PY, str(ROOT / "scripts" / "write_clean_audio_fallback_readiness_board.py")])
    run([PY, str(ROOT / "scripts" / "write_youtube_podcast_pipeline_readiness.py")])
    run([PY, str(ROOT / "scripts" / "write_youtube_podcast_source_ledger.py")])
    run([PY, str(ROOT / "scripts" / "write_github_local_tooling_scorecard.py")])
    run([PY, str(ROOT / "scripts" / "write_clean_audio_source_ledger.py")])
    run([PY, str(ROOT / "scripts" / "write_asr_assisted_single_human_dashboard.py")])
    run([PY, str(ROOT / "scripts" / "write_single_human_stop_go_operator_runbook.py")])
    run([PY, str(ROOT / "scripts" / "write_policy_export_gate_board.py")])
    run([PY, str(ROOT / "scripts" / "write_audio_clean_automation_scorecard.py")])
    run([PY, str(ROOT / "scripts" / "write_background_noise_holes_board.py")])
    run([PY, str(ROOT / "scripts" / "write_1000h_closure_action_board.py")])
    run([PY, str(ROOT / "scripts" / "write_clean_audio_status_report.py")])
    run([PY, str(ROOT / "scripts" / "validate_clean_audio_reports.py")])


if __name__ == "__main__":
    main()
