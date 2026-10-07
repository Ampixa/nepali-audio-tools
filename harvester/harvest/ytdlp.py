"""yt-dlp wrapper: client ladder, PO tokens, caption classification, audio fetch.

Uses the yt-dlp **Python API**, not `subprocess`. The existing scripts spawn one process
per video (`mine_youtube_bronze_metadata.py:27,42`); at ~25,000 videos that is hours of
pure process-spawn overhead and makes connection reuse impossible.

Two things here are load-bearing:

**The client ladder.** YouTube binds GVS PO tokens per video id, so a token-requiring
client means one token generation per video. The `tv`, `web_embedded` and `android_vr`
clients need no PO token at all, so they are tried first; `mweb` plus a local token
provider is the fallback. This is the difference between needing a token service for
every video and needing it for the residue.

**Caption classification.** Ported from `mine_youtube_bronze_metadata.py:58-90`. YouTube
exposes auto-*translated* tracks under the same language key as native ones, so a naive
`automatic_captions["ne"]` check silently accepts machine translations of Hindi or
English audio as Nepali transcripts. A native track has `lang=ne` in its URL and no
`tlang=`. The entire transcript policy rests on this distinction.
"""

from __future__ import annotations

import logging
import random
import time
from pathlib import Path
from typing import Any

LOG = logging.getLogger("harvest.ytdlp")

# Client ladder, ordered by what MEASURED working on yt-dlp 2026.09 rather than by what
# the PO Token Guide recommends. Swept empirically against a real video:
#
#   default    10 audio formats  (yt-dlp picks; currently resolves through visionos)
#   visionos   10 audio formats
#   tv / tv_simply / tv_downgraded / web / web_safari / web_embedded / mweb / ios
#              0 formats -- "Requested format is not available" or "page needs reloading"
#   android / android_vr   return metadata but no audio-only formats
#   web_creator            demands cookies
#
# The documented "tv, web_embedded, android_vr need no PO token" advice is stale for this
# version: those clients now return no usable audio at all. Re-run
# `harvest.cli diagnose` after any yt-dlp upgrade -- this ordering has a shelf life.
#
# "default" means: do not pin player_client, let yt-dlp choose. It is first because
# yt-dlp's own default tracks YouTube's changes faster than a hard-coded list can.
DEFAULT_CLIENT = "default"
NO_TOKEN_CLIENTS = ("default", "visionos")
TOKEN_CLIENTS = ("mweb", "tv_simply")

# yt-dlp >= 2026 deprecates extraction without a JavaScript runtime and silently drops
# formats when none is present. deno is the only one enabled by default.
JS_RUNTIME_HINT = (
    "No JS runtime found. yt-dlp has deprecated extraction without one and will silently "
    "return fewer formats. Install deno (brew install deno / curl -fsSL https://deno.land/install.sh | sh)."
)

NEPALI_LANG_KEYS = ("ne", "ne-NP", "ne-IN")

# Errors that mean "this video will never work" -- do not retry, do not count as a block.
PERMANENT_MARKERS = (
    "video unavailable", "private video", "members-only", "removed by the uploader",
    "account associated with this video has been terminated", "video has been removed",
    "is not available in your country", "this live event has ended",
)
# Errors that mean "we are being throttled" -- cool the EGRESS IP down, not the video.
#
# Measured: after 11 sustained downloads (21 audio-hours) from one residential IP,
# YouTube returned "Sign in to confirm you're not a bot" for EVERY subsequent video,
# including ones that had just worked. The block is IP-wide and not video-specific, so
# the right response is to stop using that egress for a while, not to retry the video.
BLOCK_MARKERS = (
    "sign in to confirm", "http error 429", "too many requests", "http error 403",
    "confirm you're not a bot", "confirm you\u2019re not a bot", "captcha",
    "please sign in", "this helps protect our community",
)


class PermanentError(RuntimeError):
    """The video cannot be fetched by anyone; reject rather than retry."""


class BlockedError(RuntimeError):
    """We are being rate-limited or bot-walled; cool this egress host down."""


def classify_error(message: str) -> Exception:
    low = (message or "").lower()
    if any(m in low for m in PERMANENT_MARKERS):
        return PermanentError(message)
    if any(m in low for m in BLOCK_MARKERS):
        return BlockedError(message)
    return RuntimeError(message)


def is_native_track(item: dict, lang: str) -> bool:
    """True when a caption track is genuinely in `lang`, not auto-translated into it.

    Ported from mine_youtube_bronze_metadata.py:58-90. The URL carries `lang=<source>`
    and, for translations, `tlang=<target>`. A track with `tlang=ne` is a machine
    translation of some other language and is NOT evidence of Nepali speech.
    """
    url = item.get("url") or ""
    name = (item.get("name") or "").lower()
    if f"tlang={lang}" in url:
        return False
    if f"lang={lang}" in url:
        return True
    # Some responses omit the query string; fall back to the human-readable track name.
    return name in {"nepali", "नेपाली"} and "tlang=" not in url


