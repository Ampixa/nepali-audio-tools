# Nepali Emotion-ASR 10,000-Hour Plan

## Program objective

Build 10,000 **ASR-eligible** hours of broad Nepali speech for a joint model that outputs a
transcript plus perceived vocal affect. Include realistic Nepali-English/Hindi code-switching;
pure English/Hindi does not count toward the Nepali target.

Perceived vocal affect describes audible presentation, not a speaker's internal mental state.
The initial gold layer combines categorical affect, valence/arousal/dominance (VAD), intensity,
and observable vocal events.

Historical TTS datasets and receipts remain immutable evidence. They are not the current program
contract, and TTS acceptance must not be reused as ASR acceptance.

## Targets and checkpoints

| checkpoint | cumulative ASR-eligible hours | required decision |
|---|---:|---|
| M1 | 1,000 | Freeze calibrated transcript lanes and measured source yields; permit an ASR baseline. |
| M2 | 3,000 | Rebalance acquisition from measured rights, transcript, language, audio, and dedup yields. |
| M3 | 6,000 | Confirm storage, annotation, audit, and split capacity before final scale-up. |
| M4 | 10,000 | Complete the ASR-eligible target and the weak-enrichment ledger. |

Additional targets:

- weak emotion/event decision coverage, including explicit abstention: **10,000 hours**;
- minimum usable non-abstained prediction coverage: set at M1 after Nepali calibration;
- adjudicated emotion gold: **200 hours minimum**;
- active-learning gold expansion: **500 hours**.

Acquire more than 10,000 gross hours. Inventory, rights clearance, transcript acceptance, language
scope, audio integrity, and duplicate removal all reduce yield.

## Eight ledgers

Every receipt and checkpoint reports these ledgers separately:

1. `inventory_hours`: unique transcript-bearing candidate interval-union hours.
2. `asr_eligible_hours`: unique intervals passing every ASR gate; the 10,000-hour target.
3. `emotion_rights_eligible_hours`: accepted intervals with explicit affect-processing permission; this joint slice must also reach 10,000 hours.
4. `emotion_rights_blocked_hours`: accepted ASR intervals excluded from joint affect processing.
5. `emotion_decision_coverage_hours`: rights-eligible intervals with approved weak output or explicit abstention.
6. `emotion_enriched_hours`: rights-eligible intervals with usable non-abstained weak predictions; report `emotion_abstained_hours` separately.
7. `emotion_gold_hours`: rights-eligible intervals with adjudicated human emotion labels.
8. `published_hours`: redistributable accepted intervals in a released view, split into metadata hours and audio hours.

Counting rules:

- Count the union of accepted sample intervals per canonical recording/channel, not row-duration
  sums.
- Only the counting representative of an exact-PCM, source-span, or reviewed near-duplicate group
  contributes hours.
- Count dual-channel calls by wall-clock interval once unless evidence proves independent
  recordings.
- Alternate transcripts, weak labels, gold labels, and release copies of the same audio do not add
  hours.
- Count only language-gate-v1 intervals: accepted `ne` requires at least 90% aligned Nepali speech; accepted `ne-mixed` requires at least 50% and one explicit switched language (`en`, `hi`, or `other`). Exclude pure English/Hindi.
- Never use the Hugging Face concatenated default view for accounting; use pinned direct segment
  and speaker metadata.

## Frozen v6 baseline

The first metadata receipt must reproduce exactly:

- 791,762 unique segment rows;
- 1,773.804584 summed segment-duration hours;
- 4,607 rows in the separate speaker index;
- 10 represented sources.

V6 lacks canonical recording/channel/sample coordinates and duplicate-representative fields, so it does not prove inventory interval-union hours. The rows have not passed an ASR-specific contract; `inventory_hours` remains unverified and `asr_eligible_hours` remains pending re-audit with 0 currently evidenced accepted hours. The
historical TTS `0 final_accepted_hours` is unrelated and must not be imported as an ASR result.

Verified metadata receipt: `/Users/cdjk/github/llm/learnin/audio_cleaning/catalog/nepali_emotion_asr_frozen_v6_receipt_v2_20260806.json` (SHA-256 `46bed4e96fcd0f0f9fc4f56483cb36c756e5eb272df83ba3391131f59ee61bae`). It proves pinned metadata hashes, row/duration arithmetic, policy mapping, and speaker-index mismatch counts; it deliberately does not claim inventory interval-union or ASR-eligible hours.

## Rights overlay

The program overlay is
`audio_cleaning/sources/nepali_emotion_asr_source_policy_v1.json`. It pins:

- parent: `audio_cleaning/sources/queryable_source_policy_v7.json`;
- parent SHA-256: `d995590cc2c1c8f675a074927d8a3471f1ec3b8cf54a6be9fd6a6e505dd4822b`.

Fail-closed mapping:

| parent status | program tier | effect |
|---|---|---|
| `redistributable` | `redistributable` | Preserve the parent status; individual capabilities still control processing and distribution. |
| `research_only` | `research_only` | Research ASR training only; no production training or publication. |
| `permission_required` | `excluded` | Blocked until executed, reviewed evidence is pinned; never relabel as `permissioned_private`. The parent status remains visible separately. |
| `unknown_do_not_train` | `excluded` | No training, emotion processing, or distribution. |

