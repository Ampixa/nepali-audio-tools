#!/usr/bin/env python3
"""Pin Hugging Face parquet materialization to repository and conversion refs."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

from huggingface_hub import HfApi


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def iso(value: Any) -> str | None:
    if value is None:
        return None
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def read_materialized_shards(paths: list[Path]) -> tuple[dict[str, dict[str, Any]], list[str]]:
    shards: dict[str, dict[str, Any]] = {}
    conflicts: list[str] = []
    for path in paths:
        summary = json.loads(path.read_text(encoding="utf-8"))
        if summary.get("status") != "ok":
            continue
        split = str(summary.get("split") or "")
        retrieved_at = summary.get("generated_at_remote") or summary.get("generated_at")
        for row in summary.get("shard_rows") or []:
            filename = str(row.get("filename") or "")
            if not split or not filename:
                continue
            key = f"{split}/{filename}"
            value = {
                "split": split,
                "filename": filename,
                "size": int(row.get("size") or 0),
                "rows_written": int(row.get("rows_written") or 0),
                "retrieved_at": retrieved_at,
                "summary": str(path),
            }
            prior = shards.get(key)
            if prior and (prior["size"], prior["rows_written"]) != (
                value["size"],
                value["rows_written"],
            ):
                conflicts.append(key)
                continue
            shards[key] = value
    return shards, sorted(set(conflicts))


def compare_shards(
    current: dict[str, dict[str, Any]], observed: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    current_keys = set(current)
    observed_keys = set(observed)
    shared = current_keys & observed_keys
    size_mismatches = sorted(
        key for key in shared if int(current[key]["size"]) != int(observed[key]["size"])
    )
    return {
        "current_shards": len(current),
        "observed_shards": len(observed),
        "matching_shards": len(shared) - len(size_mismatches),
        "size_mismatch_shards": len(size_mismatches),
        "size_mismatch_samples": size_mismatches[:20],
        "current_shards_not_materialized": len(current_keys - observed_keys),
        "current_shards_not_materialized_samples": sorted(current_keys - observed_keys)[:20],
        "materialized_shards_not_current": len(observed_keys - current_keys),
        "materialized_shards_not_current_samples": sorted(observed_keys - current_keys)[:20],
    }


def audit(
    repo_id: str,
    config: str,
    split: str,
    materialization_summaries: list[Path],
    package_manifest: Path,
) -> dict[str, Any]:
    api = HfApi()
    info = api.dataset_info(repo_id)
    tree = list(
        api.list_repo_tree(
            repo_id,
            path_in_repo=config,
            recursive=True,
            expand=True,
            revision="refs/convert/parquet",
            repo_type="dataset",
        )
    )
    prefix = f"{config}/{split}/"
    current: dict[str, dict[str, Any]] = {}
    conversion_commits: Counter[str] = Counter()
    conversion_dates: Counter[str] = Counter()
    for item in tree:
        last_commit = getattr(item, "last_commit", None)
        commit = str(getattr(last_commit, "oid", "") or "")
        date = iso(getattr(last_commit, "date", None)) or ""
        if commit:
            conversion_commits[commit] += 1
        if date:
            conversion_dates[date] += 1
        path = str(getattr(item, "path", "") or "")
        size = getattr(item, "size", None)
        if not path.startswith(prefix) or size is None:
            continue
        filename = path.removeprefix(f"{config}/")
        current[filename] = {
            "size": int(size),
            "blob_id": str(getattr(item, "blob_id", "") or ""),
            "last_commit": commit,
            "last_commit_at": date,
        }

    observed, conflicts = read_materialized_shards(materialization_summaries)
    observed = {key: value for key, value in observed.items() if key.startswith(f"{split}/")}
    comparison = compare_shards(current, observed)
    retrieved_values = sorted(
        str(row["retrieved_at"]) for row in observed.values() if row.get("retrieved_at")
    )
    unique_conversion_commits = sorted(conversion_commits)
    package_sha = sha256_file(package_manifest)
    verified = (
        len(unique_conversion_commits) == 1
        and not conflicts
        and comparison["current_shards"] > 0
        and comparison["current_shards"] == comparison["matching_shards"]
        and comparison["observed_shards"] == comparison["matching_shards"]
        and comparison["size_mismatch_shards"] == 0
    )
    parquet_revision = unique_conversion_commits[0] if len(unique_conversion_commits) == 1 else None
    return {
        "status": "verified" if verified else "blocked",
        "repo_id": repo_id,
        "config": config,
        "split": split,
        "main_revision": str(info.sha),
        "main_last_modified": iso(info.last_modified),
        "license_tags": sorted(tag for tag in info.tags if tag.startswith("license:")),
        "parquet_revision": parquet_revision,
        "parquet_revision_dates": dict(sorted(conversion_dates.items())),
        "parquet_tree_items": len(tree),
        "parquet_tree_commits": dict(sorted(conversion_commits.items())),
        "materialization_summary_count": len(materialization_summaries),
        "materialization_conflicts": conflicts,
        "retrieved_at_min": retrieved_values[0] if retrieved_values else None,
        "retrieved_at_max": retrieved_values[-1] if retrieved_values else None,
        "comparison": comparison,
        "package_manifest": str(package_manifest),
        "package_manifest_sha256": package_sha,
        "source_manifest_revision": (
            f"hf_main:{info.sha};hf_parquet:{parquet_revision};package_sha256:{package_sha}"
            if verified
            else None
        ),
        "test_split_status": "not_covered_by_train_materialization_proof",
        "counting_rule": "Revision and shard-size identity prove lineage, not quality or acceptance.",
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--split", default="train")
    parser.add_argument("--materialization-summary", type=Path, nargs="+", required=True)
    parser.add_argument("--package-manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    summary = audit(
        args.repo_id,
        args.config,
        args.split,
        args.materialization_summary,
        args.package_manifest,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if summary["status"] == "verified" else 1


if __name__ == "__main__":
    raise SystemExit(main())
