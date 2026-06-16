#!/usr/bin/env python3
"""Summarize full k2 gates for Bijay13 Nepali podcast code-switch candidate."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_SOURCE_AUDIT = CATALOG / "hf_bijay13_nepali_podcast_code_switch_audit_20260614.json"
DEFAULT_K2_MATERIALIZATION_JSON = CATALOG / "k2_hf_bijay13_nepali_podcast_code_switch_materialization_20260614.json"
DEFAULT_K2_FULL_INTERNAL_DEDUPE_JSON = CATALOG / "k2_hf_bijay13_nepali_podcast_code_switch_full_internal_dedupe_20260614.json"
DEFAULT_K2_CROSS_CORPUS_PCM_DEDUPE_JSON = CATALOG / "k2_hf_bijay13_nepali_podcast_code_switch_cross_corpus_pcm_dedupe_20260614.json"
DEFAULT_K2_AUDIO_QUALITY_JSON = CATALOG / "k2_hf_bijay13_nepali_podcast_code_switch_audio_quality_20260614.json"
DEFAULT_LISTENING_PACK_JSON = CATALOG / "k2_hf_bijay13_nepali_podcast_code_switch_listening_pack_20260614" / "review_pack_summary.json"
DEFAULT_LISTENING_LABELS_JSON = CATALOG / "k2_hf_bijay13_nepali_podcast_code_switch_listening_pack_20260614" / "listening_label_summary.json"
DEFAULT_QC_RISK_PACK_JSON = CATALOG / "k2_hf_bijay13_nepali_podcast_code_switch_qc_risk_listening_pack_20260614" / "review_pack_summary.json"
DEFAULT_QC_RISK_LABELS_JSON = CATALOG / "k2_hf_bijay13_nepali_podcast_code_switch_qc_risk_listening_pack_20260614" / "listening_label_summary.json"
DEFAULT_OUT_JSON = CATALOG / "hf_bijay13_nepali_podcast_code_switch_candidate_full_20260614.json"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-audit", type=Path, default=DEFAULT_SOURCE_AUDIT)
    parser.add_argument("--k2-materialization-json", type=Path, default=DEFAULT_K2_MATERIALIZATION_JSON)
    parser.add_argument("--k2-full-internal-dedupe-json", type=Path, default=DEFAULT_K2_FULL_INTERNAL_DEDUPE_JSON)
    parser.add_argument("--k2-cross-corpus-pcm-dedupe-json", type=Path, default=DEFAULT_K2_CROSS_CORPUS_PCM_DEDUPE_JSON)
    parser.add_argument("--k2-audio-quality-json", type=Path, default=DEFAULT_K2_AUDIO_QUALITY_JSON)
    parser.add_argument("--listening-pack-json", type=Path, default=DEFAULT_LISTENING_PACK_JSON)
    parser.add_argument("--listening-labels-json", type=Path, default=DEFAULT_LISTENING_LABELS_JSON)
    parser.add_argument("--qc-risk-pack-json", type=Path, default=DEFAULT_QC_RISK_PACK_JSON)
    parser.add_argument("--qc-risk-labels-json", type=Path, default=DEFAULT_QC_RISK_LABELS_JSON)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    args = parser.parse_args()

    source = read_json(args.source_audit)
    materialization = read_json(args.k2_materialization_json)
    internal_dedupe = read_json(args.k2_full_internal_dedupe_json)
    cross_pcm = read_json(args.k2_cross_corpus_pcm_dedupe_json)
    audio_quality = read_json(args.k2_audio_quality_json)
    listening_pack = read_json(args.listening_pack_json)
    listening_labels = read_json(args.listening_labels_json)
    qc_risk_pack = read_json(args.qc_risk_pack_json)
    qc_risk_labels = read_json(args.qc_risk_labels_json)
    audio_quality_overall = audio_quality.get("overall") or {}

    effective_hours = float(source["locally_fresh_after_video_or_text_overlap_hours"])
    blocking_gates = ["license_policy", "source_provenance", "machine_audio_quality", "human_listening", "packaging"]
    known_holes = [
        "No HF license tag/card license was found; source/audio rights must be resolved before clean-base use.",
        "Podcast/code-switch source provenance and consent/rights are not established by the HF card.",
        f"Local video/text overlap removes {round(float(source['duration_hours']) - effective_hours, 6)}h before counting.",
        f"Machine audio QC found {audio_quality_overall.get('risk_rows')} risk rows / {audio_quality_overall.get('risk_hours')}h.",
        "Random and QC-risk listening packs are built but all labels are open.",
    ]
    out = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "repo_id": source["repo_id"],
        "status": "full_materialized_policy_review_required",
        "counted_clean_hours": 0.0,
        "duration_hours": source["duration_hours"],
        "locally_fresh_after_video_or_text_overlap_hours": effective_hours,
        "effective_candidate_hours": round(effective_hours, 6),
        "effective_candidate_basis": "source_full_duration_minus_local_video_or_exact_text_overlap",
        "license_policy_status": "missing_license",
        "source_provenance_status": "upstream_source_incomplete",
        "k2_full_materialization": materialization,
        "k2_full_internal_dedupe": internal_dedupe,
        "k2_cross_corpus_pcm_dedupe": cross_pcm,
        "k2_audio_quality": audio_quality,
        "listening_pack": listening_pack,
        "listening_labels": listening_labels,
        "qc_risk_pack": qc_risk_pack,
        "qc_risk_labels": qc_risk_labels,
        "source_video_text_overlap_audit": source,
        "blocking_gates": blocking_gates,
        "known_holes": known_holes,
        "counting_rule": "Bijay13 remains 0 counted. Full k2 machine gates are measured, but license/source provenance, machine-risk review labels, random listening labels, and final packaging are open.",
        "source_artifacts": {
            "source_audit": str(args.source_audit),
            "k2_materialization_json": str(args.k2_materialization_json),
            "k2_full_internal_dedupe_json": str(args.k2_full_internal_dedupe_json),
            "k2_cross_corpus_pcm_dedupe_json": str(args.k2_cross_corpus_pcm_dedupe_json),
            "k2_audio_quality_json": str(args.k2_audio_quality_json),
            "listening_pack_json": str(args.listening_pack_json),
            "listening_labels_json": str(args.listening_labels_json),
            "qc_risk_pack_json": str(args.qc_risk_pack_json),
            "qc_risk_labels_json": str(args.qc_risk_labels_json),
        },
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
