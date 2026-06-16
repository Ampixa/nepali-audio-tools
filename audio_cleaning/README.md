# Nepali clean-audio inventory

Snapshot date: 2026-06-12.

This folder turns the scattered clean-audio state into a small, reproducible catalog. The current authoritative source is the private Hugging Face dataset `voidash/nepali-asr-staging`; local copies here contain only metadata/manifests, not the full audio tar payloads.

The compact generated status report is:

```text
catalog/clean_audio_status_report_20260613.md
```

## What exists now

### TTS silver-pair lane, current answer

This is the current source of truth for the TTS-base question, separate from ASR
accounting.

- **Sushant was already uploaded for ASR**: `clean/v1/sushant_vad_source_reviewed_le30_v1`
  is **37.1023h / 10,214 rows** and is already included inside the
  **758.2035h** accepted HF ASR base. Do not count it again for the current TTS
  silver-pair lane unless a new raw Sushant backfill is explicitly deduped.
- **Current verified non-overlapping TTS silver-pair increment**:
  **100.706781h** total from broader YouTube v1 (**55.878006h**), candidate-deep
  (**41.489409h**), and broader batch2 after active90 (**3.339366h**). These are
  audio-text pairs that passed promotion/audit, source-caption proof,
  text-script cleanup, and dedupe. They are TTS silver progress, not ASR base
  credit. The machine-readable rollup is `catalog/tts_silver_pair_rollup_20260613.json` and
  `catalog/tts_silver_pair_rollup_20260613.tsv`; it also records
  `final_tts_base_ready=false` until human listening labels and handoff/audio
  packaging gates are complete. The ranked final-acceptance queue is
  `catalog/tts_final_acceptance_queue_20260613.tsv`.
- **Candidate-deep is no longer 0 counted hours**: it now contributes
  **41.489409h / 21,700 rows** of verified TTS silver. It has a ready listening
  review pack with 80 WAV clips and 0 missing audio, plus a compact handoff
  registered on k2. It is still **0h final TTS-base-ready** until the listening
  labels and final audio-packaging handoff are completed.
- **Transcript rule for TTS silver**: original/native Nepali captions
  (`ne-orig`, including native generated captions once captured) are acceptable
  only as gated silver candidates. Caption stability makes the artifact
  reproducible; it does not prove transcript correctness. Translated `tlang=ne`
  tracks and generic unproven YouTube `ne` tracks stay out unless manually
  reviewed against the audio.

Verification used for counted TTS silver-pair hours:

1. Run the production T9 gates: caption segmentation, source filtering, text
   cleanup, audio metrics, AST music/noise scoring, pyannote diarization,
   promotion, and audit.
2. Run `audio_cleaning/scripts/verify_tts_silver_pairs.py` on the promoted keep
   manifest with `--require-ne-orig-path`.
3. Require `bad_caption_source_rows=0`, reject mixed-script rows, and dedupe by
   row id, video/time window, video/text, and audio path against prior ledgers
   and prior TTS silver manifests.
4. Preserve summaries and handoff manifests under `audio_cleaning/catalog/*`
   and T9 handoff directories so the counted rows are reproducible.

Known holes even after these gates: generated captions can contain ASR-style
word errors, AST/noise classifiers can miss music or room noise, pyannote can
miss overlap, and the current dedupe is metadata/key based rather than a full
audio fingerprint pass. That is why listening review packs and durable handoff
manifests remain required before treating a lane as final TTS-base material.

Non-overlapping accepted/promoted hours currently visible from HF metadata:

| Source | Dataset | Hours | Rows | Status |
| --- | --- | ---: | ---: | --- |
| OpenSLR SLR54 | `clean/v0/slr54_gold_v1` | 154.45 | 157,871 | Gold/open dataset; exact stats in `metadata/slr54_gold_v1.stats.json`. |
| Chirp2 | `clean/v1/chirp2_silver_calibrated_cer1` | 214.50 | 43,640 | Manual dashboard accepted `max_pairwise_cer<=1.0` on 2026-05-10. |
| Chirp2 | `clean/v1/chirp2_silver_calibrated_gt1_reviewed` | 33.83 | 6,940 | Manual dashboard accepted high-CER leftovers; row-level committee fields still say reject/review, so treat as weaker than CER<=1. |
| Sushant | `clean/v1/sushant_vad_source_reviewed_le30_v1` | 37.10 | 10,214 | Source transcript accepted after manual calibration; duration <=30s. |
| YouTube captions | `clean/v1/youtube_caption_source_wordtimed_fixed120_20260511` | 69.66 | 35,203 | Best current YouTube-caption release; timed-only VTT, max 120 chars, max 12s chunks. |

Current practical clean/silver pool: **758.2035 hours**.

Remaining target gap to 1000h: **241.7965 hours**.

Do not add `youtube_caption_source_silver_500h_20260510` on top of `youtube_caption_source_wordtimed_fixed120_20260511`: they share 34,843 segment ids and all 87 video ids. Use the `wordtimed_fixed120` release as the current YouTube candidate unless there is a reason to backfill missing rows from the older release.

## Where things are

