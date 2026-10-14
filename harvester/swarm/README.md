# harvester/swarm — crowd-harvest Nepali speech from YouTube

Anyone with a home internet connection can help build Ampixa's Nepali speech corpus. A small program on your
machine downloads one YouTube video at a time, keeps it only if YouTube's own Nepali caption track comes with it,
and once a day delivers what it kept to `https://swarm.ampixa.com`. Everything after that (checking, merging,
publishing to Hugging Face, training sets) is done by us.

```
 volunteer machine                         swarm.ampixa.com (EC2)                 Ampixa (operator)
 ────────────────────                      ──────────────────────                 ─────────────────
 yt_harvest.py  ── GET /lease ─────────►   coordinator.py: one queue,
                ◄─ video id ────────────   one lease at a time
 download, keep only if ne-orig
                ── POST /report ok ────►   records who has what
 submit.py (daily)                                                                 pull_submissions.py (every 30 min)
   pack new videos into tars                                                         rsync complete batches,
                ── PUT /submit/… ──────►   checks token, sha256, that every   ◄──    re-check sha256, then
   delete local copies once confirmed      video was leased to you and ok            coordinator.py pulled
                                                                                    publish_deltas.py → Hugging Face
```

## Join (volunteers)

You need:

- Linux or macOS (a Raspberry Pi works; Windows is not supported yet), Python 3.9+, ffmpeg
  (`sudo apt install ffmpeg` / `brew install ffmpeg`). On 32-bit ARM boards also `sudo apt install nodejs python3-venv`.
- An internet connection **no other volunteer uses** (check `curl -s https://ifconfig.co/ip`). Two machines behind
  one router are one connection; a second one only gets both blocked sooner.
- About 11 MB of disk per hour of speech until your daily delivery; 10 GB free is plenty.

Then one command, no sudo, no sign-up:

```
curl -fsSL https://swarm.ampixa.com/join.sh | sh
```

Optionally tell us who you are, so we can credit you or reach you if your machine misbehaves:

```
curl -fsSL https://swarm.ampixa.com/join.sh | SWARM_NAME=ram-pokhara SWARM_CONTACT=ram@example.com sh
```

(or from a checkout: `sh harvester/swarm/join.sh`).

What it does, all inside your home folder:

1. installs the pinned yt-dlp and a JavaScript runtime it needs (deno; node on 32-bit ARM);
2. copies the worker to `~/ampixa-swarm/` and registers the machine with the coordinator, which gives it a token:
   the machine's ID, used to hand it videos and accept its deliveries. One machine per internet connection: a
   second registration from the same connection is refused (or, if it is the same machine re-joining, gets a
   fresh token for the same worker);
3. stores the token in `~/ampixa-swarm/swarm.env`, readable only by you (re-running `join.sh` reuses it);
4. adds two cron entries: `# ampixa-swarm` (re)starts the downloader every 10 minutes if it is not running — after
   reboots, power cuts, crashes — and `# ampixa-swarm-submit` delivers the day's harvest once a day at a random
   time between 01:00 and 04:59;
5. starts the downloader right away and waits up to 90 s until it has connected to the coordinator, then says so
   (or shows why not). If no cron service is running (common on Arch / Fedora / Manjaro desktops, WSL and
   containers), it warns that restarts and the daily delivery will not happen and prints the command to start cron.

Re-running `join.sh` is safe; it reuses the saved token and updates everything in place. A second install folder on
the same machine is refused (it would register again and strand what the first folder has not delivered yet), and
so is a second device on the same connection while the first one is active. A machine that was reinstalled and has
been quiet for an hour gets a fresh token for its old worker.

### One-time refresh for existing workers

After the operator deploys `refresh.sh`, run as the same user that installed the worker:

```sh
curl -fsSL https://swarm.ampixa.com/refresh.sh | sh
```

For a custom installation, set its existing directory explicitly:

```sh
curl -fsSL https://swarm.ampixa.com/refresh.sh | SWARM_DIR=/path/to/existing/worker sh
```

