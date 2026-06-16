#!/usr/bin/env python3
"""Audit AI4Bharat Nepali speech dataset leads from Hugging Face metadata."""

from __future__ import annotations

import argparse
import csv
import json
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

from huggingface_hub import HfApi


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_OUT_JSON = CATALOG / "ai4bharat_speech_leads_audit_20260613.json"
DEFAULT_OUT_TSV = CATALOG / "ai4bharat_speech_leads_audit_20260613.tsv"
DEFAULT_INDICVOICES_DURATION = CATALOG / "ai4bharat_indicvoices_r_nepali_duration_20260613.json"
DEFAULT_RASA_DURATION = CATALOG / "ai4bharat_rasa_nepali_duration_20260613.json"

REPOS = [
    {
        "repo_id": "ai4bharat/indicvoices_r",
        "source": "AI4Bharat_IndicVoices_R_Nepali",
        "class": "public_hf_gated_tts_corpus",
        "source_url": "https://huggingface.co/datasets/ai4bharat/indicvoices_r",
        "status": "candidate_tts_base_gated_metadata_only_needs_access_license_dedupe_listening_packaging",
        "next_action": "Accept gated HF terms if compatible, inspect Nepali parquet schema/durations, dedupe against private/OpenSLR/k2 ledgers, random-listen, then package before counting.",
    },
    {
        "repo_id": "ai4bharat/Rasa",
        "source": "AI4Bharat_Rasa_Nepali",
        "class": "public_hf_gated_expressive_tts_corpus",
        "source_url": "https://huggingface.co/datasets/ai4bharat/Rasa",
        "status": "candidate_expressive_tts_gated_metadata_only_needs_access_license_dedupe_listening_packaging",
        "next_action": "Treat as expressive TTS candidate only; accept gated HF terms if compatible, inspect Nepali shard schema/durations, dedupe, random-listen, then package before counting.",
    },
]


