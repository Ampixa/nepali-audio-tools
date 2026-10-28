#!/usr/bin/env python3
"""Swarm coordinator: one queue of YouTube videos, handed to download workers one lease at a time.

Stdlib only (http.server + sqlite3). Runs on one machine behind a Cloudflare Tunnel, so workers need nothing but
HTTPS: no Tailscale, no open ports.

  coordinator.py serve [--db swarm.db] [--port 8795]            listen on 127.0.0.1 (the tunnel connects there)
  coordinator.py add-worker NAME [--url PUBLIC_URL]             print a new token and the join command
  coordinator.py seed FILE.jsonl                                queue videos: {id, duration, channel_id, channel,
                                                                category, priority}; existing ids are left alone
  coordinator.py mark FILE.jsonl --host NAME                    import history: {id, status, seconds}
  coordinator.py status                                         per-worker / per-category totals

  coordinator.py pulled WORKER TAG                              after the operator copied a submitted batch: drop
                                                                the coordinator's copy (only complete batches)
  coordinator.py disable-worker NAME [--enable]                 refuse a worker's token; its leases go back

Joining is open: POST /register (no token, body {"name"?, "contact"?}) -> {"name", "token"}. One worker per
internet connection (public IP, from the last X-Forwarded-For hop nginx adds); re-joining from the same connection
re-issues that worker's token; at most REGISTRATIONS_PER_HOUR new workers per hour. The token is the machine's ID:
leases and deliveries are bound to it.

HTTP API (header "Authorization: Bearer <token>"):
  GET  /lease    200 {"id", "duration"} | 204 queue empty | 429 worker already holds MAX_HELD leases
  POST /report   {"id", "status": ok|wrong_lang|gone|failed|challenged, "seconds", "error"}
  GET  /status   totals as JSON
  GET  /whoami   {"name"}: the worker name this token belongs to
  GET  /submitted              {"ids": [...]}: videos this worker has already delivered (never pack them again)
  GET  /batch/TAG              {"status": open|complete|pulled|unknown, "videos", "hours"}: the only proof of
                               delivery a worker may act on (a file being present is not); survives pulling
  GET  /submit/FILE            200 {"sha256", "bytes"} if the coordinator already holds FILE, else 404
  PUT  /submit/FILE            upload one file of a batch (header X-Sha256, exact Content-Length):
        WORKER-dYYMMDDHHMM-NNNNN.tar   shard (pack_stage.py layout: <id>.opus, <id>.ne-orig.vtt, <id>.json)
        WORKER-dYYMMDDHHMM.jsonl       index, sent last; it completes the batch
      Every video in a shard must be one this worker reported "ok". 507 when the disk is near the floor.
  GET  /healthz  "ok" (no token)

Rules:
* A lease expires after LEASE_S; an expired lease goes back to the queue (the worker lost power or died).
* "challenged" = this worker's IP is throttled, not a bad video: back to the queue, attempts unchanged.
* "failed" is retried by whoever leases it next, up to MAX_ATTEMPTS, then parked as failed.
* ok / wrong_lang / gone are final. A late "ok" for a lease that already expired is still accepted.
* Only a worker that was handed a video (lease_history) may report on it; an earlier holder cannot requeue it.
* A batch is complete only when the database says so (index re-sent or start-up repair finishes an interrupted one).
* Upload admission reserves in-flight bytes under a lock: concurrent uploads cannot jointly cross the disk floor.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import http.server
import json
import os
import re
import secrets
import shutil
import sqlite3
import sys
import tarfile
import threading
import time
from pathlib import Path

from yt_harvest import SCRIPT  # noqa: E402  (same directory, served as the join kit)

LEASE_S = 3 * 3600          # longest video (~4 h) downloads in minutes; 3 h only matters when a worker died
MAX_HELD = 3                # one worker process holds 1; slack for a report that got lost on the way
MAX_ATTEMPTS = 3
# YouTube's Nepali auto-captions (ne-orig) exist on uploads from ~2025 on: 1 kept of 347 tried from 2020-24 vs 41%
# (2025) and 84% (2026) on two re-listed channels, and 99% of kept videos are 2025+ (2026-10-17). upload_date comes
# from yt-dlp's approximate_date (granularity "1 year ago"); NULL = unknown, still leased.
MIN_UPLOAD = "20250101"
# reprioritize.py puts channels keeping < 20% at 800+ and channels that never kept one at 900+. Leasing them
# costs ~50 requests per kept video and gets IPs bot-checked; with nothing better queued, idle is cheaper (2026-10-23).
MAX_LEASE_PRIORITY = 800
# Multilingual round (2026-10-26): videos.lang is a YouTube language code; NULL means Nepali. A worker gets a non-ne
# video only if it sends X-Swarm-Langs listing that code (older workers send nothing and only ever see Nepali), and a
# language stops being leased once its kept hours reach LANG_TARGET_S. MIN_UPLOAD is Nepali's date floor only.
LANG_TARGET_S = 100 * 3600
LANG = re.compile(r"^[a-z]{2,3}$")
# Caption script ranges live in yt_harvest.SCRIPT (the worker applies the same check before delivery).
MIN_SECONDS = 600           # shorter clips cost a full YouTube request for minutes of audio; 0 = length unknown, still leased
VID = re.compile(r"^[A-Za-z0-9_-]{11}$")
STATUSES = {"ok", "wrong_lang", "gone", "failed", "challenged"}
PUBLIC_FILES = {"join.sh", "refresh.sh", "yt_harvest.py", "keepalive.sh", "submit.py", "pack_stage.py"}  # join kit, no token
MAX_UPLOAD = 1_500_000_000  # one shard; submit.py packs 0.25 GB shards so a slow line can resume
MAX_INDEX = 20_000_000
SHARD = re.compile(r"^(?P<w>[a-z0-9][a-z0-9_-]{1,30})-(?P<tag>d\d{10})-(?P<n>\d{5})\.tar$")
INDEX = re.compile(r"^(?P<w>[a-z0-9][a-z0-9_-]{1,30})-(?P<tag>d\d{10})\.jsonl$")
MEMBER = re.compile(r"^(?P<id>[A-Za-z0-9_-]{11})\.(?P<kind>opus|(?P<lang>[a-z]{2,3})-orig\.vtt|json)$")
NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{1,30}$")
WORKER_COLUMNS = {"ip": "TEXT", "last_ip": "TEXT", "contact": "TEXT", "disabled": "INTEGER NOT NULL DEFAULT 0",
                  "self_registered": "INTEGER NOT NULL DEFAULT 0"}
REGISTRATIONS_PER_HOUR = 30     # self-registration is open; this only stops a script from minting thousands
ACTIVE_S = 7 * 86400            # a connection whose worker reported within a week "has a worker"
TAKEOVER_IDLE_S = 3600          # a re-join may take over its connection's worker only after this much silence:
                                #   a second device (or second install) must not strand the first one's harvest
BYTES_PER_HOUR = 16_000_000     # delivered audio is ~11.7 MB per hour; a shard bigger than the worker's
QUOTA_SLACK = 50_000_000        #   undelivered "ok" hours can hold is refused before it is read
DEVANAGARI = re.compile(r"[ऀ-ॿ]")
LATIN = re.compile(r"[A-Za-z]")
SCHEMA = """
CREATE TABLE IF NOT EXISTS videos (
  id TEXT PRIMARY KEY, duration INTEGER, channel_id TEXT, channel TEXT, category TEXT,
  priority INTEGER NOT NULL DEFAULT 50, seq INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'queued', host TEXT, lease_until REAL, attempts INTEGER NOT NULL DEFAULT 0,
  seconds REAL, error TEXT, updated REAL);
