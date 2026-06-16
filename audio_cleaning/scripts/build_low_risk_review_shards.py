#!/usr/bin/env python3
"""Build optional smaller review shards for the fast low-risk labeling route."""

from __future__ import annotations

import argparse
import csv
import json
import math
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
PY = sys.executable
DEFAULT_HANDOFF = CATALOG / "low_risk_labeling_handoff_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "low_risk_review_shards_20260614.json"
DEFAULT_OUT_MD = CATALOG / "low_risk_review_shards_20260614.md"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_tsv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        return list(reader.fieldnames or []), list(reader)


def write_tsv(path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def chunks(rows: list[dict[str, str]], max_rows: int) -> list[list[dict[str, str]]]:
    if not rows:
        return []
    return [rows[index : index + max_rows] for index in range(0, len(rows), max_rows)]


def run(cmd: list[str]) -> None:
    subprocess.run(cmd, cwd=ROOT.parent, check=True)


def md_link(label: str, path: str | Path) -> str:
    return f"[{label}]({Path(path).resolve()})"


def build_pack_shards(pack: dict[str, Any], *, max_rows: int) -> dict[str, Any]:
    review_sheet = Path(pack["review_sheet"])
    pack_dir = review_sheet.parent
    fieldnames, rows = read_tsv(review_sheet)
    shard_rows = chunks(rows, max_rows)
    shards: list[dict[str, Any]] = []
    for idx, shard in enumerate(shard_rows, start=1):
        stem = f"{pack['name']}.shard{idx:02d}"
        shard_sheet = pack_dir / f"{stem}.tsv"
        shard_html = pack_dir / f"{stem}.html"
        shard_summary = pack_dir / f"{stem}.review_ui_summary.json"
        export_filename = f"{stem}.labeled.tsv"
        write_tsv(shard_sheet, fieldnames, shard)
        run(
            [
                PY,
                str(ROOT / "scripts" / "build_tts_listening_review_ui.py"),
                "--master",
                str(shard_sheet),
                "--out-html",
                str(shard_html),
                "--out-json",
                str(shard_summary),
                "--title",
                f"{pack['name']} shard {idx:02d}",
                "--export-filename",
                export_filename,
            ]
        )
        ui = read_json(shard_summary)
        shards.append(
            {
                "pack": pack["name"],
                "shard": idx,
                "rows": len(shard),
                "review_sheet": str(shard_sheet),
                "review_html": str(shard_html),
                "review_ui_summary": str(shard_summary),
                "expected_shard_export": str(pack_dir / export_filename),
                "ui_status": ui.get("status"),
                "missing_audio_files": ui.get("missing_audio_files", 0),
            }
        )
    return {
        "name": pack["name"],
        "canonical_expected_export": pack["expected_export"],
        "canonical_review_sheet": pack["review_sheet"],
        "rows": len(rows),
        "shard_rows": len(shards),
        "max_rows_per_shard": max_rows,
        "shards": shards,
    }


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
    parser.add_argument("--handoff", type=Path, default=DEFAULT_HANDOFF)
    parser.add_argument("--max-rows", type=int, default=80)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    handoff = read_json(args.handoff)
    packs = [build_pack_shards(row, max_rows=args.max_rows) for row in handoff["rows"]]
    flat_shards = [shard for pack in packs for shard in pack["shards"]]
    broken = [shard for shard in flat_shards if shard["ui_status"] != "ready" or shard["missing_audio_files"]]
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_for_parallel_review" if not broken else "broken",
        "max_rows_per_shard": args.max_rows,
        "pack_rows": len(packs),
        "shard_rows": len(flat_shards),
        "review_rows": sum(pack["rows"] for pack in packs),
        "broken_shards": len(broken),
        "packs": packs,
        "next_merge_command": "python3 audio_cleaning/scripts/merge_low_risk_review_shard_exports.py --write",
        "safe_process_command": "python3 audio_cleaning/scripts/process_low_risk_label_exports.py --write",
        "low_level_apply_command": "python3 audio_cleaning/scripts/apply_available_shortest_path_labels.py --write --refresh",
        "source_artifacts": {"handoff": str(args.handoff)},
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md_rows = []
    for pack in packs:
        for shard in pack["shards"]:
            md_rows.append(
                [
                    pack["name"],
                    shard["shard"],
                    shard["rows"],
                    md_link("review", shard["review_html"]),
                    shard["expected_shard_export"],
                    pack["canonical_expected_export"],
                ]
            )
    md = [
        "# Low-risk parallel review shards",
        "",
        f"Status: **{summary['status']}**. Shards: **{summary['shard_rows']}** over **{summary['review_rows']}** rows, max **{args.max_rows}** rows/shard.",
        "",
        *line_table(["Pack", "Shard", "Rows", "Review", "Expected shard export", "Canonical merged export"], md_rows),
        "",
        "After all ten shard exports exist in Downloads, run the safe processor:",
        "",
        "```bash",
        summary["safe_process_command"],
        "```",
        "",
        "Low-level merge/apply commands for debugging only:",
        "",
        "```bash",
        summary["next_merge_command"],
        summary["low_level_apply_command"],
        "```",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)
    if broken:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