| Location | Meaning |
| --- | --- |
| `catalog/hf_manifests/` | Downloaded small manifest, summary, promotion, and audit files from HF. |
| `catalog/hf_jsonl/` | Downloaded v1 metadata JSONLs used for source/channel/dedupe summaries. |
| `catalog/source_summary.tsv` | Normalized per-dataset rows, hours, tiers, quality fields. |
| `catalog/scattered_state_inventory.tsv` | Compact cross-reference for HF, local `nepal-asr`, and k2/T9 state. |
| `catalog/clean_audio_1000h_ledger_20260612.tsv` | Current 1000h planning ledger with accepted, strict, candidate, and gap rows. |
| `catalog/clean_audio_next_queue_20260612.tsv` | Priority queue for the next non-overlapping clean-audio sources and their gates. |
| `catalog/podcast_extra_candidate_channels_20260613.tsv` | Ranked metadata-only extra podcast channels with native Nepali caption evidence; counts 0 hours until gated. |
| `catalog/podcast_extra_candidate_videos_20260613.tsv` | Video-level shortlist for the extra podcast metadata probe; counts 0 hours until gated. |
| `catalog/k2_podcast_extra_gate_20260613/` | Active k2 podcast-extra gate plan, status, runner, and verification runbook for the 60 selected native-caption videos. |
| `catalog/hf_visible_20260612/` | HF datasets visible via the token in `~/.fmw`, with file lists for audio candidates. |
| `catalog/transcript_policy_20260612.tsv` | Explicit transcript-source decision table for clean-ASR acceptance. |
| `catalog/dataset_overlap.tsv` | Pairwise overlap by row id and video id. |
| `catalog/youtube_channels.tsv` | YouTube hours/rows by channel for mined videos. |
| `sources/podcast_channel_candidates.tsv` | Seed list of podcast/long-form YouTube channels to mine next. |
| `sources/podcast_channel_inventory.tsv` | Lightweight `yt-dlp` inventory of the first 200 uploads per candidate channel. |
| `scripts/summarize_catalog.py` | Rebuilds the TSV catalog from local JSONL/manifests. |
| `scripts/mine_youtube_bronze_metadata.py` | Builds a no-media bronze YouTube metadata manifest with native-vs-translated caption detection. |
| `scripts/summarize_podcast_extra_candidates.py` | Builds ranked channel/video shortlists from the extra podcast metadata probe. |
| `scripts/build_podcast_extra_gate_plan.py` | Converts metadata-only podcast extra candidates into the k2 YouTube gate plan schema. |
| `scripts/download_youtube_captions.py` | Downloads native Nepali caption files only, no audio/video. |
| `scripts/json3_captions_to_segments.py` | Converts YouTube `.json3` captions into timed transcript segments. |
| `scripts/cut_youtube_audio_segments.py` | Downloads source audio once per video and cuts caption-aligned FLAC review/training clips. |
| `scripts/audio_qc_metrics.py` | Computes duration/level/silence/clipping QC for cut clips. |
| `scripts/build_review_sheet.py` | Builds a standalone local HTML audio/text review sheet. |
| `scripts/summarize_review_labels.py` | Projects clean-hour yield from exported manual review labels. |
| `scripts/summarize_tts_listening_labels.py` | Summarizes TTS review-pack labels across audio cleanliness, text match, and single-speaker checks. |
| `scripts/summarize_k2_review_status.py` | Rebuilds broader k2 review status and per-channel download summaries from the mirrored plan/status JSONL. |
| `scripts/summarize_tts_final_acceptance_queue.py` | Builds the ranked final TTS-base acceptance queue from the silver rollup blockers. |
| `scripts/summarize_tts_silver_pairs.py` | Rebuilds the local TTS silver-pair rollup from verifier/dedupe summaries and leaves missing/pending lanes uncounted. |
| `scripts/write_clean_audio_status_report.py` | Writes the compact generated ASR/TTS clean-audio status report from ledger, rollup, and queue artifacts. |
| `scripts/refresh_clean_audio_reports.py` | Regenerates the listening-label summary, TTS silver rollup, final-acceptance queue, and compact status report in dependency order. |
| `scripts/validate_clean_audio_reports.py` | Checks consistency across ledger, TTS rollup, final-acceptance queue, listening-label summary, and compact status report. |
| `scripts/verify_tts_silver_pairs.py` | Reusable post-audit verifier for TTS silver manifests: source-caption proof, text-script cleanup, dedupe, and summaries. |

Run:

```bash
python3 audio_cleaning/scripts/summarize_catalog.py
python3 audio_cleaning/scripts/refresh_clean_audio_reports.py
```

## Scattered state, consolidated

There are three relevant work roots, and they should not be mixed casually:

| Root | Role |
| --- | --- |
| `audio_cleaning/` | Current consolidation folder, HF metadata mirror, quick review tooling, and this runbook. |
| `/Users/cdjk/github/llm/nepal-asr` | Existing production ASR/TTS pipeline checkout. Prefer this for real YouTube caption segmentation, cleanup, scoring, promotion, audit, and listening-pack generation. |
| `k2:/Volumes/T9/asr_work` | Existing large scratch/artifact root. This is where the older production YouTube/TTS lanes live. Use T9, not k2 home. |

The compact cross-reference is:

```text
catalog/scattered_state_inventory.tsv
```

Important reconciliations:

- **Sushant is already uploaded** as `clean/v1/sushant_vad_source_reviewed_le30_v1`: **10,214 rows / 37.1023h**. Do not redownload it for the current YouTube/TTS pass unless doing explicit dedupe/backfill from the larger raw Sushant inventory.
- **HF-visible datasets were checked with the token in `~/.fmw` on 2026-06-12.** Visible dataset repos were `voidash/gemma-helpdesk-data`, `voidash/nepali-asr-staging`, `ampixa/neptts-bench`, and `ampixa/magar-mt-data`. Only `voidash/nepali-asr-staging` is a useful human-audio source for this clean-ASR target. `ampixa/neptts-bench` is an audio benchmark/synthetic TTS repo, not clean human speech to add to the 1000h pool.
- **Transcript policy for production is native/original Nepali only**. `caption_lang=ne-orig` is the strongest YouTube evidence we currently use. Native generated Nepali captions are stable/reproducible once captured, but they still behave like ASR transcripts, so they count only as gated TTS-silver candidates after alignment, audio, text, audit, dedupe, and listening checks. Generic YouTube `ne` captions can be translated captions; translated `tlang=ne` tracks are not accepted as spoken Nepali transcripts unless manually reviewed.
- **Transcript decisions are now cataloged** in `catalog/transcript_policy_20260612.tsv`. In short: promoted HF clean rows, manually reviewed Nepali transcripts, YouTube `ne-orig`, and source-proven native generated Nepali captions that pass downstream gates can count as silver; generic/translated YouTube `ne`, raw machine-ASR text, no-transcript audio, and synthetic/TTS transcripts do not count by default.
- **The Doers quick pilot here is not new clean-hour credit**. It is useful for review tooling and sanity checks, but production The Doers work already exists on T9 in the no-Girish lane.
- **TTS-clean and ASR-clean are separate ledgers**. The 758.2035h HF release is the accepted ASR training base. The T9 TTS ledgers include stricter no-background/single-speaker gates and listening-review candidates; do not add those hours to ASR totals without an explicit promotion decision.

Known production-era state on T9:

| Lane | Hours | Status | Location |
| --- | ---: | --- | --- |
| ASR accepted HF base | 758.2035 | accepted training base | `voidash/nepali-asr-staging` |
| Sushant reviewed subset | 37.10 | already included in HF base | `clean/v1/sushant_vad_source_reviewed_le30_v1` |
| Podcast no-Girish caption-clean candidates | 108.12 | original Nepali captions, before strict audio/TTS gates | `/Volumes/T9/asr_work/podcast_youtube_1000h_20260601/batch_001_rules_v2_neorig_no_girish` |
| Podcast no-Girish strict TTS handoff | 56.46 | passed audio metrics, AST music/noise, diarization, promotion, audit | same T9 lane; `handoff_strict/handoff_summary.json` |
| TTS strict + audited/listening ledger | 242.73 | older progress-report rollup, not ASR accepted by default | `/Volumes/T9/asr_work/tts_500h_progress_20260602` |
| k2 audited clean-audio dedup | 248.67 | row-level deduped audited clean-audio evidence across 8 completed k2 lanes; now included in the HF accepted ASR base as `youtube_caption_source_audited_k2_20260612` | `catalog/k2_audited_clean_audio_dedup_20260612.tsv` |
| Combined candidate-after-listening plan | 114.53 est. clean | not downloaded; guarded by listening ACK | `/Volumes/T9/asr_work/tts_youtube_discovery_extra_20260602/candidate_after_listening_bulk_combined_v1` |
| Candidate-deep plan | 47.92 est. clean | active AST resume after env fix; not counted yet | `/Volumes/T9/asr_work/tts_youtube_candidate_deep_20260602` |
| Broader discovery review pool | 961.85 raw | metadata review pool, not clean | `/Volumes/T9/asr_work/tts_youtube_broader_discovery_20260602/inventory_v1/plan.tts_policy.summary.tsv` |
| Broader discovery eligible after excludes | 247.93 raw | review-eligible after existing-source excludes | `/Volumes/T9/asr_work/tts_youtube_broader_discovery_20260602/review_sample_plan_v1/channel_depth/broader_discovery_channel_depth_summary.tsv` |
| Broader discovery review sample plan | 129.48 raw | 90-video plan selected for the active audio/gate run | `/Volumes/T9/asr_work/tts_youtube_broader_discovery_20260602/review_sample_plan_v1/plan.review_sample_broader.summary.tsv` |
| Broader discovery review audio/gate run | 55.878006 verified TTS silver-pair hours | 90-video run verified/deduped; listening labels and full packaging pending | `/Volumes/T9/asr_work/tts_youtube_broader_discovery_20260602/review_sample_audio_v1` |
| Broader discovery batch2 after active90 | 3.339366 verified TTS silver-pair hours | 13-video follow-up verified/deduped; listening pack/handoff pending if kept standalone | `/Volumes/T9/asr_work/tts_youtube_broader_discovery_20260602/review_sample_audio_batch2_after_active90_v1` |

The no-Girish strict handoff split is:

| Channel | Rows | Hours |
| --- | ---: | ---: |
| Ranjit Poudel | 11,547 | 20.9080 |
| The Doers | 18,410 | 35.5538 |
| **Total** | **29,957** | **56.4618** |

Current planning math:

| Ledger | Hours | Meaning |
| --- | ---: | --- |
| Accepted ASR base | 758.2035 | Counts now toward the 1000h ASR clean/silver target. |
| Deduped audited k2 clean-audio evidence | 248.6651 | Included inside the accepted ASR base, not additive. |
| Verified gap after audited k2 upload | 241.7965 | Remaining accepted-hours gap to reach 1000h. |
| Existing not-downloaded candidate estimates | 162.4468 | Combined candidate-after-listening + candidate-deep; estimate only. |
| Planning total with those candidate estimates | 920.6503 | Leaves 79.3497h estimated gap. |
| Broader discovery eligible raw pool | 247.9322 | Large enough to cover the remaining planning gap if review/audio gates keep at least about 32.0%. |

The detailed ledger is `catalog/clean_audio_1000h_ledger_20260612.tsv`.

The audited k2 clean-audio rollup is row-level deduped in
`catalog/k2_audited_clean_audio_dedup_20260612.tsv`. A direct overlap check
against the accepted HF YouTube release
`clean/v1/youtube_caption_source_wordtimed_fixed120_20260511` found **0**
overlapping rows, videos, or video/time windows; see
`catalog/k2_vs_hf_youtube_overlap_20260612.tsv`. This supported adding the
248.6651h as new accepted ASR source-caption data; it is now included in the HF
accepted release marker as `youtube_caption_source_audited_k2_20260612`.

