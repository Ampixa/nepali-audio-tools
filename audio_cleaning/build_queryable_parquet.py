#!/usr/bin/env python3
"""Build a queryable clean-TTS parquet from the enriched + clustered manifest.

Each row carries FLAC-embedded audio + the full queryable metadata so the dataset
can be filtered (who / gender / genre / quality / text) WITHOUT downloading audio.

Input  : enriched manifest jsonl (one segment per line) with at least:
         id, audio_path, text, duration_sec, speaker_global_id, gender, gender_conf,
         genre, channel, video_id, segment_start_sec, segment_end_sec,
         music_score, music_heavy, noise_score, snr_proxy_db
Output : sharded parquet (zstd) under OUT, ~SHARD_BYTES per shard.

Adds speaker_total_hours (sum of a speaker's segment durations) so "speaker with >=N h"
is queryable. Run on the machine where the segment audio lives (k2).

Part of the recover -> diarize -> cluster -> enrich -> publish pipeline. See GOAL.md.
"""
import argparse
import collections
import io
import json
import os
import sys

import pyarrow as pa
import pyarrow.parquet as pq
import soundfile as sf


def load_manifest(path):
    rows = []
    sth = collections.defaultdict(float)
    with open(path) as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError as exc:
                print(f"skip bad json: {exc}", file=sys.stderr)
                continue
            rows.append(r)
            sth[r["speaker_global_id"]] += float(r.get("duration_sec") or 0) / 3600.0
    return rows, sth


def _f(x):
    """Coerce to float, mapping '' / None / bad values to None (keeps parquet column numeric)."""
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _b(x):
    if isinstance(x, bool):
        return x
    if isinstance(x, str):
        return x.strip().lower() == "true"
    return None


def encode_flac(audio_path):
    """Read a segment and return PCM_16 FLAC bytes + sample rate."""
    wav, sr = sf.read(audio_path, dtype="int16")
    buf = io.BytesIO()
    sf.write(buf, wav, sr, format="FLAC", subtype="PCM_16")
    return buf.getvalue(), sr


def build(manifest, out_dir, shard_bytes, source, license_str):
    os.makedirs(out_dir, exist_ok=True)
    rows, sth = load_manifest(manifest)
    print(f"manifest rows: {len(rows)} | speakers: {len(sth)}", flush=True)

    shard, shard_bytes_acc, shard_idx, done, failed = [], 0, 0, 0, 0

    def flush(idx, recs):
        table = pa.Table.from_pylist(recs)
        path = os.path.join(out_dir, f"clean_tts_{idx:05d}.parquet")
        pq.write_table(table, path, compression="zstd")
        print(f"wrote shard {idx}: {len(recs)} rows -> {path}", flush=True)

    for r in rows:
        p = r.get("audio_path") or r.get("audio_filepath")
        if not p or not os.path.exists(p):
            failed += 1
            continue
        try:
            flac, sr = encode_flac(p)
        except Exception as exc:  # noqa: BLE001 - log and skip, never silently drop
            failed += 1
            print(f"encode fail {p}: {exc}", file=sys.stderr)
            continue
        gid = r["speaker_global_id"]
        row = {
            "id": r.get("id"),
            "audio": {"bytes": flac, "path": os.path.basename(p)},
            "text": r.get("text"),
            "duration_sec": float(r.get("duration_sec") or 0),
            "speaker_global_id": gid,
            "speaker_total_hours": round(sth[gid], 3),
            "gender": r.get("gender"),
            "gender_conf": _f(r.get("gender_conf")),
            "genre": r.get("genre"),
            "channel": r.get("channel"),
            "video_id": r.get("video_id"),
            "segment_start_sec": _f(r.get("segment_start_sec")) or 0.0,
            "segment_end_sec": _f(r.get("segment_end_sec")) or 0.0,
            "music_score": _f(r.get("music_score")),
            "music_heavy": _b(r.get("music_heavy")),
            "noise_score": _f(r.get("noise_score")),
            "snr_proxy_db": _f(r.get("snr_proxy_db")),
            "sample_rate": int(sr),
            "source": source,
            "license": license_str,
        }
        shard.append(row)
        shard_bytes_acc += len(flac)
        done += 1
        if shard_bytes_acc >= shard_bytes:
            flush(shard_idx, shard)
            shard, shard_bytes_acc, shard_idx = [], 0, shard_idx + 1
        if done % 5000 == 0:
            print(f"built {done}/{len(rows)} (failed {failed})", flush=True)

    if shard:
        flush(shard_idx, shard)
        shard_idx += 1
    print(f"PARQUET DONE: {done} rows, {shard_idx} shards, {failed} failed", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--shard-bytes", type=int, default=1_500_000_000)
    ap.add_argument("--source", default="youtube")
    ap.add_argument("--license", default="internal-youtube-derived")
    a = ap.parse_args()
    build(a.manifest, a.out_dir, a.shard_bytes, a.source, a.license)


if __name__ == "__main__":
    main()
