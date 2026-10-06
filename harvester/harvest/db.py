"""SQLite state store for the harvester.

Why this exists: today every YouTube step writes JSONL and TSV with no resume.
``mine_youtube_bronze_metadata.py:264`` accumulates every row in memory and truncates the
manifest at the end, so a crash loses the whole run. At ~25,000 videos that is not
survivable, and it is also why duplicate work was only discovered after download,
diarization and audit had already been paid for.

The model is one row per video advancing through a fixed stage order. A worker *claims*
rows in a single transaction, so N workers of any stage run concurrently with no
coordination beyond this file. Everything is idempotent: re-running a stage skips rows
that already advanced, and a worker that dies leaves rows that ``reclaim_stale`` returns
to the queue.

SQLite with WAL handles many readers plus one writer per stage comfortably. The whole
surface is funnelled through this module so swapping in Postgres later is a change here
and nowhere else.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import time
from pathlib import Path
from typing import Any, Iterable, Sequence

LOG = logging.getLogger("harvest.db")

SCHEMA_VERSION = 2

# The pipeline order. A video's status is "pending:<stage>" when it is ready for that
# stage, "running:<stage>" while a worker holds it, "done" once it falls off the end.
STAGE_ORDER: tuple[str, ...] = (
    "probe",        # fetch per-video metadata + caption tracks, cheap language gate
    "download",     # fetch audio
    "standardize",  # 16 kHz mono
    "diarize",      # Sortformer -> speaker turns + overlap
    "segment",      # VAD refine -> 3-30 s segments
    "gate",         # noise gating -> clean / asr / reject
    "transcribe",   # caption force-align (gold) | ASR (silver) + LID
    "enrich",       # SNR / AST / f0 / speaker embedding
    "build",        # canonical parquet shard
)
TERMINAL = "done"

PENDING = "pending:{}"
RUNNING = "running:{}"
FAILED = "failed:{}"
REJECTED = "rejected"


def first_stage() -> str:
    return STAGE_ORDER[0]


def next_status(stage: str) -> str:
    """Status a video takes after `stage` completes."""
    try:
        i = STAGE_ORDER.index(stage)
    except ValueError as exc:
        raise ValueError(f"unknown stage {stage!r}; known: {STAGE_ORDER}") from exc
    return TERMINAL if i + 1 == len(STAGE_ORDER) else PENDING.format(STAGE_ORDER[i + 1])


_DDL = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS channels (
    channel_id        TEXT PRIMARY KEY,
    name              TEXT,
    url               TEXT,
    discovered_via    TEXT,          -- seed_tsv | api_search | ytdlp_search | related | description
    discovered_at     REAL,
    priority          TEXT,          -- high | medium | low
    p_nepali          REAL,          -- language-gate score over titles/description
    lang_evidence     TEXT,          -- JSON blob from the gate, kept for audit
    n_videos_seen     INTEGER DEFAULT 0,
    total_hours_seen  REAL DEFAULT 0.0,
    last_enumerated_at REAL,
    enumeration_cursor TEXT,         -- API pageToken / yt-dlp offset, for incremental re-walks
    status            TEXT DEFAULT 'new',   -- new | enumerating | enumerated | rejected
    reject_reason     TEXT
);
CREATE INDEX IF NOT EXISTS ix_channels_status ON channels(status, p_nepali DESC);

CREATE TABLE IF NOT EXISTS videos (
    video_id          TEXT PRIMARY KEY,
    channel_id        TEXT,
    channel_name      TEXT,
    title             TEXT,
    description       TEXT,
    duration_sec      REAL,
    upload_date       TEXT,          -- YYYYMMDD
    license           TEXT,          -- youtube | creativeCommon | unknown
    availability      TEXT,
    live_status       TEXT,
    view_count        INTEGER,
    caption_tracks    TEXT,          -- JSON: {manual:[], auto_native:[], auto_translated:[]}
    has_native_ne_caption INTEGER DEFAULT 0,
    p_nepali          REAL,
    lang_source       TEXT,          -- metadata | audio_probe
    priority_score    REAL DEFAULT 0.0,
    discovered_via    TEXT,
    discovered_at     REAL,

    status            TEXT NOT NULL,
    status_at         REAL,
    worker            TEXT,
    attempts          INTEGER DEFAULT 0,
    last_error        TEXT,
    reject_reason     TEXT,

    audio_path        TEXT,
    audio_bytes       INTEGER,
    audio_sha256      TEXT,
    audio_codec       TEXT,
    caption_path      TEXT,
    n_segments        INTEGER DEFAULT 0,
    kept_hours        REAL DEFAULT 0.0,

    FOREIGN KEY (channel_id) REFERENCES channels(channel_id)
);
-- The claim query: status + priority. This index is what keeps claiming O(limit).
CREATE INDEX IF NOT EXISTS ix_videos_claim ON videos(status, priority_score DESC);
CREATE INDEX IF NOT EXISTS ix_videos_channel ON videos(channel_id);
CREATE INDEX IF NOT EXISTS ix_videos_status_at ON videos(status, status_at);

-- Pre-download dedupe. Backfilled from the v6 index and every existing HF drop, so a
-- video already in the corpus is never downloaded a second time.
CREATE TABLE IF NOT EXISTS seen_video (
    video_id   TEXT PRIMARY KEY,
    source     TEXT NOT NULL,        -- which corpus/drop it came from
    added_at   REAL
);

CREATE TABLE IF NOT EXISTS seen_audio (
    sha256     TEXT PRIMARY KEY,
    ref        TEXT NOT NULL,        -- seg_id or video_id
    kind       TEXT NOT NULL,        -- file | pcm
    added_at   REAL
);

CREATE TABLE IF NOT EXISTS seen_text (
    sha1       TEXT PRIMARY KEY,
    ref        TEXT NOT NULL,
    added_at   REAL
);

CREATE TABLE IF NOT EXISTS segments (
    seg_id            TEXT PRIMARY KEY,
    video_id          TEXT NOT NULL,
    seq               INTEGER,
    start_sec         REAL,
    end_sec           REAL,
    duration_sec      REAL,
    speaker_local     TEXT,
    speaker_global    TEXT,
    overlap_ratio     REAL,
    text              TEXT,
    text_source       TEXT,          -- caption_ne_orig | forced_aligned | asr_pseudo | asr_committee
    asr_confidence    REAL,
    lang_id           TEXT,
    lang_id_conf      REAL,
    cleanliness       TEXT,          -- clean | moderate | noisy
    tier              TEXT,          -- clean_tts | asr | bronze | reject
    reject_reason     TEXT,
    snr_proxy_db      REAL,
    dnsmos_ovrl       REAL,
    music_score       REAL,
    noise_score       REAL,
    speech_score      REAL,
    silence_ratio     REAL,
    clipping_ratio    REAL,
    pcm_sha256        TEXT,
    text_sha1         TEXT,
    dup_group_id      TEXT,
    audio_path        TEXT,
    FOREIGN KEY (video_id) REFERENCES videos(video_id)
);
CREATE INDEX IF NOT EXISTS ix_segments_video ON segments(video_id);
CREATE INDEX IF NOT EXISTS ix_segments_tier ON segments(tier);
CREATE INDEX IF NOT EXISTS ix_segments_speaker ON segments(speaker_global);

CREATE TABLE IF NOT EXISTS speakers (
    speaker_id        TEXT PRIMARY KEY,
    scope             TEXT NOT NULL,   -- video | channel | corpus
    channel_id        TEXT,
    n_segments        INTEGER DEFAULT 0,
    total_hours       REAL DEFAULT 0.0,
    gender            TEXT,
    gender_conf       REAL,
    f0_median_hz      REAL,
    who_quality       TEXT,
    centroid          BLOB,            -- float32 embedding, normalized
    centroid_dim      INTEGER,
    updated_at        REAL
);
CREATE INDEX IF NOT EXISTS ix_speakers_scope ON speakers(scope, channel_id);

-- Per-egress-IP health. Download concurrency is capped per host and a host that starts
-- returning 403/429 is cooled down rather than hammered.
CREATE TABLE IF NOT EXISTS hosts (
    host_id        TEXT PRIMARY KEY,
    kind           TEXT,            -- direct | proxy
    proxy_url      TEXT,
    ok_count       INTEGER DEFAULT 0,
    block_count    INTEGER DEFAULT 0,
    last_ok_at     REAL,
    last_block_at  REAL,
    cooldown_until REAL DEFAULT 0,
    enabled        INTEGER DEFAULT 1,
    -- Rolling one-hour budget. Bursting is what buys a bot wall: a measured run hit one
    -- after 11 unpaced videos, so throughput is capped per IP per hour rather than only
    -- by concurrency.
    window_start   REAL DEFAULT 0,
    window_count   INTEGER DEFAULT 0
);

-- Append-only audit trail. Cheap, and it is the only way to reconstruct why a video was
-- rejected three weeks later.
CREATE TABLE IF NOT EXISTS events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    at         REAL,
    video_id   TEXT,
    stage      TEXT,
    kind       TEXT,              -- claim | complete | fail | reject | note
    detail     TEXT
);
CREATE INDEX IF NOT EXISTS ix_events_video ON events(video_id, at);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""


def connect(path: Path | str, timeout: float = 60.0) -> sqlite3.Connection:
    """Open the state DB with WAL and a generous busy timeout for concurrent workers."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=timeout, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=%d" % int(timeout * 1000))
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(_DDL)
    cur = conn.execute("SELECT value FROM meta WHERE key='schema_version'")
    row = cur.fetchone()
    if row is None:
        conn.execute("INSERT INTO meta(key, value) VALUES('schema_version', ?)",
                     (str(SCHEMA_VERSION),))
    elif int(row["value"]) != SCHEMA_VERSION:
        raise RuntimeError(
            f"state.db schema version {row['value']} != expected {SCHEMA_VERSION}; "
            "migrate or start a new work directory"
        )


