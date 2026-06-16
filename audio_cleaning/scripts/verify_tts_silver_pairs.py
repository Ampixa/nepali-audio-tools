#!/usr/bin/env python3
"""Post-audit verifier for Nepali TTS silver audio-text pair manifests."""

from __future__ import annotations

import argparse
import csv
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any


DEVANAGARI_START = "\u0900"
DEVANAGARI_END = "\u097f"


def iter_jsonl(path: Path):
    with path.open("r", encoding="utf-8") as f:
        for line_no, line in enumerate(f, 1):
            line = line.strip()
            if line:
                yield line_no, json.loads(line)


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8") as w:
        for row in rows:
            w.write(json.dumps(row, ensure_ascii=False) + "\n")


def duration(row: dict[str, Any]) -> float:
    for key in ("duration_sec", "duration", "audio_duration"):
        value = row.get(key)
        if value not in (None, ""):
            return float(value)
    start = row.get("segment_start_sec", row.get("start"))
    end = row.get("segment_end_sec", row.get("end"))
    if start not in (None, "") and end not in (None, ""):
        return max(0.0, float(end) - float(start))
    return 0.0


def text_of(row: dict[str, Any]) -> str:
    return str(row.get("text") or row.get("reference_text") or row.get("source_reference_text_raw") or "")


def norm_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"\s+", " ", text).strip().lower()
    return text


def bad_script_chars(text: str) -> str:
    bad: list[str] = []
    for ch in text:
        if not ch.isalpha():
            continue
        if "A" <= ch <= "Z" or "a" <= ch <= "z":
            continue
        if DEVANAGARI_START <= ch <= DEVANAGARI_END:
            continue
        if ch not in bad:
            bad.append(ch)
    return "".join(bad)


def row_keys(row: dict[str, Any]) -> set[tuple[Any, ...]]:
    keys: set[tuple[Any, ...]] = set()
    row_id = row.get("id")
    if row_id:
        keys.add(("id", str(row_id)))
    video_id = row.get("video_id")
    start = row.get("segment_start_sec", row.get("start"))
    end = row.get("segment_end_sec", row.get("end"))
    if video_id and start not in (None, "") and end not in (None, ""):
        keys.add(("video_time", str(video_id), round(float(start), 3), round(float(end), 3)))
        keys.add(("video_text", str(video_id), norm_text(text_of(row))))
    audio_path = row.get("audio_path") or row.get("audio_filepath")
    if audio_path:
        keys.add(("audio_path", str(audio_path)))
    return keys


