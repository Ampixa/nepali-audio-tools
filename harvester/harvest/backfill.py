"""Backfill the `seen_video` index from everything already in the corpus.

This is the cheapest high-value thing in the whole project. Without it, discovery
happily re-queues videos the corpus already holds, and the duplication is only caught
after download, AST, diarization, promotion and audit have all been paid for. That
already happened once: a 13-video batch turned out **69% duplicate rows**
(`audio_cleaning/README.md:265-277`), discovered at the very end of the pipeline.

With it, a duplicate costs one indexed lookup at discovery time.

Sources it understands:

- HF dataset metadata parquet (the v6 index and every `*-queryable-*` drop)
- local parquet or JSONL manifests
- a plain text file of video ids, one per line

Video ids are taken from a `video_id` column when present, otherwise parsed out of the
segment id, which the whole corpus shapes as ``yt_<11-char id>_<seq>``
(`qpipe/common.py:43`).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Iterable, Iterator

from . import db
from .common import VIDEO_ID_RE, video_id_from_segment_id

LOG = logging.getLogger("harvest.backfill")

# Every corpus that already holds Nepali YouTube audio. Anything in here must never be
# downloaded again. Repos are private; the HF token needs read access.
KNOWN_CORPORA: dict[str, dict[str, object]] = {
    "v6_index": {
        "repo": "voidash/nepali-speech-corpus-v4",
        "files": ["data/segments.parquet"],
    },
    "plus500": {
        "repo": "voidash/nepali-youtube-plus500-v1",
        "files": ["meta/segments_metadata.parquet"],
    },
    "plus2000": {
        "repo": "voidash/nepali-youtube-plus2000-queryable-v1",
        "files": ["meta/segments_metadata.parquet"],
    },
    "run3": {
        "repo": "voidash/nepali-youtube-run3-queryable-v1",
        "files": ["meta/segments_metadata.parquet"],
    },
    "chirp2": {
        "repo": "voidash/nepali-chirp2-full-v1",
        "files": ["meta/segments_metadata.parquet"],
    },
}

_ID_COLUMNS = ("video_id", "videoId", "yt_video_id")
_SEG_COLUMNS = ("id", "seg_id", "segment_id", "bronze_id", "row_id")


def ids_from_parquet(path: Path) -> Iterator[str]:
    """Pull video ids from a parquet file without loading the audio column."""
    import pyarrow.parquet as pq

    pf = pq.ParquetFile(path)
    names = set(pf.schema_arrow.names)
    id_col = next((c for c in _ID_COLUMNS if c in names), None)
    seg_col = next((c for c in _SEG_COLUMNS if c in names), None)
    if not id_col and not seg_col:
        LOG.warning("%s: no video_id or segment-id column (has %s)",
                    path.name, sorted(names)[:12])
        return
    cols = [c for c in (id_col, seg_col) if c]
    for batch in pf.iter_batches(columns=cols, batch_size=50_000):
        d = batch.to_pydict()
        if id_col:
            for v in d[id_col]:
                if v and VIDEO_ID_RE.match(str(v)):
                    yield str(v)
        if seg_col:
            for s in d[seg_col]:
                if (vid := video_id_from_segment_id(str(s or ""))):
                    yield vid


def ids_from_jsonl(path: Path) -> Iterator[str]:
    opener = __import__("gzip").open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            for c in _ID_COLUMNS:
                if (v := row.get(c)) and VIDEO_ID_RE.match(str(v)):
                    yield str(v)
                    break
            else:
                for c in _SEG_COLUMNS:
                    if (vid := video_id_from_segment_id(str(row.get(c) or ""))):
                        yield vid
                        break


def ids_from_text(path: Path) -> Iterator[str]:
    for line in path.read_text(encoding="utf-8").splitlines():
        tok = line.strip().split()[0] if line.strip() else ""
        if VIDEO_ID_RE.match(tok):
            yield tok


def ids_from_file(path: Path) -> Iterator[str]:
    suf = path.suffix.lower()
    if suf == ".parquet":
        yield from ids_from_parquet(path)
    elif suf in (".jsonl", ".json", ".gz"):
        yield from ids_from_jsonl(path)
    else:
        yield from ids_from_text(path)


def backfill_from_files(conn, paths: Iterable[Path], source: str) -> dict[str, int]:
    """Index every video id found in `paths`. Returns {scanned, new}."""
    scanned = new = 0
    batch: list[str] = []
    for path in paths:
        path = Path(path)
        if not path.exists():
            LOG.warning("skipping missing %s", path)
            continue
        for vid in ids_from_file(path):
            batch.append(vid)
            scanned += 1
            if len(batch) >= 20_000:
                new += db.mark_seen_videos(conn, batch, source)
                batch.clear()
    if batch:
        new += db.mark_seen_videos(conn, batch, source)
    LOG.info("%s: scanned %d ids, %d newly indexed", source, scanned, new)
    return {"scanned": scanned, "new": new}


def backfill_from_hf(conn, keys: Iterable[str] | None = None,
                     cache_dir: Path | None = None) -> dict[str, dict[str, int]]:
    """Download just the metadata parquet of each known corpus and index its ids."""
    from huggingface_hub import hf_hub_download

    from .common import get_hf_token

    token = get_hf_token()
    out: dict[str, dict[str, int]] = {}
    for key in (keys or KNOWN_CORPORA):
        spec = KNOWN_CORPORA.get(key)
        if not spec:
            LOG.warning("unknown corpus key %r; known: %s", key, sorted(KNOWN_CORPORA))
            continue
        local: list[Path] = []
        for fname in spec["files"]:  # type: ignore[index]
            try:
                local.append(Path(hf_hub_download(
                    repo_id=spec["repo"], filename=fname, repo_type="dataset",  # type: ignore[arg-type]
                    token=token, cache_dir=str(cache_dir) if cache_dir else None)))
            except Exception as exc:
                LOG.warning("%s/%s unavailable: %s", spec["repo"], fname, exc)
        if local:
            out[key] = backfill_from_files(conn, local, source=key)
    return out


def summary(conn) -> dict[str, object]:
    rows = conn.execute(
        "SELECT source, COUNT(*) AS n FROM seen_video GROUP BY source ORDER BY n DESC"
    ).fetchall()
    total = conn.execute("SELECT COUNT(*) AS n FROM seen_video").fetchone()["n"]
    return {"total_seen_videos": total,
            "by_source": {r["source"]: r["n"] for r in rows}}