This updates **only `submit.py`** to the reviewed delivery client (`/batch` confirmation from `f7a5f6f`
plus the daily self-update described under *Updates*, so this refresh is needed once). It checks the
saved identity and batch API, verifies the downloaded script's SHA-256 and syntax,
waits for an active delivery to finish, and replaces the script atomically. Tokens,
cron/custom flags, dependencies, running downloads, manifests and pending batches
are unchanged. No new registration or immediate delivery happens. Repeating it is
safe. If validation fails, the existing script stays in place; contact the operator.
The pinned checksum intentionally rejects a different future client version.

### Check that it works

- `tail -f ~/ampixa-swarm/run.log` shows `coordinator ...: leasing one video at a time`, then lines like
  `ok 31.0 min` (kept) or `skipped: no ne-orig captions` (most videos are skipped; that is normal).
- `tail ~/ampixa-swarm/submit.log` after the first delivery: `batch dYYMMDDHHMM confirmed: N videos, H h` and
  `removed local copies of N delivered videos`.
- Kept audio sits in `~/ampixa-swarm/audio16k/` (16 kHz mono Opus) with captions in `raw/*.ne-orig.vtt` until it is
  delivered.

### What gets delivered, and when it is deleted

`submit.py` asks the coordinator which of your videos it already has, packs only the rest into tar files of about
250 MB (`<video id>.opus`, `<video id>.ne-orig.vtt`, `<video id>.json` with the video's metadata) and uploads them.
The coordinator accepts a file only if its sha256 matches, its size fits the audio you reported, and every video
in it is one it leased to you and you reported as kept, with real content: the audio must be Ogg Opus as long as
the video you reported, the caption a WebVTT file that is mostly Devanagari, the metadata about that video. The
last file of a batch is its index; when the coordinator confirms it, `submit.py` deletes the delivered audio and
captions from your machine (`--keep` turns that off). If the upload is interrupted (power cut,
lost link, our disk full), the batch stays in `~/ampixa-swarm/submit_pending/` and is resumed the next day, before
anything new is packed. Nothing is deleted before the coordinator has confirmed it.

Only audio, YouTube's caption and the video's public metadata leave your machine. About you we keep only your
worker name, the contact you chose to give (if any) and your connection's public IP (used to allow one worker
per connection).

### Updates

Once a day, before delivering, `submit.py` compares the installed worker files with the ones the coordinator
publishes (`GET /kit`: sha256 of each) and replaces any that differ, after checking the download against that
sha256 and that it compiles. Only files already installed are touched; `swarm.env`, the manifest, audio and pending
batches never are. The downloader notices its file changed and restarts on the new version after its current
video. To opt out, add `SWARM_NO_UPDATE=1` before `submit.py` in the `# ampixa-swarm-submit` cron line (or pass
`--no-update`); then update by re-running `join.sh` from the same folder, which reuses your token and keeps your
harvest. Installs from before self-update existed (joined before 2026-10-13 17:06 UTC) stay safe without it: the
coordinator answers their older delivery logic correctly; the one-time `refresh.sh` above gives them self-update.

### Options (environment variables for `join.sh`)

- `SWARM_EXTRA="--audio-format 250/249/bestaudio"`: slow line (about 1 Mbit/s): downloads smaller Opus streams;
  the audio is re-encoded to 24 kbps anyway.
- `SWARM_EXTRA="--download-only --min-free-gb 2"`: a device too weak to transcode; see *Download-only devices*.
- `SWARM_COUNTRY=""`: disable the egress check (by default the worker refuses to run unless traffic leaves from
  Nepal, which catches a VPN that came back up after a reboot).
- `SWARM_DIR`: install somewhere other than `~/ampixa-swarm`.

### Pause or leave

`crontab -e` and comment out both `# ampixa-swarm` lines, then `pkill -f yt_harvest.py`. Uncomment to resume
where it stopped. To leave for good, also run `cd ~/ampixa-swarm && . ./swarm.env && $PY submit.py --root .` once
so nothing you harvested is lost, then delete `~/ampixa-swarm` and tell us so we can retire your token.

## Rules the code enforces

1. **`ne-orig` or nothing.** A video is kept only if YouTube's native Nepali auto-caption track (`ne-orig`) comes
   with it and its text is at least 50% Devanagari. Otherwise its files are deleted at once and it is recorded as
   rejected.
