#!/usr/bin/env python3
"""Build ONE unified queryable index across all corpus sources.

"Queryable" = filter on who / gender / genre / quality / hours WITHOUT downloading audio.
This emits a single parquet of per-segment metadata + an audio reference (it does NOT embed
audio — the audio lives in the per-source datasets: clean_tts_v1 FLAC for YouTube, upstream
for public sources). Every row carries an honest `who_quality` so proxy speaker ids are never
mistaken for real ones.

Sources merged:
  - clean_tts_v1 (real YouTube: diarized + ECAPA-clustered)        who_quality=real-clustered
  - public master manifests (OpenSLR / IndicVoices / public-HF)    who_quality=upstream-id
    (gender joined from speaker_index; read speech -> clean, music 0)

speaker_total_hours is recomputed across whatever is included, so "speaker with >=N h" is exact.
Output: <out> parquet + a printed summary. Run on k2 (where the data lives).
"""
import argparse
import collections
import glob
import json
import os

import pyarrow as pa
import pyarrow.parquet as pq

META_COLS = [
    "id", "text", "duration_sec", "speaker_global_id", "gender", "gender_conf",
    "genre", "channel", "music_score", "music_heavy", "noise_score", "snr_proxy_db",
    "video_id", "license",
]

PUBLIC_SOURCES = {
    "openslr54": "read_speech", "indicvoices_r": "read_speech",
    "shunyalabs": "tts_studio", "biplov_tts": "tts_studio", "pujanpaudel": "tts_studio",
    "bijay13_codeswitch": "code_switch", "kshitiz": "tts_studio", "amitpant7": "tts_studio",
}


def load_speaker_index(path):
    """speaker_global_id -> gender (per-speaker; public manifests have no per-segment gender)."""
    g = {}
    if os.path.exists(path):
        for line in open(path):
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            sid = r.get("speaker_global_id") or r.get("speaker")
            if sid:
                g[sid] = r.get("gender")
    return g


def clean_tts_rows(clean_dir):
    rows = []
    for f in sorted(glob.glob(os.path.join(clean_dir, "*.parquet"))):
        t = pq.read_table(f, columns=[c for c in META_COLS if c != "license"] + ["license"]).to_pylist()
        for d in t:
            rows.append({
                "id": d.get("id"), "source": "youtube", "who_quality": "real-clustered",
                "audio_available": True, "audio_ref": "clean_tts_v1",
                "text": d.get("text"), "duration_sec": float(d.get("duration_sec") or 0),
                "speaker_global_id": d.get("speaker_global_id"),
                "gender": d.get("gender"), "genre": d.get("genre"),
                "music_score": d.get("music_score"), "music_heavy": d.get("music_heavy"),
                "snr_proxy_db": d.get("snr_proxy_db"),
                "cleanliness": "clean" if not d.get("music_heavy") else "music",
                "license": d.get("license") or "internal-youtube-derived",
            })
    return rows


def public_rows(master_dir, gender_idx):
    rows = []
    for f in glob.glob(os.path.join(master_dir, "*.jsonl")):
        base = os.path.basename(f)
        if any(k in base for k in ("index", "feature", "quality", "asr_base")):
            continue
        for line in open(f):
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            src = d.get("source")
            if src not in PUBLIC_SOURCES:
                continue
            sid = d.get("speaker_global_id")
            rows.append({
                "id": d.get("id") or d.get("speaker_id"), "source": src, "who_quality": "upstream-id",
                "audio_available": False, "audio_ref": src,
                "text": d.get("text") or d.get("reference_text"),
                "duration_sec": float(d.get("duration_sec") or 0),
                "speaker_global_id": sid, "gender": gender_idx.get(sid),
                "genre": PUBLIC_SOURCES[src],
                "music_score": 0.0, "music_heavy": False, "snr_proxy_db": None,
                "cleanliness": "clean", "license": d.get("license"),
            })
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--clean-dir", required=True)
    ap.add_argument("--master-dir", required=True)
    ap.add_argument("--speaker-index", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    gender_idx = load_speaker_index(a.speaker_index)
    rows = clean_tts_rows(a.clean_dir) + public_rows(a.master_dir, gender_idx)

    # recompute speaker_total_hours across whatever is included
    sth = collections.defaultdict(float)
    for r in rows:
        if r["speaker_global_id"]:
            sth[r["speaker_global_id"]] += r["duration_sec"] / 3600.0
    for r in rows:
        r["speaker_total_hours"] = round(sth.get(r["speaker_global_id"], 0.0), 3)

    pq.write_table(pa.Table.from_pylist(rows), a.out, compression="zstd")

    # summary
    by_src = collections.Counter()
    by_wq = collections.Counter()
    by_gender = collections.Counter()
    for r in rows:
        by_src[r["source"]] += r["duration_sec"] / 3600
        by_wq[r["who_quality"]] += r["duration_sec"] / 3600
        if r["gender"]:
            by_gender[r["gender"]] += r["duration_sec"] / 3600
    print(f"UNIFIED INDEX: {len(rows)} segments, {sum(r['duration_sec'] for r in rows)/3600:.1f}h -> {a.out}")
    print("by source(h):", {k: round(v, 1) for k, v in by_src.most_common()})
    print("by who_quality(h):", {k: round(v, 1) for k, v in by_wq.most_common()})
    print("by gender(h):", {k: round(v, 1) for k, v in by_gender.items()})
    spk = {r["speaker_global_id"]: r["speaker_total_hours"] for r in rows if r["speaker_global_id"]}
    print(f"distinct speakers: {len(spk)} | >=2h: {sum(1 for v in spk.values() if v>=2)} | >=5h: {sum(1 for v in spk.values() if v>=5)} | >=10h: {sum(1 for v in spk.values() if v>=10)}")


if __name__ == "__main__":
    main()
