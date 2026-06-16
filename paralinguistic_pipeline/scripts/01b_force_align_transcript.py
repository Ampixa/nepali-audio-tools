#!/usr/bin/env python3
"""
Stage 1b: force-align existing transcripts to audio.

Use this when you already have high-quality reference text and only need
word-level timestamps (and optionally speaker labels) so the paralinguistic
pipeline can plug in pause / NVV detection on top.

Two input styles are supported:

1. Full-audio transcript (recommended for raw recordings):
      {"audio_id": "...", "audio_path": "...", "text": "..."}
   The script runs pyannote speaker diarization, force-aligns the whole text,
   assigns each word to the overlapping speaker, and groups consecutive words
   into diarized segments.

2. Pre-segmented transcript:
      {"audio_path": "...", "text": "...", "start": 12.34, "end": 18.21, "speaker": "SPEAKER_00"}
   Each row is aligned independently inside its time slice.

Output matches scripts/01_diarize_and_align.py so stages 2 and 3 can consume
``aligned_segments.jsonl`` unchanged.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
from pathlib import Path

import librosa
import numpy as np
import torch
import torchaudio
from transformers import Wav2Vec2ForCTC, Wav2Vec2Processor

from utils import load_config, resolve_hf_token


class Wav2Vec2Aligner:
    """CTC forced alignment with a wav2vec 2.0 model."""

    def __init__(self, model_name: str, device: str):
        self.device = torch.device(device)
        self.processor = Wav2Vec2Processor.from_pretrained(model_name)
        self.model = Wav2Vec2ForCTC.from_pretrained(model_name).to(self.device).eval()
        self.blank_id = getattr(self.model.config, "pad_token_id", 0)
        if self.blank_id is None:
            self.blank_id = 0

    def align(
        self,
        audio: np.ndarray,
        text: str,
        t0: float = 0.0,
    ) -> tuple[list[dict], float]:
        """
        Return word-level timestamps for ``text`` inside ``audio``.

        Args:
            audio: 1-D float32 array at 16 kHz.
            text: transcript to align.
            t0: time offset (seconds) to add to every timestamp.

        Returns:
            words: list of {"word", "start", "end"} dicts.
            score: average per-frame forced-alignment score.
        """
        text = text.strip()
        if not text:
            return [], 0.0

        inputs = self.processor(
            audio, sampling_rate=16_000, return_tensors="pt", padding=True
        )
        input_values = inputs.input_values.to(self.device)

        with torch.no_grad():
            logits = self.model(input_values).logits
        emission = torch.log_softmax(logits[0], dim=-1)  # [T, vocab]

        # Tokenize per word so multi-token characters don't break word grouping.
        words_raw = text.split()
        word_token_counts = []
        token_ids_all: list[int] = []
        for word in words_raw:
            ids = self.processor.tokenizer.encode(
                word, add_special_tokens=False
            )
            # Strip any accidental blank ids; the target tensor must not contain
            # the CTC blank index.
            ids = [i for i in ids if i != self.blank_id]
            word_token_counts.append(len(ids))
            token_ids_all.extend(ids)

        if not token_ids_all:
            return [], 0.0

        targets = torch.tensor([token_ids_all], dtype=torch.long, device=self.device)
        alignment, scores = torchaudio.functional.forced_align(
            emission.unsqueeze(0), targets, blank=self.blank_id
        )
        alignment = alignment[0].cpu().numpy()  # [T]
        score = float(scores.mean().cpu())

        # Group consecutive non-blank frames of the same token id.
        time_per_frame = float(len(audio) / 16_000 / emission.shape[0])
        groups: list[tuple[int, int, int]] = []  # (token_id, start_frame, end_frame)
        cur_id = None
        for frame, tid in enumerate(alignment):
            if tid == self.blank_id:
                cur_id = None
                continue
            if tid != cur_id:
                groups.append((tid, frame, frame))
                cur_id = tid
            else:
                groups[-1] = (tid, groups[-1][1], frame)

        words: list[dict] = []
        group_idx = 0
        for word, count in zip(words_raw, word_token_counts):
            if count == 0:
                continue
            end_idx = min(group_idx + count, len(groups))
            if group_idx >= end_idx:
                break
            start_frame = groups[group_idx][1]
            end_frame = groups[end_idx - 1][2]
            words.append(
                {
                    "word": word,
                    "start": round(t0 + start_frame * time_per_frame, 3),
                    "end": round(t0 + (end_frame + 1) * time_per_frame, 3),
                }
            )
            group_idx = end_idx

        return words, score


def run_pyannote_diarization(
    audio_path: Path,
    diarize_model: str,
    device: str,
    min_speakers: int | None = None,
    max_speakers: int | None = None,
) -> list[dict]:
    """Run pyannote speaker diarization and return speaker segments."""
    from pyannote.audio import Pipeline

    pipeline = Pipeline.from_pretrained(diarize_model)
    pipeline.to(torch.device(device))

    kwargs: dict = {}
    if min_speakers is not None:
        kwargs["min_speakers"] = min_speakers
    if max_speakers is not None:
        kwargs["max_speakers"] = max_speakers

    diarize_output = pipeline(str(audio_path), **kwargs)
    annotation = diarize_output.speaker_diarization

    segments = []
    for turn, _, speaker in annotation.itertracks(yield_label=True):
        segments.append(
            {
                "start": round(float(turn.start), 3),
                "end": round(float(turn.end), 3),
                "speaker": speaker,
            }
        )
    return segments


def load_manifest(manifest_path: Path) -> list[dict]:
    """Load JSONL or CSV/TSV manifest."""
    manifest_path = Path(manifest_path)
    suffix = manifest_path.suffix.lower()

    if suffix in {".csv", ".tsv"}:
        dialect = "excel-tab" if suffix == ".tsv" else "excel"
        with manifest_path.open("r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f, dialect=dialect)
            return [row for row in reader]

    records = []
    with manifest_path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            records.append(json.loads(line))
    return records


def resolve_audio_path(audio_path: str, manifest_dir: Path) -> Path:
    """Resolve relative audio paths against the manifest directory."""
    p = Path(audio_path)
    if p.is_absolute():
        return p
    # Try relative to manifest dir first, then relative to cwd.
    candidate = manifest_dir / p
    if candidate.exists():
        return candidate
    return p


def assign_words_to_speakers(
    words: list[dict], diarization: list[dict]
) -> list[dict]:
    """Assign a speaker label to each word based on diarization overlap."""
    for w in words:
        center = (w["start"] + w["end"]) / 2.0
        speaker = "UNKNOWN"
        for seg in diarization:
            if seg["start"] <= center < seg["end"]:
                speaker = seg["speaker"]
                break
        w["speaker"] = speaker
    return words


def group_words_into_segments(
    audio_id: str,
    audio_path: str,
    words: list[dict],
    language: str,
) -> list[dict]:
    """Group consecutive words with the same speaker into segments."""
    segments: list[dict] = []
    if not words:
        return segments

    current_speaker = words[0]["speaker"]
    current_words = [words[0]]

    def flush() -> dict:
        text = " ".join(w["word"] for w in current_words)
        return {
            "audio_id": audio_id,
            "audio_path": audio_path,
            "speaker": current_speaker,
            "start": current_words[0]["start"],
            "end": current_words[-1]["end"],
            "text": text,
            "language": language,
            "words": [
                {
                    "word": w["word"],
                    "start": w["start"],
                    "end": w["end"],
                    "speaker": current_speaker,
                }
                for w in current_words
            ],
        }

    for w in words[1:]:
        if w["speaker"] == current_speaker:
            current_words.append(w)
        else:
            segments.append(flush())
            current_speaker = w["speaker"]
            current_words = [w]
    segments.append(flush())
    return segments


def align_record(
    record: dict,
    aligner: Wav2Vec2Aligner,
    diarize_model: str | None,
    device: str,
    min_speakers: int | None,
    max_speakers: int | None,
    language: str,
    manifest_dir: Path,
) -> list[dict]:
    """Align one manifest record and return aligned segment records."""
    audio_path = resolve_audio_path(record["audio_path"], manifest_dir)
    audio_id = record.get("audio_id") or audio_path.stem
    text = record.get("text", "").strip()
    speaker = record.get("speaker")
    start = record.get("start")
    end = record.get("end")

    if not text:
        return []

    sr = 16_000
    if start is not None and end is not None:
        # Pre-segmented mode: align inside the provided slice.
        audio, _ = librosa.load(
            str(audio_path), sr=sr, mono=True, offset=start, duration=end - start
        )
        t0 = float(start)
        speaker = speaker or "UNKNOWN"
        words, _score = aligner.align(audio, text, t0=t0)
        for w in words:
            w["speaker"] = speaker
        segments = group_words_into_segments(
            audio_id, str(audio_path.resolve()), words, language
        )
        # Ensure single-speaker records use the provided speaker label.
        for seg in segments:
            seg["speaker"] = speaker
            for w in seg["words"]:
                w["speaker"] = speaker
        return segments

    # Full-audio mode: diarize, align whole text, assign speakers per word.
    audio, _ = librosa.load(str(audio_path), sr=sr, mono=True)
    words, _score = aligner.align(audio, text, t0=0.0)

    if diarize_model and speaker is None:
        diarization = run_pyannote_diarization(
            audio_path, diarize_model, device, min_speakers, max_speakers
        )
        words = assign_words_to_speakers(words, diarization)
    else:
        speaker = speaker or "UNKNOWN"
        for w in words:
            w["speaker"] = speaker

    return group_words_into_segments(
        audio_id, str(audio_path.resolve()), words, language
    )


def force_align_manifest(
    manifest_path: Path,
    output_jsonl: Path,
    align_model: str,
    diarize_model: str | None,
    language: str,
    min_speakers: int | None,
    max_speakers: int | None,
    device: str,
) -> list[dict]:
    """Force-align every record in the manifest and write aligned segments."""
    manifest_path = Path(manifest_path)
    records = load_manifest(manifest_path)
    print(f"[01b] Loaded {len(records)} transcript records from {manifest_path}")

    aligner = Wav2Vec2Aligner(align_model, device)

    all_segments: list[dict] = []
    for record in records:
        segments = align_record(
            record,
            aligner=aligner,
            diarize_model=diarize_model,
            device=device,
            min_speakers=min_speakers,
            max_speakers=max_speakers,
            language=language,
            manifest_dir=manifest_path.parent,
        )
        all_segments.extend(segments)
        print(
            f"[01b]   {record.get('audio_id', record.get('audio_path'))}: "
            f"{len(segments)} segment(s), {sum(len(s['words']) for s in segments)} word(s)"
        )

    output_jsonl.parent.mkdir(parents=True, exist_ok=True)
    with output_jsonl.open("w", encoding="utf-8") as f:
        for seg in all_segments:
            f.write(json.dumps(seg, ensure_ascii=False) + "\n")

    print(f"[01b] Wrote {len(all_segments)} segments to {output_jsonl}")
    return all_segments


def main():
    parser = argparse.ArgumentParser(
        description="Stage 1b: force-align existing transcripts to audio."
    )
    parser.add_argument(
        "--manifest", type=Path, required=True, help="JSONL/CSV/TSV manifest"
    )
    parser.add_argument(
        "--output", type=Path, default=None, help="Output JSONL (overrides config)"
    )
    parser.add_argument("--config", type=Path, default="config/default.yaml")
    parser.add_argument("--device", default="cuda", help="cuda or cpu")
    parser.add_argument("--hf-token", default=None, help="HuggingFace access token")
    parser.add_argument(
        "--align-model", default=None, help="wav2vec2 CTC model for forced alignment"
    )
    parser.add_argument("--language", default=None, help="ISO language code")
    parser.add_argument(
        "--diarize-model",
        default=None,
        help="pyannote diarization model (full-audio transcripts only)",
    )
    parser.add_argument("--min-speakers", type=int, default=None)
    parser.add_argument("--max-speakers", type=int, default=None)
    args = parser.parse_args()

    cfg = load_config(args.config)
    step_cfg = cfg.get("force_align", {})
    output = args.output or Path(step_cfg.get("output_jsonl", "data/interim/aligned_segments.jsonl"))

    token = resolve_hf_token(args.hf_token)
    if token:
        os.environ["HF_TOKEN"] = token
    else:
        print(
            "[01b] WARNING: no HF token found. pyannote / gated models may fail. "
            "Set HF_TOKEN env var or add HF_TOKEN=... to ~/.fmw"
        )

    force_align_manifest(
        manifest_path=args.manifest,
        output_jsonl=output,
        align_model=args.align_model or step_cfg.get("align_model", "gagan3012/wav2vec2-xlsr-nepali"),
        diarize_model=args.diarize_model or step_cfg.get("diarize_model") or cfg["diarize_align"]["pyannote_diarize_model"],
        language=args.language or step_cfg.get("language", "ne"),
        min_speakers=args.min_speakers or step_cfg.get("min_speakers"),
        max_speakers=args.max_speakers or step_cfg.get("max_speakers"),
        device=args.device,
    )


if __name__ == "__main__":
    main()
