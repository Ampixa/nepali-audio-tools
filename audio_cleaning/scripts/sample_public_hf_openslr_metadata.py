#!/usr/bin/env python3
"""Download small metadata files from public HF OpenSLR-style mirrors and summarize schemas."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
from huggingface_hub import HfApi, hf_hub_download


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_OUT_DIR = CATALOG / "public_hf_openslr_metadata_samples_20260613"
TARGETS = [
    {
        "repo_id": "Aananda-giri/openSLR-Nepali",
        "files": ["metadata.csv", "openSLR-Nepali-augmented/metadata.csv"],
    },
    {
        "repo_id": "spktsagar/openslr-nepali-asr-cleaned",
        "files": ["data/utt_spk_text_clean.tsv", "data/utt_spk_text_orig.tsv"],
    },
    {
        "repo_id": "Firoj112/nepali-asr-whisper",
        "files": [],
    },
]


def sample_csv(path: Path, sep: str) -> dict[str, Any]:
    rows = 0
    sample: list[dict[str, str]] = []
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter=sep)
        fieldnames = list(reader.fieldnames or [])
        for row in reader:
            rows += 1
            if len(sample) < 3:
                sample.append({key: row.get(key, "") for key in fieldnames[:12]})
    return {"rows": rows, "columns": fieldnames, "sample": sample}


def sample_parquet(path: Path) -> dict[str, Any]:
    data = pd.read_parquet(path)
    sample = data.head(3).astype(str).to_dict(orient="records")
    return {"rows": int(len(data)), "columns": list(data.columns), "sample": sample}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--include-parquet-samples", action="store_true", help="Download representative parquet shards. Can be slow/large.")
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    api = HfApi()
    rows: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    for target in TARGETS:
        repo_id = target["repo_id"]
        safe_repo = repo_id.replace("/", "__")
        repo_dir = args.out_dir / safe_repo
        repo_dir.mkdir(parents=True, exist_ok=True)
        files = api.list_repo_files(repo_id=repo_id, repo_type="dataset")
        parquet_files = [item for item in files if item.endswith(".parquet")]
        if parquet_files:
            rows.append(
                {
                    "repo_id": repo_id,
                    "file": "<parquet_shards>",
                    "local_path": "",
                    "rows": "",
                    "columns": "",
                    "sample_json": "",
                    "counted_clean_hours": 0.0,
                    "status": f"parquet_payload_not_downloaded:{len(parquet_files)}_shards",
                }
            )
        files_to_fetch = list(target["files"])
        if args.include_parquet_samples:
            files_to_fetch.extend(parquet_files[:2])
        for filename in files_to_fetch:
            try:
                local = Path(hf_hub_download(repo_id=repo_id, repo_type="dataset", filename=filename, local_dir=repo_dir))
                if filename.endswith(".tsv"):
                    sample = sample_csv(local, "\t")
                elif filename.endswith(".csv"):
                    sample = sample_csv(local, ",")
                elif filename.endswith(".parquet"):
                    sample = sample_parquet(local)
                else:
                    sample = {"rows": None, "columns": [], "sample": []}
                out_sample = repo_dir / (filename.replace("/", "__") + ".schema_sample.json")
                out_sample.write_text(json.dumps(sample, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                rows.append(
                    {
                        "repo_id": repo_id,
                        "file": filename,
                        "local_path": str(local),
                        "rows": sample["rows"],
                        "columns": ",".join(sample["columns"]),
                        "sample_json": str(out_sample),
                        "counted_clean_hours": 0.0,
                        "status": "metadata_sampled_not_counted",
                    }
                )
            except Exception as exc:  # noqa: BLE001
                errors.append({"repo_id": repo_id, "file": filename, "error": f"{type(exc).__name__}: {exc}"})

    with (args.out_dir / "metadata_summary.tsv").open("w", encoding="utf-8", newline="") as f:
        fieldnames = ["repo_id", "file", "local_path", "rows", "columns", "sample_json", "counted_clean_hours", "status"]
        writer = csv.DictWriter(f, delimiter="\t", fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "files_sampled": len(rows),
        "errors": errors,
        "rows": rows,
        "counted_clean_hours": 0.0,
        "counting_rule": "Metadata samples identify schema and approximate manifest scale only; public mirrors still count 0 clean hours until full manifest/duration/license/dedupe/listening audit.",
    }
    (args.out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
