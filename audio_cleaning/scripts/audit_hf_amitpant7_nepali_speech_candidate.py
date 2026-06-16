#!/usr/bin/env python3
"""Write the Amitpant7 Nepali speech candidate audit from measured artifacts."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_MATERIALIZATION = CATALOG / "k2_hf_amitpant7_nepali_speech_to_text_materialization_20260614.json"
DEFAULT_INTERNAL_DEDUPE = CATALOG / "k2_hf_amitpant7_nepali_speech_to_text_full_internal_dedupe_20260614.json"
DEFAULT_TEXT_OVERLAP = CATALOG / "k2_hf_amitpant7_nepali_speech_to_text_text_overlap_20260614.json"
DEFAULT_CROSS_PCM = CATALOG / "k2_hf_amitpant7_nepali_speech_to_text_cross_corpus_pcm_dedupe_20260614.json"
DEFAULT_AUDIO_QUALITY = CATALOG / "k2_hf_amitpant7_nepali_speech_to_text_audio_quality_20260614.json"
DEFAULT_LISTENING_PACK = CATALOG / "k2_hf_amitpant7_nepali_speech_to_text_listening_pack_20260614" / "review_pack_summary.json"
DEFAULT_LISTENING_LABELS = CATALOG / "k2_hf_amitpant7_nepali_speech_to_text_listening_pack_20260614" / "listening_label_summary.json"
DEFAULT_QC_RISK_PACK = CATALOG / "k2_hf_amitpant7_nepali_speech_to_text_qc_risk_listening_pack_20260614" / "review_pack_summary.json"
DEFAULT_QC_RISK_LABELS = CATALOG / "k2_hf_amitpant7_nepali_speech_to_text_qc_risk_listening_pack_20260614" / "listening_label_summary.json"
DEFAULT_OUT_JSON = CATALOG / "hf_amitpant7_nepali_speech_to_text_candidate_audit_20260614.json"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--materialization", type=Path, default=DEFAULT_MATERIALIZATION)
    parser.add_argument("--internal-dedupe", type=Path, default=DEFAULT_INTERNAL_DEDUPE)
    parser.add_argument("--text-overlap", type=Path, default=DEFAULT_TEXT_OVERLAP)
    parser.add_argument("--cross-pcm", type=Path, default=DEFAULT_CROSS_PCM)
    parser.add_argument("--audio-quality", type=Path, default=DEFAULT_AUDIO_QUALITY)
    parser.add_argument("--listening-pack", type=Path, default=DEFAULT_LISTENING_PACK)
    parser.add_argument("--listening-labels", type=Path, default=DEFAULT_LISTENING_LABELS)
    parser.add_argument("--qc-risk-pack", type=Path, default=DEFAULT_QC_RISK_PACK)
    parser.add_argument("--qc-risk-labels", type=Path, default=DEFAULT_QC_RISK_LABELS)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    args = parser.parse_args()

    materialization = read_json(args.materialization)
    internal = read_json(args.internal_dedupe)
    text_overlap = read_json(args.text_overlap)
    cross_pcm = read_json(args.cross_pcm)
    audio_quality = read_json(args.audio_quality)
    listening_pack = read_json(args.listening_pack)
    listening_labels = read_json(args.listening_labels)
    qc_risk_pack = read_json(args.qc_risk_pack)
    qc_risk_labels = read_json(args.qc_risk_labels)

    audit = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "repo_id": "amitpant7/nepali-speech-to-text",
        "status": "full_materialized_nonadditive_policy_review_required",
        "counted_clean_hours": 0.0,
        "duration_hours": materialization["duration_hours"],
        "effective_unique_audio_hours": internal["unique_audio_duration_hours"],
        "effective_candidate_hours": text_overlap["locally_fresh_after_text_overlap_hours"],
        "effective_candidate_rows": text_overlap["locally_fresh_after_text_overlap_rows"],
        "effective_candidate_basis": "full_unique_audio_minus_exact_local_catalog_text_overlap",
        "license_policy_status": "missing_license",
        "source_provenance_status": "upstream_source_incomplete",
        "k2_full_materialization": materialization,
        "k2_full_internal_dedupe": internal,
        "k2_text_overlap": text_overlap,
        "k2_cross_corpus_pcm_dedupe": cross_pcm,
        "k2_audio_quality": audio_quality,
        "listening_pack": listening_pack,
        "listening_labels": listening_labels,
        "qc_risk_pack": qc_risk_pack,
        "qc_risk_labels": qc_risk_labels,
        "blocking_gates": [
            "license_policy",
            "source_provenance",
            "accepted_text_overlap",
            "machine_audio_quality",
            "human_listening",
            "packaging",
        ],
        "known_holes": [
            "No HF license tag/card license was found; source/audio rights must be resolved before clean-base use.",
            "Exact local-catalog text overlap removes nearly the entire corpus, leaving only 0.006822h additive ceiling.",
            "Machine audio QC flags every row because the source is 32/48 kHz rather than the current 16 kHz package convention.",
            "High near-silence and clipping-risk rows need human review if the source is ever salvaged.",
            "Random and QC-risk listening packs are built but all labels are open.",
        ],
        "counting_rule": (
            "Amitpant7 remains 0 counted. Full k2 materialization, internal dedupe, text overlap, "
            "cross-PCM dedupe, audio QC, and listening packs are measured, but the additive ceiling is "
            "negligible and policy/listening/packaging gates remain open."
        ),
        "source_artifacts": {
            "materialization": str(args.materialization),
            "internal_dedupe": str(args.internal_dedupe),
            "text_overlap": str(args.text_overlap),
            "cross_pcm": str(args.cross_pcm),
            "audio_quality": str(args.audio_quality),
            "listening_pack": str(args.listening_pack),
            "listening_labels": str(args.listening_labels),
            "qc_risk_pack": str(args.qc_risk_pack),
            "qc_risk_labels": str(args.qc_risk_labels),
        },
    }
    args.out_json.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(audit, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
