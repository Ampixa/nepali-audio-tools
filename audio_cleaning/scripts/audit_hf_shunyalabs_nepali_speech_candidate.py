#!/usr/bin/env python3
"""Summarize sampled clean-audio gates for shunyalabs/nepali-speech-dataset."""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from huggingface_hub import HfApi, HfFileSystem


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_TOKEN_FILE = Path.home() / ".fmw"
DEFAULT_REPO = "shunyalabs/nepali-speech-dataset"
DEFAULT_SAMPLE_JSON = CATALOG / "hf_shunyalabs_nepali_speech_dataset_sample_audit_20260614.json"
DEFAULT_SAMPLE_TSV = CATALOG / "hf_shunyalabs_nepali_speech_dataset_sample_rows_20260614.tsv"
DEFAULT_K2_MATERIALIZATION_JSON = CATALOG / "k2_hf_shunyalabs_nepali_speech_dataset_materialization_20260614.json"
DEFAULT_K2_FULL_INTERNAL_DEDUPE_JSON = CATALOG / "k2_hf_shunyalabs_nepali_speech_dataset_full_internal_dedupe_20260614.json"
DEFAULT_K2_CROSS_CORPUS_PCM_DEDUPE_JSON = CATALOG / "k2_hf_shunyalabs_nepali_speech_dataset_cross_corpus_pcm_dedupe_20260614.json"
DEFAULT_K2_AUDIO_QUALITY_JSON = CATALOG / "k2_hf_shunyalabs_nepali_speech_dataset_audio_quality_20260614.json"
DEFAULT_LISTENING_PACK_JSON = CATALOG / "k2_hf_shunyalabs_nepali_speech_dataset_listening_pack_20260614" / "review_pack_summary.json"
DEFAULT_LISTENING_LABELS_JSON = CATALOG / "k2_hf_shunyalabs_nepali_speech_dataset_listening_pack_20260614" / "listening_label_summary.json"
DEFAULT_QC_RISK_PACK_JSON = CATALOG / "k2_hf_shunyalabs_nepali_speech_dataset_qc_risk_listening_pack_20260614" / "review_pack_summary.json"
DEFAULT_QC_RISK_LABELS_JSON = CATALOG / "k2_hf_shunyalabs_nepali_speech_dataset_qc_risk_listening_pack_20260614" / "listening_label_summary.json"
DEFAULT_OUT_JSON = CATALOG / "hf_shunyalabs_nepali_speech_dataset_candidate_audit_20260614.json"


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


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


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
        "named_upstream_source": bool(re.search(r"https?://|openslr|common voice|youtube|podcast|mozilla|ai4bharat", body, re.I)),
        "attribution_detail": bool(re.search(r"attribution|citation|cite|credit", body, re.I)),
        "consent_or_rights_detail": bool(re.search(r"consent|permission|rights|release", body, re.I)),
        "non_metadata_body": bool(low.strip()),
    }


