#!/usr/bin/env python3
"""Synthetic roundtrip audit for the machine-prefill exception export path."""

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
DEFAULT_EXCEPTION_SHEET = (
    CATALOG / "machine_prefill_low_risk_review_20260614" / "human_exception_review_sheet.tsv"
)
DEFAULT_PREFILL = CATALOG / "machine_label_prefill_plan_20260614.tsv"
DEFAULT_OUT_DIR = CATALOG / "machine_prefill_exception_roundtrip_20260614"
DEFAULT_OUT_JSON = CATALOG / "machine_prefill_exception_roundtrip_20260614.json"
DEFAULT_OUT_MD = CATALOG / "machine_prefill_exception_roundtrip_20260614.md"
LABEL_FIELDS = [
    "label_audio_clean",
    "label_text_match",
    "label_single_speaker",
    "label_speaker_suitable_tts",
]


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


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def run(cmd: list[str]) -> dict[str, Any]:
    result = subprocess.run(cmd, cwd=ROOT.parent, text=True, capture_output=True, check=False)
    return {
        "command": cmd,
        "returncode": result.returncode,
        "stdout": result.stdout[-4000:],
        "stderr": result.stderr[-4000:],
    }


def human_fields(row: dict[str, str]) -> list[str]:
    return [field for field in str(row.get("human_required_fields") or "").split(",") if field]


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
    parser.add_argument("--exception-sheet", type=Path, default=DEFAULT_EXCEPTION_SHEET)
    parser.add_argument("--prefill", type=Path, default=DEFAULT_PREFILL)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    fieldnames, rows = read_tsv(args.exception_sheet)
    synthetic_rows: list[dict[str, str]] = []
    synthetic_filled_fields = 0
    for row in rows:
        out = dict(row)
        for field in human_fields(row):
            if field in LABEL_FIELDS and not out.get(field):
                out[field] = "pass"
                synthetic_filled_fields += 1
        out["notes"] = "synthetic_roundtrip_do_not_use_for_acceptance"
        synthetic_rows.append(out)

    synthetic_export = args.out_dir / "synthetic_exception_export.labeled.tsv"
    preview_dir = args.out_dir / "preview_exports"
    process_json = args.out_dir / "process_summary.json"
    process_md = args.out_dir / "process_summary.md"
    write_tsv(synthetic_export, fieldnames, synthetic_rows)

    process_result = run(
        [
            PY,
            str(ROOT / "scripts" / "process_machine_prefill_exception_export.py"),
            "--prefill",
            str(args.prefill),
            "--exception-export",
            str(synthetic_export),
            "--out-dir",
            str(preview_dir),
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
    if process_result["returncode"] != 0:
        status = "process_failed"
    elif process_summary.get("status") != "ready_preview_exports":
        status = "unexpected_process_status"
    elif missing_preview_files:
        status = "missing_preview_files"

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": status,
        "exception_sheet": str(args.exception_sheet),
        "prefill": str(args.prefill),
        "synthetic_export": str(synthetic_export),
        "synthetic_rows": len(synthetic_rows),
        "synthetic_filled_fields": synthetic_filled_fields,
        "process_returncode": process_result["returncode"],
        "process_status": process_summary.get("status", ""),
        "process_output_rows": process_summary.get("output_rows", 0),
        "process_rows_with_any_label": process_summary.get("rows_with_any_label", 0),
        "process_missing_exception_rows": process_summary.get("missing_exception_rows", 0),
        "process_missing_human_fields": process_summary.get("missing_human_fields", 0),
        "preview_files": [str(path) for path in preview_files],
        "missing_preview_files": missing_preview_files,
        "process_result": process_result,
        "source_artifacts": {
            "exception_sheet": str(args.exception_sheet),
            "prefill": str(args.prefill),
            "process_summary": str(process_json),
        },
        "policy": "Synthetic labels are only for merge-path verification. Do not use this export for clean-hour acceptance.",
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Machine-prefill exception roundtrip audit",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        f"Status: **{summary['status']}**. Synthetic rows: **{summary['synthetic_rows']}**. Synthetic fields filled: **{summary['synthetic_filled_fields']}**.",
        f"Process status: **{summary['process_status']}**. Output rows: **{summary['process_output_rows']}**. Missing human fields: **{summary['process_missing_human_fields']}**.",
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
