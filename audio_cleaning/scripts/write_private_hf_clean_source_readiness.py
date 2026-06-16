#!/usr/bin/env python3
"""Summarize private/token-visible HF clean-audio readiness."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_HF_VISIBLE_SUMMARY = CATALOG / "hf_visible_20260613" / "summary.json"
DEFAULT_HF_VISIBLE_DATASETS = CATALOG / "hf_visible_20260613" / "visible_datasets.tsv"
DEFAULT_HF_AUDIO_CANDIDATES = CATALOG / "hf_visible_20260613" / "audio_dataset_candidates.tsv"
DEFAULT_ACCEPTED_ASR = CATALOG / "hf_accepted_asr_release_audit_20260613.json"
DEFAULT_PRIVATE_MANIFEST_ACCOUNTING = CATALOG / "private_hf_clean_manifest_accounting_20260614.json"
DEFAULT_FALLBACK_BOARD = CATALOG / "clean_audio_fallback_readiness_board_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "private_hf_clean_source_readiness_20260614.json"
DEFAULT_OUT_MD = CATALOG / "private_hf_clean_source_readiness_20260614.md"
DEFAULT_OUT_TSV = CATALOG / "private_hf_clean_source_readiness_20260614.tsv"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def fnum(row: dict[str, Any], key: str) -> float:
    value = row.get(key)
    if value in (None, ""):
        return 0.0
    return float(value)


def line_table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--hf-visible-summary", type=Path, default=DEFAULT_HF_VISIBLE_SUMMARY)
    parser.add_argument("--hf-visible-datasets", type=Path, default=DEFAULT_HF_VISIBLE_DATASETS)
    parser.add_argument("--hf-audio-candidates", type=Path, default=DEFAULT_HF_AUDIO_CANDIDATES)
    parser.add_argument("--accepted-asr", type=Path, default=DEFAULT_ACCEPTED_ASR)
    parser.add_argument("--private-manifest-accounting", type=Path, default=DEFAULT_PRIVATE_MANIFEST_ACCOUNTING)
    parser.add_argument("--fallback-board", type=Path, default=DEFAULT_FALLBACK_BOARD)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    hf_summary = read_json(args.hf_visible_summary)
    datasets = read_tsv(args.hf_visible_datasets)
    audio_candidates = read_tsv(args.hf_audio_candidates)
    accepted_asr = read_json(args.accepted_asr)
    private_manifest = read_json(args.private_manifest_accounting)
    fallback_board = read_json(args.fallback_board)

    rows: list[dict[str, Any]] = []
    additive_private_audio_hours = 0.0
    private_audio_repos = 0
    for row in datasets:
        repo_id = row["id"]
        private = row["private"] == "True"
        audio_file_count = int(row.get("audio_file_count") or 0)
        audio_bytes = int(row.get("audio_bytes") or 0)
        classification = row.get("classification", "")
        counted_hours = 0.0
        additive_hours = 0.0
        readiness = "not_audio_candidate"
        action = row.get("next_action", "")
        if classification == "known_clean_asr_source":
            readiness = "accepted_asr_base_nonadditive"
            counted_hours = float(accepted_asr.get("marker_total_hours") or 0.0)
            action = "Already represented by accepted ASR release marker; do not add again for TTS-base accounting."
        elif classification == "audio_benchmark_not_training_pool":
            readiness = "benchmark_not_training_pool"
            action = "Keep out of clean human speech training pool unless a separate benchmark/eval need appears."
        elif audio_file_count:
            readiness = "audio_candidate_needs_full_clean_gates"
            action = "Needs manifest/schema audit, random listening, dedupe, source policy, and packaging before any count."
        if private and audio_file_count:
            private_audio_repos += 1
            additive_private_audio_hours += additive_hours
        rows.append(
            {
                "repo_id": repo_id,
                "private": private,
                "classification": classification,
                "readiness": readiness,
                "audio_file_count": audio_file_count,
                "audio_gib": round(audio_bytes / (1024**3), 6),
                "counted_hours": counted_hours,
                "additive_clean_hours": additive_hours,
                "next_action": action,
            }
        )

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_no_new_private_hf_clean_hours",
        "token_source": hf_summary["token_source"],
        "token_present": hf_summary["token_present"],
        "owners": hf_summary["owners"],
        "visible_dataset_repos": hf_summary["visible_dataset_repos"],
        "audio_candidate_repos": hf_summary["audio_candidate_repos"],
        "private_audio_repos": private_audio_repos,
        "total_audio_files_listed": hf_summary["total_audio_files_listed"],
        "total_audio_gib_listed": round(hf_summary["total_audio_bytes_listed"] / (1024**3), 6),
        "accepted_asr_marker_hours": accepted_asr.get("marker_total_hours", 0.0),
        "accepted_asr_dataset_count": accepted_asr.get("dataset_count", 0),
        "private_manifest_unaccounted_hour_bearing_hours": private_manifest.get("unaccounted_hour_bearing_manifest_hours", 0.0),
        "private_manifest_missing_accepted_hours": private_manifest.get("missing_accepted_local_manifest_hours", 0.0),
        "additive_private_hf_clean_hours_now": round(additive_private_audio_hours, 6),
        "fallback_board_status": fallback_board.get("status", ""),
        "fallback_recommended_order": fallback_board.get("recommended_order", []),
        "rows": rows,
        "audio_candidates": [row["id"] for row in audio_candidates],
        "out_tsv": str(args.out_tsv),
        "counting_rule": "Private/token-visible HF inventory adds 0 new clean hours today. The only private clean audio source is already counted by the accepted ASR marker; benchmarks and non-audio repos are not TTS-base training data.",
        "known_holes": [
            "Owner/org inventory only covers repos visible to the current HF token owners; external private shares not visible to this token cannot be audited.",
            "The accepted ASR marker is clean-base accounting, not an additive TTS-base/silver-pair source.",
            "Benchmark audio is not counted as clean human training audio without a separate task-fit decision.",
        ],
        "source_artifacts": {
            "hf_visible_summary": str(args.hf_visible_summary),
            "hf_visible_datasets": str(args.hf_visible_datasets),
            "hf_audio_candidates": str(args.hf_audio_candidates),
            "accepted_asr": str(args.accepted_asr),
            "private_manifest_accounting": str(args.private_manifest_accounting),
            "fallback_board": str(args.fallback_board),
        },
    }

    fields = [
        "repo_id",
        "private",
        "classification",
        "readiness",
        "audio_file_count",
        "audio_gib",
        "counted_hours",
        "additive_clean_hours",
        "next_action",
    ]
    args.out_tsv.parent.mkdir(parents=True, exist_ok=True)
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Private HF clean-source readiness",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        f"Status: **{summary['status']}**. Visible dataset repos: **{summary['visible_dataset_repos']}**. Audio candidate repos: **{summary['audio_candidate_repos']}**. Private audio repos: **{summary['private_audio_repos']}**.",
        f"Audio payload listed: **{summary['total_audio_files_listed']}** files / **{summary['total_audio_gib_listed']}GiB**. Accepted ASR marker: **{summary['accepted_asr_marker_hours']}h** across **{summary['accepted_asr_dataset_count']}** datasets.",
        f"Additive private-HF clean hours now: **{summary['additive_private_hf_clean_hours_now']}h**. Unaccounted hour-bearing private clean manifest hours: **{summary['private_manifest_unaccounted_hour_bearing_hours']}h**.",
        "",
        "## Repos",
        "",
        *line_table(
            ["Repo", "Private", "Readiness", "Audio files", "Audio GiB", "Counted h", "Additive h", "Next action"],
            [
                [
                    row["repo_id"],
                    row["private"],
                    row["readiness"],
                    row["audio_file_count"],
                    row["audio_gib"],
                    row["counted_hours"],
                    row["additive_clean_hours"],
                    row["next_action"],
                ]
                for row in rows
            ],
        ),
        "",
        "## Holes",
        "",
        *[f"- {hole}" for hole in summary["known_holes"]],
        "",
        f"Readiness TSV: `{summary['out_tsv']}`",
        "",
        f"Counting rule: {summary['counting_rule']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)
    print(args.out_tsv)


if __name__ == "__main__":
    main()
