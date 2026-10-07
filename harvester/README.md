# Nepali YouTube harvester

> **Downloading across many machines** (coordinator + workers, the `ne-orig` rule, one command to join): see [`swarm/README.md`](swarm/README.md).

Discovery → download → postprocess → publish, built to add ~13,000 net hours of Nepali
speech to the ~7,000 the corpus already holds.

Output conforms to the canonical parquet schema that
`audio_cleaning/queryable_t4_pipeline/qpipe/stage_build.py:38-86` already publishes, so
new data folds into the unified index through the existing `qpipe fold` stage.

## Why this exists

Discovery was the ceiling. The previous approach enumerated **16 hand-typed channels**
across two TSVs sourced from a blog post, and `audio_cleaning/README.md:160` records the
result: *"Non-guarded podcast top-50 residual is exhausted."* 13,000 hours cannot come out
of 16 channels, and it cannot come out of podcasts alone.

Three things were missing and are the substance of this package:

| Problem | Evidence | What this does |
|---|---|---|
| No programmatic discovery | 16 seed rows, manually curated | API + yt-dlp enumeration, search seeding, description-graph expansion, language gating |
| No resume | `mine_youtube_bronze_metadata.py:264` buffers every row and truncates the manifest at the end — a crash loses the run | SQLite state store; every stage claims, completes, retries and reclaims |
| Duplicates caught far too late | one batch was **69% duplicate**, found only after download + AST + diarization + audit (`audio_cleaning/README.md:265-277`) | `seen_video` index checked at discovery, before any bandwidth is spent |

## The binding constraint is egress IPs

Measured against live YouTube on 2026-10-06 (full detail in **[FINDINGS.md](FINDINGS.md)**):

- Raw transfer is fast: **640–713 audio-hours per wall-hour** at concurrency 4, ~51 MB
  per audio-hour.
- But a single residential IP was **bot-walled after 11 videos / 21 audio-hours** of
  unpaced downloading, and the block is **IP-wide**, not per-video.

So throughput is set by how many egress IPs (or authenticated sessions) you have, not by
bandwidth, boxes, or GPUs. At the shipped pacing of 8 videos/hour/IP, one IP sustains
roughly **350 audio-hours/day** → ~3 IPs to reach 29,000 gross hours in a month.

GPU postprocessing for 13,000 net hours is ~300–600 GPU-hours — days, not months. **Plan
around acquiring IPs, not compute.**

The pipeline therefore rejects as early and as cheaply as possible: `seen_video` before
anything, metadata language gating before queueing, and YouTube's own audio-language tag
at probe time — which rejected **43% of a Nepali podcast catalogue as English audio**
before a single byte was downloaded.

## Exact steps

### 0. System packages

`ffmpeg` is required by the standardize stage. `deno` is required by yt-dlp — without a
JS runtime it still runs but **silently returns fewer formats**, which looks exactly like
throttling.

```bash
# macOS
brew install ffmpeg deno

# Debian / Ubuntu
sudo apt-get update && sudo apt-get install -y ffmpeg
curl -fsSL https://deno.land/install.sh | sh    # then add ~/.deno/bin to PATH
```

### 1. Install

```bash
cd harvester
./setup.sh                      # harvest side only (no CUDA, ~1 min)
GPU=1 ./setup.sh                # also installs torch + the postprocessing stack
source .venv/bin/activate
export WORK=/data/harvest       # anywhere with room; plan ~51 MB per audio-hour
```

### 2. Credentials

```bash
export HF_TOKEN=hf_...          # needs read on the private voidash datasets
export YOUTUBE_API_KEY=...      # optional; without it discovery uses yt-dlp
```
Both are also read from `~/.fmw` as `HF_TOKEN=` / `YOUTUBE_API_KEY=` lines.

### 3. Measure this box — do this first, do not skip it

```bash
python -m harvest.cli --work $WORK diagnose --concurrency 1,2,4
```

Read the `verdict` block. What matters:

- `working_clients` — if empty **and** `any_blocking_observed` is false, it is a
  toolchain problem (stale yt-dlp, or no JS runtime), **not** your IP. Upgrade yt-dlp.
- `js_runtime_present` — must be `true`.
- `po_token_provider_required` — was `false` when measured; if `true`, run a bgutil
  provider on `127.0.0.1:4416` and set `download.pot_provider_url`.
- `schedule_projection.single_box_days` — a *burst* figure. The sustained number is
  lower and governed by IP rate limiting; see [FINDINGS.md](FINDINGS.md).

### 4. Index what the corpus already holds

Do this before discovering anything. It is what stops the pipeline re-downloading videos
the corpus already has — a past batch turned out 69% duplicate, discovered only after
download, AST, diarization and audit had all been paid for.

```bash
python -m harvest.cli --work $WORK backfill --hf all
# or from local manifests:
python -m harvest.cli --work $WORK backfill --files /path/to/*.parquet --source v6_index
```

### 5. Discover

```bash
python -m harvest.cli --work $WORK discover --channels 50 --expand
python -m harvest.cli --work $WORK discover --search          # costs 100 API units/query
python -m harvest.cli --work $WORK status
```

### 6. Probe, then download

```bash
python -m harvest.cli --work $WORK probe --limit 500 --threads 8
python -m harvest.cli --work $WORK download --forever
```

Both stages draw from **one shared per-IP hourly request budget** (`max_requests_per_host_per_hour`,
default 40) and honour the same cooldowns — YouTube rate-limits the IP, not the stage.
Probe is the higher-volume consumer (everything is probed, only survivors are
downloaded), so its thread count is clamped to `concurrency_per_host`. Both idle rather
than overspend the budget. Run one worker per egress IP.

