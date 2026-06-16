#!/usr/bin/env python3
"""Sum an AI4Bharat Nepali duration column from converted Parquet shards."""

from __future__ import annotations

import argparse
import csv
import json
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any

import fsspec
import pyarrow.parquet as pq
from huggingface_hub import HfApi, HfFileSystem


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_OUT_JSON = CATALOG / "ai4bharat_indicvoices_r_nepali_duration_20260613.json"
DEFAULT_OUT_TSV = CATALOG / "ai4bharat_indicvoices_r_nepali_duration_20260613.tsv"
DEFAULT_DATASET = "ai4bharat/indicvoices_r"
DEFAULT_CONFIG = "Nepali"
DEFAULT_DURATION_COLUMN = "duration"


def hf_token(path: Path) -> str | None:
    if not path.exists():
        return None
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("HF_TOKEN="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return None


def dataset_server_json(endpoint: str, params: dict[str, str], token: str | None) -> dict[str, Any]:
    url = "https://datasets-server.huggingface.co/" + endpoint + "?" + urllib.parse.urlencode(params)
    headers = {"User-Agent": "clean-audio-duration-audit/1.0"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read().decode("utf-8"))


def repo_file_shards(dataset: str, config: str, token: str | None) -> list[dict[str, Any]]:
    api = HfApi(token=token)
    info = api.dataset_info(dataset, files_metadata=True)
    prefix = config.rstrip("/") + "/"
    shards: list[dict[str, Any]] = []
    for sibling in info.siblings or []:
        filename = sibling.rfilename
        if not filename.startswith(prefix) or not filename.endswith(".parquet"):
            continue
        stem = Path(filename).name
        split = stem.split("-", 1)[0]
        shards.append(
            {
                "split": split,
                "filename": filename,
                "hf_fs_path": f"datasets/{dataset}/{filename}",
                "size": getattr(sibling, "size", 0) or 0,
            }
        )
    return sorted(shards, key=lambda row: (row["split"] != "test", row["split"], row["filename"]))


def probe_repo_file_access(shards: list[dict[str, Any]], token: str | None, duration_column: str) -> dict[str, Any]:
    if not shards:
        return {"status": "no_repo_file_shards", "error": "No matching Parquet files found in repo listing."}
    fs = HfFileSystem(token=token)
    sample = shards[0]
    try:
        with fs.open(sample["hf_fs_path"], "rb") as f:
            parquet = pq.ParquetFile(f)
            schema_names = parquet.schema.names
            if duration_column not in schema_names:
                return {
                    "status": "duration_column_missing",
                    "sample_file": sample["filename"],
                    "schema_names": schema_names,
                    "error": f"{duration_column!r} not present in sample shard schema.",
                }
        return {"status": "ok", "sample_file": sample["filename"]}
    except Exception as exc:
        return {
            "status": "access_error",
            "sample_file": sample["filename"],
            "error": f"{type(exc).__name__}: {str(exc)[:500]}",
        }


def shard_duration(row: dict[str, Any], headers: dict[str, str], duration_column: str) -> dict[str, Any]:
    start = time.time()
    fs = fsspec.filesystem("https", headers=headers)
    try:
        with fs.open(row["url"], "rb", block_size=2**20) as f:
            parquet = pq.ParquetFile(f)
            table = parquet.read(columns=[duration_column])
            values = table.column(duration_column).to_pylist()
        seconds = sum(float(value) for value in values if value is not None)
        return {
            "split": row["split"],
            "filename": row["filename"],
            "size": row.get("size", 0),
            "rows": len(values),
            "duration_seconds": round(seconds, 6),
            "duration_hours": round(seconds / 3600.0, 6),
            "status": "ok",
            "elapsed_sec": round(time.time() - start, 3),
            "error": "",
        }
    except Exception as exc:
        return {
            "split": row["split"],
            "filename": row["filename"],
            "size": row.get("size", 0),
            "rows": 0,
            "duration_seconds": 0.0,
            "duration_hours": 0.0,
            "status": "error",
            "elapsed_sec": round(time.time() - start, 3),
            "error": f"{type(exc).__name__}: {str(exc)[:300]}",
        }


def hf_fs_shard_duration(row: dict[str, Any], fs: HfFileSystem, duration_column: str) -> dict[str, Any]:
    start = time.time()
    try:
        with fs.open(row["hf_fs_path"], "rb") as f:
            parquet = pq.ParquetFile(f)
            table = parquet.read(columns=[duration_column])
            values = table.column(duration_column).to_pylist()
        seconds = sum(float(value) for value in values if value is not None)
        return {
            "split": row["split"],
            "filename": row["filename"],
            "size": row.get("size", 0),
            "rows": len(values),
            "duration_seconds": round(seconds, 6),
            "duration_hours": round(seconds / 3600.0, 6),
            "status": "ok",
            "elapsed_sec": round(time.time() - start, 3),
            "error": "",
        }
    except Exception as exc:
        return {
            "split": row["split"],
            "filename": row["filename"],
            "size": row.get("size", 0),
            "rows": 0,
            "duration_seconds": 0.0,
            "duration_hours": 0.0,
            "status": "error",
            "elapsed_sec": round(time.time() - start, 3),
            "error": f"{type(exc).__name__}: {str(exc)[:300]}",
        }


def write_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = ["split", "filename", "size", "rows", "duration_seconds", "duration_hours", "status", "elapsed_sec", "error"]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--token-file", type=Path, default=Path("~/.fmw").expanduser())
    parser.add_argument("--dataset", default=DEFAULT_DATASET)
    parser.add_argument("--config", default=DEFAULT_CONFIG)
    parser.add_argument("--duration-column", default=DEFAULT_DURATION_COLUMN)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    token = hf_token(args.token_file)
    headers = {"User-Agent": "clean-audio-duration-audit/1.0"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    parquet_error: str | None = None
    try:
        parquet = dataset_server_json("parquet", {"dataset": args.dataset, "config": args.config}, token)
    except Exception as exc:
        parquet_error = f"{type(exc).__name__}: {str(exc)[:300]}"
        try:
            shards = repo_file_shards(args.dataset, args.config, token)
            access_probe = probe_repo_file_access(shards, token, args.duration_column)
        except Exception as repo_exc:
            shards = []
            access_probe = {
                "status": "repo_listing_error",
                "error": f"{type(repo_exc).__name__}: {str(repo_exc)[:500]}",
            }
        if access_probe.get("status") != "ok":
            rows = [
                {
                    "split": shard["split"],
                    "filename": shard["filename"],
                    "size": shard.get("size", 0),
                    "rows": 0,
                    "duration_seconds": 0.0,
                    "duration_hours": 0.0,
                    "status": "access_required" if access_probe.get("status") == "access_error" else "not_read",
                    "elapsed_sec": 0.0,
                    "error": access_probe.get("error", ""),
                }
                for shard in shards
            ]
            status = "gated_access_required" if access_probe.get("status") == "access_error" else "repo_file_fallback_blocked"
            summary = {
                "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                "dataset": args.dataset,
                "config": args.config,
                "duration_column": args.duration_column,
                "method": f"HF datasets-server parquet endpoint failed, then repo file listing found matching Parquet shards but duration column reading could not proceed.",
                "status": status,
                "workers": args.workers,
                "shards": len(rows),
                "ok_shards": 0,
                "error_shards": len(rows),
                "rows": 0,
                "duration_seconds": 0.0,
                "duration_hours": 0.0,
                "split_totals": {},
                "repo_file_bytes": sum(int(row.get("size") or 0) for row in rows),
                "errors": [
                    {"stage": "dataset_server_parquet", "error": parquet_error},
                    {"stage": "repo_file_access_probe", **access_probe},
                ],
                "shard_rows_tsv": str(args.out_tsv),
                "counted_clean_hours": 0.0,
                "counting_rule": "Exact metadata duration is still 0 counted clean hours until gated access/license, dedupe, random listening, and final packaging pass.",
            }
            args.out_json.parent.mkdir(parents=True, exist_ok=True)
            args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            write_tsv(args.out_tsv, rows)
            print(json.dumps(summary, ensure_ascii=False, indent=2))
            return
        rows = []
        fs = HfFileSystem(token=token)
        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as executor:
            futures = [executor.submit(hf_fs_shard_duration, shard, fs, args.duration_column) for shard in shards]
            for future in as_completed(futures):
                rows.append(future.result())
    else:
        shards = [
            {
                "split": item["split"],
                "filename": item["filename"],
                "url": item["url"],
                "size": item.get("size", 0),
            }
            for item in parquet.get("parquet_files", [])
            if item.get("config") == args.config and item.get("url")
        ]
        rows = []
        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as executor:
            futures = [executor.submit(shard_duration, shard, headers, args.duration_column) for shard in shards]
            for future in as_completed(futures):
                rows.append(future.result())
    rows.sort(key=lambda row: (row["split"] != "test", row["split"], row["filename"]))

    ok_rows = [row for row in rows if row["status"] == "ok"]
    error_rows = [row for row in rows if row["status"] != "ok"]
    split_totals: dict[str, dict[str, Any]] = {}
    for split in sorted({row["split"] for row in rows}):
        split_items = [row for row in ok_rows if row["split"] == split]
        split_totals[split] = {
            "shards": len([row for row in rows if row["split"] == split]),
            "ok_shards": len(split_items),
            "rows": sum(int(row["rows"]) for row in split_items),
            "duration_seconds": round(sum(float(row["duration_seconds"]) for row in split_items), 6),
            "duration_hours": round(sum(float(row["duration_hours"]) for row in split_items), 6),
        }

    total_seconds = sum(float(row["duration_seconds"]) for row in ok_rows)
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "dataset": args.dataset,
        "config": args.config,
        "duration_column": args.duration_column,
        "method": f"Read only the {args.duration_column!r} column from HF dataset-server converted Parquet shard URLs via fsspec/pyarrow; audio column was not decoded.",
        "status": "ok" if not error_rows else "partial",
        "workers": args.workers,
        "shards": len(rows),
        "ok_shards": len(ok_rows),
        "error_shards": len(error_rows),
        "rows": sum(int(row["rows"]) for row in ok_rows),
        "duration_seconds": round(total_seconds, 6),
        "duration_hours": round(total_seconds / 3600.0, 6),
        "split_totals": split_totals,
        "errors": error_rows,
        "shard_rows_tsv": str(args.out_tsv),
        "counted_clean_hours": 0.0,
        "counting_rule": "Exact metadata duration is still 0 counted clean hours until gated access/license, dedupe, random listening, and final packaging pass.",
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, rows)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
