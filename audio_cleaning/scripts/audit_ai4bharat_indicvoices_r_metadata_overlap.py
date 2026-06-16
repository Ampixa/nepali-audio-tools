#!/usr/bin/env python3
"""Audit IndicVoices-R Nepali metadata and exact text overlap without decoding audio."""

from __future__ import annotations

import argparse
import csv
import json
import re
import time
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any

import fsspec
import pyarrow.parquet as pq


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_DATASET = "ai4bharat/indicvoices_r"
DEFAULT_CONFIG = "Nepali"
DEFAULT_ACCEPTED_JSONL_ROOT = CATALOG / "hf_jsonl" / "clean" / "v1"
DEFAULT_ACCEPTED_ASR_AUDIT = CATALOG / "hf_accepted_asr_release_audit_20260613.json"
DEFAULT_OUT_JSON = CATALOG / "ai4bharat_indicvoices_r_metadata_overlap_20260613.json"
DEFAULT_OUT_TSV = CATALOG / "ai4bharat_indicvoices_r_metadata_overlap_20260613.tsv"

TEXT_COLUMNS = ["text", "normalized", "verbatim"]
META_COLUMNS = [
    "speaker_id",
    "scenario",
    "task_name",
    "gender",
    "age_group",
    "duration",
    "snr",
    "cer",
]
SPACE_RE = re.compile(r"\s+")


