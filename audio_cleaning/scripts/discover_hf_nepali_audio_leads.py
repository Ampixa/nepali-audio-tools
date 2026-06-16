#!/usr/bin/env python3
"""Discover token-visible/public HF Nepali audio leads without counting hours."""

from __future__ import annotations

import argparse
import csv
import json
import os
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from huggingface_hub import HfApi


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_TOKEN_FILE = Path.home() / ".fmw"
DEFAULT_OUT_JSON = CATALOG / "hf_nepali_audio_leads_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "hf_nepali_audio_leads_20260614.tsv"

QUERIES = [
    "nepali audio",
    "nepali speech",
    "nepali asr",
    "nepali tts",
    "ne speech",
    "openslr nepali",
    "indicvoices nepali",
    "rasa nepali",
]

AUDIO_TAGS = {"modality:audio", "format:audiofolder"}
PARQUET_TAGS = {"format:parquet", "format:optimized-parquet"}


def read_token(path: Path) -> str:
    explicit = os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN")
    if explicit:
        return explicit.strip()
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("HF_TOKEN="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit(f"Could not find HF_TOKEN= in {path}")


def clean_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple, set)):
        return ",".join(str(item) for item in value)
    return str(value)


def write_tsv(path: Path, rows: list[dict[str, Any]], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: clean_cell(row.get(field)) for field in fields})


def classify(repo_id: str, tags: list[str], downloads: int | None) -> tuple[str, str, int]:
    text = " ".join([repo_id, *tags]).lower()
    tag_set = set(tags)
    if repo_id == "voidash/nepali-asr-staging":
        return (
            "private_existing_accepted_source",
            "Already represented by the accepted ASR base and local release marker; not additive.",
            90,
        )
    if repo_id == "ampixa/neptts-bench":
        return ("benchmark_or_eval_audio_not_training", "Benchmark/evaluation audio, not a clean human training pool.", 20)
    if "openslr43" in text or "slr43" in text or "openslr_43" in text:
        return (
            "openslr43_derivative_or_repackage",
            "Likely OpenSLR43 derivative; dedupe/license before any small TTS-base use.",
            35,
        )
    if "openslr54" in text or "slr54" in text or "openslr_54" in text:
        return (
            "openslr54_derivative_or_repackage",
            "Likely OpenSLR54 derivative; accepted ASR already includes slr54_gold_v1 unless fresh non-overlap is proven.",
            30,
        )
    if "common_voice" in text or "common-voice" in text:
        return (
            "common_voice_derivative_or_repackage",
            "Likely Common Voice derivative; use only after Common Voice/license/dedupe/listening gates.",
            45,
        )
    if "podcast" in text:
        return (
            "podcast_audio_candidate",
            "Podcast-derived audio lead; needs source/license proof, dedupe against current YouTube/k2, listening, and packaging.",
            80,
        )
    if "call-center" in text or "call_center" in text or "call center" in text:
        return (
            "call_center_audio_candidate",
            "Conversational speech lead; gated/sample-sized unless full access and license are verified.",
            55,
        )
    if "indicvoices" in text:
        return (
            "known_indicvoices_candidate",
            "Already tracked through the dedicated IndicVoices-R materialization/dedupe/listening artifacts.",
            75,
        )
    if "rasa" in text and "ai4bharat" in text:
        return ("known_rasa_candidate", "Already tracked as gated Rasa metadata/access candidate.", 50)
    if AUDIO_TAGS & tag_set and PARQUET_TAGS & tag_set:
        priority = 65 if (downloads or 0) >= 20 else 55
        return (
            "hf_audio_parquet_candidate",
            "Audio+text Parquet lead; needs schema/duration audit, license, exact dedupe, listening, and packaging.",
            priority,
        )
    if AUDIO_TAGS & tag_set:
        return (
            "hf_audiofolder_candidate",
            "Audiofolder lead; needs file/duration audit, license, exact dedupe, listening, and packaging.",
            50,
        )
    return ("weak_or_metadata_only_lead", "Weak audio signal from search only; inspect only after stronger leads.", 10)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--token-file", type=Path, default=DEFAULT_TOKEN_FILE)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    parser.add_argument("--limit-per-query", type=int, default=20)
    args = parser.parse_args()

    token = read_token(args.token_file)
    api = HfApi(token=token)
    seen: dict[str, Any] = {}
    matched_queries: dict[str, list[str]] = {}
    errors: list[dict[str, str]] = []
    for query in QUERIES:
        try:
            for dataset in api.list_datasets(search=query, limit=args.limit_per_query, token=token):
                seen[dataset.id] = dataset
                matched_queries.setdefault(dataset.id, []).append(query)
        except Exception as exc:  # noqa: BLE001
            errors.append({"query": query, "error": f"{type(exc).__name__}: {exc}"})

    rows: list[dict[str, Any]] = []
    for repo_id, dataset in sorted(seen.items()):
        tags = list(dataset.tags or [])
        classification, next_action, priority = classify(repo_id, tags, getattr(dataset, "downloads", 0) or 0)
        rows.append(
            {
                "repo_id": repo_id,
                "private": bool(getattr(dataset, "private", False)),
                "gated": getattr(dataset, "gated", ""),
                "downloads": getattr(dataset, "downloads", ""),
                "likes": getattr(dataset, "likes", ""),
                "tags": tags,
                "matched_queries": matched_queries.get(repo_id, []),
                "classification": classification,
                "triage_priority": priority,
                "counted_clean_hours": 0.0,
                "next_action": next_action,
            }
        )
    rows.sort(key=lambda row: (-int(row["triage_priority"]), str(row["repo_id"]).lower()))

    fields = [
        "repo_id",
        "private",
        "gated",
        "downloads",
        "likes",
        "tags",
        "matched_queries",
        "classification",
        "triage_priority",
        "counted_clean_hours",
        "next_action",
    ]
    write_tsv(args.out_tsv, rows, fields)
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "token_source": str(args.token_file),
        "token_present": bool(token),
        "queries": QUERIES,
        "lead_rows": len(rows),
        "counted_clean_hours": 0.0,
        "classification_counts": dict(Counter(row["classification"] for row in rows)),
        "top_priority_rows": rows[:20],
        "out_tsv": str(args.out_tsv),
        "errors": errors,
        "counting_rule": "HF Nepali audio leads count 0 clean hours until license/access, schema/duration audit, exact dedupe against private HF/k2/public ledgers, random listening, and packaging pass.",
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