2. **Anonymous.** No cookies, accounts, proxies or VPNs. yt-dlp always runs with `--ignore-config`, so a stray user
   config cannot log it in. Signed-in harvesting risks the account and ties the downloads to a person; we do not do it.
3. **One worker per public IP.** YouTube rate-limits per IP.
4. **Slow and adaptive.** One video at a time; 150 s between videos, 60 s after a rejection; the gap doubles on a bot
   check (up to 900 s) and shrinks 10% per clean video. A home line runs for days at this pace without bot checks;
   shared carrier or office IPs get bot-checked almost at once.
5. **Never download or deliver a video twice.** Queues exclude everything already in the corpus and everything any
   worker has handled; the coordinator refuses a video that was already delivered.

## Troubleshooting

- `Sign in to confirm you're not a bot`: IP-wide bot check. The worker backs off by itself. If it keeps happening,
  look for a second worker on the same connection; a shared (carrier-grade NAT) connection may not work at all.
- `Please sign in` / `Sign in to confirm your age`: that one video needs an account. Recorded as unavailable.
- `HTTP Error 403` on one video: usually transient; retried later by any worker.
- `coordinator unreachable`: the worker waits and retries every 60 s.
- `submit.log` says `refused (507)`: our disk is momentarily full; your batch is kept and resent tomorrow.
- `submit.log` says `refused (422)` or `(409)`: tell us, with that line; something does not match the coordinator's
  records and nothing will be deleted on your side.
- The worker refuses to start with an egress error: traffic is leaving from outside Nepal (a VPN).
- After power cuts: set the BIOS to power on after AC loss; cron does the rest.

## Operator guide

### Coordinator (EC2, `swarm.ampixa.com`)

Standard library + SQLite. Lives in `/home/ubuntu/swarm/` with `deploy/ampixa-swarm.service` (systemd, capped at
200 MB / 50% CPU because the box also runs AFFiNE and mail) behind `deploy/nginx-swarm.conf` (TLS by certbot;
`/submit/` streams uploads up to 1.6 GB, everything else is capped at 8 KB and rate-limited).

```
python3 coordinator.py --db swarm.db add-worker NAME --url https://swarm.ampixa.com   # our own machines
python3 coordinator.py --db swarm.db disable-worker NAME [--enable]   # lock a misbehaving worker out
python3 coordinator.py --db swarm.db status          # queue, hours per worker, open leases, delivered batches
python3 coordinator.py --db swarm.db seed queue.jsonl
python3 coordinator.py --db swarm.db import-submitted NAME index/*.jsonl   # see "Moving a machine to submit.py"
```

`serve` takes `--submit-dir` (default `submissions/` next to the db) and `--min-free-gb` (default 2): uploads that
would leave less free space are refused with 507, so a full disk never takes down the other services. Hourly cron:
`reprioritize.py swarm.db` re-ranks the queue by each channel's `ne-orig` record (proven channels first, dead
channels last, `pinned` channels ahead of everything).

Joining is open (`POST /register`, no token): one worker per public IP (the last `X-Forwarded-For` hop nginx
adds), a connection that ran any worker in the last 7 days is refused, at most 30 new workers per hour, and a
re-join from the same connection re-issues that worker's token.
Deliveries are checked for content (`check_video`: Opus length vs the reported length, caption Devanagari share,
metadata id) and size (the worker's undelivered reported hours x 16 MB + 50 MB, checked before the body is
read).

API (`Authorization: Bearer <token>` except `/register`):

- `GET /lease`: next video (204 when the queue is empty). `POST /report {id, status, seconds, error}`, status
  `ok`, `wrong_lang`, `gone`, `failed` or `challenged`.
- `GET /whoami`, `GET /submitted` (ids this worker already delivered), `GET /submit/FILE` (does the coordinator hold
  it, with its sha256), `PUT /submit/FILE` (header `X-Sha256`, exact `Content-Length`): shards
  `WORKER-dYYMMDDHHMM-NNNNN.tar`, then the index `WORKER-dYYMMDDHHMM.jsonl`, which completes the batch.
- `GET /status`, `GET /healthz` (no token). `join.sh`, `yt_harvest.py`, `keepalive.sh`, `submit.py` and
  `pack_stage.py` are served without a token so `curl … | sh` works.

