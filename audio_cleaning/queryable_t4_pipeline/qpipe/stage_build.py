"""Stage 5: canonical queryable shards = raw shard + enrichment + speaker columns.

Audio bytes are carried through untouched (FLAC stays FLAC, Opus stays Opus; the codec is
recorded in `audio_codec`). Every non-audio column is also written to
out/<key>/meta/segments_metadata.parquet so the corpus is queryable without touching the
audio shards. With --upload each shard is uploaded right after it is written, verified by
size on the Hub, then deleted locally (disk stays ~1 shard above the raw download).
"""

from __future__ import annotations

import collections
import json
import logging
import time
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from .common import (DATASETS, ENRICHMENT_VERSION, Layout, audio_codec_from_path, get_hf_token,
                     list_raw_shards, read_jsonl, shard_key, write_json)

LOG = logging.getLogger("qpipe.build")

NEWS_CHANNEL_HINTS = ("kantipur", "nepal television", "ntv", "ap1", "himalaya tv", "bbc", "setopati",
                      "onlinekhabar", "galaxy 4k", "news24", "ratopati", "nepal press", "nepalpress",
                      "shilapatra", "prime times", "image channel", "mountain tv", "ukaalo", "thaha news",
                      "news", "khabar", "samachar")
FILLER_TOKENS = {"uh", "um", "ah", "hmm", "अ", "उम", "हँ", "ए", "अँ", "अम"}
NVV_THRESHOLD = 0.30
MUSIC_NOISY_THRESHOLD = 0.20
SNR_CLEAN_DB, SNR_MODERATE_DB = 25.0, 12.0

META_ONLY_COLUMNS_DROPPED = ("audio",)

SCHEMA = pa.schema([
    ("id", pa.string()),
    ("audio", pa.struct([("bytes", pa.binary()), ("path", pa.string())])),
    ("audio_codec", pa.string()),
    ("sampling_rate", pa.int32()),
    ("upstream", pa.string()),
    ("text", pa.string()),
    ("reference_text", pa.string()),
    ("duration_sec", pa.float32()),
    ("source", pa.string()),
    ("license", pa.string()),
    ("speaker_global_id", pa.string()),
    ("speaker_video_local_id", pa.string()),
    ("who_quality", pa.string()),
    ("gender", pa.string()),
    ("gender_conf", pa.float32()),
    ("f0_median_hz", pa.float32()),
    ("speaker_total_hours", pa.float32()),
    ("style", pa.string()),
    ("genre", pa.string()),
    ("laughter", pa.bool_()),
    ("breath", pa.bool_()),
    ("throatclear", pa.bool_()),
    ("cough", pa.bool_()),
    ("has_filler", pa.bool_()),
    ("laughter_score", pa.float32()),
    ("breath_score", pa.float32()),
    ("throatclear_score", pa.float32()),
    ("cough_score", pa.float32()),
    ("cleanliness", pa.string()),
    ("tier", pa.string()),
    ("snr_proxy_db", pa.float32()),
    ("music_score", pa.float32()),
    ("noise_score", pa.float32()),
    ("speech_score", pa.float32()),
    ("silence_ratio", pa.float32()),
    ("clipping_ratio", pa.float32()),
    ("channel", pa.string()),
    ("channel_id", pa.string()),
    ("video_id", pa.string()),
    ("source_url", pa.string()),
    ("title", pa.string()),
    ("caption_lang", pa.string()),
    ("caption_kind", pa.string()),
    ("upload_date", pa.string()),
    ("segment_start_sec", pa.float32()),
    ("segment_end_sec", pa.float32()),
    ("enrichment_version", pa.string()),
])


def style_for(channel: str | None) -> str:
    c = (channel or "").lower()
    return "news_formal_read" if any(h in c for h in NEWS_CHANNEL_HINTS) else "spontaneous_conversational"


def genre_for(style: str) -> str:
    return "news" if style == "news_formal_read" else "podcast_conversational"


