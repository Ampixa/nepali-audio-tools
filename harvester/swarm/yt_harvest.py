#!/usr/bin/env python3
"""YouTube audio harvester for ASR corpora. A rewrite, not a patch.

`yt_campaign.py` was a linear plan-walk with fixed sleeps and a stop-on-limit breaker. It
worked, but it treats the platform's pushback as fatal when measurement says it is not:

    2026-09-11, one IP, minutes after it was challenged on this exact video:
        default      OK        tv           page needs reload
        android      OK        ios          format unavailable
        mweb         OK        web_safari   format unavailable
        tv_simply    OK

**The challenge is transient and rate-driven.** A harvester should slow down, not stop.

2026-09-29 correction: the per-client table above did not hold. Every non-default client
later scored 0 successes (see ClientPool.report), and by 09-29 all of them fail anonymously
(SABR-only, "page needs reload", or GVS PO token -> 403). Client rotation is gone; CLIENTS is
`default` only and a challenge means back off. The MBP-2 runs were also not anonymous: a user
yt-dlp config injected `--cookies` until `--ignore-config` was added.

What it does differently
------------------------
* **One client, backoff on challenge.** See CLIENTS for why rotation was removed.
* **AIMD pacing.** The delay adapts: it decays gently while things are clean and multiplies
  on every challenge. It finds the sustainable rate instead of guessing a sleep value.
  The per-IP ceiling is NOT known: the old 500-800 h/day figure came from a logged-in run.
  Re-measure with one worker before trusting any number.
* **Cooldown, not halt.** A burst of challenges pauses the worker for a growing interval.
  Only a sustained failure across every client aborts the run.
* **Host sharding.** Several machines can work one plan without colliding or coordinating:
  each takes the ids where `sha1(id) % shards == index`.
* **Audio only, always.** `bestaudio`; a video stream is never requested. Inline transcode
  to 16 kHz mono Opus, ~12x smaller than the source, and the source is deleted.
* **Telemetry.** Challenge rate and achieved hours/day are written continuously, so the
  ceiling is observed rather than discovered by being banned.

    # normally started by keepalive.sh from cron (see join.sh); by hand:
    SWARM_URL=https://swarm.ampixa.com SWARM_TOKEN=... python3 yt_harvest.py --root . --target-hours 1000
    python3 yt_harvest.py --plan plan.jsonl --root run1 --target-hours 1000       # without a coordinator
"""

from __future__ import annotations

import argparse
import collections
import dataclasses
import datetime as dt
import hashlib
import json
import os
import pathlib
import random
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

SR = 16000
YTDLP = shutil.which("yt-dlp") or "/usr/local/bin/yt-dlp"
FFMPEG = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"
FFPROBE = shutil.which("ffprobe") or "/opt/homebrew/bin/ffprobe"
_DENO = shutil.which("deno") or str(pathlib.Path.home() / ".deno/bin/deno")
_NODE = shutil.which("node")
# yt-dlp needs a JS runtime for YouTube's player. deno first (what upstream recommends); node >= 20 where deno
# has no build (32-bit ARM boards such as the Banana Pi).
JS_RUNTIME = (("deno", _DENO) if pathlib.Path(_DENO).exists() else ("node", _NODE) if _NODE else None)

# `default` only: yt-dlp's own client choice, which is what upstream tunes. Re-probed
# anonymously 2026-09-29: mweb/web_safari are SABR-only (no audio URL), tv says "page needs
# to be reloaded", android_vr needs a GVS PO token (403). Rotating to them on a challenge only
# multiplies requests while the IP is being throttled; a challenge means back off, and the
# Pacer + client cooldown already do that with one client.
CLIENTS = ["default"]

CHALLENGE = re.compile(
    # "Sign in to confirm your age" is one age-gated video, not the IP-wide wall: excluded here, UNAVAILABLE has it.
    r"Sign in to confirm(?! your age)|confirm you'?re not a bot|HTTP Error 429|Too Many Requests", re.I)
UNAVAILABLE = re.compile(
    r"Video unavailable|Private video|members-only|has been removed|not available in your "
    r"country|age.restricted|This live event|"
    # "Please sign in" = this video needs a logged-in account (we stay anonymous), so it can never succeed.
    # Seen per-video (nHoCQMWFm-k x7 on ubuntu, qm5tYnANSSw x5 on omv), each retry wasting a request. The IP-wide
    # bot wall says "Sign in to confirm ..." and is matched by CHALLENGE, which fetch() checks first.
    r"Please sign in\b|confirm your age", re.I)
# Symptoms of the wrong client rather than a bad video.
WRONG_CLIENT = re.compile(
    r"Requested format is not available|page needs to be reloaded|"
    r"Only images are available|no video formats", re.I)


DEVANAGARI = re.compile(r"[\u0900-\u097F]")
LATIN = re.compile(r"[A-Za-z]")
# WebVTT cue timings and the header block carry Latin characters that say nothing about
# the caption language, so they are stripped before the script is measured.
VTT_NOISE = re.compile(
    r"^(?:WEBVTT|Kind:|Language:|NOTE|STYLE|REGION).*$|^[\d:.]+ *--> *[\d:.]+.*$|"
    r"^\s*$|<[^>]*>", re.M)