def classify_caption_tracks(info: dict, lang_keys: tuple[str, ...] = NEPALI_LANG_KEYS
                            ) -> dict[str, Any]:
    """Split a video's caption tracks into manual / native-auto / translated-auto."""
    manual = info.get("subtitles") or {}
    auto = info.get("automatic_captions") or {}

    manual_langs = sorted(manual.keys())
    native_auto: list[str] = []
    translated_auto: list[str] = []

    for key in lang_keys:
        for item in auto.get(key, []) or []:
            base = key.split("-")[0]
            if is_native_track(item, base):
                if key not in native_auto:
                    native_auto.append(key)
            elif key not in translated_auto:
                translated_auto.append(key)

    manual_ne = [k for k in lang_keys if k in manual]
    has_native = bool(manual_ne or native_auto)
    return {
        "manual": manual_langs,
        "manual_nepali": manual_ne,
        "auto_native_nepali": native_auto,
        "auto_translated_nepali": translated_auto,
        "auto_all": sorted(auto.keys())[:40],   # bounded: YouTube lists ~200 translations
        "has_native_nepali": has_native,
        # Manual captions are human-written and outrank auto ones.
        "caption_kind": ("manual" if manual_ne else "auto_native" if native_auto
                         else "translated" if translated_auto else "none"),
    }


