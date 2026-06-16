#!/usr/bin/env python3
"""Audit whether Sushant audio is already uploaded/accounted."""

from __future__ import annotations

import argparse
import csv
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from huggingface_hub import HfApi


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_TOKEN_FILE = Path.home() / ".fmw"
DEFAULT_RELEASE = CATALOG / "hf_manifests" / "clean" / "releases" / "nepali_asr_clean_accepted_20260511.json"
DEFAULT_ACCEPTED_AUDIT = CATALOG / "hf_accepted_asr_release_audit_20260613.json"
DEFAULT_PROMOTION = CATALOG / "hf_manifests" / "clean" / "v1" / "sushant_vad_source_reviewed_le30_v1" / "promotion_summary.json"
DEFAULT_HF_VISIBLE = CATALOG / "hf_visible_20260613" / "summary.json"
DEFAULT_OUT_JSON = CATALOG / "sushant_accounting_audit_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "sushant_accounting_audit_20260614.tsv"

SEARCH_QUERIES = [
    "sushant",
    "sushant nepali",
    "sushant audio",
    "sushant speech",
    "subedisushant",
    "Sushant Pradhan",
]


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def read_token(path: Path) -> str | None:
    explicit = os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN")
    if explicit:
        return explicit.strip()
    if not path.exists():
        return None
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("HF_TOKEN="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return None


def matching_dataset(rows: list[dict[str, Any]], needle: str) -> dict[str, Any] | None:
    needle = needle.lower()
    for row in rows:
        if needle in str(row.get("name", "")).lower() or needle in str(row.get("hf_prefix", "")).lower():
            return row
    return None


def clean_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple, set)):
        return ",".join(str(item) for item in value)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def write_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = [
        "item",
        "status",
        "rows",
        "hours",
        "counted_clean_hours",
        "additive_clean_hours",
        "evidence",
        "note",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: clean_cell(row.get(field)) for field in fields})


def hf_search(token: str | None) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    if not token:
        return [], [{"query": "*", "error": "missing_token"}]
    api = HfApi(token=token)
    seen: dict[str, Any] = {}
    matched: dict[str, list[str]] = {}
    errors: list[dict[str, str]] = []
    for query in SEARCH_QUERIES:
        try:
            for dataset in api.list_datasets(search=query, limit=30, token=token):
                seen[dataset.id] = dataset
                matched.setdefault(dataset.id, []).append(query)
        except Exception as exc:  # noqa: BLE001
            errors.append({"query": query, "error": f"{type(exc).__name__}: {str(exc).splitlines()[0]}"})

    rows: list[dict[str, Any]] = []
    for repo_id, dataset in sorted(seen.items()):
        tags = list(dataset.tags or [])
        text = " ".join([repo_id, *tags]).lower()
        is_nepali_audio = "nepali" in text and ("audio" in text or "speech" in text or "asr" in text or "tts" in text)
        rows.append(
            {
                "repo_id": repo_id,
                "private": bool(getattr(dataset, "private", False)),
                "gated": getattr(dataset, "gated", ""),
                "downloads": getattr(dataset, "downloads", ""),
                "tags": tags,
                "matched_queries": matched.get(repo_id, []),
                "nepali_audio_signal": is_nepali_audio,
            }
        )
    return rows, errors


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--token-file", type=Path, default=DEFAULT_TOKEN_FILE)
    parser.add_argument("--release", type=Path, default=DEFAULT_RELEASE)
    parser.add_argument("--accepted-audit", type=Path, default=DEFAULT_ACCEPTED_AUDIT)
    parser.add_argument("--promotion", type=Path, default=DEFAULT_PROMOTION)
    parser.add_argument("--hf-visible", type=Path, default=DEFAULT_HF_VISIBLE)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    release = read_json(args.release)
    accepted_audit = read_json(args.accepted_audit)
    promotion = read_json(args.promotion)
    hf_visible = read_json(args.hf_visible)
    release_row = matching_dataset(release.get("datasets", []), "sushant")
    accepted_row = matching_dataset(accepted_audit.get("datasets", []), "sushant")

    token = read_token(args.token_file)
    search_rows, search_errors = hf_search(token)
    nepali_audio_search_rows = [row for row in search_rows if row["nepali_audio_signal"]]

    rows = [
        {
            "item": "sushant_vad_source_reviewed_le30_v1",
            "status": "uploaded_and_accepted_in_asr_base" if release_row and accepted_row else "missing_or_unverified",
            "rows": accepted_row.get("rows") if accepted_row else "",
            "hours": accepted_row.get("hours") if accepted_row else "",
            "counted_clean_hours": accepted_row.get("hours") if accepted_row else 0.0,
            "additive_clean_hours": 0.0,
            "evidence": str(args.accepted_audit),
            "note": "Already included in accepted ASR base; not additive to current gap or TTS silver.",
        },
        {
            "item": "sushant_promotion_summary",
            "status": "promotion_summary_present",
            "rows": promotion.get("accepted_rows", ""),
            "hours": accepted_row.get("hours") if accepted_row else "",
            "counted_clean_hours": 0.0,
            "additive_clean_hours": 0.0,
            "evidence": str(args.promotion),
            "note": promotion.get("calibration_note", ""),
        },
        {
            "item": "hf_sushant_search",
            "status": "no_separate_nepali_audio_repo_found" if not nepali_audio_search_rows else "separate_nepali_audio_signal_found",
            "rows": len(search_rows),
            "hours": "",
            "counted_clean_hours": 0.0,
            "additive_clean_hours": 0.0,
            "evidence": ",".join(SEARCH_QUERIES),
            "note": "Token-authenticated dataset search results with public/private visibility available to this token.",
        },
    ]

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "token_source": str(args.token_file),
        "token_present": bool(token),
        "release_dataset": release_row,
        "accepted_audit_dataset": accepted_row,
        "promotion_summary": {
            "accepted_rows": promotion.get("accepted_rows"),
            "rejected_rows": promotion.get("rejected_rows"),
            "source": promotion.get("source"),
            "source_asr_key": promotion.get("source_asr_key"),
            "calibration_note": promotion.get("calibration_note"),
            "output": promotion.get("output"),
        },
        "hf_visible_username": hf_visible.get("username"),
        "hf_visible_audio_candidate_repos": hf_visible.get("audio_candidate_repos", []),
        "search_queries": SEARCH_QUERIES,
        "search_result_rows": len(search_rows),
        "search_nepali_audio_signal_rows": len(nepali_audio_search_rows),
        "search_nepali_audio_signal_repos": nepali_audio_search_rows,
        "search_errors": search_errors,
        "counted_clean_hours": accepted_row.get("hours", 0.0) if accepted_row else 0.0,
        "additive_clean_hours": 0.0,
        "status": "sushant_uploaded_accepted_not_additive" if release_row and accepted_row else "sushant_accounting_unverified",
        "counting_rule": "Sushant is already counted inside the accepted ASR base. It contributes 0 new TTS-base/silver hours unless a separate current TTS handoff proves source/license, transcript suitability, dedupe, listening labels, and packaging.",
        "rows": rows,
        "out_tsv": str(args.out_tsv),
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, rows)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
