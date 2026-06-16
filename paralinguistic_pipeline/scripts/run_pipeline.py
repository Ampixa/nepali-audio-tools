#!/usr/bin/env python3
"""
Batch runner for the paralinguistic pipeline.

Discovers audio files in the configured raw directory, runs the selected
stages, and produces the standard output files in data/interim/ and
data/annotations/.

Examples:
    # Run all stages on every .wav in data/raw/
    python scripts/run_pipeline.py --device cuda

    # Run only stages 2 and 3 on existing aligned segments
    python scripts/run_pipeline.py --stages 2 3 --device cuda

    # Use force-alignment stage (1b) instead of ASR stage (1)
    python scripts/run_pipeline.py --stages 1b 2 3 --manifest data/manifests/all.jsonl
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from utils import load_config  # noqa: E402


def discover_audio_files(audio_dir: Path, pattern: str) -> list[Path]:
    audio_dir = Path(audio_dir)
    files = sorted(audio_dir.glob(pattern))
    return [f for f in files if f.is_file()]


def run_stage1(
    audio_files: list[Path],
    output_jsonl: Path,
    config_path: Path,
    device: str,
    backend: str,
) -> None:
    """Run stage 1 (ASR + diarization) for each audio file and merge outputs."""
    output_jsonl.parent.mkdir(parents=True, exist_ok=True)
    tmpdir = Path(tempfile.mkdtemp(prefix="aligned_"))
    try:
        with output_jsonl.open("w", encoding="utf-8") as out_f:
            for idx, audio_path in enumerate(audio_files, 1):
                print(f"[batch] [{idx}/{len(audio_files)}] stage 1: {audio_path.name}")
                tmp_out = tmpdir / f"{audio_path.stem}.jsonl"
                cmd = [
                    sys.executable,
                    str(ROOT / "scripts" / "01_diarize_and_align.py"),
                    "--config",
                    str(config_path),
                    "--audio",
                    str(audio_path),
                    "--output",
                    str(tmp_out),
                    "--asr-backend",
                    backend,
                    "--device",
                    device,
                ]
                subprocess.run(cmd, check=True)
                with tmp_out.open("r", encoding="utf-8") as f:
                    for line in f:
                        out_f.write(line)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    print(f"[batch] Merged aligned segments into {output_jsonl}")


def run_stage1b(
    manifest_path: Path,
    output_jsonl: Path,
    config_path: Path,
    device: str,
) -> None:
    """Run stage 1b (force-align transcripts) once for the whole manifest."""
    print(f"[batch] stage 1b: force-aligning {manifest_path}")
    cmd = [
        sys.executable,
        str(ROOT / "scripts" / "01b_force_align_transcript.py"),
        "--config",
        str(config_path),
        "--manifest",
        str(manifest_path),
        "--output",
        str(output_jsonl),
        "--device",
        device,
    ]
    subprocess.run(cmd, check=True)


def run_stage2(
    config_path: Path,
    device: str,
) -> None:
    print("[batch] stage 2: extracting events")
    cmd = [
        sys.executable,
        str(ROOT / "scripts" / "02_extract_events.py"),
        "--config",
        str(config_path),
        "--device",
        device,
    ]
    subprocess.run(cmd, check=True)


def run_stage3(
    config_path: Path,
) -> None:
    print("[batch] stage 3: merging annotations")
    cmd = [
        sys.executable,
        str(ROOT / "scripts" / "03_merge_annotations.py"),
        "--config",
        str(config_path),
    ]
    subprocess.run(cmd, check=True)


def main():
    parser = argparse.ArgumentParser(description="Batch runner for the paralinguistic pipeline.")
    parser.add_argument("--config", type=Path, default="config/default.yaml")
    parser.add_argument(
        "--stages",
        nargs="+",
        choices=["1", "1b", "2", "3", "all"],
        default=["all"],
        help="Pipeline stages to run",
    )
    parser.add_argument("--device", default="cuda", help="cuda or cpu")
    parser.add_argument(
        "--asr-backend",
        default=None,
        choices=["nemo", "whisperx"],
        help="ASR backend for stage 1",
    )
    parser.add_argument(
        "--audio-dir",
        default=None,
        help="Directory containing raw audio (stage 1)",
    )
    parser.add_argument(
        "--audio-pattern",
        default="*.wav",
        help="Glob pattern for raw audio files",
    )
    parser.add_argument(
        "--manifest",
        default=None,
        help="Transcript manifest for stage 1b",
    )
    args = parser.parse_args()

    cfg = load_config(args.config)
    stages = set(args.stages)
    if "all" in stages:
        stages = {"1", "2", "3"}

    # Stage 1 / 1b
    aligned_output = Path(cfg["extract_events"]["aligned_segments"])
    if "1b" in stages:
        manifest = Path(args.manifest or cfg.get("force_align", {}).get("manifest"))
        if not manifest.exists():
            raise FileNotFoundError(f"Manifest not found for stage 1b: {manifest}")
        run_stage1b(manifest, aligned_output, args.config, args.device)
    elif "1" in stages:
        audio_dir = Path(args.audio_dir or cfg["diarize_align"]["audio_dir"])
        audio_files = discover_audio_files(audio_dir, args.audio_pattern)
        if not audio_files:
            raise FileNotFoundError(f"No audio files found in {audio_dir}")
        backend = args.asr_backend or cfg["diarize_align"].get("asr_backend", "nemo")
        run_stage1(audio_files, aligned_output, args.config, args.device, backend)

    # Stage 2
    if "2" in stages:
        run_stage2(args.config, args.device)

    # Stage 3
    if "3" in stages:
        run_stage3(args.config)

    print("[batch] Done")


if __name__ == "__main__":
    main()