CREATE INDEX IF NOT EXISTS videos_queue ON videos(status, priority, seq);
CREATE TABLE IF NOT EXISTS workers (name TEXT PRIMARY KEY, token_sha256 TEXT UNIQUE NOT NULL,
  created REAL, last_seen REAL);
CREATE TABLE IF NOT EXISTS lease_history (id TEXT NOT NULL, host TEXT NOT NULL, leased REAL,
  PRIMARY KEY (id, host));
CREATE TABLE IF NOT EXISTS submitted (id TEXT PRIMARY KEY, worker TEXT NOT NULL, tag TEXT NOT NULL, received REAL);
CREATE TABLE IF NOT EXISTS batches (worker TEXT NOT NULL, tag TEXT NOT NULL, status TEXT NOT NULL,
  videos INTEGER, hours REAL, bytes INTEGER, completed REAL, pulled REAL, PRIMARY KEY (worker, tag));
"""


def connect(db: Path) -> sqlite3.Connection:
    c = sqlite3.connect(db, timeout=30, isolation_level=None)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA synchronous=FULL")  # power cuts are routine here; a lost report means a re-download
    c.executescript(SCHEMA)
    have = {r[1] for r in c.execute("PRAGMA table_info(workers)")}
    for col, decl in WORKER_COLUMNS.items():  # databases created before self-registration
        if col not in have:
            c.execute(f"ALTER TABLE workers ADD COLUMN {col} {decl}")
    if "lang" not in {r[1] for r in c.execute("PRAGMA table_info(videos)")}:
        c.execute("ALTER TABLE videos ADD COLUMN lang TEXT")  # NULL = ne; see LANG_TARGET_S
    if "upload_date" not in {r[1] for r in c.execute("PRAGMA table_info(videos)")}:
        c.execute("ALTER TABLE videos ADD COLUMN upload_date TEXT")  # YYYYMMDD, approximate; see MIN_UPLOAD
    if "files" not in {r[1] for r in c.execute("PRAGMA table_info(batches)")}:
        c.execute("ALTER TABLE batches ADD COLUMN files TEXT")  # {file: sha256} of a completed batch
    return c


def backfill_lease_history(c: sqlite3.Connection) -> int:
    """Leases handed out before lease_history existed: record their holders so their reports are accepted."""
    return c.execute("INSERT OR IGNORE INTO lease_history(id, host, leased) SELECT id, host, COALESCE(updated, 0) "
                     "FROM videos WHERE status='leased' AND host IS NOT NULL").rowcount


def sha(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ------------------------------------------------------------------------------------------------ queue logic
def lease(c: sqlite3.Connection, host: str, langs: set[str] | None = None) -> tuple[int, dict | None]:
    """langs: exactly the codes this worker harvests (X-Swarm-Langs); None = a worker that predates the header,
    Nepali only. A multilingual identity sends only its languages, so it never picks up Nepali work."""
    langs = langs or {"ne"}
    now = time.time()
    c.execute("BEGIN IMMEDIATE")
    try:
        c.execute("UPDATE videos SET status='queued', host=NULL, lease_until=NULL "
                  "WHERE status='leased' AND lease_until < ?", (now,))
        held = c.execute("SELECT COUNT(*) FROM videos WHERE status='leased' AND host=?", (host,)).fetchone()[0]
        if held >= MAX_HELD:
            c.execute("COMMIT")
            return 429, {"error": f"{host} already holds {held} leases"}
        done = {r[0] for r in c.execute("SELECT lang FROM videos WHERE status='ok' AND lang IS NOT NULL "
                                        "GROUP BY lang HAVING SUM(seconds) >= ?", (LANG_TARGET_S,))}
        want = sorted(langs - done)
        marks = ",".join("?" * len(want))
        row = c.execute("SELECT id, duration, COALESCE(lang, 'ne') FROM videos WHERE status='queued' AND "
                        f"COALESCE(lang, 'ne') IN ({marks}) AND "
                        "(COALESCE(duration, 0) = 0 OR duration >= ?) AND "
                        "(lang IS NOT NULL OR upload_date IS NULL OR upload_date >= ?) "
                        "AND priority < ? ORDER BY priority, seq LIMIT 1",
                        (*want, MIN_SECONDS, MIN_UPLOAD, MAX_LEASE_PRIORITY)).fetchone()
        if row is None:
            c.execute("COMMIT")
            return 204, None
        c.execute("UPDATE videos SET status='leased', host=?, lease_until=?, updated=? WHERE id=?",
                  (host, now + LEASE_S, now, row[0]))
        c.execute("INSERT OR IGNORE INTO lease_history(id, host, leased) VALUES (?,?,?)", (row[0], host, now))
        c.execute("COMMIT")
        return 200, {"id": row[0], "duration": row[1], "lang": row[2]}
    except Exception:
        c.execute("ROLLBACK")
        raise


def report(c: sqlite3.Connection, host: str, body: dict) -> tuple[int, dict]:
    vid, status = body.get("id"), body.get("status")
    if not isinstance(vid, str) or not VID.match(vid) or status not in STATUSES:
        return 400, {"error": "need id (11 chars) and status in " + ",".join(sorted(STATUSES))}
    try:
        seconds = float(body.get("seconds") or 0)
    except (TypeError, ValueError):
        return 400, {"error": "seconds must be a number"}
    if not 0 <= seconds <= 86400:
        return 400, {"error": "seconds out of range"}
    error = str(body.get("error") or "")[:300]
    now = time.time()
    c.execute("BEGIN IMMEDIATE")
    try:
        cur = c.execute("SELECT status, attempts, host FROM videos WHERE id=?", (vid,)).fetchone()
        if cur is None:
            c.execute("ROLLBACK")
            return 404, {"error": "unknown video"}
        # Only a worker that was handed this video may report on it (registration is open). A late report from an
        # earlier holder whose lease expired still counts: it really did the work.
        if not c.execute("SELECT 1 FROM lease_history WHERE id=? AND host=?", (vid, host)).fetchone():
            c.execute("ROLLBACK")
            return 403, {"error": "this video was not leased to you"}
        if cur[0] in ("ok", "wrong_lang", "gone"):
            c.execute("COMMIT")
            return 200, {"note": f"already final ({cur[0]})"}
        if status in ("challenged", "failed") and not (cur[0] == "leased" and cur[2] == host):
            c.execute("COMMIT")  # an earlier holder must not requeue the video under its current holder
            return 200, {"note": "no longer your lease; ignored"}
        if status in ("ok", "wrong_lang", "gone"):
            c.execute("UPDATE videos SET status=?, host=?, lease_until=NULL, seconds=?, error=?, updated=? "
                      "WHERE id=?", (status, host, seconds if status == "ok" else None, error or None, now, vid))
        elif status == "challenged":
            c.execute("UPDATE videos SET status='queued', host=NULL, lease_until=NULL, updated=? WHERE id=?",
                      (now, vid))
        else:  # failed
            attempts = cur[1] + 1
            c.execute("UPDATE videos SET status=?, host=?, lease_until=NULL, attempts=?, error=?, updated=? "
                      "WHERE id=?", ("failed" if attempts >= MAX_ATTEMPTS else "queued", host, attempts, error,
                                     now, vid))
        c.execute("COMMIT")
        return 200, {"ok": True}
    except Exception:
        c.execute("ROLLBACK")
        raise


def status(c: sqlite3.Connection) -> dict:
    today = dt.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    q = lambda sql, *a: c.execute(sql, a).fetchall()  # noqa: E731
    return {
        "queue": dict(q("SELECT status, COUNT(*) FROM videos GROUP BY status")),
        "queued_hours_by_category": {k: round((v or 0) / 3600, 1) for k, v in q(
            "SELECT category, SUM(duration) FROM videos WHERE status IN ('queued','leased') GROUP BY category")},
        "workers": {h: {"hours_total": round((t or 0) / 3600, 1), "hours_today": round((d or 0) / 3600, 1),
                        "videos_ok": n, "last_seen": ls}
                    for h, t, d, n, ls in q(
                        "SELECT w.name, SUM(v.seconds), SUM(CASE WHEN v.updated >= ? THEN v.seconds END), "
                        "COUNT(v.seconds), w.last_seen FROM workers w LEFT JOIN videos v "
                        "ON v.host = w.name AND v.status = 'ok' GROUP BY w.name", today)},
        "hours_ok_by_category": {k: round((v or 0) / 3600, 1) for k, v in q(
            "SELECT category, SUM(seconds) FROM videos WHERE status='ok' GROUP BY category")},
        "hours_today": round((q("SELECT SUM(seconds) FROM videos WHERE status='ok' AND updated >= ?",
                                today)[0][0] or 0) / 3600, 1),
        # who is downloading what right now: each worker's open leases, oldest first
        "leases": {h: [{"id": v, "channel": ch, "category": cat, "minutes": round((time.time() - (u or 0)) / 60)}
                       for _, v, ch, cat, u in rows]
                   for h, rows in _group(q(
                       "SELECT host, id, channel, category, updated FROM videos WHERE status='leased' "
                       "ORDER BY host, updated")).items()},
        # delivered batches (volunteers' tars): open = still uploading, complete = waiting for the operator
        "batches": {s: {"batches": n, "videos": v or 0, "hours": round(h or 0, 1)} for s, n, v, h in q(
            "SELECT status, COUNT(*), SUM(videos), SUM(hours) FROM batches GROUP BY status")},
    }


def _group(rows) -> dict:
    out: dict = {}
    for r in rows:
        out.setdefault(r[0], []).append(r)
    return out


# ------------------------------------------------------------------------------------------------ joining
def register(c: sqlite3.Connection, ip: str, body: dict) -> tuple[int, dict]:
    """Open self-registration: anyone may join, one worker per internet connection (public IP).

    Re-joining from a connection that already has a self-registered worker re-issues that worker's token (the
    machine was reinstalled); a connection that runs one of our own workers, or any other worker seen within
    ACTIVE_S, is refused."""
    name = str(body.get("name") or "").strip().lower()
    contact = str(body.get("contact") or "").strip()[:200] or None
    if name and not NAME.match(name):
        return 400, {"error": "name: 2-31 chars of a-z 0-9 _ -"}
    now = time.time()
    c.execute("BEGIN IMMEDIATE")
    try:
        same = c.execute("SELECT name, self_registered, last_seen FROM workers WHERE disabled=0 AND "
                         "(ip=? OR (last_ip=? AND last_seen>?)) ORDER BY self_registered DESC LIMIT 1",
                         (ip, ip, now - ACTIVE_S)).fetchone()
        if same and not same[1]:
            c.execute("COMMIT")
            return 409, {"error": "this internet connection already runs a worker; one worker per connection"}
        if same and (same[2] or 0) > now - TAKEOVER_IDLE_S:
            c.execute("COMMIT")
            return 409, {"error": f"this connection already has an active worker ({same[0]}); one per connection. "
                                  "If that is this machine, re-run join.sh from its existing folder (it reuses the "
                                  "token), or stop it and try again in an hour"}
        token = secrets.token_urlsafe(32)
        if same:
            c.execute("UPDATE workers SET token_sha256=?, contact=COALESCE(?, contact), last_seen=? WHERE name=?",
                      (sha(token), contact, now, same[0]))
            c.execute("COMMIT")
            return 200, {"name": same[0], "token": token,
                         "note": "this connection already had a worker; a new token was issued for it"}
        recent = c.execute("SELECT COUNT(*) FROM workers WHERE self_registered=1 AND created>?",
                           (now - 3600,)).fetchone()[0]
        if recent >= REGISTRATIONS_PER_HOUR:
            c.execute("COMMIT")
            return 429, {"error": "many machines are joining right now; try again in an hour"}
        if name and c.execute("SELECT 1 FROM workers WHERE name=?", (name,)).fetchone():
            c.execute("COMMIT")
            return 409, {"error": f"the name {name} is taken; pick another or leave it out"}
        while not name or c.execute("SELECT 1 FROM workers WHERE name=?", (name,)).fetchone():
            name = "v-" + secrets.token_hex(3)
        c.execute("INSERT INTO workers(name, token_sha256, created, last_seen, ip, last_ip, contact, self_registered) "
                  "VALUES (?,?,?,?,?,?,?,1)", (name, sha(token), now, now, ip, ip, contact))
        c.execute("COMMIT")
        return 200, {"name": name, "token": token}
    except Exception:
        c.execute("ROLLBACK")
        raise


# ------------------------------------------------------------------------------------------------ submissions
class UploadError(Exception):
    def __init__(self, code: int, msg: str):
        super().__init__(msg)
        self.code = code


def batch_dir(root: Path, worker: str, tag: str) -> Path:
    return root / "incoming" / worker / tag


def opus_seconds(head: bytes, tail: bytes) -> float:
    """Length of an Ogg Opus file from its first and last pages (last granule minus pre-skip, 48 kHz).
    Matches ffprobe to ~10 ms on our files, with no ffmpeg on the coordinator."""
    h = head.find(b"OpusHead")
    if head[:4] != b"OggS" or h < 0:
        raise ValueError("not an Ogg Opus file")
    preskip = int.from_bytes(head[h + 10:h + 12], "little")
    i = tail.rfind(b"OggS")
    if i < 0 or len(tail) < i + 14:
        raise ValueError("no final Ogg page")
    return (int.from_bytes(tail[i + 6:i + 14], "little") - preskip) / 48000


def caption_text(vtt: str) -> str:
    """The caption's words: cue timings, tags and the header excluded."""
    body = vtt.split("-->", 1)[1] if "-->" in vtt else ""
    return re.sub(r"<[^>]*>", "", "\n".join(l for l in body.splitlines() if "-->" not in l))


