# GOAL — 10,000-Hour Nepali Emotion-ASR Corpus

## Current north star

Build **10,000 ASR-eligible hours of Nepali speech** for a joint model that outputs a
transcript plus **perceived vocal affect**. Coverage includes broad Nepali and realistic
Nepali-English/Hindi code-switching. Affect labels describe what annotators hear in the
voice; they are not claims about a speaker's internal mental state.

"ASR-eligible" is a contract result, not an inventory label. An interval counts only after
rights, provenance, audio integrity, Nepali-centered language scope, transcript quality,
deduplication, and counting-representative gates pass.

## Current priority order

1. Reach **10,000 ASR-eligible hours** with calibrated transcript quality.
2. Complete an approved weak-emotion decision or explicit abstention for all 10,000 hours; track usable non-abstained predictions separately and set their minimum coverage at M1 after Nepali calibration.
3. Build at least **200 hours of adjudicated emotion gold**, expanding to **500 hours**.
4. Publish only the rights-cleared subset; publication is not required for ASR eligibility.

Historical clean-TTS work remains useful evidence and infrastructure, but TTS is no longer the
primary collection or acceptance objective. TTS acceptance fields, including a historical
`0 final_accepted_hours`, do not establish ASR acceptance.

## Required query axes

| axis | required meaning |
|---|---|
| identity/provenance | stable segment, recording, source, revision, channel, sample boundaries, and retrieval lineage |
| transcript/language | verbatim and normalized text, transcript tier/review state, alignment/calibration evidence, primary language, span-level language, and code-switch languages |
| audio/quality | decode integrity, sample properties, PCM fingerprint, speech/silence/clipping, noise/music evidence, and ASR quality band |
| speaker/grouping | global speaker only when trustworthy; otherwise unknown, plus session/series/duplicate/split groups |
| perceived vocal affect | weak categorical probabilities, VAD with uncertainty, model/calibration revisions, and explicit abstention |
| emotion gold/events | raw and adjudicated human labels, disagreement, protocol revision, and sample-bounded observable vocal events |
| rights/release | pinned source policy, explicit processing/training/distribution capabilities, acceptance state, and release membership |

Unknown speaker identity is acceptable. A false global identity is not. Genre, gender, device,
channel, and other useful attributes remain queryable when supported by verified evidence.

## Eight independent hour ledgers

1. **Inventory** — unique transcript-bearing candidate interval-union hours.
2. **ASR-eligible** — unique intervals passing the ASR contract; this is the 10,000-hour target.
3. **Emotion-rights-eligible** — accepted intervals with explicit affect-processing permission; this joint slice must also reach 10,000 hours.
4. **Emotion-rights-blocked** — accepted ASR intervals excluded from joint affect processing.
5. **Emotion decision coverage** — rights-eligible intervals with approved weak output or explicit abstention.
6. **Emotion-enriched** — rights-eligible intervals with usable, non-abstained weak predictions; report abstained hours separately.
7. **Emotion-gold** — rights-eligible intervals with adjudicated human emotion labels.
8. **Published** — redistributable accepted intervals in a released view, reported separately for metadata and audio.

Do not substitute one ledger for another. Count the union of accepted sample intervals per
canonical recording/channel, with only the duplicate-group counting representative contributing.

## Frozen v6 inventory baseline

- **791,762** unique rows
- **1,773.804584** summed segment-duration hours
- **4,607** rows in the separate speaker index
- **10** represented sources
- **Inventory interval-union hours: unverified** because v6 lacks canonical recording/channel/sample coordinates and duplicate-representative fields
- **ASR-eligible hours: pending re-audit; 0 hours are currently evidenced as accepted**

The v6 duration sum is not automatically inventory interval-union time or ASR-eligible time. It is a candidate-size indicator pending coordinate recovery, duplicate resolution, rights, transcript, audio, and language gates.

Speaker referential audit: segments contain 80,507 distinct non-null speaker labels, but only 3,726 resolve in the 4,607-row speaker index; 76,781 segment labels are unresolved, 881 index IDs are unreferenced, and 50,616 segment rows have no speaker ID. Therefore “4,607 speakers” means speaker-index rows, not fully resolved corpus-wide identity.

## Current operating rules