An ASR source-caption promotion dry run was executed on k2 using the existing
production script `promote_source_caption_manifest.py`. It accepted all
**130,809 rows / 248.665076h** with **0 rejects** into:

```text
/Volumes/T9/asr_work/asr_clean_1000h_promote_audited_k2_20260612/manifests/k2_audited_clean_audio_asr_source_promoted.jsonl
```

The local summary is
`catalog/k2_asr_promotion_dry_run_20260612/summary.json`. This is still not an
HF accepted release; the next explicit release step would be to build shards,
upload under a new `clean/v1/...` prefix, and update the accepted release marker.

Shard preparation for that dry-promoted manifest completed on k2:

```text
dataset: youtube_caption_source_audited_k2_20260612
output: /Volumes/T9/asr_work/asr_hf_clean_shards/youtube_caption_source_audited_k2_20260612/clean/v1/youtube_caption_source_audited_k2_20260612
log: /Volumes/T9/asr_work/asr_clean_1000h_promote_audited_k2_20260612/build_shards.log
rows: 130,809
hours: 248.665076
tar shards: 14
payload bytes: 28,656,224,782
missing audio: 0
```

The resumable HF upload on k2 completed: **18/18 files are visible** and the
accepted release marker now reports `758.2035h`, including
`youtube_caption_source_audited_k2_20260612`. Its log is:

```text
/Volumes/T9/asr_work/asr_clean_1000h_promote_audited_k2_20260612/hf_upload.log
```

Track the local summary and final `manifest.json` in
`catalog/k2_asr_release_prep_20260612.tsv`.

Broader review-sample audio/gate run launched on 2026-06-12:

```text
k2 pid: 87216
root: /Volumes/T9/asr_work/tts_youtube_broader_discovery_20260602
review_root: /Volumes/T9/asr_work/tts_youtube_broader_discovery_20260602/review_sample_audio_v1
fixed_output: /Volumes/T9/asr_work/tts_youtube_broader_discovery_20260602/review_sample_audio_v1_neorig_wordtimed_fixed120
log: /Volumes/T9/asr_work/tts_youtube_broader_discovery_20260602/logs/broader_review_sample_audio_v1.nohup.log
plan: 90 videos / 129.4817 raw hours
```

Monitor:

```bash
ssh k2 'ps -p 87216 -o pid=,stat=,etime=,command=; tail -80 /Volumes/T9/asr_work/tts_youtube_broader_discovery_20260602/logs/broader_review_sample_audio_v1.nohup.log'
```

Latest local status snapshot at **2026-06-13 01:14:57 +05:45** showed the broader run complete through download, segmentation, source filtering, text cleanup, basic audio metrics, AST audio-event scoring, pyannote diarization, promotion, audit, source-caption proof, text-script cleanup, dedupe against prior audited ledgers, listening-pack creation, and compact manifest handoff registration. It started from **62,781 cleaned candidate rows / 123.7858h** after source filtering and text cleanup; `audio_metrics.jsonl` has **62,781 rows with status `ok`**, `audio_events_ast.jsonl` has **62,781 rows**, and diarization finished **90 / 90** videos with summary status `ok` (`row_status`: `ok` 62,775, `no_speech_overlap` 6). Promotion profile `tts_youtube_clean_v1` kept **32,036 rows / 60.8536h**, reviewed **0 rows / 0.0h**, and rejected **30,745 rows / 62.9322h**. The audit summary status is `pass` with **32,036 valid rows / 60.8536 valid hours** and **0 failed rows / 0.0 failed hours**. Source-caption proof over all keep rows found `caption_lang_counts={"ne-orig": 32036}`, `.ne-orig.vtt` caption paths, and `bad_caption_source_rows=0`; report: `catalog/k2_broader_review_audio_v1_20260612/source_caption_proof_sample_20260613.tsv`. Text-script cleanup rejected one 10.559s mixed-script row (`yt_yhEnXpFr_40_000552`), leaving **32,035 text-clean rows / 60.850668h**. Dedupe against the existing audited-clean ledger scanned **130,809 prior rows / 248.6651h** across 8 manifests and removed **2,702 overlapping rows / 4.972661h**, leaving **29,333 non-overlapping text-clean TTS rows / 55.878006h**. A deterministic listening pack is ready on k2 at `/Volumes/T9/asr_work/tts_youtube_broader_discovery_20260602/review_sample_audio_v1_neorig_wordtimed_fixed120/tts_clean_review_ast_diarized/listening_review_pack_20260613_seed20260613`: **80 WAV clips**, **0 missing audio**, **0.152631h**, 41 channels, seeded with 50 channel-capped random rows plus edge buckets for music/noise/SNR/RMS/peak/speech score. A compact handoff bundle is registered at `/Volumes/T9/asr_work/tts_handoffs/broader_review_v1_dedup_text_clean_20260613` with a copied final manifest and checksums; local summary: `catalog/k2_broader_review_audio_v1_20260612/handoff/handoff_summary.json`. Remaining holes before final TTS-base acceptance: human listening labels on the review sheet and full audio packaging/upload if this lane should leave T9. The log contained repeated ffmpeg `Error parsing Opus packet header` warnings during diarization; audit had zero failures, and the listening pack now specifically exists to check this risk. The separate HF ASR upload for `youtube_caption_source_audited_k2_20260612` is complete and the accepted HF ASR marker is **758.2035h**; that is only ASR reference context, not the TTS silver-pair counter. Track future updates in `catalog/k2_broader_review_audio_v1_20260612/status.tsv`; the append-only poll trail is `catalog/k2_broader_review_audio_v1_20260612/status_history.tsv`, and the current channel-level download summary is `catalog/k2_broader_review_audio_v1_20260612/download_status_by_channel.tsv`.