def caption_devanagari_share(vtt: str) -> float:
    """Share of Devanagari among the letters of the caption text."""
    return caption_script_share(vtt, "ne")


def caption_script_share(vtt: str, lang: str) -> float:
    """Share of the language's own script among script + Latin letters; for a Latin-script language 1.0 when the
    caption has real text at all (only YouTube's xx-orig track vouches for those)."""
    text = caption_text(vtt)
    lat = len(LATIN.findall(text))
    if lang not in SCRIPT:
        return 1.0 if lat >= 20 else 0.0
    own = len(re.findall(f"[{SCRIPT[lang]}]", text))
    return own / (own + lat) if own + lat else 0.0


def check_video(tf: tarfile.TarFile, members: dict, vid: str, reported: float | None, listed: float | None,
                lang: str = "ne"):
    """Content, not just structure: a delivery must be the real, whole video with a caption in its language."""
    try:
        meta = json.loads(tf.extractfile(members[f"{vid}.json"]).read(2_000_000))
    except (ValueError, UnicodeDecodeError) as exc:
        raise UploadError(422, f"{vid}.json is not JSON") from exc
    if not isinstance(meta, dict) or meta.get("id") != vid:
        raise UploadError(422, f"{vid}.json describes another video")
    cap = f"{vid}.{lang}-orig.vtt"
    if cap not in members:
        raise UploadError(422, f"{vid}: expected {cap} (the video was leased as {lang})")
    vtt = tf.extractfile(members[cap]).read(20_000_000).decode("utf-8", errors="replace")
    if not vtt.lstrip("\ufeff").startswith("WEBVTT"):
        raise UploadError(422, f"{cap} is not a WebVTT caption")
    if caption_script_share(vtt, lang) < 0.5:
        raise UploadError(422, f"{cap} is not mostly in the {lang} script")
    m = members[f"{vid}.opus"]
    f = tf.extractfile(m)
    head = f.read(4096)
    f.seek(max(0, m.size - 65536))
    try:
        secs = opus_seconds(head, f.read())
    except ValueError as exc:
        raise UploadError(422, f"{vid}.opus: {exc}") from exc
    if reported:
        ok = abs(secs - reported) <= max(3.0, 0.02 * reported)
    else:  # history without a measured length: compare with YouTube's own duration
        ok = bool(listed) and abs(secs - listed) <= 10 + 0.05 * listed
    if not ok:
        raise UploadError(422, f"{vid}.opus lasts {secs:.0f} s, but the video was reported as {reported or listed} s")


