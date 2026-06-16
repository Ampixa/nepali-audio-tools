#!/usr/bin/env python3
"""Audit duplicate audio fingerprints in the TTS listening review bundle."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import wave
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_MASTER = CATALOG / "tts_listening_master_queue_20260613.tsv"
DEFAULT_OUT_JSON = CATALOG / "tts_listening_audio_fingerprint_audit_20260613.json"
DEFAULT_OUT_TSV = CATALOG / "tts_listening_audio_fingerprint_audit_20260613.tsv"


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def pcm_features(path: Path) -> dict[str, Any]:
    with wave.open(str(path), "rb") as wav:
        channels = wav.getnchannels()
        sample_rate = wav.getframerate()
        sample_width = wav.getsampwidth()
        frames = wav.getnframes()
        pcm = wav.readframes(frames)
    sha = hashlib.sha256(pcm).hexdigest()
    samples = [int.from_bytes(pcm[i : i + 2], "little", signed=True) for i in range(0, len(pcm), 2)] if sample_width == 2 else []
    if samples:
        abs_samples = [abs(value) for value in samples]
        peak = max(abs_samples)
        mean_abs = sum(abs_samples) / len(abs_samples)
        # Coarse but deterministic shape fingerprint: 20 mean-absolute-amplitude buckets.
        bucket_count = 20
        bucket_size = max(1, len(samples) // bucket_count)
        buckets = []
        for index in range(bucket_count):
            start = index * bucket_size
            end = len(samples) if index == bucket_count - 1 else min(len(samples), start + bucket_size)
            chunk = abs_samples[start:end]
            buckets.append(round((sum(chunk) / len(chunk)) / 32768.0, 4) if chunk else 0.0)
        coarse = hashlib.sha1(",".join(f"{value:.4f}" for value in buckets).encode("ascii")).hexdigest()
    else:
        peak = 0
        mean_abs = 0.0
        coarse = ""
    return {
        "channels": channels,
        "sample_rate": sample_rate,
        "sample_width": sample_width,
        "frames": frames,
        "duration_sec": round(frames / sample_rate, 6) if sample_rate else 0.0,
        "pcm_sha256": sha,
        "coarse_shape_sha1": coarse,
        "peak_abs": peak,
        "mean_abs": round(mean_abs, 3),
    }


def duplicate_groups(rows: list[dict[str, Any]], key: str) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[str(row.get(key) or "")].append(row)
    groups = []
    for value, items in sorted(grouped.items()):
        if value and len(items) > 1:
            groups.append(
                {
                    "fingerprint": value,
                    "rows": len(items),
                    "master_review_ids": [item["master_review_id"] for item in items],
                    "lanes": sorted({item["lane"] for item in items}),
                    "source_urls": sorted({item.get("source_url", "") for item in items if item.get("source_url")}),
                }
            )
    return groups


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--master", type=Path, default=DEFAULT_MASTER)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    source_rows = read_tsv(args.master)
    rows: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    for row in source_rows:
        audio_path = Path(row["local_audio_file"])
        if not audio_path.exists():
            errors.append({"master_review_id": row["master_review_id"], "path": str(audio_path), "error": "missing"})
            continue
        try:
            features = pcm_features(audio_path)
        except Exception as exc:  # noqa: BLE001
            errors.append(
                {
                    "master_review_id": row["master_review_id"],
                    "path": str(audio_path),
                    "error": f"{type(exc).__name__}: {str(exc)[:300]}",
                }
            )
            continue
        rows.append(
            {
                "master_review_id": row["master_review_id"],
                "lane": row["lane"],
                "source_review_index": row["source_review_index"],
                "source_row_id": row["source_row_id"],
                "source_url": row.get("source_url", ""),
                "local_audio_file": str(audio_path),
                **features,
            }
        )

    exact_duplicates = duplicate_groups(rows, "pcm_sha256")
    coarse_duplicates = duplicate_groups(rows, "coarse_shape_sha1")
    format_counts: dict[str, int] = defaultdict(int)
    for row in rows:
        key = f"{row['channels']}ch_{row['sample_rate']}hz_{row['sample_width']}bytes"
        format_counts[key] += 1

    fields = [
        "master_review_id",
        "lane",
        "source_review_index",
        "duration_sec",
        "channels",
        "sample_rate",
        "sample_width",
        "frames",
        "pcm_sha256",
        "coarse_shape_sha1",
        "peak_abs",
        "mean_abs",
        "source_url",
        "local_audio_file",
    ]
    args.out_tsv.parent.mkdir(parents=True, exist_ok=True)
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows([{field: row.get(field, "") for field in fields} for row in rows])

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_master_tsv": str(args.master),
        "status": "ok" if not errors else "errors",
        "review_rows": len(source_rows),
        "fingerprinted_rows": len(rows),
        "error_rows": len(errors),
        "format_counts": dict(sorted(format_counts.items())),
        "exact_pcm_duplicate_groups": len(exact_duplicates),
        "exact_pcm_duplicate_rows": sum(group["rows"] for group in exact_duplicates),
        "coarse_shape_duplicate_groups": len(coarse_duplicates),
        "coarse_shape_duplicate_rows": sum(group["rows"] for group in coarse_duplicates),
        "exact_duplicates": exact_duplicates[:20],
        "coarse_duplicates": coarse_duplicates[:20],
        "out_tsv": str(args.out_tsv),
        "counted_clean_hours": 0.0,
        "counting_rule": "This audits only the 480 listening-review WAVs. It is a duplicate-risk check, not a full-corpus audio fingerprint dedupe and not an acceptance gate by itself.",
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
