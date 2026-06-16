#!/usr/bin/env python3
"""Audit OpenSLR 43 Nepali human TTS metadata and k2-measured duration."""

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
DEFAULT_SOURCE_URL = "https://www.openslr.org/43/"
DEFAULT_K2_SUMMARY = CATALOG / "openslr43_tts_audit_20260613" / "k2_summary.json"
DEFAULT_LINE_INDEX = CATALOG / "openslr43_tts_audit_20260613" / "line_index.tsv"
DEFAULT_OUT_JSON = CATALOG / "openslr43_tts_audit_20260613" / "summary.json"
DEFAULT_OUT_TSV = CATALOG / "openslr43_tts_audit_20260613" / "summary.tsv"


def fetch_text(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "clean-audio-audit/1.0"})
    with urllib.request.urlopen(req, timeout=30) as response:
        return response.read().decode("utf-8", "replace")


def clean_html(value: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", value))).strip()


def page_field(pattern: str, page: str, label: str) -> str:
    match = re.search(pattern, page, flags=re.IGNORECASE | re.DOTALL)
    if not match:
        raise ValueError(f"Could not parse {label} from OpenSLR 43 page.")
    return clean_html(match.group(1))


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def count_manifest_rows(path: Path) -> tuple[int, list[str]]:
    rows = 0
    sample: list[str] = []
    with path.open("r", encoding="utf-8", newline="") as f:
        for line in f:
            line = line.rstrip("\n")
            if not line:
                continue
            rows += 1
            if len(sample) < 5:
                sample.append(line)
    return rows, sample


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-url", default=DEFAULT_SOURCE_URL)
    parser.add_argument("--k2-summary", type=Path, default=DEFAULT_K2_SUMMARY)
    parser.add_argument("--line-index", type=Path, default=DEFAULT_LINE_INDEX)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    page = fetch_text(args.source_url)
    titles = [clean_html(item) for item in re.findall(r"<h2[^>]*>(.*?)</h2>", page, flags=re.IGNORECASE | re.DOTALL)]
    title = next((item for item in titles if "TTS" in item or "Nepali" in item), titles[-1] if titles else "")
    if not title:
        raise ValueError("Could not parse resource title from OpenSLR 43 page.")
    summary_text = page_field(r"<b>Summary:</b>(.*?)</p>", page, "summary")
    license_text = page_field(r"<b>License:</b>(.*?)</p>", page, "license")
    about_text = page_field(r'<div id="about">(.*?)</div>', page, "about text")
    download_match = re.search(r'href="([^"]*ne_np_female\.zip)"[^>]*>\s*ne_np_female\.zip\s*</a>\s*\[([^\]]+)\]', page)
    if not download_match:
        raise ValueError("Could not parse ne_np_female.zip download link.")
    k2_summary = read_json(args.k2_summary)
    manifest_rows, manifest_sample = count_manifest_rows(args.line_index)

    row = {
        "source": "OpenSLR_43_high_quality_nepali_tts",
        "source_url": args.source_url,
        "class": "public_human_tts_corpus",
        "status": "candidate_tts_base_needs_license_compat_dedupe_listening_packaging",
        "counted_clean_hours": 0.0,
        "title": title,
        "summary": summary_text,
        "license": license_text,
        "download_url": download_match.group(1),
        "download_size_label": download_match.group(2),
        "zip_size_bytes": k2_summary["zip_size_bytes"],
        "wav_files": k2_summary["readable_wav_files"],
        "manifest_rows": manifest_rows,
        "duration_hours": k2_summary["duration_hours"],
        "duration_seconds": k2_summary["duration_seconds"],
        "sample_rate_counts": k2_summary["sample_rate_counts"],
        "channel_counts": k2_summary["channel_counts"],
        "sample_width_counts": k2_summary["sample_width_counts"],
        "min_duration_sec": k2_summary["min_duration_sec"],
        "max_duration_sec": k2_summary["max_duration_sec"],
        "mean_duration_sec": k2_summary["mean_duration_sec"],
        "remote_k2_zip_path": k2_summary["zip_path"],
        "local_line_index": str(args.line_index),
        "manifest_sample": manifest_sample,
        "evidence": about_text,
        "next_action": "Small but useful human TTS-base candidate; resolve CC BY-SA compatibility, dedupe stems/text against accepted ledgers, random-listen, then package before counting.",
    }
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_url": args.source_url,
        "source_k2_summary": str(args.k2_summary),
        "source_line_index": str(args.line_index),
        "rows": [row],
        "candidate_tts_base_hours": row["duration_hours"],
        "counted_clean_hours": 0.0,
        "counting_rule": "OpenSLR 43 is a public human TTS source candidate. Count 0 clean hours until license compatibility, dedupe, random listening, and final TTS-base packaging pass.",
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        fieldnames = [
            "source",
            "class",
            "duration_hours",
            "wav_files",
            "manifest_rows",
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
