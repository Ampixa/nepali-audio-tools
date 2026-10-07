#!/usr/bin/env python3
"""Process downloads offloaded by a download-only host (the Pi): transcode, measure, check captions.

usage (cron, every 10 min):  process_inbox.py INBOX_DIR
INBOX_DIR mirrors the Pi's run folder (offload.py copies manifest_0of1.jsonl and moves raw/ + audio16k/ there).
For every manifest row with stage "raw" whose source has arrived, runs yt_harvest.finish() (the same code a
full harvester runs) and appends the finished row to manifest_processed.jsonl. Rows the Pi had already
processed itself (before it went download-only) are passed through as they are. Re-running is safe: a video
already in manifest_processed.jsonl is skipped. One bad file is logged and left for the next run.
"""
import fcntl
import json
import os
import sys
from pathlib import Path

import yt_harvest

BITRATE, MIN_DEVANAGARI, TIMEOUT = "24k", 0.5, 2400


def main() -> int:
    inbox = Path(sys.argv[1]).resolve()
    lock = open(inbox / ".process.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return 0  # previous run still going
    raw, out = inbox / "raw", inbox / "audio16k"
    out.mkdir(exist_ok=True)
    done_path = inbox / "manifest_processed.jsonl"
    rejected_path = inbox / "manifest_rejected.jsonl"  # no ne-orig after the Devanagari check: not saved
    done = set()
    for p in (done_path, rejected_path):
        if p.exists():
            for line in p.open(encoding="utf-8"):
                try:
                    done.add(json.loads(line)["id"])
                except (json.JSONDecodeError, KeyError):
                    continue
    manifest = inbox / "manifest_0of1.jsonl"
    if not manifest.exists():
        print("process_inbox: no manifest yet")
        return 0
    n_ok = n_wait = n_err = n_rej = 0
    with done_path.open("a", encoding="utf-8") as fh:
        for line in manifest.open(encoding="utf-8"):
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            vid = row["id"]
            if vid in done:
                continue
            if row.get("stage") != "raw":  # processed on the Pi before the switch: audio arrives as-is
                if not (inbox / row["audio"]).exists():
                    n_wait += 1
                    continue
                result = row
            else:
                src = inbox / row["raw"]
                if not src.exists() or any(not (raw / s).exists() for s in row.get("subs", [])):
                    n_wait += 1  # still in transit from the Pi
                    continue
                try:
                    dst, seconds, subs, src_bytes = yt_harvest.finish(vid, src, raw, out, BITRATE, MIN_DEVANAGARI,
                                                                      False, TIMEOUT)
                except (yt_harvest.HarvestError, OSError) as exc:
                    print(f"process_inbox: {vid} failed: {exc}")
                    n_err += 1
                    continue
                if not yt_harvest.has_ne_orig(subs):
                    # project rule: no genuine ne-orig caption, no save
                    yt_harvest.drop_video_files(vid, raw, out)
                    with rejected_path.open("a", encoding="utf-8") as rf:
                        rf.write(json.dumps({"id": vid, "reason": "no ne-orig captions"}) + "\n")
                    done.add(vid)
                    n_rej += 1
                    continue
                result = {k: v for k, v in row.items() if k not in ("stage", "raw")}
                result.update(audio=str(dst.relative_to(inbox)), duration=round(seconds, 3), subs=subs,
                              src_bytes=src_bytes, opus_bytes=dst.stat().st_size, sample_rate=yt_harvest.SR,
                              channels=1, codec="opus", bitrate=BITRATE, processed_on=os.uname().nodename)
            fh.write(json.dumps(result, ensure_ascii=False) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
            done.add(vid)
            n_ok += 1
    print(f"process_inbox: processed {n_ok}, rejected (no ne-orig) {n_rej}, waiting for {n_wait}, failed {n_err}")
    return 1 if n_err else 0


if __name__ == "__main__":
    sys.exit(main())