def _log_event(conn: sqlite3.Connection, video_id: str | None, stage: str,
               kind: str, detail: str | None = None) -> None:
    conn.execute(
        "INSERT INTO events(at, video_id, stage, kind, detail) VALUES(?,?,?,?,?)",
        (time.time(), video_id, stage, kind, detail),
    )


# --- channels -----------------------------------------------------------------

def upsert_channel(conn: sqlite3.Connection, channel_id: str, **fields: Any) -> bool:
    """Insert a channel, or fill in fields on an existing one. True if newly inserted."""
    now = time.time()
    cur = conn.execute(
        "INSERT OR IGNORE INTO channels(channel_id, discovered_at, status) VALUES(?,?,'new')",
        (channel_id, now),
    )
    inserted = cur.rowcount > 0
    if fields:
        cols = ", ".join(f"{k}=?" for k in fields)
        conn.execute(f"UPDATE channels SET {cols} WHERE channel_id=?",
                     (*fields.values(), channel_id))
    return inserted


def claim_channels(conn: sqlite3.Connection, worker: str, limit: int,
                   status: str = "new") -> list[sqlite3.Row]:
    """Atomically take up to `limit` channels for enumeration."""
    with conn:
        rows = conn.execute(
            "SELECT channel_id FROM channels WHERE status=? "
            "ORDER BY p_nepali DESC NULLS LAST, discovered_at ASC LIMIT ?",
            (status, limit),
        ).fetchall()
        ids = [r["channel_id"] for r in rows]
        if not ids:
            return []
        q = ",".join("?" * len(ids))
        conn.execute(
            f"UPDATE channels SET status='enumerating', last_enumerated_at=? "
            f"WHERE channel_id IN ({q}) AND status=?",
            (time.time(), *ids, status),
        )
        return conn.execute(
            f"SELECT * FROM channels WHERE channel_id IN ({q})", ids
        ).fetchall()


