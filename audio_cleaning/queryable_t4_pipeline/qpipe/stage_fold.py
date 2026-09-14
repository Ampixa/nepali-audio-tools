"""Stage 6: fold the new metadata into a v7 CANDIDATE of the unified queryable index.

Inputs: pinned v6 segments + speakers (from voidash/nepali-speech-corpus-v4), plus500
metadata (remote column projection, cached), and the new segments_metadata parquets.
The v6 payload is copied verbatim (never rewritten). New rows are mapped onto the v6
columns plus lineage extras. Rows whose id or parsed video_id already exist in the index are
excluded by default (`overlap_policy=exclude`) and counted in the summary.

This is inventory bookkeeping only: `asr_eligible_hours` is left null because the
rights/transcript/dedup contract (GOAL.md) is not evaluated here.
"""

from __future__ import annotations

import collections
import logging
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from .common import (DATASETS, PLUS500_REPO, Layout, get_hf_token, video_id_from_segment_id,
                     write_json)

LOG = logging.getLogger("qpipe.fold")

V6_SEG_COLS = ["id", "source", "tier", "who_quality", "audio_available", "audio_ref", "text",
               "duration_sec", "speaker_global_id", "gender", "genre", "music_score", "music_heavy",
               "snr_proxy_db", "cleanliness"]
EXTRA_COLS = ["video_id", "channel_id", "style", "index_lineage"]
OUT_SCHEMA = pa.schema([
    ("id", pa.string()), ("source", pa.string()), ("tier", pa.string()), ("who_quality", pa.string()),
    ("audio_available", pa.bool_()), ("audio_ref", pa.string()), ("text", pa.string()),
    ("duration_sec", pa.float64()), ("speaker_global_id", pa.string()), ("gender", pa.string()),
    ("genre", pa.string()), ("music_score", pa.float64()), ("music_heavy", pa.bool_()),
    ("snr_proxy_db", pa.float64()), ("cleanliness", pa.string()),
    ("video_id", pa.string()), ("channel_id", pa.string()), ("style", pa.string()),
    ("index_lineage", pa.string()),
])
SPK_SCHEMA = pa.schema([
    ("speaker_global_id", pa.string()), ("tier", pa.string()), ("source", pa.string()),
    ("who_quality", pa.string()), ("gender", pa.string()), ("total_hours", pa.float64()),
    ("n_segs", pa.int64()), ("genre", pa.string()), ("index_lineage", pa.string()),
])
PLUS500_META_COLS = ["id", "text", "duration_sec", "speaker_global_id", "gender", "speaker_total_hours",
                     "style", "cleanliness", "snr_proxy_db", "music_score", "video_id", "channel_id"]


def _v6_tables(layout: Layout) -> tuple[pa.Table, pa.Table]:
    base = layout.raw / "v6" / "data"
    seg, spk = base / "segments.parquet", base / "speakers.parquet"
    for p in (seg, spk):
        if not p.exists():
            raise FileNotFoundError(f"{p} missing: run download with v6")
    return pq.read_table(seg), pq.read_table(spk)


def _plus500_meta(layout: Layout) -> pa.Table:
    cache = layout.audit / "plus500_meta.parquet"
    if cache.exists():
        return pq.read_table(cache)
    import fsspec
    from huggingface_hub import HfApi

    token = get_hf_token()
    fs = fsspec.filesystem("hf", token=token)
    files = sorted(s.rfilename for s in HfApi(token=token).dataset_info(PLUS500_REPO).siblings
                   if s.rfilename.endswith(".parquet"))
    parts = []
    for f in files:
        with fs.open(f"datasets/{PLUS500_REPO}/{f}", "rb") as fh:
            parts.append(pq.ParquetFile(fh).read(columns=PLUS500_META_COLS))
        LOG.info("plus500 meta: %s", f)
    t = pa.concat_tables(parts)
    pq.write_table(t, cache, compression="zstd")
    return t


def _rows_from_plus500(t: pa.Table) -> list[dict]:
    out = []
    for r in t.to_pylist():
        clean = r.get("cleanliness") or "noisy"
        style = r.get("style") or "spontaneous_conversational"
        out.append({
            "id": r["id"], "source": "youtube_plus500", "tier": "clean_tts" if clean == "clean" else "asr",
            "who_quality": "video-diarized", "audio_available": False, "audio_ref": f"ext:{PLUS500_REPO}",
            "text": r.get("text"), "duration_sec": float(r.get("duration_sec") or 0),
            "speaker_global_id": r.get("speaker_global_id"), "gender": r.get("gender"),
            "genre": "news" if style == "news_formal_read" else "podcast_conversational",
            "music_score": r.get("music_score"),
            "music_heavy": None if r.get("music_score") is None else bool(r["music_score"] >= 0.5),
            "snr_proxy_db": r.get("snr_proxy_db"), "cleanliness": clean,
            "video_id": r.get("video_id"), "channel_id": r.get("channel_id"), "style": style,
            "index_lineage": "plus500_v1",
        })
    return out


