#!/usr/bin/env python3
"""Deliver this worker's harvest to the coordinator: pack the videos not delivered yet and upload them.

usage:  submit.py [--root DIR] [--keep] [--shard-gb 0.25]          (join.sh runs it once a day from cron)
Needs SWARM_URL and SWARM_TOKEN (from swarm.env). Standard library only (Python 3.9+).

1. Asks the coordinator which videos it already has from this worker (GET /submitted) and packs only the others
   with pack_stage.py into ROOT/submit_pending/<tag>/ (shards of --shard-gb, so a slow line can resume).
2. Uploads each shard (skipping ones the coordinator already holds), then the index, which completes the batch.
   The coordinator checks every file's sha256 and that every video in it is one this worker reported "ok".
3. Only after the coordinator confirms the whole batch: removes the local copies of the delivered audio and
   captions (unless --keep), so the disk does not fill up. The manifest stays, so nothing is downloaded twice.
A batch interrupted halfway (power cut, lost link, coordinator disk full) stays in submit_pending/ and is resumed
on the next run before anything new is packed. Exit 0 = nothing pending; 1 = something will be retried.
"""
from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import hashlib
import http.client
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent


def log(*a):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), *a, flush=True)


class Coordinator:
    def __init__(self, url: str, token: str):
        self.url, self.token = url.rstrip("/"), token

    def get(self, path: str):
        req = urllib.request.Request(self.url + path, headers={"Authorization": f"Bearer {self.token}"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, _json(r.read())
        except urllib.error.HTTPError as e:
            return e.code, _json(e.read())

    def put_file(self, path: Path, sha: str) -> tuple[int, dict]:
        """Stream one file (PUT /submit/NAME); retries a dropped connection up to 3 times."""
        u = urllib.parse.urlsplit(self.url)
        conn_cls = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
        size = path.stat().st_size
        for attempt in range(1, 4):
            conn = conn_cls(u.netloc, timeout=600)
            try:
                conn.putrequest("PUT", f"{u.path}/submit/{path.name}")
                conn.putheader("Authorization", f"Bearer {self.token}")
                conn.putheader("X-Sha256", sha)
                conn.putheader("Content-Length", str(size))
                conn.putheader("Content-Type", "application/octet-stream")
                conn.endheaders()
                with path.open("rb") as fh:
                    while True:
                        chunk = fh.read(1 << 20)
                        if not chunk:
                            break
                        conn.send(chunk)
                r = conn.getresponse()
                return r.status, _json(r.read())
            except (OSError, http.client.HTTPException) as exc:
                log(f"  upload of {path.name} interrupted ({exc}); attempt {attempt}/3")
                time.sleep(30 * attempt)
            finally:
                conn.close()
        return 0, {"error": "connection kept failing"}


def _json(raw: bytes) -> dict:
    """Coordinator replies are JSON; a proxy's error page is not, and must not crash the run."""
    try:
        obj = json.loads(raw or b"{}")
        return obj if isinstance(obj, dict) else {"value": obj}
    except ValueError:
        return {"error": raw[:200].decode(errors="replace")}


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def pack(root: Path, name: str, delivered: set, pending: Path, shard_gb: float) -> Path | None:
    tag = "d" + dt.datetime.now().strftime("%y%m%d%H%M")
    out = pending / tag
    out.mkdir(parents=True)
    prior = out / "delivered.jsonl"
    prior.write_text("".join(json.dumps({"id": i}) + "\n" for i in sorted(delivered)))
    manifest = root / "manifest_0of1.jsonl"
    if not manifest.exists():
        shutil.rmtree(out)
        log("no manifest yet: nothing harvested")
        return None
    try:
        subprocess.run([sys.executable, str(HERE / "pack_stage.py"), str(root), str(manifest), name, str(out),
                        "--tag", tag, "--shard-gb", str(shard_gb), "--skip-index", str(prior)], check=True)
    except (subprocess.CalledProcessError, OSError):
        shutil.rmtree(out)  # never leave a half-packed batch for the next run to deliver
        raise
    prior.unlink()
    index = out / f"{name}-{tag}.jsonl"
    if not index.exists() or index.stat().st_size == 0:
        shutil.rmtree(out)
        log("nothing new to deliver")
        return None
    return out


def self_update(url: str) -> bool:
    """Bring the installed worker files up to the coordinator's versions (GET /kit). Only files already installed
    here are touched; each download must match the published sha256 and compile before it replaces the old copy.
    swarm.env, manifests, audio and pending batches are never touched. Returns True if submit.py itself changed."""
    try:
        with urllib.request.urlopen(f"{url}/kit", timeout=60) as r:
            kit = json.loads(r.read())["files"]
    except (OSError, ValueError, KeyError) as exc:
        log(f"update check skipped: {exc}")
        return False
    changed = []
    for name, want in sorted(kit.items()):
        local = HERE / name
        if not local.is_file() or sha256(local) == want or "/" in name:
            continue
        new = HERE / (name + ".new")
        try:
            with urllib.request.urlopen(f"{url}/{name}", timeout=120) as r:
                new.write_bytes(r.read())
            if sha256(new) != want:
                raise ValueError("download does not match the published sha256")
            if name.endswith(".py"):
                subprocess.run([sys.executable, "-m", "py_compile", str(new)], check=True, capture_output=True)
            os.chmod(new, local.stat().st_mode)
            os.replace(new, local)
            changed.append(name)
        except (OSError, ValueError, subprocess.CalledProcessError) as exc:
            log(f"update of {name} skipped: {exc}")
            if new.exists():
                new.unlink()
    if changed:
        log(f"updated from the coordinator: {', '.join(changed)} (the downloader restarts on its own after its "
            f"current video)")
    return "submit.py" in changed


DONE = ("complete", "pulled")


def deliver(co: Coordinator, batch: Path, name: str) -> dict | None:
    """Send one batch. Returns the coordinator's batch record once it says complete (or already pulled), else None.
    Only that database record counts as delivery: a file being present on the coordinator does not."""
    tag = batch.name
    code, st = co.get(f"/batch/{tag}")
    if code != 200:
        log(f"  could not ask about batch {tag} ({code} {st.get('error', st)}); kept for the next run")
        return None
    if st.get("status") in DONE:  # finished earlier and we missed the reply (maybe even pulled since)
        log(f"  batch {tag} is already {st['status']} on the coordinator")
        return st
    shards = sorted(batch.glob(f"{name}-{tag}-*.tar"))
    index = batch / f"{name}-{tag}.jsonl"
    if not shards or not index.is_file():
        log(f"  batch {tag} is incomplete on disk (no shards or no index); discarding it, it will be repacked")
        shutil.rmtree(batch)
        return None
    for f in shards:
        sha = sha256(f)
        code, have = co.get(f"/submit/{f.name}")
        if code == 200 and have.get("sha256") == sha:
            log(f"  {f.name}: already on the coordinator")
            continue
        t0 = time.time()
        code, obj = co.put_file(f, sha)
        if code != 200:
            log(f"  {f.name}: refused ({code}) {obj.get('error', obj)}; batch {tag} kept for the next run")
            return None
        log(f"  {f.name}: {f.stat().st_size / 1e6:.0f} MB in {time.time() - t0:.0f} s {obj.get('note', '')}")
    # the index always goes last, also when it was sent before: the coordinator (re)finishes the batch and answers
    # with the batch record, so an interrupted completion on its side is completed now
    code, obj = co.put_file(index, sha256(index))
    if code == 200 and obj.get("status") in DONE:
        return obj
    log(f"  {index.name}: not confirmed ({code}) {obj.get('error', obj)}; batch {tag} kept for the next run")
    return None


def cleanup(root: Path, batch: Path, name: str):
    """After a confirmed batch: drop the delivered audio + captions, then the batch folder."""
    index = batch / f"{name}-{batch.name}.jsonl"
    if not index.is_file():  # confirmed by the coordinator, but our copy of the index is gone: keep the audio
        shutil.rmtree(batch)
        log(f"  batch {batch.name} confirmed but its local index is missing; local audio kept")
        return
    rows = [json.loads(l) for l in index.read_text(encoding="utf-8").splitlines() if l.strip()]
    ids = [r["id"] for r in rows]
    freed = 0
    for r in rows:
        vid, lang = r["id"], r.get("lang") or "ne"
        for p in (root / "audio16k" / f"{vid}.opus", root / "raw" / f"{vid}.{lang}-orig.vtt"):
            if p.is_file():
                freed += p.stat().st_size
                p.unlink()
    shutil.rmtree(batch)
    log(f"  removed local copies of {len(ids)} delivered videos ({freed / 1e9:.2f} GB)")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", type=Path, default=Path("."))
    ap.add_argument("--keep", action="store_true", help="keep local audio after delivery")
    ap.add_argument("--shard-gb", type=float, default=0.25)
    ap.add_argument("--no-update", action="store_true", help="do not update the worker files (or SWARM_NO_UPDATE=1)")
    a = ap.parse_args()
    url, token = os.environ.get("SWARM_URL"), os.environ.get("SWARM_TOKEN")
    if not url or not token:
        sys.exit("set SWARM_URL and SWARM_TOKEN (source swarm.env)")
    if not (a.no_update or os.environ.get("SWARM_NO_UPDATE") or os.environ.get("SWARM_UPDATED")):
        if self_update(url.rstrip("/")):  # this very run continues on the new submit.py
            os.environ["SWARM_UPDATED"] = "1"
            os.execv(sys.executable, [sys.executable, str(HERE / "submit.py"), *sys.argv[1:]])
    co = Coordinator(url, token)
    code, who = co.get("/whoami")
    if code != 200:
        sys.exit(f"coordinator said {code} to /whoami: {who}")
    name = who["name"]
    root = a.root.resolve()
    lock = (root / ".submit.lock").open("w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)  # a slow upload can outlast a day; never run two
    except BlockingIOError:
        log("another submit is still running; nothing to do")
        return 0
    pending = root / "submit_pending"
    pending.mkdir(exist_ok=True)
    batches = sorted(p for p in pending.iterdir() if p.is_dir())
    if not batches:
        code, got = co.get("/submitted")
        if code != 200:
            sys.exit(f"coordinator said {code} to /submitted: {got}")
        new = pack(root, name, set(got["ids"]), pending, a.shard_gb)
        batches = [new] if new else []
    retry = False
    for b in batches:
        log(f"delivering batch {b.name} as {name}")
        done = deliver(co, b, name)
        if done is None:
            retry = True
            break  # keep order: an older batch must land before a newer one is sent
        log(f"batch {b.name} confirmed: {done.get('videos')} videos, {done.get('hours')} h")
        if a.keep:
            shutil.rmtree(b)
        else:
            cleanup(root, b, name)
    return 1 if retry else 0


if __name__ == "__main__":
    sys.exit(main())
