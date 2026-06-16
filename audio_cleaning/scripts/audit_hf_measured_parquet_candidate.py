#!/usr/bin/env python3
"""Write a measured HF Parquet candidate audit from generic k2 artifacts."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--status", default="full_materialized_nonadditive_policy_review_required")
    parser.add_argument("--license-policy-status", default="policy_review_required_or_missing_license")
    parser.add_argument("--source-provenance-status", default="upstream_source_incomplete")
    parser.add_argument("--materialization", type=Path, required=True)
    parser.add_argument("--internal-dedupe", type=Path, required=True)
    parser.add_argument("--text-overlap", type=Path, required=True)
    parser.add_argument("--cross-pcm", type=Path, required=True)
    parser.add_argument("--audio-quality", type=Path, required=True)
    parser.add_argument("--listening-pack", type=Path, required=True)
    parser.add_argument("--listening-labels", type=Path, required=True)
    parser.add_argument("--qc-risk-pack", type=Path, required=True)
    parser.add_argument("--qc-risk-labels", type=Path, required=True)
    parser.add_argument("--out-json", type=Path, required=True)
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

    effective_hours = float(text_overlap["locally_fresh_after_text_overlap_hours"])
    effective_rows = int(text_overlap["locally_fresh_after_text_overlap_rows"])
    raw_hours = float(materialization["duration_hours"])
    text_overlap_hours = float(text_overlap["local_catalog_exact_text_overlap_hours"])
    risk_rows = int(audio_quality.get("overall", {}).get("risk_rows", 0))
    risk_hours = float(audio_quality.get("overall", {}).get("risk_hours", 0))
    sample_rate_bad = int(audio_quality.get("overall", {}).get("sample_rate_bad_rows", 0))

    known_holes = [
        "License/source provenance is unresolved for clean TTS-base accounting.",
        f"Exact local-catalog text overlap removes {text_overlap['local_catalog_exact_text_overlap_rows']} rows / {text_overlap_hours}h before counting.",
        f"Machine audio QC found {risk_rows} risk rows / {risk_hours}h.",
        "Random and QC-risk listening packs are built but all labels are open.",
    ]
    if effective_hours == 0:
        known_holes.insert(1, "The full manifest has zero locally fresh rows after exact text overlap.")
    if sample_rate_bad:
        known_holes.append(
            f"{sample_rate_bad} rows use a sample rate outside the current 16 kHz package convention."
        )

    audit = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "repo_id": args.repo_id,
        "status": args.status,
        "counted_clean_hours": 0.0,
        "duration_hours": raw_hours,
        "effective_unique_audio_hours": internal["unique_audio_duration_hours"],
        "effective_candidate_hours": effective_hours,
        "effective_candidate_rows": effective_rows,
        "effective_candidate_basis": "full_unique_audio_minus_exact_local_catalog_text_overlap",
        "license_policy_status": args.license_policy_status,
        "source_provenance_status": args.source_provenance_status,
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
        "known_holes": known_holes,
        "counting_rule": (
            "This source remains 0 counted. Full k2 materialization, internal dedupe, text overlap, "
            "cross-PCM dedupe, audio QC, and listening packs are measured; policy/listening/packaging "
            "gates remain open and effective candidate hours use the exact local text-overlap ceiling."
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
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(audit, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
