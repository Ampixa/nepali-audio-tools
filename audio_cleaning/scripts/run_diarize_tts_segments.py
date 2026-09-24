#!/usr/bin/env python3
import argparse
import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from host_safety import require_heavy_worker


@dataclass
class Turn:
    start: float
    end: float
    speaker: str

    @property
    def duration(self) -> float:
        return self.end - self.start


def load_env_file(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip("'\"")
        if key and key not in os.environ:
            os.environ[key] = value


def resolve_token(explicit_token: str | None, env_names: list[str]) -> str | None:
    if explicit_token:
        return explicit_token
    for name in env_names:
        token = os.environ.get(name)
        if token:
            return token
    return None


def safe_stem(path: Path) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", path.stem).strip("_") or "audio"


def safe_speaker(label: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", label).strip("_") or "speaker"


def iter_annotation_turns(annotation) -> Iterable[Turn]:
    if hasattr(annotation, "itertracks"):
        for turn, _, speaker in annotation.itertracks(yield_label=True):
            yield Turn(float(turn.start), float(turn.end), str(speaker))
        return

    for item in annotation:
        if len(item) == 2:
            turn, speaker = item
        elif len(item) >= 3:
            turn, _, speaker = item[:3]
        else:
            continue
        yield Turn(float(turn.start), float(turn.end), str(speaker))


def choose_annotation(output, prefer_exclusive: bool):
    if prefer_exclusive and hasattr(output, "exclusive_speaker_diarization"):
        return output.exclusive_speaker_diarization, "exclusive"
    if hasattr(output, "speaker_diarization"):
        return output.speaker_diarization, "regular"
    return output, "regular"


def merge_turns(turns: list[Turn], merge_gap: float) -> list[Turn]:
    merged: list[Turn] = []
    for turn in sorted(turns, key=lambda item: (item.start, item.end, item.speaker)):
        if (
            merged
            and merged[-1].speaker == turn.speaker
            and turn.start - merged[-1].end <= merge_gap
        ):
            merged[-1].end = max(merged[-1].end, turn.end)
        else:
            merged.append(Turn(turn.start, turn.end, turn.speaker))
    return merged


def split_long_turn(turn: Turn, max_duration: float) -> list[Turn]:
    if max_duration <= 0 or turn.duration <= max_duration:
        return [turn]

    chunks: list[Turn] = []
    start = turn.start
    while start < turn.end:
        end = min(start + max_duration, turn.end)
        chunks.append(Turn(start, end, turn.speaker))
        start = end
    return chunks


def ffmpeg_cut(
    source: Path,
    target: Path,
    start: float,
    duration: float,
    sample_rate: int,
    loudnorm: bool,
) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    audio_filter = [f"aresample={sample_rate}"]
    if loudnorm:
        audio_filter.append("loudnorm=I=-24:TP=-2:LRA=11")
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-nostdin",
        "-ss",
        f"{start:.3f}",
        "-t",
        f"{duration:.3f}",
        "-i",
        str(source),
        "-ac",
        "1",
        "-ar",
        str(sample_rate),
        "-af",
        ",".join(audio_filter),
        str(target),
    ]
    subprocess.run(cmd, check=True)


def write_manual_rttm(path: Path, source_stem: str, turns: list[Turn]) -> None:
    with path.open("w", encoding="utf-8") as rttm:
        for turn in turns:
            rttm.write(
                "SPEAKER "
                f"{source_stem} 1 {turn.start:.3f} {turn.duration:.3f} "
                f"<NA> <NA> {safe_speaker(turn.speaker)} <NA> <NA>\n"
            )


def instantiate_pipeline(model: str, token: str | None, device: str):
    import torch
    from pyannote.audio import Pipeline

    try:
        pipeline = Pipeline.from_pretrained(model, token=token)
    except TypeError:
        pipeline = Pipeline.from_pretrained(model, use_auth_token=token)

    if device == "auto":
        if torch.cuda.is_available():
            device = "cuda"
        elif getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
            device = "mps"
        else:
            device = "cpu"
    pipeline.to(torch.device(device))
    return pipeline, device


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Diarize cleaned audio and export speaker-labeled TTS segments."
    )
    parser.add_argument("audio", nargs="+", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--model",
        default="pyannote/speaker-diarization-community-1",
        help="pyannote pipeline id or local pipeline path.",
    )
    parser.add_argument("--env-file", type=Path, default=Path.home() / ".fmw")
    parser.add_argument("--token")
    parser.add_argument(
        "--token-env",
        action="append",
        default=["HF_TOKEN", "HUGGINGFACE_TOKEN", "HUGGING_FACE_HUB_TOKEN"],
    )
    parser.add_argument("--device", required=True, choices=["cuda", "mps", "cpu"])
    parser.add_argument("--num-speakers", type=int)
    parser.add_argument("--min-speakers", type=int)
    parser.add_argument("--max-speakers", type=int)
    parser.add_argument("--regular", action="store_true", help="Do not prefer exclusive diarization.")
    parser.add_argument("--min-duration", type=float, default=1.2)
    parser.add_argument("--max-duration", type=float, default=14.0)
    parser.add_argument("--merge-gap", type=float, default=0.25)
    parser.add_argument("--pad", type=float, default=0.03)
    parser.add_argument("--sample-rate", type=int, default=24000)
    parser.add_argument("--no-loudnorm", action="store_true")
    parser.add_argument(
        "--speaker-scope",
        choices=["file", "label"],
        default="file",
        help="Use file-scoped speaker IDs by default because pyannote labels are local to each file.",
    )
    parser.add_argument("--text", default="", help="Optional placeholder text for every manifest row.")
    args = parser.parse_args()

    require_heavy_worker("pyannote cleaned-audio diarization")

    load_env_file(args.env_file)
    token = resolve_token(args.token, args.token_env)

    args.out.mkdir(parents=True, exist_ok=True)
    rttm_dir = args.out / "rttm"
    segment_root = args.out / "segments"
    manifest_path = args.out / "tts_manifest.jsonl"
    tsv_path = args.out / "segments.tsv"

    pipeline, device = instantiate_pipeline(args.model, token, args.device)

    diarization_kwargs = {}
    for key in ("num_speakers", "min_speakers", "max_speakers"):
        value = getattr(args, key)
        if value is not None:
            diarization_kwargs[key] = value

    with manifest_path.open("w", encoding="utf-8") as manifest, tsv_path.open(
        "w", encoding="utf-8"
    ) as tsv:
        tsv.write(
            "audio_filepath\tspeaker_id\tduration\tstart\tend\tsource_audio\ttext\n"
        )

        for audio_path in args.audio:
            audio_path = audio_path.expanduser().resolve()
            stem = safe_stem(audio_path)
            output = pipeline(str(audio_path), **diarization_kwargs)
            annotation, diarization_kind = choose_annotation(output, not args.regular)
            turns = merge_turns(list(iter_annotation_turns(annotation)), args.merge_gap)

            rttm_dir.mkdir(parents=True, exist_ok=True)
            rttm_path = rttm_dir / f"{stem}.rttm"
            if hasattr(annotation, "write_rttm"):
                with rttm_path.open("w", encoding="utf-8") as rttm:
                    annotation.write_rttm(rttm)
            else:
                write_manual_rttm(rttm_path, stem, turns)

            segment_index = 0
            for turn in turns:
                start = max(0.0, turn.start - args.pad)
                end = turn.end + args.pad
                padded = Turn(start, end, turn.speaker)
                for chunk in split_long_turn(padded, args.max_duration):
                    if chunk.duration < args.min_duration:
                        continue
                    if args.speaker_scope == "file":
                        speaker_id = safe_speaker(f"{stem}_{chunk.speaker}")
                    else:
                        speaker_id = safe_speaker(chunk.speaker)
                    segment_index += 1
                    filename = (
                        f"{stem}_{segment_index:05d}_{speaker_id}_"
                        f"{int(chunk.start * 1000):010d}_{int(chunk.end * 1000):010d}.wav"
                    )
                    target = segment_root / speaker_id / filename
                    ffmpeg_cut(
                        audio_path,
                        target,
                        chunk.start,
                        chunk.duration,
                        args.sample_rate,
                        not args.no_loudnorm,
                    )

                    row = {
                        "audio_filepath": str(target.resolve()),
                        "text": args.text,
                        "speaker_id": speaker_id,
                        "duration": round(chunk.duration, 3),
                        "start": round(chunk.start, 3),
                        "end": round(chunk.end, 3),
                        "source_audio": str(audio_path),
                        "source_stem": stem,
                        "sample_rate": args.sample_rate,
                        "diarization_model": args.model,
                        "diarization_kind": diarization_kind,
                        "device": device,
                    }
                    manifest.write(json.dumps(row, ensure_ascii=False) + "\n")
                    tsv.write(
                        "\t".join(
                            [
                                row["audio_filepath"],
                                row["speaker_id"],
                                f'{row["duration"]:.3f}',
                                f'{row["start"]:.3f}',
                                f'{row["end"]:.3f}',
                                row["source_audio"],
                                row["text"],
                            ]
                        )
                        + "\n"
                    )

    print(f"wrote {manifest_path}")
    print(f"wrote {tsv_path}")


if __name__ == "__main__":
    main()