def check_shard(c: sqlite3.Connection, host: str, path: Path) -> set[str]:
    """Every member is <id>.opus / <id>.ne-orig.vtt / <id>.json, each id complete, reported ok by this worker,
    not delivered before, and its content real (check_video)."""
    try:
        with tarfile.open(path, "r:") as tf:
            members, kinds = {}, {}
            for m in tf:
                mm = MEMBER.match(m.name)
                if not m.isfile() or not mm:
                    raise UploadError(422, f"unexpected tar member {m.name!r}")
                if m.name in members:
                    raise UploadError(422, f"duplicate member {m.name!r}")
                members[m.name] = m
                kinds.setdefault(mm["id"], set()).add("vtt" if mm["lang"] else mm["kind"])
            if not kinds:
                raise UploadError(422, "empty shard")
            bad = [i for i, k in kinds.items() if k != {"opus", "vtt", "json"}]
            if bad:
                raise UploadError(422, f"incomplete videos (need .opus, .<lang>-orig.vtt, .json): {bad[:5]}")
            ids = set(kinds)
            marks = ",".join("?" * len(ids))
            known = {r[0]: (r[1], r[2], r[3]) for r in c.execute(
                f"SELECT id, seconds, duration, COALESCE(lang, 'ne') FROM videos WHERE status='ok' AND host=? "
                f"AND id IN ({marks})",
                (host, *ids))}
            if set(known) != ids:
                raise UploadError(422, f"not reported ok by {host}: {sorted(ids - set(known))[:5]}")
            dup = [r[0] for r in c.execute(f"SELECT id FROM submitted WHERE id IN ({marks})", tuple(ids))]
            if dup:
                raise UploadError(409, f"already delivered: {dup[:5]}")
            for vid in sorted(ids):
                check_video(tf, members, vid, *known[vid])
    except tarfile.TarError as exc:
        raise UploadError(422, f"not a readable tar: {exc}") from exc
    return ids