- Accept broad acoustic conditions useful for ASR; do not import clean-TTS-only thresholds.
- Include Nepali-centered speech and realistic `ne-mixed` English/Hindi code-switching. Under language gate v1, accepted `ne` rows require at least 90% aligned Nepali speech and accepted `ne-mixed` rows require at least 50%; pure English/Hindi does not count.
- Calibrate transcript acceptance on human-corrected data by source/domain and code-switch lane;
  uncalibrated machine text stays review-required or inventory-only.
- Keep rights fail-closed. Public availability is not permission. Emotion processing, model distribution, and data redistribution require explicit capabilities in the pinned overlay. The current v1 overlay permits emotion processing for **none** of its 22 sources, so emotion decision/enrichment/gold work is blocked until a later evidence-backed policy revision or newly consented collection.
- Weak emotion labels must preserve uncertainty and abstention. Gold labels require independent
  annotation and adjudication.
- Keep speaker/source/recording/duplicate groups disjoint across evaluation splits.
- This 18 GB Mac is **orchestration-only**. T9 is unmounted and OMAC is unverified. Do not mount,
  transfer, infer, train, transform bulk audio, rewrite large Parquets, or mutate remote state
  without explicit operational approval and worker preflight.

See [PIPELINE.md](PIPELINE.md) and
[`audio_cleaning/docs/NEPALI_EMOTION_ASR_10000H_PLAN.md`](audio_cleaning/docs/NEPALI_EMOTION_ASR_10000H_PLAN.md)
for the current operational contract.

## Legacy TTS/queryability history — superseded operating direction

Everything below records prior milestones and lessons. It is retained for provenance, not as the
current priority, acceptance contract, source-rights decision, or execution authorization.

### Historical inventory snapshot — deduped, transcribed-only (2026-06-23)

**Real distinct TRANSCRIBED audio: ~1,558h.** (NOT the 2,282h first claimed — that wrongly
counted duplicate copies as separate hours. "Transcribed" = has caption/ASR text; raw untranscribed
source is excluded.)

| source | transcribed h | note |
|---|---|---|
| tts-ready | **676** | was 1011 — **33% internal duplicate** (merged chirp2+whisper passes), removed by (video,segment-span) |
| chirp2 | 248 | `nepali_train.tsv` text |
| OpenSLR + IndicVoices | 266 | public |
| public-HF (shunya/biplov/…) | 185 | public |
| new podcast crawl | **182** | only **248 of 1,094** crawled videos have captions |
| **TOTAL** | **~1,558** | historically ~half of the then-current 3,000h clean target; not all was clean |

**Duplication / waste found (the reason a REGISTRY is needed):**
- Raw crawl pool: 671,918 files with **142,124 duplicate copies** (same clip in
  `broader_discovery`/`candidate_deep`/`tierb`/… dirs) — and it's **untranscribed source**
  (tts-ready is its transcribed output; don't double-count).
- tts-ready: **33% duplicate** (dual-ASR merge).
- public sources triplicated (k2 materialized + HF + upstream).
- new crawl re-hit existing channels (The Doers/Sanjay/Paradygm) → **same speakers** (not same videos)
  → must be speaker-clustered together, not double-counted.

**Growth bottleneck:** not downloading audio — it's **caption availability (~23% of crawled videos
have Nepali captions)**. To grow the clean+transcribed set: crawl far more for captioned videos, or
accept ASR for the caption-less.

**Compute placement (LOCKED 2026-07-16):** this 18 GB Mac is orchestration-only after a
memory-pressure kernel panic. Never run bulk audio work, model inference, alignment, training,
speaker diarization, MPS workloads, or large Parquet rewrites here. Run those stages on `omac`,
`cdjk` Ubuntu, or another suitable remote worker after memory, disk, competing-process, and job
dependency preflight checks. The prior 15.5× realtime Apple MPS result remains a benchmark, not
authorization to use this host for compute.

### Diarization / queryability audit (2026-06-23) — how cleanly it's been run

