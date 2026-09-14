"""Stage 4: speaker units from ECAPA embeddings + gender majority vote (CPU).

Two-level clustering, deliberately conservative (the chirp2 cross-video attempt in
GOAL.md collapsed into one mega-cluster at a loose threshold):
  1. within each video: agglomerative, cosine, average linkage, distance <= within_thresh
  2. within each channel: agglomerative over per-video-speaker centroids, distance <= cross_thresh
Speakers are never merged across channels, and never linked to the v6/plus500 voices
(their centroids are not on HF). who_quality is therefore "chunk-clustered".
"""

from __future__ import annotations

import collections
import logging
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from sklearn.cluster import AgglomerativeClustering

from .common import DATASETS, Layout, read_jsonl, write_json, write_jsonl

LOG = logging.getLogger("qpipe.speakers")

GENDER_MIN_VOTES = 3
GENDER_MIN_AGREEMENT = 0.6
GENDER_MAX_CLIPS = 30


def _norm(m: np.ndarray) -> np.ndarray:
    return m / (np.linalg.norm(m, axis=-1, keepdims=True) + 1e-9)


def cluster_cosine(emb: np.ndarray, threshold: float) -> np.ndarray:
    if len(emb) == 1:
        return np.zeros(1, dtype=int)
    return AgglomerativeClustering(n_clusters=None, distance_threshold=threshold,
                                   metric="cosine", linkage="average").fit_predict(emb)


def vote_gender(votes: list[str]) -> tuple[str, float | None]:
    """Majority vote over per-clip f0 votes. 'amb' when too few or too split."""
    votes = [v for v in votes if v in ("M", "F")]
    if len(votes) < GENDER_MIN_VOTES:
        return "amb", None
    c = collections.Counter(votes)
    label, n = c.most_common(1)[0]
    conf = n / len(votes)
    return (label, conf) if conf >= GENDER_MIN_AGREEMENT else ("amb", conf)


def _load_embeddings(layout: Layout, key: str) -> tuple[list[str], list[str], np.ndarray]:
    ids, vids, embs = [], [], []
    files = sorted(layout.embeds.glob(f"{key}__*.npz"))
    if not files:
        raise FileNotFoundError(f"no embeddings for {key} under {layout.embeds}")
    for f in files:
        done = layout.enrich / (f.stem + ".done")
        if not done.exists():
            raise RuntimeError(f"{f} has no matching .done marker; enrich stage incomplete")
        z = np.load(f, allow_pickle=False)
        ids.extend(z["ids"].tolist())
        vids.extend(z["video_ids"].tolist())
        embs.append(z["emb"].astype(np.float32))
    emb = _norm(np.vstack(embs))
    if len(ids) != len(emb):
        raise RuntimeError(f"{key}: id/embedding count mismatch {len(ids)} vs {len(emb)}")
    return ids, vids, emb


def _load_enrich(layout: Layout, key: str) -> dict[str, dict]:
    rows: dict[str, dict] = {}
    for f in sorted(layout.enrich.glob(f"{key}__*.jsonl")):
        for r in read_jsonl(f):
            rows[r["id"]] = r
    if not rows:
        raise FileNotFoundError(f"no enrichment rows for {key}")
    return rows


def _channel_map(layout: Layout, key: str) -> dict[str, str]:
    meta = layout.audit / f"{key}_segments_meta.parquet"
    if not meta.exists():
        raise FileNotFoundError(f"{meta} missing: run the audit stage first")
    t = pq.read_table(meta, columns=["video_id", "channel_id"])
    out: dict[str, str] = {}
    for v, c in zip(t.column("video_id").to_pylist(), t.column("channel_id").to_pylist()):
        if v and v not in out:
            out[v] = c or ""
    return out


