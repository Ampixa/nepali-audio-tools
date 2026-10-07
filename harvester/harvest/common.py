"""Shared helpers: layout, logging, HF auth, audio decode, jsonl, id parsing.

Ported from ``audio_cleaning/queryable_t4_pipeline/qpipe/common.py`` so the harvester
inherits the atomic-write / fail-loud / stable-shard-key discipline that pipeline
already proved, and extended with the pieces a harvester needs (text normalisation,
hashing, Devanagari ratio).
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable, Iterator

if TYPE_CHECKING:  # numpy/soundfile are imported lazily; see decode_audio/pcm_sha256
    import numpy as np

LOG = logging.getLogger("harvest")

TARGET_SR = 16000
HARVEST_VERSION = "harvest_v1"

# Segment ids keep the shape the whole corpus already uses: yt_<11-char video id>_<seq>.
YT_ID_RE = re.compile(r"^yt_([A-Za-z0-9_-]{11})_\d+")
VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
CHANNEL_ID_RE = re.compile(r"^UC[A-Za-z0-9_-]{22}$")

# Devanagari block split by role, because the roles behave differently:
#   U+0964 danda / U+0965 double danda  -> punctuation, must be stripped when normalizing
#   U+0966-U+096F                       -> Devanagari digits
#   combining marks (Mn/Mc)             -> str.isalpha() is False for these
# Patterns are built from codepoints rather than literal characters so they survive
# copy/paste and cannot be silently altered by an editor.
def _DEV(a: int, b: int) -> str:
    """Inclusive codepoint range for use inside a character class."""
    return f"{chr(a)}-{chr(b)}"

DEVANAGARI_DANDA = chr(0x0964) + chr(0x0965)
# Devanagari letters and signs, excluding danda and digits.
DEVANAGARI_RE = re.compile(f"[{_DEV(0x0900, 0x0963)}{_DEV(0x0970, 0x097F)}]")
# Combining marks: vowel signs, virama, nukta, candrabindu. These are category Mn/Mc, so
# str.isalpha() rejects them -- counting them explicitly is what stops नेपाल from losing
# two of its five codepoints out of the letter count.
DEVANAGARI_MARK_RE = re.compile(
    f"[{_DEV(0x0900, 0x0903)}{_DEV(0x093A, 0x094F)}{_DEV(0x0951, 0x0957)}"
    f"{_DEV(0x0962, 0x0963)}]")
# Kept when normalizing: word chars plus Devanagari letters/marks/digits, but NOT the
# danda. Keeping it meant "कुरा।" and "कुरा" hashed differently and escaped text dedupe.
WORD_CHAR_RE = re.compile(
    f"[^\\w{_DEV(0x0900, 0x0963)}{_DEV(0x0966, 0x097F)}]+", re.UNICODE)


@dataclass(frozen=True)
class Layout:
    """Every path the harvester reads or writes, rooted at one work directory."""

    work: Path

    @property
    def db_path(self) -> Path:
        return self.work / "state.db"

    @property
    def audio(self) -> Path:
        return self.work / "audio"

    @property
    def captions(self) -> Path:
        return self.work / "captions"

    @property
    def models(self) -> Path:
        return self.work / "models"

    @property
    def diar(self) -> Path:
        return self.work / "diar"

    @property
    def segments(self) -> Path:
        return self.work / "segments"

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
    def reports(self) -> Path:
        return self.work / "reports"

    @property
    def logs(self) -> Path:
        return self.work / "logs"

    def video_audio(self, video_id: str) -> Path:
        """Audio for one video, fanned out by id prefix to keep directories small."""
        return self.audio / video_id[:2] / video_id

    def video_captions(self, video_id: str) -> Path:
        return self.captions / video_id[:2] / video_id

    def ensure(self) -> None:
        for d in (self.audio, self.captions, self.models, self.diar, self.segments,
                  self.enrich, self.embeds, self.speakers, self.out, self.reports, self.logs):
            d.mkdir(parents=True, exist_ok=True)


def setup_logging(log_file: Path | None = None, level: int = logging.INFO) -> None:
    fmt = "%(asctime)s %(levelname)s %(name)s: %(message)s"
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))
    logging.basicConfig(level=level, format=fmt, handlers=handlers, force=True)


def get_hf_token() -> str:
    """HF token from HF_TOKEN env, the hub login cache, or ~/.fmw. Fails loudly."""
    from huggingface_hub import get_token

    token = os.environ.get("HF_TOKEN") or get_token()
    if not token:
        fmw = Path.home() / ".fmw"
        if fmw.exists():
            for line in fmw.read_text(encoding="utf-8").splitlines():
                if line.startswith("HF_TOKEN="):
                    token = line.split("=", 1)[1].strip()
                    break
    if not token:
        raise RuntimeError(
            "No Hugging Face token. Export HF_TOKEN=<token>, run `hf auth login`, "
            "or put HF_TOKEN=<token> in ~/.fmw."
        )
    return token


def get_youtube_api_key() -> str | None:
    """YouTube Data API v3 key, or None. Discovery degrades to yt-dlp without it."""
    key = os.environ.get("YOUTUBE_API_KEY")
    if key:
        return key
    fmw = Path.home() / ".fmw"
    if fmw.exists():
        for line in fmw.read_text(encoding="utf-8").splitlines():
            if line.startswith("YOUTUBE_API_KEY="):
                return line.split("=", 1)[1].strip() or None
    return None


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
    """Atomic: write to .tmp then replace, so a crash never leaves a half file."""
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


def video_id_from_segment_id(seg_id: str) -> str | None:
    m = YT_ID_RE.match(seg_id or "")
    return m.group(1) if m else None


def segment_id(video_id: str, index: int) -> str:
    return f"yt_{video_id}_{index:06d}"


def decode_audio(blob: bytes, target_sr: int = TARGET_SR) -> tuple["np.ndarray", int]:
    """Decode FLAC/Opus/WAV bytes to mono float32 at target_sr. Raises on failure."""
    import numpy as np
    import soundfile as sf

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
    return {"flac": "flac", "opus": "opus", "wav": "wav", "ogg": "ogg",
            "m4a": "m4a", "mp3": "mp3", "webm": "webm"}.get(ext, "unknown")


def gpu_count() -> int:
    try:
        import torch

        return torch.cuda.device_count() if torch.cuda.is_available() else 0
    except ImportError:
        return 0


# --- text helpers -------------------------------------------------------------

def normalize_text(value: str | None) -> str:
    """NFKC, strip punctuation to spaces, collapse whitespace, lowercase.

    Same shape as run_fastconformer_space_text_match_sample.py:41, so CER numbers
    computed here are comparable with the ones already in the catalog.
    """
    if not value:
        return ""
    text = unicodedata.normalize("NFKC", value)
    text = WORD_CHAR_RE.sub(" ", text)
    return " ".join(text.split()).lower()


def text_sha1(value: str | None) -> str:
    """Stable hash of normalized text, for the dedupe index."""
    return hashlib.sha1(normalize_text(value).encode("utf-8")).hexdigest()


def devanagari_ratio(value: str | None) -> float:
    """Share of script-bearing characters that are Devanagari.

    Combining marks count. `str.isalpha()` is False for Devanagari vowel signs (category
    Mn), so a naive `isalpha()` denominator counts every Latin character but drops two of
    the five codepoints in नेपाल -- systematically understating the Devanagari share and
    wrongly rejecting Nepali text at the 0.55 caption threshold.

    Devanagari digits are excluded from both sides, so "2081" vs "२०८१" does not move it.
    """
    if not value:
        return 0.0
    dev = sum(1 for c in value if DEVANAGARI_RE.match(c) or DEVANAGARI_MARK_RE.match(c))
    other = sum(1 for c in value
                if c.isalpha() and not DEVANAGARI_RE.match(c)
                and not DEVANAGARI_MARK_RE.match(c))
    total = dev + other
    return dev / total if total else 0.0


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as fh:
        while block := fh.read(chunk):
            sha.update(block)
    return sha.hexdigest()


def pcm_sha256(wav: "np.ndarray") -> str:
    """Hash decoded PCM, not the container.

    Mirrors audit_k2_tts_handoff_audio_fingerprints.py:93 (which skips the WAV header)
    but works on an in-memory array, so the same segment hashes identically whether it
    arrived as FLAC, Opus or WAV.
    """
    import numpy as np

    pcm = np.clip(wav, -1.0, 1.0)
    return hashlib.sha256((pcm * 32767.0).astype("<i2").tobytes()).hexdigest()


def hours(seconds: float) -> float:
    return round(seconds / 3600.0, 6)
