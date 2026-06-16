#!/usr/bin/env python3
"""
Stage 1: speaker diarization + WhisperX ASR alignment.

Outputs one JSONL record per speech segment with:
  - audio_id, speaker, start, end, text
  - words: [{start, end, word, speaker}]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import whisperx

from utils import load_config, resolve_hf_token


def diarize_and_align(
    audio_path: Path,
    output_jsonl: Path,
    whisper_model: str = "large-v3",
    whisper_batch_size: int = 16,
    compute_type: str = "int8",
    diarize_model: str = "pyannote/speaker-diarization-3.1",
    hf_token: str | None = None,
    min_speakers: int | None = None,
    max_speakers: int | None = None,
    device: str = "cuda",
) -> list[dict]:
    audio_path = Path(audio_path)
    audio_id = audio_path.stem
    print(f"[01] Processing {audio_path.name} ...")

    # 1. Load audio (resampled to 16 kHz by whisperx)
    audio = whisperx.load_audio(str(audio_path))

    # 2. Transcribe with Whisper
    model = whisperx.load_model(
        whisper_model,
        device,
        compute_type=compute_type,
    )
    result = model.transcribe(audio, batch_size=whisper_batch_size)
    language = result.get("language", "unknown")
    print(f"[01]   detected language: {language}")

    # 3. Force-align words
    align_model, align_metadata = whisperx.load_align_model(
        language_code=language, device=device
    )
    result = whisperx.align(
        result["segments"],
        align_model,
        align_metadata,
        audio,
        device,
        return_char_alignments=False,
    )

    # 4. Speaker diarization (pyannote under the hood)
    diarize_model_obj = whisperx.DiarizationPipeline(
        model_name=diarize_model,
        device=device,
    )
    diarize_kwargs = {"min_speakers": min_speakers, "max_speakers": max_speakers}
    diarize_kwargs = {k: v for k, v in diarize_kwargs.items() if v is not None}
    diarize_segments = diarize_model_obj(audio, **diarize_kwargs)

    # 5. Assign words to speakers
    result = whisperx.assign_word_speakers(diarize_segments, result)

    # 6. Flatten to segment-level records
    records = []
    for seg in result["segments"]:
        records.append(
            {
                "audio_id": audio_id,
                "audio_path": str(audio_path.resolve()),
                "speaker": seg.get("speaker", "UNKNOWN"),
                "start": round(float(seg["start"]), 3),
                "end": round(float(seg["end"]), 3),
                "text": seg.get("text", "").strip(),
                "language": language,
                "words": [
                    {
                        "start": round(float(w["start"]), 3),
                        "end": round(float(w["end"]), 3),
                        "word": w["word"].strip(),
                        "speaker": w.get("speaker", seg.get("speaker", "UNKNOWN")),
                    }
                    for w in seg.get("words", [])
                    if "start" in w and "end" in w
                ],
            }
        )

    # 7. Write JSONL
    output_jsonl.parent.mkdir(parents=True, exist_ok=True)
    with output_jsonl.open("w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    print(f"[01] Wrote {len(records)} segments to {output_jsonl}")
    return records


def main():
    parser = argparse.ArgumentParser(
        description="Stage 1: diarize and align audio with WhisperX + pyannote."
    )
    parser.add_argument("--audio", type=Path, required=True, help="Input audio file")
    parser.add_argument(
        "--output", type=Path, default=None, help="Output JSONL (overrides config)"
    )
    parser.add_argument("--config", type=Path, default="config/default.yaml")
    parser.add_argument("--device", default="cuda", help="cuda or cpu")
    parser.add_argument("--hf-token", default=None, help="HuggingFace access token")
    args = parser.parse_args()

    cfg = load_config(args.config)
    step_cfg = cfg["diarize_align"]
    output = args.output or Path(step_cfg["output_jsonl"])

    token = resolve_hf_token(args.hf_token)
    if not token:
        print(
            "[01] WARNING: no HF token found. pyannote models may fail. "
            "Set HF_TOKEN env var or add HF_TOKEN=... to ~/.fmw"
        )

    # HF login is handled automatically by pyannote/whisperx when token is passed.
    # WhisperX diarization pipeline expects the token in the env; set it temporarily.
    import os

    if token:
        os.environ["HF_TOKEN"] = token

    diarize_and_align(
        audio_path=args.audio,
        output_jsonl=output,
        whisper_model=step_cfg["whisper_model"],
        whisper_batch_size=step_cfg["whisper_batch_size"],
        compute_type=step_cfg["compute_type"],
        diarize_model=step_cfg["pyannote_diarize_model"],
        hf_token=token,
        min_speakers=step_cfg.get("min_speakers"),
        max_speakers=step_cfg.get("max_speakers"),
        device=args.device,
    )


if __name__ == "__main__":
    main()