def check_index(host: str, tag: str, d: Path, path: Path) -> dict:
    """The index lists exactly the videos in this batch's received shards, each against its own shard."""
    rows = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise UploadError(422, f"index line {n}: bad JSON") from exc
    shards = {p.name: set(json.loads((d / (p.name + ".ids")).read_text()))
              for p in d.glob(f"{host}-{tag}-*.tar")}
    if not shards:
        raise UploadError(409, "send the shards before the index")
    listed: dict[str, set[str]] = {}
    for r in rows:
        if not isinstance(r, dict) or r.get("shard") not in shards or not VID.match(str(r.get("id", ""))):
            raise UploadError(422, f"index row does not point at a received shard: {str(r)[:120]}")
        listed.setdefault(r["shard"], set()).add(r["id"])
    if listed != shards:
        raise UploadError(422, "index and received shards disagree (missing shard or video)")
    return {"ids": [r["id"] for r in rows], "videos": len(rows),
            "hours": round(sum(float(r.get("duration") or 0) for r in rows) / 3600, 2),
            "bytes": sum((d / s).stat().st_size for s in shards)}


# Upload admission. The server is threaded: free space and per-worker quota are checked together with the bytes
# other uploads are still writing, under one lock, so concurrent uploads cannot jointly cross the floor or a quota.
# (Single process by design: the systemd unit runs one coordinator.)
_ADMIT = threading.Lock()
_in_flight: dict[str, int] = {}  # worker -> bytes currently being received


def reserve(root: Path, host: str, length: int, min_free: int, quota: int | None) -> tuple[int, dict] | None:
    """Admit an upload of `length` bytes, or say why not. On success the bytes stay reserved until release()."""
    with _ADMIT:
        mine, total = _in_flight.get(host, 0), sum(_in_flight.values())
        if quota is not None and length + mine > quota:
            return 413, {"error": "larger than the audio you have reported and not yet delivered"}
        root.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(root).free - total - length < min_free:
            return 507, {"error": "coordinator disk is near its floor; the batch is kept on your side, retry later"}
        _in_flight[host] = mine + length
    return None


def release(host: str, length: int) -> None:
    with _ADMIT:
        left = _in_flight.get(host, 0) - length
        if left > 0:
            _in_flight[host] = left
        else:
            _in_flight.pop(host, None)


def batch_status(c: sqlite3.Connection, host: str, tag: str) -> dict:
    row = c.execute("SELECT status, videos, hours FROM batches WHERE worker=? AND tag=?", (host, tag)).fetchone()
    if not row:
        return {"tag": tag, "status": "unknown"}
    return {"tag": tag, "status": row[0], "videos": row[1], "hours": row[2]}


def _batch_files(d: Path) -> dict:
    return {p.name: (d / (p.name + ".sha256")).read_text().strip()
            for p in sorted(d.iterdir()) if SHARD.match(p.name) or INDEX.match(p.name)}


def file_receipt(c: sqlite3.Connection, root: Path, host: str, name: str) -> tuple[int, dict]:
    """GET /submit/FILE. For a completed (or already pulled) batch the answer comes from its database record, so
    it survives pulling. In an open batch the index never counts as received: a client must re-send it, and that
    is what completes the batch. Clients from before /batch existed rely on exactly these two answers."""
    m = SHARD.match(name) or INDEX.match(name)
    if not m or m["w"] != host:
        return 404, {"error": "not received"}
    row = c.execute("SELECT status, files FROM batches WHERE worker=? AND tag=?", (host, m["tag"])).fetchone()
    f = batch_dir(root, host, m["tag"]) / name
    if row and row[0] in ("complete", "pulled"):
        files = json.loads(row[1] or "{}")
        if name in files:
            return 200, {"sha256": files[name], "batch": row[0]}
        if f.exists():  # completed before the files column existed
            return 200, {"sha256": (f.parent / (name + ".sha256")).read_text().strip(), "batch": row[0]}
        return 404, {"error": "not part of this batch"}
    if INDEX.match(name) or not f.exists():
        return 404, {"error": "not received" if not f.exists() else "batch not complete yet; send the index again"}
    return 200, {"sha256": (f.parent / (name + ".sha256")).read_text().strip(), "bytes": f.stat().st_size}


def _write_complete_marker(d: Path, host: str, tag: str, videos, hours) -> None:
    files = _batch_files(d)
    tmp = d / "COMPLETE.json.tmp"
    tmp.write_text(json.dumps({"worker": host, "tag": tag, "files": files, "videos": videos, "hours": hours}))
    os.replace(tmp, d / "COMPLETE.json")  # the operator only ever sees a whole marker