def cleanliness_for(snr_db: float | None, music: float | None) -> str:
    if music is not None and music >= MUSIC_NOISY_THRESHOLD:
        return "noisy"
    if snr_db is None:
        return "noisy"
    if snr_db >= SNR_CLEAN_DB:
        return "clean"
    if snr_db >= SNR_MODERATE_DB:
        return "moderate"
    return "noisy"


def has_filler(text: str | None) -> bool:
    return any(tok in FILLER_TOKENS for tok in (text or "").lower().split())


def _load_shard_enrichment(layout: Layout, skey: str) -> dict[str, dict]:
    p = layout.enrich / f"{skey}.jsonl"
    if not (layout.enrich / f"{skey}.done").exists():
        raise RuntimeError(f"{skey}: enrichment not marked done; run the enrich stage")
    return {r["id"]: r for r in read_jsonl(p)}


def _load_speakers(layout: Layout, key: str) -> dict[str, dict]:
    p = layout.speakers / f"{key}_segment_speakers.jsonl"
    if not p.exists():
        raise FileNotFoundError(f"{p} missing: run the speakers stage")
    return {r["id"]: r for r in read_jsonl(p)}


def canonical_row(raw: dict, e: dict, s: dict | None, source: str) -> dict:
    audio = raw.get("audio") or {}
    if not isinstance(audio, dict):
        audio = {"bytes": audio, "path": f"{raw['id']}.flac"}
    text = raw.get("text") or raw.get("reference_text") or ""
    music, snr = e.get("music_score"), e.get("snr_proxy_db")
    clean = cleanliness_for(snr, music)
    style = style_for(raw.get("channel"))
    spk = s or {}
    return {
        "id": raw["id"],
        "audio": {"bytes": audio.get("bytes"), "path": audio.get("path")},
        "audio_codec": audio_codec_from_path(audio.get("path")),
        "sampling_rate": int(raw.get("sampling_rate") or 16000),
        "upstream": None,
        "text": text,
        "reference_text": raw.get("reference_text") or text,
        "duration_sec": float(raw.get("duration_sec") or 0.0),
        "source": source,
        "license": raw.get("license") or "internal-youtube-derived",
        "speaker_global_id": spk.get("speaker_global_id"),
        "speaker_video_local_id": spk.get("speaker_video_local_id"),
        "who_quality": "chunk-clustered" if spk else "none",
        "gender": spk.get("gender", "amb"),
        "gender_conf": spk.get("gender_conf"),
        "f0_median_hz": e.get("f0_median_hz"),
        "speaker_total_hours": spk.get("speaker_total_hours"),
        "style": style,
        "genre": genre_for(style),
        "laughter": bool((e.get("laughter_score") or 0) >= NVV_THRESHOLD),
        "breath": bool((e.get("breath_score") or 0) >= NVV_THRESHOLD),
        "throatclear": bool((e.get("throatclear_score") or 0) >= NVV_THRESHOLD),
        "cough": bool((e.get("cough_score") or 0) >= NVV_THRESHOLD),
        "has_filler": has_filler(text),
        "laughter_score": e.get("laughter_score"),
        "breath_score": e.get("breath_score"),
        "throatclear_score": e.get("throatclear_score"),
        "cough_score": e.get("cough_score"),
        "cleanliness": clean,
        "tier": "clean_tts" if clean == "clean" else "asr",
        "snr_proxy_db": snr,
        "music_score": music,
        "noise_score": e.get("noise_score"),
        "speech_score": e.get("speech_score"),
        "silence_ratio": e.get("silence_ratio"),
        "clipping_ratio": e.get("clipping_ratio"),
        "channel": raw.get("channel"),
        "channel_id": raw.get("channel_id"),
        "video_id": raw.get("video_id"),
        "source_url": raw.get("source_url"),
        "title": raw.get("title"),
        "caption_lang": raw.get("caption_lang"),
        "caption_kind": raw.get("caption_kind"),
        "upload_date": raw.get("upload_date"),
        "segment_start_sec": float(raw.get("segment_start_sec") or 0.0),
        "segment_end_sec": float(raw.get("segment_end_sec") or 0.0),
        "enrichment_version": ENRICHMENT_VERSION,
    }


