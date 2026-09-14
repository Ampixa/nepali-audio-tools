"""Shared helpers: layout, logging, HF auth, audio decode, jsonl, id parsing."""

from __future__ import annotations

import io
import json
import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Iterator

import numpy as np
import soundfile as sf

LOG = logging.getLogger("qpipe")

TARGET_SR = 16000
ENRICHMENT_VERSION = "qpipe_enrich_v1"

# Raw HF drops that lack the queryable contract. `source` is the lineage tag written
# into the canonical output (raw plus2000 rows say plain "youtube", which is ambiguous
# against the recovered-YouTube rows in the v6 index).
DATASETS: dict[str, dict[str, str]] = {
    "plus2000": {
        "repo": "voidash/nepali-youtube-plus2000-v1",
        "source": "youtube_plus2000",
        "prefix": "p2k",
        "publish_repo": "voidash/nepali-youtube-plus2000-queryable-v1",
    },
    "run3": {
        "repo": "voidash/nepali-youtube-run3-v1",
        "source": "youtube_run3",
        "prefix": "r3",
        "publish_repo": "voidash/nepali-youtube-run3-queryable-v1",
    },
}
V6_REPO = "voidash/nepali-speech-corpus-v4"
V6_FILES = ("data/segments.parquet", "data/speakers.parquet")
PLUS500_REPO = "voidash/nepali-youtube-plus500-v1"

YT_ID_RE = re.compile(r"^yt_([A-Za-z0-9_-]{11})_\d+")


@dataclass(frozen=True)
class Layout:
    """Every path the pipeline reads or writes, rooted at one work directory."""

    work: Path

    @property
    def raw(self) -> Path:
        return self.work / "raw"

    @property
    def models(self) -> Path:
        return self.work / "models"

    @property
    def audit(self) -> Path:
        return self.work / "audit"

    @property
    def enrich(self) -> Path:
        return self.work / "enrich"

    @property
    def embeds(self) -> Path:
        return self.work / "embeds"

    @property
    def speakers(self) -> Path:
        return self.work / "speakers"

    @property
    def out(self) -> Path:
        return self.work / "out"

    @property
    def fold(self) -> Path:
        return self.work / "fold"

    @property
    def logs(self) -> Path:
        return self.work / "logs"

    def raw_dataset(self, key: str) -> Path:
        return self.raw / key

    def ensure(self) -> None:
        for d in (self.raw, self.models, self.audit, self.enrich, self.embeds,
                  self.speakers, self.out, self.fold, self.logs):
            d.mkdir(parents=True, exist_ok=True)


def setup_logging(log_file: Path | None = None, level: int = logging.INFO) -> None:
    fmt = "%(asctime)s %(levelname)s %(name)s: %(message)s"
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))
    logging.basicConfig(level=level, format=fmt, handlers=handlers, force=True)


def get_hf_token() -> str:
    """HF token from HF_TOKEN env or the huggingface_hub login cache. Fails loudly."""
    from huggingface_hub import get_token

    token = os.environ.get("HF_TOKEN") or get_token()
    if not token:
        raise RuntimeError(
            "No Hugging Face token. Export HF_TOKEN=<token> (needs read access to the "
            "voidash private datasets; write access if you publish) or run `hf auth login`."
        )
    return token


def read_jsonl(path: Path) -> Iterator[dict[str, Any]]:
    with path.open(encoding="utf-8") as fh:
        for line_no, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_no}: invalid JSON: {exc}") from exc


def write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    n = 0
    with tmp.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            n += 1
    tmp.replace(path)
    return n


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def list_raw_shards(layout: Layout, key: str) -> list[Path]:
    """All parquet shards of a downloaded dataset, sorted by relative path."""
    root = layout.raw_dataset(key)
    if not root.exists():
        raise FileNotFoundError(f"{root} missing: run the download stage for {key} first")
    shards = sorted(root.glob("data/**/*.parquet"))
    if not shards:
        raise FileNotFoundError(f"no parquet shards under {root}/data")
    return shards


def shard_key(layout: Layout, key: str, shard: Path) -> str:
    """Stable per-shard key: '<dataset>__<relative path with / -> __, no suffix>'."""
    rel = shard.relative_to(layout.raw_dataset(key)).with_suffix("")
    return f"{key}__" + "__".join(rel.parts)


def video_id_from_segment_id(seg_id: str) -> str | None:
    m = YT_ID_RE.match(seg_id or "")
    return m.group(1) if m else None


def decode_audio(blob: bytes, target_sr: int = TARGET_SR) -> tuple[np.ndarray, int]:
    """Decode FLAC/Opus/WAV bytes to mono float32 at target_sr. Raises on failure."""
    data, sr = sf.read(io.BytesIO(blob), dtype="float32", always_2d=False)
    if data.ndim > 1:
        data = data.mean(axis=1)
    if data.size == 0:
        raise ValueError("decoded zero samples")
    if sr != target_sr:
        import librosa

        data = librosa.resample(data, orig_sr=sr, target_sr=target_sr)
        sr = target_sr
    return np.ascontiguousarray(data, dtype=np.float32), sr


def audio_codec_from_path(path: str | None) -> str:
    ext = (path or "").rsplit(".", 1)[-1].lower() if path and "." in path else ""
    return {"flac": "flac", "opus": "opus", "wav": "wav", "ogg": "ogg"}.get(ext, "unknown")


def gpu_count() -> int:
    try:
        import torch

        return torch.cuda.device_count() if torch.cuda.is_available() else 0
    except ImportError:
        return 0