Queue rules: a lease expires after 3 h and the video goes back to the queue; a bot-checked video goes back without
penalty; a failed one is retried up to 3 times; `ok`, `wrong_lang` and `gone` are final.

### Receiving deliveries

On the operator machine (ours: `ubuntu`), every 30 minutes:

```
pull_submissions.py swarm.ampixa.com /home/ubuntu/swarm $DELTA_ROOT       # complete batches -> $DELTA_ROOT/<tag>/
publish_deltas.py $DELTA_ROOT voidash/nepali-youtube-neorig-staging       # upload + verify every file on the Hub
```

`pull_submissions.py` rsyncs each complete batch, re-checks every file against the sha256 recorded at upload, files
it as `<tag>/data/<worker>/*.tar` + `<tag>/index/*.jsonl`, and only then runs `coordinator.py pulled WORKER TAG`,
which deletes the coordinator's copy. Its SSH key is pinned in the coordinator's `authorized_keys` to
`deploy/swarm_pull_gate.py` (`command="…",restrict`), which allows exactly those three commands. `publish_deltas.py`
uploads every tag with files not yet listed in its `PUBLISHED.json` (`stage_upload.py`: `upload_large_folder`, then
size + sha256 of every file against the Hub) and is safe to re-run.

### Moving a machine to `submit.py`

A machine whose earlier harvest was staged another way must first have those videos recorded as delivered, or
`submit.py` would pack them again: `coordinator.py import-submitted NAME <all its staged index .jsonl files>`. Then
copy `submit.py` + `pack_stage.py` next to its `yt_harvest.py`, add the `# ampixa-swarm-submit` cron line (as
`join.sh` does) and stop staging it the old way.

### How videos are chosen

1. **Discover.** `discover.py OUT_DIR EXCLUDE_IDS.txt --religious-searches 40 [--religious-queries FILE]` (or
   `--child-searches`, `--channels`) lists candidates from YouTube searches and channel uploads using flat listings
   only (cheap, paced), skipping every id in the exclusion file.
2. **Label channels.** `label_channels.py channel_labels.csv OUT_DIR/candidates.jsonl`: category (keyword rules on
   name + titles) and title language (Nepali vs Hindi function words; Marathi is not detected, check big channels).
3. **Build the queue.** `make_queue.py queue.jsonl --labels channel_labels.csv --candidates … --exclude hf_ids.txt`
   drops Hindi-titled channels and excluded ids and ranks the rest (Hindu devotional, Buddhist, news / talk / kids /
   education / other, film / music, Christian).
4. **Seed** with `coordinator.py seed queue.jsonl`, then run `reprioritize.py` once.

Every queued video is still checked for a genuine `ne-orig` caption when it is downloaded; the queue only decides
order.

### Download-only devices

On a device too weak to transcode, run the worker with `--download-only --min-free-gb 2`, then on the device
`offload.py user@processing-host:pi_inbox ~/.ssh/key` and on the processing host `process_inbox.py ~/pi_inbox`
(both from cron). Raw offload doubles traffic on a slow uplink; a slow but capable device should transcode itself
(`--audio-format 250/249/bestaudio`) instead.

## Files

- `join.sh`: one-command volunteer setup (downloader + daily delivery cron)
- `yt_harvest.py`: downloader (coordinator mode or a plan file; `ne-orig` rule; adaptive pacing)
- `keepalive.sh`: cron entry point; a lock keeps exactly one downloader running
- `submit.py`, `pack_stage.py`: daily delivery (pack the new videos into tars, upload, resume, clean up)
- `coordinator.py`: queue + delivery server and admin CLI; `reprioritize.py`: hourly queue ranking
- `pull_submissions.py`, `publish_deltas.py`, `stage_upload.py`: operator side, from coordinator to Hugging Face
- `deploy/`: systemd unit, nginx site, SSH gate for the pull key
- `discover.py`, `label_channels.py`, `make_queue.py`: choosing what to download
- `offload.py`, `process_inbox.py`: download-only devices
- `test_swarm.py`: checks for the rules above, including delivery checks (`python test_swarm.py`)
- `requirements.txt`: pinned yt-dlp (+ pytest for the checks)
