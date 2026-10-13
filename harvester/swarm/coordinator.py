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

HTTP API (header "Authorization: Bearer <token>"):
  GET  /lease    200 {"id", "duration"} | 204 queue empty | 429 worker already holds MAX_HELD leases
  POST /report   {"id", "status": ok|wrong_lang|gone|failed|challenged, "seconds", "error"}
  GET  /status   totals as JSON
  GET  /whoami   {"name"}: the worker name this token belongs to
  GET  /submitted              {"ids": [...]}: videos this worker has already delivered (never pack them again)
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
import time
from pathlib import Path

LEASE_S = 3 * 3600          # longest video (~4 h) downloads in minutes; 3 h only matters when a worker died
MAX_HELD = 3                # one worker process holds 1; slack for a report that got lost on the way
MAX_ATTEMPTS = 3
VID = re.compile(r"^[A-Za-z0-9_-]{11}$")
STATUSES = {"ok", "wrong_lang", "gone", "failed", "challenged"}
PUBLIC_FILES = {"join.sh", "yt_harvest.py", "keepalive.sh", "submit.py", "pack_stage.py"}  # join kit, no token
MAX_UPLOAD = 1_500_000_000  # one shard; submit.py packs 0.25 GB shards so a slow line can resume
MAX_INDEX = 20_000_000
SHARD = re.compile(r"^(?P<w>[a-z0-9][a-z0-9_-]{1,30})-(?P<tag>d\d{10})-(?P<n>\d{5})\.tar$")
INDEX = re.compile(r"^(?P<w>[a-z0-9][a-z0-9_-]{1,30})-(?P<tag>d\d{10})\.jsonl$")
MEMBER = re.compile(r"^(?P<id>[A-Za-z0-9_-]{11})\.(?P<kind>opus|ne-orig\.vtt|json)$")
SCHEMA = """
CREATE TABLE IF NOT EXISTS videos (
  id TEXT PRIMARY KEY, duration INTEGER, channel_id TEXT, channel TEXT, category TEXT,
  priority INTEGER NOT NULL DEFAULT 50, seq INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'queued', host TEXT, lease_until REAL, attempts INTEGER NOT NULL DEFAULT 0,
  seconds REAL, error TEXT, updated REAL);
CREATE INDEX IF NOT EXISTS videos_queue ON videos(status, priority, seq);
CREATE TABLE IF NOT EXISTS workers (name TEXT PRIMARY KEY, token_sha256 TEXT UNIQUE NOT NULL,
  created REAL, last_seen REAL);
CREATE TABLE IF NOT EXISTS submitted (id TEXT PRIMARY KEY, worker TEXT NOT NULL, tag TEXT NOT NULL, received REAL);
CREATE TABLE IF NOT EXISTS batches (worker TEXT NOT NULL, tag TEXT NOT NULL, status TEXT NOT NULL,
  videos INTEGER, hours REAL, bytes INTEGER, completed REAL, pulled REAL, PRIMARY KEY (worker, tag));
"""


def connect(db: Path) -> sqlite3.Connection:
    c = sqlite3.connect(db, timeout=30, isolation_level=None)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA synchronous=FULL")  # power cuts are routine here; a lost report means a re-download
    c.executescript(SCHEMA)
    return c


