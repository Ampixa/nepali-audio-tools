#!/usr/bin/env python3
"""
Standalone NeMo ASR inference helper for the Nepali FastConformer model.

Runs inside the separate `.venv_nemo` environment so the main pipeline venv
does not need the heavy `nemo_toolkit` dependencies.

Outputs a JSON list of records:
  [{"text": "...", "words": [{"word": "...", "start": 0.12, "end": 0.34}]}]
"""
from __future__ import annotations

import argparse
import copy
import io
import json
import os
import tarfile
from pathlib import Path

import nemo.collections.asr as nemo_asr
import soundfile as sf
import torch
from huggingface_hub import hf_hub_download
from omegaconf import open_dict


def _ensure_patched_nemo(nemo_path: Path, cache_dir: Path) -> Path:
    """
    The public .nemo checkpoint was created with an older NeMo version whose
    decoding config uses `key_phrases_list`. NeMo >=2.7 expects
    `key_phrase_items_list` in the RNNT branch and `key_phrases_list` in the
    CTC branch. We create a local patched copy with both keys present.
    """
    cache_dir.mkdir(parents=True, exist_ok=True)
    patched = cache_dir / f"{nemo_path.stem}-patched{nemo_path.suffix}"
    if patched.exists() and patched.stat().st_size == nemo_path.stat().st_size:
        return patched

    print(f"[asr_nemo] Patching {nemo_path.name} for NeMo 2.7 compatibility ...")
    with tarfile.open(nemo_path, "r") as tin, tarfile.open(patched, "w") as tout:
        for member in tin.getmembers():
            if not member.isfile():
                continue
            f = tin.extractfile(member)
            data = f.read()
            if member.name.endswith("model_config.yaml"):
                text = data.decode("utf-8")
                text = text.replace(
                    "      key_phrases_list: null\n",
                    "      key_phrases_list: null\n      key_phrase_items_list: null\n",
                )
                data = text.encode("utf-8")
                member.size = len(data)
            tout.addfile(member, io.BytesIO(data))
    print(f"[asr_nemo] Patched model cached at {patched}")
    return patched


def load_model(model_name_or_path: str, device: str, cache_dir: Path | None = None):
    """Load a NeMo .nemo model (local path or HuggingFace repo id)."""
    path = Path(model_name_or_path)
    if not path.exists():
        print(f"[asr_nemo] Downloading {model_name_or_path} ...")
        nemo_file = hf_hub_download(
            repo_id=model_name_or_path,
            filename="nepali-fastconformer-hybrid.nemo",
        )
        path = Path(nemo_file)

    cache_dir = cache_dir or (Path.home() / ".cache" / "paralinguistic_pipeline" / "nemo_patched")
    path = _ensure_patched_nemo(path, cache_dir)

    print(f"[asr_nemo] Restoring NeMo model from {path}")
    model = nemo_asr.models.ASRModel.restore_from(str(path))
    model = model.to(device)
    model.eval()

    # Enable word-level timestamps in the decoder.
    decoding_cfg = copy.deepcopy(model.cfg.decoding)
    with open_dict(decoding_cfg):
        decoding_cfg.preserve_alignments = True
        decoding_cfg.compute_timestamps = True
    model.change_decoding_strategy(decoding_cfg)

    return model


def _get_time_stride(model) -> float:
    """Return duration (seconds) of one encoder output frame.

    FastConformer sub-samples the raw mel frames by ``encoder.subsampling_factor``
    (commonly 4) and the preprocessor uses ``window_stride`` (commonly 0.01 s).
    """
    preprocessor = model.cfg.preprocessor
    encoder = model.cfg.encoder
    window_stride = float(preprocessor.window_stride)
    subsampling_factor = float(
        getattr(encoder, "subsampling_factor", None)
        or getattr(encoder, "subsampling_stride", None)
        or 8
    )
    return subsampling_factor * window_stride


def transcribe_file(model, audio_path: str) -> dict:
    """Transcribe a single audio file and return text + word timestamps."""
    time_stride = _get_time_stride(model)

    hypotheses = model.transcribe([audio_path], return_hypotheses=True, batch_size=1)
    if isinstance(hypotheses, tuple):
        hypotheses = hypotheses[0]
    hyp = hypotheses[0]

    text = (hyp.text or "").strip()
    words = []
    timestamp_dict = getattr(hyp, "timestamp", None) or {}
    word_ts = timestamp_dict.get("word") or []
    for w in word_ts:
        start = int(w.get("start_offset", 0)) * time_stride
        end = int(w.get("end_offset", 0)) * time_stride
        token = w.get("word") or w.get("char", "")
        words.append({"word": token, "start": round(start, 3), "end": round(end, 3)})

    return {"text": text, "words": words}


def main():
    parser = argparse.ArgumentParser(
        description="NeMo ASR inference helper for Nepali FastConformer."
    )
    parser.add_argument("--model", required=True, help="Local .nemo path or HF repo id")
    parser.add_argument(
        "--audio_paths", required=True, help="JSON-encoded list of WAV file paths"
    )
    parser.add_argument("--output", required=True, help="Output JSON path")
    parser.add_argument(
        "--device", default="cuda" if torch.cuda.is_available() else "cpu"
    )
    args = parser.parse_args()

    model = load_model(args.model, args.device)
    paths = json.loads(args.audio_paths)

    results = [transcribe_file(model, p) for p in paths]

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    print(f"[asr_nemo] Wrote {len(results)} transcriptions to {output_path}")


if __name__ == "__main__":
    main()