# Own-script ranges for caption checks (multilingual round, 2026-10-26). A language missing here is Latin-script:
# a script check cannot tell Filipino from English, so for those only YouTube's `xx-orig` track vouches for the
# language and the check is just "has real text".
SCRIPT = {"ne": "\u0900-\u097F", "my": "\u1000-\u109F", "km": "\u1780-\u17FF", "lo": "\u0E80-\u0EFF",
          "am": "\u1200-\u137F", "el": "\u0370-\u03FF\u1F00-\u1FFF", "hy": "\u0530-\u058F",
          "bg": "\u0400-\u04FF", "mk": "\u0400-\u04FF", "mn": "\u0400-\u04FF"}


def script_ratio(vtt_text: str, lang: str = "ne") -> float:
    """Share of the caption's letters in `lang`'s own script (see SCRIPT); Latin-script: 1.0 if >= 20 letters."""
    body = VTT_NOISE.sub("", vtt_text)
    lat = len(LATIN.findall(body))
    if lang not in SCRIPT:
        return 1.0 if lat >= 20 else 0.0
    own = len(re.findall(f"[{SCRIPT[lang]}]", body))
    return own / (own + lat) if own + lat else 0.0


def devanagari_ratio(vtt_text: str) -> float:
    """Share of cue letters that are Devanagari. English caption text scores ~0.0.

    A track's advertised language cannot be trusted. R0RAaEymEgc publishes a MANUAL track
    tagged `Language: ne` whose cues are English prose -- an uploader mislabelled their
    own translation, and no amount of metadata checking catches that. Reading the script
    does, in one cheap pass.
    """
    body = VTT_NOISE.sub("", vtt_text)
    dev, lat = len(DEVANAGARI.findall(body)), len(LATIN.findall(body))
    return dev / (dev + lat) if dev + lat else 0.0


class HarvestError(RuntimeError):
    """Configuration refusals. Not per-item failures."""


class Abort(RuntimeError):
    """Bot challenge on this client. Rotate; may eventually stop the run."""


class WrongLanguage(RuntimeError):
    """The video is not in Nepali. Record it so the plan never offers it again.

    60% of the first 491 h pulled from `outstanding_captioned.jsonl` turned out to be
    English, Hindi, and a long tail down to Danish and Swahili: the plan was built from
    "has captions" without ever checking which language those captions were in. Rejecting
    at metadata time costs one request; rejecting after the fact cost two hours of audio.
    """


class NoNeOrig(WrongLanguage):
    """Kept-video rule (user, 2026-10-07): no genuine `ne-orig` caption track, no save.

    YouTube only auto-generates `ne-orig` for audio it heard as Nepali, so it is the one label that is both
    Nepali-confirmed and usable as a transcript. 42% of kept hours before this rule (1,089 h) had no captions at
    all: videos with no language tag passed the `!language` filter and nothing checked them afterwards.
    """
    reason = "no ne-orig captions"


NE_ORIG_SUFFIX = ".ne-orig.vtt"


def has_ne_orig(names, lang: str = "ne") -> bool:
    return any(str(n).endswith(f".{lang}-orig.vtt") for n in names)


def drop_video_files(vid: str, *dirs: pathlib.Path) -> None:
    for d in dirs:
        for q in d.glob(f"{vid}.*"):
            q.unlink(missing_ok=True)


class ClientUnsuitable(RuntimeError):
    """This client cannot serve this video. Rotate WITHOUT counting a failure.

    Clients differ in which formats they expose. `android` answers metadata happily and
    then has no `bestaudio` stream, so a run that tried it first and gave up on the item
    recorded 119 "Requested format is not available" failures in ten minutes while
    downloading nothing. Format availability is a property of the client, not the video.
    """


# --------------------------------------------------------------------------- pacing

class Pacer:
    """AIMD delay control, per host.

    Additive decrease while clean, multiplicative increase on challenge — the same shape as
    TCP congestion control, and for the same reason: the ceiling is unknown, changes, and
    must be discovered without overshooting badly.
    """

    def __init__(self, base: float, ceiling: float) -> None:
        self.base = base
        self.ceiling = ceiling
        self.delay = base
        self._lock = threading.Lock()

    def ok(self) -> None:
        # Multiplicative decrease. The old `- 0.5 s` needed ~1,560 clean items (~16 days at 900 s)
        # to get back from max-delay to base after one burst of challenges (ubuntu, 2026-09-30).
        # 10% per clean item gets from 900 s to 120 s in ~20 items, i.e. a few hours.
        with self._lock:
            self.delay = max(self.base, self.delay * 0.9)

    def challenged(self) -> float:
        with self._lock:
            self.delay = min(self.ceiling, max(self.base, self.delay) * 2.0)
            return self.delay

    def wait(self) -> None:
        d = self.delay
        time.sleep(d + random.uniform(0, d * 0.35))


@dataclasses.dataclass
class ClientHealth:
    name: str
    ok: int = 0
    challenged: int = 0
    cooldown_until: float = 0.0
    retired: bool = False

    def available(self) -> bool:
        return not self.retired and time.time() >= self.cooldown_until

    def penalise(self, seconds: float) -> None:
        self.challenged += 1
        self.cooldown_until = time.time() + seconds


