# Copyright 2026 voidash
#
# Nepali TTS-Ready Dataset loading script for HuggingFace datasets.
#
# The audio is packaged in WebDataset-style tar shards under audio_shards/.
# Each sample consists of two tar members:
#   {shard_key}.json  -> metadata dict
#   {shard_key}.wav   -> 16 kHz mono WAV bytes
#
# Usage:
#   from datasets import load_dataset
#   ds = load_dataset("voidash/nepali-tts-ready", split="train", streaming=True)

import json
import tarfile
from pathlib import Path

import datasets
from datasets import Features, Value, Audio


_CITATION = ""
_DESCRIPTION = """\
A curated, multi-source Nepali speech dataset prepared for text-to-speech (TTS) training.
The dataset contains over 1,000 hours of validated, single-speaker Nepali audio with
transcripts, acoustic features (F0, RMS, SNR), and emotion labels for a subset.
"""
_HOMEPAGE = "https://huggingface.co/datasets/voidash/nepali-tts-ready"
_LICENSE = ""


class NepaliTTSReady(datasets.GeneratorBasedBuilder):
    VERSION = datasets.Version("1.0.0")

    def _info(self):
        return datasets.DatasetInfo(
            description=_DESCRIPTION,
            features=Features(
                {
                    "id": Value("string"),
                    "text": Value("string"),
                    "source": Value("string"),
                    "source_url": Value("string"),
                    "channel": Value("string"),
                    "duration_sec": Value("float32"),
                    "segment_start_sec": Value("float32"),
                    "segment_end_sec": Value("float32"),
                    "emotion_top": Value("string"),
                    "emotion_top_prob": Value("float32"),
                    "f0_mean_hz": Value("float32"),
                    "f0_std_hz": Value("float32"),
                    "voiced_ratio": Value("float32"),
                    "rms_mean_db": Value("float32"),
                    "speech_rate_syllable_per_sec": Value("float32"),
                    "estimated_snr_db": Value("float32"),
                    "cer": Value("float32"),
                    "diarization_status": Value("string"),
                    "package_lane": Value("string"),
                    "shard_idx": Value("int32"),
                    "shard_key": Value("string"),
                    "audio": Audio(sampling_rate=16000, mono=True),
                }
            ),
            supervised_keys=None,
            homepage=_HOMEPAGE,
            citation=_CITATION,
        )

    def _split_generators(self, dl_manager):
        data_dir = Path(self.config.data_dir or ".")
        shards = sorted((data_dir / "audio_shards").glob("shard_*.tar"))
        if not shards:
            raise FileNotFoundError(f"No tar shards found in {data_dir / 'audio_shards'}")
        return [
            datasets.SplitGenerator(
                name=datasets.Split.TRAIN,
                gen_kwargs={"shards": shards},
            ),
        ]

    def _generate_examples(self, shards):
        idx = 0
        for shard_path in shards:
            with tarfile.open(shard_path, "r") as tar:
                current_meta = None
                for member in tar:
                    if member.name.endswith(".json"):
                        current_meta = json.loads(tar.extractfile(member).read().decode("utf-8"))
                    elif member.name.endswith(".wav"):
                        if current_meta is None:
                            continue
                        wav_bytes = tar.extractfile(member).read()
                        example = {
                            "id": current_meta.get("id", ""),
                            "text": current_meta.get("text", ""),
                            "source": current_meta.get("source", ""),
                            "source_url": current_meta.get("source_url", ""),
                            "channel": current_meta.get("channel", ""),
                            "duration_sec": _float(current_meta.get("duration_sec")),
                            "segment_start_sec": _float(current_meta.get("segment_start_sec")),
                            "segment_end_sec": _float(current_meta.get("segment_end_sec")),
                            "emotion_top": current_meta.get("emotion_top", ""),
                            "emotion_top_prob": _float(current_meta.get("emotion_top_prob")),
                            "f0_mean_hz": _float(current_meta.get("f0_mean_hz")),
                            "f0_std_hz": _float(current_meta.get("f0_std_hz")),
                            "voiced_ratio": _float(current_meta.get("voiced_ratio")),
                            "rms_mean_db": _float(current_meta.get("rms_mean_db")),
                            "speech_rate_syllable_per_sec": _float(current_meta.get("speech_rate_syllable_per_sec")),
                            "estimated_snr_db": _float(current_meta.get("estimated_snr_db")),
                            "cer": _float(current_meta.get("cer")),
                            "diarization_status": current_meta.get("diarization_status", ""),
                            "package_lane": current_meta.get("package_lane", ""),
                            "shard_idx": int(current_meta.get("shard_idx", -1)),
                            "shard_key": current_meta.get("shard_key", ""),
                            "audio": {"path": member.name, "bytes": wav_bytes},
                        }
                        yield idx, example
                        idx += 1
                        current_meta = None


def _float(value):
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
