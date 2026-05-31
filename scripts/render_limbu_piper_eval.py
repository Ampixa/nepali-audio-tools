#!/usr/bin/env python3
"""Render Limbu Piper evaluation WAVs from a checkpoint.

The eval manifest stores phones directly, so rendering does not depend on a
runtime G2P import.  This is useful for checkpoint watch jobs that run on the
training instance while the full training process is using the GPU.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import time
from pathlib import Path

import torch
from piper_train.vits.lightning import VitsModel
from piper_train.vits.utils import audio_float_to_int16
from piper_train.vits.wavfile import write as write_wav


SKIP_TOKENS = {"|", "."}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--dataset-config", type=Path, required=True)
    parser.add_argument("--eval-manifest", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--sample-rate", type=int, default=22050)
    parser.add_argument("--speaker", default="limbu_bible_voice")
    parser.add_argument("--noise-scale", type=float, default=0.667)
    parser.add_argument("--noise-scale-w", type=float, default=0.8)
    parser.add_argument("--length-scale", type=float, action="append", default=None)
    parser.add_argument("--device", default="cpu")
    return parser.parse_args()


def safe_tag(value: str) -> str:
    value = re.sub(r"[^A-Za-z0-9_.=-]+", "-", value).strip("-")
    return value or "sample"


def phones_to_ids(phones: str, id_map: dict[str, list[int]]) -> list[int]:
    ids = [int(id_map["^"][0])]
    missing: list[str] = []
    for token in phones.split():
        if token in SKIP_TOKENS:
            continue
        mapped = id_map.get(token)
        if mapped is None:
            missing.append(token)
            continue
        ids.extend(int(item) for item in mapped)
    ids.append(int(id_map["$"][0]))
    if missing:
        raise ValueError(f"OOV phones: {sorted(set(missing))}")
    return ids


def load_eval_rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle, delimiter="\t"))
    rows = [row for row in rows if row.get("phones") and row.get("text")]
    if not rows:
        raise SystemExit(f"no eval rows with text+phones in {path}")
    return rows


def main() -> int:
    args = parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)

    config = json.loads(args.dataset_config.read_text(encoding="utf-8"))
    id_map = config["phoneme_id_map"]
    speaker_map = config["speaker_id_map"]
    if args.speaker not in speaker_map:
        raise SystemExit(f"unknown speaker {args.speaker!r}; available={sorted(speaker_map)}")
    speaker_id = int(speaker_map[args.speaker])

    rows = load_eval_rows(args.eval_manifest)
    length_scales = args.length_scale or [1.0]
    device = torch.device(args.device)
    sid = torch.LongTensor([speaker_id]).to(device)

    print(f"loading checkpoint: {args.checkpoint}")
    model = VitsModel.load_from_checkpoint(
        str(args.checkpoint),
        dataset=None,
        weights_only=False,
        map_location=device,
    )
    model.eval()
    model.to(device)
    with torch.no_grad():
        try:
            model.model_g.dec.remove_weight_norm()
        except Exception:
            pass

    rendered: list[dict[str, str]] = []
    total = len(rows) * len(length_scales)
    done = 0
    with torch.no_grad():
        for row in rows:
            text_id = safe_tag(row.get("text_id") or row.get("id") or f"sample_{done + 1:02d}")
            ids = phones_to_ids(row["phones"], id_map)
            text_tensor = torch.LongTensor(ids).unsqueeze(0).to(device)
            text_lengths = torch.LongTensor([len(ids)]).to(device)
            for length_scale in length_scales:
                scales = [args.noise_scale, length_scale, args.noise_scale_w]
                start = time.perf_counter()
                audio = model(text_tensor, text_lengths, scales, sid=sid)
                if device.type == "cuda":
                    torch.cuda.synchronize()
                infer_sec = time.perf_counter() - start
                audio_i16 = audio_float_to_int16(audio.detach().cpu().numpy())
                out_name = f"{text_id}_ls{str(length_scale).replace('.', '_')}.wav"
                out_path = args.out_dir / out_name
                write_wav(str(out_path), args.sample_rate, audio_i16)
                duration_sec = audio_i16.shape[-1] / args.sample_rate
                rendered.append(
                    {
                        "path": str(out_path),
                        "text_id": text_id,
                        "text": row["text"],
                        "phones": row["phones"],
                        "speaker": args.speaker,
                        "speaker_id": str(speaker_id),
                        "length_scale": str(length_scale),
                        "duration_sec": f"{duration_sec:.3f}",
                        "infer_sec": f"{infer_sec:.3f}",
                    }
                )
                done += 1
                print(f"{done}/{total} {out_path.name} {duration_sec:.2f}s")

    manifest = args.out_dir / "manifest.tsv"
    with manifest.open("w", encoding="utf-8", newline="") as handle:
        fieldnames = [
            "path",
            "text_id",
            "text",
            "phones",
            "speaker",
            "speaker_id",
            "length_scale",
            "duration_sec",
            "infer_sec",
        ]
        writer = csv.DictWriter(handle, delimiter="\t", fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rendered)

    print(f"wrote {len(rendered)} wavs to {args.out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
