#!/usr/bin/env python3
"""
Stage 1: speaker diarization + ASR alignment.

This script supports two ASR backends:
  - nemo (default): pyannote speaker diarization + the Nepali FastConformer
    model (voidash/nepali-fastconformer-hybrid-asr) run in a separate NeMo venv.
  - whisperx: WhisperX transcription + forced alignment + pyannote diarization.

Outputs one JSONL record per speech segment with:
  - audio_id, speaker, start, end, text, language
  - words: [{start, end, word, speaker}]
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import librosa
import soundfile as sf
import torch

from utils import load_config, resolve_hf_token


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

    kwargs = {}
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


def run_nemo_asr(
    chunk_paths: list[str],
    output_json: Path,
    nemo_model: str,
    nemo_python: Path,
    device: str,
) -> list[dict]:
    """Call the standalone NeMo ASR helper in the separate NeMo venv."""
    helper = Path(__file__).resolve().parent / "asr_nemo.py"
    cmd = [
        str(nemo_python),
        str(helper),
        "--model",
        nemo_model,
        "--audio_paths",
        json.dumps(chunk_paths),
        "--output",
        str(output_json),
        "--device",
        device,
    ]
    subprocess.run(cmd, check=True)
    with output_json.open("r", encoding="utf-8") as f:
        return json.load(f)


def diarize_and_align_nemo(
    audio_path: Path,
    output_jsonl: Path,
    diarize_model: str,
    nemo_model: str,
    language: str,
    min_speakers: int | None,
    max_speakers: int | None,
    device: str,
) -> list[dict]:
    audio_path = Path(audio_path)
    audio_id = audio_path.stem
    sr = 16_000
    print(f"[01] Loading audio {audio_path.name} ...")
    audio, _ = librosa.load(str(audio_path), sr=sr, mono=True)

    print("[01] Running pyannote speaker diarization ...")
    diarization = run_pyannote_diarization(
        audio_path=audio_path,
        diarize_model=diarize_model,
        device=device,
        min_speakers=min_speakers,
        max_speakers=max_speakers,
    )
    print(f"[01]   {len(diarization)} speaker segments")

    # Extract one WAV per speaker segment and run NeMo ASR in batch.
    tmpdir = Path(tempfile.mkdtemp(prefix="nemo_asr_chunks_"))
    try:
        chunk_paths = []
        for idx, seg in enumerate(diarization):
            start_sample = max(0, int(seg["start"] * sr))
            end_sample = min(len(audio), int(seg["end"] * sr))
            chunk = audio[start_sample:end_sample]
            chunk_path = tmpdir / f"chunk_{idx:04d}.wav"
            sf.write(chunk_path, chunk, sr, subtype="PCM_16")
            chunk_paths.append(str(chunk_path))

        nemo_python = Path(__file__).resolve().parent.parent / ".venv_nemo" / "bin" / "python"
        if not nemo_python.exists():
            raise FileNotFoundError(
                f"NeMo venv not found at {nemo_python}. "
                "Run: python -m venv .venv_nemo && .venv_nemo/bin/pip install 'nemo_toolkit[asr]'"
            )

        asr_output_json = tmpdir / "asr_output.json"
        print("[01] Running Nepali FastConformer ASR on segments ...")
        transcriptions = run_nemo_asr(
            chunk_paths=chunk_paths,
            output_json=asr_output_json,
            nemo_model=nemo_model,
            nemo_python=nemo_python,
            device=device,
        )
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    records = []
    for seg, trans in zip(diarization, transcriptions):
        seg_start = seg["start"]
        words = [
            {
                "start": round(seg_start + w["start"], 3),
                "end": round(seg_start + w["end"], 3),
                "word": w["word"],
                "speaker": seg["speaker"],
            }
            for w in trans.get("words", [])
        ]
        records.append(
            {
                "audio_id": audio_id,
                "audio_path": str(audio_path.resolve()),
                "speaker": seg["speaker"],
                "start": seg["start"],
                "end": seg["end"],
                "text": trans.get("text", "").strip(),
                "language": language,
                "words": words,
            }
        )

    output_jsonl.parent.mkdir(parents=True, exist_ok=True)
    with output_jsonl.open("w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    print(f"[01] Wrote {len(records)} segments to {output_jsonl}")
    return records


def diarize_and_align_whisperx(
    audio_path: Path,
    output_jsonl: Path,
    whisper_model: str,
    whisper_batch_size: int,
    compute_type: str,
    diarize_model: str,
    align_model: str | None,
    language: str | None,
    min_speakers: int | None,
    max_speakers: int | None,
    device: str,
) -> list[dict]:
    """Original WhisperX-based stage 1 (kept as a fallback)."""
    import whisperx
    from whisperx.diarize import DiarizationPipeline

    audio_path = Path(audio_path)
    audio_id = audio_path.stem
    print(f"[01] Processing {audio_path.name} with WhisperX ...")

    audio = whisperx.load_audio(str(audio_path))

    model = whisperx.load_model(
        whisper_model,
        device,
        compute_type=compute_type,
        language=language,
    )
    result = model.transcribe(audio, batch_size=whisper_batch_size, language=language)
    detected_language = result.get("language", language or "unknown")
    print(f"[01]   language: {detected_language}")

    align_kwargs = {"language_code": detected_language, "device": device}
    if align_model:
        align_kwargs["model_name"] = align_model
    align_model_obj, align_metadata = whisperx.load_align_model(**align_kwargs)

    result = whisperx.align(
        result["segments"],
        align_model_obj,
        align_metadata,
        audio,
        device,
        return_char_alignments=False,
    )

    diarize_model_obj = DiarizationPipeline(
        model_name=diarize_model,
        device=device,
    )
    diarize_kwargs = {}
    if min_speakers is not None:
        diarize_kwargs["min_speakers"] = min_speakers
    if max_speakers is not None:
        diarize_kwargs["max_speakers"] = max_speakers
    diarize_segments = diarize_model_obj(audio, **diarize_kwargs)

    result = whisperx.assign_word_speakers(diarize_segments, result)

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
                "language": detected_language,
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

    output_jsonl.parent.mkdir(parents=True, exist_ok=True)
    with output_jsonl.open("w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    print(f"[01] Wrote {len(records)} segments to {output_jsonl}")
    return records


def main():
    parser = argparse.ArgumentParser(
        description="Stage 1: diarize and align audio with pyannote + Nepali FastConformer (or WhisperX)."
    )
    parser.add_argument("--audio", type=Path, required=True, help="Input audio file")
    parser.add_argument(
        "--output", type=Path, default=None, help="Output JSONL (overrides config)"
    )
    parser.add_argument("--config", type=Path, default="config/default.yaml")
    parser.add_argument("--device", default="cuda", help="cuda or cpu")
    parser.add_argument("--hf-token", default=None, help="HuggingFace access token")
    parser.add_argument(
        "--asr-backend",
        default=None,
        choices=["nemo", "whisperx"],
        help="ASR backend to use",
    )
    parser.add_argument(
        "--nemo-model", default=None, help="HF repo id or local .nemo path (NeMo backend)"
    )
    parser.add_argument(
        "--language", default=None, help="ISO language code (e.g. ne). Used by NeMo backend."
    )
    # WhisperX-only args
    parser.add_argument(
        "--whisper-model", default=None, help="WhisperX model size (whisperx backend)"
    )
    parser.add_argument(
        "--compute-type", default=None, help="WhisperX compute type (whisperx backend)"
    )
    parser.add_argument(
        "--align-model", default=None, help="wav2vec2 alignment model (whisperx backend)"
    )
    args = parser.parse_args()

    cfg = load_config(args.config)
    step_cfg = cfg["diarize_align"]
    output = args.output or Path(step_cfg["output_jsonl"])
    backend = args.asr_backend or step_cfg.get("asr_backend", "nemo")

    token = resolve_hf_token(args.hf_token)
    if token:
        os.environ["HF_TOKEN"] = token
    else:
        print(
            "[01] WARNING: no HF token found. pyannote / gated models may fail. "
            "Set HF_TOKEN env var or add HF_TOKEN=... to ~/.fmw"
        )

    if backend == "nemo":
        diarize_and_align_nemo(
            audio_path=args.audio,
            output_jsonl=output,
            diarize_model=step_cfg["pyannote_diarize_model"],
            nemo_model=args.nemo_model or step_cfg.get("nemo_model"),
            language=args.language or step_cfg.get("language", "ne"),
            min_speakers=step_cfg.get("min_speakers"),
            max_speakers=step_cfg.get("max_speakers"),
            device=args.device,
        )
    elif backend == "whisperx":
        diarize_and_align_whisperx(
            audio_path=args.audio,
            output_jsonl=output,
            whisper_model=args.whisper_model or step_cfg["whisper_model"],
            whisper_batch_size=step_cfg["whisper_batch_size"],
            compute_type=args.compute_type or step_cfg["compute_type"],
            diarize_model=step_cfg["pyannote_diarize_model"],
            align_model=args.align_model or step_cfg.get("align_model"),
            language=args.language or step_cfg.get("language"),
            min_speakers=step_cfg.get("min_speakers"),
            max_speakers=step_cfg.get("max_speakers"),
            device=args.device,
        )
    else:
        raise ValueError(f"Unknown asr_backend: {backend}")


if __name__ == "__main__":
    main()
