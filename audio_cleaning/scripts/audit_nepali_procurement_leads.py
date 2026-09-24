#!/usr/bin/env python3
"""Audit first-party metadata snapshots for Nepali speech procurement leads."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDIT_VERSION = "nepali_procurement_leads_v1"
DEFINED_URL = "https://defined.ai/datasets/nepali-call-center-dataset"
LDCIL_URL = "https://data.ldcil.org/nepali-sentence-aligned-corpus"
PANGEANIC_URL = "https://pangeanic.com/nepali-datasets-for-ai-training"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def require_markers(path: Path, markers: list[str]) -> None:
    text = path.read_text(encoding="utf-8", errors="replace")
    missing = [marker for marker in markers if marker not in text]
    if missing:
        raise ValueError(f"{path} is missing expected first-party markers: {missing}")


def evidence(path: Path, url: str) -> dict[str, Any]:
    return {
        "snapshot": str(path.resolve()),
        "snapshot_sha256": sha256_file(path),
        "source_url": url,
    }


def audit(
    defined_path: Path,
    defined_terms_path: Path,
    ldcil_path: Path,
    pangeanic_path: Path,
    ldcil_terms_pdf_path: Path,
    ldcil_terms_path: Path,
) -> dict[str, Any]:
    require_markers(
        defined_path,
        [
            "117,652 hours of live, non-simulated conversations",
            "8kHz, 16 bit per channel",
            "Transcription, at either model or human quality, is available as a service",
            "Channel separation",
            "1-10m",
        ],
    )
    require_markers(
        defined_terms_path,
        [
            "non-exclusive, non-sublicensable, and non-transferable",
            "shall not disclose, release, distribute, or deliver the Data Assets",
            "commercial exploitation of models",
            "recognizable Text-to-Speech voices",
            "training and/or testing of speech",
            "delete, destroy, or return all copies of the Data",
            "applicable privacy and data protection laws",
        ],
    )
    require_markers(
        ldcil_path,
        [
            "43:04:23 hours | 27.7 GB | 21,481 Audio Segments | 346 speakers",
            "187 female and 159 male native Nepali speakers",
            "phonetically normalized and orthographically normalized annotations",
            "Commercial User",
            "Undertaking_Commercial.pdf",
        ],
    )
    require_markers(
        pangeanic_path,
        [
            "23&nbsp;audio hours",
            "WAV / MP3",
            "Transcribed",
            "Speaker metadata",
            "Commercially licensable Nepali datasets",
            "custom Nepali data collection workflows",
        ],
    )
    require_markers(
        ldcil_terms_path,
        [
            "internally to develop any derived",
            "derivative work/product for commercial purposes",
            "shall refrain from direct commercial exploitation",
            "otherwise make publicly available",
            "does not automatically grant",
            "obligatory on the part of the end‐users to comply and remove",
            "derivative works shall be destroyed",
            'CONTENT (Linguistic Resources) IS PROVIDED BY LDC‐IL SOLELY, "AS IS"',
            "OR ANY WARRANTY OF NON‐",
            "INFRINGEMENT. THERE IS NO WARRANTY",
        ],
    )

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "verified_metadata_only",
        "audit_version": AUDIT_VERSION,
        "sources": [
            {
                "lead_id": "defined_ai_nepali_call_center",
                "claimed_hours": 117652.0,
                "content": "live_non_simulated_call_center_conversations",
                "sample_rate": 8000,
                "bit_depth": 16,
                "channel_separation": False,
                "transcript_included": False,
                "transcription_available_as_service": True,
                "tts_suitability": "unresolved_high_risk",
                "rights_status": "permission_required",
                "evidence": evidence(defined_path, DEFINED_URL),
                "commercial_terms_evidence": evidence(
                    defined_terms_path, "https://defined.ai/data-license-agreement"
                ),
                "commercial_terms_findings": {
                    "model_training_testing_benchmarking_explicitly_permitted": True,
                    "commercial_trained_model_use_explicitly_permitted": True,
                    "recognizable_contributor_tts_output_prohibited": True,
                    "dataset_redistribution_prohibited": True,
                    "license_non_sublicensable_non_transferable": True,
                    "privacy_and_data_protection_obligations_present": True,
                    "termination_data_destruction_obligation_present": True,
                    "dataset_specific_exhibit_and_quote_required": True,
                    "contributor_consent_and_lawful_basis_still_unverified": True,
                },
            },
            {
                "lead_id": "ldcil_nepali_sentence_aligned",
                "claimed_hours": 43.073056,
                "claimed_segments": 21481,
                "claimed_speakers": 346,
                "claimed_female_speakers": 187,
                "claimed_male_speakers": 159,
                "content": "read_sentence_aligned_speech",
                "transcript_included": True,
                "tts_suitability": "promising_low_volume_pending_audit",
                "rights_status": "permission_required",
                "evidence": evidence(ldcil_path, LDCIL_URL),
                "commercial_terms_evidence": {
                    "source_url": "https://data.ldcil.org/upload/Undertaking_Commercial.pdf",
                    "pdf_snapshot": str(ldcil_terms_pdf_path.resolve()),
                    "pdf_snapshot_sha256": sha256_file(ldcil_terms_pdf_path),
                    "text_snapshot": str(ldcil_terms_path.resolve()),
                    "text_snapshot_sha256": sha256_file(ldcil_terms_path),
                    "text_extraction": "pdftotext -layout",
                },
                "commercial_terms_findings": {
                    "internal_derived_product_use_stated": True,
                    "commercial_derived_product_use_stated": True,
                    "dataset_redistribution_prohibited": True,
                    "resource_specific_approval_required": True,
                    "content_removal_obligation_present": True,
                    "breach_derivative_destruction_clause_present": True,
                    "as_is_and_noninfringement_disclaimer_present": True,
                    "model_training_explicitly_named": False,
                    "trained_model_distribution_explicitly_named": False,
                    "written_clarification_required": True,
                },
            },
            {
                "lead_id": "pangeanic_nepali_multilingual_speech",
                "claimed_hours": 23.0,
                "content": "real_world_conversational_and_multilingual_speech",
                "formats": ["WAV", "MP3"],
                "transcript_included": True,
                "speaker_metadata_claimed": True,
                "custom_collection_available": True,
                "tts_suitability": "unresolved_low_volume",
                "rights_status": "permission_required",
                "evidence": evidence(pangeanic_path, PANGEANIC_URL),
            },
        ],
        "cross_vendor_audio_identity_status": "unresolved_do_not_sum",
        "combined_unique_claimed_hours": None,
        "retrieved_audio_hours": 0.0,
        "candidate_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "First-party marketplace claims are procurement leads only. Do not sum or count "
            "them before delivery manifests, rights/privacy diligence, fingerprints, quality, "
            "speaker depth, transcript coverage, listening review, and prior-corpus dedupe."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--defined-ai", type=Path, required=True)
    parser.add_argument("--defined-ai-terms", type=Path, required=True)
    parser.add_argument("--ldcil", type=Path, required=True)
    parser.add_argument("--pangeanic", type=Path, required=True)
    parser.add_argument("--ldcil-terms-pdf", type=Path, required=True)
    parser.add_argument("--ldcil-terms-text", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = audit(
        args.defined_ai,
        args.defined_ai_terms,
        args.ldcil,
        args.pangeanic,
        args.ldcil_terms_pdf,
        args.ldcil_terms_text,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
