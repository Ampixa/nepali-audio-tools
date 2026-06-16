#!/usr/bin/env python3
"""Materialize audio+text from HF parquet shards to local WAV files + manifest.

Assumes each row has an 'audio' dict with 'bytes' and a text field.
Supports FLAC/WAV/OGG bytes via soundfile.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import unicodedata
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow.parquet as pq
import soundfile as sf
from huggingface_hub import HfFileSystem, hf_hub_download


def normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", value or "")).strip()


def text_field(row: dict[str, Any]) -> str:
    for key in ("transcription", "text", "sentence", "reference_text", "normalized", "verbatim", "utt", "caption"):
        if key in row and isinstance(row[key], str):
            return row[key]
    return ""


def audio_bytes(row: dict[str, Any]) -> bytes | None:
    for key in ("audio", "utterance", "speech", "voice"):
        audio = row.get(key)
        if isinstance(audio, dict):
            b = audio.get("bytes")
            if b:
                return b
    return None


def resample_write_wav(wav: np.ndarray, sr: int, out_path: Path, target_sr: int = 16000) -> None:
    if sr != target_sr:
        # simple linear resample using librosa if available, else scipy; avoid dependency if possible
        try:
            import librosa
            wav = librosa.resample(wav.astype(np.float32), orig_sr=sr, target_sr=target_sr)
        except Exception:
            pass
        sr = target_sr
    sf.write(str(out_path), wav, sr, format="WAV", subtype="PCM_16")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--split", default="train")
    parser.add_argument("--max-hours", type=float, default=0.0)
    parser.add_argument("--max-rows", type=int, default=0)
    parser.add_argument("--text-field", default="")
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    audio_dir = args.out_dir / "audio"
    audio_dir.mkdir(exist_ok=True)

    fs = HfFileSystem()
    prefix = f"datasets/{args.repo_id}/data/{args.split}-"
    files = sorted([f["name"] for f in fs.ls(f"datasets/{args.repo_id}/data") if f["name"].startswith(prefix) and f["name"].endswith(".parquet")])
    if not files:
        raise SystemExit(f"no parquet files found for {args.repo_id} split {args.split}")

    manifest_path = args.out_dir / "manifest.jsonl"
    total_dur = 0.0
    rows_written = 0

    with manifest_path.open("w", encoding="utf-8") as out_f:
        for file in files:
            if args.max_hours and total_dur / 3600 >= args.max_hours:
                break
            if args.max_rows and rows_written >= args.max_rows:
                break
            filename = Path(file).name
            local_path = Path(hf_hub_download(repo_id=args.repo_id, filename=f"data/{filename}", repo_type="dataset"))
            table = pq.read_table(local_path)
            col_names = table.column_names
            n_rows = table.num_rows

            audio_col = None
            for c in col_names:
                if c in ("audio", "utterance", "speech", "voice"):
                    audio_col = c
                    break
            if audio_col is None:
                print(f"warn: no audio column in {filename}; columns={col_names}")
                continue

            for i in range(n_rows):
                if args.max_hours and total_dur / 3600 >= args.max_hours:
                    break
                if args.max_rows and rows_written >= args.max_rows:
                    break
                row = {c: table.column(c)[i].as_py() for c in col_names}
                ab = audio_bytes(row)
                if not ab:
                    continue
                try:
                    wav, sr = sf.read(io.BytesIO(ab), dtype="float32")
                    if wav.ndim > 1:
                        wav = wav.mean(axis=1)
                except Exception as e:
                    print(f"warn: audio decode failed for row {rows_written}: {e}")
                    continue

                dur = len(wav) / sr
                text = row.get(args.text_field) if args.text_field else text_field(row)
                text = normalize_text(text)
                if not text:
                    continue

                row_id = f"{args.repo_id.replace('/', '__')}_{rows_written:07d}"
                wav_path = audio_dir / f"{row_id}.wav"
                resample_write_wav(wav, sr, wav_path)
                abs_wav = str(wav_path.resolve())

                meta = {
                    "id": row_id,
                    "repo_id": args.repo_id,
                    "audio_path": abs_wav,
                    "duration_sec": round(dur, 3),
                    "text": text,
                    "source": "huggingface_public",
                }
                out_f.write(json.dumps(meta, ensure_ascii=False) + "\n")
                rows_written += 1
                total_dur += dur
                if rows_written % 1000 == 0:
                    print(f"written {rows_written} rows {total_dur/3600:.2f}h", flush=True)

    print(f"done: {rows_written} rows, {total_dur/3600:.2f}h -> {manifest_path}")


if __name__ == "__main__":
    main()