def complete_batch(c: sqlite3.Connection, root: Path, host: str, tag: str) -> tuple[int, dict]:
    """Finish a batch whose index is on disk. Idempotent: safe to call again after any interruption.
    Order: database (videos recorded as delivered + status complete) first, then the COMPLETE.json the operator
    pulls by; a crash between the two is repaired by the next call (re-sent index, or repair_batches at start)."""
    st = batch_status(c, host, tag)
    d = batch_dir(root, host, tag)
    if st["status"] == "pulled":
        return 200, {"ok": True, **st}
    if st["status"] == "complete":
        if not (d / "COMPLETE.json").exists():
            _write_complete_marker(d, host, tag, st["videos"], st["hours"])
        return 200, {"ok": True, **st}
    index = d / f"{host}-{tag}.jsonl"
    if not index.exists():
        return 409, {"error": "the index of this batch has not been received"}
    try:
        info = check_index(host, tag, d, index)
    except UploadError as exc:
        return exc.code, {"error": str(exc)}
    now = time.time()
    c.execute("BEGIN IMMEDIATE")
    try:
        c.execute("INSERT OR IGNORE INTO batches(worker, tag, status) VALUES (?,?, 'open')", (host, tag))
        c.executemany("INSERT INTO submitted(id, worker, tag, received) VALUES (?,?,?,?)",
                      [(i, host, tag, now) for i in info["ids"]])
        c.execute("UPDATE batches SET status='complete', videos=?, hours=?, bytes=?, completed=?, files=? "
                  "WHERE worker=? AND tag=?", (info["videos"], info["hours"], info["bytes"], now,
                                              json.dumps(_batch_files(d)), host, tag))
        c.execute("COMMIT")
    except sqlite3.IntegrityError:
        c.execute("ROLLBACK")
        return 409, {"error": "some of these videos were delivered in another batch"}
    except Exception:
        c.execute("ROLLBACK")
        raise
    _write_complete_marker(d, host, tag, info["videos"], info["hours"])
    return 200, {"ok": True, **batch_status(c, host, tag)}


def repair_batches(c: sqlite3.Connection, root: Path) -> list[str]:
    """At start-up: finish every batch whose index arrived but whose completion was interrupted."""
    done = []
    for idx in sorted((root / "incoming").glob("*/*/*.jsonl")):
        m = INDEX.match(idx.name)
        if not m or idx.parent.name != m["tag"] or idx.parent.parent.name != m["w"]:
            continue
        if batch_status(c, m["w"], m["tag"])["status"] != "pulled" and not (idx.parent / "COMPLETE.json").exists():
            code, obj = complete_batch(c, root, m["w"], m["tag"])
            done.append(f"{m['w']}/{m['tag']}: {code} {obj.get('status', obj.get('error'))}")
    return done


def accept_upload(c: sqlite3.Connection, root: Path, min_free: int, host: str, name: str, length: int,
                  want_sha: str, body) -> tuple[int, dict]:
    m_shard, m_index = SHARD.match(name), INDEX.match(name)
    m = m_shard or m_index
    if not m or m["w"] != host:
        return 400, {"error": f"file name must be {host}-dYYMMDDHHMM-NNNNN.tar or {host}-dYYMMDDHHMM.jsonl"}
    if not re.fullmatch(r"[0-9a-f]{64}", want_sha or ""):
        return 400, {"error": "header X-Sha256 (64 lowercase hex chars) required"}
    limit = MAX_UPLOAD if m_shard else MAX_INDEX
    if not 0 < length <= limit:
        return 413, {"error": f"Content-Length must be 1..{limit}"}
    tag = m["tag"]
    st = batch_status(c, host, tag)["status"]
    if st in ("complete", "pulled"):
        if m_index:  # the sender missed our confirmation: confirm again
            return complete_batch(c, root, host, tag)
        return 409, {"error": f"batch {tag} is already {st}"}
    d = batch_dir(root, host, tag)
    final = d / name
    if final.exists():
        if (d / (name + ".sha256")).read_text().strip() != want_sha:
            return 409, {"error": "a different file has this name"}
        if m_index:  # index already here but the batch is not complete: finish it now
            return complete_batch(c, root, host, tag)
        return 200, {"note": "already received"}
    quota = None
    if m_shard:  # a shard can only be as big as the audio this worker has reported and not yet delivered
        undelivered = c.execute("SELECT COALESCE(SUM(seconds), 0) FROM videos WHERE status='ok' AND host=? "
                                "AND id NOT IN (SELECT id FROM submitted)", (host,)).fetchone()[0]
        held = sum(p.stat().st_size for b in (root / "incoming" / host).glob("*")
                   if b.is_dir() and not (b / "COMPLETE.json").exists() for p in b.glob("*.tar"))
        quota = int(undelivered / 3600 * BYTES_PER_HOUR + QUOTA_SLACK - held)
    refused = reserve(root, host, length, min_free, quota)
    if refused:
        return refused
    try:
        d.mkdir(parents=True, exist_ok=True)
        c.execute("INSERT OR IGNORE INTO batches(worker, tag, status) VALUES (?,?, 'open')", (host, tag))
        part = d / (name + ".part")
        h, got = hashlib.sha256(), 0
        try:
            with part.open("wb") as fh:
                while got < length:
                    chunk = body.read(min(1 << 20, length - got))
                    if not chunk:
                        break
                    fh.write(chunk)
                    h.update(chunk)
                    got += len(chunk)
            if got != length:
                raise UploadError(400, f"connection closed after {got} of {length} bytes")
            if h.hexdigest() != want_sha:
                raise UploadError(400, "sha256 of the received bytes does not match X-Sha256")
            if m_shard:
                ids = check_shard(c, host, part)
                (d / (name + ".ids")).write_text(json.dumps(sorted(ids)))
            else:
                check_index(host, tag, d, part)
            (d / (name + ".sha256")).write_text(want_sha)
            os.replace(part, final)
        except UploadError as exc:
            return exc.code, {"error": str(exc)}
        finally:
            if part.exists():
                part.unlink()  # a failed or rejected upload leaves nothing behind
    finally:
        release(host, length)
    if m_shard:
        return 200, {"ok": True, "received": name}
    return complete_batch(c, root, host, tag)