def sha(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ------------------------------------------------------------------------------------------------ queue logic
def lease(c: sqlite3.Connection, host: str) -> tuple[int, dict | None]:
    now = time.time()
    c.execute("BEGIN IMMEDIATE")
    try:
        c.execute("UPDATE videos SET status='queued', host=NULL, lease_until=NULL "
                  "WHERE status='leased' AND lease_until < ?", (now,))
        held = c.execute("SELECT COUNT(*) FROM videos WHERE status='leased' AND host=?", (host,)).fetchone()[0]
        if held >= MAX_HELD:
            c.execute("COMMIT")
            return 429, {"error": f"{host} already holds {held} leases"}
        row = c.execute("SELECT id, duration FROM videos WHERE status='queued' "
                        "ORDER BY priority, seq LIMIT 1").fetchone()
        if row is None:
            c.execute("COMMIT")
            return 204, None
        c.execute("UPDATE videos SET status='leased', host=?, lease_until=?, updated=? WHERE id=?",
                  (host, now + LEASE_S, now, row[0]))
        c.execute("COMMIT")
        return 200, {"id": row[0], "duration": row[1]}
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
        cur = c.execute("SELECT status, attempts FROM videos WHERE id=?", (vid,)).fetchone()
        if cur is None:
            c.execute("ROLLBACK")
            return 404, {"error": "unknown video"}
        if cur[0] in ("ok", "wrong_lang", "gone"):
            c.execute("COMMIT")
            return 200, {"note": f"already final ({cur[0]})"}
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


# ------------------------------------------------------------------------------------------------ submissions
class UploadError(Exception):
    def __init__(self, code: int, msg: str):
        super().__init__(msg)
        self.code = code


def batch_dir(root: Path, worker: str, tag: str) -> Path:
    return root / "incoming" / worker / tag


def check_shard(c: sqlite3.Connection, host: str, path: Path) -> set[str]:
    """Every member is <id>.opus / <id>.ne-orig.vtt / <id>.json, each id complete, reported ok by this worker
    and not delivered before."""
    kinds: dict[str, set[str]] = {}
    try:
        with tarfile.open(path, "r:") as tf:
            for m in tf:
                mm = MEMBER.match(m.name)
                if not m.isfile() or not mm:
                    raise UploadError(422, f"unexpected tar member {m.name!r}")
                got = kinds.setdefault(mm["id"], set())
                if mm["kind"] in got:
                    raise UploadError(422, f"duplicate member {m.name!r}")
                got.add(mm["kind"])
    except tarfile.TarError as exc:
        raise UploadError(422, f"not a readable tar: {exc}") from exc
    if not kinds:
        raise UploadError(422, "empty shard")
    bad = [i for i, k in kinds.items() if k != {"opus", "ne-orig.vtt", "json"}]
    if bad:
        raise UploadError(422, f"incomplete videos (need .opus, .ne-orig.vtt, .json): {bad[:5]}")
    ids = set(kinds)
    marks = ",".join("?" * len(ids))
    ok = {r[0] for r in c.execute(f"SELECT id FROM videos WHERE status='ok' AND host=? AND id IN ({marks})",
                                  (host, *ids))}
    if ok != ids:
        raise UploadError(422, f"not reported ok by {host}: {sorted(ids - ok)[:5]}")
    dup = [r[0] for r in c.execute(f"SELECT id FROM submitted WHERE id IN ({marks})", tuple(ids))]
    if dup:
        raise UploadError(409, f"already delivered: {dup[:5]}")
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
    row = c.execute("SELECT status FROM batches WHERE worker=? AND tag=?", (host, tag)).fetchone()
    if row and row[0] != "open":
        return 409, {"error": f"batch {tag} is already {row[0]}"}
    d = batch_dir(root, host, tag)
    final = d / name
    if final.exists():
        same = (d / (name + ".sha256")).read_text().strip() == want_sha
        return (200, {"note": "already received"}) if same else (409, {"error": "a different file has this name"})
    d.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(d).free - length < min_free:
        return 507, {"error": "coordinator disk is near its floor; the batch is kept on your side, retry later"}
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
        info = None
        if m_shard:
            ids = check_shard(c, host, part)
            (d / (name + ".ids")).write_text(json.dumps(sorted(ids)))
        else:
            info = check_index(host, tag, d, part)
        (d / (name + ".sha256")).write_text(want_sha)
        os.replace(part, final)
    except UploadError as exc:
        return exc.code, {"error": str(exc)}
    finally:
        if part.exists():
            part.unlink()  # a failed or rejected upload leaves nothing behind
    if info is None:
        return 200, {"ok": True, "received": name}
    now = time.time()
    files = {p.name: (d / (p.name + ".sha256")).read_text().strip()
             for p in sorted(d.iterdir()) if SHARD.match(p.name) or INDEX.match(p.name)}
    c.execute("BEGIN IMMEDIATE")
    try:
        c.executemany("INSERT INTO submitted(id, worker, tag, received) VALUES (?,?,?,?)",
                      [(i, host, tag, now) for i in info["ids"]])
        c.execute("UPDATE batches SET status='complete', videos=?, hours=?, bytes=?, completed=? "
                  "WHERE worker=? AND tag=?", (info["videos"], info["hours"], info["bytes"], now, host, tag))
        c.execute("COMMIT")
    except sqlite3.IntegrityError:
        c.execute("ROLLBACK")
        return 409, {"error": "some of these videos were delivered in another batch"}
    (d / "COMPLETE.json").write_text(json.dumps({"worker": host, "tag": tag, "files": files,
                                                 "videos": info["videos"], "hours": info["hours"]}))
    return 200, {"ok": True, "complete": tag, "videos": info["videos"], "hours": info["hours"]}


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
        row = c.execute("SELECT name FROM workers WHERE token_sha256=?", (sha(auth[7:].strip()),)).fetchone()
        if row:
            c.execute("UPDATE workers SET last_seen=? WHERE name=?", (time.time(), row[0]))
        return row[0] if row else None

    def handle_one(self, method: str):
        path = self.path.split("?", 1)[0]
        if path == "/healthz":
            return self.send(200, {"ok": True})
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
            host = self.worker(c)
            if host is None:
                return self.send(401, {"error": "missing or unknown token"})
            if method == "GET" and path == "/lease":
                code, obj = lease(c, host)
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
            if method == "GET" and path == "/submitted":
                return self.send(200, {"ids": [r[0] for r in c.execute(
                    "SELECT id FROM submitted WHERE worker=? ORDER BY id", (host,))]})
            if path.startswith("/submit/"):
                name = path[len("/submit/"):]
                if method == "GET":
                    m = SHARD.match(name) or INDEX.match(name)
                    f = batch_dir(self.submit_dir, host, m["tag"]) / name if m else None
                    if f is not None and f.exists():
                        return self.send(200, {"sha256": (f.parent / (name + ".sha256")).read_text().strip(),
                                               "bytes": f.stat().st_size})
                    return self.send(404, {"error": "not received"})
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
            c.execute("INSERT OR IGNORE INTO videos(id, duration, channel_id, channel, category, priority, seq) "
                      "VALUES (?,?,?,?,?,?,?)", (r["id"], int(r.get("duration") or 0), r.get("channel_id"),
                                                 r.get("channel"), r.get("category"), int(r.get("priority", 50)), seq))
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
