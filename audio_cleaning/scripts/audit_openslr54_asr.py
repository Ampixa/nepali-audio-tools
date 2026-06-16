#!/usr/bin/env python3
"""Audit OpenSLR 54 Nepali ASR manifest and duration proxy evidence."""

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
DEFAULT_SOURCE_URL = "https://www.openslr.org/54/"
DEFAULT_MANIFEST = CATALOG / "openslr54_asr_audit_20260613" / "utt_spk_text.tsv"
DEFAULT_K2_MANIFEST_SUMMARY = CATALOG / "openslr54_asr_audit_20260613" / "k2_manifest_summary.json"
DEFAULT_PRIVATE_FILES = CATALOG / "hf_visible_20260613" / "voidash__nepali-asr-staging_files.txt"
DEFAULT_PUBLIC_HF_DURATION = CATALOG / "public_hf_openslr_metadata_duration_audit_20260613.json"
DEFAULT_HF_PROXY_ALIGNMENT = CATALOG / "openslr54_asr_audit_20260613" / "hf_proxy_alignment.json"
DEFAULT_OUT_JSON = CATALOG / "openslr54_asr_audit_20260613" / "summary.json"
DEFAULT_OUT_TSV = CATALOG / "openslr54_asr_audit_20260613" / "summary.tsv"
AUDIO_EXTS = {".wav", ".flac", ".mp3", ".m4a", ".ogg", ".opus"}


def fetch_text(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "clean-audio-audit/1.0"})
    with urllib.request.urlopen(req, timeout=30) as response:
        return response.read().decode("utf-8", "replace")