def hf_token(path: Path) -> str | None:
    if not path.exists():
        return None
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("HF_TOKEN="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return None


def language_shards(files: list[str], language: str = "Nepali") -> tuple[int, int, int]:
    train = sum(1 for f in files if f.startswith(f"{language}/train-") and f.endswith(".parquet"))
    test = sum(1 for f in files if f.startswith(f"{language}/test-") and f.endswith(".parquet"))
    return train, test, train + test


def language_parquet_bytes(api: HfApi, repo_id: str, language: str = "Nepali") -> int:
    total = 0
    for item in api.list_repo_tree(repo_id, repo_type="dataset", recursive=True, expand=True):
        path = getattr(item, "path", "")
        if path.startswith(f"{language}/") and path.endswith(".parquet"):
            total += int(getattr(item, "size", 0) or 0)
    return total


def dataset_server_json(endpoint: str, params: dict[str, str], token: str | None) -> dict[str, Any]:
    url = "https://datasets-server.huggingface.co/" + endpoint + "?" + urllib.parse.urlencode(params)
    headers = {"User-Agent": "clean-audio-audit/1.0"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.loads(response.read().decode("utf-8"))
    except Exception:
        return {}


def rows_page(endpoint_params: dict[str, str], token: str | None) -> dict[str, Any]:
    return dataset_server_json("rows", endpoint_params, token)


def exact_split_duration_from_rows(repo_id: str, split: str, total_rows: int, token: str | None) -> dict[str, Any]:
    total_duration = 0.0
    rows_seen = 0
    page_size = 100
    for offset in range(0, total_rows, page_size):
        payload = rows_page(
            {
                "dataset": repo_id,
                "config": "Nepali",
                "split": split,
                "offset": str(offset),
                "length": str(min(page_size, total_rows - offset)),
            },
            token,
        )
        rows = payload.get("rows") or []
        if not rows:
            return {
                "status": "unavailable",
                "rows_seen": rows_seen,
                "duration_hours": round(total_duration / 3600.0, 6),
                "note": f"dataset-server rows endpoint returned no rows at offset {offset}",
            }
        for item in rows:
            row = item.get("row") or {}
            try:
                total_duration += float(row.get("duration") or 0.0)
            except (TypeError, ValueError):
                pass
            rows_seen += 1
    return {
        "status": "ok" if rows_seen == total_rows else "partial",
        "rows_seen": rows_seen,
        "duration_hours": round(total_duration / 3600.0, 6),
        "note": "Summed duration field through dataset-server rows endpoint; audio payload was not downloaded.",
    }


def indicvoices_server_summary(repo_id: str, token: str | None) -> dict[str, Any]:
    info = dataset_server_json("info", {"dataset": repo_id, "config": "Nepali"}, token)
    size = dataset_server_json("size", {"dataset": repo_id, "config": "Nepali"}, token)
    stats = dataset_server_json("statistics", {"dataset": repo_id, "config": "Nepali", "split": "train"}, token)
    dataset_info = info.get("dataset_info", {})
    splits = dataset_info.get("splits", {})
    train_rows = int((splits.get("train") or {}).get("num_examples") or 0)
    test_rows = int((splits.get("test") or {}).get("num_examples") or 0)
    features = dataset_info.get("features", {})
    duration_stats = {}
    snr_stats = {}
    scenario_counts = {}
    gender_counts = {}
    speaker_sample_unique = None
    for col in stats.get("statistics", []):
        name = col.get("column_name")
        col_stats = col.get("column_statistics") or {}
        if name == "duration":
            duration_stats = col_stats
        elif name == "snr":
            snr_stats = col_stats
        elif name == "scenario":
            scenario_counts = col_stats.get("frequencies") or {}
        elif name == "gender":
            gender_counts = col_stats.get("frequencies") or {}
        elif name == "speaker_id":
            speaker_sample_unique = col_stats.get("n_unique")
    duration_mean = float(duration_stats.get("mean") or 0.0)
    estimated_hours = (train_rows + test_rows) * duration_mean / 3600.0 if duration_mean else 0.0
    test_duration = exact_split_duration_from_rows(repo_id, "test", test_rows, token) if test_rows else {}
    return {
        "dataset_server_access": bool(dataset_info),
        "dataset_server_train_rows": train_rows,
        "dataset_server_test_rows": test_rows,
        "dataset_server_total_rows": train_rows + test_rows,
        "dataset_server_num_columns": int(((size.get("size") or {}).get("config") or {}).get("num_columns") or len(features)),
        "dataset_server_audio_sampling_rate": int(((features.get("audio") or {}).get("sampling_rate") or 0)),
        "dataset_server_feature_names": ",".join(features.keys()),
        "stats_sample_examples": int(stats.get("num_examples") or 0),
        "duration_sample_mean_sec": round(duration_mean, 6),
        "duration_sample_median_sec": duration_stats.get("median", ""),
        "duration_sample_min_sec": duration_stats.get("min", ""),
        "duration_sample_max_sec": duration_stats.get("max", ""),
        "estimated_nepali_hours_from_train_duration_mean": round(estimated_hours, 6),
        "exact_test_duration_status": test_duration.get("status", ""),
        "exact_test_duration_rows_seen": test_duration.get("rows_seen", ""),
        "exact_test_duration_hours": test_duration.get("duration_hours", ""),
        "exact_test_duration_note": test_duration.get("note", ""),
        "exact_train_duration_status": "not_attempted_after_rows_endpoint_timeout",
        "exact_train_duration_note": "Train rows endpoint timed out/502 in probes; use full parquet duration extraction after gated access instead of dataset-server rows API.",
        "snr_sample_mean_db": snr_stats.get("mean", ""),
        "snr_sample_median_db": snr_stats.get("median", ""),
        "speaker_sample_unique": speaker_sample_unique if speaker_sample_unique is not None else "",
        "scenario_sample_counts": scenario_counts,
        "gender_sample_counts": gender_counts,
    }


def read_json_if_exists(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def row_for_repo(
    api: HfApi,
    repo: dict[str, str],
    indicvoices_duration: dict[str, Any],
    rasa_duration: dict[str, Any],
) -> dict[str, Any]:
    repo_id = repo["repo_id"]
    info = api.dataset_info(repo_id, files_metadata=False)
    files = api.list_repo_files(repo_id, repo_type="dataset")
    train_shards, test_shards, total_shards = language_shards(files)
    nepali_bytes = language_parquet_bytes(api, repo_id)
    tags = info.tags or []
    description = " ".join(str(getattr(info, "description", "") or "").split())
    token = getattr(api, "token", None)
    server_summary = indicvoices_server_summary(repo_id, token) if repo_id == "ai4bharat/indicvoices_r" else {}
    hours_or_size = f"{total_shards}_nepali_parquet_shards_{language_bytes_label(nepali_bytes)}"
    if server_summary.get("estimated_nepali_hours_from_train_duration_mean"):
        hours_or_size = (
            f"{server_summary['dataset_server_total_rows']}_rows_"
            f"~{server_summary['estimated_nepali_hours_from_train_duration_mean']}h_est_from_sample_stats_"
            f"{total_shards}_shards_{language_bytes_label(nepali_bytes)}"
        )
    if repo_id == "ai4bharat/indicvoices_r" and indicvoices_duration.get("duration_hours"):
        hours_or_size = (
            f"{indicvoices_duration['rows']}_rows_"
            f"{indicvoices_duration['duration_hours']}h_exact_duration_column_"
            f"{total_shards}_shards_{language_bytes_label(nepali_bytes)}"
        )
        server_summary.update(
            {
                "exact_duration_column_status": "ok" if indicvoices_duration.get("error_shards") == 0 else "partial",
                "exact_duration_column_rows": indicvoices_duration.get("rows", 0),
                "exact_duration_column_shards": indicvoices_duration.get("shards", 0),
                "exact_duration_column_error_shards": indicvoices_duration.get("error_shards", 0),
                "exact_duration_column_hours": indicvoices_duration.get("duration_hours", 0),
                "exact_duration_column_train_hours": (indicvoices_duration.get("split_totals", {}).get("train") or {}).get("duration_hours", ""),
                "exact_duration_column_test_hours": (indicvoices_duration.get("split_totals", {}).get("test") or {}).get("duration_hours", ""),
                "exact_duration_column_method": indicvoices_duration.get("method", ""),
            }
        )
    if repo_id == "ai4bharat/Rasa" and rasa_duration:
        server_summary.update(
            {
                "duration_audit_status": rasa_duration.get("status", ""),
                "duration_audit_rows": rasa_duration.get("rows", 0),
                "duration_audit_shards": rasa_duration.get("shards", 0),
                "duration_audit_error_shards": rasa_duration.get("error_shards", 0),
                "duration_audit_hours": rasa_duration.get("duration_hours", 0),
                "duration_audit_method": rasa_duration.get("method", ""),
                "duration_audit_error": "; ".join(
                    str(item.get("error", "")) for item in rasa_duration.get("errors", [])[:3]
                ),
            }
        )
    return {
        **repo,
        "private": bool(info.private),
        "gated": str(getattr(info, "gated", "")),
        "tags": ",".join(tags),
        "license_tags": ",".join(tag for tag in tags if tag.startswith("license:")),
        "language_tags": ",".join(tag for tag in tags if tag.startswith("language:")),
        "total_files": len(files),
        "total_parquet_files": sum(1 for f in files if f.endswith(".parquet")),
        "nepali_train_parquet_shards": train_shards,
        "nepali_test_parquet_shards": test_shards,
        "nepali_total_parquet_shards": total_shards,
        "nepali_parquet_bytes": nepali_bytes,
        "description_excerpt": description[:700],
        "hours_or_size": hours_or_size,
        **server_summary,
        "counted_clean_hours": 0.0,
        "counting_rule": "Count 0 clean hours until gated access/license, full manifest durations, dedupe, random listening, and packaging pass.",
    }


def language_bytes_label(num_bytes: int) -> str:
    gib = num_bytes / (1024**3)
    return f"{gib:.3f}GiB"


def write_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = [
        "source",
        "repo_id",
        "class",
        "hours_or_size",
        "status",
        "counted_clean_hours",
        "source_url",
        "gated",
        "license_tags",
        "nepali_train_parquet_shards",
        "nepali_test_parquet_shards",
        "nepali_total_parquet_shards",
        "nepali_parquet_bytes",
        "dataset_server_total_rows",
        "dataset_server_audio_sampling_rate",
        "stats_sample_examples",
        "duration_sample_mean_sec",
        "estimated_nepali_hours_from_train_duration_mean",
        "exact_duration_column_status",
        "exact_duration_column_rows",
        "exact_duration_column_shards",
        "exact_duration_column_error_shards",
        "exact_duration_column_hours",
        "exact_duration_column_train_hours",
        "exact_duration_column_test_hours",
        "exact_duration_column_method",
        "duration_audit_status",
        "duration_audit_rows",
        "duration_audit_shards",
        "duration_audit_error_shards",
        "duration_audit_hours",
        "duration_audit_method",
        "duration_audit_error",
        "exact_test_duration_status",
        "exact_test_duration_rows_seen",
        "exact_test_duration_hours",
        "exact_train_duration_status",
        "snr_sample_mean_db",
        "speaker_sample_unique",
        "description_excerpt",
        "next_action",
    ]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows([{field: row.get(field, "") for field in fields} for row in rows])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--token-file", type=Path, default=Path("~/.fmw").expanduser())
    parser.add_argument("--indicvoices-duration", type=Path, default=DEFAULT_INDICVOICES_DURATION)
    parser.add_argument("--rasa-duration", type=Path, default=DEFAULT_RASA_DURATION)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    api = HfApi(token=hf_token(args.token_file))
    indicvoices_duration = read_json_if_exists(args.indicvoices_duration)
    rasa_duration = read_json_if_exists(args.rasa_duration)
    rows = [row_for_repo(api, repo, indicvoices_duration, rasa_duration) for repo in REPOS]
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": "Hugging Face dataset metadata via huggingface_hub; token parsed from env-style ~/.fmw without printing it.",
        "rows": rows,
        "lead_rows": len(rows),
        "counted_clean_hours": 0.0,
        "counting_rule": "AI4Bharat speech leads count 0 clean hours until gated access/license, full manifest/duration audit, dedupe against accepted ledgers, random listening, and final packaging pass.",
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, rows)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