def sample_dedupe(rows: list[dict[str, str]], estimated_duration_hours: float, metadata_rows: int) -> dict[str, Any]:
    by_audio: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        by_audio[row.get("audio_sha1", "")].append(row)
    fresh = [row for row in rows if row.get("local_catalog_text_overlap") != "True"]
    seen: set[str] = set()
    unique_after_text: list[dict[str, str]] = []
    duplicate_after_text: list[dict[str, str]] = []
    for row in fresh:
        digest = row.get("audio_sha1", "")
        if digest in seen:
            duplicate_after_text.append(row)
        else:
            seen.add(digest)
            unique_after_text.append(row)
    sample_duration_sec = sum(float(row.get("duration_sec") or 0.0) for row in rows)
    unique_after_text_sec = sum(float(row.get("duration_sec") or 0.0) for row in unique_after_text)
    duplicate_groups = [items for items in by_audio.values() if len(items) > 1]
    return {
        "sample_rows": len(rows),
        "metadata_rows": metadata_rows,
        "sample_unique_audio_sha1": len(by_audio),
        "sample_duplicate_groups": len(duplicate_groups),
        "sample_duplicate_rows": sum(len(items) for items in duplicate_groups),
        "sample_duplicate_surplus_rows": sum(len(items) - 1 for items in duplicate_groups),
        "sample_text_overlap_rows": len(rows) - len(fresh),
        "sample_text_overlap_rate": round((len(rows) - len(fresh)) / len(rows), 6) if rows else 0.0,
        "unique_after_text_audio_rows": len(unique_after_text),
        "dropped_internal_audio_duplicate_rows_after_text": len(duplicate_after_text),
        "unique_after_text_audio_hours": round(unique_after_text_sec / 3600.0, 6),
        "unique_after_text_audio_row_rate": round(len(unique_after_text) / len(rows), 6) if rows else 0.0,
        "unique_after_text_audio_hour_rate": round(unique_after_text_sec / sample_duration_sec, 6) if sample_duration_sec else 0.0,
        "estimated_unique_after_text_audio_rows": round(metadata_rows * (len(unique_after_text) / len(rows))) if rows else 0,
        "estimated_unique_after_text_audio_hours": round(
            estimated_duration_hours * (unique_after_text_sec / sample_duration_sec),
            6,
        )
        if sample_duration_sec
        else 0.0,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--token-file", type=Path, default=DEFAULT_TOKEN_FILE)
    parser.add_argument("--repo", default=DEFAULT_REPO)
    parser.add_argument("--sample-json", type=Path, default=DEFAULT_SAMPLE_JSON)
    parser.add_argument("--sample-tsv", type=Path, default=DEFAULT_SAMPLE_TSV)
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

    token = read_token(args.token_file)
    api = HfApi(token=token)
    fs = HfFileSystem(token=token)
    info = api.dataset_info(args.repo, token=token, files_metadata=True)
    try:
        with fs.open(f"datasets/{args.repo}/README.md", "r") as f:
            readme = f.read()
    except Exception:  # noqa: BLE001
        readme = ""

    sample = read_json(args.sample_json)
    rows = read_tsv(args.sample_tsv)
    repo_summary = sample["repo_summaries"][0]
    tag_license, card_license = license_from_info(info)
    license_value = card_license or tag_license
    license_policy_status = "missing_license" if not license_value else "policy_review_required_license_tag"
    dedupe = sample_dedupe(rows, float(repo_summary["estimated_duration_hours"]), int(repo_summary["metadata_rows"]))
    k2_materialization = read_json(args.k2_materialization_json) if args.k2_materialization_json.exists() else {}
    k2_full_dedupe = read_json(args.k2_full_internal_dedupe_json) if args.k2_full_internal_dedupe_json.exists() else {}
    k2_cross_pcm = read_json(args.k2_cross_corpus_pcm_dedupe_json) if args.k2_cross_corpus_pcm_dedupe_json.exists() else {}
    k2_audio_quality = read_json(args.k2_audio_quality_json) if args.k2_audio_quality_json.exists() else {}
    listening_pack = read_json(args.listening_pack_json) if args.listening_pack_json.exists() else {}
    listening_labels = read_json(args.listening_labels_json) if args.listening_labels_json.exists() else {}
    qc_risk_pack = read_json(args.qc_risk_pack_json) if args.qc_risk_pack_json.exists() else {}
    qc_risk_labels = read_json(args.qc_risk_labels_json) if args.qc_risk_labels_json.exists() else {}
    full_materialized = k2_materialization.get("status") == "ok_full_materialized"
    full_internal_dedupe_measured = k2_full_dedupe.get("status") == "ok_full_internal_dedupe_measured"
    cross_corpus_deduped = k2_cross_pcm.get("status") == "ok_no_cross_corpus_pcm_overlap"
    listening_pack_ready = listening_pack.get("status") == "ready_for_human_review"
    audio_quality_overall = k2_audio_quality.get("overall") or {}
    audio_quality_has_risk = k2_audio_quality.get("status") == "risk_rows_found"
    audio_quality_closed = (
        k2_audio_quality.get("status") == "ok_no_machine_audio_risk"
        or (
            audio_quality_has_risk
            and qc_risk_pack.get("status") == "ready_for_human_review"
            and int(qc_risk_labels.get("review_rows", 0) or 0) == int(qc_risk_pack.get("sample_rows", -1) or -1)
            and int(qc_risk_labels.get("unlabeled_rows", 1) or 0) == 0
        )
    ) and (
        not audio_quality_overall
        or (
            int(audio_quality_overall.get("audited_rows", 0) or 0) == int(audio_quality_overall.get("manifest_rows", -1) or -1)
            and int(audio_quality_overall.get("missing_audio_files", 0) or 0) == 0
            and int(audio_quality_overall.get("decode_error_rows", 0) or 0) == 0
        )
    )
    effective_candidate_hours = (
        float(k2_full_dedupe["unique_audio_duration_hours"])
        if full_internal_dedupe_measured
        else dedupe["estimated_unique_after_text_audio_hours"]
    )
    blocking_gates = ["license_policy", "source_provenance"]
    if not full_materialized:
        blocking_gates.append("full_materialization")
    if not full_internal_dedupe_measured:
        blocking_gates.append("internal_dedupe")
    if not cross_corpus_deduped:
        blocking_gates.append("cross_corpus_dedupe")
    if not audio_quality_closed:
        blocking_gates.append("machine_audio_quality")
    if not listening_pack_ready or int(listening_labels.get("unlabeled_rows", listening_pack.get("unlabeled_rows", 1)) or 0) > 0:
        blocking_gates.append("human_listening")
    blocking_gates.append("packaging")

    status = (
        "full_materialized_policy_review_required"
        if full_materialized and full_internal_dedupe_measured
        else "sample_candidate_missing_license_source_review_required"
    )
    known_holes = [
        "No HF license tag/card license was found; source/audio rights must be resolved before clean-base use.",
        "README has no sufficient upstream source, attribution chain, consent, or rights detail.",
    ]
    if not full_materialized:
        known_holes.append("Current duration is a sample estimate, not a full materialized/deduped package.")
    if not full_internal_dedupe_measured:
        known_holes.append("Full exact-audio/text internal dedupe is not measured yet.")
    if not cross_corpus_deduped:
        known_holes.append("No cross-corpus PCM dedupe is accepted yet.")
    if not k2_audio_quality:
        known_holes.append("Full-machine audio quality audit is not present yet.")
    elif audio_quality_has_risk:
        known_holes.append(
            f"Machine audio QC found {audio_quality_overall.get('risk_rows')} risk rows / "
            f"{audio_quality_overall.get('risk_hours')}h; QC-risk listening labels are still open."
        )
    if not listening_pack_ready:
        known_holes.append("No listening pack has been built yet.")
    elif int(listening_labels.get("unlabeled_rows", listening_pack.get("unlabeled_rows", 0)) or 0) > 0:
        known_holes.append("Listening pack is built but labels are still open.")
    summary = {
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
        "metadata_rows": repo_summary["metadata_rows"],
        "metadata_row_groups": repo_summary["metadata_row_groups"],
        "parquet_files": repo_summary["parquet_files"],
        "parquet_bytes": repo_summary["parquet_bytes"],
        "sample_status": sample["status"],
        "sample_rows": sample["sample_rows"],
        "sample_duration_hours": sample["sample_duration_hours"],
        "sample_decode_error_rows": repo_summary["decode_error_rows"],
        "sample_missing_audio_rows": repo_summary["missing_audio_rows"],
        "sample_samplers": repo_summary["samplerates"],
        "sample_channels": repo_summary["channels"],
        "sample_formats": repo_summary["formats"],
        "estimated_duration_hours": repo_summary["estimated_duration_hours"],
        "estimated_locally_fresh_after_text_overlap_hours": repo_summary["estimated_locally_fresh_after_text_overlap_hours"],
        "sample_internal_dedupe_adjusted": dedupe,
        "k2_full_materialization": k2_materialization,
        "k2_full_internal_dedupe": k2_full_dedupe,
        "k2_cross_corpus_pcm_dedupe": k2_cross_pcm,
        "k2_audio_quality": k2_audio_quality,
        "listening_pack": listening_pack,
        "listening_labels": listening_labels,
        "qc_risk_pack": qc_risk_pack,
        "qc_risk_labels": qc_risk_labels,
        "effective_candidate_hours": round(effective_candidate_hours, 6),
        "effective_candidate_basis": "k2_full_internal_dedupe" if full_internal_dedupe_measured else "sample_text_audio_dedupe_estimate",
        "status": status,
        "counted_clean_hours": 0.0,
        "blocking_gates": blocking_gates,
        "counting_rule": "This candidate remains 0 counted. Machine materialization/dedupe can close only machine gates; license/source provenance, listening, and packaging remain required before clean-base use.",
        "known_holes": known_holes,
        "source_artifacts": {
            "sample_json": str(args.sample_json),
            "sample_tsv": str(args.sample_tsv),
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
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
