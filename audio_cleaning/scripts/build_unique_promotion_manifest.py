#!/usr/bin/env python3
"""Build a single manifest of unique, diarized, single-speaker promotion rows."""

from __future__ import annotations

import json
import pathlib
from collections.abc import Iterable
from typing import Any


def load_jsonl(path: pathlib.Path) -> Iterable[dict[str, Any]]:
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def is_diarized_single_speaker(row: dict[str, Any]) -> bool:
    q = row.get("quality") or {}
    return q.get("diarization_status") == "ok" and q.get("speaker_count") == 1


def main() -> None:
    root = pathlib.Path("/Volumes/T9/asr_work")
    out_root = pathlib.Path("/Volumes/T9/asr_work/unique_promotion_20260615")
    out_root.mkdir(parents=True, exist_ok=True)
    out_manifest = out_root / "manifest_unique_promotion.jsonl"

    silver_ids = set()
    for m in pathlib.Path("/Volumes/T9/asr_work/tts_audio_unique_prefinal_package_20260614").rglob("manifest_audio_unique_prefinal.jsonl"):
        for row in load_jsonl(m):
            silver_ids.add(row.get("id"))

    print(f"TTS silver ids: {len(silver_ids)}")

    unique_rows: dict[str, dict[str, Any]] = {}
    skipped = 0
    for m in root.rglob("*.jsonl"):
        if "enriched" in m.name:
            continue
        if not ("promotion" in str(m) or "post_audit_verify" in str(m)):
            continue
        if not (m.name.startswith("manifest_keep") or m.name.startswith("manifest_review")):
            continue
        for row in load_jsonl(m):
            if not is_diarized_single_speaker(row):
                continue
            rid = row.get("id")
            if rid is None:
                continue
            if rid in silver_ids:
                skipped += 1
                continue
            dur = float(row.get("duration_sec", 0) or 0)
            if rid not in unique_rows or dur > float(unique_rows[rid].get("duration_sec", 0) or 0):
                unique_rows[rid] = row

    with out_manifest.open("w", encoding="utf-8") as f:
        for row in unique_rows.values():
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    total_hours = sum(float(r.get("duration_sec", 0) or 0) for r in unique_rows.values()) / 3600.0
    print(f"unique promotion rows: {len(unique_rows)}, skipped (in silver): {skipped}, hours: {total_hours:.2f}")
    print(f"manifest: {out_manifest}")


if __name__ == "__main__":
    main()