def clean_html(value: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", value))).strip()


def page_field(pattern: str, page: str, label: str) -> str:
    match = re.search(pattern, page, flags=re.IGNORECASE | re.DOTALL)
    if not match:
        raise ValueError(f"Could not parse {label} from OpenSLR 54 page.")
    return clean_html(match.group(1))


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def private_audio_stems(path: Path) -> set[str]:
    stems: set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        item = line.strip()
        if item and Path(item).suffix.lower() in AUDIO_EXTS:
            stems.add(Path(item).stem)
    return stems


def read_manifest(path: Path) -> tuple[list[dict[str, str]], list[str]]:
    rows: list[dict[str, str]] = []
    sample: list[str] = []
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.reader(f, delimiter="\t")
        for parts in reader:
            if not parts:
                continue
            row = {
                "utterance_id": parts[0] if len(parts) > 0 else "",
                "speaker_id": parts[1] if len(parts) > 1 else "",
                "transcript": parts[2] if len(parts) > 2 else "",
            }
            rows.append(row)
            if len(sample) < 5:
                sample.append("\t".join(parts[:3]))
    return rows, sample


def duration_proxy(public_hf_duration: dict[str, Any]) -> dict[str, Any]:
    for row in public_hf_duration.get("rows", []):
        if row.get("repo_id") == "spktsagar/openslr-nepali-asr-cleaned" and row.get("file") == "data/utt_spk_text_orig.tsv":
            return row
    raise ValueError("Could not find spktsagar orig duration proxy in public HF duration audit.")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-url", default=DEFAULT_SOURCE_URL)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--k2-manifest-summary", type=Path, default=DEFAULT_K2_MANIFEST_SUMMARY)
    parser.add_argument("--private-files", type=Path, default=DEFAULT_PRIVATE_FILES)
    parser.add_argument("--public-hf-duration", type=Path, default=DEFAULT_PUBLIC_HF_DURATION)
    parser.add_argument("--hf-proxy-alignment", type=Path, default=DEFAULT_HF_PROXY_ALIGNMENT)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    page = fetch_text(args.source_url)
    titles = [clean_html(item) for item in re.findall(r"<h2[^>]*>(.*?)</h2>", page, flags=re.IGNORECASE | re.DOTALL)]
    title = next((item for item in titles if "Nepali ASR" in item), titles[-1] if titles else "")
    summary_text = page_field(r"<b>Summary:</b>(.*?)</p>", page, "summary")
    license_text = page_field(r"<b>License:</b>(.*?)</p>", page, "license")
    about_text = page_field(r'<div id="about">(.*?)</div>', page, "about text")
    links = re.findall(r'href="([^"]*resources/54/([^"]+))"[^>]*>\s*([^<]+)\s*</a>\s*\[([^\]]+)\]', page)
    zip_links = [
        {"url": href, "file": filename, "size_label": size}
        for href, filename, text, size in links
        if filename.startswith("asr_nepali_") and filename.endswith(".zip") and text.strip() == filename
    ]
    manifest_rows, manifest_sample = read_manifest(args.manifest)
    manifest_ids = {row["utterance_id"] for row in manifest_rows}
    speaker_ids = {row["speaker_id"] for row in manifest_rows}
    private_stems = private_audio_stems(args.private_files)
    private_overlap = sorted(manifest_ids & private_stems)
    proxy = duration_proxy(read_json(args.public_hf_duration))
    hf_proxy_alignment = read_json(args.hf_proxy_alignment) if args.hf_proxy_alignment.exists() else {}
    k2_manifest_summary = read_json(args.k2_manifest_summary)
    row = {
        "source": "OpenSLR_54_large_nepali_asr",
        "source_url": args.source_url,
        "class": "public_asr_corpus",
        "status": "candidate_asr_needs_license_compat_audio_dedupe_listening_packaging",
        "counted_clean_hours": 0.0,
        "title": title,
        "summary": summary_text,
        "license": license_text,
        "manifest_rows": len(manifest_rows),
        "unique_utterance_ids": len(manifest_ids),
        "unique_speaker_ids": len(speaker_ids),
        "private_staging_stem_overlap": len(private_overlap),
        "private_staging_stem_overlap_sample": private_overlap[:20],
        "duration_hours_proxy": proxy["duration_hours"],
        "duration_proxy_method": "spktsagar_hf_orig_num_frames_as_16khz_sample_count",
        "duration_proxy_rows": proxy["rows"],
        "duration_proxy_alignment": "exact_official_manifest_id_speaker_text_match"
        if hf_proxy_alignment.get("orig_proxy_aligned")
        else "not_proven",
        "duration_proxy_alignment_artifact": str(args.hf_proxy_alignment),
        "duration_proxy_alignment_rows": (
            hf_proxy_alignment.get("rows", [{}])[0].get("shared_ids", 0) if hf_proxy_alignment.get("rows") else 0
        ),
        "clean_metadata_duration_hours": (
            hf_proxy_alignment.get("rows", [{}, {}])[1].get("duration_hours_from_num_frames_16khz", "")
            if len(hf_proxy_alignment.get("rows", [])) > 1
            else ""
        ),
        "official_audio_zip_count": len(zip_links),
        "official_audio_zip_size_labels": ",".join(item["size_label"] for item in zip_links),
        "official_manifest_path": str(args.manifest),
        "k2_manifest_summary": str(args.k2_manifest_summary),
        "remote_k2_root": k2_manifest_summary["root"],
        "manifest_sample": manifest_sample,
        "evidence": about_text,
        "next_action": "Large ASR candidate, but do not count until CC BY-SA compatibility, full audio duration/audit or accepted proxy policy, dedupe against accepted ledgers, random listening, and packaging pass.",
    }
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_url": args.source_url,
        "source_manifest": str(args.manifest),
        "source_k2_manifest_summary": str(args.k2_manifest_summary),
        "source_hf_proxy_alignment": str(args.hf_proxy_alignment),
        "rows": [row],
        "candidate_asr_hours_proxy": row["duration_hours_proxy"],
        "counted_clean_hours": 0.0,
        "counting_rule": "OpenSLR 54 is public ASR source evidence. Count 0 clean hours until license compatibility, full dedupe, random listening, and final clean-base packaging pass. Duration is an aligned HF mirror metadata proxy, not direct official WAV-header duration.",
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        fieldnames = [
            "source",
            "class",
            "duration_hours_proxy",
            "duration_proxy_alignment",
            "duration_proxy_alignment_rows",
            "clean_metadata_duration_hours",
            "manifest_rows",
            "unique_speaker_ids",
            "private_staging_stem_overlap",
            "official_audio_zip_count",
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
