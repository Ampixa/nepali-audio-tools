#!/usr/bin/env python3
"""Move FINISHED harvest output to another machine and free the local disk (the Pi's SD card is ~9 GB).

usage (cron, from the run folder):  offload.py DEST [SSH_KEY]
  DEST     rsync target, e.g. user@processing-host:pi_inbox
Only files named by a manifest row are moved: the harvester appends that row after ffmpeg, ffprobe and the
caption check are done, so a half-written .opus or a caption that is about to be rejected is never touched.
rsync --remove-source-files deletes each local file only after it arrived. manifest/state/logs are copied
(not moved) so the destination always has the full record. Exits non-zero and says why if anything fails.
"""
import json
import subprocess
import sys
from pathlib import Path


def main() -> int:
    dest = sys.argv[1]
    # Keepalives + rsync --timeout: the first run over the Tailscale relay hung silently for 26 h (2026-10-06/07),
    # holding the cron lock while 4.8 GB piled up on the Pi. A stalled link must fail fast so the next run retries.
    ssh = ("ssh -o BatchMode=yes -o ConnectTimeout=30 -o ServerAliveInterval=30 -o ServerAliveCountMax=4"
           + (f" -i {sys.argv[2]}" if len(sys.argv) > 2 else ""))
    rsync = ["rsync", "-a", "--timeout=300", "-e", ssh]
    root = Path.cwd()
    # Records first, so the processing side sees new manifest rows as soon as their files land.
    meta = [p for p in ("manifest_0of1.jsonl", "state", "logs") if (root / p).exists()]
    r = subprocess.run([*rsync, *meta, f"{dest}/"], capture_output=True, text=True)
    if r.returncode != 0:
        print(f"offload: copying records failed (rc={r.returncode}): {r.stderr.strip()[:300]}")
        return 1
    files = []
    manifest = root / "manifest_0of1.jsonl"
    if manifest.exists():
        for line in manifest.open(encoding="utf-8"):
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue  # a torn last line after a power cut; that video's files stay until its row is whole
            # download-only rows carry the raw source ("raw"); older fully processed rows carry "audio"
            main_file = row.get("raw") or row["audio"]
            for rel in [main_file] + [f"raw/{s}" for s in row.get("subs", [])]:
                if (root / rel).exists():
                    files.append(rel)
    if files:
        listing = root / ".offload_list"
        listing.write_text("\n".join(files) + "\n", encoding="utf-8")
        r = subprocess.run([*rsync, "--remove-source-files", f"--files-from={listing}", "./", f"{dest}/"],
                           capture_output=True, text=True)
        if r.returncode != 0:
            # files that did arrive were already removed here; the rest go on the next run
            print(f"offload: moving {len(files)} files failed (rc={r.returncode}): {r.stderr.strip()[:300]}")
            return 1
    print(f"offload: moved {len(files)} files to {dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