class Uploader:
    def __init__(self, repo_id: str) -> None:
        from huggingface_hub import HfApi

        self.api = HfApi(token=get_hf_token())
        self.repo_id = repo_id
        self.api.create_repo(repo_id, repo_type="dataset", private=True, exist_ok=True)
        LOG.info("publishing to https://huggingface.co/datasets/%s", repo_id)

    def upload(self, local: Path, path_in_repo: str) -> None:
        size = local.stat().st_size
        for attempt in range(1, 4):
            try:
                self.api.upload_file(path_or_fileobj=str(local), repo_id=self.repo_id, repo_type="dataset",
                                     path_in_repo=path_in_repo)
                info = self.api.get_paths_info(self.repo_id, [path_in_repo], repo_type="dataset")
                remote = int(getattr(info[0], "size", 0) or 0) if info else 0
                if remote != size:
                    raise RuntimeError(f"{path_in_repo}: remote size {remote} != local {size}")
                LOG.info("uploaded %s (%.2f GB)", path_in_repo, size / 1e9)
                return
            except Exception as exc:  # retried, then raised
                LOG.warning("upload %s attempt %d failed: %s: %s", path_in_repo, attempt, type(exc).__name__, exc)
                if attempt == 3:
                    raise
                time.sleep(20 * attempt)


def build_dataset(layout: Layout, key: str, upload: bool, keep_local: bool, batch_size: int,
                  publish_repo: str | None) -> dict:
    spec = DATASETS[key]
    source = spec["source"]
    speakers = _load_speakers(layout, key)
    out_root = layout.out / key
    (out_root / "meta").mkdir(parents=True, exist_ok=True)
    uploader = Uploader(publish_repo or spec["publish_repo"]) if upload else None
    meta_tables: list[pa.Table] = []
    stats = {"rows": 0, "hours": 0.0, "missing_enrichment": 0, "missing_speaker": 0, "decode_failed_rows": 0,
             "shards": 0}
    counters: dict[str, collections.Counter] = {k: collections.Counter() for k in ("cleanliness", "tier", "gender", "audio_codec")}
    meta_cols = [f.name for f in SCHEMA if f.name not in META_ONLY_COLUMNS_DROPPED]
    for shard in list_raw_shards(layout, key):
        skey = shard_key(layout, key, shard)
        rel = shard.relative_to(layout.raw_dataset(key))
        out_path = out_root / rel
        marker = out_root / "meta" / f"{skey}.built.json"
        if marker.exists():
            LOG.info("%s: already built, reusing meta", skey)
            meta_tables.append(pq.read_table(out_root / "meta" / f"{skey}.meta.parquet"))
            prev = json.loads(marker.read_text())
            for k in ("rows", "hours", "missing_enrichment", "missing_speaker", "decode_failed_rows"):
                stats[k] += prev[k]
            stats["shards"] += 1
            continue
        enrich = _load_shard_enrichment(layout, skey)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        writer = pq.ParquetWriter(out_path, SCHEMA, compression="zstd")
        shard_stats = {"rows": 0, "hours": 0.0, "missing_enrichment": 0, "missing_speaker": 0, "decode_failed_rows": 0}
        meta_rows: list[dict] = []
        pf = pq.ParquetFile(shard)
        for batch in pf.iter_batches(batch_size=batch_size):
            rows_out = []
            for raw in batch.to_pylist():
                e = enrich.get(raw["id"])
                if e is None:
                    shard_stats["missing_enrichment"] += 1
                    continue  # never publish a row without its quality contract
                if not e.get("decode_ok", False):
                    shard_stats["decode_failed_rows"] += 1
                    continue
                s = speakers.get(raw["id"])
                if s is None:
                    shard_stats["missing_speaker"] += 1
                row = canonical_row(raw, e, s, source)
                rows_out.append(row)
                meta_rows.append({k: v for k, v in row.items() if k != "audio"})
                shard_stats["rows"] += 1
                shard_stats["hours"] += row["duration_sec"] / 3600
                for k in counters:
                    counters[k][row[k]] += 1
            if rows_out:
                writer.write_table(pa.Table.from_pylist(rows_out, schema=SCHEMA))
        writer.close()
        if shard_stats["missing_enrichment"] > 0:
            LOG.warning("%s: %d raw rows had no enrichment row", skey, shard_stats["missing_enrichment"])
        meta_t = pa.Table.from_pylist(meta_rows, schema=pa.schema([SCHEMA.field(c) for c in meta_cols]))
        pq.write_table(meta_t, out_root / "meta" / f"{skey}.meta.parquet", compression="zstd")
        meta_tables.append(meta_t)
        if uploader is not None:
            uploader.upload(out_path, str(rel))
            if not keep_local:
                out_path.unlink()
        write_json(marker, shard_stats)
        for k, v in shard_stats.items():
            stats[k] += v
        stats["shards"] += 1
        LOG.info("%s: built %s", skey, shard_stats)

    meta_all = pa.concat_tables(meta_tables)
    meta_path = out_root / "meta" / "segments_metadata.parquet"
    pq.write_table(meta_all, meta_path, compression="zstd")
    spk_src = layout.speakers / f"{key}_speakers.parquet"
    spk_path = out_root / "meta" / "speakers.parquet"
    spk_path.write_bytes(spk_src.read_bytes())
    stats["hours"] = round(stats["hours"], 2)
    stats.update({k: dict(c) for k, c in counters.items()})
    stats["speakers"] = pq.ParquetFile(spk_path).metadata.num_rows
    write_json(out_root / "meta" / "build_stats.json", stats)
    card = _dataset_card(key, stats, uploader.repo_id if uploader else spec["publish_repo"])
    (out_root / "README.md").write_text(card, encoding="utf-8")
    if uploader is not None:
        uploader.upload(meta_path, "meta/segments_metadata.parquet")
        uploader.upload(spk_path, "meta/speakers.parquet")
        uploader.upload(out_root / "meta" / "build_stats.json", "meta/build_stats.json")
        uploader.upload(out_root / "README.md", "README.md")
    LOG.info("%s: build complete %s", key, stats)
    return stats


