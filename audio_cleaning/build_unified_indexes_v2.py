#!/usr/bin/env python3
"""Build the unified queryable indexes (v2) — segment-level + speaker-level, tier-aware.

Merges every processed source into two queryable parquets with honest `tier` + `who_quality`:
  - clean YouTube  (clean_tts_v1 parquet)      tier=clean_tts  who_quality=real-clustered
  - non-clean YT   (nonclean_asr_v1 jsonl)     tier=asr        who_quality=real-clustered (nc_* ids)
  - public sources (master_v0 manifests)       tier=clean_tts  who_quality=upstream-id

The non-clean ASR tier is deduped against the clean tier upstream (clean wins); this script does
NOT re-dedup. Public per-segment speaker ids are fragmented, so per-speaker hours for public come
from speaker_index (consolidated) in the SPEAKER index; the SEGMENT index is for pulling clips.

Numeric fields from the raw intermediates are strings (some '') -> coerced. Run on k2. See GOAL.md.
"""
import argparse
import collections
import glob
import json

import pyarrow as pa
import pyarrow.parquet as pq

PUBLIC = {
    "openslr54": "read_speech", "indicvoices_r": "read_speech",
    "shunyalabs": "tts_studio", "biplov_tts": "tts_studio", "pujanpaudel": "tts_studio",
    "bijay13_codeswitch": "code_switch", "kshitiz": "tts_studio", "amitpant7": "tts_studio",
}


def _f(x):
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


def build_segments(base):
    seg = []
    for f in glob.glob(f"{base}/queryable_datasets/clean_tts_v1/*.parquet"):
        cols = ["id", "text", "duration_sec", "speaker_global_id", "gender", "genre",
                "music_score", "music_heavy", "snr_proxy_db"]
        for d in pq.read_table(f, columns=cols).to_pylist():
            seg.append({"id": d["id"], "source": "youtube", "tier": "clean_tts",
                        "who_quality": "real-clustered", "audio_available": True, "audio_ref": "clean_tts_v1",
                        "text": d["text"], "duration_sec": float(d["duration_sec"] or 0),
                        "speaker_global_id": d["speaker_global_id"], "gender": d["gender"], "genre": d["genre"],
                        "music_score": _f(d["music_score"]), "music_heavy": _b(d["music_heavy"]),
                        "snr_proxy_db": _f(d["snr_proxy_db"]),
                        "cleanliness": "clean" if not d["music_heavy"] else "music"})
    for line in open(f"{base}/nonclean_asr_v1.jsonl"):
        d = json.loads(line)
        seg.append({"id": d["id"], "source": "youtube", "tier": "asr", "who_quality": "real-clustered",
                    "audio_available": True, "audio_ref": "raw_pool", "text": d["text"],
                    "duration_sec": float(d["duration_sec"] or 0), "speaker_global_id": d["speaker_global_id"],
                    "gender": None, "genre": "podcast_conversational", "music_score": _f(d.get("music_score")),
                    "music_heavy": _b(d.get("music_heavy")), "snr_proxy_db": _f(d.get("snr_proxy_db")),
                    "cleanliness": "asr"})
    for f in glob.glob(f"{base}/master_v0_20260621/*.jsonl"):
        b = f.split("/")[-1]
        if any(k in b for k in ("index", "feature", "quality", "asr_base")):
            continue
        for line in open(f):
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            s = d.get("source")
            if s not in PUBLIC:
                continue
            seg.append({"id": d.get("id") or d.get("speaker_id"), "source": s, "tier": "clean_tts",
                        "who_quality": "upstream-id", "audio_available": False, "audio_ref": s,
                        "text": d.get("text") or d.get("reference_text"),
                        "duration_sec": float(d.get("duration_sec") or 0),
                        "speaker_global_id": d.get("speaker_global_id"), "gender": None, "genre": PUBLIC[s],
                        "music_score": 0.0, "music_heavy": False, "snr_proxy_db": None, "cleanliness": "clean"})
    return seg


def build_speakers(base):
    rows = []
    h, n, g, gn = collections.defaultdict(float), collections.defaultdict(int), {}, {}
    for f in glob.glob(f"{base}/queryable_datasets/clean_tts_v1/*.parquet"):
        for d in pq.read_table(f, columns=["speaker_global_id", "gender", "genre", "duration_sec"]).to_pylist():
            s = d["speaker_global_id"]
            h[s] += (d["duration_sec"] or 0) / 3600
            n[s] += 1
            g[s] = d["gender"] or g.get(s)
            gn[s] = d["genre"]
    for s in h:
        rows.append({"speaker_global_id": s, "tier": "clean_tts", "source": "youtube",
                     "who_quality": "real-clustered", "gender": g.get(s),
                     "total_hours": round(h[s], 3), "n_segs": n[s], "genre": gn.get(s)})
    h2, n2 = collections.defaultdict(float), collections.defaultdict(int)
    for line in open(f"{base}/nonclean_asr_v1.jsonl"):
        d = json.loads(line)
        s = d["speaker_global_id"]
        h2[s] += float(d.get("duration_sec") or 0) / 3600
        n2[s] += 1
    for s in h2:
        rows.append({"speaker_global_id": s, "tier": "asr", "source": "youtube",
                     "who_quality": "real-clustered", "gender": None,
                     "total_hours": round(h2[s], 3), "n_segs": n2[s], "genre": "podcast_conversational"})
    for line in open(f"{base}/master_v0_20260621/speaker_index.jsonl"):
        r = json.loads(line)
        if r.get("source") == "youtube":
            continue
        sid = str(r["speaker_global_id"])
        if sid.startswith("hf:shunya") or "bijay" in sid:
            wq = "real-clustered"
        elif r["source"] in ("openslr54", "indicvoices_r"):
            wq = "upstream-id"
        else:
            wq = "real-single"
        rows.append({"speaker_global_id": r["speaker_global_id"], "tier": "clean_tts", "source": r["source"],
                     "who_quality": wq, "gender": r.get("gender"), "total_hours": r.get("total_hours"),
                     "n_segs": r.get("n_segs"), "genre": r.get("dominant_style")})
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="/Volumes/T9/asr_work")
    a = ap.parse_args()
    seg = build_segments(a.base)
    pq.write_table(pa.Table.from_pylist(seg), f"{a.base}/queryable_datasets/unified_queryable_v2.parquet", compression="zstd")
    bt = collections.Counter()
    for r in seg:
        bt[r["tier"]] += r["duration_sec"] / 3600
    print(f"SEGMENTS: {len(seg)} / {sum(r['duration_sec'] for r in seg)/3600:.1f}h | by tier {dict((k, round(v,1)) for k,v in bt.items())}")
    spk = build_speakers(a.base)
    pq.write_table(pa.Table.from_pylist(spk), f"{a.base}/queryable_datasets/unified_speaker_index_v2.parquet", compression="zstd")
    print(f"SPEAKERS: {len(spk)} | >=5h: {sum(1 for r in spk if (r['total_hours'] or 0)>=5)}")


if __name__ == "__main__":
    main()