The overlay contains every parent source and explicit booleans for research training, production training, emotion processing, model distribution, and data redistribution. Copyright or public availability alone does not establish consent for affect processing or permission to distribute a trained model. In v1, `emotion_processing_permitted` is false for all 22 sources, so weak affect inference, gold affect annotation, and their hour ledgers are blocked until a later evidence-backed policy revision or a newly consented source enables them.

Current v6 rights totals are pre-ASR ceilings, not accepted hours:

- 154.637111h redistributable;
- 103.573483h research-only;
- 1,330.172877h permission-required;
- 185.421113h excluded/unknown.

## ASR acceptance contract

A row counts only when all independent gates pass:

1. **Identity/provenance:** stable segment ID, source and source revision, recording/row identity,
   retrieval lineage, channel, sample-accurate boundaries, and schema/pipeline revisions.
2. **Rights:** source policy hash matches and ASR training is explicitly permitted for the intended
   lane.
3. **Audio:** reference is available, decode and boundaries are valid, sample properties are known,
   and container/decoded-PCM identity is recorded.
4. **Language:** speech is Nepali-centered or accepted `ne-mixed`; span-level code-switch evidence
   is retained.
5. **Transcript:** text, source/revision, normalization, alignment, review state, and calibration
   evidence satisfy a frozen lane-specific rule.
6. **Dedup/counting:** duplicate component and one counting representative are resolved.
7. **Split safety:** recording/session/series/speaker/duplicate grouping needed for leakage control
   is present at the required confidence.

Derived states are `inventory_only`, `rights_blocked`, `audio_failed`, `transcript_review`,
`accepted_silver`, `accepted_gold`, `rejected`, and `withdrawn`.

Transcript tiers are `gold_human_verified`, `silver_calibrated`, `review_required`,
`machine_unverified`, and `rejected`. CER bands of no more than 0.08, 0.08–0.20, and above 0.20 are
initial triage only. Acceptance thresholds require a 20–50-hour human-corrected calibration set,
separately by source/domain and code-switch lane, with continuing audits.

Broad ASR conditions such as moderate noise, telephone speech, and far-field speech may be
accepted when intelligible and correctly labeled. Do not import clean-TTS-only thresholds.

## Emotion and event layers

No emotion label is required for ASR acceptance. Emotion decision coverage is complete only when every accepted row from an explicitly permitted source has approved weak output or an explicit abstention. Emotion-enriched hours count only non-abstained usable predictions, and abstained hours are reported separately.

Weak output records fixed categorical probabilities, top category, VAD and uncertainty, model/calibration revisions, status, and abstention reason. Weak labels never become gold and are excluded from pseudo-label loss when abstained.

Gold output records raw annotator ratings, adjudicated category/VAD/intensity, disagreement, and
protocol revision. Initial categories are neutral, joy/amusement, anger/frustration, sadness,
fear/anxiety, surprise, disgust, other/mixed, and uncertain.

Initial observable events are laughter, cry/sob, breath, sigh, gasp, cough, sneeze, sniff, throat
clear, filler, backchannel, pause, overlap, cut-off, restart, repetition, and other vocal event.
Events use sample boundaries and retain model/calibration or adjudication provenance.

Gold protocol gates:

1. 10h protocol pilot;
2. 20h agreement calibration;
3. 50h protocol freeze;
4. expansion to 200h minimum;
5. active-learning expansion to 500h.

Use three independent native-Nepali annotators plus adjudication and optional surrounding context.
Report ordinal ICC/Krippendorff alpha for VAD, categorical alpha/Fleiss kappa, and event interval F1.
Gold development and test sets require verified or high-confidence speaker grouping and must be
speaker/source/recording/duplicate-disjoint.

## Acquisition order

1. Convert useful existing permission-required material through written, source-specific rights.
2. Commission consented Nepali recording with regional, accent, device, and domain coverage.
3. License consented conversational/call-center data with PII, retention, and withdrawal controls.
4. Establish broadcaster, podcast, and media partnerships.
5. Add public canonical releases only after license and overlap review.

Do not assign source-hour quotas from vendor or channel claims. Measure 10h, then 100h, then 500h
tranche yields before allocating scale.

## Host and operational safety

This Mac is orchestration-only. T9 is unmounted and OMAC is offline/unverified. This planning slice
permits only pinned metadata inspection, document/config changes, and light validation. It does not
authorize mounting storage, restarting transfers, remote mutation, bulk decoding, model inference,
training, publication, or large Parquet rewrites.

Before later heavy work, obtain explicit operational approval, verify worker memory/disk/competing
jobs and bounded resource settings, and respect existing job dependencies. Never copy credentials
between hosts; authorize each worker directly.

## Non-goals for this slice

- no new publisher, crawler, annotation UI, model, or remote job controller;
- no audio processing or transcript inference;
- no reinterpretation of historical TTS configs, contracts, or receipts;
- no claim that v6 is ASR-ready;
- no data or model publication.