# --- videos -------------------------------------------------------------------

def add_video(conn: sqlite3.Connection, video_id: str, *, skip_seen: bool = True,
              **fields: Any) -> bool:
    """Insert a newly discovered video. Returns False if it already exists or is seen.

    `skip_seen` is the cheap pre-download dedupe: a video already present in the corpus
    never enters the queue at all. This is the check that would have avoided paying for
    download + AST + diarization + audit on a batch that turned out 69% duplicate.
    """
    if skip_seen and is_seen_video(conn, video_id):
        return False
    now = time.time()
    cur = conn.execute(
        "INSERT OR IGNORE INTO videos(video_id, status, status_at, discovered_at) "
        "VALUES(?,?,?,?)",
        (video_id, PENDING.format(first_stage()), now, now),
    )
    if cur.rowcount == 0:
        return False
    if fields:
        cols = ", ".join(f"{k}=?" for k in fields)
        conn.execute(f"UPDATE videos SET {cols} WHERE video_id=?",
                     (*fields.values(), video_id))
    return True


def add_videos(conn: sqlite3.Connection, rows: Iterable[dict[str, Any]],
               skip_seen: bool = True) -> tuple[int, int]:
    """Bulk insert. Returns (inserted, skipped)."""
    inserted = skipped = 0
    with conn:
        for row in rows:
            vid = row.pop("video_id")
            if add_video(conn, vid, skip_seen=skip_seen, **row):
                inserted += 1
            else:
                skipped += 1
    return inserted, skipped