def read_ledger_manifest_paths(paths: list[Path]) -> list[Path]:
    manifests: list[Path] = []
    for ledger in paths:
        with ledger.open("r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f, delimiter="\t")
            for row in reader:
                path = row.get("path")
                if path:
                    manifests.append(Path(path))
    return manifests


def build_existing_index(paths: list[Path]) -> tuple[dict[tuple[Any, ...], tuple[str, str]], dict[str, Any]]:
    index: dict[tuple[Any, ...], tuple[str, str]] = {}
    stats: dict[str, Any] = {
        "manifest_count": len(paths),
        "missing_manifests": [],
        "rows_scanned": 0,
        "hours_scanned": 0.0,
    }
    for manifest in paths:
        if not manifest.exists():
            stats["missing_manifests"].append(str(manifest))
            continue
        lane = manifest.parent.name
        for _, row in iter_jsonl(manifest):
            stats["rows_scanned"] += 1
            stats["hours_scanned"] += duration(row) / 3600.0
            row_id = str(row.get("id") or "")
            for key in row_keys(row):
                index.setdefault(key, (str(manifest), row_id))
    stats["hours_scanned"] = round(stats["hours_scanned"], 6)
    return index, stats


def source_proof(rows: list[dict[str, Any]], allowed_caption_langs: set[str], require_ne_orig_path: bool) -> dict[str, Any]:
    caption_langs = Counter(str(row.get("caption_lang") or "") for row in rows)
    caption_kinds = Counter(str(row.get("caption_kind") or "") for row in rows)
    bad_count = 0
    bad_examples = []
    for idx, row in enumerate(rows, 1):
        caption_lang = str(row.get("caption_lang") or "")
        caption_path = str(row.get("caption_path") or "")
        source_url = str(row.get("source_url") or "")
        bad = caption_lang not in allowed_caption_langs or "tlang=ne" in caption_path or "tlang=ne" in source_url
        if require_ne_orig_path and ".ne-orig." not in caption_path:
            bad = True
        if bad:
            bad_count += 1
            if len(bad_examples) < 25:
                bad_examples.append(
                    {
                        "row_index": idx,
                        "id": row.get("id"),
                        "caption_lang": caption_lang,
                        "caption_kind": row.get("caption_kind"),
                        "caption_path": caption_path,
                        "source_url": source_url,
                    }
                )
    return {
        "rows": len(rows),
        "caption_lang_counts": dict(caption_langs),
        "caption_kind_counts": dict(caption_kinds),
        "allowed_caption_langs": sorted(allowed_caption_langs),
        "require_ne_orig_path": require_ne_orig_path,
        "bad_caption_source_rows": bad_count,
        "bad_examples": bad_examples,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", required=True, help="Promoted/audited keep manifest JSONL.")
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--existing-ledger", action="append", default=[], help="TSV with a path column of prior JSONL manifests.")
    parser.add_argument("--prior-manifest", action="append", default=[], help="Additional prior manifest JSONL for dedupe.")
    parser.add_argument("--allowed-caption-lang", action="append", default=["ne-orig"])
    parser.add_argument("--require-ne-orig-path", action="store_true", help="Require caption_path to contain .ne-orig. in addition to allowed caption_lang and no tlang=ne.")
    args = parser.parse_args()

    manifest = Path(args.manifest)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    rows = [row for _, row in iter_jsonl(manifest)]
    source_summary = source_proof(rows, set(args.allowed_caption_lang), args.require_ne_orig_path)

    text_clean: list[dict[str, Any]] = []
    text_rejects: list[dict[str, Any]] = []
    for line_no, row in iter_jsonl(manifest):
        bad = bad_script_chars(text_of(row))
        if bad:
            reject = dict(row)
            reject["_text_script_reject"] = {"line_no": line_no, "bad_chars": bad}
            text_rejects.append(reject)
        else:
            text_clean.append(row)

    ledger_paths = [Path(p) for p in args.existing_ledger]
    prior_paths = read_ledger_manifest_paths(ledger_paths) + [Path(p) for p in args.prior_manifest]
    existing_index, existing_stats = build_existing_index(prior_paths)

    deduped: list[dict[str, Any]] = []
    overlaps: list[dict[str, Any]] = []
    overlap_by_manifest: Counter[str] = Counter()
    for row in text_clean:
        hit = None
        for key in row_keys(row):
            if key in existing_index:
                hit = existing_index[key]
                break
        if hit:
            overlap = dict(row)
            overlap["_dedupe_hit"] = {"manifest": hit[0], "id": hit[1]}
            overlaps.append(overlap)
            overlap_by_manifest[hit[0]] += 1
        else:
            deduped.append(row)

    text_clean_manifest = out_dir / "manifest_keep_text_clean.jsonl"
    text_reject_manifest = out_dir / "manifest_text_script_reject.jsonl"
    deduped_manifest = out_dir / "manifest_keep_text_clean_dedup_existing.jsonl"
    overlap_manifest = out_dir / "manifest_keep_text_clean_existing_overlap.jsonl"
    write_jsonl(text_clean_manifest, text_clean)
    write_jsonl(text_reject_manifest, text_rejects)
    write_jsonl(deduped_manifest, deduped)
    write_jsonl(overlap_manifest, overlaps)

    text_summary = {
        "input_manifest": str(manifest),
        "output_manifest": str(text_clean_manifest),
        "reject_manifest": str(text_reject_manifest),
        "rule": "reject rows containing Unicode letters outside Devanagari and ASCII Latin after promotion/audit",
        "input_rows": len(rows),
        "input_hours": round(sum(duration(row) for row in rows) / 3600.0, 6),
        "valid_rows": len(text_clean),
        "valid_hours": round(sum(duration(row) for row in text_clean) / 3600.0, 6),
        "rejected_rows": len(text_rejects),
        "rejected_hours": round(sum(duration(row) for row in text_rejects) / 3600.0, 6),
        "examples": [
            {
                "id": row.get("id"),
                "video_id": row.get("video_id"),
                "channel": row.get("channel"),
                "duration_sec": duration(row),
                "bad_chars": row.get("_text_script_reject", {}).get("bad_chars"),
                "text": text_of(row),
            }
            for row in text_rejects[:10]
        ],
    }

    dedupe_summary = {
        "input_manifest": str(text_clean_manifest),
        "output_manifest": str(deduped_manifest),
        "overlap_manifest": str(overlap_manifest),
        "existing_ledgers": [str(p) for p in ledger_paths],
        "prior_manifests": [str(p) for p in prior_paths],
        "existing": existing_stats,
        "input_rows": len(text_clean),
        "input_hours": round(sum(duration(row) for row in text_clean) / 3600.0, 6),
        "deduped_new_rows": len(deduped),
        "deduped_new_hours": round(sum(duration(row) for row in deduped) / 3600.0, 6),
        "overlap_rows": len(overlaps),
        "overlap_hours": round(sum(duration(row) for row in overlaps) / 3600.0, 6),
        "overlap_by_manifest_rows": overlap_by_manifest.most_common(20),
        "deduped_top_channels_rows": Counter(str(row.get("channel") or "") for row in deduped).most_common(20),
        "overlap_top_channels_rows": Counter(str(row.get("channel") or "") for row in overlaps).most_common(20),
    }

    (out_dir / "source_caption_proof_summary.json").write_text(
        json.dumps(source_summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (out_dir / "text_script_summary.json").write_text(
        json.dumps(text_summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (out_dir / "dedupe_text_clean_summary.json").write_text(
        json.dumps(dedupe_summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    print(json.dumps({"source": source_summary, "text": text_summary, "dedupe": dedupe_summary}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
