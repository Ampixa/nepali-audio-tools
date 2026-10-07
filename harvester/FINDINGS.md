# Measured findings — YouTube harvest viability

Run on 2026-10-06 against live YouTube from a single residential IP (Kathmandu),
yt-dlp `2026.09.27`, ffmpeg `9.0.2`, deno `2.9.7`. Everything below is measured, not
estimated. Re-run `harvest.cli diagnose` on the real harvest box before trusting any of
it — all of it depends on that box's egress IP.

## 1. The client ladder in the docs is wrong for this yt-dlp version

Swept every client against a real video. Only two return audio:

| client | audio formats | note |
|---|---:|---|
| `default` (yt-dlp picks) | 10 | best — tracks YouTube's changes on its own |
| `visionos` | 10 | |
| `tv`, `tv_simply`, `tv_downgraded` | 0 | "page needs to be reloaded" |
| `web`, `web_safari`, `web_embedded`, `mweb`, `ios` | 0 | "requested format is not available" |
| `android`, `android_vr` | 0 | metadata returns, but no audio-only formats |
| `web_creator` | 0 | demands cookies |

The yt-dlp PO Token Guide recommends `tv` / `web_embedded` / `android_vr` as the
"no PO token needed" clients. **On 2026.09 they return no usable audio at all.** The
config now ships the measured ladder (`default, visionos, mweb, tv_simply`).

**A PO token provider was not needed.** `po_token_provider_required: false`.

## 2. A JavaScript runtime is now required

yt-dlp 2026 deprecates extraction without one and *silently returns fewer formats*:

> No supported JavaScript runtime could be found. Only deno is enabled by default.

This failure mode looks exactly like throttling, which is why `diagnose` checks for it
explicitly and says so in its verdict. **Install deno.**

## 3. Burst throughput is excellent — and misleading

Four videos, concurrency sweep, no pacing:

| concurrency | audio-hours / wall-hour | median realtime factor | blocked |
|---:|---:|---:|---:|
| 1 | 104 | 137× | 0 |
| 2 | 412 | 172× | 0 |
| 4 | 640 | 196× | 0 |

A later 6-video batch at concurrency 4 hit **713 audio-hours per wall-hour**. Storage
cost is a consistent **~51 MB per audio-hour** (Opus 48 kHz stereo).

At face value that says 29,000 gross hours downloads in under two days. **That number is
wrong**, for the reason in the next section.

## 4. The real constraint: the IP is bot-walled after ~11 videos

A sustained run (6 batches × 8 videos, unpaced) succeeded for **11 videos / 21.25
audio-hours / 1.09 GB**, then every subsequent request returned:

```
ERROR: unable to download video data: HTTP Error 403: Forbidden
ERROR: [youtube] <id>: Sign in to confirm you're not a bot.
```

Verified explicitly: **the block is IP-wide, not video-specific.** Three unrelated videos
that had not been touched failed identically immediately afterwards, as did a video that
had succeeded minutes earlier.

Consequences now baked into the code:

- `concurrency_per_host` default dropped **4 → 2**.
- `sleep_interval_sec` raised **1 → 3** (max 5 → 12), with per-request jitter.
- **One shared `max_requests_per_host_per_hour: 40`**, drawn down by *both* probe and
  download and enforced by a rolling per-IP window in the `hosts` table. YouTube
  rate-limits the IP, not the stage, so separate budgets would only let the two stages
  ban each other. A worker that exhausts the budget idles instead of burning the IP.
- `cooldown_sec` raised **900 → 1800**.
- On a block, the video is returned to the queue **without** counting a failed attempt —
  it did nothing wrong — and the *host* is cooled down. The rest of the in-flight batch
  is aborted, since every remaining request from that IP is doomed anyway.

### Probe was the real culprit (PR #1 review)

The first version of this paced **download** carefully and left **probe** completely
unpaced: 8 threads by default, no host selection, no budget, no cooldown on a block, and
no abort. That is backwards — probe runs at the *higher* volume, because every discovered
video is probed but only the survivors are downloaded.

The measured ban supports this reading: it followed **~82 probes at 8–10 threads** and
then only ~13 download attempts. The probe burst is the more likely trigger.

Probe now gets exactly the same protections as download: host selection that honours
cooldowns, the shared hourly budget, jittered pacing, thread count clamped to
`concurrency_per_host`, cooldown-on-block, and abort-the-batch. Caught in review by
@voidash.

**Throughput is therefore set by egress IPs, not bandwidth or GPUs.** At 8 videos/hour/IP
and ~1.9 audio-hours per video, one IP sustains roughly **350 audio-hours/day**. Reaching
29,000 gross hours in 30 days needs on the order of **3 IPs**; in 90 days, **1 IP**.
These are planning figures from one measured block event, not a fitted curve — the real
budget should be tuned upward or downward from the block rate observed in production.

## 5. Cookies are the documented remedy, and are now supported

YouTube's own error points at authentication. `download.cookiefile` and
`download.cookies_from_browser` are both wired through. **Use a throwaway account** —
cookie-authenticated scraping can get an account flagged.

## 6. Nepali-vs-English rejection is large, and correct

Probed 82 real videos from three Nepali business-podcast channels:

| outcome | videos | hours |
|---|---:|---:|
| accepted (Nepali audio) | 47 | ~40 |
| rejected — English audio | 35 | 21.9 |

**43% of a Nepali podcast channel's catalogue is English audio.** Without this gate that
is 22 hours of wasted bandwidth and GPU in one small sample.

The rejections are corroborated by two independent signals that agreed in every case:

- YouTube's own audio-language tag (`info["language"]`), and
- the caption tracks — YouTube only auto-generates *native* captions in the language
  actually spoken, so an English episode has only auto-*translated* Nepali captions.

Every accepted video had `audio_lang=ne` **and** a native Nepali caption track. Every
rejected one had `audio_lang=en` **and** no native Nepali track, only translated.

Because the two signals are independent, a disagreement is informative rather than
noise — most likely a code-switched episode with a mis-set uploader tag. Those are now
kept (`p_nepali=0.55`, `lang_source=conflict_...`) and left for the audio-level language
check, instead of being discarded on one signal.

## 7. Caption availability is far better than the historical estimate

**47 of 47** accepted videos had native Nepali captions — 100% gold-lane eligible. The
earlier repo estimate was ~34% (`audio_cleaning/README.md:300-308`). Likely because that
probe sampled broadly while this one hit three caption-heavy podcast channels, so do not
generalise it — but it does suggest the gold lane is bigger than assumed on exactly the
long-form conversational content the corpus most wants.

## 8. Discovery is fast and cheap

yt-dlp flat-playlist enumeration of 3 channels: **82 videos / 64 gross hours in ~4
seconds**, no API quota. Probe (metadata + captions + language) ran at **~3 videos/second**
on 8 threads.

Discovery is not a bottleneck. Download is.

## What this changes about the plan

The original plan assumed download was ~95% of the calendar at 150–400 audio-hours/day
per box. Both halves of that were wrong:

- Raw transfer is ~40× faster than assumed (640–713 h/h, not ~15 h/h).
- But a single IP is rate-limited to roughly **350 audio-hours/day**, so the binding
  resource is **egress IPs**, not bandwidth, boxes, or GPUs.

GPU postprocessing for 13,000 net hours remains roughly 300–600 GPU-hours — days, not
months, on the 2×T4 plus L40S. **Plan around acquiring IPs (or authenticated sessions),
not around acquiring compute.**