The local listening-label summary for broader v1 is
`catalog/k2_broader_review_audio_v1_20260612/listening_review_pack_20260613_seed20260613/listening_label_summary.json`.
Regenerate it after filling `label_audio_clean`, `label_text_match`, and
`label_single_speaker` in the review sheet:

```bash
python3 audio_cleaning/scripts/summarize_tts_listening_labels.py --review-sheet audio_cleaning/catalog/k2_broader_review_audio_v1_20260612/listening_review_pack_20260613_seed20260613/review_sheet.tsv --total-hours 55.878006 --out-json audio_cleaning/catalog/k2_broader_review_audio_v1_20260612/listening_review_pack_20260613_seed20260613/listening_label_summary.json
python3 audio_cleaning/scripts/summarize_tts_silver_pairs.py
```

Follow-up planning note: after excluding the active 90-video broader sample, the
same production planner found **13 additional selected videos / 23.0942 raw
hours** under `auto_ne_orig_review_required`. This batch is mirrored at
`catalog/k2_broader_review_batch2_after_active90_20260612/`. It completed on k2
through download, segmentation, source filtering, text cleanup, audio metrics,
AST audio-event scoring, pyannote diarization, promotion, audit, source-caption
proof, text-script cleanup, and dedupe. Promotion/audit kept **6,195 rows /
10.8024h** with **0 audit failures**. Source proof found `ne-orig:6195`,
`caption_kind=auto:6195`, and `bad_caption_source_rows=0`. Text-script cleanup
rejected one Thai-script row / **0.0017h**, leaving **6,194 rows /
10.800692h**. Dedupe against prior audited ledgers plus the broader-review v1
handoff removed **4,296 overlap rows / 7.461326h**, leaving **1,898 new
text-clean rows / 3.339366h**. This counts as TTS silver-pair progress, not ASR.
Listening pack / compact handoff are still pending if this standalone increment
should be handed off. Track it in
`catalog/k2_broader_review_batch2_after_active90_20260612/status.tsv`; local
verification summaries are under
`catalog/k2_broader_review_batch2_after_active90_20260612/post_audit_verify_20260613/`.
The exact listening-pack and compact-handoff steps are in
`catalog/k2_broader_review_batch2_after_active90_20260612/listening_handoff_runbook_20260613.md`.

Candidate-deep was launched to keep k2 busy while batch2 was running. It
completed download, segmentation, source filtering, text cleanup, and basic
audio metrics for **30,563 text-clean rows / 58.9911h**, then the first wrapper
exited at AST because the default `youtube_ingest` Python lacked `torch`. It was
resumed on k2 at **2026-06-13 02:14:42 +05:45** as PID **71335** with
`/Volumes/T9/asr_work/venvs/tts_clean/bin/python` for AST and pyannote, matching
the successful batch2 launcher. It still counts as **0 TTS silver-pair hours**
until AST, diarization, promotion, audit, source-caption proof, text-script
cleanup, dedupe against the old ledger plus broader-review v1 and batch2, and
listening pack pass. Track it in
`catalog/k2_candidate_deep_20260612/status.tsv`; the exact poll and post-audit
verifier steps are in
`catalog/k2_candidate_deep_20260612/verification_runbook_20260613.md`.

Extra podcast discovery probe on 2026-06-13 used web-search/Feedspot seeds plus
`yt-dlp` channel resolution and sampled up to 25 uploads per candidate channel.
It wrote `manifests/bronze/podcast_extra_20260613_metadata.jsonl` and
`manifests/bronze/podcast_extra_20260613_summary.tsv`: **177 videos / 145.134
gross hours**, with **60 videos / 48.818h** showing native Nepali caption
evidence. Best caption-first extras from this small probe are Dabali Studio by
Tanneri Chaso (**24.418h**), Madhusudan Ghimire / Manko Canvas (**14.162h**),
Period Kaa Kura (**5.043h**), and Givingback To Nepal (**2.720h**). Dhikichyau,
Aji's, and PramaCharcha had 0 Nepali-caption rows in this first 25-upload probe.
The 60 native-caption videos were converted into
`catalog/k2_podcast_extra_gate_20260613/plan.podcast_extra_gate.jsonl` and a
guarded k2 run was launched under
`/Volumes/T9/asr_work/tts_youtube_podcast_extra_20260613` as PID `38004`.
This lane still counts as **0 TTS silver hours** until download, `ne-orig`
caption extraction, source filtering, text cleanup, audio metrics, AST,
diarization, promotion, audit, source proof, text-script cleanup, dedupe,
listening pack, and handoff pass. Poll and post-audit verifier steps are in
`catalog/k2_podcast_extra_gate_20260613/verification_runbook_20260613.md`.

The exact selected 90-video plan is mirrored locally:

```text
catalog/k2_broader_review_audio_v1_20260612/plan.review_sample.jsonl
catalog/k2_broader_review_audio_v1_20260612/plan.review_sample.tsv
catalog/k2_broader_review_audio_v1_20260612/plan.review_sample.summary.tsv
catalog/k2_broader_review_audio_v1_20260612/review_sample_channel_triage.tsv
```

Triage of the 90 selected videos:

| Triage tier | Videos | Raw hours | Meaning |
| --- | ---: | ---: | --- |
| priority_review | 36 | 56.8175 | Podcast/interview-like channels worth listening first. |
| manual_review_first | 36 | 48.0839 | Unknown source quality; use listening labels before any bulk decision. |
| unknown_or_nonpod_risk | 11 | 14.6697 | Likely school/health/news/TV/explainer style; probably ASR-only or reject for TTS. |
| music_or_format_risk | 7 | 9.9106 | Known or likely music/format risk; do not bulk promote without strong labels. |

