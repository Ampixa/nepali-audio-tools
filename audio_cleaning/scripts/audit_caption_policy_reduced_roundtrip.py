#!/usr/bin/env python3
"""Synthetic roundtrip audit for the caption-policy reduced stop/go path."""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
PY = sys.executable
DEFAULT_REDUCED_REVIEW = CATALOG / "caption_policy_reduced_stop_go_review_20260614.json"
DEFAULT_PREFILL = CATALOG / "asr_assisted_machine_label_prefill_20260614.tsv"
DEFAULT_OUT_DIR = CATALOG / "caption_policy_reduced_roundtrip_20260614"
DEFAULT_OUT_JSON = CATALOG / "caption_policy_reduced_roundtrip_20260614.json"
DEFAULT_OUT_MD = CATALOG / "caption_policy_reduced_roundtrip_20260614.md"
LABEL_FIELDS = [
    "label_audio_clean",
    "label_text_match",
    "label_single_speaker",
    "label_speaker_suitable_tts",
]


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_tsv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        return list(reader.fieldnames or []), list(reader)


def write_tsv(path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def human_fields(row: dict[str, str]) -> list[str]:
    return [field for field in str(row.get("human_required_fields") or "").split(",") if field]


def run(cmd: list[str]) -> dict[str, Any]:
    result = subprocess.run(cmd, cwd=ROOT.parent, text=True, capture_output=True, check=False)
    return {
        "command": cmd,
        "returncode": result.returncode,
        "stdout": result.stdout[-4000:],
        "stderr": result.stderr[-4000:],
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
    parser.add_argument("--reduced-review", type=Path, default=DEFAULT_REDUCED_REVIEW)
    parser.add_argument("--prefill", type=Path, default=DEFAULT_PREFILL)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    reduced_review = read_json(args.reduced_review)
    review_tsv = Path(reduced_review["review_tsv"])
    fieldnames, rows = read_tsv(review_tsv)
    synthetic_rows: list[dict[str, str]] = []
    synthetic_filled_fields = 0
    for row in rows:
        out = dict(row)
        for field in human_fields(row):
            if field in LABEL_FIELDS and not str(out.get(field) or "").strip():
                out[field] = "pass"
                synthetic_filled_fields += 1
        out["notes"] = "synthetic_caption_policy_roundtrip_do_not_use_for_acceptance"
        synthetic_rows.append(out)

    synthetic_reduced_export = args.out_dir / "synthetic_caption_policy_reduced_export.labeled.tsv"
    combine_json = args.out_dir / "combine_summary.json"
    combine_md = args.out_dir / "combine_summary.md"
    combined_export = args.out_dir / "synthetic_caption_policy_combined_exception_export.tsv"
    process_preview_dir = args.out_dir / "process_preview_exports"
    process_json = args.out_dir / "process_summary.json"
    process_md = args.out_dir / "process_summary.md"
    write_tsv(synthetic_reduced_export, fieldnames, synthetic_rows)

    combine_result = run(
        [
            PY,
            str(ROOT / "scripts" / "combine_caption_policy_reduced_export.py"),
            "--reduced-review",
            str(args.reduced_review),
            "--reduced-export",
            str(synthetic_reduced_export),
            "--combined-export",
            str(combined_export),
            "--out-json",
            str(combine_json),
            "--out-md",
            str(combine_md),
        ]
    )
    combine_summary = read_json(combine_json) if combine_json.exists() else {}

    process_result = run(
        [
            PY,
            str(ROOT / "scripts" / "process_machine_prefill_exception_export.py"),
            "--prefill",
            str(args.prefill),
            "--exception-export",
            str(combined_export),
            "--out-dir",
            str(process_preview_dir),
            "--out-json",
            str(process_json),
            "--out-md",
            str(process_md),
            "--write-preview",
        ]
    )
    process_summary = read_json(process_json) if process_json.exists() else {}
    preview_files = [Path(row["preview_export"]) for row in process_summary.get("packs", [])]
    missing_preview_files = [str(path) for path in preview_files if not path.exists()]

    status = "ok"
    if combine_result["returncode"] != 0:
        status = "combine_failed"
    elif combine_summary.get("status") != "combined_export_ready":
        status = "unexpected_combine_status"
    elif process_result["returncode"] != 0:
        status = "process_failed"
    elif process_summary.get("status") != "ready_preview_exports":
        status = "unexpected_process_status"
    elif missing_preview_files:
        status = "missing_preview_files"

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": status,
        "policy_name": reduced_review["policy_name"],
        "reduced_review": str(args.reduced_review),
        "prefill": str(args.prefill),
        "synthetic_reduced_export": str(synthetic_reduced_export),
        "synthetic_reduced_rows": len(synthetic_rows),
        "synthetic_filled_fields": synthetic_filled_fields,
        "combine_returncode": combine_result["returncode"],
        "combine_status": combine_summary.get("status", ""),
        "combine_seed_rows": combine_summary.get("seed_rows", 0),
        "combine_reduced_export_rows": combine_summary.get("reduced_export_rows", 0),
        "combine_combined_rows": combine_summary.get("combined_rows", 0),
        "combine_expected_combined_rows": combine_summary.get("expected_combined_rows", 0),
        "combined_export": str(combined_export),
        "combined_export_exists": combined_export.exists(),
        "process_returncode": process_result["returncode"],
        "process_status": process_summary.get("status", ""),
        "process_output_rows": process_summary.get("output_rows", 0),
        "process_rows_with_any_label": process_summary.get("rows_with_any_label", 0),
        "process_missing_exception_rows": process_summary.get("missing_exception_rows", 0),
        "process_missing_human_fields": process_summary.get("missing_human_fields", 0),
        "preview_files": [str(path) for path in preview_files],
        "missing_preview_files": missing_preview_files,
        "combine_result": combine_result,
        "process_result": process_result,
        "policy": "Synthetic roundtrip only. Do not use generated labels or exports for clean-hour acceptance.",
        "source_artifacts": {
            "reduced_review": str(args.reduced_review),
            "prefill": str(args.prefill),
            "combine_summary": str(combine_json),
            "process_summary": str(process_json),
        },
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Caption-policy reduced roundtrip audit",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        (
            f"Status: **{summary['status']}**. Synthetic reduced rows: **{summary['synthetic_reduced_rows']}**. "
            f"Synthetic fields filled: **{summary['synthetic_filled_fields']}**."
        ),
        (
            f"Combine status: **{summary['combine_status']}**. Combined rows: "
            f"**{summary['combine_combined_rows']} / {summary['combine_expected_combined_rows']}**."
        ),
        (
            f"Process status: **{summary['process_status']}**. Output rows: **{summary['process_output_rows']}**. "
            f"Missing fields: **{summary['process_missing_human_fields']}**."
        ),
        "",
        *line_table(
            ["Preview file", "Exists"],
            [[str(path), path.exists()] for path in preview_files],
        ),
        "",
        f"Policy: {summary['policy']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)
    if status != "ok":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
