#!/usr/bin/env python3
"""Upload every received-but-unpublished delta to the staging repo and verify it (runs on ubuntu, has the token).

usage:  publish_deltas.py DELTA_ROOT REPO_ID
For each DELTA_ROOT/<tag>/ (oldest first) holding a file not listed in its PUBLISHED.json (a host can arrive later the
same day): stage_upload.py (upload_large_folder, then every file checked against the Hub tree by size + sha256).
Only an exit 0 rewrites PUBLISHED.json with the verified file list. A failed tag is retried on the next run.
Exits 1 if any tag failed.
"""
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def files(t: Path) -> list[str]:
    return sorted(p.relative_to(t).as_posix() for p in t.rglob("*")
                  if p.is_file() and ".cache" not in p.parts and p.name != "PUBLISHED.json")


def published(t: Path) -> set[str]:
    m = t / "PUBLISHED.json"
    return set(json.loads(m.read_text())["files"]) if m.exists() else set()


def main() -> int:
    root, repo = Path(sys.argv[1]), sys.argv[2]
    tags = sorted(p for p in root.iterdir() if p.is_dir() and p.name.startswith("d") and set(files(p)) - published(p))
    failed = 0
    for t in tags:
        if not any(t.rglob("*.tar")):
            print(f"{t.name}: no shards, skipped", flush=True)
            continue
        print(f"=== {time.strftime('%F %T')} publish {t.name} ({len(set(files(t)) - published(t))} new files)", flush=True)
        rc = subprocess.run([sys.executable, str(HERE / "stage_upload.py"), repo, str(t)]).returncode
        if rc == 0:
            (t / "PUBLISHED.json").write_text(json.dumps({"at": time.strftime("%F %T"), "files": files(t)}, indent=0))
            print(f"=== {t.name}: published and verified", flush=True)
        else:
            failed += 1
            print(f"=== {t.name}: FAILED rc={rc} (kept, retried next run)", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
