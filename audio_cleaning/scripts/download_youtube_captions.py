#!/usr/bin/env python3
"""Download native Nepali subtitle/caption files for bronze YouTube rows."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def iter_rows(path: Path):
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                yield json.loads(line)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest")
    parser.add_argument("--out-dir", default=str(ROOT / "raw" / "captions"))
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--sub-format", default="json3/vtt/best")
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = [row for row in iter_rows(Path(args.manifest)) if row.get("has_nepali_caption")]
    if args.limit:
        rows = rows[: args.limit]

    ok = 0
    fail = 0
    for row in rows:
        video_id = row["video_id"]
        dest_template = str(out_dir / "%(id)s.%(ext)s")
        cmd = [
            "yt-dlp",
            "--skip-download",
            "--write-auto-subs",
            "--write-subs",
            "--sub-langs",
            "ne",
            "--sub-format",
            args.sub_format,
            "--no-playlist",
            "-o",
            dest_template,
            row.get("source_url") or f"https://www.youtube.com/watch?v={video_id}",
        ]
        result = subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if result.returncode == 0:
            ok += 1
        else:
            fail += 1
            print(f"FAIL {video_id}: {result.stderr.strip()}")
    print(f"caption downloads ok={ok} fail={fail} out_dir={out_dir}")
    return 1 if fail else 0


if __name__ == "__main__":
    raise SystemExit(main())
