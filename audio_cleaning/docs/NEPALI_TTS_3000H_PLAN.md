# Nepali TTS 3,000-Hour Expansion Plan

## Objective

Build a private, reproducible Nepali speech master with at least 3,000 hours of
deduplicated, clean TTS audio. Keep broader ASR material in a separate tier.
Every counted TTS segment must be queryable on provenance, transcript source,
audio quality, speaker identity quality, and rights status.

The hour target is not sufficient by itself. The corpus must also contain deep,
reusable voices, especially female voices, and must prove usefulness through a
fixed TTS benchmark at intermediate milestones.

## Pinned baseline

Baseline date: 2026-07-14.

| Artifact | Revision | Recorded state |
| --- | --- | --- |
| `voidash/nepali-speech-corpus-v4` | `46fa3071fc56b27b9f1f0f6a102585bb81606f42` | private v6 canonical; 791,762 unique rows, 1,773.8 total hours, about 1,244 machine-gated `clean_tts` hours |
| `voidash/nepali-public-metadata-v1` | `e037b0532c72c0b301cf7af9b0df6e722bb9e843` | private public-source metadata view; 276,962 unique rows |
| audio-unique TTS silver acceptance pool | local catalog snapshot generated 2026-06-15 | 99,686 rows / 190.11765 hours staged; human listening and final promotion still open |

These numbers describe different gates and must not be added together:

- `clean_tts` in v6 is a machine-gated query tier.
- TTS silver is an audio-unique candidate pool that passed machine and manifest
  checks but still requires listening and final promotion.
- Final TTS-base-ready hours require all acceptance gates below. The June 15
  snapshot counted zero hours at that stricter gate.

## Acceptance scorecard

The 3,000-hour milestone is complete only when all of these hold:

| Measure | Target |
| --- | ---: |
| final accepted clean-TTS audio | >=3,000 h |
| speakers with >=10 accepted hours | >=20 |
| speakers with >=20 accepted hours | >=8 |
| female voices with >=10 accepted hours | >=6 |
| female voices with >=20 accepted hours | >=3 |
| duplicate row IDs | 0 |
| duplicate accepted audio | 0 known exact duplicates |
| orphan embedded audio | 0 |
| unresolved audio references | 0 |
| rows with provenance and retrieval metadata | 100% |
| rows with transcript source and confidence/status | 100% |
| rows with quality/music/noise fields | 100% |
| rows with rights status | 100% |

Deep-voice source audio should retain its native sample rate when possible, with
a 22.05/24 kHz training view produced separately. Do not upsample 16 kHz audio
and call it high fidelity.

## Required row contracts

In addition to the existing queryable schema, new rows must carry:

- `source_url`, `channel_id`, `video_id`, and `retrieved_at`
- `transcript_source`, `transcript_language`, and `transcript_status`
- `speaker_global_id` plus `speaker_identity_quality`
- `audio_ref`, `audio_available`, `sample_rate`, and an audio fingerprint
- `license`, `rights_status`, and `rights_evidence_url`
- `cleanliness`, `snr_proxy_db`, `music_score`, `noise_score`, clipping, and silence
- `pipeline_version` and the source-manifest revision used to produce the row

Allowed `rights_status` values are:

- `redistributable`
- `research_only`
- `permission_required`
- `unknown_do_not_train`

`internal-youtube-derived` is a storage/provenance label, not a license.

## Work order

1. Freeze and verify the current v6 indexes and HF revisions.
2. Finish listening and packaging for the existing 190.11765-hour silver pool.
3. Finish the canonical reusable publisher; no ad hoc v7 rewrite.
4. Build a verified source registry, prioritizing female solo narrators, female
   hosts, other single-speaker catalogs, and recurring podcast hosts.
5. Run metadata-only inventories and dedupe them against all known video IDs.
6. Process a small source batch through transcript, diarization, speaker linking,
   quality, listening, and packaging gates before scaling.
7. Benchmark the same TTS recipe at accepted 1,500 h, 2,000 h, 2,500 h, and
   3,000 h milestones. Stop collecting sources that do not improve the benchmark
   or the depth scorecard.

## Current infrastructure

