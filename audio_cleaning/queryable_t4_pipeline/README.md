# Queryable pipeline for the raw YouTube ASR drops (2x Tesla T4)

Turns the two raw Hugging Face drops that have audio + captions but **no who/how/quality
columns** into queryable datasets, and folds their metadata into a candidate v7 of the
unified corpus index.

| input (private, `voidash/`) | rows | hours | audio | state before this pipeline |
|---|---:|---:|---|---|
| `nepali-youtube-plus2000-v1` | 260,559 | 839.8 | FLAC 16 kHz | raw: id/text/video/channel only |
| `nepali-youtube-run3-v1` (rev. pinned at download) | 450,540 | 1,488.3 | FLAC (shards 0-6), Opus 24 kbps (rest) | raw, still being appended by the ubuntu publisher |

For comparison, the already-queryable inventory is `nepali-speech-corpus-v4` (v6 index,
791,762 segments / 1,773.8 h catalog, 1,081.7 h audio hosted), `nepali-chirp2-full-v1`
(248.4 h) and `nepali-youtube-plus500-v1` (618.4 h, enriched in Aug 2026 but not yet in the
unified index). "Queryable" means every row carries the columns in
`../paralinguistic_pipeline/QUERYABLE_DATASET_SPEC.md`: speaker id + hours, gender, style,
NVV flags, cleanliness, SNR, music/noise scores, so you can filter without downloading audio.

## What you need

- Linux box with the two T4s (16 GB each), NVIDIA driver >= 525, **>= 32 GB RAM**
  (single-row-group shards up to 2.4 GB are decoded in memory), **>= 150 GB free disk**
  (raw download 84 GB + one rebuilt shard + enrichment ~5 GB; more if you keep rebuilt shards).
- Internet access to huggingface.co (downloads ~85 GB; uploads ~85 GB if you publish).
- A Hugging Face token from Ashish with **read** access to the `voidash` private datasets
  (and **write** if you are publishing). `export HF_TOKEN=hf_...`.
- Python is handled by `uv` (installed by `setup.sh` if missing). No system packages needed:
  Opus/FLAC decode comes from the bundled libsndfile.

## Run it

```bash
export HF_TOKEN=hf_...            # or: hf auth login
./setup.sh                        # venv, torch cu121, deps, unit tests, token check (~5 min)
SMOKE=1 WORK=/data/qpipe_smoke ./run_all.sh     # 1 shard/dataset, 64 rows, no upload (~10 min)
WORK=/data/qpipe_work PUBLISH=0 ./run_all.sh    # full run, no upload
WORK=/data/qpipe_work PUBLISH=1 ./run_all.sh    # full run + upload to the *-queryable-v1 repos
```

**Flaky internet:** the download stage resumes partial files and retries up to 30 times, 30 s
apart. If it still fails, lower the parallel streams: `DL_WORKERS=1 ./run_all.sh`. Re-running
`run_all.sh` is always safe: finished shards are skipped.

`run_all.sh` runs the stages below in order. Each stage is resumable; a shard that finished
is skipped on re-run, a shard that was interrupted is redone. Logs: `$WORK/logs/`.
You can also run stages by hand: `python -m qpipe.cli --work $WORK <stage> --help`.

| # | stage | what it does | where it runs | expected time (2x T4) |
|---|---|---|---|---|
| 1 | `download` | `snapshot_download` of both drops pinned to one HF revision (recorded in `raw/<key>/REVISION`), size + footer verification; v6 index parquets | network | 84 GB, network-bound |
| 2 | `audit` | metadata-only counts (rows, hours, videos, channels, codec mix, duration quantiles, duplicate ids), overlap vs v6 / plus500 / each other; writes `audit/audit.json` + `audit/<key>_segments_meta.parquet` | CPU | 5-10 min |
| 3 | `enrich` | one worker per GPU; per segment: SNR proxy, silence/clipping ratios, AudioSet AST sigmoid scores (music, noise, speech, laughter, breath, throat clear, cough), f0 median + M/F vote, ECAPA embedding of the loudest 6 s window | GPU | ~30-40 segments/s/GPU → ~3-5 h for 711k segments |
| 4 | `speakers` | within-video agglomerative clustering (cos <= 0.45) → within-channel clustering of unit centroids (cos <= 0.30); per-speaker hours; gender majority vote | CPU | 20-40 min |
| 5 | `build` | canonical parquet shards (raw audio bytes untouched + all queryable columns), `meta/segments_metadata.parquet`, `meta/speakers.parquet`, dataset card; `--upload` streams each shard to HF and deletes it locally | CPU/network | 1-2 h (+ upload) |
| 6 | `fold` | v6 index + plus500 metadata + new metadata → `fold/unified_queryable_v7_candidate.parquet` and speaker index; excludes rows whose id or video already exists (counts in `fold/summary.json`) | CPU | 5 min |

