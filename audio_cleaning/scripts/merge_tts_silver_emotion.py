#!/usr/bin/env python3
"""Merge the full TTS-silver acoustic manifest with the emotion-enriched subset.

Keeps every row from the full manifest while overlaying emotion fields for the
20k subset. The output is written back to the acoustic root and is meant to be
used as the canonical TTS-silver source for upload.
"""
import json
from pathlib import Path

ACOUSTIC_ROOT = Path("/Volumes/T9/asr_work/tts_ready_acoustic_20260615")
FULL = ACOUSTIC_ROOT / "tts_silver_enriched.jsonl"
EMOTION = ACOUSTIC_ROOT / "tts_silver_emotion_enriched.jsonl"
OUT = ACOUSTIC_ROOT / "tts_silver_merged_enriched.jsonl"

EMOTION_KEYS = ["emotion_top", "emotion_top_prob", "emotion_probs"]


def row_id(row: dict) -> str:
    for key in ("id", "master_review_id", "source_row_id", "row_id"):
        val = row.get(key)
        if val:
            return str(val)
    raise ValueError("row has no id")


print(f"Loading emotion subset: {EMOTION}")
emotion_by_id: dict[str, dict] = {}
with EMOTION.open(encoding="utf-8") as f:
    for line in f:
        row = json.loads(line)
        emotion_by_id[row_id(row)] = row

print(f"Loading full manifest: {FULL}")
kept = 0
overlaid = 0
with FULL.open(encoding="utf-8") as fin, OUT.open("w", encoding="utf-8") as fout:
    for line in fin:
        row = json.loads(line)
        eid = row_id(row)
        if eid in emotion_by_id:
            emo_row = emotion_by_id[eid]
            enrichment = row.setdefault("tts_enrichment", {})
            emo_enrichment = emo_row.get("tts_enrichment", {})
            for k in EMOTION_KEYS:
                if k in emo_enrichment:
                    enrichment[k] = emo_enrichment[k]
            overlaid += 1
        fout.write(json.dumps(row, ensure_ascii=False) + "\n")
        kept += 1

print(f"Wrote {OUT}: {kept} rows, {overlaid} with emotion labels")