## Existing mined YouTube metadata

The current HF YouTube release contains 87 videos from 4 channels:

| Channel | Hours in best release | Videos |
| --- | ---: | ---: |
| Kantipur TV HD | 62.98 | 74 |
| Naya Pati News | 6.25 | 11 |
| NEPALI NEWS TV | 0.42 | 1 |
| samacharpati | 0.01 | 1 |

This is very news-heavy. For the next 490h, podcasts/interviews are better candidates because they tend to have long speech spans, fewer visual-only segments, and less ticker/music churn.

## New gross-audio candidates

Lightweight `yt-dlp --flat-playlist --playlist-end 200` inventory:

| Candidate | Gross hours in first 200 uploads | Uploads >=30m | Priority |
| --- | ---: | ---: | --- |
| The Doers | 306.59 | 190 | High |
| Paradygm Podcasts | 155.41 | 78 | High |
| Sushant Pradhan | 105.19 | 38 | High |
| Sanjay Silwal Gupta | 55.07 | 16 | High |
| Break Station | 50.40 | 28 | High |
| The Banal Podcast | 50.09 | 31 | High |
| Herne Katha | 115.70 | 129 | Medium; documentary/music/noise risk |
| Kantipur TV HD | 28.23 | 8 | Medium; already mined, use talk shows not news |

High-priority podcast gross pool from the first pass: **722.75h**. At a 65-75% clean yield, this would contribute about 470-542h, enough to close the current 490.46h target gap if the language/caption/ASR checks hold. Mine in batches and promote only after random review; do not assume all gross channel duration is usable speech.

Corrected transcript note: YouTube exposes many auto-translation languages. Do not count `automatic_captions.ne` unless the caption URL is a native Nepali track (`lang=ne` and not `tlang=ne`). Once captured, native generated captions are stable artifacts, but they are still ASR-like transcripts and must stay in a gated silver lane until audio alignment, quality checks, dedupe, and listening review pass. The bronze metadata script records this as `native_auto_caption_langs`, `translated_auto_caption_langs`, and `has_nepali_caption`.

Native-caption pilot, first 20 uploads from each high-priority podcast channel:

| Channel | Gross hours | Native Nepali caption hours | Immediate use |
| --- | ---: | ---: | --- |
| The Banal Podcast | 33.09 | 0.00 | ASR-first only. |
| Paradygm Podcasts | 32.19 | 3.86 | Mostly ASR-first. |
| The Doers | 27.60 | 26.08 | Best caption-first source. |
| Sushant Pradhan | 12.04 | 10.60 | Already partially uploaded; dedupe before using. |
| Break Station | 5.17 | 2.50 | Small caption-first subset, otherwise ASR-first. |
| Sanjay Silwal Gupta | 3.47 | 0.49 | Mostly ASR-first. |

The first concrete non-overlapping caption-first batch is:

```text
manifests/bronze/download_batch_001_the_doers_native_ne_caption.jsonl
```

It contains **39 The Doers videos / 64.83 gross hours** from the first 100 uploads with native Nepali captions. A three-video caption smoke test downloaded `.json3` transcripts and produced **2,319 timed caption segments / 5.98h** at `manifests/bronze/the_doers_smoke_caption_segments.jsonl`.

The full batch caption fetch succeeded for all 39 videos. Raw rolling-caption durations overcount, so the converter now caps segment ends at the next segment start. The corrected full-batch transcript manifest is:

```text
manifests/bronze/the_doers_batch001_caption_segments.jsonl
```

It contains **30,243 non-overlapping bronze caption segments / 59.37 transcript hours** across 36 videos. Three caption files had no usable segments after cleanup/minimum text filters.

An audio segmentation smoke test succeeded:

```text
manifests/bronze/audio_segment_smoke_the_doers_qccffc.jsonl
audio/bronze_smoke/QcCFFCsrHJA/*.flac
```

This downloaded one 56.6MiB source audio file and cut **8 FLAC clips / 53.5 seconds** at 16kHz mono. `ffprobe` confirmed all smoke-test clips exist with expected durations.

Random review sample 001:

```text
manifests/bronze/review_sample_001_the_doers_segments_200.jsonl
manifests/bronze/review_sample_001_the_doers_audio.jsonl
reports/review_sample_001_the_doers_audio_qc.tsv
```

This sampled **200 caption segments / 23.5 minutes** across all 36 videos. Audio download/cutting produced **157 clips / 18.5 minutes**; **43 sampled rows failed** because 7 source videos timed out under the 90-second per-video download cap. The successful clips are stored under `audio/review_sample_001/`.

Lightweight QC on the 157 successful clips:

| Metric | Result |
| --- | --- |
| Duration agreement | 157/157 exact within tolerance |
| Sample rate | all 16kHz mono FLAC |
| RMS dBFS | median -19.85, p95 -15.03 |
| Silence ratio | median 0.008, p95 0.064 |
| Clipping ratio | median 0.0, max 0.0004 |

Interpretation: extraction and clipping mechanics are healthy for the review sample. This does **not** prove transcript correctness or training cleanliness.

The local review page is:

```text
reports/review_sample_001_the_doers.html
```

Open it in a browser, listen to each clip, compare the shown transcript, and label `keep`, `reject`, or `review`. The page stores labels in browser local storage and can export `review_labels.jsonl`.

Summarize real exported labels with:

```bash
python3 audio_cleaning/scripts/summarize_review_labels.py review_labels.jsonl --batch-hours 59.373
```

This reports accepted row/time rates plus a 95% Wilson interval projected onto the **59.37h** The Doers batch. Until this listening pass is complete, The Doers contributes **0 verified clean hours** and **59.37 bronze candidate hours**.