def claim(conn: sqlite3.Connection, stage: str, worker: str, limit: int = 1,
          ) -> list[sqlite3.Row]:
    """Atomically take up to `limit` videos that are pending for `stage`.

    Highest priority_score first. The UPDATE and SELECT share one transaction, so two
    workers racing for the same row cannot both win.
    """
    if stage not in STAGE_ORDER:
        raise ValueError(f"unknown stage {stage!r}; known: {STAGE_ORDER}")
    pending, running = PENDING.format(stage), RUNNING.format(stage)
    now = time.time()
    with conn:
        rows = conn.execute(
            "SELECT video_id FROM videos WHERE status=? "
            "ORDER BY priority_score DESC, discovered_at ASC LIMIT ?",
            (pending, limit),
        ).fetchall()
        ids = [r["video_id"] for r in rows]
        if not ids:
            return []
        q = ",".join("?" * len(ids))
        conn.execute(
            f"UPDATE videos SET status=?, status_at=?, worker=?, attempts=attempts+1 "
            f"WHERE video_id IN ({q}) AND status=?",
            (running, now, worker, *ids, pending),
        )
        claimed = conn.execute(
            f"SELECT * FROM videos WHERE video_id IN ({q}) AND status=? AND worker=?",
            (*ids, running, worker),
        ).fetchall()
        for r in claimed:
            _log_event(conn, r["video_id"], stage, "claim", worker)
    return claimed


def complete(conn: sqlite3.Connection, video_id: str, stage: str, **fields: Any) -> None:
    """Advance a video past `stage`, optionally writing result columns."""
    status = next_status(stage)
    with conn:
        sets = {"status": status, "status_at": time.time(), "worker": None,
                "last_error": None, **fields}
        cols = ", ".join(f"{k}=?" for k in sets)
        conn.execute(f"UPDATE videos SET {cols} WHERE video_id=?",
                     (*sets.values(), video_id))
        _log_event(conn, video_id, stage, "complete", status)


def fail(conn: sqlite3.Connection, video_id: str, stage: str, error: str,
         max_attempts: int = 3) -> str:
    """Return a video to its queue, or dead-letter it once attempts run out.

    Nothing is ever lost: a dead-lettered row keeps its error and can be swept back with
    `retry_failed`.
    """
    with conn:
        row = conn.execute("SELECT attempts FROM videos WHERE video_id=?",
                           (video_id,)).fetchone()
        attempts = (row["attempts"] if row else 0) or 0
        if attempts >= max_attempts:
            status = FAILED.format(stage)
        else:
            status = PENDING.format(stage)
        conn.execute(
            "UPDATE videos SET status=?, status_at=?, worker=NULL, last_error=? "
            "WHERE video_id=?",
            (status, time.time(), error[:2000], video_id),
        )
        _log_event(conn, video_id, stage, "fail", f"attempt {attempts}: {error[:400]}")
    return status


