#!/usr/bin/env python3
"""Cluster new-crawl diarized speakers ANCHORED to the recovered speaker set (safeguard:
same person across recovered+new-crawl, or across new-crawl episodes, gets ONE id).

The new-crawl manifest lacks channel_id, so anchoring is cross-channel with a TIGHT cosine
threshold (a >~0.78-similar ECAPA match is almost surely the same person). For each new-crawl
(channel_dir, videoid:SPEAKER):
  - embed an ECAPA centroid from its enriched slices,
  - find the nearest recovered global voice over ALL recovered voices,
  - if dist <= --anchor-thresh -> reuse that existing global id,
  - else collect; cluster leftovers per channel_dir -> new ids (ncw_g*).

channel_dir comes from the audio_path directory. Recovered anchors from spk_cluster_clean_v1
(centroids.npz keys 'channel\\tspeaker' + vecs, + speaker_global_map.jsonl). Same ECAPA model =>
same space. Use --verify-dir to print anchor distances + matched recovered channels for a known
shared show (the_doers) before trusting the result.
"""
import argparse
import collections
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
        source="speechbrain/spkrec-ecapa-voxceleb", run_opts={"device": "cpu"}, savedir="/tmp/ecapa_nc")
    if device != "cpu":
        clf.device = torch.device(device)
        clf.mods.to(device)
        clf.device_type = "cpu"
    return clf


def _norm(v):
    return v / (np.linalg.norm(v, axis=-1, keepdims=True) + 1e-9)


def embed_centroid(clf, device, files, excerpt_sec=8.0, max_batch=16):
    embs = []
    for i in range(0, len(files), max_batch):
        wavs, lens = [], []
        for f in files[i:i + max_batch]:
            w, sr = sf.read(f, dtype="float32")
            if w.ndim > 1:
                w = w.mean(axis=1)
            w = w[: int(excerpt_sec * sr)]
            if len(w) < sr // 2:
                w = np.pad(w, (0, sr // 2 - len(w)))
            wavs.append(torch.from_numpy(w))
            lens.append(len(w))
        m = max(lens)
        b = torch.zeros(len(wavs), m)
        for j, w in enumerate(wavs):
            b[j, : len(w)] = w
        wl = torch.tensor([l / m for l in lens])
        with torch.no_grad():
            e = clf.encode_batch(b.to(device), wl.to(device)).squeeze(1).cpu().numpy()
        embs.append(_norm(e))
    return _norm(np.vstack(embs).mean(axis=0))


def load_recovered(centroids_path, map_path):
    z = np.load(centroids_path, allow_pickle=True)
    keys, vecs = z["keys"], z["vecs"]
    cs2g = {}
    for line in open(map_path):
        r = json.loads(line)
        cs2g[(str(r["channel_id"]), str(r["speaker_id"]))] = r["speaker_global_id"]
    g2v = collections.defaultdict(list)
    g2chan = collections.defaultdict(set)
    for key, vec in zip(keys, vecs):
        ch, sp = str(key).split("\t")
        g = cs2g.get((ch, sp))
        if g:
            g2v[g].append(vec)
            g2chan[g].add(ch)
    gids = sorted(g2v)
    cent = _norm(np.vstack([np.mean(g2v[g], axis=0) for g in gids]))
    return gids, cent, g2chan


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--enriched", required=True)
    ap.add_argument("--recovered-centroids", required=True)
    ap.add_argument("--recovered-map", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--device", required=True, choices=["cpu", "cuda", "mps"])
    ap.add_argument("--anchor-thresh", type=float, default=0.22)  # cosine dist (<=0.22 => sim>=0.78)
    ap.add_argument("--cluster-thresh", type=float, default=0.30)
    ap.add_argument("--verify-dir", default=None)
    a = ap.parse_args()

    require_heavy_worker("ECAPA anchored speaker clustering")

    gids, gcent, g2chan = load_recovered(a.recovered_centroids, a.recovered_map)
    print(f"recovered anchors: {len(gids)} global voices", flush=True)

    slices = collections.defaultdict(list)
    diro = {}
    for line in open(a.enriched):
        d = json.loads(line)
        if not d.get("speaker_id") or not d.get("slice_path"):
            continue
        ch = os.path.basename(os.path.dirname(d.get("audio_path", "")))  # channel = dir
        key = (ch, d["speaker_id"])
        slices[key].append((float(d.get("duration_sec") or 0), d["slice_path"]))
        diro[key] = ch

    clf = load_ecapa(a.device)
    nc_cent = {}
    keys = list(slices)
    for i, key in enumerate(keys):
        files = [p for _, p in sorted(slices[key], reverse=True)[:8] if os.path.exists(p)]
        if files:
            nc_cent[key] = embed_centroid(clf, a.device, files)
        if i % 100 == 0:
            print(f"embedded {i}/{len(keys)}", flush=True)

    assign, leftovers, anchored = {}, [], 0
    for key, cent in nc_cent.items():
        dists = 1.0 - gcent @ cent
        j = int(np.argmin(dists))
        if a.verify_dir and diro[key] == a.verify_dir:
            print(f"  verify {key[1]}: nearest {gids[j]} dist {dists[j]:.3f} chans {list(g2chan[gids[j]])[:1]}", flush=True)
        if dists[j] <= a.anchor_thresh:
            assign[key] = gids[j]
            anchored += 1
        else:
            leftovers.append(key)

    new_id = 0
    by_dir = collections.defaultdict(list)
    for key in leftovers:
        by_dir[diro[key]].append(key)
    for ch, ks in by_dir.items():
        if len(ks) == 1:
            assign[ks[0]] = f"ncw_g{new_id:05d}"; new_id += 1; continue
        M = _norm(np.vstack([nc_cent[k] for k in ks]))
        labs = AgglomerativeClustering(n_clusters=None, distance_threshold=a.cluster_thresh,
                                       metric="cosine", linkage="average").fit_predict(M)
        loc = {}
        for k, lab in zip(ks, labs):
            if lab not in loc:
                loc[lab] = f"ncw_g{new_id:05d}"; new_id += 1
            assign[k] = loc[lab]

    with open(a.out, "w") as o:
        for (ch, sp), g in assign.items():
            o.write(json.dumps({"channel_dir": ch, "speaker_id": sp, "speaker_global_id": g}) + "\n")
    reused = len(set(v for v in assign.values() if not str(v).startswith("ncw_")))
    print(f"new-crawl speakers: {len(assign)} | anchored to existing: {anchored} ({reused} distinct recovered ids reused) | new voices: {new_id}", flush=True)


if __name__ == "__main__":
    main()
