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

HTTP API (header "Authorization: Bearer <token>"):
  GET  /lease    200 {"id", "duration"} | 204 queue empty | 429 worker already holds MAX_HELD leases
  POST /report   {"id", "status": ok|wrong_lang|gone|failed|challenged, "seconds", "error"}
  GET  /status   totals as JSON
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
import re
import secrets
import sqlite3
import sys
import time
from pathlib import Path

LEASE_S = 3 * 3600          # longest video (~4 h) downloads in minutes; 3 h only matters when a worker died
MAX_HELD = 3                # one worker process holds 1; slack for a report that got lost on the way
MAX_ATTEMPTS = 3
VID = re.compile(r"^[A-Za-z0-9_-]{11}$")
STATUSES = {"ok", "wrong_lang", "gone", "failed", "challenged"}
PUBLIC_FILES = {"join.sh", "yt_harvest.py", "keepalive.sh"}  # the join kit, served from this directory without a token
SCHEMA = """
CREATE TABLE IF NOT EXISTS videos (
  id TEXT PRIMARY KEY, duration INTEGER, channel_id TEXT, channel TEXT, category TEXT,
  priority INTEGER NOT NULL DEFAULT 50, seq INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'queued', host TEXT, lease_until REAL, attempts INTEGER NOT NULL DEFAULT 0,
  seconds REAL, error TEXT, updated REAL);
CREATE INDEX IF NOT EXISTS videos_queue ON videos(status, priority, seq);
CREATE TABLE IF NOT EXISTS workers (name TEXT PRIMARY KEY, token_sha256 TEXT UNIQUE NOT NULL,
  created REAL, last_seen REAL);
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
    }


def _group(rows) -> dict:
    out: dict = {}
    for r in rows:
        out.setdefault(r[0], []).append(r)
    return out


# ------------------------------------------------------------------------------------------------ HTTP
class Handler(http.server.BaseHTTPRequestHandler):
    db: Path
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
    w = sub.add_parser("add-worker"); w.add_argument("name"); w.add_argument("--url", default="https://SWARM_URL")
    sd = sub.add_parser("seed"); sd.add_argument("file")
    m = sub.add_parser("mark"); m.add_argument("file"); m.add_argument("--host", required=True)
    sub.add_parser("status")
    a = ap.parse_args()
    c = connect(a.db)

    if a.cmd == "serve":
        Handler.db = a.db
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
    return 0


if __name__ == "__main__":
    sys.exit(main())
