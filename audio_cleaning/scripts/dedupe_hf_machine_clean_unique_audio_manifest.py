#!/usr/bin/env python3
"""Dedupe the HF machine-clean manifest across sources by exact audio hash."""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_MANIFEST_JSON = CATALOG / "hf_machine_clean_unique_audio_manifest_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "hf_machine_clean_cross_source_audio_unique_20260614.json"
DEFAULT_OUT_MD = CATALOG / "hf_machine_clean_cross_source_audio_unique_20260614.md"

KEEP_PRIORITY = {
    "Bijay13/nepali-podcast-code-switch-asr-dataset": 0,
    "biplov-thapa/nepali-tts-streamable": 1,
    "shunyalabs/nepali-speech-dataset": 2,
    "pujanpaudel/nepali_speech_to_text": 3,
    "amitpant7/nepali-speech-to-text": 4,
    "kshitizzzzzzz/Nepali_ASR_Data": 5,
}

MANIFEST_FIELDS = [
    "repo_id",
    "id",
    "duration_sec",
    "audio_sha256",
    "text_norm_sha1",
    "audio_path",
    "text",
    "samplerate",
    "channels",
    "subtype",
    "source_audio_path",
    "parquet_file",
    "row_group",
    "row_index_in_group",
    "duplicate_rows_for_hash",
    "cross_source_duplicate_rows_for_hash",
    "cross_source_duplicate_repos_for_hash",
]


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def write_tsv(path: Path, rows: list[dict[str, Any]], fields: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fields})


def hours(rows: list[dict[str, Any]]) -> float:
    return round(sum(float(row.get("duration_sec") or 0.0) for row in rows) / 3600.0, 6)


def table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def keep_key(row: dict[str, Any]) -> tuple[int, str, str]:
    repo = str(row.get("repo_id") or "")
    return (KEEP_PRIORITY.get(repo, 999), repo, str(row.get("id") or ""))