These The Doers segments are still **bronze**, not clean: the captions are native Nepali auto captions and show ASR-style errors. Count them as clean only after audio download, caption cleanup, VAD/segmentation, random listening review, and ASR committee or equivalent agreement.

Production note: for real promotion, prefer the existing `nepal-asr`/T9 path over this quick `.json3` pilot. The production no-Girish lane already processed original Nepali captions through cleaning, AST music/noise scoring, pyannote diarization, strict promotion, audit, and listening sample export. The local pilot should be used to validate review UX or spot-check current downloads, not as a second source of The Doers hours.

## Cleanliness evidence

The existing quality approach is already usable:

- ASR committee agreement for Chirp2: source text compared against Whisper/faster-whisper and wav2vec2-style systems; `max_pairwise_cer` threshold sweeps are preserved under `catalog/hf_manifests/audit/chirp2/...`.
- Manual dashboard calibration: promotion summaries record the manual decision/date/policy for Chirp2, Sushant, and YouTube.
- Sushant has no-reference quality scores: `ovrl`, `sig`, `bak`, `p808` fields are present in the metadata JSONL.
- YouTube caption rows are source-caption silver, not gold. The `wordtimed_fixed120` policy is currently the best YouTube rule because it avoids static rolling captions and caps chunk length. Native generated captions can be stable enough for reproducible silver-pair construction, but stability is not the same as transcript correctness.

Important caveat: `chirp2_silver_calibrated_gt1_reviewed` row-level `committee_decision` remains `reject`/`review`, but the dataset-level promotion says it was manually accepted. Keep it in training, but do not use it for held-out evaluation.

## TTS silver-pair verification gaps

For any active YouTube TTS lane, do **not** count candidate rows as TTS base
until `promotion/summary.json` and `audit/audit_summary.json` exist, the audit
reports valid rows/hours, and the post-audit verifier has recorded source proof,
text-script cleanup, and dedupe. Even then, treat the result as provisional
until these checks are recorded:

1. Source-caption proof: sample raw metadata/caption URLs and confirm the kept
   rows are original Nepali `ne-orig`, not translated `tlang=ne` tracks.
2. Listening sample: randomly inspect promoted keep rows for audio cleanliness,
   text-audio match, and no obvious background speakers/music.
3. Dedupe: compare promoted rows against existing TTS silver ledgers by
   `video_id`, source time window, text hash, and audio path/fingerprint when
   available.
4. Gate evidence: preserve row/hour counts from audio metrics, AST,
   diarization, promotion, and audit summaries in the catalog.
5. Durable handoff: package or register the final promoted manifest as a TTS
   silver-pair source of truth; do not rely on a transient work directory.

Known holes before those checks pass: classifiers can miss music/noise, pyannote
can mis-handle overlap, YouTube captions can drift or repeat, and caption-track
selection bugs can leak translated text. These holes are why candidate-deep and
other unverified queues remain at **0 TTS silver-pair hours** until final audit,
post-audit verification, dedupe, and sampling.

## Pipeline recommendation

Use the existing HF layout and add one normalized selection layer instead of creating another scattered tree.

Recommended tiers:

1. `gold`: SLR54 and any human-transcribed, license-clear set.
2. `silver_asr_committee`: rows with ASR committee agreement or manually calibrated CER thresholds.
3. `silver_source_reviewed`: source captions/transcripts accepted after manual random sample review.
4. `bronze_mined`: downloaded YouTube/podcast audio before ASR/VAD/quality gates.
5. `reject`: failed language, speech, duration, duplicate, or text-audio checks.

Recommended gates for new YouTube/podcast mining:

- Download metadata first: video id, channel id, title, duration, caption tracks, upload date, source URL.
- Prefer Nepali manual captions, then Nepali auto captions, then ASR-only fallback.
- Segment with VAD; keep 2-30s chunks, or <=12s for caption-timed YouTube chunks.
- Reject low Devanagari ratio, repeated rolling captions, bracket-only/non-speech captions, very high/low chars-per-sec.
- Score audio with no-reference quality (`DNSMOS`/SpeechScore style) and keep thresholds comparable to existing Sushant fields.
- Run at least two ASR systems where feasible; keep low CER/phone-error agreement rows.
- Dedupe by `(source, video_id, start, end)`, text hash, and audio fingerprint if available.
- Publish one manifest per promoted tier with exact rows/hours/missing-audio counts.

Current implemented scripts for this path:

```bash
python3 audio_cleaning/scripts/mine_youtube_bronze_metadata.py --per-channel 100 --include-channel-ids UCZbKwSM00cPCNCdJ-ClfqFQ
python3 audio_cleaning/scripts/download_youtube_captions.py audio_cleaning/manifests/bronze/download_batch_001_the_doers_native_ne_caption.jsonl --out-dir audio_cleaning/raw/captions/the_doers_batch001
python3 audio_cleaning/scripts/json3_captions_to_segments.py --caption-dir audio_cleaning/raw/captions/the_doers_batch001 --manifest audio_cleaning/manifests/bronze/download_batch_001_the_doers_native_ne_caption.jsonl --out audio_cleaning/manifests/bronze/the_doers_batch001_caption_segments.jsonl
python3 audio_cleaning/scripts/cut_youtube_audio_segments.py audio_cleaning/manifests/bronze/the_doers_batch001_caption_segments.jsonl --video-id QcCFFCsrHJA --max-segments-per-video 8
python3 audio_cleaning/scripts/build_review_sheet.py --manifest audio_cleaning/manifests/bronze/review_sample_001_the_doers_audio.jsonl --qc audio_cleaning/reports/review_sample_001_the_doers_audio_qc.tsv --out audio_cleaning/reports/review_sample_001_the_doers.html --title "The Doers Review Sample 001"
```