**WHO (speaker identity) by hours:**
| method | hours | trustworthy |
|---|---|---|
| real diarize+ECAPA (youtube-promoted, `g0xxx`) | 249 | ✅ |
| real upstream speaker-id (IV/OpenSLR, 1 spk/utt) | 266 | ✅ |
| real ECAPA-clustered (shunya 16 / bijay 32) | 126 | ✅ |
| **→ REAL WHO** | **~641h** | |
| PROXY per-video (tts-ready `yt:<vid>`) | 676 | ❌ |
| PROXY per-video (chirp2 `chirp2vid:`) | 248 | ❌ |
| PROXY single-name (public-HF person) | 59 | ⚠️ |
| NONE (new crawl) | 182 | ❌ |
| **→ PROXY/NONE WHO** | **~1,165h** | |

(Overlap caveat: the 249h real YouTube is a *subset* of the 676h tts-ready proxy — same audio, two
representations. Another reason for one registry.)

So **only ~641h (~40%) has real speaker identity**; the rest is per-video proxy → "speaker with N
hours" is false for ~60% of the corpus.

**pyannote at scale:** never carried into the final datasets — BUT the original crawl pipeline left
`*_ast_diarized` intermediates + `diarization_summary.json` in the `tts_youtube_*` dirs. Diarization
was *partly run* but **discarded** for the queryable speaker-id. **Check/recover these before re-running.**

**Other axes:** gender ✅ youtube / ❌ tts-ready (octave-broken) / ~chirp2 (rough). Quality = SNR
everywhere, **music only on chirp2**. Genre = weak filler-proxy on youtube only — but **tts-ready
carries the real `channel` field** (the genre source), currently unused.

**Fix path:** recover existing diarization intermediates OR run the proper pyannote and ECAPA
cross-video clustering uniformly on a suitable remote worker; carry channel→genre; fix gender
(majority-vote/model); add music.

### MILESTONE (2026-06-23) — clean_tts_v1 built + verified
Recovered the discarded diarization from `*_ast_diarized` intermediates (no pyannote re-run needed),
clustered, enriched, and published the first TRUE queryable clean-TTS dataset:
- **`k2:/Volumes/T9/asr_work/queryable_datasets/clean_tts_v1`** — 19 shards, **28 GB, 230,639 rows,
  439.1h**, FLAC-embedded (16 kHz), 0 failed.
- Columns: `speaker_global_id`, `speaker_total_hours`, `gender`(majority-vote, M 335h/F 104h),
  `genre`(channel-derived, mostly podcast), `music_score/heavy`, `snr_proxy_db`, `text`, etc.
- Verified: FLAC decodes; filter `[F·podcast·no-music·speaker≥2h]` → 2 speakers/4.5h.
- **Depth reality:** 1,145 voices but only **12 ≥2h, 1 ≥5h, max 5.4h** — breadth not depth.
  TTS depth needs read-speech (shunyalabs-style) or many more episodes per host.
- Helper: `k2:/Volumes/T9/asr_work/top_male_25h.jsonl` (top 6 male voices, 25.8h).
- Builder documented: `audio_cleaning/build_queryable_parquet.py`.

**Historical TODO at the time:** extend recover→diarize→cluster→enrich to chirp2 (248h) + new crawl
(182h captioned); build the dedup registry; push clean_tts_v1 to private HF; address depth for TTS.
This is not the current program queue.

### MILESTONE (2026-06-23 pt2) — unified queryable indexes ("make what we have queryable")
Two queryable artifacts on k2 (`/Volumes/T9/asr_work/queryable_datasets/`), honest `who_quality`:
- **`unified_speaker_index_v1.parquet`** — 3,237 speakers (YouTube real-clustered + public
  consolidated). The "speaker with ≥N h" query: **30 ≥2h, 9 ≥5h, 5 ≥10h, 3 ≥20h**. Top voices:
  biplov 30.4h(M), shunya_4 23.1h(F), pujan 22.1h(M), shunya_0 19.7h(M); top YouTube g00727 5.4h(M).
- **`unified_queryable_v1.parquet`** — 510,945 segments / **890.9h** for pulling clips, filter by
  source/gender/genre/quality (M 449h / F 241h). Audio: YouTube=clean_tts_v1 FLAC, public=upstream-ref.
