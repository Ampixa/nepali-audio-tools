#!/usr/bin/env python3
"""Build a ranked queue for closing the current 1000h clean-audio gap."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_PATH = CATALOG / "clean_audio_1000h_path_20260613.json"
DEFAULT_TTS_CANDIDATE_POOL = CATALOG / "tts_candidate_pool_rollup_20260613.json"
DEFAULT_PUBLIC_OPPORTUNITY = CATALOG / "public_candidate_opportunity_20260613.json"
DEFAULT_ACCEPTED_ASR = CATALOG / "hf_accepted_asr_release_audit_20260613.json"
DEFAULT_K2_INDICVOICES_FILTERED = CATALOG / "k2_ai4bharat_indicvoices_r_filtered_manifest_audit_20260614.json"
DEFAULT_K2_INDICVOICES_INTERNAL_TEXT_UNIQUE = CATALOG / "k2_ai4bharat_indicvoices_r_internal_text_unique_manifest_20260614.json"
DEFAULT_HF_PODCAST_CODE_SWITCH_AUDIT = CATALOG / "hf_bijay13_nepali_podcast_code_switch_audit_20260614.json"
DEFAULT_HF_LARGE_PARQUET_AUDIO_SAMPLE = CATALOG / "hf_large_parquet_audio_sample_audit_20260614.json"
DEFAULT_HF_SMALL_PARQUET_AUDIO_AUDIT = CATALOG / "hf_small_parquet_audio_candidates_audit_20260614.json"
DEFAULT_HF_FIROJ_DURATION_SAMPLE = CATALOG / "hf_firoj_nepali_asr_whisper_duration_sample_20260614.json"
DEFAULT_HF_FIROJ_SAMPLE_TEXT_OVERLAP = CATALOG / "hf_firoj_nepali_asr_whisper_sample_text_overlap_20260614.json"
DEFAULT_TTS_FINAL_ACCEPTANCE_GATE = CATALOG / "tts_final_acceptance_gate_audit_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "clean_audio_gap_closure_queue_20260613.json"
DEFAULT_OUT_TSV = CATALOG / "clean_audio_gap_closure_queue_20260613.tsv"
DEFAULT_OUT_MD = CATALOG / "clean_audio_gap_closure_queue_20260613.md"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def pct(value: float) -> float:
    return round(value * 100.0, 3)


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
    parser.add_argument("--path-summary", type=Path, default=DEFAULT_PATH)
    parser.add_argument("--tts-candidate-pool", type=Path, default=DEFAULT_TTS_CANDIDATE_POOL)
    parser.add_argument("--public-opportunity", type=Path, default=DEFAULT_PUBLIC_OPPORTUNITY)
    parser.add_argument("--accepted-asr", type=Path, default=DEFAULT_ACCEPTED_ASR)
    parser.add_argument("--k2-indicvoices-filtered", type=Path, default=DEFAULT_K2_INDICVOICES_FILTERED)
    parser.add_argument("--k2-indicvoices-internal-text-unique", type=Path, default=DEFAULT_K2_INDICVOICES_INTERNAL_TEXT_UNIQUE)
    parser.add_argument("--hf-podcast-code-switch-audit", type=Path, default=DEFAULT_HF_PODCAST_CODE_SWITCH_AUDIT)
    parser.add_argument("--hf-large-parquet-audio-sample", type=Path, default=DEFAULT_HF_LARGE_PARQUET_AUDIO_SAMPLE)
    parser.add_argument("--hf-small-parquet-audio-audit", type=Path, default=DEFAULT_HF_SMALL_PARQUET_AUDIO_AUDIT)
    parser.add_argument("--hf-firoj-duration-sample", type=Path, default=DEFAULT_HF_FIROJ_DURATION_SAMPLE)
    parser.add_argument("--hf-firoj-sample-text-overlap", type=Path, default=DEFAULT_HF_FIROJ_SAMPLE_TEXT_OVERLAP)
    parser.add_argument("--tts-final-acceptance-gate", type=Path, default=DEFAULT_TTS_FINAL_ACCEPTANCE_GATE)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    path_summary = read_json(args.path_summary)
    tts_candidate_pool = read_json(args.tts_candidate_pool)
    public_opportunity = read_json(args.public_opportunity)
    accepted_asr_audit = read_json(args.accepted_asr)
    k2_indicvoices_filtered = read_json(args.k2_indicvoices_filtered) if args.k2_indicvoices_filtered.exists() else {}
    k2_indicvoices_internal_text_unique = (
        read_json(args.k2_indicvoices_internal_text_unique)
        if args.k2_indicvoices_internal_text_unique.exists()
        else {}
    )
    hf_podcast_code_switch = read_json(args.hf_podcast_code_switch_audit) if args.hf_podcast_code_switch_audit.exists() else {}
    hf_large_parquet_sample = read_json(args.hf_large_parquet_audio_sample) if args.hf_large_parquet_audio_sample.exists() else {}
    hf_small_parquet_audit = read_json(args.hf_small_parquet_audio_audit) if args.hf_small_parquet_audio_audit.exists() else {}
    hf_firoj_duration_sample = read_json(args.hf_firoj_duration_sample) if args.hf_firoj_duration_sample.exists() else {}
    hf_firoj_sample_text_overlap = read_json(args.hf_firoj_sample_text_overlap) if args.hf_firoj_sample_text_overlap.exists() else {}
    final_acceptance_gate = read_json(args.tts_final_acceptance_gate) if args.tts_final_acceptance_gate.exists() else {}

    accepted_asr = float(path_summary["accepted_asr_hours"])
    target = float(path_summary["target_hours"])
    gap_now = float(path_summary["accepted_asr_gap_hours"])
    audio_unique_silver = float(path_summary["audio_unique_tts_silver_hours"])
    gap_after_audio_unique = float(path_summary["gap_after_audio_unique_tts_silver_if_accepted_hours"])
    guarded_hours = float(path_summary["guarded_candidate_hours"])
    guarded_yield_needed = float(path_summary["guarded_candidate_yield_needed_after_audio_unique_silver"])
    final_gate_sample_rows = int(final_acceptance_gate.get("sample_rows") or path_summary.get("listening_master_unlabeled_rows") or 0)
    final_gate_unlabeled_rows = int(final_acceptance_gate.get("unlabeled_rows") or path_summary.get("listening_master_unlabeled_rows") or 0)
    final_gate_base_rows = int(final_acceptance_gate.get("base_sample_rows") or path_summary.get("listening_master_unlabeled_rows") or 0)
    final_gate_qc_rows = int(final_acceptance_gate.get("qc_risk_sample_rows") or 0)
    final_gate_label_gate = (
        f"{final_gate_unlabeled_rows}/{final_gate_sample_rows} final acceptance labels "
        f"({final_gate_base_rows} base + {final_gate_qc_rows} QC-risk) plus final audio packaging/acceptance decision"
    )

    guarded_pool = next(
        row
        for row in tts_candidate_pool["pools"]
        if row["pool"] == "candidate_after_listening_combined"
    )
    public_rows = {row["source"]: row for row in public_opportunity["rows"]}
    accepted_datasets = {row["name"]: row for row in accepted_asr_audit.get("datasets", [])}
    slr54_accepted = accepted_datasets.get("slr54_gold_v1", {})

    rows: list[dict[str, Any]] = [
        {
            "rank": 1,
            "item": "promote_audio_unique_tts_silver",
            "source_class": "current_tts_silver",
            "counted_now_hours": 0.0,
            "audited_source_hours": audio_unique_silver,
            "potential_hours": audio_unique_silver,
            "required_yield_after_audio_unique_silver_pct": "",
            "projected_total_if_full_yield_hours": round(accepted_asr + audio_unique_silver, 6),
            "gap_after_full_yield_hours": gap_after_audio_unique,
            "can_close_remaining_gap_after_audio_unique_silver": "n/a_first_gate",
            "status": "pending_human_listening_packaging_acceptance",
            "primary_missing_gate": final_gate_label_gate,
            "evidence": str(args.path_summary),
            "next_action": "Finish the master listening queue, sync labels, package from audio-unique k2 manifests, then decide whether to promote into clean-base accounting.",
        },
        {
            "rank": 2,
            "item": "candidate_after_listening_combined",
            "source_class": guarded_pool["class"],
            "counted_now_hours": 0.0,
            "audited_source_hours": guarded_hours,
            "potential_hours": guarded_hours,
            "required_yield_after_audio_unique_silver_pct": pct(guarded_yield_needed),
            "projected_total_if_full_yield_hours": round(accepted_asr + audio_unique_silver + guarded_hours, 6),
            "gap_after_full_yield_hours": 0.0,
            "can_close_remaining_gap_after_audio_unique_silver": True,
            "status": guarded_pool["status"],
            "primary_missing_gate": "explicit approval for guarded k2 run plus full audio/text/dedupe/listening/handoff gates",
            "evidence": guarded_pool["evidence"],
            "next_action": guarded_pool["next_action"],
        },
    ]

    hf_measured_rows = [
        {
            "item": "Firoj112_nepali_asr_whisper_hf",
            "source_class": "public_hf_large_parquet_candidate_sampled_overlap",
            "counted_now_hours": 0.0,
            "audited_source_hours": float(hf_firoj_duration_sample.get("estimated_duration_hours") or 0.0),
            "potential_hours": float(hf_firoj_sample_text_overlap.get("estimated_locally_fresh_hours_by_hour_rate") or 0.0),
            "status": hf_firoj_sample_text_overlap.get("status", "sample_text_overlap_estimated_not_counted"),
            "primary_missing_gate": "sample_exact_text_overlap_100pct; full_text_pcm_dedupe_listening_packaging",
            "evidence": str(args.hf_firoj_sample_text_overlap),
            "next_action": "De-prioritize for fresh gap closure unless needed as a mirror/source; decoded sample is 100% exact text overlap locally.",
        },
        {
            "item": "HF_large_parquet_sampled_fresh_pool",
            "source_class": "public_hf_large_parquet_sample_estimate",
            "counted_now_hours": 0.0,
            "audited_source_hours": float(hf_large_parquet_sample.get("estimated_duration_hours") or 0.0),
            "potential_hours": float(hf_large_parquet_sample.get("estimated_locally_fresh_after_text_overlap_hours") or 0.0),
            "status": hf_large_parquet_sample.get("status", "candidate_sample_duration_estimated_not_counted"),
            "primary_missing_gate": "sample_estimate_only_full_duration_text_pcm_dedupe_listening_packaging",
            "evidence": str(args.hf_large_parquet_audio_sample),
            "next_action": "If needed after stronger candidates, run full duration/text/PCM dedupe on k2 for the non-overlap-heavy repos.",
        },
        {
            "item": "Bijay13_nepali_podcast_code_switch_hf",
            "source_class": "public_hf_podcast_candidate_full_duration_audited",
            "counted_now_hours": 0.0,
            "audited_source_hours": float(hf_podcast_code_switch.get("duration_hours") or 0.0),
            "potential_hours": float(hf_podcast_code_switch.get("locally_fresh_after_video_or_text_overlap_hours") or 0.0),
            "status": hf_podcast_code_switch.get("status", "candidate_full_duration_audited_not_counted"),
            "primary_missing_gate": "source_license_exact_pcm_dedupe_code_switch_listening_packaging",
            "evidence": str(args.hf_podcast_code_switch_audit),
            "next_action": "Resolve source/license and run exact PCM/text dedupe plus stricter code-switch listening before counting.",
        },
        {
            "item": "HF_small_parquet_audio_candidates",
            "source_class": "public_hf_small_parquet_full_duration_audited",
            "counted_now_hours": 0.0,
            "audited_source_hours": float(hf_small_parquet_audit.get("duration_hours") or 0.0),
            "potential_hours": float(hf_small_parquet_audit.get("locally_fresh_after_text_overlap_hours") or 0.0),
            "status": hf_small_parquet_audit.get("status", "candidate_full_duration_audited_not_counted"),
            "primary_missing_gate": "license_source_cross_pcm_dedupe_listening_packaging",
            "evidence": str(args.hf_small_parquet_audio_audit),
            "next_action": "Too small for the gap; keep as traceability/eval unless already doing a public-HF cleanup batch.",
        },
    ]

    for item in sorted(hf_measured_rows, key=lambda row: -float(row["potential_hours"])):
        potential = float(item["potential_hours"])
        projected = accepted_asr + audio_unique_silver + potential
        rows.append(
            {
                "rank": len(rows) + 1,
                **item,
                "required_yield_after_audio_unique_silver_pct": pct(gap_after_audio_unique / potential) if potential else "",
                "projected_total_if_full_yield_hours": round(projected, 6),
                "gap_after_full_yield_hours": round(max(0.0, target - projected), 6),
                "can_close_remaining_gap_after_audio_unique_silver": potential >= gap_after_audio_unique if potential else False,
            }
        )

    public_rank_sources = [
        ("OpenSLR_54_large_nepali_asr", "license_compat_full_audio_dedupe_listening_packaging"),
        ("AI4Bharat_IndicVoices_R_Nepali", "gated_access_license_dedupe_random_listening_packaging"),
        ("OpenSLR_43_high_quality_nepali_tts", "license_compat_dedupe_listening_packaging"),
        ("Kaggle_nepali_speech_to_text_dataset", "license_access_quality_check"),
        ("Mozilla_Common_Voice_Nepali", "manifest_download_dedupe_listening_packaging"),
        ("AI4Bharat_Rasa_Nepali", "duration_schema_access_license_dedupe_listening_packaging"),
    ]
    for source, missing_gate in public_rank_sources:
        row = public_rows[source]
        audited_source_hours = float(row["opportunity_hours"])
        potential = audited_source_hours
        status = row["status"]
        source_class = row["class"]
        next_action = row["next_action"]
        if source == "OpenSLR_54_large_nepali_asr" and slr54_accepted:
            potential = 0.0
            status = "already_represented_by_accepted_asr_slr54_gold_v1"
            source_class = f"{row['class']}_already_accepted_reference"
            missing_gate = "fresh_nonoverlap_subset_not_proven; accepted ASR already includes slr54_gold_v1"
            next_action = (
                "Use OpenSLR 54 only as traceability/license evidence unless a future manifest-level dedupe "
                "proves a fresh non-overlapping subset; the accepted ASR base already includes slr54_gold_v1."
            )
        if source == "AI4Bharat_IndicVoices_R_Nepali" and k2_indicvoices_filtered:
            potential = float(k2_indicvoices_internal_text_unique.get("output_hours", k2_indicvoices_filtered["duration_hours"]))
            status = (
                "internal_text_unique_candidate_verified_final_acceptance_open"
                if k2_indicvoices_internal_text_unique.get("status") == "ok_internal_text_unique"
                else "filtered_candidate_manifests_verified_final_acceptance_open"
            )
            missing_gate = "160/160 listening labels plus license/final packaging/acceptance decision"
            next_action = (
                "Use the strict internal-text-unique k2 candidate manifest, finish the 160-row listening pack, confirm license/acceptance, "
                "then package before counting."
            )
        can_close = potential >= gap_after_audio_unique if potential else False
        required_yield = pct(gap_after_audio_unique / potential) if potential else ""
        projected = accepted_asr + audio_unique_silver + potential
        rows.append(
            {
                "rank": len(rows) + 1,
                "item": source,
                "source_class": source_class,
                "counted_now_hours": row["counted_clean_hours"],
                "audited_source_hours": audited_source_hours,
                "potential_hours": potential,
                "required_yield_after_audio_unique_silver_pct": required_yield,
                "projected_total_if_full_yield_hours": round(projected, 6),
                "gap_after_full_yield_hours": round(max(0.0, target - projected), 6),
                "can_close_remaining_gap_after_audio_unique_silver": can_close,
                "status": status,
                "primary_missing_gate": missing_gate,
                "evidence": row["source_url"],
                "next_action": next_action,
            }
        )

    first_gate_rows = rows[:2]
    ranked_tail = sorted(
        rows[2:],
        key=lambda row: (
            row["can_close_remaining_gap_after_audio_unique_silver"] is True,
            float(row["potential_hours"]),
        ),
        reverse=True,
    )
    rows = first_gate_rows + ranked_tail
    for index, row in enumerate(rows, start=1):
        row["rank"] = index

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "target_hours": target,
        "accepted_asr_hours": accepted_asr,
        "accepted_asr_gap_hours": gap_now,
        "audio_unique_tts_silver_hours": audio_unique_silver,
        "gap_after_audio_unique_tts_silver_if_accepted_hours": gap_after_audio_unique,
        "guarded_candidate_hours": guarded_hours,
        "guarded_candidate_yield_needed_after_audio_unique_silver": guarded_yield_needed,
        "guarded_candidate_yield_needed_after_audio_unique_silver_pct": pct(guarded_yield_needed),
        "public_opportunity_hours_nonadditive": public_opportunity["estimated_public_opportunity_hours_nonadditive"],
        "counted_public_clean_hours": public_opportunity["counted_clean_hours"],
        "accepted_asr_datasets": sorted(accepted_datasets),
        "openslr54_already_represented_by_accepted_asr": bool(slr54_accepted),
        "openslr54_accepted_asr_hours": float(slr54_accepted.get("hours") or 0.0),
        "openslr54_accepted_asr_dataset": slr54_accepted.get("name", ""),
        "indicvoices_filtered_manifest_audit": str(args.k2_indicvoices_filtered),
        "indicvoices_filtered_candidate_hours": float(k2_indicvoices_filtered.get("duration_hours") or 0.0),
        "indicvoices_filtered_candidate_rows": int(k2_indicvoices_filtered.get("rows") or 0),
        "indicvoices_internal_text_unique_artifact": str(args.k2_indicvoices_internal_text_unique),
        "indicvoices_internal_text_unique_candidate_hours": float(
            k2_indicvoices_internal_text_unique.get("output_hours") or 0.0
        ),
        "indicvoices_internal_text_unique_candidate_rows": int(
            k2_indicvoices_internal_text_unique.get("output_rows") or 0
        ),
        "indicvoices_internal_text_unique_dropped_rows": int(
            k2_indicvoices_internal_text_unique.get("dropped_rows") or 0
        ),
        "hf_firoj_estimated_gross_hours": float(hf_firoj_duration_sample.get("estimated_duration_hours") or 0.0),
        "hf_firoj_sample_text_overlap_rate": float(hf_firoj_sample_text_overlap.get("local_catalog_exact_text_overlap_row_rate") or 0.0),
        "hf_firoj_estimated_fresh_hours": float(hf_firoj_sample_text_overlap.get("estimated_locally_fresh_hours_by_hour_rate") or 0.0),
        "hf_large_parquet_estimated_fresh_hours": float(hf_large_parquet_sample.get("estimated_locally_fresh_after_text_overlap_hours") or 0.0),
        "hf_podcast_code_switch_local_fresh_hours": float(hf_podcast_code_switch.get("locally_fresh_after_video_or_text_overlap_hours") or 0.0),
        "hf_small_parquet_local_fresh_hours": float(hf_small_parquet_audit.get("locally_fresh_after_text_overlap_hours") or 0.0),
        "rows": rows,
        "counting_rule": "Potential hours are fresh gap-closure candidates, not raw public corpus sizes. Already accepted corpora, including OpenSLR 54 via slr54_gold_v1, have 0 fresh potential unless a future dedupe audit proves new non-overlapping audio.",
    }

    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        fields = list(rows[0])
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)

    md_lines = [
        "# Clean audio gap closure queue",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        f"Accepted ASR is `{accepted_asr}h`; after accepting the audio-unique TTS silver pool (`{audio_unique_silver}h`), the remaining gap is `{gap_after_audio_unique}h`.",
        "",
        *table(
            [
                "Rank",
                "Item",
                "Audited source h",
                "Potential h",
                "Yield needed after silver",
                "Can close gap",
                "Counted now",
                "Missing gate",
            ],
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
                for row in rows
            ],
        ),
        "",
        f"Counting rule: {summary['counting_rule']}",
        "",
    ]
    args.out_md.write_text("\n".join(md_lines), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
