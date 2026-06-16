#!/usr/bin/env python3
"""Audit Mozilla Data Collective Common Voice Nepali release metadata."""

from __future__ import annotations

import argparse
import csv
import html
import json
import re
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_SOURCE_URL = "https://mozilladatacollective.com/datasets/cmn29l48i015so107ibwqdewu"
DEFAULT_OUT_JSON = CATALOG / "common_voice_nepali_audit_20260613.json"
DEFAULT_OUT_TSV = CATALOG / "common_voice_nepali_audit_20260613.tsv"


def fetch_text(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "clean-audio-audit/1.0"})
    with urllib.request.urlopen(req, timeout=30) as response:
        return response.read().decode("utf-8", "replace")


def extract_markdown(html_text: str) -> str:
    marker = "This datasheet is for cv-corpus-"
    marker_pos = html_text.find(marker)
    if marker_pos < 0:
        raise ValueError("Could not find Common Voice datasheet marker in page HTML.")
    start = html_text.rfind('"# ', 0, marker_pos)
    if start < 0:
        raise ValueError("Could not find markdown start before datasheet marker.")
    end = html_text.find('"])</script>', marker_pos)
    if end < 0:
        raise ValueError("Could not find markdown end after datasheet marker.")
    raw = html_text[start + 1 : end]
    raw = raw.encode("utf-8").decode("unicode_escape")
    return html.unescape(raw)


def first_match(pattern: str, text: str, label: str) -> re.Match[str]:
    match = re.search(pattern, text, flags=re.MULTILINE)
    if not match:
        raise ValueError(f"Could not parse {label}.")
    return match


def parse_datasheet(markdown: str) -> dict[str, Any]:
    header = first_match(
        r"This datasheet is for (?P<release>cv-corpus-[^ ]+) .*? for Nepali .*? "
        r"The dataset contains (?P<clips>[\d,]+) clips representing (?P<recorded>[0-9.]+) hours of recorded speech "
        r"\((?P<validated>[0-9.]+) hours validated\) from (?P<speakers>[\d,]+) speakers, recorded from a text corpus of (?P<sentences>[\d,]+) sentences\.",
        markdown,
        "headline counts",
    )
    buckets = first_match(
        r"The dataset contains (?P<validated_clips>[\d,]+) validated, (?P<invalidated_clips>[\d,]+) invalidated, "
        r"and (?P<unresolved_clips>[\d,]+) unresolved clips\. The average clip duration is (?P<avg_duration>[0-9.]+) seconds\.",
        markdown,
        "bucket counts",
    )
    splits = {
        name.lower(): int(value.replace(",", ""))
        for name, value in re.findall(r"\| (Train|Dev|Test) \| ([\d,]+) ", markdown)
    }
    validated_sentences = first_match(r"\*\*Validated sentences:\*\* (?P<count>[\d,]+)", markdown, "validated sentences")
    return {
        "release": header.group("release"),
        "locale": "ne-NP",
        "language": "Nepali",
        "clips": int(header.group("clips").replace(",", "")),
        "recorded_hours": float(header.group("recorded")),
        "validated_hours": float(header.group("validated")),
        "speakers": int(header.group("speakers").replace(",", "")),
        "sentences": int(header.group("sentences").replace(",", "")),
        "validated_clips": int(buckets.group("validated_clips").replace(",", "")),
        "invalidated_clips": int(buckets.group("invalidated_clips").replace(",", "")),
        "unresolved_clips": int(buckets.group("unresolved_clips").replace(",", "")),
        "average_clip_duration_seconds": float(buckets.group("avg_duration")),
        "train_clips": splits.get("train", 0),
        "dev_clips": splits.get("dev", 0),
        "test_clips": splits.get("test", 0),
        "validated_sentences": int(validated_sentences.group("count").replace(",", "")),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-url", default=DEFAULT_SOURCE_URL)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    page = fetch_text(args.source_url)
    markdown = extract_markdown(page)
    parsed = parse_datasheet(markdown)
    row = {
        "source": "Mozilla_Common_Voice_Nepali",
        "source_url": args.source_url,
        "class": "public_crowdsourced_asr",
        "status": "candidate_too_small_needs_manifest_dedupe_listening",
        "license": "CC0-1.0",
        "counted_clean_hours": 0.0,
        "next_action": "Download official metadata/audio only if needed, dedupe against accepted ASR/TTS ledgers, sample-listen, then package before counting.",
        **parsed,
    }
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_url": args.source_url,
        "rows": [row],
        "counted_clean_hours": 0.0,
        "candidate_validated_hours": parsed["validated_hours"],
        "candidate_recorded_hours": parsed["recorded_hours"],
        "counting_rule": "Common Voice Nepali counts 0 clean hours until official files are downloaded, deduped against accepted ledgers, sample-listened, and packaged. Validated hours are a candidate ceiling, not accepted clean hours.",
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        fieldnames = [
            "source",
            "release",
            "locale",
            "recorded_hours",
            "validated_hours",
            "clips",
            "validated_clips",
            "speakers",
            "license",
            "counted_clean_hours",
            "status",
            "source_url",
            "next_action",
        ]
        writer = csv.DictWriter(f, delimiter="\t", fieldnames=fieldnames)
        writer.writeheader()
        writer.writerow({key: row.get(key, "") for key in fieldnames})
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