def _rows_from_new(layout: Layout, key: str, publish_repo: str) -> list[dict]:
    p = layout.out / key / "meta" / "segments_metadata.parquet"
    if not p.exists():
        raise FileNotFoundError(f"{p} missing: run the build stage for {key}")
    out = []
    for r in pq.read_table(p).to_pylist():
        out.append({
            "id": r["id"], "source": r["source"], "tier": r["tier"], "who_quality": r["who_quality"],
            "audio_available": False, "audio_ref": f"ext:{publish_repo}", "text": r["text"],
            "duration_sec": float(r["duration_sec"] or 0), "speaker_global_id": r["speaker_global_id"],
            "gender": r["gender"], "genre": r["genre"], "music_score": r["music_score"],
            "music_heavy": None if r["music_score"] is None else bool(r["music_score"] >= 0.5),
            "snr_proxy_db": r["snr_proxy_db"], "cleanliness": r["cleanliness"],
            "video_id": r["video_id"], "channel_id": r["channel_id"], "style": r["style"],
            "index_lineage": f"{key}_{r['enrichment_version']}",
        })
    return out


def _speaker_rows_new(layout: Layout, key: str) -> list[dict]:
    p = layout.speakers / f"{key}_speakers.parquet"
    rows = []
    for r in pq.read_table(p).to_pylist():
        rows.append({"speaker_global_id": r["speaker_global_id"], "tier": "asr", "source": r["source"],
                     "who_quality": r["who_quality"], "gender": r["gender"], "total_hours": r["total_hours"],
                     "n_segs": r["n_segs"], "genre": None, "index_lineage": key})
    return rows


def run(layout: Layout, keys: list[str], overlap_policy: str = "exclude", include_plus500: bool = True,
        publish_repos: dict[str, str] | None = None) -> dict:
    if overlap_policy not in ("exclude", "keep"):
        raise ValueError("overlap_policy must be exclude|keep")
    layout.ensure()
    v6_seg, v6_spk = _v6_tables(layout)
    seg_rows = []
    for r in v6_seg.to_pylist():
        r["video_id"] = video_id_from_segment_id(r["id"])
        r["channel_id"] = None
        r["style"] = None
        r["index_lineage"] = "v6"
        seg_rows.append(r)
    known_ids = set(v6_seg.column("id").to_pylist())
    known_vids = {v for v in (video_id_from_segment_id(i) for i in known_ids) if v}
    summary: dict = {"v6": {"rows": len(seg_rows), "hours": round(sum(r["duration_sec"] for r in seg_rows) / 3600, 2)},
                     "added": {}, "excluded": {}}

    def add(name: str, rows: list[dict]) -> None:
        kept, ex_id, ex_vid = [], 0, 0
        for r in rows:
            if r["id"] in known_ids:
                ex_id += 1
                if overlap_policy == "exclude":
                    continue
            elif r.get("video_id") and r["video_id"] in known_vids:
                ex_vid += 1
                if overlap_policy == "exclude":
                    continue
            kept.append(r)
        for r in kept:
            known_ids.add(r["id"])
            if r.get("video_id"):
                known_vids.add(r["video_id"])
        seg_rows.extend(kept)
        summary["added"][name] = {"rows": len(kept), "hours": round(sum(r["duration_sec"] for r in kept) / 3600, 2)}
        summary["excluded"][name] = {"id_overlap": ex_id, "video_overlap": ex_vid, "policy": overlap_policy}
        LOG.info("%s: added %d rows, excluded id=%d video=%d", name, len(kept), ex_id, ex_vid)

    spk_rows = [dict(r, index_lineage="v6") for r in v6_spk.to_pylist()]
    if include_plus500:
        add("plus500", _rows_from_plus500(_plus500_meta(layout)))
    for key in keys:
        repo = (publish_repos or {}).get(key) or DATASETS[key]["publish_repo"]
        add(key, _rows_from_new(layout, key, repo))
        spk_rows.extend(_speaker_rows_new(layout, key))

    seg_t = pa.Table.from_pylist(seg_rows, schema=OUT_SCHEMA)
    spk_t = pa.Table.from_pylist(spk_rows, schema=SPK_SCHEMA)
    ids = seg_t.column("id").to_pylist()
    if len(ids) != len(set(ids)):
        raise RuntimeError("duplicate ids in folded index; refusing to write")
    seg_out = layout.fold / "unified_queryable_v7_candidate.parquet"
    spk_out = layout.fold / "unified_speaker_index_v7_candidate.parquet"
    pq.write_table(seg_t, seg_out, compression="zstd")
    pq.write_table(spk_t, spk_out, compression="zstd")
    by_source: dict[str, float] = collections.defaultdict(float)
    by_tier: dict[str, float] = collections.defaultdict(float)
    for r in seg_rows:
        by_source[r["source"]] += r["duration_sec"] / 3600
        by_tier[r["tier"]] += r["duration_sec"] / 3600
    hours = [r["total_hours"] or 0 for r in spk_rows]
    summary.update({
        "total_rows": seg_t.num_rows,
        "inventory_hours_summed_segment_duration": round(sum(by_source.values()), 2),
        "hours_by_source": {k: round(v, 2) for k, v in sorted(by_source.items())},
        "hours_by_tier": {k: round(v, 2) for k, v in by_tier.items()},
        "speakers": spk_t.num_rows,
        "speakers_ge_5h": sum(1 for h in hours if h >= 5), "speakers_ge_10h": sum(1 for h in hours if h >= 10),
        "speakers_ge_20h": sum(1 for h in hours if h >= 20),
        "asr_eligible_hours": None,
        "note": "inventory only; ASR eligibility (rights/transcript/dedup contract) not evaluated",
        "outputs": {"segments": str(seg_out), "speakers": str(spk_out)},
    })
    write_json(layout.fold / "summary.json", summary)
    LOG.info("fold summary: %s", summary)
    return summary