def _dataset_card(key: str, stats: dict, repo: str) -> str:
    spec = DATASETS[key]
    return f"""---
license: other
language: ne
tags: [nepali, asr, speech, queryable, proprietary]
---
# {repo}

Queryable re-publication of `{spec['repo']}` ({stats['rows']} segments / {stats['hours']} h) with the
canonical who/how/quality columns (see `audio_cleaning/paralinguistic_pipeline/QUERYABLE_DATASET_SPEC.md`).
Audio bytes are unchanged from the raw drop (`audio_codec` column: {stats.get('audio_codec')}).
Query `meta/segments_metadata.parquet` (all columns except audio) or `meta/speakers.parquet` without
downloading audio shards.

- speakers: {stats.get('speakers')} (`who_quality=chunk-clustered`: ECAPA within-video then within-channel
  clustering; not linked to other corpora)
- cleanliness rows: {stats.get('cleanliness')}
- tier rows: {stats.get('tier')}
- gender rows (per-speaker f0 majority vote, `amb` = insufficient/split votes): {stats.get('gender')}
- rows dropped: missing enrichment {stats['missing_enrichment']}, undecodable audio {stats['decode_failed_rows']}
- enrichment: `{ENRICHMENT_VERSION}` (AST sigmoid music/noise/NVV, SNR proxy, parselmouth f0)

Not an ASR-eligibility claim: rights, transcript calibration and dedup gates in GOAL.md are separate.
"""


def run(layout: Layout, keys: list[str], upload: bool = False, keep_local: bool = False,
        batch_size: int = 256, publish_repos: dict[str, str] | None = None) -> dict:
    layout.ensure()
    out = {}
    for key in keys:
        out[key] = build_dataset(layout, key, upload, keep_local, batch_size,
                                 (publish_repos or {}).get(key))
    write_json(layout.out / "build_summary.json", out)
    return out
