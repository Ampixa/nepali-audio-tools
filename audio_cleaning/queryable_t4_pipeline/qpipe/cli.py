"""Command line entry point: python -m qpipe.cli <stage> [options]."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from . import stage_audit, stage_build, stage_download, stage_enrich, stage_fold, stage_speakers
from .common import DATASETS, Layout, gpu_count, setup_logging
from .tracking import Tracker

LOG = logging.getLogger("qpipe.cli")


def _keys(value: str) -> list[str]:
    keys = [k.strip() for k in value.split(",") if k.strip()]
    bad = [k for k in keys if k not in DATASETS]
    if bad:
        raise argparse.ArgumentTypeError(f"unknown dataset(s) {bad}; known: {sorted(DATASETS)}")
    return keys


def _publish_repos(values: list[str] | None) -> dict[str, str]:
    out = {}
    for v in values or []:
        if "=" not in v:
            raise argparse.ArgumentTypeError(f"--publish-repo expects key=repo, got {v!r}")
        k, repo = v.split("=", 1)
        if k not in DATASETS:
            raise argparse.ArgumentTypeError(f"unknown dataset {k!r}")
        out[k] = repo
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="qpipe", description=__doc__)
    ap.add_argument("--work", type=Path, required=True, help="work directory (needs ~1.3x the raw download free)")
    ap.add_argument("--datasets", type=_keys, default=list(DATASETS), help="comma list, default all")
    ap.add_argument("--log-level", default="INFO")
    sub = ap.add_subparsers(dest="stage", required=True)

    d = sub.add_parser("download", help="pull raw drops + v6 index from HF (pinned revision)")
    d.add_argument("--shard-glob", help="only shards matching this glob, e.g. 'data/shard-00000.parquet' (smoke test)")
    d.add_argument("--refresh", action="store_true", help="re-resolve the HF revision instead of the pinned one")
    d.add_argument("--max-workers", type=int, default=8)
    d.add_argument("--no-v6", action="store_true")

    a = sub.add_parser("audit", help="metadata-only audit + overlap report")
    a.add_argument("--skip-plus500", action="store_true")

    e = sub.add_parser("enrich", help="GPU enrichment worker (run one per GPU)")
    e.add_argument("--device", default="cuda")
    e.add_argument("--worker-index", type=int, default=0)
    e.add_argument("--num-workers", type=int, default=1)
    e.add_argument("--batch-size", type=int, default=32)
    e.add_argument("--cpu-workers", type=int, default=4)
    e.add_argument("--limit-rows", type=int, default=0, help="smoke test: rows per shard")
    e.add_argument("--max-shards", type=int, default=0, help="smoke test: shards per worker")

    s = sub.add_parser("speakers", help="cluster ECAPA embeddings, gender vote")
    s.add_argument("--within-thresh", type=float, default=0.45)
    s.add_argument("--cross-thresh", type=float, default=0.30)

    b = sub.add_parser("build", help="write canonical shards + metadata parquet, optionally upload")
    b.add_argument("--upload", action="store_true")
    b.add_argument("--keep-local", action="store_true", help="keep shards after upload")
    b.add_argument("--batch-size", type=int, default=256)
    b.add_argument("--publish-repo", action="append", help="key=namespace/name (repeatable)")

    f = sub.add_parser("fold", help="fold new metadata into a v7 candidate of the unified index")
    f.add_argument("--overlap-policy", choices=["exclude", "keep"], default="exclude")
    f.add_argument("--no-plus500", action="store_true")
    f.add_argument("--publish-repo", action="append")

    args = ap.parse_args(argv)
    layout = Layout(args.work.resolve())
    layout.ensure()
    setup_logging(layout.logs / f"{args.stage}.log", getattr(logging, args.log_level.upper()))
    LOG.info("stage=%s work=%s datasets=%s gpus=%d", args.stage, layout.work, args.datasets, gpu_count())
    suffix = f"w{args.worker_index}of{args.num_workers}" if args.stage == "enrich" else ""
    tracker = Tracker(args.stage, layout.work, {k: v for k, v in vars(args).items() if k != "stage"}, suffix)
    try:
        if args.stage == "download":
            stage_download.run(layout, args.datasets, args.shard_glob, args.refresh, args.max_workers, not args.no_v6)
        elif args.stage == "audit":
            report = stage_audit.run(layout, args.datasets, args.skip_plus500)
            tracker.summary(report)
            tracker.artifact_file(layout.audit / "audit.json", "audit")
        elif args.stage == "enrich":
            stage_enrich.run(layout, args.datasets, args.device, args.worker_index, args.num_workers,
                             args.batch_size, args.limit_rows, args.cpu_workers, args.max_shards, tracker)
        elif args.stage == "speakers":
            tracker.summary(stage_speakers.run(layout, args.datasets, args.within_thresh, args.cross_thresh))
            tracker.artifact_file(layout.speakers / "summary.json", "speakers-summary")
        elif args.stage == "build":
            tracker.summary(stage_build.run(layout, args.datasets, args.upload, args.keep_local, args.batch_size,
                                            _publish_repos(args.publish_repo)))
            tracker.artifact_file(layout.out / "build_summary.json", "build-summary")
        elif args.stage == "fold":
            tracker.summary(stage_fold.run(layout, args.datasets, args.overlap_policy, not args.no_plus500,
                                           _publish_repos(args.publish_repo)))
            tracker.artifact_file(layout.fold / "summary.json", "fold-summary")
    except Exception:
        LOG.exception("stage %s failed", args.stage)
        tracker.finish(ok=False)
        return 1
    tracker.finish(ok=True)
    LOG.info("stage %s finished", args.stage)
    return 0


if __name__ == "__main__":
    sys.exit(main())