# ------------------------------------------------------------------------------------------------ HTTP
class Handler(http.server.BaseHTTPRequestHandler):
    db: Path
    submit_dir: Path
    min_free: int
    server_version = "ampixa-swarm/1"

    def log_message(self, fmt, *args):  # one line per request, to the service log
        sys.stderr.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {self.address_string()} {fmt % args}\n")

    def send(self, code: int, obj=None):
        data = b"" if obj is None else json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if data:
            self.wfile.write(data)

    def worker(self, c: sqlite3.Connection) -> str | None:
        auth = self.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return None
        row = c.execute("SELECT name FROM workers WHERE token_sha256=? AND disabled=0",
                        (sha(auth[7:].strip()),)).fetchone()
        if row:
            c.execute("UPDATE workers SET last_seen=?, last_ip=? WHERE name=?", (time.time(), self.client_ip(), row[0]))
        return row[0] if row else None

    def client_ip(self) -> str:
        """The caller's public IP. Behind our nginx (connection from 127.0.0.1) it is the LAST X-Forwarded-For
        entry, the one nginx itself appended; earlier entries are whatever the client claimed."""
        peer = self.client_address[0]
        xff = self.headers.get("X-Forwarded-For", "")
        if peer in ("127.0.0.1", "::1") and xff:
            return xff.split(",")[-1].strip()
        return peer

    def handle_one(self, method: str):
        path = self.path.split("?", 1)[0]
        if path == "/healthz":
            return self.send(200, {"ok": True})
        if method == "GET" and path == "/kit":
            # sha256 of every worker file served below: submit.py updates an installed copy that differs
            here = Path(__file__).resolve().parent
            return self.send(200, {"files": {n: hashlib.sha256((here / n).read_bytes()).hexdigest()
                                             for n in sorted(PUBLIC_FILES - {"join.sh", "refresh.sh"})}})
        if method == "GET" and path.lstrip("/") in PUBLIC_FILES:
            # the join kit: code only, no secrets, so a new machine can fetch it with just the URL
            data = (Path(__file__).resolve().parent / path.lstrip("/")).read_bytes()  # allowlisted names only
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return None
        c = connect(self.db)
        try:
            if method == "POST" and path == "/register":  # open: anyone may join (one worker per connection)
                n = int(self.headers.get("Content-Length") or 0)
                if not 0 <= n <= 4096:
                    return self.send(400, {"error": "body must be at most 4096 bytes of JSON"})
                try:
                    body = json.loads(self.rfile.read(n) or b"{}")
                except json.JSONDecodeError:
                    return self.send(400, {"error": "invalid JSON"})
                code, obj = register(c, self.client_ip(), body if isinstance(body, dict) else {})
                self.log_message("register %s -> %s %s", self.client_ip(), code, obj.get("name", obj.get("error")))
                return self.send(code, obj)
            host = self.worker(c)
            if host is None:
                return self.send(401, {"error": "missing, unknown or disabled token"})
            if method == "GET" and path == "/lease":
                hdr = self.headers.get("X-Swarm-Langs") or ""
                code, obj = lease(c, host, {x for x in hdr.replace(" ", "").split(",") if LANG.match(x)} or None)
                return self.send(code, obj)
            if method == "POST" and path == "/report":
                n = int(self.headers.get("Content-Length") or 0)
                if not 0 < n <= 4096:
                    return self.send(400, {"error": "body must be 1..4096 bytes of JSON"})
                try:
                    body = json.loads(self.rfile.read(n))
                except json.JSONDecodeError:
                    return self.send(400, {"error": "invalid JSON"})
                code, obj = report(c, host, body if isinstance(body, dict) else {})
                return self.send(code, obj)
            if method == "GET" and path == "/status":
                return self.send(200, status(c))
            if method == "GET" and path == "/whoami":
                return self.send(200, {"name": host})
            if method == "GET" and path.startswith("/batch/"):
                tag = path[len("/batch/"):]
                if not re.fullmatch(r"d\d{10}", tag):
                    return self.send(400, {"error": "tag must be dYYMMDDHHMM"})
                return self.send(200, batch_status(c, host, tag))
            if method == "GET" and path == "/submitted":
                return self.send(200, {"ids": [r[0] for r in c.execute(
                    "SELECT id FROM submitted WHERE worker=? ORDER BY id", (host,))]})
            if path.startswith("/submit/"):
                name = path[len("/submit/"):]
                if method == "GET":
                    return self.send(*file_receipt(c, self.submit_dir, host, name))
                if method == "PUT":
                    try:
                        length = int(self.headers.get("Content-Length") or 0)
                    except ValueError:
                        length = 0
                    code, obj = accept_upload(c, self.submit_dir, self.min_free, host, name, length,
                                              (self.headers.get("X-Sha256") or "").lower(), self.rfile)
                    if code >= 400:
                        self.close_connection = True  # the unread body must not be parsed as a next request
                    self.log_message("submit %s %s -> %s %s", host, name, code, obj)
                    return self.send(code, obj)
            return self.send(404, {"error": "no such endpoint"})
        except sqlite3.Error as exc:
            self.log_message("db error: %s", exc)
            return self.send(503, {"error": "database busy, retry"})
        finally:
            c.close()

    def do_GET(self):
        self.handle_one("GET")

    def do_POST(self):
        self.handle_one("POST")

    def do_PUT(self):
        self.handle_one("PUT")


