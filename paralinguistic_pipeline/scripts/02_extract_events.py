#!/usr/bin/env python3
"""
Stage 2: detect paralinguistic events in each aligned segment.

Two modes:
  1. Fine-tuned SSL classifier (optional) for events like laughter, filler, sigh, etc.
  2. Rule-based silent pause detection.

Outputs one JSONL record per detected event.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import librosa
import numpy as np
import torch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from training.model import SSLClassifier  # noqa: E402
from utils import load_config  # noqa: E402


def load_audio_chunk(audio_path: str, start: float, end: float, sr: int = 16000) -> np.ndarray:
    """Load a chunk of audio [start, end] in seconds."""
    audio, _ = librosa.load(audio_path, sr=sr, offset=start, duration=end - start, mono=True)
    return audio


def detect_pauses(
    audio: np.ndarray,
    start_time: float,
    sr: int,
    frame_length_ms: int = 30,
    hop_length_ms: int = 10,
    smooth_window: int = 5,
    silence_percentile: float = 10.0,
    min_pause_ms: float = 250.0,
    max_pause_ms: float = 3000.0,
) -> list[dict]:
    """Return silent pause events inside an audio chunk."""
    frame_len = int(sr * frame_length_ms / 1000)
    hop_len = int(sr * hop_length_ms / 1000)

    rms = librosa.feature.rms(
        y=audio, frame_length=frame_len, hop_length=hop_len, center=True
    )[0]

    # Smooth RMS curve
    kernel = np.ones(smooth_window) / smooth_window
    rms = np.convolve(rms, kernel, mode="same")

    # Adaptive threshold: Nth percentile of non-zero energy
    threshold = np.percentile(rms[rms > 1e-6], silence_percentile)
    threshold = max(threshold, 1e-4)

    is_silent = rms < threshold
    times = librosa.frames_to_time(
        np.arange(len(rms)), sr=sr, hop_length=hop_len, n_fft=frame_len
    )

    events = []
    in_pause = False
    pause_start = 0.0
    for t, silent in zip(times, is_silent):
        if silent and not in_pause:
            in_pause = True
            pause_start = float(t)
        elif not silent and in_pause:
            in_pause = False
            pause_end = float(t)
            dur_ms = (pause_end - pause_start) * 1000
            if min_pause_ms <= dur_ms <= max_pause_ms:
                events.append(
                    {
                        "type": "Pause",
                        "start": round(start_time + pause_start, 3),
                        "end": round(start_time + pause_end, 3),
                        "confidence": None,
                    }
                )
    if in_pause:
        pause_end = float(times[-1])
        dur_ms = (pause_end - pause_start) * 1000
        if min_pause_ms <= dur_ms <= max_pause_ms:
            events.append(
                {
                    "type": "Pause",
                    "start": round(start_time + pause_start, 3),
                    "end": round(start_time + pause_end, 3),
                    "confidence": None,
                }
            )
    return events


def classify_chunk(
    audio: np.ndarray,
    classifier: SSLClassifier | None,
    sr: int = 16000,
    threshold: float = 0.5,
    max_duration_s: float = 10.0,
    hop_duration_s: float = 5.0,
) -> list[tuple[str, float, float, float]]:
    """
    Run SSL classifier on audio chunk and return list of (label, prob, rel_start, rel_end).
    If classifier is None, returns empty list.
    """
    if classifier is None:
        return []

    device = next(classifier.parameters()).device
    duration = len(audio) / sr

    # Sliding windows to avoid truncation on long segments
    windows = []
    if duration <= max_duration_s:
        windows.append((0.0, duration))
    else:
        start = 0.0
        while start < duration:
            end = min(start + max_duration_s, duration)
            windows.append((start, end))
            if end >= duration:
                break
            start += hop_duration_s

    label_probs: dict[str, list[float]] = {}
    for w_start, w_end in windows:
        chunk = audio[int(w_start * sr) : int(w_end * sr)]
        logits = classifier.predict(chunk, sr=sr)
        probs = torch.sigmoid(logits).cpu().numpy()[0]
        for idx, prob in enumerate(probs):
            label = classifier.config.label_list[idx]
            label_probs.setdefault(label, []).append(float(prob))

    results = []
    for label, probs in label_probs.items():
        avg_prob = float(np.mean(probs))
        if avg_prob >= threshold:
            results.append((label, avg_prob, 0.0, duration))
    return results


def extract_events(
    aligned_jsonl: Path,
    output_jsonl: Path,
    classifier_path: str | None = None,
    pause_cfg: dict | None = None,
    audioset_cfg: dict | None = None,
    paralinguistic_cfg: dict | None = None,
    sr: int = 16000,
    device: str = "cuda",
) -> list[dict]:
    aligned_jsonl = Path(aligned_jsonl)
    output_jsonl = Path(output_jsonl)

    classifier = None
    if classifier_path:
        classifier_path = Path(classifier_path)
        print(f"[02] Loading classifier from {classifier_path}")
        classifier = SSLClassifier.from_pretrained(classifier_path)
        classifier.to(device)
        classifier.eval()

    pause_cfg = pause_cfg or {"enabled": False}
    audioset_cfg = audioset_cfg or {"enabled": False}
    paralinguistic_cfg = paralinguistic_cfg or {"enabled": False}

    audioset_detector = None
    if audioset_cfg.get("enabled", False):
        from scripts.event_detectors.audioset import AudioSetEventDetector

        model_name = audioset_cfg.get("model", "MIT/ast-finetuned-audioset-10-10-0.4593")
        print(f"[02] Loading AudioSet event detector ({model_name}) ...")
        audioset_detector = AudioSetEventDetector(model_name, device, sr=sr)

    with aligned_jsonl.open("r", encoding="utf-8") as f:
        segments = [json.loads(line) for line in f if line.strip()]

    all_events = []
    event_counter = 0
    for seg in segments:
        audio_path = seg["audio_path"]
        seg_start = seg["start"]
        seg_end = seg["end"]
        audio = load_audio_chunk(audio_path, seg_start, seg_end, sr=sr)

        # SSL classifier events
        if classifier is not None:
            for label, prob, rel_start, rel_end in classify_chunk(
                audio, classifier, sr=sr
            ):
                event_counter += 1
                all_events.append(
                    {
                        "audio_id": seg["audio_id"],
                        "segment_id": seg.get("segment_id"),
                        "speaker": seg["speaker"],
                        "event_id": f"evt_{event_counter:05d}",
                        "type": label,
                        "start": round(seg_start + rel_start, 3),
                        "end": round(seg_start + rel_end, 3),
                        "confidence": round(prob, 4),
                    }
                )

        # AudioSet-based non-verbal event detection
        if audioset_detector is not None:
            label_map = audioset_cfg.get("label_map")
            detected = audioset_detector.detect(
                audio,
                t0=seg_start,
                label_map=label_map,
                threshold=audioset_cfg.get("threshold", 0.3),
                min_duration=audioset_cfg.get("min_duration", 0.2),
                window_duration=audioset_cfg.get("window_duration", 2.0),
                hop_duration=audioset_cfg.get("hop_duration", 1.0),
            )
            for ev in detected:
                event_counter += 1
                ev.update(
                    {
                        "audio_id": seg["audio_id"],
                        "segment_id": seg.get("segment_id"),
                        "speaker": seg["speaker"],
                        "event_id": f"evt_{event_counter:05d}",
                    }
                )
                all_events.append(ev)

        # Rule-based pauses
        if pause_cfg.get("enabled", False):
            pauses = detect_pauses(
                audio,
                start_time=seg_start,
                sr=sr,
                frame_length_ms=pause_cfg.get("frame_length_ms", 30),
                hop_length_ms=pause_cfg.get("hop_length_ms", 10),
                smooth_window=pause_cfg.get("rms_smooth_window", 5),
                silence_percentile=pause_cfg.get("silence_percentile", 10.0),
                min_pause_ms=pause_cfg.get("min_pause_ms", 250.0),
                max_pause_ms=pause_cfg.get("max_pause_ms", 3000.0),
            )
            for p in pauses:
                event_counter += 1
                p.update(
                    {
                        "audio_id": seg["audio_id"],
                        "segment_id": seg.get("segment_id"),
                        "speaker": seg["speaker"],
                        "event_id": f"evt_{event_counter:05d}",
                    }
                )
                all_events.append(p)

    # Text-based paralinguistic events (overlap, backchannel, filler, repetition)
    if paralinguistic_cfg.get("enabled", False):
        from scripts.event_detectors.paralinguistic import extract_paralinguistic_events

        print("[02] Extracting text-based paralinguistic events ...")
        pl_events = extract_paralinguistic_events(
            segments,
            overlap=paralinguistic_cfg.get("overlap", True),
            backchannel=paralinguistic_cfg.get("backchannel", True),
            filler=paralinguistic_cfg.get("filler", True),
            repetition=paralinguistic_cfg.get("repetition", True),
            backchannel_lexicon=set(paralinguistic_cfg.get("backchannel_lexicon", [])) or None,
            filler_lexicon=set(paralinguistic_cfg.get("filler_lexicon", [])) or None,
        )
        for ev in pl_events:
            event_counter += 1
            ev.update(
                {
                    "audio_id": _audio_id_for_event(ev, segments),
                    "segment_id": None,
                    "event_id": f"evt_{event_counter:05d}",
                }
            )
            all_events.append(ev)

    output_jsonl.parent.mkdir(parents=True, exist_ok=True)
    with output_jsonl.open("w", encoding="utf-8") as f:
        for ev in all_events:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")

    print(f"[02] Wrote {len(all_events)} events to {output_jsonl}")
    return all_events


def _audio_id_for_event(ev: dict, segments: list[dict]) -> str:
    """Map an event timestamp back to the most overlapping audio_id."""
    mid = (ev["start"] + ev["end"]) / 2.0
    best_id = "unknown"
    best_overlap = 0.0
    for seg in segments:
        overlap = min(ev["end"], seg["end"]) - max(ev["start"], seg["start"])
        if overlap > best_overlap:
            best_overlap = overlap
            best_id = seg.get("audio_id", best_id)
    return best_id


def main():
    parser = argparse.ArgumentParser(
        description="Stage 2: detect paralinguistic events from aligned segments."
    )
    parser.add_argument("--config", type=Path, default="config/default.yaml")
    parser.add_argument(
        "--aligned",
        type=Path,
        default=None,
        help="Aligned segments JSONL (overrides config)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Output events JSONL (overrides config)",
    )
    parser.add_argument(
        "--classifier",
        type=str,
        default=None,
        help="Path to fine-tuned SSL classifier dir (overrides config)",
    )
    parser.add_argument("--device", default="cuda", help="cuda or cpu")
    args = parser.parse_args()

    cfg = load_config(args.config)
    step_cfg = cfg["extract_events"]

    aligned = args.aligned or Path(step_cfg["aligned_segments"])
    output = args.output or Path(step_cfg["output_jsonl"])
    classifier = args.classifier or step_cfg.get("classifier_model_path")

    extract_events(
        aligned_jsonl=aligned,
        output_jsonl=output,
        classifier_path=classifier,
        pause_cfg=step_cfg.get("pause_detection"),
        audioset_cfg=step_cfg.get("audioset_detection"),
        paralinguistic_cfg=step_cfg.get("paralinguistic_detection"),
        sr=cfg["audio"]["sample_rate"],
        device=args.device,
    )


if __name__ == "__main__":
    main()