class ClientPool:
    """Rotates clients and rests the ones being challenged."""

    def __init__(self, names: list[str], retire_after: int = 5) -> None:
        self.health = {n: ClientHealth(n) for n in names}
        self.order_hint = list(names)
        self.retire_after = retire_after
        self._lock = threading.Lock()

    def order(self) -> list[str]:
        """Healthiest first, ties broken by the MEASURED preference order.

        Alphabetical ties put `android` first, which returns metadata but no bestaudio
        stream. Preference order comes from the 2026-09-11 client probe.
        """
        with self._lock:
            live = [h for h in self.health.values() if h.available()]
            if not live:
                live = list(self.health.values())        # all resting: try the least-bad
            rank = {n: i for i, n in enumerate(self.order_hint)}
            live.sort(key=lambda h: (h.challenged - h.ok, rank.get(h.name, 99)))
            return [h.name for h in live]

    def report(self, name: str, challenged: bool, cooldown: float) -> str | None:
        """Record an outcome. Returns a client name if this retired one.

        A client that has never once succeeded is not a fallback, it is a request
        multiplier. Anonymously, `android`, `mweb` and `tv_simply` expose no audio stream
        at all, so rotating to them turns one challenged item into four challenged
        requests -- amplifying load at exactly the moment the platform is telling us to
        back off. The 2026-09-11 10:07Z abort scored default:50/12 against android:0/10,
        mweb:0/9 and tv_simply:0/9: three quarters of the challenges bought nothing.

        The last client standing is never retired; losing every client is worse than
        keeping a bad one.
        """
        with self._lock:
            h = self.health[name]
            if challenged:
                h.penalise(cooldown)
            else:
                h.ok += 1
                return None
            if (h.ok == 0 and h.challenged >= self.retire_after and not h.retired
                    and sum(1 for x in self.health.values() if not x.retired) > 1):
                h.retired = True
                return name
            return None

    def all_resting(self) -> bool:
        with self._lock:
            return all(not h.available() for h in self.health.values())

    def summary(self) -> str:
        return " ".join(f"{h.name}:{h.ok}/{h.challenged}{'(retired)' if h.retired else ''}"
                        for h in self.health.values())


# --------------------------------------------------------------------------- state

class State:
    """Resumable. The daily budget is keyed on the date so a restart cannot reset it."""

    def __init__(self, path: pathlib.Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self.d = (json.loads(path.read_text(encoding="utf-8")) if path.exists()
                  else {"done": {}, "failed": {}, "gone": {}, "wrong_lang": {},
                        "daily": {}, "total_seconds": 0.0})
        for k in ("done", "failed", "gone", "wrong_lang", "daily"):
            self.d.setdefault(k, {})
        self.d.setdefault("total_seconds", 0.0)

    def today(self) -> str:
        return dt.date.today().isoformat()

    def day_hours(self) -> float:
        return float(self.d["daily"].get(self.today(), 0.0)) / 3600.0

    def total_hours(self) -> float:
        return float(self.d["total_seconds"]) / 3600.0

    def seen(self, vid: str) -> bool:
        # `failed` is deliberately absent: a failure can be transient and is worth one
        # more attempt on a later pass. `wrong_lang` is a permanent property of the video.
        return (vid in self.d["done"] or vid in self.d["gone"]
                or vid in self.d["wrong_lang"])

    def record(self, vid: str, seconds: float, row: dict) -> None:
        with self._lock:
            self.d["done"][vid] = row
            self.d["total_seconds"] += seconds
            t = self.today()
            self.d["daily"][t] = float(self.d["daily"].get(t, 0.0)) + seconds
            self._flush()

    def mark(self, bucket: str, vid: str, why: str) -> None:
        with self._lock:
            self.d[bucket][vid] = why[:200]
            self._flush()

    def _flush(self) -> None:
        # fsync before AND after the rename. Without it, a crash right after replace() can leave a
        # 0-byte state file on XFS (delayed allocation): ubuntu lost its whole state that way when it
        # went down at 2026-10-02 15:53, and every restart then died in json.loads.
        tmp = self.path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(self.d, ensure_ascii=False))
            fh.flush()
            os.fsync(fh.fileno())
        tmp.replace(self.path)
        dfd = os.open(self.path.parent, os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)


# --------------------------------------------------------------------------- fetching

