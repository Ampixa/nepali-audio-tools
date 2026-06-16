#!/usr/bin/env python3
"""Import downloaded low-risk shard label exports into expected paths."""

from __future__ import annotations

import argparse
import json
import re
import shutil
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_SHARDS = CATALOG / "low_risk_review_shards_20260614.json"
DEFAULT_SOURCE_DIR = Path.home() / "Downloads"
DEFAULT_OUT_JSON = CATALOG / "low_risk_shard_export_import_20260614.json"
DEFAULT_OUT_MD = CATALOG / "low_risk_shard_export_import_20260614.md"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def line_table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def expected_exports(shards: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for pack in shards["packs"]:
        for shard in pack["shards"]:
            expected = Path(shard["expected_shard_export"])
            rows.append(
                {
                    "pack": pack["name"],
                    "shard": shard["shard"],
                    "rows": shard["rows"],
                    "filename": expected.name,
                    "expected_shard_export": str(expected),
                }
            )
    return rows


def duplicate_download_pattern(filename: str) -> re.Pattern[str]:
    path = Path(filename)
    return re.compile(rf"^{re.escape(path.stem)} \(\d+\){re.escape(path.suffix)}$")


def find_sources(source_dir: Path, filenames: set[str]) -> tuple[dict[str, list[Path]], dict[str, list[Path]]]:
    found: dict[str, list[Path]] = defaultdict(list)
    renamed: dict[str, list[Path]] = defaultdict(list)
    if not source_dir.exists():
        return found, renamed
    duplicate_patterns = {filename: duplicate_download_pattern(filename) for filename in filenames}
    for path in source_dir.iterdir():
        if not path.is_file():
            continue
        if path.name in filenames:
            found[path.name].append(path)
            continue
        for filename, pattern in duplicate_patterns.items():
            if pattern.match(path.name):
                renamed[filename].append(path)
                break
    return found, renamed


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--shards", type=Path, default=DEFAULT_SHARDS)
    parser.add_argument("--source-dir", type=Path, default=DEFAULT_SOURCE_DIR)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    parser.add_argument("--write", action="store_true", help="Copy matching exports into expected shard paths.")
    args = parser.parse_args()

    shards = read_json(args.shards)
    expected = expected_exports(shards)
    matches, renamed_matches = find_sources(args.source_dir, {row["filename"] for row in expected})
    rows: list[dict[str, Any]] = []
    copied = 0
    for row in expected:
        destination = Path(row["expected_shard_export"])
        candidates = sorted(matches.get(row["filename"], []), key=lambda path: path.stat().st_mtime, reverse=True)
        renamed_candidates = sorted(
            renamed_matches.get(row["filename"], []), key=lambda path: path.stat().st_mtime, reverse=True
        )
        status = "already_present" if destination.exists() else "missing_source"
        selected_source = ""
        if renamed_candidates and not destination.exists():
            selected_source = str(renamed_candidates[0])
            status = "renamed_duplicate_source"
        elif candidates and not destination.exists():
            selected_source = str(candidates[0])
            status = "ready_to_copy" if len(candidates) == 1 else "ambiguous_multiple_sources"
        elif renamed_candidates:
            selected_source = str(renamed_candidates[0])
            status = "already_present_with_renamed_duplicates" if destination.exists() else status
        elif candidates:
            selected_source = str(candidates[0])
        if args.write and status == "ready_to_copy":
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(candidates[0], destination)
            copied += 1
            status = "copied"
        rows.append(
            {
                **row,
                "destination_exists": destination.exists(),
                "source_matches": len(candidates),
                "renamed_source_matches": len(renamed_candidates),
                "renamed_sources": [str(path) for path in renamed_candidates],
                "selected_source": selected_source,
                "status": status,
            }
        )

    ready_to_copy = sum(1 for row in rows if row["status"] == "ready_to_copy")
    missing_source = sum(1 for row in rows if row["status"] == "missing_source")
    ambiguous = sum(1 for row in rows if row["status"] == "ambiguous_multiple_sources")
    renamed_duplicates = sum(
        1
        for row in rows
        if row["status"] in {"renamed_duplicate_source", "already_present_with_renamed_duplicates"}
    )
    already_present = sum(1 for row in rows if row["status"] == "already_present")
    blocked = ambiguous + renamed_duplicates
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "mode": "write" if args.write else "dry_run",
        "status": "ok" if not blocked else "ambiguous_sources",
        "source_dir": str(args.source_dir),
        "expected_exports": len(rows),
        "already_present": already_present,
        "ready_to_copy": ready_to_copy,
        "copied": copied,
        "missing_source": missing_source,
        "ambiguous_multiple_sources": ambiguous,
        "renamed_duplicate_sources": renamed_duplicates,
        "rows": rows,
        "next_command": "python3 audio_cleaning/scripts/process_low_risk_label_exports.py --write",
        "counting_rule": "Importing exports only moves reviewer label files into expected paths. Hours still require merge/apply, policy gates, final packaging/promotion, and acceptance.",
        "source_artifacts": {"shards": str(args.shards)},
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md = [
        "# Low-risk shard export import",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        *line_table(
            ["Metric", "Value"],
            [
                ["mode", summary["mode"]],
                ["status", summary["status"]],
                ["source dir", summary["source_dir"]],
                ["expected exports", summary["expected_exports"]],
                ["already present", summary["already_present"]],
                ["ready to copy", summary["ready_to_copy"]],
                ["copied", summary["copied"]],
                ["missing source", summary["missing_source"]],
                ["ambiguous sources", summary["ambiguous_multiple_sources"]],
                ["renamed duplicate sources", summary["renamed_duplicate_sources"]],
            ],
        ),
        "",
        *line_table(
            ["Pack", "Shard", "Filename", "Status", "Source matches", "Renamed matches", "Selected source"],
            [
                [
                    row["pack"],
                    row["shard"],
                    row["filename"],
                    row["status"],
                    row["source_matches"],
                    row["renamed_source_matches"],
                    row["selected_source"],
                ]
                for row in rows
            ],
        ),
        "",
        "After imports are copied:",
        "",
        "```bash",
        summary["next_command"],
        "```",
        "",
        f"Counting rule: {summary['counting_rule']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)
    if summary["status"] != "ok":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