- Builders: `audio_cleaning/build_unified_queryable_index.py`, `build_unified_speaker_index.py`.
- NOTE: public per-segment speaker ids are fragmented (63k, don't match consolidated) — use the
  SPEAKER index for "who has N hours", the SEGMENT index for clips. chirp2 + new crawl join later.

### MILESTONE (2026-06-23 pt3) — recovered YouTube fully queryable (clean + ASR tiers)
Finished the recovered 799h: clustered the non-clean (review+reject) → `nc_*` speakers, deduped
vs the clean tier (29,957 cross-tier overlaps removed, clean wins), folded in with a `tier` column.
- **`unified_queryable_v2.parquet`** — 683,614 segs / **1,244.4h**: `clean_tts` 890.9h + `asr` 353.5h.
- **`unified_speaker_index_v2.parquet`** — 4,414 voices: 45 ≥2h, 14 ≥5h, 5 ≥10h, 3 ≥20h.
- recovered YouTube = 792.6h total (439 clean + 353.5 ASR). New-crawl 185/248 diarized + preserved
  (resumable); 63 long videos deferred to a chunked diarizer (chunk at caption gaps → diarize → ECAPA link).
- **Historical next step at the time:** chirp2 (248h) → diarize+cluster+enrich; then new-crawl
  enrich (185 done) + long-tail chunked. This is not the current program queue.

### MILESTONE (2026-06-24) — chirp2 + new-crawl folded → corpus v4 = 1,525.2h
- **`unified_queryable_v4.parquet`** — 769,392 segs / **1,525.2h** (clean_tts 998.4h + asr 526.9h).
- **`unified_speaker_index_v4.parquet`** — 4,559 voices (47 ≥2h, 17 ≥5h, 6 ≥10h, 3 ≥20h).
- **chirp2 (248.4h): folded SPEAKERLESS.** Cross-video clustering failed (fixed 20s chunks span
  speakers, full videos gone, 4s excerpts collapse on silence → degenerate 188h mega-cluster).
  `speaker=null`, `who_quality=none`; queryable on text/cleanliness/tier only. Embeddings saved
  (npz) if ever retried with VAD speech excerpts. `chirp2_cluster.py` / `chirp2_enrich.py`.
- **new-crawl (185 videos → 32.5h: 28 clean + 4.4 asr): folded with ANCHORED clustering.**
  Safeguard against same-person-different-id: each new-crawl speaker matched (ECAPA, cross-channel,
  cosine dist ≤0.22) against recovered voices → **25 recurring hosts reused existing ids, 145 new
  voices added** (verified: The Doers host → g01111 across recovered + episodes, dist 0.06–0.18;
  guests dist >0.44 → new). `new_crawl_cluster_anchored.py`, `enrich_segments_quality.py`.
- **Env fix:** speechbrain mps `device_type` bug → load CPU then move to mps; venv pip→3.12 vs
  python→3.13 (use `python -m pip`). See `memory/local-mac-env-gotchas.md`.

**Historically deferred:** chirp2 gender (I/O-stall-heavy) + cross-video merge; new-crawl long-tail
63 videos (chunked diarizer); 3,000h-clean gap: ~998h clean then → sustained captioned crawl was the
long pole for the superseded TTS target.

### MILESTONE (2026-06-27) — v4 pushed to private HF
**`voidash/nepali-speech-corpus-v4`** (private dataset):
- ✅ `data/segments.parquet` (769k segs, all 1,525h queryable metadata) + `data/speakers.parquet`
  (4,559 voices) + README.
- ✅ `audio/clean_tts/` — 19 shards / 28GB / 439h recovered clean YouTube FLAC.
- chirp2 audio referenced at `voidash/nepali-chirp2-full-v1` (not re-uploaded).
- **Historical pending item at the time:** new-crawl audio (~28h) was blocked by an unmounted
  Transcend drive; the proposed action was to package `new_crawl_final_g.jsonl` slices via
  `build_queryable_parquet.py` and upload `audio/new_crawl/`. Recovered-ASR audio (~16GB FLAC) was
  optional; public data used upstream pull references. This is not current execution authorization.

## Legacy decisions recorded 2026-06-23 — superseded

1. The program was TTS-first, with telephony deferred to synthetic band conversion.
2. It targeted a 3,000-hour clean-TTS tier and treated ASR as the remainder.
3. It prioritized many voices while requiring cross-video identity clustering.
4. It restricted this Mac to orchestration and required remote-worker preflight.

Items 1–2 are no longer current guidance. Item 3 remains useful metadata discipline. Item 4 remains
a current safety rule, strengthened by the current T9-unmounted and OMAC-unverified constraints.