Useful external pieces to reuse:

- Silero VAD: https://github.com/snakers4/silero-vad
- WhisperX for word-level alignment/diarization workflows: https://github.com/m-bain/whisperx
- ClearerVoice/SpeechScore DNSMOS-style quality metrics: https://github.com/modelscope/ClearerVoice-Studio/blob/main/speechscore/README.md
- Vakyansh intelligent data pipelines for ASR data cleansing concepts: https://open-speech-ekstep.github.io/intelligent_data_pipelines/

## Remote scratch host

SSH access to `k2@100.97.238.103` works. The earlier shallow home-directory scan was misleading: k2 home is nearly full, but `/Volumes/T9` is mounted and has about **1.0TiB free**. The existing production artifacts are under:

```text
/Volumes/T9/asr_work/
```

Use `/Volumes/T9/asr_work` for bulk work, not k2 home. The existing pipeline checkout on k2 is:

```text
/Volumes/T9/asr_work/g2p_asr_tools/ASR
```

Do not launch the combined candidate-after-listening bulk runner until the listening review has approved those candidate channels. The guarded command in the existing checklist requires `ACK_LISTENING_REVIEW=1` intentionally.

## Nepali-English code-switch normalization

Nepali-English code-switching is common in podcasts and interviews, but YouTube
captions often write English loanwords in Devanagari. A parallel mixed-script
transcript (`text` kept as-is + `text_en_code_switched` with English loanwords
restored) is useful for ASR training and fine-tuning.

Scripts:

| Script | Purpose |
| --- | --- |
| `scripts/init_code_switch_seed.py` | Curated Devanagari→English seed lexicon (`data/code_switch_seed.json`). |
| `scripts/build_code_switch_lexicon.py` | Builds the production lexicon from the seed and writes an audit TSV of auto candidates. |
| `scripts/apply_code_switch.py` | Applies the lexicon to a local JSONL manifest and writes a side-car. |
| `scripts/apply_code_switch_to_hf.py` | Downloads a private/gated HF file, applies the lexicon, and saves/uploads a side-car JSONL. |

Key files:

```text
data/code_switch_lexicon.json                                       # 963 high-precision entries
data/code_switch_lexicon_candidates.tsv                             # audit file with auto candidates
catalog/hf_machine_clean_unique_audio_manifest_20260614/hf_machine_clean_unique_audio_manifest.code_switched.jsonl
catalog/nepali_tts_ready_code_switch/silver_clean_code_switched.jsonl
catalog/nepali_tts_ready_code_switch/REVIEW_NOTES.md                # qualitative review + remaining holes
```

Build the lexicon and apply it locally:

```bash
python3 audio_cleaning/scripts/build_code_switch_lexicon.py
python3 audio_cleaning/scripts/apply_code_switch.py \
    --lexicon audio_cleaning/data/code_switch_lexicon.json \
    --input  <manifest>.jsonl \
    --output <manifest>.code_switched.jsonl
```

Apply it to a private/gated HF file. The script reads the token from `--hf-token`,
`HF_TOKEN`, or `HF_TOKEN=...` in `~/.fmw` (in that order). `voidash/nepali-tts-ready`
is a dataset, so `--repo-type dataset` is used:

```bash
python3 audio_cleaning/scripts/apply_code_switch_to_hf.py \
    --repo-id voidash/nepali-tts-ready \
    --repo-type dataset \
    --repo-file silver_clean/silver_clean_metadata.jsonl.gz \
    --lexicon audio_cleaning/data/code_switch_lexicon.json \
    --output-dir audio_cleaning/catalog/nepali_tts_ready_code_switch \
    --output-name silver_clean_code_switched.jsonl
```

To upload the side-car back to HF as well, add `--push-repo-id <repo>`.

Validation results:

| Source | Records | Records with replacements | Total replacements |
| --- | ---: | ---: | ---: |
| Bijay13 machine-clean sample | 31,355 | 6,753 | 9,488 |
| `voidash/nepali-tts-ready/silver_clean` | 60,121 | 21,346 | 33,161 |

Nepali suffixes are preserved, e.g. `कम्पनीको` → `companyको`. A qualitative review
and list of remaining holes is in
`catalog/nepali_tts_ready_code_switch/REVIEW_NOTES.md`.

Caveats / next steps:

1. **Auto candidates are not merged automatically.** `data/code_switch_lexicon_candidates.tsv` contains 220 noisy fold-based matches; review before adding any to the production lexicon.
2. **The output is a side-car.** Keep the original `text` field intact and use `text_en_code_switched` for ASR training variants; the `code_switch_replacements` field records every replaced span.
3. **Precision over recall.** The seed is conservative; if ASR training wants more code-switch signal, selectively promote high-confidence candidates from the audit TSV rather than widening the matcher.

## Next actions

1. Treat **758.2035h** as ASR reference context only for the current TTS work; for TTS base, count only audited silver audio-text pairs such as the existing **56.46h** strict no-Girish handoff and newly audited TTS silver manifests.
2. Use the existing `nepal-asr` scripts and T9 lanes for production promotion; keep `audio_cleaning` as the consolidation/review folder.
3. Finish or record human listening review for the prepared candidate-after-listening channels before setting `ACK_LISTENING_REVIEW=1`.
4. For transcript work, accept only original Nepali captions (`ne-orig`) or ASR/human transcripts verified against the audio. Do not use translated YouTube `ne` captions as clean transcripts.
5. Promote only batches with reproducible manifest summaries, non-overlap checks against HF/T9 catalogs, and explicit ASR-vs-TTS ledger status.
