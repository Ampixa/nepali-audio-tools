"""Stage 1: pull the raw drops (and the v6 index) from Hugging Face, pinned to a revision."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pyarrow.parquet as pq
from huggingface_hub import HfApi, snapshot_download

from .common import DATASETS, V6_FILES, V6_REPO, Layout, get_hf_token, write_json

LOG = logging.getLogger("qpipe.download")


def _pinned_revision(api: HfApi, repo: str, pin_file: Path, refresh: bool) -> str:
    if pin_file.exists() and not refresh:
        rev = pin_file.read_text().strip()
        LOG.info("%s: reusing pinned revision %s", repo, rev[:12])
        return rev
    info = api.dataset_info(repo)
    if not info.sha:
        raise RuntimeError(f"{repo}: dataset_info returned no sha")
    pin_file.parent.mkdir(parents=True, exist_ok=True)
    pin_file.write_text(info.sha + "\n")
    LOG.info("%s: pinned revision %s (%s)", repo, info.sha[:12], info.last_modified)
    return info.sha


def _verify_parquets(root: Path, expected: dict[str, int]) -> list[dict]:
    rows = []
    for rel, size in sorted(expected.items()):
        p = root / rel
        if not p.exists():
            raise FileNotFoundError(f"expected {p} after snapshot_download")
        actual = p.stat().st_size
        if size and actual != size:
            raise RuntimeError(f"{p}: size {actual} != HF size {size}; re-run download")
        meta = pq.ParquetFile(p).metadata  # raises if the footer is corrupt
        rows.append({"path": rel, "bytes": actual, "rows": meta.num_rows,
                     "row_groups": meta.num_row_groups})
    return rows


def download_dataset(layout: Layout, key: str, shard_glob: str | None, refresh: bool,
                     max_workers: int) -> dict:
    spec = DATASETS[key]
    token = get_hf_token()
    api = HfApi(token=token)
    dest = layout.raw_dataset(key)
    rev = _pinned_revision(api, spec["repo"], dest / "REVISION", refresh)
    patterns = [shard_glob] if shard_glob else ["data/**/*.parquet", "data/*.parquet"]
    patterns += ["*.json", "README.md"]
    LOG.info("%s: snapshot_download %s@%s patterns=%s -> %s", key, spec["repo"], rev[:12],
             patterns, dest)
    snapshot_download(repo_id=spec["repo"], repo_type="dataset", revision=rev,
                      local_dir=str(dest), allow_patterns=patterns, max_workers=max_workers,
                      token=token)
    info = api.dataset_info(spec["repo"], revision=rev, files_metadata=True)
    expected = {}
    for s in info.siblings:
        if not s.rfilename.endswith(".parquet"):
            continue
        if shard_glob and not Path(s.rfilename).match(shard_glob):
            continue
        expected[s.rfilename] = int(s.size or 0)
    verified = _verify_parquets(dest, expected)
    manifest = {"dataset": key, "repo": spec["repo"], "revision": rev,
                "shard_glob": shard_glob, "shards": verified,
                "total_rows": sum(r["rows"] for r in verified),
                "total_bytes": sum(r["bytes"] for r in verified)}
    write_json(dest / "download_manifest.json", manifest)
    LOG.info("%s: %d shards, %d rows, %.1f GB verified", key, len(verified),
             manifest["total_rows"], manifest["total_bytes"] / 1e9)
    return manifest


def download_v6(layout: Layout, refresh: bool) -> dict:
    token = get_hf_token()
    api = HfApi(token=token)
    dest = layout.raw / "v6"
    rev = _pinned_revision(api, V6_REPO, dest / "REVISION", refresh)
    snapshot_download(repo_id=V6_REPO, repo_type="dataset", revision=rev, local_dir=str(dest),
                      allow_patterns=list(V6_FILES) + ["README.md"], token=token)
    out = {}
    for rel in V6_FILES:
        p = dest / rel
        if not p.exists():
            raise FileNotFoundError(f"{p} missing after download")
        out[rel] = pq.ParquetFile(p).metadata.num_rows
    LOG.info("v6 index: %s", json.dumps(out))
    return {"repo": V6_REPO, "revision": rev, "rows": out}


def run(layout: Layout, keys: list[str], shard_glob: str | None = None, refresh: bool = False,
        max_workers: int = 8, with_v6: bool = True) -> None:
    layout.ensure()
    for key in keys:
        download_dataset(layout, key, shard_glob, refresh, max_workers)
    if with_v6:
        download_v6(layout, refresh)
