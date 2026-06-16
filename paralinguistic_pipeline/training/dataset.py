"""
Dataset utilities for paralinguistic event classification.
"""
from __future__ import annotations

import json
from pathlib import Path

import librosa
import numpy as np
import torch
from torch.utils.data import Dataset
from transformers import AutoFeatureExtractor


def load_annotations(path: str | Path, label_list: list[str]):
    """
    Load a JSONL annotation file into records with one-hot label vectors.

    Each record is expected to have:
      - audio_path
      - start, end (segment boundaries in seconds)
      - events: list of event dicts, OR labels: list of bool/int
    """
    path = Path(path)
    records = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)

            if "labels" in rec:
                labels = [float(x) for x in rec["labels"]]
            elif "events" in rec:
                present = {e["type"] for e in rec["events"]}
                labels = [1.0 if lbl in present else 0.0 for lbl in label_list]
            else:
                labels = [0.0] * len(label_list)

            records.append(
                {
                    "audio_path": rec["audio_path"],
                    "start": float(rec["start"]),
                    "end": float(rec["end"]),
                    "labels": labels,
                    "audio_id": rec.get("audio_id"),
                    "speaker": rec.get("speaker"),
                }
            )
    return records


class ParalinguisticEventDataset(Dataset):
    """
    PyTorch dataset that loads audio clips and returns SSL feature-extractor inputs.
    """

    def __init__(
        self,
        records: list[dict],
        feature_extractor_name: str,
        label_list: list[str],
        sample_rate: int = 16000,
        max_length_s: float | None = 10.0,
    ):
        self.records = records
        self.feature_extractor = AutoFeatureExtractor.from_pretrained(feature_extractor_name)
        self.label_list = label_list
        self.sample_rate = sample_rate
        self.max_length_s = max_length_s

    def __len__(self) -> int:
        return len(self.records)

    def __getitem__(self, idx: int) -> dict[str, torch.Tensor]:
        rec = self.records[idx]
        audio, _ = librosa.load(
            rec["audio_path"],
            sr=self.sample_rate,
            offset=rec["start"],
            duration=rec["end"] - rec["start"],
            mono=True,
        )

        # Optional: trim over-long segments to avoid excessive memory usage
        if self.max_length_s is not None:
            max_samples = int(self.max_length_s * self.sample_rate)
            if len(audio) > max_samples:
                audio = audio[:max_samples]

        inputs = self.feature_extractor(
            audio,
            sampling_rate=self.sample_rate,
            return_tensors="pt",
            padding=True,
            truncation=True,
            max_length=int(self.sample_rate * (self.max_length_s or 10.0)),
        )

        item = {
            "input_values": inputs["input_values"].squeeze(0),
            "labels": torch.tensor(rec["labels"], dtype=torch.float),
        }
        if "attention_mask" in inputs:
            item["attention_mask"] = inputs["attention_mask"].squeeze(0)
        return item


def collate_fn(batch: list[dict]) -> dict[str, torch.Tensor]:
    """Pad variable-length inputs and stack labels."""
    input_values = [b["input_values"] for b in batch]
    labels = torch.stack([b["labels"] for b in batch])

    # Find max length and pad
    max_len = max(iv.size(0) for iv in input_values)
    padded = []
    attention_mask = []
    for iv in input_values:
        pad = max_len - iv.size(0)
        padded.append(torch.nn.functional.pad(iv, (0, pad), value=0.0))
        mask = torch.cat([torch.ones(iv.size(0)), torch.zeros(pad)])
        attention_mask.append(mask)

    return {
        "input_values": torch.stack(padded),
        "attention_mask": torch.stack(attention_mask).long(),
        "labels": labels,
    }
