#!/usr/bin/env python3
"""Summarize GitHub-indexed Nepali audio opportunity for clean-audio accounting."""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_GITHUB_AUDIO = CATALOG / "github_audio_index_audit_20260613" / "summary.json"
DEFAULT_OUT_JSON = CATALOG / "github_audio_opportunity_rollup_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "github_audio_opportunity_rollup_20260614.tsv"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def r6(value: Any) -> float:
    return round(float(value or 0.0), 6)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--github-audio", type=Path, default=DEFAULT_GITHUB_AUDIO)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    github = read_json(args.github_audio)
    rows = []
    class_counts: Counter[str] = Counter()
    status_counts: Counter[str] = Counter()
    license_counts: Counter[str] = Counter()
    for row in github["rows"]:
        class_counts[row["class"]] += 1
        status_counts[row["status"]] += 1
        license_counts[row["github_license"]] += 1
        rows.append(
            {
                "repo": row["repo"],
                "source_class": row["class"],
                "duration_hours": row["duration_hours"],
                "audio_files": row["audio_files"],
                "readable_audio_files": row["readable_audio_files"],
                "github_license": row["github_license"],
                "status": row["status"],
                "counted_clean_hours": row["counted_clean_hours"],
                "repo_url": row["repo_url"],
                "next_action": row["next_action"],
            }
        )

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_audit": str(args.github_audio),
        "repo_count": len(rows),
        "total_audio_files": sum(int(row["audio_files"]) for row in rows),
        "total_readable_audio_files": sum(int(row["readable_audio_files"]) for row in rows),
        "total_duration_hours": r6(github["total_duration_hours"]),
        "general_clean_base_candidate_hours": 0.0,
        "counted_clean_hours": 0.0,
        "class_counts": dict(sorted(class_counts.items())),
        "status_counts": dict(sorted(status_counts.items())),
        "license_counts": dict(sorted(license_counts.items())),
        "rows": rows,
        "counting_rule": github["counting_rule"],
        "conclusion": "GitHub-indexed Nepali audio is currently too small and poorly licensed/task-matched to help the 1000h clean-base gap.",
        "known_holes": [
            "Only the indexed concrete repos were audited; this is not a full GitHub-wide search.",
            "The Devanagari character corpus has more files than readable duration in this local decode pass, but it is character speech, not general clean ASR/TTS base.",
            "No GitHub repo here has passed license, text-pairing, dedupe, listening, and packaging gates.",
        ],
    }

    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        fieldnames = [
            "repo",
            "source_class",
            "duration_hours",
            "audio_files",
            "readable_audio_files",
            "github_license",
            "status",
            "counted_clean_hours",
            "repo_url",
            "next_action",
        ]
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)
    print(args.out_json)
    print(args.out_tsv)


if __name__ == "__main__":
    main()