# ------------------------------------------------------------------------------------------------ admin
def read_jsonl(path: str):
    with open(path, encoding="utf-8") as fh:
        for n, line in enumerate(fh, 1):
            line = line.strip()
            if line:
                try:
                    yield json.loads(line)
                except json.JSONDecodeError as exc:
                    raise SystemExit(f"{path}:{n}: bad JSON: {exc}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", type=Path, default=Path(__file__).resolve().parent / "swarm.db")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve"); s.add_argument("--port", type=int, default=8795)
    s.add_argument("--bind", default="127.0.0.1")
    s.add_argument("--submit-dir", type=Path, default=None, help="where delivered batches land (default: "
                   "submissions/ next to the db)")
    s.add_argument("--min-free-gb", type=float, default=2.0, help="refuse uploads that would leave less free")
    pl = sub.add_parser("pulled"); pl.add_argument("worker"); pl.add_argument("tag")
    pl.add_argument("--submit-dir", type=Path, default=None)
    dw = sub.add_parser("disable-worker", help="refuse this worker's token from now on (--enable to undo)")
    dw.add_argument("name"); dw.add_argument("--enable", action="store_true")
    im = sub.add_parser("import-submitted", help="record videos already staged another way (index .jsonl files) "
                        "as delivered by WORKER, so its submit.py never packs them again")
    im.add_argument("worker"); im.add_argument("files", nargs="+")
    w = sub.add_parser("add-worker"); w.add_argument("name"); w.add_argument("--url", default="https://SWARM_URL")
    sd = sub.add_parser("seed"); sd.add_argument("file")
    m = sub.add_parser("mark"); m.add_argument("file"); m.add_argument("--host", required=True)
    sub.add_parser("status")
    a = ap.parse_args()
    c = connect(a.db)

    submit_dir = getattr(a, "submit_dir", None) or a.db.resolve().parent / "submissions"
    if a.cmd == "serve":
        Handler.db = a.db
        Handler.submit_dir = submit_dir
        Handler.min_free = int(a.min_free_gb * 1e9)
        print(f"lease history backfilled for {backfill_lease_history(c)} open leases", flush=True)
        for line in repair_batches(c, submit_dir):
            print(f"repaired interrupted batch {line}", flush=True)
        srv = http.server.ThreadingHTTPServer((a.bind, a.port), Handler)
        print(f"coordinator on http://{a.bind}:{a.port} db={a.db}", flush=True)
        srv.serve_forever()
    elif a.cmd == "add-worker":
        if not re.match(r"^[a-z0-9][a-z0-9_-]{1,30}$", a.name):
            raise SystemExit("name: 2-31 chars of a-z 0-9 _ -")
        if c.execute("SELECT 1 FROM workers WHERE name=?", (a.name,)).fetchone():
            raise SystemExit(f"worker {a.name} exists; pick another name")
        token = secrets.token_urlsafe(32)
        c.execute("INSERT INTO workers(name, token_sha256, created) VALUES (?,?,?)", (a.name, sha(token), time.time()))
        print(f"worker {a.name} added. Token (shown once, store it):\n  {token}\nJoin command for that machine:\n"
              f"  curl -fsSL {a.url}/join.sh | SWARM_URL={a.url} SWARM_TOKEN={token} sh")
    elif a.cmd == "seed":
        n0 = c.execute("SELECT COUNT(*) FROM videos").fetchone()[0]
        seq = c.execute("SELECT COALESCE(MAX(seq), 0) FROM videos").fetchone()[0]
        c.execute("BEGIN")
        for r in read_jsonl(a.file):
            if not VID.match(str(r.get("id", ""))):
                continue
            seq += 1
            lang = r.get("lang") if r.get("lang") not in (None, "", "ne") else None
            if lang is not None and not LANG.match(lang):
                continue
            c.execute("INSERT OR IGNORE INTO videos(id, duration, channel_id, channel, category, priority, seq, "
                      "upload_date, lang) VALUES (?,?,?,?,?,?,?,?,?)",
                      (r["id"], int(r.get("duration") or 0), r.get("channel_id"), r.get("channel"), r.get("category"),
                       int(r.get("priority", 50)), seq, r.get("upload_date") or None, lang))
        c.execute("COMMIT")
        print(f"seeded: {c.execute('SELECT COUNT(*) FROM videos').fetchone()[0] - n0} new videos")
    elif a.cmd == "mark":
        now, n = time.time(), 0
        c.execute("BEGIN")
        for r in read_jsonl(a.file):
            st = r.get("status")
            if not VID.match(str(r.get("id", ""))) or st not in ("ok", "wrong_lang", "gone", "failed"):
                continue
            sec = float(r.get("seconds") or 0) if st == "ok" else None
            c.execute("INSERT INTO videos(id, duration, status, host, seconds, updated) VALUES (?,?,?,?,?,?) "
                      "ON CONFLICT(id) DO UPDATE SET status=excluded.status, host=excluded.host, "
                      "seconds=excluded.seconds, updated=excluded.updated, lease_until=NULL",
                      (r["id"], int(r.get("duration") or 0), st, a.host, sec, r.get("updated") or now))
            n += 1
        c.execute("COMMIT")
        print(f"marked {n} videos for {a.host}")
    elif a.cmd == "status":
        print(json.dumps(status(c), indent=1, ensure_ascii=False))
    elif a.cmd == "disable-worker":
        n = c.execute("UPDATE workers SET disabled=? WHERE name=?", (0 if a.enable else 1, a.name)).rowcount
        if not n:
            raise SystemExit(f"no worker named {a.name}")
        if not a.enable:  # its open leases go back to the queue at once
            c.execute("UPDATE videos SET status='queued', host=NULL, lease_until=NULL "
                      "WHERE status='leased' AND host=?", (a.name,))
        print(f"worker {a.name} {'enabled' if a.enable else 'disabled; its leases were returned to the queue'}")
    elif a.cmd == "import-submitted":
        rows = [r for f in a.files for r in read_jsonl(f) if VID.match(str(r.get("id", "")))
                and r.get("host", a.worker) == a.worker]
        c.execute("BEGIN")
        n0 = c.execute("SELECT COUNT(*) FROM submitted").fetchone()[0]
        c.executemany("INSERT OR IGNORE INTO submitted(id, worker, tag, received) VALUES (?,?, 'imported', ?)",
                      [(r["id"], a.worker, time.time()) for r in rows])
        n = c.execute("SELECT COUNT(*) FROM submitted").fetchone()[0] - n0
        c.execute("COMMIT")
        print(f"{a.worker}: {len(rows)} ids read, {n} newly recorded as delivered")
    elif a.cmd == "pulled":
        row = c.execute("SELECT status FROM batches WHERE worker=? AND tag=?", (a.worker, a.tag)).fetchone()
        if not row or row[0] != "complete":
            raise SystemExit(f"batch {a.worker}/{a.tag} is {row[0] if row else 'unknown'}, not complete; kept")
        d = batch_dir(submit_dir, a.worker, a.tag)
        if d.resolve().parent.parent != (submit_dir / "incoming").resolve():
            raise SystemExit(f"refusing to remove {d}")
        shutil.rmtree(d)  # the operator has verified its copy (pull_submissions.py) before calling this
        c.execute("UPDATE batches SET status='pulled', pulled=? WHERE worker=? AND tag=?", (time.time(), a.worker,
                                                                                            a.tag))
        print(f"batch {a.worker}/{a.tag} marked pulled; coordinator copy removed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
