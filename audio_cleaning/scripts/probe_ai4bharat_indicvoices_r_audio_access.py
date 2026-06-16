#!/usr/bin/env python3
"""Probe one small IndicVoices-R Nepali audio row without exposing credentials."""

from __future__ import annotations

import argparse
import json
import tempfile
import urllib.parse
import urllib.request
import wave
from datetime import datetime
from pathlib import Path
from typing import Any

import soundfile as sf


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_OUT = CATALOG / "ai4bharat_indicvoices_r_audio_access_probe_20260613.json"
DEFAULT_DATASET = "ai4bharat/indicvoices_r"
DEFAULT_CONFIG = "Nepali"
DEFAULT_SPLIT = "test"


def hf_token(path: Path) -> str | None:
    if not path.exists():
        return None
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("HF_TOKEN="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return None


def dataset_server_rows(dataset: str, config: str, split: str, offset: int, length: int, token: str | None) -> dict[str, Any]:
    url = "https://datasets-server.huggingface.co/rows?" + urllib.parse.urlencode(
        {
            "dataset": dataset,
            "config": config,
            "split": split,
            "offset": str(offset),
            "length": str(length),
        }
    )
    headers = {"User-Agent": "clean-audio-access-probe/1.0"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as response:
        return json.loads(response.read().decode("utf-8"))


def media_url(src: str, token: str | None) -> str:
    if src.startswith("http://") or src.startswith("https://"):
        return src
    params = {"src": src}
    if token:
        params["token"] = token
    return "https://datasets-server.huggingface.co/assets?" + urllib.parse.urlencode(params)


def fetch_bytes(url: str, token: str | None) -> bytes:
    headers = {"User-Agent": "clean-audio-access-probe/1.0"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as response:
        return response.read()


def audio_info(blob: bytes) -> dict[str, Any]:
    with tempfile.NamedTemporaryFile(suffix=".audio") as tmp:
        tmp.write(blob)
        tmp.flush()
        info = sf.info(tmp.name)
        return {
            "format": info.format,
            "subtype": info.subtype,
            "samplerate": info.samplerate,
            "channels": info.channels,
            "frames": info.frames,
            "duration_seconds": round(float(info.frames) / float(info.samplerate), 6) if info.samplerate else 0.0,
        }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--token-file", type=Path, default=Path("~/.fmw").expanduser())
    parser.add_argument("--dataset", default=DEFAULT_DATASET)
    parser.add_argument("--config", default=DEFAULT_CONFIG)
    parser.add_argument("--split", default=DEFAULT_SPLIT)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    token = hf_token(args.token_file)
    summary: dict[str, Any] = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "dataset": args.dataset,
        "config": args.config,
        "split": args.split,
        "offset": args.offset,
        "token_present": bool(token),
        "counted_clean_hours": 0.0,
        "counting_rule": "This is a one-row access/decode probe only. It proves neither clean audio nor countable hours.",
    }
    try:
        payload = dataset_server_rows(args.dataset, args.config, args.split, args.offset, 1, token)
        row = (payload.get("rows") or [{}])[0].get("row") or {}
        audio = row.get("audio") or []
        if not audio or not isinstance(audio[0], dict) or not audio[0].get("src"):
            raise ValueError("dataset-server row did not include an audio src")
        blob = fetch_bytes(media_url(audio[0]["src"], token), token)
        info = audio_info(blob)
        metadata_duration = float(row.get("duration") or 0.0)
        summary.update(
            {
                "status": "ok",
                "row_duration_seconds": round(metadata_duration, 6),
                "audio_bytes": len(blob),
                "audio_info": info,
                "duration_delta_seconds": round(abs(metadata_duration - float(info["duration_seconds"])), 6),
                "speaker_id_present": bool(row.get("speaker_id")),
                "text_present": bool(row.get("text")),
                "scenario": row.get("scenario", ""),
                "gender": row.get("gender", ""),
                "error": "",
            }
        )
    except Exception as exc:
        summary.update(
            {
                "status": "error",
                "error": f"{type(exc).__name__}: {str(exc)[:400]}",
            }
        )
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