def run(cmd: list[str], timeout: int) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def fetch(vid: str, client: str, a, root: pathlib.Path, lang: str = "ne") -> dict:
    """One attempt with one client. Raises on challenge so the caller can rotate."""
    raw, out = root / "raw", root / "audio16k"
    # --ignore-config: a user config (~/.config/yt-dlp/config on MBP-2 held `--cookies`) would
    # otherwise silently log every worker into one Google account and rewrite its cookie jar.
    cmd = [YTDLP, "--ignore-config", "--no-warnings", "--no-progress", "--no-playlist",
           # audio-only preferred; the fallback keeps a client that exposes no separate
           # audio stream usable, and ffmpeg discards any video track at transcode.
           "-f", a.audio_format,
           "-o", str(raw / "%(id)s.%(ext)s"),
           "--retries", "1", "--socket-timeout", "30",
           "--sleep-requests", str(a.sleep_requests),
           "--no-simulate",                          # --print implies --simulate otherwise
           "--print", "%(duration)s|%(language)s|%(upload_date)s|%(channel_id)s|%(title)s"]
    if a.require_nepali:
        # Multiple --match-filters are OR-ed. The filter runs on metadata BEFORE any media
        # is fetched, so a Hindi or Danish item costs one request instead of two hours of
        # audio. The second clause keeps items whose language field is absent: several
        # genuinely Nepali channels publish with no language set, and dropping those would
        # cost more than the unknown-language items are worth.
        cmd += ["--match-filters", f"language ~= (?i)^{lang}(-|$)",
                "--match-filters", "!language"]
    if JS_RUNTIME:
        cmd += ["--js-runtimes", f"{JS_RUNTIME[0]}:{JS_RUNTIME[1]}"]
    if client != "default":
        cmd += ["--extractor-args", f"youtube:player_client={client}"]
    if a.sub_langs:
        # --write-subs is human-authored tracks, --write-auto-subs is ASR ones. They are
        # separate switches: with only the latter, every `manual_ne` item in the plan came
        # back with no text at all, which is the one caption class worth the most to us.
        #
        # The `ne` code in --sub-langs is ONLY safe behind --require-nepali. On a Hindi or
        # English video YouTube also publishes a `ne` track, and that track is machine
        # translation of the original-language ASR -- text that never existed in Nepali.
        # Feeding it to a Nepali ASR model is worse than having no label at all.
        # Other languages ask for their original-language ASR track only: a plain `xx` track can be machine
        # translation, and only Nepali has the history that made `ne` worth keeping.
        cmd += ["--write-subs", "--write-auto-subs",
                "--sub-langs", a.sub_langs if lang == "ne" else f"{lang}-orig", "--sub-format", "vtt",
                "--sleep-subtitles", str(a.sleep_subtitles)]
    cmd.append(f"https://www.youtube.com/watch?v={vid}")

    p = run(cmd, timeout=a.item_timeout)
    blob = (p.stdout or "") + (p.stderr or "")
    if CHALLENGE.search(blob):
        raise Abort("challenge")                      # signal only; caller decides
    if UNAVAILABLE.search(blob):
        m = UNAVAILABLE.search(blob)
        raise HarvestError("gone: " + (m.group(0) if m else "unavailable"))
    if WRONG_CLIENT.search(blob):
        m = WRONG_CLIENT.search(blob)
        raise ClientUnsuitable(m.group(0) if m else "wrong client")
    if p.returncode != 0:
        raise HarvestError(f"rc={p.returncode}: {p.stderr.strip()[:160]}")

    meta = next((ln for ln in (p.stdout or "").splitlines() if "|" in ln), None)
    if a.require_nepali and meta is None:
        # A --match-filters rejection is SILENT: yt-dlp writes nothing and exits 0. There
        # is no message to match on, so the signal is the absence of the --print line that
        # a processed video always emits. Checked before the missing-audio branch below,
        # or every non-Nepali video reads as a download failure instead of a skip.
        for q in raw.glob(f"{vid}*"):
            q.unlink(missing_ok=True)
        raise WrongLanguage(vid)

    src = next((q for q in raw.glob(f"{vid}.*") if q.suffix != ".vtt"), None)
    if src is None:
        raise HarvestError("no audio file written")
    if a.require_ne_orig and not has_ne_orig((q.name for q in raw.glob(f"{vid}*.vtt")), lang):
        drop_video_files(vid, raw)
        raise NoNeOrig(vid)

    fields = (meta or "").split("|")
    common = {"id": vid, "client": client, "lang": lang,
              "language": fields[1] if len(fields) > 1 else None,
              "upload_date": fields[2] if len(fields) > 2 else None,
              "channel_id": fields[3] if len(fields) > 3 else None,
              "fetched_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    if a.download_only:
        # Weak hosts (the Pi) stop here: the raw download + captions go to another machine, which runs
        # finish() on them (process_inbox.py). Duration is YouTube's metadata until that machine measures it.
        try:
            seconds = float(fields[0])
        except (ValueError, IndexError):
            seconds = 0.0
        return {**common, "stage": "raw", "raw": f"raw/{src.name}", "duration": round(seconds, 3),
                "subs": sorted(q.name for q in raw.glob(f"{vid}*.vtt")), "src_bytes": src.stat().st_size}

    dst, seconds, subs, src_bytes = finish(vid, src, raw, out, a.bitrate, a.min_devanagari, a.keep_raw,
                                           a.item_timeout, lang)
    if a.require_ne_orig and not has_ne_orig(subs, lang):
        # the ne-orig track existed but finish() dropped it: its text is not Devanagari, so not Nepali
        drop_video_files(vid, raw, out)
        raise NoNeOrig(vid)
    return {**common, "audio": str(dst.relative_to(root)), "duration": round(seconds, 3),
            "subs": subs, "sample_rate": SR, "channels": 1,
            "codec": "opus", "bitrate": a.bitrate,
            "src_bytes": src_bytes, "opus_bytes": dst.stat().st_size}


def finish(vid: str, src: pathlib.Path, raw: pathlib.Path, out: pathlib.Path, bitrate: str,
           min_devanagari: float, keep_raw: bool, timeout: int,
           lang: str = "ne") -> tuple[pathlib.Path, float, list[str], int]:
    """Transcode one downloaded source to 16 kHz mono Opus, measure it, and keep only captions that are really
    Devanagari. Shared by fetch() and by process_inbox.py on the machine that processes a Pi's downloads."""
    dst = out / f"{vid}.opus"
    t = run([FFMPEG, "-nostdin", "-v", "error", "-y", "-i", str(src),
             "-ac", "1", "-ar", str(SR), "-c:a", "libopus", "-b:a", bitrate, str(dst)], timeout=timeout)
    if t.returncode != 0 or not dst.exists():
        raise HarvestError(f"ffmpeg: {t.stderr.strip()[:160]}")
    d = run([FFPROBE, "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", str(dst)], timeout=120)
    try:
        seconds = float(d.stdout.strip())
    except ValueError:
        raise HarvestError("ffprobe gave no duration")

    subs = []
    for q in sorted(raw.glob(f"{vid}*.vtt")):
        try:
            ratio = script_ratio(q.read_text(encoding="utf-8", errors="replace"), lang)
        except OSError as exc:
            raise HarvestError(f"unreadable subtitle {q.name}: {exc}") from exc
        if ratio < min_devanagari:
            q.unlink(missing_ok=True)               # mislabelled: not Nepali text at all
            continue
        subs.append(q.name)
    src_bytes = src.stat().st_size
    if not keep_raw:
        src.unlink(missing_ok=True)
    return dst, seconds, subs, src_bytes


# --------------------------------------------------------------------------- coordinator

class Coordinator:
    """Client for coordinator.py: lease one video at a time instead of walking a plan file, report each outcome.

    The coordinator is reached over plain HTTPS (Cloudflare Tunnel), so a worker needs no VPN. If it is down,
    lease() waits and retries rather than ending the run; a report that cannot be delivered is dropped after a
    few tries and the lease simply expires on the coordinator, which hands the video out again.
    """

    def __init__(self, url: str, token: str, langs: str = "ne") -> None:
        self.url = url.rstrip("/")
        self.token = token
        self.langs = langs

    def _call(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict | None]:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.url + path, data=data, method=method, headers={
            "Authorization": f"Bearer {self.token}", "Content-Type": "application/json",
            "User-Agent": "ampixa-swarm-worker/1", "X-Swarm-Langs": self.langs})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                raw = r.read()
                return r.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            try:
                return exc.code, json.loads(raw) if raw else None
            except json.JSONDecodeError:
                return exc.code, {"error": raw[:200].decode(errors="replace")}

    def lease(self, alive) -> dict | None:
        """Next video, or None when the queue is empty. Waits out coordinator outages while alive()."""
        while alive():
            try:
                code, obj = self._call("GET", "/lease")
            except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
                print(f"  coordinator unreachable ({exc}); retrying in 60 s", flush=True)
                time.sleep(60)
                continue
            if code == 200 and obj and obj.get("id"):
                return obj
            if code == 204:
                return None
            if code == 401:
                raise HarvestError("coordinator rejected the token (401); check SWARM_TOKEN")
            print(f"  coordinator said {code}: {obj}; retrying in 60 s", flush=True)
            time.sleep(60)
        return None

    def report(self, vid: str, status: str, seconds: float = 0.0, error: str = "") -> None:
        body = {"id": vid, "status": status, "seconds": round(float(seconds), 3), "error": error[:300]}
        for attempt in range(3):
            try:
                code, obj = self._call("POST", "/report", body)
                if code == 200:
                    return
                print(f"  report {vid} {status}: coordinator said {code} {obj}", flush=True)
                if code in (400, 401, 403, 404):
                    return  # will not succeed on retry
            except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
                print(f"  report {vid} {status} failed ({exc}); try {attempt + 1}/3", flush=True)
            time.sleep(10)


