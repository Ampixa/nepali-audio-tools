"""Stage 2: metadata-only audit of the raw drops (no audio decoded).

Writes audit/<key>_segments_meta.parquet (every non-audio column, reused by build/fold)
and audit/audit.json (rows, hours, videos, channels, codec mix, duration quantiles,
duplicate ids, overlap against the v6 index, plus500 and each other).
"""

from __future__ import annotations

import collections
import logging
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from .common import (DATASETS, PLUS500_REPO, Layout, audio_codec_from_path, get_hf_token,
                     list_raw_shards, shard_key, video_id_from_segment_id, write_json)

LOG = logging.getLogger("qpipe.audit")

META_COLUMNS = ["id", "text", "reference_text", "duration_sec", "source", "license",
                "sampling_rate", "video_id", "source_url", "channel", "channel_id", "title",
                "caption_lang", "caption_kind", "upload_date", "segment_start_sec",
                "segment_end_sec"]


def _read_meta(shard: Path) -> pa.Table:
    pf = pq.ParquetFile(shard)
    names = set(pf.schema_arrow.names)
    cols = [c for c in META_COLUMNS if c in names]
    missing = [c for c in ("id", "video_id", "duration_sec") if c not in names]
    if missing:
        raise ValueError(f"{shard}: required columns missing: {missing}")
    audio_type = pf.schema_arrow.field("audio").type if "audio" in names else None
    if audio_type is not None and pa.types.is_struct(audio_type) and audio_type.get_field_index("path") >= 0:
        table = pf.read(columns=cols + ["audio.path"])
        # 'audio.path' comes back as a struct column named 'audio' holding only 'path'.
        paths = [v.get("path") if isinstance(v, dict) else None for v in table.column("audio").to_pylist()]
        table = table.drop(["audio"])
    else:  # plain binary audio column (plus500 style): codec unknown without decoding
        LOG.warning("%s: audio column is %s, codec left unknown", shard, audio_type)
        table = pf.read(columns=cols)
        paths = [None] * table.num_rows
    table = table.append_column("audio_codec", pa.array([audio_codec_from_path(p) for p in paths]))
    for c in META_COLUMNS:
        if c not in table.column_names:
            table = table.append_column(c, pa.nulls(table.num_rows, pa.string()))
    return table


def collect_meta(layout: Layout, key: str) -> pa.Table:
    shards = list_raw_shards(layout, key)
    tables = []
    for shard in shards:
        t = _read_meta(shard)
        t = t.append_column("shard_key", pa.array([shard_key(layout, key, shard)] * t.num_rows))
        tables.append(t)
        LOG.info("%s: %s rows=%d", key, shard.name, t.num_rows)
    table = pa.concat_tables(tables, promote_options="default")
    out = layout.audit / f"{key}_segments_meta.parquet"
    pq.write_table(table, out, compression="zstd")
    LOG.info("%s: wrote %s (%d rows)", key, out, table.num_rows)
    return table


def _summarize(key: str, t: pa.Table) -> dict:
    dur = np.asarray(t.column("duration_sec").to_pylist(), dtype=np.float64)
    ids = t.column("id").to_pylist()
    vids = t.column("video_id").to_pylist()
    dup_ids = [i for i, c in collections.Counter(ids).items() if c > 1]
    by_sub: dict[str, dict] = {}
    for sk, d in zip(t.column("shard_key").to_pylist(), dur):
        parts = sk.split("__")  # <key>__data[__<subdir>]__<shard>
        sub = parts[2] if len(parts) >= 4 else "data"
        agg = by_sub.setdefault(sub, {"rows": 0, "hours": 0.0})
        agg["rows"] += 1
        agg["hours"] += d / 3600
    for agg in by_sub.values():
        agg["hours"] = round(agg["hours"], 2)
    q = np.percentile(dur, [5, 50, 95]) if dur.size else [0, 0, 0]
    return {
        "rows": int(t.num_rows),
        "hours": round(float(dur.sum() / 3600), 2),
        "videos": len(set(v for v in vids if v)),
        "channels": len(set(c for c in t.column("channel_id").to_pylist() if c)),
        "codec_rows": dict(collections.Counter(t.column("audio_codec").to_pylist())),
        "caption_kind_rows": dict(collections.Counter(t.column("caption_kind").to_pylist())),
        "sampling_rate_rows": {str(k): v for k, v in
                               collections.Counter(t.column("sampling_rate").to_pylist()).items()},
        "duration_p5_p50_p95_max": [round(float(x), 2) for x in (*q, dur.max() if dur.size else 0)],
        "duplicate_ids": len(dup_ids),
        "duplicate_id_examples": dup_ids[:5],
        "per_subdir": by_sub,
        "id_video_mismatch": sum(1 for i, v in zip(ids, vids)
                                 if video_id_from_segment_id(i) not in (None, v)),
    }


