#!/usr/bin/env python3
"""Metadata/schema preflight for the large Firoj HF Nepali ASR repo."""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
from huggingface_hub import HfApi, HfFileSystem


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_TOKEN_FILE = Path.home() / ".fmw"
DEFAULT_REPO_ID = "Firoj112/nepali-asr-whisper"
DEFAULT_OUT_JSON = CATALOG / "hf_firoj_nepali_asr_whisper_schema_preflight_20260614.json"


def read_token(path: Path) -> str:
    explicit = os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN")
    if explicit:
        return explicit.strip()
    candidates = [path, Path.home() / ".hf_token_env"]
    for candidate in candidates:
        if not candidate.exists():
            continue
        for line in candidate.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("HF_TOKEN="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
            if line and not line.startswith("#") and len(line) > 20:
                return line
    raise SystemExit(f"Could not find HF token in {path} or ~/.hf_token_env")


def parquet_files(api: HfApi, repo_id: str, token: str) -> list[dict[str, Any]]:
    info = api.dataset_info(repo_id, token=token, files_metadata=True)
    files: list[dict[str, Any]] = []
    for sibling in info.siblings or []:
        filename = sibling.rfilename
        if filename.endswith(".parquet"):
            files.append({"filename": filename, "size": int(getattr(sibling, "size", 0) or 0)})
    return sorted(files, key=lambda row: row["filename"])


def inspect_file(fs: HfFileSystem, repo_id: str, file_row: dict[str, Any]) -> dict[str, Any]:
    with fs.open(f"datasets/{repo_id}/{file_row['filename']}", "rb") as f:
        parquet = pq.ParquetFile(f)
        hf_metadata = (parquet.schema_arrow.metadata or {}).get(b"huggingface") or b""
        row_group_rows = [
            parquet.metadata.row_group(index).num_rows
            for index in range(min(parquet.metadata.num_row_groups, 10))
        ]
        return {
            "filename": file_row["filename"],
            "size": file_row["size"],
            "rows": parquet.metadata.num_rows,
            "row_groups": parquet.metadata.num_row_groups,
            "first_row_group_rows": row_group_rows,
            "schema": list(parquet.schema_arrow.names),
            "parquet_schema": str(parquet.schema),
            "hf_metadata_prefix": hf_metadata[:1200].decode("utf-8", errors="ignore"),
        }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--token-file", type=Path, default=DEFAULT_TOKEN_FILE)
    parser.add_argument("--repo-id", default=DEFAULT_REPO_ID)
    parser.add_argument("--inspect-files", type=int, default=8)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    args = parser.parse_args()

    token = read_token(args.token_file)
    api = HfApi(token=token)
    fs = HfFileSystem(token=token)
    info = api.dataset_info(args.repo_id, token=token, files_metadata=True)
    files = parquet_files(api, args.repo_id, token)
    inspected = [inspect_file(fs, args.repo_id, file_row) for file_row in files[: args.inspect_files]]
    total_rows_inspected_files = sum(row["rows"] for row in inspected)
    estimated_rows_from_inspected_mean = (
        round((total_rows_inspected_files / len(inspected)) * len(files)) if inspected else 0
    )
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "repo_id": args.repo_id,
        "token_source": str(args.token_file),
        "token_present": bool(token),
        "private": bool(getattr(info, "private", False)),
        "gated": getattr(info, "gated", ""),
        "downloads": getattr(info, "downloads", ""),
        "likes": getattr(info, "likes", ""),
        "tags": list(info.tags or []),
        "last_modified": str(getattr(info, "last_modified", "")),
        "parquet_files": len(files),
        "parquet_bytes": sum(row["size"] for row in files),
        "inspected_files": len(inspected),
        "inspected_file_rows": total_rows_inspected_files,
        "estimated_rows_from_inspected_file_mean": estimated_rows_from_inspected_mean,
        "schemas": inspected,
        "counted_clean_hours": 0.0,
        "status": "schema_preflight_not_counted",
        "counting_rule": "Firoj large HF repo remains 0 counted hours until duration/materialization, source/license review, exact dedupe, random listening, and final packaging pass.",
        "known_holes": [
            "This preflight inspects parquet metadata only; it does not decode audio or sum full duration.",
            "The repo is too large for default local full audit and should be handled as a k2-scale materialization/dedupe job if pursued.",
        ],
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