# --------------------------------------------------------------------------- plan

# --------------------------------------------------------------------------- egress

class EgressError(HarvestError):
    """Traffic is leaving from somewhere this harvester must not run from."""


# (url, ip key, country key, org key). Several, because one free lookup service rate-limits a
# shared home IP (ipinfo.io 429'd ubuntu's startup on 2026-09-30) and must not kill the run.
EGRESS_SOURCES = [("https://ipinfo.io/json", "ip", "country", "org"),
                  ("https://ifconfig.co/json", "ip", "country_iso", "asn_org")]


def egress() -> tuple[str, str, str]:
    """(ip, country, org) for whatever exit this host is currently using.
    Tries each lookup service in turn; raises the last error only if all of them fail."""
    last: Exception | None = None
    for url, k_ip, k_cc, k_org in EGRESS_SOURCES:
        req = urllib.request.Request(url, headers={"User-Agent": "yt_harvest/1.0",
                                                   "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                d = json.loads(r.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            print(f"  egress lookup via {url} failed: {exc}", flush=True)
            last = exc
            continue
        return d.get(k_ip, "?"), (d.get(k_cc) or "?").upper(), d.get(k_org, "?")
    raise last if last else RuntimeError("no egress sources configured")


def check_egress(want: str) -> tuple[str, str, str]:
    """Refuse to harvest from outside `want`.

    On 2026-09-11 this box rebooted, `wg-quick@wg0` was still enabled, and the run came
    back up exiting through a Singapore datacenter. Nothing reported it: the harvester has
    no idea which interface its traffic takes, and a datacenter exit is the single fastest
    way to get an IP challenged. A country check at startup costs one request and is the
    only thing standing between a reboot and a burned address.
    """
    ip, country, org = egress()
    if country != want.upper():
        raise EgressError(
            f"egress is {ip} ({country}, {org}) but --egress-country is {want}. "
            f"Refusing to harvest: check whether a VPN came back up "
            f"(systemctl is-enabled wg-quick@wg0).")
    return ip, country, org


def load_plan(path: pathlib.Path, shard: str) -> list[str]:
    if not path.is_file():
        raise HarvestError(f"plan not found: {path}")
    try:
        idx, total = (int(x) for x in shard.split("/"))
    except ValueError:
        raise HarvestError(f"--shard must look like 0/2, got {shard!r}")
    if not (total >= 1 and 0 <= idx < total):
        raise HarvestError(f"--shard {shard} out of range")

    ids, seen = [], set()
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        if line.startswith("{"):
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise HarvestError(f"{path}:{n}: {exc}")
            vid = row.get("id") or row.get("video_id")
        else:
            m = re.search(r"[A-Za-z0-9_-]{11}", line)
            vid = m.group(0) if m else None
        if not vid:
            raise HarvestError(f"{path}:{n}: no video id")
        if vid in seen:
            continue
        seen.add(vid)
        # Deterministic sharding: hosts partition one plan with no coordination.
        if int(hashlib.sha1(vid.encode()).hexdigest(), 16) % total == idx:
            ids.append(vid)
    if not ids:
        raise HarvestError(f"{path}: shard {shard} selected no ids")
    return ids


# --------------------------------------------------------------------------- main

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--plan", type=pathlib.Path,
                    help="jsonl of {id, duration} to walk in order (or use --coordinator)")
    ap.add_argument("--coordinator", default=os.environ.get("SWARM_URL"),
                    help="swarm coordinator URL; lease videos one at a time instead of a plan file")
    ap.add_argument("--token", default=os.environ.get("SWARM_TOKEN"),
                    help="this worker's coordinator token (default: $SWARM_TOKEN)")
    ap.add_argument("--root", type=pathlib.Path, required=True)
    ap.add_argument("--target-hours", type=float, required=True)
    ap.add_argument("--daily-cap-hours", type=float, default=900.0)
    ap.add_argument("--shard", default="0/1", help="index/total, e.g. 0/2")
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--base-delay", type=float, default=6.0)
    ap.add_argument("--max-delay", type=float, default=240.0)
    ap.add_argument("--client-cooldown", type=float, default=600.0)
    ap.add_argument("--abort-after", type=int, default=40,
                    help="consecutive challenges across ALL clients before giving up")
    ap.add_argument("--retire-client-after", type=int, default=5,
                    help="drop a player client from rotation after this many challenges "
                         "with zero successes. Rotating to a client that cannot serve "
                         "anonymous requests multiplies load exactly when throttled.")
    ap.add_argument("--skip-delay", type=float, default=2.0,
                    help="pause after rejecting a non-Nepali video. Much shorter than the "
                         "adaptive delay because no media was transferred.")
    ap.add_argument("--egress-country", default="NP",
                    help="two-letter country the traffic must exit from; empty disables "
                         "the check. A reboot that re-enables a VPN otherwise moves the "
                         "run onto a datacenter IP with nothing reporting it.")
    ap.add_argument("--egress-every", type=int, default=50,
                    help="re-check egress every N successful items; the tunnel can come "
                         "up mid-run, not only at boot.")
    ap.add_argument("--min-devanagari", type=float, default=0.5,
                    help="minimum share of caption letters that must be Devanagari for a "
                         "subtitle file to be kept. Catches tracks tagged Nepali whose "
                         "text is English, which metadata checks cannot.")
    ap.add_argument("--require-nepali", action=argparse.BooleanOptionalAction, default=True,
                    help="reject non-Nepali videos at metadata time, before any audio is "
                         "fetched. On by default: 60%% of the first 491 h harvested from "
                         "the captioned plan was English, Hindi or a long multilingual "
                         "tail. Also what makes the bare `ne` sub-lang safe to request.")
    ap.add_argument("--langs", default="ne",
                    help="comma list of YouTube language codes this worker harvests (sent as X-Swarm-Langs); the "
                         "coordinator hands out a non-ne video only to workers that list its language")
    ap.add_argument("--sub-langs", default="ne-orig,ne",
                    help="EXACT comma-separated codes; a glob like 'ne.*' matches 'new' "
                         "(Newari) and earns a 429. 'ne-orig' is the original-language "
                         "auto track; plain 'ne' is a human track on a Nepali video but "
                         "MACHINE TRANSLATION on a Hindi or English one, so requesting it "
                         "is only safe with --require-nepali.")
    ap.add_argument("--sleep-requests", type=float, default=2.0)
    ap.add_argument("--sleep-subtitles", type=float, default=3.0)
    ap.add_argument("--bitrate", default="24k")
    ap.add_argument("--item-timeout", type=int, default=2400)
    ap.add_argument("--keep-raw", action="store_true")
    ap.add_argument("--require-ne-orig", action=argparse.BooleanOptionalAction, default=True,
                    help="keep a video only if a genuine Nepali ne-orig caption track came with it (default on; "
                         "the project rule since 2026-10-07)")
    ap.add_argument("--download-only", action="store_true",
                    help="stop after yt-dlp: keep the raw download + captions for another machine to process "
                         "(process_inbox.py). No ffmpeg, ffprobe or caption check on this host.")
    ap.add_argument("--audio-format", default="bestaudio/bestaudio*/best",
                    help="yt-dlp -f selector; on a slow line e.g. '250/249/bestaudio' (Opus ~70/50 kbps): the "
                         "audio is re-encoded to 24 kbps Opus anyway")
    ap.add_argument("--min-free-gb", type=float, default=0.0,
                    help="pause (not abort) while the run folder's disk has less than this free")
    a = ap.parse_args(argv)
    if bool(a.plan) == bool(a.coordinator):
        ap.error("give exactly one of --plan or --coordinator")
    if a.coordinator and not a.token:
        ap.error("--coordinator needs --token (or $SWARM_TOKEN)")

    if a.workers > 3:
        raise HarvestError(f"--workers {a.workers} exceeds 3; six is what got us flagged")
    root = a.root
    for sub in ("raw", "audio16k", "logs", "state"):
        (root / sub).mkdir(parents=True, exist_ok=True)

    shard_tag = a.shard.replace("/", "of")
    state = State(root / "state" / f"harvest_{shard_tag}.json")
    telemetry = (root / "logs" / f"telemetry_{shard_tag}.jsonl").open("a", encoding="utf-8")
    manifest = (root / f"manifest_{shard_tag}.jsonl").open("a", encoding="utf-8")
    pool = ClientPool(CLIENTS, retire_after=a.retire_client_after)
    pacer = Pacer(a.base_delay, a.max_delay)
    coord = Coordinator(a.coordinator, a.token, a.langs) if a.coordinator else None
    plan = load_plan(a.plan, a.shard) if a.plan else []
    todo = [v for v in plan if not state.seen(v)]

    if a.egress_country:
        ip, country, org = check_egress(a.egress_country)
        print(f"egress {ip} ({country}) {org}")
    if coord:
        print(f"coordinator {coord.url}: leasing one video at a time")
    else:
        print(f"shard {a.shard}: {len(plan):,} of plan | {len(todo):,} outstanding")
    print(f"have {state.total_hours():,.1f} h | today {state.day_hours():.1f}/{a.daily_cap_hours} h "
          f"| target {a.target_hours:,.0f} h")
    print(f"clients {CLIENTS} | js {JS_RUNTIME[0] if JS_RUNTIME else 'NONE'} | "
          f"{a.workers} worker(s), anonymous\n", flush=True)

    stop = threading.Event()
    lock = threading.Lock()
    cursor = [0]
    since_check = [0]
    deferred: list[str] = []
    consecutive = [0]
    counts = collections.Counter()
    t_start = time.time()

    def take():
        """Hand out the next id: the plan first, then ids deferred by an IP-level block.

        Deferral exists because a challenge is a fact about the *IP*, not the video.
        Burning the id would silently shrink the plan every time YouTube throttles us.
        """
        if coord:
            got = coord.lease(lambda: not stop.is_set())
            return (got["id"], got.get("lang") or "ne") if got else None
        with lock:
            if stop.is_set():
                return None
            if cursor[0] < len(todo):
                v = todo[cursor[0]]
                cursor[0] += 1
                return v, "ne"
            if deferred:
                return deferred.pop(0), "ne"
            return None

    code_mtime = pathlib.Path(__file__).stat().st_mtime

    def worker(wid: int) -> None:
        while not stop.is_set():
            if pathlib.Path(__file__).stat().st_mtime != code_mtime:  # submit.py installed a newer version
                print("\ncode updated: stopping after this video; keepalive restarts on the new version",
                      flush=True)
                stop.set(); return
            if state.total_hours() >= a.target_hours:
                print(f"\ntarget reached: {state.total_hours():,.1f} h", flush=True)
                stop.set(); return
            if state.day_hours() >= a.daily_cap_hours:
                print(f"\ndaily cap reached: {state.day_hours():.1f} h", flush=True)
                stop.set(); return
            free_gb = shutil.disk_usage(root).free / 1e9
            if free_gb < a.min_free_gb:
                # Pause, don't fail: on the Pi this means the offload to k2 is behind (k2 down, link slow).
                # Downloading on would fill the SD card and corrupt the state file.
                print(f"  [w{wid}] only {free_gb:.1f} GB free (< {a.min_free_gb}); waiting for offload", flush=True)
                time.sleep(300)
                continue
            got = take()
            if got is None:
                return
            vid, lang = got
            if coord and state.seen(vid):
                # This host already settled it (history the coordinator was not told about): answer, don't refetch.
                known = ("ok" if vid in state.d["done"] else "gone" if vid in state.d["gone"] else "wrong_lang")
                seconds = (state.d["done"][vid] or {}).get("duration", 0) if known == "ok" else 0
                coord.report(vid, known, seconds=seconds)
                continue

            row = None
            challenged_here = False
            skipped = False
            for client in pool.order():
                try:
                    row = fetch(vid, client, a, root, lang)
                    pool.report(client, False, 0)
                    break
                except Abort:                       # challenged: rest this client, rotate
                    challenged_here = True
                    d = pacer.challenged()
                    gone = pool.report(client, True, a.client_cooldown)
                    if gone:
                        print(f"  retiring client {gone}: {a.retire_client_after} "
                              f"challenges, never once served a video", flush=True)
                    counts["challenge"] += 1
                    with lock:
                        consecutive[0] += 1
                        n = consecutive[0]
                    print(f"  [w{wid}] {vid} challenged on {client}; delay->{d:.0f}s "
                          f"({n} consecutive)", flush=True)
                    if n >= a.abort_after:
                        print(f"\nABORT: {n} consecutive challenges across all clients.",
                              file=sys.stderr)
                        stop.set(); return
                    if pool.all_resting():
                        time.sleep(min(a.max_delay, a.client_cooldown / 4))
                    continue
                except WrongLanguage as exc:
                    # A property of the video, not the client: do not rotate, do not retry.
                    why = getattr(exc, "reason", "not Nepali")
                    state.mark("wrong_lang", vid, why)
                    counts["no_ne_orig" if isinstance(exc, NoNeOrig) else "wrong_lang"] += 1
                    skipped = True
                    print(f"  [w{wid}] {vid} skipped: {why}", flush=True)
                    if coord:
                        coord.report(vid, "wrong_lang")
                    break
                except ClientUnsuitable as exc:
                    counts["wrong_client"] += 1
                    print(f"  [w{wid}] {vid} unsuitable on {client}: {exc}", flush=True)
                    continue                      # try the next client; NOT a failure
                except subprocess.TimeoutExpired:
                    state.mark("failed", vid, "timeout"); counts["timeout"] += 1
                    print(f"  [w{wid}] {vid} timed out on {client}", flush=True)
                    if coord:
                        coord.report(vid, "failed", error="timeout")
                    break
                except HarvestError as exc:
                    bucket = "gone" if str(exc).startswith("gone") else "failed"
                    state.mark(bucket, vid, str(exc)); counts[bucket] += 1
                    print(f"  [w{wid}] {vid} {bucket}: {exc}", flush=True)
                    if coord:
                        coord.report(vid, bucket, error=str(exc))
                    break

            if row is None:
                if challenged_here:
                    # Every client was challenged. That is the IP being throttled, not a
                    # bad video: put the id back so a later, calmer pass can have it. With a
                    # coordinator, "back" means the shared queue, so another IP can take it.
                    if coord:
                        coord.report(vid, "challenged")
                    else:
                        with lock:
                            deferred.append(vid)
                    counts["deferred"] += 1
                    print(f"  [w{wid}] {vid} deferred (all clients challenged)", flush=True)
                elif (vid not in state.d["failed"] and vid not in state.d["gone"]
                      and vid not in state.d["wrong_lang"]):
                    state.mark("failed", vid, "no client could serve this video")
                    print(f"  [w{wid}] {vid} failed: no client could serve it", flush=True)
                    if coord:
                        coord.report(vid, "failed", error="no client could serve this video")
                if skipped:
                    # A rejection is one metadata request that moved no media, so it does
                    # not deserve a transfer's worth of cooldown. Roughly 60% of this plan
                    # is non-Nepali; pacing those at full delay would spend most of the
                    # run's wall-clock waiting between requests that cost almost nothing.
                    time.sleep(a.skip_delay + random.uniform(0, a.skip_delay * 0.35))
                else:
                    pacer.wait()
                continue

            with lock:
                consecutive[0] = 0
                since_check[0] += 1
                due = a.egress_country and since_check[0] >= a.egress_every
                if due:
                    since_check[0] = 0
            if due:
                try:
                    ip, country, org = check_egress(a.egress_country)
                except EgressError as exc:
                    print(f"\nABORT: {exc}", file=sys.stderr)
                    stop.set(); return
                except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
                    # A lookup failure is not evidence of a bad exit. Say so and carry on;
                    # killing a good run over a DNS blip costs more than it protects.
                    print(f"  [w{wid}] egress check inconclusive: {exc}", flush=True)
            pacer.ok()
            state.record(vid, row["duration"], row)
            counts["ok"] += 1
            if coord:
                coord.report(vid, "ok", seconds=row["duration"])
            with lock:
                manifest.write(json.dumps(row, ensure_ascii=False) + "\n"); manifest.flush()
                el = max(1e-9, time.time() - t_start)
                telemetry.write(json.dumps({
                    "t": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "total_h": round(state.total_hours(), 3),
                    "today_h": round(state.day_hours(), 3),
                    "delay_s": round(pacer.delay, 1),
                    "rate_h_per_day": round(state.total_hours() / (el / 86400), 1),
                    "clients": pool.summary(), "counts": dict(counts),
                }, ensure_ascii=False) + "\n"); telemetry.flush()
            size = (f"{row['src_bytes'] / max(1, row['opus_bytes']):.0f}x smaller" if "opus_bytes" in row
                    else f"raw {row['src_bytes'] / 1e6:.0f} MB")  # download-only rows are not transcoded here
            print(f"  [w{wid}] ok {row['duration']/60:6.1f} min via {row['client']:<9s} "
                  f"| total {state.total_hours():7.1f} h | today {state.day_hours():6.1f} h "
                  f"| delay {pacer.delay:4.1f}s | {size}", flush=True)
            pacer.wait()

    threads = [threading.Thread(target=worker, args=(i,), daemon=True)
               for i in range(a.workers)]
    for t in threads:
        t.start()
    try:
        for t in threads:
            t.join()
    except KeyboardInterrupt:
        stop.set()
    manifest.close(); telemetry.close()

    hours = state.total_hours()
    elapsed = (time.time() - t_start) / 3600
    print(f"\n{hours:,.1f} h total | {state.day_hours():.1f} h today | "
          f"{elapsed:.2f} h elapsed -> {hours and counts['ok'] and (sum(r['duration'] for r in list(state.d['done'].values())[-counts['ok']:]) / 3600 / max(elapsed,1e-9)) or 0:.0f} h/day observed")
    print(f"counts: {dict(counts)} | clients {pool.summary()}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except HarvestError as exc:
        print(f"REFUSE: {exc}", file=sys.stderr)
        sys.exit(1)
