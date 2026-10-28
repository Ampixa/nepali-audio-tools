#!/usr/bin/env python3
"""Pack a harvest run's ne-orig videos into ~1 GB WebDataset-style tar shards for staging on Hugging Face.

usage:  pack_stage.py RUN_DIR MANIFEST HOST OUT_DIR [--shard-gb 1.0] [--tag d1011] [--skip-index IDX.jsonl ...]

Deltas: --skip-index leaves out every video listed in earlier index files (so nothing is staged twice) and
--tag names this batch's shards/index <host>-<tag>-NNNNN.tar / <host>-<tag>.jsonl beside the earlier ones.

For every manifest row with a genuine ne-orig caption whose files exist, a shard gets three members:
  <id>.opus          16 kHz mono Opus (24 kbps) audio
  <id>.ne-orig.vtt   YouTube's native Nepali auto-caption
  <id>.json          the manifest row + host + sha256 of both files
OUT_DIR gets <host>-NNNNN.tar shards and <host>.jsonl (one index row per video, with the shard it is in).
Rows without ne-orig, rows whose files are missing, and duplicate ids are skipped and counted.
Shards are written as .part and renamed when complete; a re-run rewrites everything from the manifest.
Standard library only (Python 3.9+).
"""
import argparse
import hashlib
import io
import json
import os
import sys
import tarfile
from pathlib import Path


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir", type=Path)
    ap.add_argument("manifest", type=Path)
    ap.add_argument("host")
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--shard-gb", type=float, default=1.0)
    ap.add_argument("--tag", default="", help="batch name for delta packs, e.g. d1011")
    ap.add_argument("--skip-index", type=Path, nargs="*", default=[], help="index files of earlier packs")
    a = ap.parse_args()
    a.out_dir.mkdir(parents=True, exist_ok=True)
    limit = int(a.shard_gb * 1e9)
    skipped = {"no ne-orig": 0, "missing file": 0, "duplicate": 0, "bad line": 0, "already staged": 0}
    rows, seen = [], set()
    already = set()
    for idx in a.skip_index:
        already |= {json.loads(line)["id"] for line in idx.open(encoding="utf-8") if line.strip()}
    stem = f"{a.host}-{a.tag}" if a.tag else a.host
    for line in a.manifest.open(encoding="utf-8", errors="replace"):
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            skipped["bad line"] += 1
            continue
        if r.get("stage") == "raw":  # download-only row: its processed form lives elsewhere
            continue
        vid = r.get("id")
        lang = r.get("lang") or "ne"  # multilingual rows carry their language; older rows are Nepali
        vtt = next((s for s in r.get("subs") or [] if str(s).endswith(f".{lang}-orig.vtt")), None)
        if not vtt:
            skipped["no ne-orig"] += 1
            continue
        if vid in seen:
            skipped["duplicate"] += 1
            continue
        if vid in already:
            skipped["already staged"] += 1
            continue
        audio, cap = a.run_dir / r["audio"], a.run_dir / "raw" / vtt
        if not (audio.is_file() and cap.is_file() and audio.stat().st_size > 0):
            skipped["missing file"] += 1
            continue
        seen.add(vid)
        rows.append((r, audio, cap, lang))

    index = (a.out_dir / f"{stem}.jsonl").open("w", encoding="utf-8")
    shard_no, tar, size, total_h = 0, None, 0, 0.0

    def close():
        if tar is not None:
            tar.close()
            part = a.out_dir / f"{stem}-{shard_no:05d}.tar.part"
            os.replace(part, part.with_suffix(""))

    for r, audio, cap, lang in rows:
        need = audio.stat().st_size + cap.stat().st_size + 4096
        if tar is None or size + need > limit:
            close()
            if tar is not None:
                shard_no += 1
            tar = tarfile.open(a.out_dir / f"{stem}-{shard_no:05d}.tar.part", "w")
            size = 0
        vid = r["id"]
        meta = {**r, "host": a.host, "opus_sha256": sha256(audio), "vtt_sha256": sha256(cap)}
        tar.add(audio, arcname=f"{vid}.opus")
        tar.add(cap, arcname=f"{vid}.{lang}-orig.vtt")
        blob = json.dumps(meta, ensure_ascii=False).encode()
        ti = tarfile.TarInfo(f"{vid}.json")
        ti.size = len(blob)
        tar.addfile(ti, io.BytesIO(blob))
        size += need
        total_h += float(r.get("duration") or 0) / 3600
        index.write(json.dumps({"id": vid, "host": a.host, "shard": f"{stem}-{shard_no:05d}.tar",
                                "duration": r.get("duration"), "channel_id": r.get("channel_id"),
                                "language": r.get("language"), "upload_date": r.get("upload_date"),
                                "fetched_utc": r.get("fetched_utc"), "opus_bytes": audio.stat().st_size,
                                "opus_sha256": meta["opus_sha256"], "vtt_sha256": meta["vtt_sha256"]},
                               ensure_ascii=False) + "\n")
    close()
    index.close()
    n_shards = shard_no + 1 if rows else 0
    print(f"{a.host}: {len(rows)} videos, {total_h:.1f} h -> {n_shards} shards in {a.out_dir} | skipped {skipped}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