def hf_token(path: Path) -> str | None:
    if not path.exists():
        return None
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("HF_TOKEN="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return None


def dataset_server_json(endpoint: str, params: dict[str, str], token: str | None) -> dict[str, Any]:
    url = "https://datasets-server.huggingface.co/" + endpoint + "?" + urllib.parse.urlencode(params)
    headers = {"User-Agent": "clean-audio-metadata-overlap/1.0"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read().decode("utf-8"))


def norm_text(value: Any) -> str:
    return SPACE_RE.sub(" ", str(value or "").strip())


def accepted_texts(root: Path) -> tuple[set[str], dict[str, int]]:
    texts: set[str] = set()
    counts: dict[str, int] = {}
    for path in sorted(root.glob("*/*.jsonl")):
        dataset = path.parent.name
        count = 0
        with path.open("r", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                row = json.loads(line)
                text = norm_text(row.get("text") or row.get("reference_text") or row.get("source_reference_text_raw"))
                if text:
                    texts.add(text)
                    count += 1
        counts[dataset] = count
    return texts, counts


def shard_urls(dataset: str, config: str, token: str | None) -> list[dict[str, Any]]:
    payload = dataset_server_json("parquet", {"dataset": dataset, "config": config}, token)
    return [
        {
            "split": item["split"],
            "filename": item["filename"],
            "url": item["url"],
            "size": item.get("size", 0),
        }
        for item in payload.get("parquet_files", [])
        if item.get("config") == config and item.get("url")
    ]


def read_shard(shard: dict[str, Any], headers: dict[str, str], accepted: set[str], include_text: bool) -> dict[str, Any]:
    start = time.time()
    fs = fsspec.filesystem("https", headers=headers)
    try:
        with fs.open(shard["url"], "rb", block_size=2**20) as f:
            parquet = pq.ParquetFile(f)
            schema_names = set(parquet.schema_arrow.names)
            wanted_columns = [*META_COLUMNS]
            if include_text:
                wanted_columns = [*TEXT_COLUMNS, *META_COLUMNS]
            columns = [col for col in wanted_columns if col in schema_names]
            table = parquet.read(columns=columns)
        data = {name: table.column(name).to_pylist() for name in table.column_names}
        row_count = table.num_rows
        duration_seconds = 0.0
        speakers: set[str] = set()
        scenario_counts: Counter[str] = Counter()
        task_counts: Counter[str] = Counter()
        gender_counts: Counter[str] = Counter()
        exact_text_overlap = 0
        snr_values: list[float] = []
        cer_values: list[float] = []
        sample_rows: list[dict[str, Any]] = []
        for idx in range(row_count):
            duration = float(data.get("duration", [0.0] * row_count)[idx] or 0.0)
            duration_seconds += duration
            speaker = str(data.get("speaker_id", [""] * row_count)[idx] or "")
            if speaker:
                speakers.add(speaker)
            scenario = str(data.get("scenario", [""] * row_count)[idx] or "")
            task = str(data.get("task_name", [""] * row_count)[idx] or "")
            gender = str(data.get("gender", [""] * row_count)[idx] or "")
            if scenario:
                scenario_counts[scenario] += 1
            if task:
                task_counts[task] += 1
            if gender:
                gender_counts[gender] += 1
            try:
                snr_values.append(float(data.get("snr", [None] * row_count)[idx]))
            except (TypeError, ValueError):
                pass
            try:
                cer_values.append(float(data.get("cer", [None] * row_count)[idx]))
            except (TypeError, ValueError):
                pass
            text_values = [norm_text(data[col][idx]) for col in TEXT_COLUMNS if col in data] if include_text else []
            if include_text and any(text and text in accepted for text in text_values):
                exact_text_overlap += 1
            if len(sample_rows) < 3:
                sample_rows.append(
                    {
                        "speaker_id": speaker,
                        "scenario": scenario,
                        "gender": gender,
                        "duration": round(duration, 3),
                        "text": text_values[0][:160] if text_values else "",
                    }
                )
        return {
            "split": shard["split"],
            "filename": shard["filename"],
            "size": shard.get("size", 0),
            "status": "ok",
            "rows": row_count,
            "duration_seconds": round(duration_seconds, 6),
            "duration_hours": round(duration_seconds / 3600.0, 6),
            "unique_speakers": len(speakers),
            "scenario_counts": dict(scenario_counts),
            "task_counts": dict(task_counts),
            "gender_counts": dict(gender_counts),
            "exact_text_overlap_rows": exact_text_overlap,
            "text_overlap_sampled": include_text,
            "snr_min": round(min(snr_values), 6) if snr_values else "",
            "snr_max": round(max(snr_values), 6) if snr_values else "",
            "cer_max": round(max(cer_values), 6) if cer_values else "",
            "sample_rows": sample_rows,
            "elapsed_sec": round(time.time() - start, 3),
            "error": "",
        }
    except Exception as exc:
        return {
            "split": shard["split"],
            "filename": shard["filename"],
            "size": shard.get("size", 0),
            "status": "error",
            "rows": 0,
            "duration_seconds": 0.0,
            "duration_hours": 0.0,
            "unique_speakers": 0,
            "scenario_counts": {},
            "task_counts": {},
            "gender_counts": {},
            "exact_text_overlap_rows": 0,
            "text_overlap_sampled": include_text,
            "snr_min": "",
            "snr_max": "",
            "cer_max": "",
            "sample_rows": [],
            "elapsed_sec": round(time.time() - start, 3),
            "error": f"{type(exc).__name__}: {str(exc)[:300]}",
        }


def merge_counts(rows: list[dict[str, Any]], key: str) -> dict[str, int]:
    counts: Counter[str] = Counter()
    for row in rows:
        counts.update(row.get(key) or {})
    return dict(counts.most_common())


def write_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = [
        "split",
        "filename",
        "status",
        "rows",
        "duration_hours",
        "unique_speakers",
        "exact_text_overlap_rows",
        "snr_min",
        "snr_max",
        "cer_max",
        "elapsed_sec",
        "error",
    ]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows([{field: row.get(field, "") for field in fields} for row in rows])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--token-file", type=Path, default=Path("~/.fmw").expanduser())
    parser.add_argument("--dataset", default=DEFAULT_DATASET)
    parser.add_argument("--config", default=DEFAULT_CONFIG)
    parser.add_argument("--accepted-jsonl-root", type=Path, default=DEFAULT_ACCEPTED_JSONL_ROOT)
    parser.add_argument("--accepted-asr-audit", type=Path, default=DEFAULT_ACCEPTED_ASR_AUDIT)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument(
        "--text-overlap-shard-limit",
        type=int,
        default=16,
        help="Read text columns for this many deterministic shards only; full metadata still covers all shards.",
    )
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    token = hf_token(args.token_file)
    headers = {"User-Agent": "clean-audio-metadata-overlap/1.0"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    accepted, accepted_counts = accepted_texts(args.accepted_jsonl_root)
    accepted_asr = json.loads(args.accepted_asr_audit.read_text(encoding="utf-8"))
    shards = shard_urls(args.dataset, args.config, token)
    text_sample_keys = {
        (shard["split"], shard["filename"])
        for shard in sorted(shards, key=lambda row: (row["split"] != "test", row["split"], row["filename"]))[
            : max(0, args.text_overlap_shard_limit)
        ]
    }

    rows: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as executor:
        futures = [
            executor.submit(
                read_shard,
                shard,
                headers,
                accepted,
                (shard["split"], shard["filename"]) in text_sample_keys,
            )
            for shard in shards
        ]
        for future in as_completed(futures):
            rows.append(future.result())
    rows.sort(key=lambda row: (row["split"] != "test", row["split"], row["filename"]))
    ok_rows = [row for row in rows if row["status"] == "ok"]
    error_rows = [row for row in rows if row["status"] != "ok"]
    total_rows = sum(int(row["rows"]) for row in ok_rows)
    duration_hours = round(sum(float(row["duration_hours"]) for row in ok_rows), 6)
    text_sample_rows = [row for row in ok_rows if row.get("text_overlap_sampled")]
    text_sample_total_rows = sum(int(row["rows"]) for row in text_sample_rows)
    exact_overlap = sum(int(row["exact_text_overlap_rows"]) for row in text_sample_rows)
    split_totals: dict[str, dict[str, Any]] = {}
    for split in sorted({row["split"] for row in rows}):
        split_rows = [row for row in ok_rows if row["split"] == split]
        split_totals[split] = {
            "shards": len([row for row in rows if row["split"] == split]),
            "ok_shards": len(split_rows),
            "rows": sum(int(row["rows"]) for row in split_rows),
            "duration_hours": round(sum(float(row["duration_hours"]) for row in split_rows), 6),
            "exact_text_overlap_rows": sum(int(row["exact_text_overlap_rows"]) for row in split_rows),
        }
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "dataset": args.dataset,
        "config": args.config,
        "method": "Read metadata/text columns from HF dataset-server Parquet URLs; audio column was not decoded.",
        "status": "ok" if not error_rows else "partial",
        "workers": args.workers,
        "shards": len(rows),
        "ok_shards": len(ok_rows),
        "error_shards": len(error_rows),
        "rows": total_rows,
        "duration_hours": duration_hours,
        "split_totals": split_totals,
        "accepted_asr_marker_hours": accepted_asr.get("marker_total_hours"),
        "accepted_jsonl_datasets": accepted_counts,
        "accepted_exact_texts": len(accepted),
        "text_overlap_shard_limit": args.text_overlap_shard_limit,
        "text_overlap_sampled_shards": len(text_sample_rows),
        "text_overlap_sample_rows": text_sample_total_rows,
        "text_overlap_exact_rows": exact_overlap,
        "text_overlap_exact_rate_in_sample": round(exact_overlap / text_sample_total_rows, 8)
        if text_sample_total_rows
        else 0.0,
        "scenario_counts": merge_counts(ok_rows, "scenario_counts"),
        "task_counts": merge_counts(ok_rows, "task_counts"),
        "gender_counts": merge_counts(ok_rows, "gender_counts"),
        "sample_rows": [sample for row in ok_rows[:4] for sample in row.get("sample_rows", [])][:10],
        "errors": error_rows,
        "shard_rows_tsv": str(args.out_tsv),
        "counted_clean_hours": 0.0,
        "counting_rule": "Metadata overlap audit counts 0 clean hours. Duration/speaker/scenario metadata covers all shards; exact text overlap is sampled to avoid heavy remote text reads. IndicVoices-R can count only after audio access/license acceptance, audio decode/package, dedupe, random listening, and final acceptance pass.",
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, rows)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