- Local Mac (18 GB RAM): orchestration and light validation only. Do not run
  model training, bulk inference/alignment, MPS workloads, or memory-intensive
  catalog/media jobs here. Check remote host capacity before compute and use
  `cdjk` Ubuntu, `k2`, `omac`, or another suitable worker.
- `k2`: SSH key access works; T9 is mounted with the canonical v6, speaker
  index, and v5 rollback artifact verified on 2026-07-15.
- `omac`: SSH key access works and approximately 3.5 TiB is free. Use it for
  metadata discovery and new staging while T9 is unavailable.
- Hugging Face: local and `k2` credentials are available through protected
  `.fmw` files. Do not copy the token to `omac` for public metadata discovery.

## Expansion status

Measured 2026-07-15:

- The reusable contract-aware publisher v3 reproduced all 791,762 v6 rows and
  1,773.804584 hours while preserving every original v6 column row-for-row.
  It preserves every original speaker-index column in its original row order,
  appends strict final-accepted speaker counters, supports validated contract
  enrichment of existing IDs, and can resolve audited external audio and
  quality evidence without rewriting legacy fields. It fails on new ID or
  audio-fingerprint collisions and accepts changes only through a versioned
  source policy. The candidate is staged separately on T9; canonical v6 was
  not overwritten.
- Under the stricter contract, final accepted TTS remains 0 hours. The existing
  corpus classifies as 1,244.0143 machine-gated TTS hours and 529.790284
  ASR-only hours. Rights classify as 1,330.172877 hours permission-required,
  154.637111 redistributable, 103.573483 research-only, and 185.421113
  unknown/do-not-train.
- Before applying the final gate, the current speaker index has 14 voices with
  at least 10 hours and 6 with at least 20 hours; 2 female voices reach 10
  hours and 1 reaches 20 hours. Strict final-accepted depth is currently zero
  for all four measures.
- The first deterministic IndicVoices-R bridge covers 41,611 v6 train rows and
  103.263663 hours. All 139 locally materialized train shards match the current
  authoritative Hugging Face parquet conversion revision by filename and byte
  size under the pinned dataset revision.
- The bridge excludes 294 package test rows because their historical retrieval
  did not record a source revision, plus 665 v6 rows absent from the strict
  package. Its 320 listening labels and complete row-level quality, music, and
  noise ledger remain open, so none of these hours are final accepted.
- The curated registry contains 62 directly inventoried sources and 5,730.93
  gross catalog hours. This is discovery opportunity, not additive corpus time.
- The prior-material exclusion ledger contains 5,758 unique YouTube video IDs.
  The 2026-07-14 discovery search hits are explicitly excluded from this hard
  ledger because merely seeing a result does not mean it was processed.
- The first female single-speaker metadata pilot has 24 unique, prior-disjoint
  rows and no extraction errors. All remain `permission_required`.
- `Unfold The Untold` yielded 50/50 Nepali uploads with native Nepali automatic
  captions, totaling 83.751 gross source hours. Obvious full-story and episodic
  titles mean content-level dedupe is still required.
- A three-video `Unfold The Untold` caption evaluation produced 1,160
  non-overlapping segments and 2.350 timed hours, with 95.2-95.7% per-video
  timed coverage. Transcript samples contain ordinary auto-caption word errors.
- A section-limited listening pack contains nine evaluation-only, 48 kHz stereo
  clips totaling 0.018912 hours. Basic signal QC found no duration, clipping,
  loudness, or near-silence flags. All nine human labels remain open.
- `Radhika Daasi Official` yielded 33.522 gross hours in the first 12 uploads,
  but only 4 uploads / 8.542 hours were classified Nepali; the remaining 8 were
  Hindi and must be filtered out.

No expansion hours above are accepted corpus hours. Audio quality, content and
speaker dedupe, rights, listening, and final promotion remain open.

## Non-negotiable counting rules

- Count accepted duration once, after exact dedupe and final promotion.
- Never use per-video IDs as global speaker IDs.
- Unknown speaker identity is valid; false identity is not.
- Never infer permission to train or redistribute from public availability.
- Do not count estimated channel duration as corpus hours.
- Keep machine-gated, human-reviewed, and final-accepted hour totals separate.
- Never schedule heavy compute on the local Mac; it is an orchestration host.