def _v6_sets(layout: Layout) -> tuple[set[str], set[str]]:
    p = layout.raw / "v6" / "data" / "segments.parquet"
    if not p.exists():
        raise FileNotFoundError(f"{p} missing: run download with v6")
    ids = pq.read_table(p, columns=["id"]).column("id").to_pylist()
    vids = {v for v in (video_id_from_segment_id(i) for i in ids) if v}
    return set(ids), vids


def _plus500_sets(layout: Layout) -> tuple[set[str], set[str]]:
    """plus500 ids/video_ids via remote column projection (no audio bytes), cached."""
    cache = layout.audit / "plus500_ids.parquet"
    if cache.exists():
        t = pq.read_table(cache)
    else:
        import fsspec
        from huggingface_hub import HfApi

        token = get_hf_token()
        fs = fsspec.filesystem("hf", token=token)
        files = [s.rfilename for s in HfApi(token=token).dataset_info(PLUS500_REPO).siblings
                 if s.rfilename.endswith(".parquet")]
        parts = []
        for f in sorted(files):
            with fs.open(f"datasets/{PLUS500_REPO}/{f}", "rb") as fh:
                parts.append(pq.ParquetFile(fh).read(columns=["id", "video_id"]))
            LOG.info("plus500 ids: %s", f)
        t = pa.concat_tables(parts)
        pq.write_table(t, cache, compression="zstd")
    return set(t.column("id").to_pylist()), set(v for v in t.column("video_id").to_pylist() if v)


def run(layout: Layout, keys: list[str], skip_plus500: bool = False) -> dict:
    layout.ensure()
    metas = {k: collect_meta(layout, k) for k in keys}
    report: dict = {"datasets": {k: _summarize(k, t) for k, t in metas.items()}, "overlap": {}}
    v6_ids, v6_vids = _v6_sets(layout)
    p5_ids, p5_vids = (set(), set()) if skip_plus500 else _plus500_sets(layout)
    own = {k: (set(t.column("id").to_pylist()), set(v for v in t.column("video_id").to_pylist() if v))
           for k, t in metas.items()}
    for k, (ids, vids) in own.items():
        report["overlap"][k] = {
            "ids_in_v6": len(ids & v6_ids), "videos_in_v6": len(vids & v6_vids),
            "ids_in_plus500": len(ids & p5_ids), "videos_in_plus500": len(vids & p5_vids),
        }
        for k2, (ids2, vids2) in own.items():
            if k2 > k:
                report["overlap"][f"{k}__{k2}"] = {"ids": len(ids & ids2),
                                                   "videos": len(vids & vids2)}
    write_json(layout.audit / "audit.json", report)
    for k, s in report["datasets"].items():
        LOG.info("%s: rows=%d hours=%.1f videos=%d channels=%d codecs=%s dup_ids=%d", k,
                 s["rows"], s["hours"], s["videos"], s["channels"], s["codec_rows"],
                 s["duplicate_ids"])
    LOG.info("overlap: %s", report["overlap"])
    return report
