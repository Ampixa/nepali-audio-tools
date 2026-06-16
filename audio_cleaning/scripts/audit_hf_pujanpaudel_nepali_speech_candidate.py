#!/usr/bin/env python3
"""Summarize clean-audio gates for pujanpaudel/nepali_speech_to_text."""

from __future__ import annotations

import argparse
import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from huggingface_hub import HfApi, HfFileSystem


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_TOKEN_FILE = Path.home() / ".fmw"
DEFAULT_REPO = "pujanpaudel/nepali_speech_to_text"
DEFAULT_SAMPLE_JSON = CATALOG / "hf_large_parquet_audio_sample_audit_20260614.json"
DEFAULT_K2_MATERIALIZATION_JSON = CATALOG / "k2_hf_pujanpaudel_nepali_speech_to_text_materialization_20260614.json"
DEFAULT_K2_FULL_INTERNAL_DEDUPE_JSON = CATALOG / "k2_hf_pujanpaudel_nepali_speech_to_text_full_internal_dedupe_20260614.json"
DEFAULT_K2_CROSS_CORPUS_PCM_DEDUPE_JSON = CATALOG / "k2_hf_pujanpaudel_nepali_speech_to_text_cross_corpus_pcm_dedupe_20260614.json"
DEFAULT_K2_AUDIO_QUALITY_JSON = CATALOG / "k2_hf_pujanpaudel_nepali_speech_to_text_audio_quality_20260614.json"
DEFAULT_SHUNYALABS_OVERLAP_JSON = CATALOG / "k2_hf_pujanpaudel_vs_shunyalabs_overlap_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "hf_pujanpaudel_nepali_speech_to_text_candidate_audit_20260614.json"