def run(layout: Layout, keys: list[str], within_thresh: float = 0.45,
        cross_thresh: float = 0.30, max_segments_per_video: int = 6000) -> dict:
    layout.ensure()
    summary = {}
    for key in keys:
        prefix = DATASETS[key]["prefix"]
        ids, vids, emb = _load_embeddings(layout, key)
        enrich = _load_enrich(layout, key)
        chan_of = _channel_map(layout, key)
        by_video: dict[str, list[int]] = collections.defaultdict(list)
        for i, v in enumerate(vids):
            by_video[v].append(i)
        LOG.info("%s: %d segments, %d videos", key, len(ids), len(by_video))

        # 1. within-video units
        unit_of_seg: dict[int, tuple[str, int]] = {}
        unit_centroid: dict[tuple[str, int], np.ndarray] = {}
        unit_seconds: dict[tuple[str, int], float] = collections.defaultdict(float)
        skipped_oversized = 0
        for n_done, (v, idx) in enumerate(by_video.items()):
            idx_arr = np.asarray(idx)
            if len(idx_arr) > max_segments_per_video:
                skipped_oversized += 1
                rng = np.random.default_rng(0)
                sub = rng.choice(idx_arr, size=max_segments_per_video, replace=False)
                labels_sub = cluster_cosine(emb[sub], within_thresh)
                cents = _norm(np.vstack([emb[sub][labels_sub == l].mean(0)
                                         for l in sorted(set(labels_sub))]))
                labels = np.argmax(emb[idx_arr] @ cents.T, axis=1)
            else:
                labels = cluster_cosine(emb[idx_arr], within_thresh)
            for i, lab in zip(idx_arr, labels):
                unit_of_seg[int(i)] = (v, int(lab))
                unit_seconds[(v, int(lab))] += float(enrich.get(ids[i], {}).get("duration_sec") or 0)
            for lab in set(labels.tolist()):
                unit_centroid[(v, lab)] = _norm(emb[idx_arr][labels == lab].mean(0))
            if n_done % 500 == 0:
                LOG.info("%s: within-video clustering %d/%d", key, n_done, len(by_video))

        # 2. cross-video within channel
        units_by_channel: dict[str, list[tuple[str, int]]] = collections.defaultdict(list)
        for u in unit_centroid:
            units_by_channel[chan_of.get(u[0], "")].append(u)
        gid_of_unit: dict[tuple[str, int], str] = {}
        n_global = 0
        for ch, units in units_by_channel.items():
            cents = np.vstack([unit_centroid[u] for u in units])
            if ch:
                labels = cluster_cosine(cents, cross_thresh)
            else:  # unknown channel: never merge across videos
                labels = np.arange(len(units))
            local: dict[int, str] = {}
            for u, lab in zip(units, labels):
                if lab not in local:
                    local[lab] = f"{prefix}_{ch or 'nochan'}_g{len(local):04d}"
                    n_global += 1
                gid_of_unit[u] = local[lab]

        # 3. per-speaker hours + gender vote
        spk_seconds: dict[str, float] = collections.defaultdict(float)
        spk_nseg: dict[str, int] = collections.defaultdict(int)
        spk_clips: dict[str, list[tuple[float, str]]] = collections.defaultdict(list)
        spk_channel: dict[str, str] = {}
        spk_videos: dict[str, set] = collections.defaultdict(set)
        seg_rows = []
        for i, seg_id in enumerate(ids):
            unit = unit_of_seg[i]
            gid = gid_of_unit[unit]
            e = enrich.get(seg_id)
            if e is None:
                raise RuntimeError(f"{key}: segment {seg_id} has an embedding but no enrichment row")
            dur = float(e.get("duration_sec") or 0)
            spk_seconds[gid] += dur
            spk_nseg[gid] += 1
            spk_videos[gid].add(unit[0])
            spk_channel.setdefault(gid, chan_of.get(unit[0], ""))
            if e.get("f0_vote") in ("M", "F"):
                spk_clips[gid].append((dur, e["f0_vote"]))
            seg_rows.append({"id": seg_id, "speaker_global_id": gid,
                             "speaker_video_local_id": f"{unit[0]}:S{unit[1]:02d}"})
        spk_gender: dict[str, tuple[str, float | None]] = {}
        for gid, clips in spk_clips.items():
            votes = [g for _, g in sorted(clips, reverse=True)[:GENDER_MAX_CLIPS]]
            spk_gender[gid] = vote_gender(votes)
        for r in seg_rows:
            g, conf = spk_gender.get(r["speaker_global_id"], ("amb", None))
            r["gender"] = g
            r["gender_conf"] = conf
            r["speaker_total_hours"] = round(spk_seconds[r["speaker_global_id"]] / 3600, 4)
        write_jsonl(layout.speakers / f"{key}_segment_speakers.jsonl", seg_rows)

        spk_table = pa.Table.from_pylist([{
            "speaker_global_id": gid, "source": DATASETS[key]["source"],
            "who_quality": "chunk-clustered", "channel_id": spk_channel.get(gid, ""),
            "gender": spk_gender.get(gid, ("amb", None))[0],
            "gender_conf": spk_gender.get(gid, ("amb", None))[1],
            "total_hours": round(sec / 3600, 4), "n_segs": spk_nseg[gid],
            "n_videos": len(spk_videos[gid]),
        } for gid, sec in spk_seconds.items()])
        pq.write_table(spk_table, layout.speakers / f"{key}_speakers.parquet", compression="zstd")

        hours = np.asarray([s / 3600 for s in spk_seconds.values()])
        summary[key] = {
            "segments": len(ids), "videos": len(by_video), "video_units": len(unit_centroid),
            "speakers": n_global, "videos_subsampled_for_clustering": skipped_oversized,
            "speakers_ge_2h": int((hours >= 2).sum()), "speakers_ge_5h": int((hours >= 5).sum()),
            "speakers_ge_10h": int((hours >= 10).sum()), "max_speaker_hours": round(float(hours.max()), 2),
            "gender_rows": dict(collections.Counter(r["gender"] for r in seg_rows)),
            "within_thresh": within_thresh, "cross_thresh": cross_thresh,
        }
        LOG.info("%s: %s", key, summary[key])
    write_json(layout.speakers / "summary.json", summary)
    return summary
