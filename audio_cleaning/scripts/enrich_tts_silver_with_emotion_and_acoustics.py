#!/usr/bin/env python3
"""Enrich TTS silver manifest with emotion, acoustic, and noise metadata.

Runs on k2 using the tts_clean venv. Adds:
- Emotion probabilities from a wav2vec2 emotion classifier (acoustic style proxy)
- Fundamental frequency (F0) statistics
- RMS energy statistics
- Estimated SNR / noise floor
- Speech rate proxy (syllables per second from text length heuristic)

Output manifest has a new `tts_enrichment` object per row and does not
mutate required source fields.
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
import torchaudio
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


def estimate_snr(waveform: np.ndarray, sr: int) -> dict[str, float]:
    """Simple energy-based SNR estimate using librosa silence threshold."""
    rms = librosa.feature.rms(y=waveform, frame_length=2048, hop_length=512)[0]
    db = librosa.amplitude_to_db(rms, ref=np.max)
    noise_db = float(np.percentile(db, 10))
    speech_db = float(np.percentile(db, 90))
    snr = max(0.0, speech_db - noise_db)
    return {
        "noise_floor_db": round(noise_db, 3),
        "speech_peak_db": round(speech_db, 3),
        "estimated_snr_db": round(snr, 3),
    }


def compute_acoustic_features(waveform: np.ndarray, sr: int, text: str = "") -> dict[str, Any]:
    # Downsample to 16 kHz for fast, consistent acoustic analysis.
    target_sr = 16000
    if sr != target_sr:
        waveform = librosa.resample(waveform, orig_sr=sr, target_sr=target_sr)
        sr = target_sr
    f0 = librosa.yin(
        waveform,
        fmin=librosa.note_to_hz("C2"),
        fmax=librosa.note_to_hz("C7"),
        sr=sr,
        frame_length=2048,
    )
    voiced_flag = f0 > 0
    f0_valid = f0[voiced_flag]
    rms = librosa.feature.rms(y=waveform, frame_length=2048, hop_length=512)[0]
    duration = len(waveform) / sr

    devanagari_chars = sum(1 for ch in text if "\u0900" <= ch <= "\u097f")
    syllable_proxy = max(1, int(devanagari_chars / 1.5))
    speech_rate = round(syllable_proxy / max(duration, 0.1), 3)

    return {
        "duration_sec": round(duration, 3),
        "f0_mean_hz": round(float(np.mean(f0_valid)), 3) if len(f0_valid) else 0.0,
        "f0_std_hz": round(float(np.std(f0_valid)), 3) if len(f0_valid) else 0.0,
        "voiced_ratio": round(float(np.mean(voiced_flag)), 3) if voiced_flag is not None else 0.0,
        "rms_mean_db": round(float(librosa.amplitude_to_db(np.mean(rms) + 1e-9, ref=1.0)), 3),
        "rms_std_db": round(float(librosa.amplitude_to_db(np.std(rms) + 1e-9, ref=1.0)), 3),
        "speech_rate_syllable_per_sec": speech_rate,
    }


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

    def __call__(self, waveform: np.ndarray, sr: int) -> dict[str, Any]:
        waveform = self._resample(waveform, sr)
        inputs = self.feature_extractor(
            waveform,
            sampling_rate=self.target_sr,
            return_tensors="pt",
            padding=True,
        )
        logits = self.model(inputs["input_values"].to(self.device)).logits[0]
        probs = torch.softmax(logits, dim=0).cpu().numpy()
        top_idx = int(np.argmax(probs))
        return self._format_probs(probs, top_idx)

    def batch_predict(self, waveforms: list[np.ndarray], srs: list[int]) -> list[dict[str, Any]]:
        """Run emotion inference on a batch of variable-length waveforms."""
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


def resolve_audio_path(row: dict[str, Any], audio_dir: Path | None, package_root: Path | None) -> Path | None:
    audio_path = (
        row.get("audio_path")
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
    if path.is_absolute():
        if not path.exists() and audio_dir is not None:
            path = audio_dir / path.name
    else:
        if package_root is not None:
            path = package_root / path
        elif audio_dir is not None:
            path = audio_dir / path
    return path if path.exists() else None


def process_batch(
    batch_rows: list[dict[str, Any]],
    emotion_encoder: EmotionEncoder,
) -> list[dict[str, Any]]:
    waveforms = []
    srs = []
    paths = []
    texts = []

    for row in batch_rows:
        path = row.get("_resolved_audio_path")
        if path is None:
            row["tts_enrichment"] = {"error": "audio path unresolved"}
            continue
        try:
            waveform, sr = sf.read(str(path), dtype="float32")
            if waveform.ndim > 1:
                waveform = waveform.mean(axis=1)
            waveforms.append(waveform)
            srs.append(sr)
            paths.append(path)
            texts.append(str(row.get("reference_text") or row.get("text") or ""))
        except Exception as exc:
            row["tts_enrichment"] = {"error": f"audio read failed: {exc}"}

    if waveforms:
        emotions = emotion_encoder.batch_predict(waveforms, srs)
        for i, (waveform, sr, path, text) in enumerate(zip(waveforms, srs, paths, texts)):
            try:
                acoustic = compute_acoustic_features(waveform, sr, text=text)
                snr = estimate_snr(waveform, sr)
                batch_rows[i]["tts_enrichment"] = {
                    "audio_path_resolved": str(path),
                    **acoustic,
                    **snr,
                    **emotions[i],
                }
            except Exception as exc:
                batch_rows[i]["tts_enrichment"] = {"error": f"feature failed: {exc}"}

    return batch_rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--audio-dir", type=Path, default=None)
    parser.add_argument("--package-root", type=Path, default=None)
    parser.add_argument("--out-manifest", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--batch-size", type=int, default=16)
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
            path = resolve_audio_path(row, args.audio_dir, args.package_root)
            row["_resolved_audio_path"] = path
            batch.append(row)
            if len(batch) >= args.batch_size:
                for enriched in process_batch(batch, emotion_encoder):
                    enriched.pop("_resolved_audio_path", None)
                    out_f.write(json.dumps(enriched, ensure_ascii=False) + "\n")
                    count += 1
                batch = []
                if count % 100 == 0:
                    print(f"enriched {count} rows", flush=True)

        if batch:
            for enriched in process_batch(batch, emotion_encoder):
                enriched.pop("_resolved_audio_path", None)
                out_f.write(json.dumps(enriched, ensure_ascii=False) + "\n")
                count += 1

    print(f"done: enriched {count} rows -> {args.out_manifest}")


if __name__ == "__main__":
    main()
