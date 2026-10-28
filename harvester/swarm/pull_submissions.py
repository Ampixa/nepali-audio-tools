#!/usr/bin/env python3
"""Operator side: bring volunteers' completed batches from the coordinator host into the staging tree.

usage:  pull_submissions.py COORD_SSH COORD_DIR DELTA_ROOT [SUFFIX=ROOT ...]   (cron on the operator machine)
  SUFFIX=ROOT  batches of workers whose name ends in SUFFIX go to ROOT instead (multilingual round: "-ml=/home/x/ml");
               DELTA_ROOT "-" pulls only routed batches (a second puller next to the Nepali one)
  COORD_SSH   ssh target of the coordinator host, e.g. ubuntu@swarm.ampixa.com
  COORD_DIR   directory holding coordinator.py and swarm.db there (batches are in COORD_DIR/submissions/incoming)
  DELTA_ROOT  staging tree: batches land as DELTA_ROOT/<tag>/data/<worker>/*.tar + DELTA_ROOT/<tag>/index/*.jsonl,
              the layout publish_deltas.py uploads to the Hugging Face staging repo
For each batch with a COMPLETE.json: rsync it into a scratch dir, check every file against the sha256 the
coordinator recorded at upload, move it into place, and only then run `coordinator.py pulled WORKER TAG`, which
removes the coordinator's copy. A failed copy or checksum leaves the coordinator copy untouched (retried next run).
Exit 1 if any batch failed.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", "-o", "ServerAliveInterval=30"]


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    target, coord_dir, default_root = sys.argv[1], sys.argv[2].rstrip("/"), Path(sys.argv[3])
    routes = [(suf, Path(r)) for suf, r in (arg.split("=", 1) for arg in sys.argv[4:])]
    incoming = f"{coord_dir}/submissions/incoming"
    ls = subprocess.run(SSH + [target, f"cd {incoming} 2>/dev/null && ls -d */*/COMPLETE.json 2>/dev/null; true"],
                        capture_output=True, text=True)
    if ls.returncode != 0:
        print(f"coordinator host unreachable: {ls.stderr.strip()[-200:]}", flush=True)
        return 1
    batches = [p.rsplit("/", 1)[0] for p in ls.stdout.split()]
    failed = 0
    for b in batches:
        worker, tag = b.split("/")
        root = next((r for suf, r in routes if worker.endswith(suf)), default_root)
        if str(root) == "-":
            continue  # not ours: the other puller takes it
        scratch = root / f".pull-{worker}-{tag}"
        if scratch.exists():
            shutil.rmtree(scratch)  # leftover of an earlier failed attempt for this batch
        scratch.mkdir(parents=True)
        rs = subprocess.run(["rsync", "-a", "--timeout=300", "-e", " ".join(SSH),
                             f"{target}:{incoming}/{b}/", f"{scratch}/"], capture_output=True, text=True)
        if rs.returncode != 0:
            failed += 1
            print(f"{b}: rsync failed rc={rs.returncode} {rs.stderr.strip()[-300:]}", flush=True)
            continue
        done = json.loads((scratch / "COMPLETE.json").read_text())
        bad = [n for n, s in done["files"].items() if not (scratch / n).is_file() or sha256(scratch / n) != s]
        if bad:
            failed += 1
            print(f"{b}: checksum mismatch after copy: {bad}; coordinator copy kept", flush=True)
            continue
        dest = root / tag
        moves = [(n, dest / ("index" if n.endswith(".jsonl") else f"data/{worker}") / n) for n in done["files"]]
        present = [t for _, t in moves if t.exists()]
        if present and (len(present) < len(moves) or any(sha256(t) != done["files"][t.name] for t in present)):
            failed += 1
            print(f"{b}: refusing to overwrite different files {[str(t) for t in present][:3]}", flush=True)
            continue
        if not present:  # when all are present and identical, an earlier run moved them but could not mark pulled
            for n, t in moves:
                t.parent.mkdir(parents=True, exist_ok=True)
                os.replace(scratch / n, t)
        shutil.rmtree(scratch)
        rm = subprocess.run(SSH + [target, f"cd {coord_dir} && python3 coordinator.py --db swarm.db pulled {worker} {tag}"],
                            capture_output=True, text=True)
        note = rm.stdout.strip() or rm.stderr.strip()[-200:]
        print(f"{b}: {done['videos']} videos, {done['hours']} h -> {dest} | {note}", flush=True)
        if rm.returncode != 0:
            failed += 1  # our copy is safe; the coordinator copy stays until the next run marks it
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
