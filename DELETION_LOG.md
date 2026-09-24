# HF cleanup — deletion log + contingency (safety record)

Before deleting any HF dataset, the deletion is proven safe at the **segment-id level** (not just
README claims) and the content is confirmed to survive in ≥2 independent places. This file is the
recovery trail.

## v6 index integrity fix (2026-07-04) — NO DATA LOST, all changes proven

The v5 `data/segments.parquet` (793,973 rows) had four queryability defects, all fixed in **v6**
(`unified_queryable_v6.parquet` on k2 + HF `data/segments.parquet`; 791,762 rows, all ids unique,
1,773.8 h). Nothing was deleted except proven-redundant exact duplicates:

1. **indicvoices_r exact dups** — 3,344 byte-identical rows (same id+text+dur+speaker,
   `audio_available=False` pull-ref) collapsed to one each. Lossless (the survivor is identical).
2. **youtube id-collisions** — 474 ids each carried **2 genuinely different segments** (diff text+dur,
   both audio blobs embedded). **Re-keyed, NOT dropped**: both the index rows and the 2 audio-shard
   rows re-keyed to `<id>__c0/__c1`, matched by (id,text). All 948 new ids verified present in BOTH
   the index and the audio shards; 0 old base ids remain. Touched 5 shards (asr_00003/00010,
   clean_tts_00003/00012, sushant_00006). **Zero segments lost.**
3. **chirp2 false audio flag** — 50,616 rows had `audio_available=True` but no audio in this repo
   (it lives in `nepali-chirp2-full-v1`). Set `audio_available=False`, `audio_ref=ext:voidash/nepali-chirp2-full-v1`.
4. **new_crawl orphan audio** — 1,133 segments had embedded audio but no index row. Backfilled from
   `k2:/Volumes/T9/asr_work/new_crawl_final.jsonl` (+ `new_crawl_gender.json`). Audio untouched.

**Invariant now holds & verified from HF:** dup rows = 0, orphan audio = 0, `audio_available` ⇔
embedded-in-repo exactly (0 mismatches either direction). Speaker index → 4,607 (369 updated totals,
11 new_crawl speakers added; the 881 chirp2/`hf:` speakers kept verbatim). Recovery source: v5 was
kept as `unified_queryable_v5.parquet` on k2.

**Public view refreshed off v6 (`voidash/nepali-public-metadata-v1`):** dropped the same 3,344
IndicVoices exact-dup rows (280,306 → 276,962) and refreshed `speaker_total_hours` to full precision
from the v6 speaker index. Verified from HF: id set == v6 public-source id set exactly (symdiff 0),
0 dup rows, `speaker_total_hours` matches v6 to 0.0. NOTE: this view's per-speaker gender (F/M/amb)
and 3-level cleanliness (clean/moderate/noisy) are enrichment layers the canonical segments index does
NOT carry for public sources (v6 has null gender / flat `clean` there) — they were preserved, not
overwritten. (Latent gap: v6 segments lacks gender for public sources; the data exists in the speaker
index if we ever want to backfill it.)

## Verified duplication (id-level proof, 2026-07-02)

### `voidash/nepali-tts-ready` (180 GB, WAV tars) — SAFE TO DELETE
- **Proof:** all **515,210 / 515,210** segments present in `voidash/nepali-youtube-tts-1000h-v1`
  (read the actual `id` column from all 126 HF parquet shards — MISSING: 0).
- **Survives in:**
  1. `voidash/nepali-youtube-tts-1000h-v1` (82 GB) — complete FLAC-parquet copy (same 515,210 segs).
  2. **k2 master** `/Volumes/T9/asr_work/tts_ready_sharded_upload_20260615/metadata.jsonl`
     (515,210 segs / 1,142 videos / 1,011h) + raw-pool audio (`tts_youtube_*`, 76,589+ files) →
     fully re-derivable.
- **Content manifest:** `PROOF_tts_ready_contents.json` (k2 + this repo) — 1,142 video ids, hours.
- Both are the OLD proxy-speaker version, superseded by the v4 corpus (clean_tts + asr tiers).

### `voidash/nepali-chirp2-tts-clean-v1` (3.9 GB) — SAFE TO DELETE
- **Proof:** all **9,941 / 9,941** segments present in `voidash/nepali-chirp2-full-v1` (MISSING: 0).
- **Survives in:** `voidash/nepali-chirp2-full-v1` (21.9 GB) — superset (50,616 segs).

### `voidash/nepali-youtube-tts-1000h-v1` (82 GB) + `nepali-youtube-promoted-v1` (15.5 GB) — DELETED 2026-07-03
- Old proxy-speaker recovered-YouTube, superseded by the v4 corpus.
- **Contingency verified before deletion (both):**
  1. v4 has the recovered audio off-box on HF (`audio/clean_tts/` 19 shards + `audio/asr/` 16 shards).
  2. k2 master re-derives them exactly (metadata 515,210 segs + raw-pool audio 76,589 files present).

### `nepali-asr-staging/clean/v0/slr54_gold_v1` (9.49 GB, 5 tars) — DELETED 2026-07-05
- **Why not the whole clean/v0:** `clean/v0` is NOT a subset of `clean/v1` — only 2,881/162,455 keys
  (1.8%) overlap; v1 was recomposed, not a superset. So only the public gold subset was removed; the
  small silver subsets (chirp2/sushant/youtube pre-calibration, ~1.4 GB, our own outputs) were KEPT.
- **Proof (id-level):** `slr54_gold_v1` = 157,871 utts, maps **1:1 to v6 `openslr54`** (157,905 segs) —
  every v0 key `<hex>` → v6 id `slr54_<hex>` (500/500 sampled matched). It is **public OpenSLR SLR54**.
- **Survives in:** (1) public **OpenSLR SLR54** (`openslr.org/resources/54`, CC-BY-SA-4.0,
  re-downloadable — the audio bytes); (2) v6 corpus `openslr54` (metadata + pull-ref, id map proven).
- **Re-download recipe:** pull OpenSLR SLR54 → key by the flac basename hash → matches `slr54_<hash>`
  in `unified_queryable_v6`. (Owner chose "delete slr54_gold only" — public data, keep our silver.)

## Still deferred (needs owner decision — NOT verified safe)
- `nepali-asr-staging` (261 GB): ASR *training* data. `shards/sushant_raw_audio` (164 GB) is **NOT
  backed up on k2** → likely the only copy; do NOT delete without confirming it's disposable.
  `clean/v1` (72.7 GB) = current ASR release (keep unless training done). `clean/v0` (was 10.9 GB) is
  **NOT superseded by v1** (checked 2026-07-05: only 1.8% key overlap; v1 was recomposed) — its public
  `slr54_gold_v1` (9.49 GB) was deleted (see above), leaving ~1.4 GB of our own silver subsets
  (chirp2/sushant/youtube pre-calibration); keep those unless confirmed disposable.

## Recovery path if a deletion is ever regretted
YouTube TTS content: re-run `build_queryable_parquet.py` on the k2 raw-pool audio + the
`tts_ready_sharded_upload` metadata → regenerates the parquet. chirp2: pull from `chirp2-full-v1`.
