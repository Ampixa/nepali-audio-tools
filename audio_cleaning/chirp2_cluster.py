#!/usr/bin/env python3
"""Cross-video speaker merge for chirp2 — chunk-level, CHECKPOINTED (resume-safe).

chirp2 is only fixed ~20s chunks (full videos gone, transcripts chunk-level), so we can't
diarize. Two-stage ECAPA clustering on the chunks:
  Phase 1 (embed, resumable): per video, embed a 4s excerpt of each chunk -> embeds/<vid>.npz
  Phase 2 (cluster): within-video agglomerative -> per-video speakers; then cross-video
                     agglomerative on the centroids -> global speakers.

Phase 1 checkpoints per video so a hang/crash costs one video, not the whole run (re-launch to
resume — it skips videos whose .npz already exists). who_quality of the result = chunk-clustered
(a 20s chunk can span speakers -> dominant-voice approximation). Public ECAPA model (no gate).

speechbrain 1.1.0 can't load on mps ('device_type'); we load on CPU then move the model to the
explicitly selected device. Run only on a preflighted heavy worker where the chunks live.
"""
import argparse
import collections
import glob
import json
import os
import sys
import types
import warnings

warnings.simplefilter("ignore")
import numpy as np
import soundfile as sf
import torch

sys.modules.setdefault("k2", types.ModuleType("k2"))
from sklearn.cluster import AgglomerativeClustering
from speechbrain.inference.speaker import EncoderClassifier

from host_safety import require_heavy_worker


def load_ecapa(device):
    clf = EncoderClassifier.from_hparams(
        source="speechbrain/spkrec-ecapa-voxceleb",
        run_opts={"device": "cpu"}, savedir="/tmp/ecapa_chirp2",
    )
    if device != "cpu":
        clf.device = torch.device(device)
        clf.mods.to(device)
        clf.device_type = "cpu"  # neutralize autocast (speechbrain 1.1.0 mps bug)
    return clf


def embed_batch(clf, device, files, excerpt_sec=4.0):
    wavs, lens = [], []
    for f in files:
        w, sr = sf.read(f, dtype="float32")
        if w.ndim > 1:
            w = w.mean(axis=1)
        w = w[: int(excerpt_sec * sr)]
        if len(w) < sr // 2:  # pad very short clips to >=0.5s
            w = np.pad(w, (0, sr // 2 - len(w)))
        wavs.append(torch.from_numpy(w))
        lens.append(len(w))
    maxlen = max(lens)
    batch = torch.zeros(len(wavs), maxlen)
    for j, w in enumerate(wavs):
        batch[j, : len(w)] = w
    wav_lens = torch.tensor([l / maxlen for l in lens])
    with torch.no_grad():
        emb = clf.encode_batch(batch.to(device), wav_lens.to(device)).squeeze(1).cpu().numpy()
    return emb / (np.linalg.norm(emb, axis=1, keepdims=True) + 1e-9)


def cluster(emb, threshold):
    if len(emb) == 1:
        return np.array([0])
    return AgglomerativeClustering(
        n_clusters=None, distance_threshold=threshold, metric="cosine", linkage="average"
    ).fit_predict(emb)


def phase1_embed(clf, device, byvid, embeds_dir, batch=48):
    os.makedirs(embeds_dir, exist_ok=True)
    todo = [v for v in byvid if not os.path.exists(os.path.join(embeds_dir, v + ".npz"))]
    print(f"phase1: {len(byvid)} videos, {len(todo)} to embed (rest checkpointed)", flush=True)
    for i, vid in enumerate(todo):
        fs = byvid[vid]
        embs = np.vstack([embed_batch(clf, device, fs[k:k + batch]) for k in range(0, len(fs), batch)])
        ids = np.array([os.path.basename(f)[:-5] for f in fs])
        np.savez(os.path.join(embeds_dir, vid + ".npz"), ids=ids, emb=embs)
        if i % 50 == 0:
            print(f"phase1 {i}/{len(todo)} embedded", flush=True)


def phase2_cluster(byvid, embeds_dir, out, within_thresh, cross_thresh):
    chunk_vidspk, vidspk_centroid = {}, {}
    for vid in byvid:
        p = os.path.join(embeds_dir, vid + ".npz")
        if not os.path.exists(p):
            continue
        d = np.load(p, allow_pickle=True)
        ids, emb = d["ids"], d["emb"]
        labels = cluster(emb, within_thresh)
        for cid, lab in zip(ids, labels):
            chunk_vidspk[str(cid)] = (vid, int(lab))
        for lab in set(labels):
            vidspk_centroid[(vid, int(lab))] = emb[labels == lab].mean(axis=0)
    keys = list(vidspk_centroid.keys())
    cents = np.vstack([vidspk_centroid[k] for k in keys])
    cents = cents / (np.linalg.norm(cents, axis=1, keepdims=True) + 1e-9)
    glabels = cluster(cents, cross_thresh)
    vs2g = {keys[j]: f"chirp2_g{int(glabels[j]):05d}" for j in range(len(keys))}
    with open(out, "w") as o:
        for cid, vs in chunk_vidspk.items():
            o.write(json.dumps({"chunk_id": cid, "video_id": vs[0], "speaker_global_id": vs2g[vs]}) + "\n")
    print(f"per-video speakers: {len(keys)} -> global speakers: {len(set(vs2g.values()))}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--chunks-dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--embeds-dir", default=None)
    ap.add_argument("--device", required=True, choices=["cpu", "cuda", "mps"])
    ap.add_argument("--within-thresh", type=float, default=0.45)
    ap.add_argument("--cross-thresh", type=float, default=0.50)
    a = ap.parse_args()
    require_heavy_worker("ECAPA chunk embedding and clustering")
    embeds_dir = a.embeds_dir or (a.out + ".embeds")

    files = sorted(glob.glob(os.path.join(a.chunks_dir, "*.flac")))
    byvid = collections.defaultdict(list)
    for f in files:
        byvid[os.path.basename(f).split("_chunk_")[0]].append(f)
    print(f"videos: {len(byvid)} | chunks: {len(files)}", flush=True)

    clf = load_ecapa(a.device)
    phase1_embed(clf, a.device, byvid, embeds_dir)
    phase2_cluster(byvid, embeds_dir, a.out, a.within_thresh, a.cross_thresh)


if __name__ == "__main__":
    main()