**If you get bot-walled** (`Sign in to confirm you're not a bot`), the worker cools that
IP down on its own and requeues the video without penalising it. To push throughput
higher you need either more IPs or cookies:

```yaml
# config/default.yaml
download:
  cookies_from_browser: chrome        # or: firefox, chrome:ProfileName
  # cookiefile: /path/to/cookies.txt  # exported from a logged-in browser
```

Use a **throwaway account** — cookie-authenticated scraping can get an account flagged.

### 7. Watch it

```bash
python -m harvest.cli --work $WORK status
python -m harvest.cli --work $WORK reclaim    # after a crash, frees stuck rows
python -m harvest.cli --work $WORK retry      # requeue dead-lettered videos
```

## Credentials

| Variable | Needed for | Fallback |
|---|---|---|
| `HF_TOKEN` | backfill, publish | `hf auth login`, or `HF_TOKEN=` in `~/.fmw` |
| `YOUTUBE_API_KEY` | cheap channel enumeration | `YOUTUBE_API_KEY=` in `~/.fmw`; without it, discovery falls back to yt-dlp |

No passwords are stored in this package. (For the record: a plaintext k2 SSH password is
committed in 41 files elsewhere in this repo — `inventory_k2_cleaner_deployment.py:21`,
`audio_cleaning/monitor_upload.sh:5` — and is worth rotating independently of this work.)

## Commands

| Command | What it does |
|---|---|
| `init` | create the work directory and state DB |
| `diagnose` | Phase 0: toolchain, client ladder, throughput sweep, schedule projection |
| `backfill` | index videos already in the corpus (`--hf all`, or `--files`) |
| `discover` | enumerate channels and insert candidate videos |
| `status` | counts and hours by stage |
| `retry` | requeue dead-lettered videos |
| `reclaim` | return rows held by dead workers to their queues |

## State model

One row per video advancing through a fixed stage order:

```
probe → download → standardize → diarize → segment → gate → transcribe → enrich → build
```

Status is `pending:<stage>` when ready, `running:<stage>` while a worker holds it, plus
terminal `rejected` (deliberate, with a reason) and `failed:<stage>` (dead-lettered after
`max_attempts`, recoverable with `retry`).

Workers claim in a single transaction, so any number of them run concurrently with no
coordination beyond `state.db`. A worker that dies leaves rows that `reclaim` returns to
the queue. Everything funnels through `harvest/db.py`, so swapping SQLite for Postgres
when the fleet goes multi-machine is a change in one file.

## Design notes

**Client ladder before PO tokens.** YouTube binds GVS PO tokens *per video id*, so a
token-requiring client means one token generation per video. `tv`, `web_embedded` and
`android_vr` need no token and are tried first; `mweb` plus a local bgutil provider is
the fallback. This is the difference between needing a token service for all ~25,000
videos and needing it for the residue.

**Native vs translated captions.** Ported from `mine_youtube_bronze_metadata.py:58-90`.
YouTube exposes auto-*translated* tracks under the same language key as native ones, so
a naive `automatic_captions["ne"]` check accepts machine translations of Hindi or English
audio as Nepali transcripts. A native track has `lang=ne` and no `tlang=`. The whole
transcript policy rests on this.

**Nepali vs Hindi.** Devanagari ratio is not enough — Hindi shares the script. The gate
scores Nepali-only against Hindi-only function words (the copula alone, `छ`/`छन्` vs
`है`/`हैं`, separates most real text), optionally backed by fastText `lid.176`. A video's
own score is blended against its channel's *by how much evidence it has*: an English
title inherits the channel prior, while a clearly-Hindi title overrides it. A plain
`max()` here was wrong — it let a good channel's prior drag Hindi videos past the gate,
so the per-video check could never reject anything.

**Uploads playlist, not search.** `search.list` costs 100 API units; `playlistItems.list`
costs 1 unit per 50 videos. A 2,000-video channel enumerates for ~40 units, so the default
10k/day quota covers ~250 channels. Search is used only to *find* channels.

## Calibration debts

Two thresholds are deliberately not set to guessed values:

1. **Cleanliness bands** (`gate.*`) are inherited from `qpipe/stage_build.py:98-107`,
   which the qpipe README describes as *"triage bands, not calibrated against human
   review."* Run a listening pack, recalibrate, then set `gate.calibrated: true`.
2. **Cross-channel speaker threshold** (`speakers.cross_channel_threshold`) is `null` on
   purpose. A loose cross-video threshold is what collapsed chirp2 into a single
   mega-cluster (`queryable_t4_pipeline/README.md:87-90`). It must come from a
   calibration sweep against a labelled dev set at a target false-merge rate.

## Status

**Implemented, and exercised against live YouTube:** state store, config, language gate,
YouTube API client, yt-dlp wrapper with caption classification, discovery, probe,
download (with per-IP rate limiting and cooldown), standardize, corpus backfill,
diagnostics, CLI.

End-to-end validation on real data: 82 videos discovered from 3 channels, 47 accepted /
35 rejected as English, **11 videos / 21.25 audio-hours / 1.09 GB actually downloaded**
and verified with ffprobe, before the IP was bot-walled — which the cooldown handled
correctly.

**Not yet implemented:** `diarize` (Sortformer), `segment`, `gate`, `transcribe`,
`enrich`, `speakers` (cross-channel clustering), `dedupe`, `build`, `publish`. Stage
stubs and config keys for all of them are in place.

```bash
python -m pytest tests/ -q      # 43 tests, no GPU, no network
```
