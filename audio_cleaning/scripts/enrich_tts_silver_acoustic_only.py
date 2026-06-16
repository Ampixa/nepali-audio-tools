#!/usr/bin/env python3
"""Enrich TTS manifest with acoustic-only metadata (no emotion model)."""

from __future__ import annotations

import argparse
import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import librosa
import numpy as np
import soundfile as sf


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


def resolve_audio_path(row: dict[str, Any], package_root: Path | None) -> Path | None:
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
        return path if path.exists() else None
    if package_root is None:
        return None
    path = package_root / path
    return path if path.exists() else None


def estimate_snr(waveform: np.ndarray) -> dict[str, float]:
    rms = librosa.feature.rms(y=waveform, frame_length=2048, hop_length=512)[0]
    db = librosa.amplitude_to_db(rms, ref=np.max)
    noise_db = float(np.percentile(db, 10))
    speech_db = float(np.percentile(db, 90))
    return {
        "noise_floor_db": round(noise_db, 3),
        "speech_peak_db": round(speech_db, 3),
        "estimated_snr_db": round(max(0.0, speech_db - noise_db), 3),
    }


def compute_features(waveform: np.ndarray, sr: int, text: str = "") -> dict[str, Any]:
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
        **estimate_snr(waveform),
        "emotion_top": None,
        "emotion_top_prob": None,
        "emotion_probs": {},
    }


def enrich_row(row: dict[str, Any], package_root: Path | None) -> dict[str, Any]:
    path = resolve_audio_path(row, package_root)
    if path is None:
        row["tts_enrichment"] = {"error": "audio path unresolved"}
        return row
    try:
        waveform, sr = sf.read(str(path), dtype="float32")
        if waveform.ndim > 1:
            waveform = waveform.mean(axis=1)
        text = str(row.get("reference_text") or row.get("text") or "")
        row["tts_enrichment"] = {
            "audio_path_resolved": str(path),
            **compute_features(waveform, sr, text),
        }
    except Exception as exc:
        row["tts_enrichment"] = {"error": str(exc)}
    return row


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--package-root", type=Path, default=None)
    parser.add_argument("--out-manifest", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()

    args.out_manifest.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with args.out_manifest.open("w", encoding="utf-8") as out_f:
        for row in load_jsonl(args.manifest):
            if args.limit and count >= args.limit:
                break
            out_f.write(json.dumps(enrich_row(row, args.package_root), ensure_ascii=False) + "\n")
            count += 1
            if count % 1000 == 0:
                print(f"enriched {count} rows", flush=True)
    print(f"done: enriched {count} rows -> {args.out_manifest}")


if __name__ == "__main__":
    main()