def read_token(path: Path) -> str:
    explicit = os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN")
    if explicit:
        return explicit.strip()
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("HF_TOKEN="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit(f"Could not find HF_TOKEN= in {path}")


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def license_from_info(info: Any) -> tuple[str, str]:
    tags = list(getattr(info, "tags", None) or [])
    tag_license = next((tag.split(":", 1)[1] for tag in tags if tag.startswith("license:")), "")
    card_license = ""
    card = getattr(info, "cardData", None)
    if card is not None:
        try:
            value = card.get("license")
        except Exception:  # noqa: BLE001
            value = None
        if isinstance(value, str):
            card_license = value
    return tag_license, card_license


def source_signals(readme: str) -> dict[str, bool]:
    body = readme.split("---", 2)[-1] if readme.startswith("---") else readme
    low = body.lower()
    return {
        "named_upstream_source": bool(re.search(r"https?://|openslr|common voice|youtube|podcast|mozilla|ai4bharat|wikimedia|mozilla", body, re.I)),
        "attribution_detail": bool(re.search(r"attribution|citation|cite|credit|source", body, re.I)),
        "consent_or_rights_detail": bool(re.search(r"consent|permission|rights|release|license", body, re.I)),
        "non_metadata_body": bool(low.strip()),
    }


def sample_repo_summary(sample: dict[str, Any], repo: str) -> dict[str, Any]:
    for row in sample.get("repo_summaries", []):
        if row.get("repo_id") == repo:
            return row
    return {}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--token-file", type=Path, default=DEFAULT_TOKEN_FILE)
    parser.add_argument("--repo", default=DEFAULT_REPO)
    parser.add_argument("--sample-json", type=Path, default=DEFAULT_SAMPLE_JSON)
    parser.add_argument("--k2-materialization-json", type=Path, default=DEFAULT_K2_MATERIALIZATION_JSON)
    parser.add_argument("--k2-full-internal-dedupe-json", type=Path, default=DEFAULT_K2_FULL_INTERNAL_DEDUPE_JSON)
    parser.add_argument("--k2-cross-corpus-pcm-dedupe-json", type=Path, default=DEFAULT_K2_CROSS_CORPUS_PCM_DEDUPE_JSON)
    parser.add_argument("--k2-audio-quality-json", type=Path, default=DEFAULT_K2_AUDIO_QUALITY_JSON)
    parser.add_argument("--shunyalabs-overlap-json", type=Path, default=DEFAULT_SHUNYALABS_OVERLAP_JSON)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    args = parser.parse_args()

    token = read_token(args.token_file)
    api = HfApi(token=token)
    fs = HfFileSystem(token=token)
    info = api.dataset_info(args.repo, token=token, files_metadata=True)
    try:
        with fs.open(f"datasets/{args.repo}/README.md", "r") as f:
            readme = f.read()
    except Exception:  # noqa: BLE001
        readme = ""

    sample = read_json(args.sample_json) if args.sample_json.exists() else {}
    sample_summary = sample_repo_summary(sample, args.repo)
    materialization = read_json(args.k2_materialization_json)
    internal_dedupe = read_json(args.k2_full_internal_dedupe_json)
    cross_pcm = read_json(args.k2_cross_corpus_pcm_dedupe_json)
    audio_quality = read_json(args.k2_audio_quality_json)
    shunyalabs_overlap = read_json(args.shunyalabs_overlap_json)
    tag_license, card_license = license_from_info(info)
    license_value = card_license or tag_license
    license_policy_status = "policy_review_required_license_tag" if license_value else "missing_license"
    audio_quality_overall = audio_quality.get("overall") or {}

    effective_unique_audio_hours = float(internal_dedupe["unique_audio_duration_hours"])
    additive_after_shunyalabs_hours = float(shunyalabs_overlap["fresh_after_audio_or_text_overlap_hours"])
    blocking_gates = ["license_policy", "source_provenance", "shunyalabs_candidate_overlap", "machine_audio_quality", "human_listening", "packaging"]
    known_holes = [
        "MIT license tag may describe dataset metadata/code rather than upstream audio rights; source/audio rights need policy review.",
        "README/source provenance is not sufficient for clean TTS-base release accounting.",
        f"Direct Shunyalabs overlap removes {shunyalabs_overlap['audio_or_text_overlap_hours']}h, leaving only {additive_after_shunyalabs_hours}h additive after Shunyalabs.",
        f"Machine audio QC found {audio_quality_overall.get('risk_rows')} risk rows / {audio_quality_overall.get('risk_hours')}h.",
        "No random or QC-risk listening labels have been built for the additive remainder.",
    ]
    out = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "repo_id": args.repo,
        "repo_url": f"https://huggingface.co/datasets/{args.repo}",
        "hf_sha": getattr(info, "sha", ""),
        "private": bool(getattr(info, "private", False)),
        "gated": getattr(info, "gated", ""),
        "last_modified": str(getattr(info, "last_modified", "")),
        "license_tag": tag_license,
        "card_license": card_license,
        "license_policy_status": license_policy_status,
        "source_signals": source_signals(readme),
        "source_provenance_status": "upstream_source_incomplete",
        "sample_estimated_duration_hours": sample_summary.get("estimated_duration_hours", 0),
        "sample_estimated_fresh_hours": sample_summary.get("estimated_locally_fresh_after_text_overlap_hours", 0),
        "k2_full_materialization": materialization,
        "k2_full_internal_dedupe": internal_dedupe,
        "k2_cross_corpus_pcm_dedupe": cross_pcm,
        "k2_audio_quality": audio_quality,
        "shunyalabs_direct_overlap": shunyalabs_overlap,
        "effective_unique_audio_hours": round(effective_unique_audio_hours, 6),
        "effective_candidate_hours": round(additive_after_shunyalabs_hours, 6),
        "effective_candidate_basis": "k2_full_internal_dedupe_minus_direct_shunyalabs_audio_or_text_overlap",
        "status": "full_materialized_nonadditive_policy_review_required",
        "counted_clean_hours": 0.0,
        "blocking_gates": blocking_gates,
        "known_holes": known_holes,
        "counting_rule": "Pujan remains 0 counted. It is measured, but only the Shunyalabs-fresh remainder is potentially additive, and license/source, machine-QC risk, listening, and packaging are open.",
        "source_artifacts": {
            "sample_json": str(args.sample_json),
            "k2_materialization_json": str(args.k2_materialization_json),
            "k2_full_internal_dedupe_json": str(args.k2_full_internal_dedupe_json),
            "k2_cross_corpus_pcm_dedupe_json": str(args.k2_cross_corpus_pcm_dedupe_json),
            "k2_audio_quality_json": str(args.k2_audio_quality_json),
            "shunyalabs_overlap_json": str(args.shunyalabs_overlap_json),
        },
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
