#!/usr/bin/env python3
"""Inventory candidate YouTube channels without downloading media."""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def inventory(url: str, limit: int, timeout: int) -> dict:
    cmd = [
        "yt-dlp",
        "--flat-playlist",
        "--playlist-end",
        str(limit),
        "--dump-single-json",
        url.rstrip("/") + "/videos",
    ]
    data = json.loads(subprocess.check_output(cmd, text=True, stderr=subprocess.DEVNULL, timeout=timeout))
    entries = data.get("entries") or []
    durations = [e.get("duration") for e in entries if isinstance(e.get("duration"), (int, float))]
    return {
        "sampled_uploads": len(entries),
        "known_duration_uploads": len(durations),
        "gross_hours_first_200": round(sum(durations) / 3600.0, 2) if durations else "",
        "long_uploads_ge30m": sum(1 for d in durations if d >= 1800),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", default=str(ROOT / "sources" / "podcast_channel_candidates.tsv"))
    parser.add_argument("--output", default=str(ROOT / "sources" / "podcast_channel_inventory.tsv"))
    parser.add_argument("--limit", type=int, default=200)
    parser.add_argument("--timeout", type=int, default=60)
    args = parser.parse_args()

    with open(args.input, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))

    out_rows = []
    for row in rows:
        try:
            row.update(inventory(row["url"], args.limit, args.timeout))
        except Exception as exc:
            row.update(
                {
                    "sampled_uploads": "ERR",
                    "known_duration_uploads": "",
                    "gross_hours_first_200": "",
                    "long_uploads_ge30m": "",
                    "inventory_error": type(exc).__name__,
                }
            )
        out_rows.append(row)

    fields = [
        "name",
        "channel_id",
        "url",
        "type",
        "priority",
        "sampled_uploads",
        "known_duration_uploads",
        "gross_hours_first_200",
        "long_uploads_ge30m",
        "notes",
    ]
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    with open(args.output, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(out_rows)
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
