# PIPELINE — 10,000-Hour Nepali Emotion-ASR Program

This is the current stage order for the corpus defined in [GOAL.md](GOAL.md). The target is
10,000 ASR-eligible Nepali hours for joint transcript and perceived-vocal-affect modeling,
including realistic Nepali-English/Hindi code-switching.

## Execution safety

This 18 GB Mac is orchestration-only. T9 is unmounted and OMAC is offline/unverified. On this
host, limit work to version-pinned metadata inspection, contract editing, and light validation.
Do not mount storage, restart transfers, mutate remote state, decode or transform bulk audio,
run model inference/training, or rewrite large Parquets. Later heavy stages require explicit
operational approval and a preflighted suitable worker; do not treat a host name as authorization.

## Authoritative ledgers

Every checkpoint reports these independently:

1. `inventory_hours` — unique transcript-bearing candidate interval-union hours.
2. `asr_eligible_hours` — unique intervals that pass the ASR contract; the 10,000-hour target.
3. `emotion_rights_eligible_hours` — accepted intervals with explicit affect-processing permission; the joint slice must also reach 10,000 hours.
4. `emotion_rights_blocked_hours` — accepted ASR intervals excluded from affect processing.
5. `emotion_decision_coverage_hours` — rights-eligible intervals with approved weak output or explicit abstention.
6. `emotion_enriched_hours` — rights-eligible intervals with usable non-abstained predictions; `emotion_abstained_hours` is reported separately.
7. `emotion_gold_hours` — rights-eligible intervals with adjudicated human emotion labels.
8. `published_hours` — redistributable released intervals, split into metadata and audio hours.

Count accepted interval unions per canonical recording/channel. Duplicate rows, overlapping
segments, alternate annotations, and dual representations do not create additional hours.

## Current stages

| # | stage | gate/output |
|---|---|---|
| 0 | **Pin inputs and policy** | Record immutable metadata revisions and hashes; load the ASR rights overlay pinned to `queryable_source_policy_v7.json`; fail closed on mismatch. |
| 1 | **Inventory audit** | Reproduce the frozen v6 baseline: 791,762 unique rows, 1,773.804584 summed segment-duration hours, 4,607 speaker-index rows, and 10 represented sources. Mark inventory interval-union hours unverified because v6 lacks canonical coordinates and duplicate representatives. Do not infer ASR acceptance. |
| 2 | **Rights and provenance** | Require source/revision/recording/row lineage and explicit capabilities for ASR training, emotion processing, model distribution, and data redistribution. Block `permission_required` and exclude `unknown_do_not_train`. |
| 3 | **Audio integrity** | Verify availability, decode status, sample boundaries/properties, container hash, decoded PCM fingerprint, and ASR-oriented quality evidence. Broad ASR conditions are allowed; TTS clean-only thresholds are not. |
| 4 | **Transcript and language calibration** | Preserve verbatim/normalized text, alignment and independent-ASR evidence; calibrate transcript tiers on 20–50 human-corrected hours by source/domain and code-switch lane. Language gate v1 requires at least 90% aligned Nepali speech for `ne` and 50% for `ne-mixed`; record switched languages separately. |
| 5 | **Deduplicate and accept** | Resolve exact PCM, source-span, and reviewed near-duplicate groups; select one counting representative; require a leakage-safe split component; derive ASR acceptance from all independent gates. |
| 6 | **Weak emotion/event decisions** | Process only sources with explicit permission; attach categorical probabilities, VAD, uncertainty, observable event spans, model/calibration revisions, or an explicit abstention. Target decision coverage for all 10,000 accepted hours and report usable predictions separately from abstentions. |
| 7 | **Emotion gold** | Use three independent native-Nepali annotators plus adjudication. Freeze the protocol through 10h/20h/50h gates, reach 200h minimum, then expand to 500h by active learning. |
| 8 | **Leakage-safe splits and release** | Keep speaker/source/recording/series/duplicate components disjoint. Publish only redistributable rows with explicit redistribution permission; report publication separately from acceptance. |
| 9 | **Joint model evaluation** | After at least 1,000 accepted ASR hours and 200 gold emotion hours, compare ASR-only and joint transcript/category/VAD/event systems. Reject the joint system if ASR materially regresses without verified affect gain. |

## Stage gates

- A row counts toward 10,000 only after rights, provenance, audio, language, transcript,
  deduplication, and counting-representative gates pass.
- The v6 inventory is not automatically ASR-eligible. Its historical TTS
  `0 final_accepted_hours` is neither an ASR baseline nor an ASR rejection result.
- Initial CER bands are triage only until calibrated against human-corrected data.
- Emotion is perceived vocal affect, not an inference about internal mental state. The current v1 rights overlay permits emotion processing for zero sources; do not run affect inference or annotation until an evidence-backed policy revision enables it.
- No emotion label is required for ASR acceptance. Every accepted row needs an approved weak output or explicit abstention before decision coverage is complete; only non-abstained predictions count as emotion-enriched.
- Publication requires both a redistributable tier and explicit data-redistribution capability.