class YtDlp:
    """Configured yt-dlp façade. One instance per worker."""

    def __init__(self, cfg: dict[str, Any] | None = None, *, proxy: str | None = None,
                 cookiefile: str | None = None, pot_provider_url: str | None = None,
                 workdir: Path | None = None) -> None:
        cfg = cfg or {}
        cookiefile = cookiefile or cfg.get("cookiefile")
        self.cookies_from_browser = cfg.get("cookies_from_browser")
        self.client_ladder = tuple(cfg.get("client_ladder") or
                                   (*NO_TOKEN_CLIENTS, *TOKEN_CLIENTS))
        self.js_runtime_warned = False
        self.proxy = proxy
        self.cookiefile = cookiefile
        self.pot_provider_url = pot_provider_url or cfg.get("pot_provider_url")
        self.fmt = cfg.get("format", "bestaudio/best")
        self.sleep_interval = float(cfg.get("sleep_interval_sec", 1.0))
        self.max_sleep_interval = float(cfg.get("max_sleep_interval_sec", 5.0))
        self.socket_timeout = float(cfg.get("socket_timeout_sec", 60))
        self.retries = int(cfg.get("retries", 3))
        self.workdir = workdir

    # -- options ---------------------------------------------------------------

    def _base_opts(self, client: str) -> dict[str, Any]:
        extractor_args: dict[str, dict[str, list[str]]] = {}
        # "default" deliberately pins nothing: yt-dlp's own client selection adapts to
        # YouTube faster than any list we hard-code.
        if client != DEFAULT_CLIENT:
            extractor_args["youtube"] = {"player_client": [client]}
        if client in TOKEN_CLIENTS and self.pot_provider_url:
            # bgutil provider in HTTP server mode; bind it to loopback (the default
            # 0.0.0.0 binding had a disclosed RCE).
            extractor_args["youtubepot-bgutilhttp"] = {"base_url": [self.pot_provider_url]}
        opts: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "ignoreerrors": False,
            "retries": self.retries,
            "socket_timeout": self.socket_timeout,
            "sleep_interval": self.sleep_interval,
            "max_sleep_interval": self.max_sleep_interval,
            "extractor_args": extractor_args,
            "noplaylist": True,
            # IPv6 egress often has a worse reputation than IPv4 and silently trips
            # rate limiting on an otherwise clean address.
            "source_address": None,
        }
        if self.proxy:
            opts["proxy"] = self.proxy
        if self.cookiefile:
            opts["cookiefile"] = self.cookiefile
        elif self.cookies_from_browser:
            # yt-dlp wants a tuple: (browser, profile, keyring, container)
            parts = str(self.cookies_from_browser).split(":")
            opts["cookiesfrombrowser"] = tuple(
                (parts + [None, None, None])[:4])
        return opts

    def _run(self, opts: dict[str, Any], url: str, download: bool) -> dict:
        import yt_dlp

        with yt_dlp.YoutubeDL(opts) as ydl:
            return ydl.extract_info(url, download=download)

    def _with_ladder(self, url: str, opts_fn, download: bool) -> tuple[dict, str]:
        """Try each client in order; return the first success and which client won."""
        errors: list[str] = []
        for client in self.client_ladder:
            opts = opts_fn(client)
            try:
                info = self._run(opts, url, download)
                if info:
                    return info, client
                errors.append(f"{client}: empty info")
            except Exception as exc:  # yt-dlp raises a wide variety
                msg = str(exc)
                err = classify_error(msg)
                if isinstance(err, PermanentError):
                    raise err  # no other client will do better
                errors.append(f"{client}: {msg[:200]}")
                LOG.debug("client %s failed for %s: %s", client, url, msg[:200])
                time.sleep(random.uniform(0.2, 0.8))
        joined = " | ".join(errors)
        raise classify_error(joined)

    # -- operations ------------------------------------------------------------

    def flat_playlist(self, url: str, limit: int | None = None) -> list[dict]:
        """Cheap id+title+duration listing. The yt-dlp path for channel enumeration."""
        opts = self._base_opts(self.client_ladder[0])
        opts.update(extract_flat="in_playlist", skip_download=True, noplaylist=False)
        if limit:
            opts["playlistend"] = limit
        info = self._run(opts, url, download=False) or {}
        return [e for e in (info.get("entries") or []) if e]

    def video_info(self, video_id: str) -> tuple[dict, str]:
        """Full metadata including caption tracks. Returns (info, winning_client)."""
        url = f"https://www.youtube.com/watch?v={video_id}"

        def opts_fn(client: str) -> dict[str, Any]:
            o = self._base_opts(client)
            # Selecting bestaudio even though nothing is downloaded: it makes yt-dlp
            # resolve formats, so a client that returns metadata but no playable audio
            # fails here instead of looking like a success.
            o.update(skip_download=True, writesubtitles=False, listsubtitles=False,
                     format=self.fmt)
            return o

        return self._with_ladder(url, opts_fn, download=False)

    def download_audio(self, video_id: str, out_stem: Path,
                       max_filesize: int | None = None) -> tuple[Path, dict, str]:
        """Fetch bestaudio to `out_stem.<ext>`. No re-encode here; standardize does that."""
        url = f"https://www.youtube.com/watch?v={video_id}"
        out_stem.parent.mkdir(parents=True, exist_ok=True)

        def opts_fn(client: str) -> dict[str, Any]:
            o = self._base_opts(client)
            o.update(format=self.fmt, outtmpl=str(out_stem) + ".%(ext)s",
                     overwrites=True, keepvideo=False)
            if max_filesize:
                o["max_filesize"] = max_filesize
            return o

        info, client = self._with_ladder(url, opts_fn, download=True)
        produced = sorted(out_stem.parent.glob(out_stem.name + ".*"))
        produced = [p for p in produced if not p.name.endswith((".part", ".ytdl"))]
        if not produced:
            raise RuntimeError(f"{video_id}: yt-dlp reported success but wrote no file")
        return produced[0], info, client

    def download_captions(self, video_id: str, out_dir: Path,
                          langs: tuple[str, ...] = NEPALI_LANG_KEYS,
                          sub_format: str = "json3/vtt/best") -> list[Path]:
        """Fetch native Nepali caption files only. No audio, no video."""
        url = f"https://www.youtube.com/watch?v={video_id}"
        out_dir.mkdir(parents=True, exist_ok=True)

        def opts_fn(client: str) -> dict[str, Any]:
            o = self._base_opts(client)
            o.update(skip_download=True, writesubtitles=True, writeautomaticsub=True,
                     subtitleslangs=list(langs), subtitlesformat=sub_format,
                     outtmpl=str(out_dir / "%(id)s.%(ext)s"))
            return o

        self._with_ladder(url, opts_fn, download=True)
        return sorted(out_dir.glob(f"{video_id}.*"))


def audio_language(info: dict) -> str | None:
    """The audio track language YouTube itself reports, e.g. "ne".

    Free and far stronger than guessing from the title: it comes from the uploader's
    track metadata rather than from text. Used in the probe stage to confirm (or
    overturn) the metadata language gate before any audio is downloaded.
    """
    if lang := info.get("language"):
        return str(lang)
    # Fall back to the language tag on the chosen audio format.
    for f in info.get("formats") or []:
        if f.get("acodec") not in (None, "none") and f.get("language"):
            return str(f["language"])
    return None


# Runtimes yt-dlp can drive, in the order it prefers them. deno is the only one enabled
# without an explicit --js-runtimes flag.
JS_RUNTIMES = ("deno", "node", "bun", "qjs")


def find_js_runtime() -> str | None:
    """Path to a JS runtime yt-dlp can use, or None.

    Without one, yt-dlp 2026 still extracts but silently returns fewer formats -- which
    looks like throttling and is not. Worth checking explicitly before blaming the IP.
    """
    import shutil

    for runtime in JS_RUNTIMES:
        if (path := shutil.which(runtime)):
            return path
    return None


def has_js_runtime() -> bool:
    return find_js_runtime() is not None
