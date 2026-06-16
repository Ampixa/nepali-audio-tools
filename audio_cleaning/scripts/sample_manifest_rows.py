#!/usr/bin/env python3
"""Create deterministic random review samples from local metadata JSONLs."""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
JSONL_ROOT = ROOT / "catalog" / "hf_jsonl" / "clean" / "v1"


def iter_rows(path: Path):
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                yield json.loads(line)


def compact(dataset: str, row: dict) -> dict:
    quality = row.get("quality") or {}
    return {
        "dataset": dataset,
        "id": row.get("id"),
        "source": row.get("source"),
        "tier": row.get("tier"),
        "duration": row.get("duration_sec", row.get("duration")),
        "text": row.get("text") or row.get("reference_text"),
        "audio_filepath": row.get("audio_filepath"),
        "source_url": row.get("source_url"),
        "video_id": row.get("video_id"),
        "channel": row.get("channel"),
        "segment_start_sec": row.get("segment_start_sec", row.get("start")),
        "segment_end_sec": row.get("segment_end_sec", row.get("end")),
        "max_pairwise_cer": row.get("max_pairwise_cer"),
        "committee_decision": row.get("committee_decision"),
        "committee_reason": row.get("committee_reason"),
        "dnsmos_ovrl": row.get("ovrl"),
        "dnsmos_sig": row.get("sig"),
        "dnsmos_bak": row.get("bak"),
        "dnsmos_p808": row.get("p808"),
        "caption_cleanup_decision": quality.get("caption_cleanup_decision"),
        "promotion_decision": quality.get("source_caption_promotion_decision"),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--per-dataset", type=int, default=100)
    parser.add_argument("--seed", type=int, default=20260612)
    parser.add_argument("--out", default=str(ROOT / "catalog" / "random_review_samples.jsonl"))
    args = parser.parse_args()

    rng = random.Random(args.seed)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    total = 0
    with out.open("w", encoding="utf-8") as w:
        for path in sorted(JSONL_ROOT.glob("*/*.jsonl")):
            rows = list(iter_rows(path))
            sample = rng.sample(rows, min(args.per_dataset, len(rows)))
            for row in sample:
                w.write(json.dumps(compact(path.stem, row), ensure_ascii=False) + "\n")
                total += 1
    print(f"wrote {total} samples to {out}")


if __name__ == "__main__":
    main()
