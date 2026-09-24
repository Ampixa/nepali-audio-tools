#!/usr/bin/env python3
"""Build the unified SPEAKER-level queryable index ("speaker with >=N hours" query).

The per-segment manifests' speaker ids are fragmented for public sources (one id per
utterance), so segment-level grouping understates per-speaker hours. The consolidated
voices live in two places, which this script merges into one queryable speaker table:

  - YouTube: aggregated from clean_tts_v1 (real diarized + ECAPA-clustered)  -> real-clustered
  - public:  master_v0 speaker_index.jsonl (already consolidated)            -> upstream-id /
             real-single / real-clustered (shunya/bijay clusters)

The old proxy YouTube speakers in speaker_index are dropped (clean_tts_v1 replaces them).
Output: one parquet, queryable on total_hours / gender / source / genre / who_quality.
Run on k2. See GOAL.md.
"""
import argparse
import collections
import glob
import json

import pyarrow as pa
import pyarrow.parquet as pq


def youtube_speakers(clean_dir):
    hours = collections.defaultdict(float)
    segs = collections.defaultdict(int)
    gender = {}
    genre = {}
    for f in glob.glob(f"{clean_dir}/*.parquet"):
        cols = ["speaker_global_id", "gender", "genre", "duration_sec"]
        for d in pq.read_table(f, columns=cols).to_pylist():
            sid = d["speaker_global_id"]
            hours[sid] += (d["duration_sec"] or 0) / 3600.0
            segs[sid] += 1
            gender[sid] = d["gender"] or gender.get(sid)
            genre[sid] = d["genre"]
    return [
        {"speaker_global_id": sid, "source": "youtube", "who_quality": "real-clustered",
         "gender": gender.get(sid), "total_hours": round(hours[sid], 3),
         "n_segs": segs[sid], "genre": genre.get(sid)}
        for sid in hours
    ]


def public_speakers(speaker_index):
    rows = []
    for line in open(speaker_index):
        r = json.loads(line)
        if r.get("source") == "youtube":  # replaced by clean_tts_v1
            continue
        sid = str(r["speaker_global_id"])
        src = r.get("source")
        if sid.startswith("hf:shunya") or "bijay" in sid:
            wq = "real-clustered"
        elif src in ("openslr54", "indicvoices_r"):
            wq = "upstream-id"
        else:
            wq = "real-single"
        rows.append({
            "speaker_global_id": r["speaker_global_id"], "source": src, "who_quality": wq,
            "gender": r.get("gender"), "total_hours": r.get("total_hours"),
            "n_segs": r.get("n_segs"), "genre": r.get("dominant_style"),
        })
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--clean-dir", required=True)
    ap.add_argument("--speaker-index", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    rows = youtube_speakers(a.clean_dir) + public_speakers(a.speaker_index)
    pq.write_table(pa.Table.from_pylist(rows), a.out, compression="zstd")
    print(f"UNIFIED SPEAKER INDEX: {len(rows)} speakers -> {a.out}")
    for thr in (1, 2, 5, 10, 20):
        print(f"  >={thr}h: {sum(1 for r in rows if (r['total_hours'] or 0) >= thr)}")


if __name__ == "__main__":
    main()
