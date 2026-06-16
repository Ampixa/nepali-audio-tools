#!/usr/bin/env python3
"""Validate enriched TTS silver manifests and produce a summary."""

from __future__ import annotations

import argparse
import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any


def load_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            yield json.loads(line)


def h(value: Any) -> float:
    try:
        return round(float(value), 6)
    except (TypeError, ValueError):
        return 0.0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifests", type=Path, nargs="+", required=True)
    parser.add_argument("--expected-rows", type=int, default=0)
    parser.add_argument("--min-snr-db", type=float, default=10.0)
    parser.add_argument("--out-json", type=Path, required=True)
    args = parser.parse_args()

    total_rows = 0
    enriched_rows = 0
    error_rows = 0
    snr_pass_rows = 0
    total_hours = 0.0
    pass_hours = 0.0
    emotion_counts: dict[str, int] = {}
    snr_values: list[float] = []

    for manifest in args.manifests:
        for row in load_jsonl(manifest):
            total_rows += 1
            enrichment = row.get("tts_enrichment") or {}
            if "error" in enrichment:
                error_rows += 1
                continue
            enriched_rows += 1
            duration = h(enrichment.get("duration_sec") or row.get("duration_sec"))
            total_hours += duration / 3600.0
            snr = enrichment.get("estimated_snr_db", 0.0)
            snr_values.append(float(snr))
            emotion = enrichment.get("emotion_top", "unknown")
            emotion_counts[emotion] = emotion_counts.get(emotion, 0) + 1
            if snr >= args.min_snr_db:
                snr_pass_rows += 1
                pass_hours += duration / 3600.0

    snr_values.sort()
    n = len(snr_values)
    summary = {
        "manifests": [str(m) for m in args.manifests],
        "total_rows": total_rows,
        "expected_rows": args.expected_rows,
        "enriched_rows": enriched_rows,
        "error_rows": error_rows,
        "snr_pass_rows": snr_pass_rows,
        "min_snr_db": args.min_snr_db,
        "total_hours": round(total_hours, 6),
        "pass_hours": round(pass_hours, 6),
        "snr_median": round(snr_values[n // 2], 3) if n else 0.0,
        "snr_p10": round(snr_values[int(n * 0.1)], 3) if n else 0.0,
        "snr_p90": round(snr_values[int(n * 0.9)], 3) if n else 0.0,
        "emotion_counts": emotion_counts,
        "status": "ok" if error_rows == 0 and (args.expected_rows == 0 or total_rows == args.expected_rows) else "needs_review",
    }

    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
