"""Command line: python -m harvest.cli --work $WORK <command>

Stages are separate commands rather than one monolith so each can be run, re-run and
scaled independently. Every command is resumable: re-running skips work already done,
and a command killed mid-flight leaves rows that the next run reclaims.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import socket
import sys
from pathlib import Path

from . import backfill, db, discover, download as download_mod, probe as probe_mod
from .common import Layout, setup_logging
from .config import Config

LOG = logging.getLogger("harvest.cli")


def _worker_name(suffix: str = "") -> str:
    return f"{socket.gethostname()}:{os.getpid()}{suffix}"


def _emit(obj, out_path: Path | None = None) -> None:
    text = json.dumps(obj, indent=2, ensure_ascii=False, default=str)
    print(text)
    if out_path:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text + "\n", encoding="utf-8")
        LOG.info("wrote %s", out_path)


def _open(args) -> tuple[Layout, Config, object]:
    layout = Layout(Path(args.work).resolve())
    layout.ensure()
    cfg = Config.load(args.config)
    setup_logging(layout.logs / f"{args.command}.log",
                  getattr(logging, args.log_level.upper(), logging.INFO))
    conn = db.connect(layout.db_path)
    db.init_schema(conn)
    return layout, cfg, conn


# --- commands -----------------------------------------------------------------

def cmd_init(args) -> int:
    layout, cfg, conn = _open(args)
    LOG.info("initialised %s", layout.db_path)
    _emit({"work": str(layout.work), "db": str(layout.db_path),
           "stages": list(db.STAGE_ORDER), "report": db.pipeline_report(conn)})
    return 0


def cmd_diagnose(args) -> int:
    """Phase 0: what can this box actually do against YouTube?"""
    from . import diagnose

    layout = Layout(Path(args.work).resolve())
    layout.ensure()
    setup_logging(layout.logs / "diagnose.log")
    cfg = Config.load(args.config)
    report = diagnose.run(
        video_ids=args.videos.split(",") if args.videos else None,
        concurrency=[int(c) for c in args.concurrency.split(",")],
        pot_provider_url=args.pot_provider_url or cfg.get("download.pot_provider_url"),
        proxy=args.proxy,
        skip_download=args.skip_download,
    )
    _emit(report, layout.reports / "diagnose.json")
    return 0 if not report.get("fatal") else 1


def cmd_backfill(args) -> int:
    """Index every video already in the corpus so discovery never re-queues it."""
    layout, cfg, conn = _open(args)
    out: dict = {}
    if args.files:
        out["files"] = backfill.backfill_from_files(
            conn, [Path(p) for p in args.files], source=args.source or "local")
    if args.hf:
        out["hf"] = backfill.backfill_from_hf(
            conn, keys=args.hf.split(",") if args.hf != "all" else None,
            cache_dir=layout.models)
    out["summary"] = backfill.summary(conn)
    _emit(out, layout.reports / "backfill.json")
    return 0


def cmd_discover(args) -> int:
    """Find channels and videos. Downloads nothing."""
    layout, cfg, conn = _open(args)
    api = None
    if not args.no_api:
        from .common import get_youtube_api_key
        from .youtube_api import YouTubeAPI

        if (key := get_youtube_api_key()):
            api = YouTubeAPI(key, daily_quota=args.quota)
        else:
            LOG.warning("no YOUTUBE_API_KEY; falling back to yt-dlp enumeration")

    ytdlp = None
    try:
        from .ytdlp import YtDlp

        ytdlp = YtDlp(cfg["download"], workdir=layout.work)
    except ImportError:
        LOG.warning("yt-dlp not importable; API-only discovery")

    d = discover.Discoverer(conn, cfg, api=api, ytdlp=ytdlp)

    seeds = [Path(p) for p in (args.seeds or [])]
    if not seeds and not args.no_default_seeds:
        seeds = discover.default_seed_files(Path(__file__).resolve().parents[2])
    if seeds:
        d.add_seeds(seeds)

    if args.search:
        d.search_channels(cfg["discovery"]["query_grid"], per_query=args.per_query)

    enumerated = 0
    for chan in db.claim_channels(conn, _worker_name(), args.channels):
        try:
            d.enumerate_channel(chan["channel_id"], max_videos=args.max_videos)
            enumerated += 1
        except Exception as exc:
            LOG.exception("channel %s failed", chan["channel_id"])
            db.upsert_channel(conn, chan["channel_id"], status="new",
                              reject_reason=f"enumerate_error: {exc}"[:400])

    if args.expand:
        d.expand_from_descriptions()

    _emit({"channels_enumerated": enumerated, "discovery": d.report(),
           "pipeline": db.pipeline_report(conn)}, layout.reports / "discover.json")
    return 0


def cmd_probe(args) -> int:
    """Fetch per-video metadata, caption tracks and the audio-language check."""
    layout, cfg, conn = _open(args)
    stats = probe_mod.run(conn, cfg, _worker_name(), limit=args.limit, threads=args.threads)
    _emit({"probe": stats, "pipeline": db.pipeline_report(conn)},
          layout.reports / "probe.json")
    return 0


def cmd_download(args) -> int:
    """Fetch audio for probed videos."""
    layout, cfg, conn = _open(args)
    if args.forever or args.batches:
        stats = download_mod.run_forever(
            conn, layout, cfg, _worker_name(), batch=args.limit,
            max_batches=args.batches)
    else:
        stats = download_mod.run(conn, layout, cfg, _worker_name(),
                                 limit=args.limit, concurrency=args.concurrency)
    _emit({"download": stats, "pipeline": db.pipeline_report(conn)},
          layout.reports / "download.json")
    return 0


def cmd_status(args) -> int:
    layout, cfg, conn = _open(args)
    report = db.pipeline_report(conn)
    report["seen_video_sources"] = backfill.summary(conn)["by_source"]
    _emit(report, layout.reports / "status.json" if args.save else None)
    return 0


def cmd_retry(args) -> int:
    layout, cfg, conn = _open(args)
    stages = [args.stage] if args.stage else list(db.STAGE_ORDER)
    out = {s: db.retry_failed(conn, s) for s in stages}
    _emit({"requeued": {k: v for k, v in out.items() if v}})
    return 0


def cmd_reclaim(args) -> int:
    layout, cfg, conn = _open(args)
    stale = cfg.get("runtime.stale_claim_sec", 3600)
    out = {s: db.reclaim_stale(conn, s, stale) for s in db.STAGE_ORDER}
    _emit({"reclaimed": {k: v for k, v in out.items() if v}, "stale_after_sec": stale})
    return 0


# --- parser -------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="harvest", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--work", default=os.environ.get("WORK", "./work"),
                   help="work directory holding state.db and all artifacts")
    p.add_argument("--config", default=os.environ.get("HARVEST_CONFIG"),
                   help="YAML config overriding harvest/config.py defaults")
    p.add_argument("--log-level", default="INFO")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("init", help="create the work directory and state DB")
    s.set_defaults(func=cmd_init)

    s = sub.add_parser("diagnose", help="Phase 0: probe YouTube access and throughput")
    s.add_argument("--videos", help="comma-separated video ids to probe")
    s.add_argument("--concurrency", default="1,2,4",
                   help="concurrency levels to sweep (stops at the first blocked level)")
    s.add_argument("--pot-provider-url")
    s.add_argument("--proxy")
    s.add_argument("--skip-download", action="store_true",
                   help="metadata probe only; do not fetch audio")
    s.set_defaults(func=cmd_diagnose)

    s = sub.add_parser("backfill", help="index videos already in the corpus")
    s.add_argument("--files", nargs="*", help="local parquet/jsonl/txt manifests")
    s.add_argument("--source", help="label for --files rows")
    s.add_argument("--hf", help="'all' or comma-separated keys from backfill.KNOWN_CORPORA")
    s.set_defaults(func=cmd_backfill)

    s = sub.add_parser("discover", help="find channels and videos")
    s.add_argument("--seeds", nargs="*", help="channel seed TSVs")
    s.add_argument("--no-default-seeds", action="store_true")
    s.add_argument("--channels", type=int, default=25,
                   help="how many un-enumerated channels to walk this run")
    s.add_argument("--max-videos", type=int, help="cap videos per channel")
    s.add_argument("--search", action="store_true",
                   help="seed new channels from the query grid (100 API units per query)")
    s.add_argument("--per-query", type=int, default=25)
    s.add_argument("--expand", action="store_true",
                   help="harvest channel links out of video descriptions (free)")
    s.add_argument("--no-api", action="store_true", help="force the yt-dlp path")
    s.add_argument("--quota", type=int, default=10000, help="API unit budget for this run")
    s.set_defaults(func=cmd_discover)

    s = sub.add_parser("probe", help="per-video metadata, captions, audio language")
    s.add_argument("--limit", type=int, default=100)
    s.add_argument("--threads", type=int,
                   help="default: download.concurrency_per_host. Clamped to it -- probing "
                        "harder than we download from the same IP is what gets it banned.")
    s.set_defaults(func=cmd_probe)

    s = sub.add_parser("download", help="fetch audio")
    s.add_argument("--limit", type=int, default=50, help="videos per batch")
    s.add_argument("--concurrency", type=int,
                   help="override download.concurrency_per_host")
    s.add_argument("--batches", type=int, help="stop after N batches")
    s.add_argument("--forever", action="store_true",
                   help="drain the queue, sleeping when empty")
    s.set_defaults(func=cmd_download)

    s = sub.add_parser("status", help="counts and hours by stage")
    s.add_argument("--save", action="store_true")
    s.set_defaults(func=cmd_status)

    s = sub.add_parser("retry", help="requeue dead-lettered videos")
    s.add_argument("--stage", choices=list(db.STAGE_ORDER))
    s.set_defaults(func=cmd_retry)

    s = sub.add_parser("reclaim", help="return rows held by dead workers to their queues")
    s.set_defaults(func=cmd_reclaim)

    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except KeyboardInterrupt:
        LOG.warning("interrupted")
        return 130


if __name__ == "__main__":
    sys.exit(main())
