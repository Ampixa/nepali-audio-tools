#!/usr/bin/env python3
"""Audit the private HF accepted clean ASR release marker."""

from __future__ import annotations

import argparse
import csv
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from huggingface_hub import hf_hub_download


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_LEDGER = CATALOG / "clean_audio_1000h_ledger_20260612.tsv"
DEFAULT_TOKEN_FILE = Path.home() / ".fmw"
DEFAULT_REPO_ID = "voidash/nepali-asr-staging"
DEFAULT_MARKER = "clean/releases/nepali_asr_clean_accepted_20260511.json"
DEFAULT_OUT_JSON = CATALOG / "hf_accepted_asr_release_audit_20260613.json"
DEFAULT_OUT_TSV = CATALOG / "hf_accepted_asr_release_datasets_20260613.tsv"


def hf_token(path: Path) -> str | None:
    explicit = os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN")
    if explicit:
        return explicit.strip()
    if not path.exists():
        return None
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("HF_TOKEN="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return None


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def ledger_hours(path: Path, item: str) -> float:
    for row in read_tsv(path):
        if row.get("ledger_item") == item:
            return float(row["hours"])
    raise KeyError(item)


def write_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = ["name", "tier", "rows", "hours", "hf_prefix", "review_status"]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows([{field: row.get(field, "") for field in fields} for row in rows])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--token-file", type=Path, default=DEFAULT_TOKEN_FILE)
    parser.add_argument("--repo-id", default=DEFAULT_REPO_ID)
    parser.add_argument("--marker", default=DEFAULT_MARKER)
    parser.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    local_marker = Path(
        hf_hub_download(
            repo_id=args.repo_id,
            repo_type="dataset",
            filename=args.marker,
            token=hf_token(args.token_file),
        )
    )
    release = json.loads(local_marker.read_text(encoding="utf-8"))
    datasets = list(release.get("datasets") or [])
    marker_total = round(float(release.get("total_hours") or 0.0), 6)
    component_sum = round(sum(float(row.get("hours") or 0.0) for row in datasets), 6)
    ledger_total = round(ledger_hours(args.ledger, "hf_asr_accepted_base"), 6)
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "repo_id": args.repo_id,
        "marker_path_in_repo": args.marker,
        "local_cache_marker": str(local_marker),
        "release_id": release.get("release_id", ""),
        "created_date": release.get("created_date", ""),
        "status": release.get("status", ""),
        "marker_total_hours": marker_total,
        "ledger_hf_asr_accepted_base_hours": ledger_total,
        "marker_vs_ledger_hours_delta": round(marker_total - ledger_total, 6),
        "dataset_count": len(datasets),
        "dataset_component_hours_sum": component_sum,
        "component_sum_vs_marker_hours_delta": round(component_sum - marker_total, 6),
        "dataset_rows_sum_known": sum(int(row.get("rows") or 0) for row in datasets),
        "dataset_names": [row.get("name", "") for row in datasets],
        "excluded_prefixes": release.get("excluded_prefixes") or [],
        "datasets": datasets,
        "out_tsv": str(args.out_tsv),
        "counted_clean_hours": marker_total,
        "counting_rule": "This private HF release marker is the authoritative accepted ASR training-base total. Component sums are diagnostic only; do not double-count component datasets separately.",
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, datasets)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
