#!/usr/bin/env python3
"""Add emotion predictions to an already acoustically-enriched manifest.

This is intentionally separate from acoustic enrichment so that the two
passes can run on different hardware / concurrency levels.  It updates the
existing `tts_enrichment` object in-place and preserves every other field.
"""

from __future__ import annotations

import argparse
import json
import warnings
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import librosa
import numpy as np
import soundfile as sf
import torch
from transformers import AutoFeatureExtractor, AutoModelForAudioClassification


warnings.filterwarnings("ignore", category=UserWarning)


EMOTION_MODEL = "superb/wav2vec2-base-superb-er"
EMOTION_LABELS = [
    "neutral",
    "happy",
    "angry",
    "fearful",
    "disgusted",
    "sad",
    "surprised",
    "excited",
]


def load_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    with path.open(encoding="utf-8") as f:
        for line_no, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_no}: invalid JSON") from exc
            if isinstance(row, dict):
                yield row


class EmotionEncoder:
    def __init__(self, model_name: str = EMOTION_MODEL, device: str | None = None):
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.feature_extractor = AutoFeatureExtractor.from_pretrained(model_name)
        self.model = AutoModelForAudioClassification.from_pretrained(model_name).to(self.device)
        self.model.eval()
        self.target_sr = self.feature_extractor.sampling_rate

    def _resample(self, waveform: np.ndarray, sr: int) -> np.ndarray:
        if sr == self.target_sr:
            return waveform
        return librosa.resample(waveform, orig_sr=sr, target_sr=self.target_sr)

    def batch_predict(self, waveforms: list[np.ndarray], srs: list[int]) -> list[dict[str, Any]]:
        resampled = [self._resample(w, sr) for w, sr in zip(waveforms, srs)]
        inputs = self.feature_extractor(
            resampled,
            sampling_rate=self.target_sr,
            return_tensors="pt",
            padding=True,
        )
        input_values = inputs["input_values"].to(self.device)
        attention_mask = inputs.get("attention_mask")
        if attention_mask is not None:
            attention_mask = attention_mask.to(self.device)
        with torch.no_grad():
            logits = self.model(input_values, attention_mask=attention_mask).logits
        probs = torch.softmax(logits, dim=-1).cpu().numpy()
        out = []
        for i in range(probs.shape[0]):
            top_idx = int(np.argmax(probs[i]))
            out.append(self._format_probs(probs[i], top_idx))
        return out

    def _format_probs(self, probs: np.ndarray, top_idx: int) -> dict[str, Any]:
        return {
            "emotion_top": EMOTION_LABELS[top_idx] if top_idx < len(EMOTION_LABELS) else str(top_idx),
            "emotion_top_prob": round(float(probs[top_idx]), 4),
            "emotion_probs": {
                label: round(float(p), 4)
                for label, p in zip(EMOTION_LABELS, probs)
            },
        }


def resolve_audio_path(row: dict[str, Any]) -> Path | None:
    enrichment = row.get("tts_enrichment") or {}
    audio_path = (
        enrichment.get("audio_path_resolved")
        or row.get("audio_path")
        or row.get("audio_filepath")
        or row.get("original_audio_path")
        or row.get("local_audio_path")
        or row.get("audio_file")
        or row.get("local_relpath")
        or row.get("remote_audio_file")
    )
    if not audio_path:
        return None
    path = Path(audio_path)
    return path if path.exists() else None


def process_batch(
    batch_rows: list[dict[str, Any]],
    emotion_encoder: EmotionEncoder,
) -> list[dict[str, Any]]:
    waveforms = []
    srs = []
    valid_indices = []

    for i, row in enumerate(batch_rows):
        path = resolve_audio_path(row)
        if path is None:
            continue
        try:
            waveform, sr = sf.read(str(path), dtype="float32")
            if waveform.ndim > 1:
                waveform = waveform.mean(axis=1)
            waveforms.append(waveform)
            srs.append(sr)
            valid_indices.append(i)
        except Exception as exc:
            row.setdefault("tts_enrichment", {})["emotion_error"] = f"audio read failed: {exc}"

    if waveforms:
        emotions = emotion_encoder.batch_predict(waveforms, srs)
        for idx, emotion in zip(valid_indices, emotions):
            enrichment = batch_rows[idx].setdefault("tts_enrichment", {})
            enrichment.update(emotion)

    return batch_rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--out-manifest", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument("--model", default=EMOTION_MODEL)
    parser.add_argument("--device", default=None)
    args = parser.parse_args()

    args.out_manifest.parent.mkdir(parents=True, exist_ok=True)
    emotion_encoder = EmotionEncoder(model_name=args.model, device=args.device)

    count = 0
    with args.out_manifest.open("w", encoding="utf-8") as out_f:
        batch: list[dict[str, Any]] = []
        for row in load_jsonl(args.manifest):
            if args.limit and count >= args.limit:
                break
            batch.append(row)
            if len(batch) >= args.batch_size:
                for enriched in process_batch(batch, emotion_encoder):
                    out_f.write(json.dumps(enriched, ensure_ascii=False) + "\n")
                    count += 1
                batch = []
                if count % 1000 == 0:
                    print(f"enriched {count} rows", flush=True)

        if batch:
            for enriched in process_batch(batch, emotion_encoder):
                out_f.write(json.dumps(enriched, ensure_ascii=False) + "\n")
                count += 1

    print(f"done: enriched {count} rows -> {args.out_manifest}")


if __name__ == "__main__":
    main()
