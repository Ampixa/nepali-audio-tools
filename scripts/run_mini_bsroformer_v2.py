#!/usr/bin/env python3
import argparse
from pathlib import Path

import librosa
import soundfile as sf
import torch
from transformers import AutoModel


def load_audio(path: Path) -> torch.Tensor:
    waveform, _ = librosa.load(path, sr=44100, mono=False)
    audio = torch.tensor(waveform, dtype=torch.float32)
    if audio.ndim == 1:
        audio = audio.unsqueeze(0).repeat(2, 1)
    if audio.shape[0] == 1:
        audio = audio.repeat(2, 1)
    return audio


def write_audio(path: Path, audio: torch.Tensor) -> None:
    samples = audio.detach().to(torch.float32).cpu().numpy().T
    sf.write(path, samples, 44100)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run HiDolen/Mini-BS-RoFormer-V2-46.8M and write vocal/instrumental stems."
    )
    parser.add_argument("input", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--model", default="HiDolen/Mini-BS-RoFormer-V2-46.8M")
    parser.add_argument("--batch-size", type=int, default=2)
    args = parser.parse_args()

    args.output_dir.mkdir(parents=True, exist_ok=True)
    device = "cuda" if torch.cuda.is_available() else "cpu"

    model = AutoModel.from_pretrained(args.model, trust_remote_code=True)
    model.to(device)
    model.eval()

    waveform = load_audio(args.input).to(device)
    with torch.inference_mode():
        result = model.separate(waveform, batch_size=args.batch_size, verbose=True)

    instrumental = result[0] + result[1] + result[2]
    vocals = result[3]
    write_audio(args.output_dir / "mini_bs_roformer_v2_instrumental.wav", instrumental)
    write_audio(args.output_dir / "mini_bs_roformer_v2_vocals.wav", vocals)


if __name__ == "__main__":
    main()