def reject(conn: sqlite3.Connection, video_id: str, stage: str, reason: str) -> None:
    """Terminal, deliberate drop (not Nepali, music-only, too short, duplicate, ...)."""
    with conn:
        conn.execute(
            "UPDATE videos SET status=?, status_at=?, worker=NULL, reject_reason=? "
            "WHERE video_id=?",
            (REJECTED, time.time(), reason, video_id),
        )
        _log_event(conn, video_id, stage, "reject", reason)


def reclaim_stale(conn: sqlite3.Connection, stage: str, timeout_sec: float = 3600.0) -> int:
    """Return rows held by a dead worker to their queue. Run this at worker startup."""
    cutoff = time.time() - timeout_sec
    with conn:
        cur = conn.execute(
            "UPDATE videos SET status=?, worker=NULL WHERE status=? AND status_at < ?",
            (PENDING.format(stage), RUNNING.format(stage), cutoff),
        )
    if cur.rowcount:
        LOG.warning("reclaimed %d stale %s rows", cur.rowcount, stage)
    return cur.rowcount


def retry_failed(conn: sqlite3.Connection, stage: str, reset_attempts: bool = True) -> int:
    """Sweep dead-lettered rows for one stage back into its queue."""
    with conn:
        cur = conn.execute(
            f"UPDATE videos SET status=?, worker=NULL"
            f"{', attempts=0' if reset_attempts else ''} WHERE status=?",
            (PENDING.format(stage), FAILED.format(stage)),
        )
    return cur.rowcount


# --- dedupe indexes -----------------------------------------------------------

def is_seen_video(conn: sqlite3.Connection, video_id: str) -> bool:
    return conn.execute("SELECT 1 FROM seen_video WHERE video_id=?",
                        (video_id,)).fetchone() is not None


def mark_seen_videos(conn: sqlite3.Connection, video_ids: Iterable[str],
                     source: str) -> int:
    now = time.time()
    with conn:
        cur = conn.executemany(
            "INSERT OR IGNORE INTO seen_video(video_id, source, added_at) VALUES(?,?,?)",
            ((v, source, now) for v in video_ids),
        )
    return cur.rowcount


def claim_hash(conn: sqlite3.Connection, table: str, column: str, value: str,
               ref: str, **extra: Any) -> bool:
    """Insert a dedupe hash. True if this is the first sighting, False if duplicate.

    INSERT OR IGNORE + rowcount makes this atomic, so two workers hashing the same audio
    concurrently still agree on exactly one winner.
    """
    if table not in ("seen_audio", "seen_text"):
        raise ValueError(f"unexpected dedupe table {table!r}")
    cols = [column, "ref", "added_at", *extra]
    vals = [value, ref, time.time(), *extra.values()]
    q = ",".join("?" * len(cols))
    with conn:
        cur = conn.execute(
            f"INSERT OR IGNORE INTO {table}({','.join(cols)}) VALUES({q})", vals
        )
    return cur.rowcount > 0


# --- hosts --------------------------------------------------------------------

def upsert_host(conn: sqlite3.Connection, host_id: str, kind: str = "direct",
                proxy_url: str | None = None) -> None:
    with conn:
        conn.execute(
            "INSERT OR IGNORE INTO hosts(host_id, kind, proxy_url) VALUES(?,?,?)",
            (host_id, kind, proxy_url),
        )


def pick_host(conn: sqlite3.Connection) -> sqlite3.Row | None:
    """Least-recently-used enabled host that is not cooling down."""
    return conn.execute(
        "SELECT * FROM hosts WHERE enabled=1 AND cooldown_until < ? "
        "ORDER BY last_ok_at ASC NULLS FIRST LIMIT 1",
        (time.time(),),
    ).fetchone()