## Watching it run (Weights & Biases)

Tracking is optional and switches on when `WANDB_API_KEY` is in the environment (Ashish sends
the key separately; never commit it):

```bash
export WANDB_API_KEY=...          # or: wandb login
export WANDB_PROJECT=nepali-queryable-corpus   # default; WANDB_ENTITY optional
```

Every stage (and every enrich worker) becomes one run, grouped by the work directory name, at
https://wandb.ai → project `nepali-queryable-corpus`. What is there:

- enrich workers: `progress/rows_per_sec`, `progress/gpu_batch` (drops on CUDA OOM), per-shard
  rows / seconds / decode failures, and a **listening table** `samples/enriched_clips` with a few
  clips per shard, their audio, SNR, music/noise/speech/laughter scores and f0 vote, so you can
  ear-check the thresholds while it runs.
- audit / speakers / build / fold: their summary JSON as run summary fields plus the file as an
  artifact (rows, hours, overlap counts, speaker depth, cleanliness/tier/gender histograms).

`WANDB_DISABLED=1` turns it off; without a key it silently stays off.

## What to send back

- `$WORK/audit/audit.json`, `$WORK/speakers/summary.json`, `$WORK/out/build_summary.json`,
  `$WORK/fold/summary.json`, and `$WORK/logs/`.
- `$WORK/fold/*.parquet` (small) and `$WORK/out/<key>/meta/` (small).
- If `PUBLISH=1`: the two dataset repos named in `qpipe/common.py` (`DATASETS[...]["publish_repo"]`).
  Override with `--publish-repo run3=someone/name` on `build` and `fold`.

## Decisions baked in (change in `qpipe/*.py` if you disagree)

- **Audio is not re-encoded.** run3 shards 7+ are Opus 24 kbps (lossy); they stay Opus and the
  `audio_codec` column says so. Re-encoding to FLAC would only add bytes.
- **Speaker ids are `chunk-clustered`** (per `QUERYABLE_DATASET_SPEC.md`), never merged across
  channels and never linked to v6/plus500 voices (their ECAPA centroids are on k2, not on HF).
  The thresholds are the conservative ones from `chirp2_cluster.py` / `new_crawl_cluster_anchored.py`;
  the loose cross-video merge that produced the chirp2 mega-cluster is deliberately not used.
- **Cleanliness** follows `publish_plus500.py`: music >= 0.2 → noisy, SNR >= 25 dB → clean,
  >= 12 → moderate, else noisy. `tier = clean_tts` iff clean. NVV flags use sigmoid >= 0.30.
  All of these are triage bands, not calibrated against human review.
- **No ASR-eligibility claim.** The rights / transcript-calibration / dedup contract in
  `../../GOAL.md` is not evaluated; `fold/summary.json` reports inventory hours and leaves
  `asr_eligible_hours` null on purpose.
- **Rows without a quality contract are never published**: undecodable audio or a missing
  enrichment row drops the segment from the canonical shard (counted in `build_stats.json`).
  A shard with > 5 % decode failures stops the enrich worker instead of being marked done.

## Layout

```
qpipe/common.py          datasets, paths, HF token, audio decode
qpipe/stage_download.py  stage 1     qpipe/stage_speakers.py  stage 4
qpipe/stage_audit.py     stage 2     qpipe/stage_build.py     stage 5
qpipe/stage_enrich.py    stage 3     qpipe/stage_fold.py      stage 6
qpipe/cli.py             python -m qpipe.cli
tests/test_units.py      model-free tests (setup.sh runs them)
```
