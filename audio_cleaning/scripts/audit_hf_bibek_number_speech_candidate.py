#!/usr/bin/env python3
"""Summarize sampled gates for Bibek1129/nepali-number-speech-to-text."""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
from huggingface_hub import HfApi, HfFileSystem


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_TOKEN_FILE = Path.home() / ".fmw"
DEFAULT_REPO = "Bibek1129/nepali-number-speech-to-text"
DEFAULT_SAMPLE_JSON = CATALOG / "hf_bibek_nepali_number_speech_sample_audit_20260614.json"
DEFAULT_SAMPLE_TSV = CATALOG / "hf_bibek_nepali_number_speech_sample_rows_20260614.tsv"
DEFAULT_OUT_JSON = CATALOG / "hf_bibek_nepali_number_speech_candidate_audit_20260614.json"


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
    return {
        "named_upstream_source": bool(re.search(r"https?://|openslr|common voice|youtube|podcast|mozilla|ai4bharat", body, re.I)),
        "attribution_detail": bool(re.search(r"attribution|citation|cite|credit", body, re.I)),
        "consent_or_rights_detail": bool(re.search(r"consent|permission|rights|release", body, re.I)),
        "non_metadata_body": bool(body.strip()),
    }


def is_numeric_transcript(value: str) -> bool:
    text = re.sub(r"\s+", "", value or "")
    return bool(text) and bool(re.fullmatch(r"[0-9०-९,.\-]+", text))


def full_transcript_stats(repo: str, token: str) -> dict[str, Any]:
    fs = HfFileSystem(token=token)
    transcripts: Counter[str] = Counter()
    file_augmented = 0
    file_rows = 0
    with fs.open(f"datasets/{repo}/data/train-00000-of-00001.parquet", "rb") as f:
        parquet = pq.ParquetFile(f)
        for row_group in range(parquet.metadata.num_row_groups):
            table = parquet.read_row_group(row_group, columns=["transcript", "file_name"])
            for row in table.to_pylist():
                transcript = str(row.get("transcript") or "")
                transcripts[transcript] += 1
                file_name = str(row.get("file_name") or "")
                file_rows += 1
                if "augmented" in file_name:
                    file_augmented += 1
    numeric_rows = sum(count for text, count in transcripts.items() if is_numeric_transcript(text))
    return {
        "rows": file_rows,
        "unique_transcripts": len(transcripts),
        "numeric_transcript_rows": numeric_rows,
        "numeric_transcript_row_pct": round((numeric_rows / file_rows) * 100.0, 6) if file_rows else 0.0,
        "augmented_filename_rows": file_augmented,
        "augmented_filename_row_pct": round((file_augmented / file_rows) * 100.0, 6) if file_rows else 0.0,
        "top_transcripts": [
            {"transcript": text, "rows": count}
            for text, count in transcripts.most_common(20)
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--token-file", type=Path, default=DEFAULT_TOKEN_FILE)
    parser.add_argument("--repo", default=DEFAULT_REPO)
    parser.add_argument("--sample-json", type=Path, default=DEFAULT_SAMPLE_JSON)
    parser.add_argument("--sample-tsv", type=Path, default=DEFAULT_SAMPLE_TSV)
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
    transcript_stats = full_transcript_stats(args.repo, token)
    duplicate_surplus_rows = len(rows) - len({row.get("audio_sha1", "") for row in rows})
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
        "license_policy_status": "policy_review_required_license_tag" if (card_license or tag_license) == "apache-2.0" else "missing_or_unclassified",
        "source_signals": source_signals(readme),
        "source_provenance_status": "upstream_source_incomplete",
        "domain_status": "narrow_numeric_speech_not_general_tts_base",
        "metadata_rows": repo_summary["metadata_rows"],
        "metadata_row_groups": repo_summary["metadata_row_groups"],
        "parquet_files": repo_summary["parquet_files"],
        "parquet_bytes": repo_summary["parquet_bytes"],
        "sample_status": sample["status"],
        "sample_rows": repo_summary["sample_rows"],
        "sample_duration_hours": repo_summary["sample_duration_hours"],
        "sample_decode_error_rows": repo_summary["decode_error_rows"],
        "sample_missing_audio_rows": repo_summary["missing_audio_rows"],
        "sample_unique_audio_sha1": repo_summary["sample_unique_audio_sha1"],
        "sample_duplicate_surplus_rows": duplicate_surplus_rows,
        "estimated_duration_hours": repo_summary["estimated_duration_hours"],
        "estimated_locally_fresh_after_text_overlap_hours": repo_summary["estimated_locally_fresh_after_text_overlap_hours"],
        "transcript_stats": transcript_stats,
        "status": "sample_candidate_narrow_domain_policy_review_required",
        "counted_clean_hours": 0.0,
        "blocking_gates": ["domain_policy", "license_policy", "source_provenance", "full_materialization", "cross_corpus_dedupe", "human_listening", "packaging"],
        "counting_rule": "This candidate remains 0 counted. It may be useful only as narrow numeric speech, not as broad clean TTS-base hours, unless domain policy explicitly accepts it.",
        "known_holes": [
            "Transcripts are numeric strings; this is not a broad phonetic/text-domain TTS-base source.",
            "Apache-2.0 may describe the HF dataset repo/card rather than upstream audio rights; policy review is required.",
            "README has no named upstream source, attribution chain, consent, or rights detail.",
            "No full materialization, cross-corpus PCM dedupe, random listening, or packaging has been done.",
        ],
        "source_artifacts": {
            "sample_json": str(args.sample_json),
            "sample_tsv": str(args.sample_tsv),
        },
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
