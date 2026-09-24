#!/usr/bin/env python3
"""Enrich chirp2 chunks into a queryable manifest after cross-video clustering.

Joins:
  - chirp2_chunk_speakers.jsonl  (chunk_id -> speaker_global_id, from chirp2_cluster.py)
  - chirp2_master.jsonl          (chunk_id -> text, duration, cleanliness, snr, audio_path)
Adds per-speaker gender (per-clip majority-vote f0, octave-robust). Emits one enriched row per
chunk with tier = clean_tts (cleanliness==clean) else asr, who_quality = chunk-clustered.

NOTE: chirp2 cleanliness is SNR-based (no sigmoid-AST music flag) — a known gap vs the YouTube
tiers; flagged so it isn't mistaken for AST-verified clean.
Run where the chunks live; parselmouth required.
"""
import argparse
import collections
import json
import os

import numpy as np
import parselmouth


def chunk_id_of(rec_id):
    # master id "chirp2_<vid>_chunk_NNNN" -> "<vid>_chunk_NNNN" (matches cluster output)
    return rec_id[len("chirp2_"):] if rec_id.startswith("chirp2_") else rec_id


def clip_f0(path):
    try:
        snd = parselmouth.Sound(path)
        pitch = snd.to_pitch(pitch_floor=70, pitch_ceiling=260)
        f = pitch.selected_array["frequency"]
        f = f[f > 0]
        return float(np.median(f)) if len(f) >= 10 else None
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--chunk-speakers", required=True)
    ap.add_argument("--master", required=True)
    ap.add_argument("--chunks-dir", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    spk = {}
    for line in open(a.chunk_speakers):
        r = json.loads(line)
        spk[r["chunk_id"]] = r["speaker_global_id"]

    # master metadata keyed by chunk id
    meta = {}
    for line in open(a.master):
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            continue
        cid = chunk_id_of(d["id"])
        qa = d.get("quality_acoustic")
        if isinstance(qa, str):
            try:
                qa = eval(qa)  # master stores a python-repr dict
            except Exception:
                qa = {}
        meta[cid] = {
            "text": d.get("text") or d.get("reference_text"),
            "duration_sec": float(d.get("duration_sec") or 0),
            "cleanliness": d.get("cleanliness"),
            "snr_proxy_db": (qa or {}).get("snr_proxy_db"),
        }

    # gender per speaker: sample up to 10 chunks/speaker
    by_spk = collections.defaultdict(list)
    for cid, gid in spk.items():
        p = os.path.join(a.chunks_dir, cid + ".flac")
        if cid in meta and os.path.exists(p):
            by_spk[gid].append((meta[cid]["duration_sec"], p))
    gender = {}
    for i, (gid, segs) in enumerate(by_spk.items()):
        votes = []
        for _, p in sorted(segs, reverse=True)[:10]:
            f0 = clip_f0(p)
            if f0 is not None:
                votes.append("M" if f0 < 165 else "F")
        if votes:
            c = collections.Counter(votes)
            gender[gid] = c.most_common(1)[0][0]
        if i % 200 == 0:
            print(f"gender {i}/{len(by_spk)}", flush=True)

    n = 0
    with open(a.out, "w") as o:
        for cid, gid in spk.items():
            m = meta.get(cid)
            if not m:
                continue
            o.write(json.dumps({
                "id": "chirp2_" + cid, "audio_path": os.path.join(a.chunks_dir, cid + ".flac"),
                "text": m["text"], "duration_sec": m["duration_sec"],
                "speaker_global_id": gid, "gender": gender.get(gid),
                "cleanliness": m["cleanliness"], "snr_proxy_db": m["snr_proxy_db"],
                "music_score": None, "music_heavy": None,
                "tier": "clean_tts" if m["cleanliness"] == "clean" else "asr",
                "who_quality": "chunk-clustered", "source": "youtube_chirp2",
            }, ensure_ascii=False) + "\n")
            n += 1
    print(f"chirp2_enriched: {n} chunks, {len(set(spk.values()))} speakers, {len(gender)} gendered")


if __name__ == "__main__":
    main()