See
[`audio_cleaning/docs/NEPALI_EMOTION_ASR_10000H_PLAN.md`](audio_cleaning/docs/NEPALI_EMOTION_ASR_10000H_PLAN.md),
`audio_cleaning/sources/nepali_emotion_asr_program_v1.json`, and
`audio_cleaning/sources/nepali_emotion_asr_source_policy_v1.json` for the durable contracts.

---

## Legacy TTS/queryability pipeline — archive only

The stages, commands, status, and TODOs below document the superseded TTS-first pipeline. They
remain useful implementation history but are not current acceptance rules or execution approval.

### Historical stages

| # | stage | script | in → out |
|---|---|---|---|
| 1 | **Crawl** | `audio_cleaning/` yt-dlp (polite: `--sleep-requests 2`, `--write-subs --write-auto-subs --sub-langs ne.*`, fresh cookies, seed `--download-archive` with existing ids) | channel → audio + `.vtt` captions |
| 2 | **Diarize + segment** | full videos: `paralinguistic_pipeline/scripts/01c_diarize_caption_segment.py` (pyannote + caption word-timestamps, long-audio safe) | audio + captions → diarized segments (`video:SPEAKER_NN`, text, timing) |
| 3 | **Enrich quality** | `audio_cleaning/enrich_segments_quality.py` (slice segment + **sigmoid-AST** music/noise + SNR) | diarized segs → +music_score/snr + sliced FLAC |
| 4 | **Cluster speakers** | diarized: `g2p_asr_tools/ASR/scripts/link_speakers.py` (ECAPA, cohesion-gated, per-channel, CPU) · chunks: `audio_cleaning/chirp2_cluster.py` (2-stage ECAPA) | per-video/chunk speakers → global `speaker_global_id` |
| 5 | **Gender** | per-clip **majority-vote f0** (parselmouth, floor 70/ceiling 260, M<165<F) — see `chirp2_enrich.py` / `gender_clean.py` | speaker → gender (M 76% / F 24% on YT) |
| 6 | **Build / fold** | `audio_cleaning/build_queryable_parquet.py` (FLAC parquet) + `audio_cleaning/build_unified_indexes_v2.py` (fold into unified segment+speaker indexes) | enriched manifest → queryable parquet + unified index |

**Hard gates (no glass):** verify a known recurring host consolidates to one multi-hour voice;
gender sane on known hosts; FLAC decodes; ear-check a sample — BEFORE scaling. Dedup every new
source vs the existing corpus by **(video, segment-span)** before adding (clean tier wins ties).

---

### Historical per-source recipes

### A. Captioned YouTube — full videos (the growth path)
```
# Run these commands on a preflighted remote worker, never on the orchestration Mac.
01c_diarize_caption_segment.py --manifest <captioned.jsonl> --captions-dir <caps> --device <remote-device>
enrich_segments_quality.py     --manifest <diarized.jsonl> --slices-dir <slices> --device <remote-device>
link_speakers.py               --manifest-glob <enriched.jsonl> --out-dir <cluster> --device cpu
<gender (majority-vote f0)>  →  build_queryable_parquet.py  →  build_unified_indexes_v2.py
```
Long videos (>~2h): chunk at caption gaps → diarize chunks → ECAPA-link (chunked variant of 01c).

### B. chirp2-style — fixed chunks, no full video / no word timing
```
chirp2_cluster.py  --chunks-dir <chunks> --device cpu   # 2-stage ECAPA: within-video → cross-video
chirp2_enrich.py   --chunk-speakers <map> --master <master.jsonl> --chunks-dir <chunks>
→ fold into unified index (tier=clean_tts if cleanliness==clean else asr, who_quality=chunk-clustered)
```

### C. Recovered intermediates — already diarized (`*_ast_diarized/`)
```
# diarization + music + quality + channel already present in manifest.diarized.jsonl / promotion/*
link_speakers.py on the keep (clean) + review/reject (asr) manifests → cluster
→ gender → fold into unified index with tier (clean_tts keep / asr non-clean), dedup clean-wins
```

### D. Public (OpenSLR / IndicVoices / public-HF)
Metadata-only: `audio=null` + `upstream` pull-ref; speaker/gender/hours from `speaker_index`.

---

### Historical unified queryable index
```
build_unified_indexes_v2.py --base /Volumes/T9/asr_work
# → unified_queryable_v2.parquet  (segments: source/tier/who_quality/gender/genre/quality/text + audio_ref)
# → unified_speaker_index_v2.parquet  (speaker_global_id, total_hours, gender, source, tier, who_quality)
```
Query: filter `tier=clean_tts` + `who_quality=real-clustered` for TTS; speaker index answers
"speaker with ≥N hours, gender, genre".

---

### Historical status (2026-06-24)
| source | stage reached |
|---|---|
| recovered YouTube (clean 439h + asr 353.5h) | ✅ folded (unified v2) |
| public (452h) | ✅ folded |
| chirp2 (248h) | 🔄 stage 4 clustering → then 5,6 |
| new crawl (185/248 diarized, ~50h) | ⬜ stage 3–6 pending |
| new crawl long tail (63 videos) | ⬜ needs chunked diarizer |
| **→ historical 3,000h clean target** | ~1,000h clean folded; the recorded gap was sustained captioned crawl (stage 1) |
