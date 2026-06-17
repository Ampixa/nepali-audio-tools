#!/usr/bin/env python3
"""
AudioSet-based event detector for paralinguistic / non-verbal vocalizations.

Uses a pretrained Audio Spectrogram Transformer (AST) fine-tuned on AudioSet to
detect sounds like laughter, coughing, sneezing, breathing, sighs, gasps, and
throat clearing. This is a zero-shot way to add event labels before a dedicated
Nepali classifier is trained.
"""
from __future__ import annotations

import numpy as np
import torch
from transformers import ASTForAudioClassification, ASTFeatureExtractor


DEFAULT_LABEL_MAP = {
    "Laughter": "Laughter",
    "Baby laughter": "Laughter",
    "Belly laugh": "Laughter",
    "Snicker": "Laughter",
    "Chuckle, chortle": "Laughter",
    "Giggle": "Laughter",
    "Sigh": "Sigh",
    "Breathing": "Breath",
    "Gasp": "Gasp",
    "Cough": "CoughSneezeSniff",
    "Sneeze": "CoughSneezeSniff",
    "Sniff": "CoughSneezeSniff",
    "Throat clearing": "ThroatClear",
}


class AudioSetEventDetector:
    """Detect paralinguistic events using a pretrained AST AudioSet model."""

    def __init__(self, model_name: str, device: str, sr: int = 16_000):
        self.device = torch.device(device)
        self.sr = sr
        self.feature_extractor = ASTFeatureExtractor.from_pretrained(model_name)
        self.model = ASTForAudioClassification.from_pretrained(model_name).to(self.device).eval()

        # Build a map from AudioSet label name -> output class index.
        self.id2label = {int(k): v for k, v in self.model.config.id2label.items()}
        self.label2id = {v: int(k) for k, v in self.id2label.items()}

    def _sliding_windows(
        self,
        audio: np.ndarray,
        window_duration: float,
        hop_duration: float,
    ) -> list[tuple[int, int]]:
        """Return (start_sample, end_sample) windows."""
        window_len = int(window_duration * self.sr)
        hop_len = int(hop_duration * self.sr)
        windows = []
        start = 0
        while start < len(audio):
            end = min(start + window_len, len(audio))
            windows.append((start, end))
            if end >= len(audio):
                break
            start += hop_len
        return windows

    def _classify_window(self, audio_window: np.ndarray) -> dict[str, float]:
        """Return AudioSet label -> probability for a single window."""
        inputs = self.feature_extractor(
            audio_window,
            sampling_rate=self.sr,
            return_tensors="pt",
            padding=True,
        )
        inputs = {k: v.to(self.device) for k, v in inputs.items()}
        with torch.no_grad():
            logits = self.model(**inputs).logits
        probs = torch.softmax(logits, dim=-1)[0].cpu().numpy()
        return {label: float(probs[idx]) for idx, label in self.id2label.items()}

    def detect(
        self,
        audio: np.ndarray,
        t0: float = 0.0,
        label_map: dict[str, str] | None = None,
        threshold: float = 0.3,
        min_duration: float = 0.2,
        window_duration: float = 2.0,
        hop_duration: float = 1.0,
    ) -> list[dict]:
        """
        Detect events in ``audio``.

        Args:
            audio: 1-D float32 array at 16 kHz.
            t0: time offset (seconds) to add to every timestamp.
            label_map: mapping from AudioSet label -> our event label. Defaults
                to a paralinguistic-focused subset.
            threshold: probability threshold for accepting a detection.
            min_duration: minimum event duration in seconds.
            window_duration: classification window length in seconds.
            hop_duration: window hop in seconds.

        Returns:
            List of event dicts: {type, start, end, confidence}.
        """
        label_map = label_map or DEFAULT_LABEL_MAP
        windows = self._sliding_windows(audio, window_duration, hop_duration)

        # Gather per-window detections per mapped event label.
        candidates: dict[str, list[tuple[float, float, float]]] = {}
        for start_sample, end_sample in windows:
            window = audio[start_sample:end_sample]
            if len(window) < self.sr * 0.1:
                continue
            probs = self._classify_window(window)
            w_start = t0 + start_sample / self.sr
            w_end = t0 + end_sample / self.sr
            for audioset_label, event_label in label_map.items():
                prob = probs.get(audioset_label, 0.0)
                if prob >= threshold:
                    candidates.setdefault(event_label, []).append((w_start, w_end, prob))

        # Merge consecutive/overlapping windows of the same event label.
        events: list[dict] = []
        for event_label, cand_list in candidates.items():
            cand_list.sort(key=lambda x: x[0])
            merged: list[tuple[float, float, list[float]]] = []
            for start, end, prob in cand_list:
                if not merged:
                    merged.append((start, end, [prob]))
                    continue
                prev_start, prev_end, prev_probs = merged[-1]
                if start <= prev_end + hop_duration:
                    merged[-1] = (prev_start, max(prev_end, end), prev_probs + [prob])
                else:
                    merged.append((start, end, [prob]))

            for start, end, probs in merged:
                duration = end - start
                if duration < min_duration:
                    continue
                events.append(
                    {
                        "type": event_label,
                        "start": round(start, 3),
                        "end": round(end, 3),
                        "confidence": round(float(np.mean(probs)), 4),
                    }
                )

        events.sort(key=lambda e: (e["start"], e["type"]))
        return events