def host_budget_left(conn: sqlite3.Connection, host_id: str, per_hour: int) -> int:
    """How many more fetches this egress IP may make in the current hour.

    The rolling window resets an hour after it opened. Returning 0 means the worker
    should idle rather than spend the IP's remaining goodwill.
    """
    row = conn.execute("SELECT window_start, window_count FROM hosts WHERE host_id=?",
                       (host_id,)).fetchone()
    if row is None:
        return per_hour
    now = time.time()
    if now - (row["window_start"] or 0) >= 3600:
        return per_hour
    return max(0, per_hour - (row["window_count"] or 0))


def record_host_use(conn: sqlite3.Connection, host_id: str, n: int = 1) -> None:
    """Count fetches against the rolling hourly window, rolling it over when stale."""
    now = time.time()
    with conn:
        row = conn.execute("SELECT window_start FROM hosts WHERE host_id=?",
                           (host_id,)).fetchone()
        if row is None or now - (row["window_start"] or 0) >= 3600:
            conn.execute("UPDATE hosts SET window_start=?, window_count=? WHERE host_id=?",
                         (now, n, host_id))
        else:
            conn.execute("UPDATE hosts SET window_count=window_count+? WHERE host_id=?",
                         (n, host_id))


def record_host_result(conn: sqlite3.Connection, host_id: str, ok: bool,
                       cooldown_sec: float = 900.0) -> None:
    now = time.time()
    with conn:
        if ok:
            conn.execute(
                "UPDATE hosts SET ok_count=ok_count+1, last_ok_at=? WHERE host_id=?",
                (now, host_id),
            )
        else:
            conn.execute(
                "UPDATE hosts SET block_count=block_count+1, last_block_at=?, "
                "cooldown_until=? WHERE host_id=?",
                (now, now + cooldown_sec, host_id),
            )


# --- reporting ----------------------------------------------------------------

def status_counts(conn: sqlite3.Connection) -> dict[str, int]:
    return {r["status"]: r["n"] for r in conn.execute(
        "SELECT status, COUNT(*) AS n FROM videos GROUP BY status ORDER BY n DESC")}


def hours_by_status(conn: sqlite3.Connection) -> dict[str, float]:
    return {r["status"]: round(r["h"] or 0.0, 3) for r in conn.execute(
        "SELECT status, SUM(duration_sec)/3600.0 AS h FROM videos GROUP BY status")}


def pipeline_report(conn: sqlite3.Connection) -> dict[str, Any]:
    """One dict with everything needed to answer 'how many hours do we have'."""
    kept = conn.execute(
        "SELECT COUNT(*) AS n, SUM(duration_sec)/3600.0 AS h FROM segments "
        "WHERE tier IN ('clean_tts','asr')"
    ).fetchone()
    by_tier = {r["tier"]: {"segments": r["n"], "hours": round(r["h"] or 0.0, 3)}
               for r in conn.execute(
                   "SELECT tier, COUNT(*) AS n, SUM(duration_sec)/3600.0 AS h "
                   "FROM segments GROUP BY tier")}
    by_reject = {r["reject_reason"]: r["n"] for r in conn.execute(
        "SELECT reject_reason, COUNT(*) AS n FROM videos "
        "WHERE status='rejected' GROUP BY reject_reason ORDER BY n DESC")}
    return {
        "videos_by_status": status_counts(conn),
        "video_hours_by_status": hours_by_status(conn),
        "segments_by_tier": by_tier,
        "kept_segments": kept["n"] or 0,
        "kept_hours": round(kept["h"] or 0.0, 3),
        "video_reject_reasons": by_reject,
        "channels": conn.execute("SELECT COUNT(*) AS n FROM channels").fetchone()["n"],
        "seen_videos": conn.execute("SELECT COUNT(*) AS n FROM seen_video").fetchone()["n"],
    }
