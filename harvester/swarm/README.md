# harvester/swarm — download Nepali YouTube audio across many machines

One coordinator hands out videos; each worker machine downloads one video at a time on its own internet
connection and reports back. A worker needs only HTTPS to the coordinator: no VPN, no open ports.

This is the downloading side. `harvester/harvest` (the single-machine pipeline merged in #1) covers the stages
after download.

## Rules

1. **`ne-orig` or nothing.** A video is kept only if YouTube's native Nepali auto-caption track (`ne-orig`) comes
   with it and its text is at least 50% Devanagari. Otherwise its files are deleted at once and it is recorded as
   rejected. Before this rule, 42% of downloaded hours had no captions at all.
2. **Anonymous.** No cookies, accounts, proxies or VPNs. `yt_harvest.py` runs yt-dlp with `--ignore-config` so a
   stray user config cannot log it in.
3. **One worker per public IP.** YouTube rate-limits the IP. Two machines behind one router are one IP.
4. **Slow and adaptive.** One video at a time; 150 s between videos, 60 s after a rejection; the gap doubles on a
   bot check (up to 900 s) and shrinks 10% per clean video. Measured: a home line runs for days at this pace with
   no bot checks; an office line shared by many people does not.
5. **Never download a video twice.** Queues exclude everything already in the HF corpus and everything any
   worker has handled.

## Start a worker (Linux or macOS)

You need Python 3.9+, ffmpeg (`apt install ffmpeg` / `brew install ffmpeg`), a token from the coordinator admin,
and an internet connection no other worker uses (`curl -s https://ifconfig.co/ip`).

```
git clone https://github.com/Ampixa/nepali-audio-tools && cd nepali-audio-tools
SWARM_URL=https://swarm.ampixa.com SWARM_TOKEN=<your token> sh harvester/swarm/join.sh
```

or, without a checkout:

```
curl -fsSL https://swarm.ampixa.com/join.sh | SWARM_URL=https://swarm.ampixa.com SWARM_TOKEN=<your token> sh
```

No sudo. `join.sh` installs the pinned yt-dlp and deno into your home folder, copies the worker to
`~/ampixa-swarm/`, checks the token, stores it in `~/ampixa-swarm/swarm.env` (mode 600) and adds a cron entry
that starts the worker within 10 minutes and restarts it after reboots, power cuts or crashes. Re-running it is
safe.

Check it: `tail -f ~/ampixa-swarm/run.log` shows `coordinator ...: leasing one video at a time`, then lines like
`ok 31.0 min` or `skipped: no ne-orig captions`. Audio lands in `~/ampixa-swarm/audio16k/` (16 kHz mono Opus,
about 10 MB per hour), captions in `raw/*.ne-orig.vtt`, one JSON line per kept video in `manifest_0of1.jsonl`.

Options (environment variables for `join.sh`):

- `SWARM_EXTRA="--download-only --min-free-gb 2"`: weak devices (a Raspberry Pi) only download; pair with
  `offload.py` and `process_inbox.py` below.
- `SWARM_COUNTRY=""`: disable the egress check (by default the worker refuses to run unless traffic leaves from
  Nepal, which catches a VPN that came back up after a reboot).
- `SWARM_DIR`: install somewhere other than `~/ampixa-swarm`.

Pause a worker: comment out its `# ampixa-swarm` line in `crontab -e` and stop it. Uncommenting resumes it where
it stopped. Windows is not supported yet.

## How videos are chosen

1. **Discover.** `discover.py OUT_DIR EXCLUDE_IDS.txt --religious-searches 40` (or `--child-searches`, `--channels`)
   lists candidates from YouTube searches and channel uploads using flat listings only (cheap, paced), skipping
   every id in the exclusion file. Output: `OUT_DIR/candidates.jsonl`.
2. **Label channels.** `label_channels.py channel_labels.csv OUT_DIR/candidates.jsonl` gives each channel a
   category (keyword rules on name + titles) and a title language (Nepali vs Hindi function words). Review the
   CSV; `category_hits` shows why each label was given, and editing `category` is the override.
3. **Build the queue.** `make_queue.py queue.jsonl --labels channel_labels.csv --candidates OUT_DIR/candidates.jsonl
   --exclude hf_video_ids.txt` drops Hindi-titled channels and excluded ids and ranks the rest. Priority, lower
   first: Hindu devotional 10, Buddhist 20, news / talk / kids / education / other 30, film and music 40,
   Christian 50. Nothing is dropped for its category.
4. **Seed the coordinator.** `python3 coordinator.py --db swarm.db seed queue.jsonl` (ids it already has are left
   alone).

Every queued video is still checked for a genuine `ne-orig` caption when it is downloaded; the queue only
decides order.

## Run the coordinator (admin)

```
python3 coordinator.py --db swarm.db serve --bind 127.0.0.1 --port 8795     # behind nginx/TLS
python3 coordinator.py --db swarm.db add-worker NAME --url https://swarm.ampixa.com
python3 coordinator.py --db swarm.db status
```

Standard library + SQLite only. `add-worker` prints the token once (only its SHA-256 is stored) and the join
command to send. It also serves `join.sh`, `yt_harvest.py` and `keepalive.sh` from its own directory so
`curl ... | sh` works.

API (`Authorization: Bearer <token>`): `GET /lease` gives the next video (204 when the queue is empty);
`POST /report {id, status, seconds, error}` with status `ok`, `wrong_lang`, `gone`, `failed` or `challenged`;
`GET /status` gives queue counts, hours per worker and per category, and `leases`: which worker holds which video
and for how long. `GET /healthz` needs no token.

Queue rules: a lease expires after 3 h (the worker died or lost power) and the video goes back to the queue. A
bot-checked video goes back without penalty so another IP can take it. A failed video is retried by anyone up to
3 times. `ok`, `wrong_lang` and `gone` are final. Videos with status `hold` are never handed out (used to keep a
machine's work reserved while it still runs from a plan file); set them to `queued` to release them.

## Download-only devices

On a device too weak to transcode, run the worker with `--download-only --min-free-gb 2`: it keeps the raw
download and the `ne-orig` caption only (videos without `ne-orig` are rejected before anything is kept) and
pauses instead of filling the disk. Then:

- on the device, from cron: `offload.py user@processing-host:pi_inbox ~/.ssh/key` moves finished files (only those
  with a complete manifest row) to a stronger machine, with SSH keepalives and an rsync timeout so a stalled link
  fails fast;
- on that machine, from cron: `process_inbox.py ~/pi_inbox` transcodes, measures, re-checks the caption text and
  writes `manifest_processed.jsonl` / `manifest_rejected.jsonl`.

## Troubleshooting

- `Sign in to confirm you're not a bot`: IP-wide bot check. The worker backs off by itself. If it keeps
  happening, slow that machine down or look for a second worker on the same IP.
- `Please sign in` / `Sign in to confirm your age`: that one video needs an account. Recorded as unavailable.
- `HTTP Error 403` on one video: usually transient; retried later by any worker.
- `coordinator unreachable`: the worker waits and retries every 60 s.
- `only N GB free; waiting for offload`: a download-only device is full; check `offload.log` and the
  processing host.
- The worker refuses to start with an egress error: traffic is leaving from outside Nepal (a VPN).
- After power cuts: set the BIOS to power on after AC loss; cron does the rest.

## Files

- `coordinator.py`: queue server and admin CLI (stdlib + SQLite)
- `yt_harvest.py`: worker (coordinator mode or a plan file; ne-orig rule; adaptive pacing)
- `keepalive.sh`: cron entry point; a lock keeps exactly one worker running
- `join.sh`: one-command worker setup
- `discover.py`, `label_channels.py`, `make_queue.py`: choosing what to download
- `offload.py`, `process_inbox.py`: download-only devices
- `test_swarm.py`: checks for the rules above (`python test_swarm.py`)
- `requirements.txt`: pinned yt-dlp (+ pytest for the checks)