def group_rows(rows: list[dict[str, Any]], key: str) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        value = str(row.get(key) or "")
        if value:
            out[value].append(row)
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest-json", type=Path, default=DEFAULT_MANIFEST_JSON)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    manifest = read_json(args.manifest_json)
    input_jsonl = Path(manifest["combined_jsonl"])
    input_rows = read_jsonl(input_jsonl)
    out_dir = input_jsonl.parent
    combined_jsonl = out_dir / "hf_machine_clean_unique_audio_manifest.cross_source_audio_unique.jsonl"
    combined_tsv = out_dir / "hf_machine_clean_unique_audio_manifest.cross_source_audio_unique.tsv"
    duplicate_groups_tsv = out_dir / "hf_machine_clean_unique_audio_manifest.cross_source_audio_duplicate_groups.tsv"
    per_source_tsv = out_dir / "hf_machine_clean_unique_audio_manifest.cross_source_audio_unique_summary.tsv"

    by_audio = group_rows(input_rows, "audio_sha256")
    selected: list[dict[str, Any]] = []
    duplicate_groups: list[dict[str, Any]] = []
    dropped: list[dict[str, Any]] = []
    for audio_hash, group in sorted(by_audio.items()):
        ranked = sorted(group, key=keep_key)
        kept = dict(ranked[0])
        repos = sorted({str(row.get("repo_id") or "") for row in group})
        kept["cross_source_duplicate_rows_for_hash"] = len(group)
        kept["cross_source_duplicate_repos_for_hash"] = ",".join(repos)
        selected.append(kept)
        if len(group) > 1:
            duplicate_groups.append(
                {
                    "audio_sha256": audio_hash,
                    "rows": len(group),
                    "repos": ",".join(repos),
                    "kept_repo_id": kept.get("repo_id", ""),
                    "kept_id": kept.get("id", ""),
                    "kept_duration_sec": kept.get("duration_sec", ""),
                    "duplicate_ids": ",".join(str(row.get("id") or "") for row in ranked[1:]),
                    "duplicate_repo_ids": ",".join(str(row.get("repo_id") or "") for row in ranked[1:]),
                    "group_hours_input": round(sum(float(row.get("duration_sec") or 0.0) for row in group) / 3600.0, 6),
                    "group_hours_kept": round(float(kept.get("duration_sec") or 0.0) / 3600.0, 6),
                    "surplus_hours": round(
                        (sum(float(row.get("duration_sec") or 0.0) for row in group) - float(kept.get("duration_sec") or 0.0))
                        / 3600.0,
                        6,
                    ),
                }
            )
            dropped.extend(ranked[1:])

    selected.sort(key=lambda row: (KEEP_PRIORITY.get(str(row.get("repo_id") or ""), 999), row.get("repo_id", ""), row.get("id", "")))
    write_jsonl(combined_jsonl, selected)
    write_tsv(combined_tsv, selected, MANIFEST_FIELDS)
    write_tsv(
        duplicate_groups_tsv,
        duplicate_groups,
        [
            "audio_sha256",
            "rows",
            "repos",
            "kept_repo_id",
            "kept_id",
            "kept_duration_sec",
            "duplicate_ids",
            "duplicate_repo_ids",
            "group_hours_input",
            "group_hours_kept",
            "surplus_hours",
        ],
    )

    before_counts = Counter(str(row.get("repo_id") or "") for row in input_rows)
    after_counts = Counter(str(row.get("repo_id") or "") for row in selected)
    before_hours: dict[str, float] = defaultdict(float)
    after_hours: dict[str, float] = defaultdict(float)
    dropped_hours: dict[str, float] = defaultdict(float)
    for row in input_rows:
        before_hours[str(row.get("repo_id") or "")] += float(row.get("duration_sec") or 0.0)
    for row in selected:
        after_hours[str(row.get("repo_id") or "")] += float(row.get("duration_sec") or 0.0)
    for row in dropped:
        dropped_hours[str(row.get("repo_id") or "")] += float(row.get("duration_sec") or 0.0)

    repos = sorted(before_counts, key=lambda repo: KEEP_PRIORITY.get(repo, 999))
    source_rows = [
        {
            "repo_id": repo,
            "input_rows": before_counts[repo],
            "input_hours": round(before_hours[repo] / 3600.0, 6),
            "selected_rows": after_counts[repo],
            "selected_hours": round(after_hours[repo] / 3600.0, 6),
            "dropped_duplicate_rows": before_counts[repo] - after_counts[repo],
            "dropped_duplicate_hours": round(dropped_hours[repo] / 3600.0, 6),
        }
        for repo in repos
    ]
    write_tsv(
        per_source_tsv,
        source_rows,
        [
            "repo_id",
            "input_rows",
            "input_hours",
            "selected_rows",
            "selected_hours",
            "dropped_duplicate_rows",
            "dropped_duplicate_hours",
        ],
    )

    text_groups = group_rows(selected, "text_norm_sha1")
    text_duplicate_groups = [group for group in text_groups.values() if len(group) > 1]
    text_duplicate_rows = sum(len(group) for group in text_duplicate_groups)
    text_duplicate_surplus_rows = sum(len(group) - 1 for group in text_duplicate_groups)
    text_duplicate_surplus_sec = sum(
        sum(float(row.get("duration_sec") or 0.0) for row in sorted(group, key=keep_key)[1:])
        for group in text_duplicate_groups
    )

    input_hours = round(max(float(manifest.get("selected_hours", 0.0)), hours(selected) + round(sum(float(row.get("duration_sec") or 0.0) for row in dropped) / 3600.0, 6)), 6)
    dropped_duplicate_hours = round(input_hours - hours(selected), 6)
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_cross_source_audio_unique_not_acceptance",
        "source_manifest_summary": str(args.manifest_json),
        "source_manifest_jsonl": str(input_jsonl),
        "input_rows": len(input_rows),
        "input_hours": input_hours,
        "selected_rows": len(selected),
        "selected_hours": hours(selected),
        "duplicate_audio_groups": len(duplicate_groups),
        "duplicate_audio_rows": sum(int(row["rows"]) for row in duplicate_groups),
        "dropped_duplicate_rows": len(dropped),
        "dropped_duplicate_hours": dropped_duplicate_hours,
        "text_duplicate_groups_after_audio_dedupe": len(text_duplicate_groups),
        "text_duplicate_rows_after_audio_dedupe": text_duplicate_rows,
        "text_duplicate_surplus_rows_after_audio_dedupe": text_duplicate_surplus_rows,
        "text_duplicate_surplus_hours_after_audio_dedupe": round(text_duplicate_surplus_sec / 3600.0, 6),
        "combined_jsonl": str(combined_jsonl),
        "combined_tsv": str(combined_tsv),
        "duplicate_groups_tsv": str(duplicate_groups_tsv),
        "summary_tsv": str(per_source_tsv),
        "rows": source_rows,
        "repo_keep_priority": KEEP_PRIORITY,
        "counted_clean_hours": 0.0,
        "counting_rule": (
            "This derived manifest drops exact audio duplicates across HF sources after source-local machine-risk "
            "propagation. It remains a routing candidate list, not accepted clean/TTS-base data."
        ),
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md = [
        "# HF machine-clean cross-source audio-unique manifest",
        "",
        f"Generated: `{summary['generated_at']}`",
        "",
        f"Status: **{summary['status']}**. Input: **{summary['input_rows']}** rows / **{summary['input_hours']}h**. Cross-source audio-unique output: **{summary['selected_rows']}** rows / **{summary['selected_hours']}h**. Counted clean hours: **0.0h**.",
        "",
        f"Dropped exact cross-source duplicates: **{summary['dropped_duplicate_rows']}** rows / **{summary['dropped_duplicate_hours']}h** across **{summary['duplicate_audio_groups']}** audio hashes.",
        "",
        *table(
            ["Repo", "Input rows", "Input h", "Selected rows", "Selected h", "Dropped rows", "Dropped h"],
            [
                [
                    row["repo_id"],
                    row["input_rows"],
                    row["input_hours"],
                    row["selected_rows"],
                    row["selected_hours"],
                    row["dropped_duplicate_rows"],
                    row["dropped_duplicate_hours"],
                ]
                for row in source_rows
            ],
        ),
        "",
        f"Combined JSONL: `{combined_jsonl}`",
        f"Combined TSV: `{combined_tsv}`",
        f"Duplicate groups TSV: `{duplicate_groups_tsv}`",
        "",
        "Counting rule: " + summary["counting_rule"],
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(combined_jsonl)
    print(combined_tsv)


if __name__ == "__main__":
    main()
