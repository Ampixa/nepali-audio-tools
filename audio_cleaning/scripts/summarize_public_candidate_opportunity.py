#!/usr/bin/env python3
"""Summarize non-counted public clean-audio opportunity from audited leads."""

from __future__ import annotations

import argparse
import csv
import json
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_PUBLIC_LEADS = CATALOG / "public_audio_source_leads_20260613.tsv"
DEFAULT_OUT_JSON = CATALOG / "public_candidate_opportunity_20260613.json"
DEFAULT_OUT_TSV = CATALOG / "public_candidate_opportunity_20260613.tsv"

HOUR_RE = re.compile(r"(?:~)?([0-9]+(?:\.[0-9]+)?)h")


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def estimate_hours(value: str) -> tuple[float, str]:
    text = value or ""
    match = HOUR_RE.search(text)
    if not match:
        return 0.0, "no_hour_estimate"
    method = "direct_or_proxy_hour_string"
    if "exact_duration_column" in text:
        method = "exact_duration_column"
    elif "aligned_proxy" in text:
        method = "aligned_proxy_hours"
    elif "proxy" in text:
        method = "proxy_hours"
    elif "est_from_sample_stats" in text or text.startswith("~"):
        method = "estimated_from_metadata_sample_stats"
    elif "validated" in text:
        method = "validated_hours"
    elif "k2_wav_header" in text:
        method = "k2_wav_header_audited_hours"
    elif "if_" in text:
        method = "rough_if_assumption"
    return float(match.group(1)), method


def row_kind(row: dict[str, str]) -> str:
    klass = row.get("class", "")
    if "tts" in klass:
        return "tts_candidate"
    if "asr" in klass or "crowdsourced" in klass:
        return "asr_candidate"
    return "other_candidate"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--public-leads", type=Path, default=DEFAULT_PUBLIC_LEADS)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    source_rows = read_tsv(args.public_leads)
    rows: list[dict[str, Any]] = []
    totals = defaultdict(float)
    for row in source_rows:
        status = row.get("status", "")
        klass = row.get("class", "")
        if not (status.startswith("candidate") or klass in {"public_asr_corpus", "public_human_tts_corpus"}):
            continue
        hours, method = estimate_hours(row.get("hours_or_size", ""))
        item = {
            "source": row["source"],
            "class": klass,
            "kind": row_kind(row),
            "status": status,
            "opportunity_hours": round(hours, 6),
            "estimate_method": method,
            "counted_clean_hours": float(row.get("counted_clean_hours") or 0.0),
            "hours_or_size": row.get("hours_or_size", ""),
            "source_url": row.get("source_url", ""),
            "next_action": row.get("next_action", ""),
        }
        rows.append(item)
        if hours:
            totals[item["kind"]] += hours

    rows.sort(key=lambda r: (-float(r["opportunity_hours"]), r["source"]))
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_tsv": str(args.public_leads),
        "candidate_rows": len(rows),
        "counted_clean_hours": round(sum(float(row["counted_clean_hours"]) for row in rows), 6),
        "estimated_public_opportunity_hours_nonadditive": round(sum(float(row["opportunity_hours"]) for row in rows), 6),
        "estimated_public_tts_opportunity_hours_nonadditive": round(totals["tts_candidate"], 6),
        "estimated_public_asr_opportunity_hours_nonadditive": round(totals["asr_candidate"], 6),
        "rows": rows,
        "counting_rule": "Opportunity hours are non-counted ceilings or estimates from public metadata/proxies. They are not additive with accepted ASR/TTS silver and remain 0 clean hours until license/access, full duration audit, dedupe, listening, and packaging pass.",
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        fields = [
            "source",
            "class",
            "kind",
            "status",
            "opportunity_hours",
            "estimate_method",
            "counted_clean_hours",
            "hours_or_size",
            "source_url",
            "next_action",
        ]
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
