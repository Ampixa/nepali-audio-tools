#!/usr/bin/env python3
"""Dry-run focused low-risk label export/apply roundtrip on temp copies."""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
PY = sys.executable
DEFAULT_HANDOFF = CATALOG / "low_risk_labeling_handoff_20260614.json"
DEFAULT_WORK = CATALOG / "low_risk_label_apply_roundtrip_work_20260614"
DEFAULT_OUT_JSON = CATALOG / "low_risk_label_apply_roundtrip_audit_20260614.json"
DEFAULT_OUT_MD = CATALOG / "low_risk_label_apply_roundtrip_audit_20260614.md"
PASS_FIELDS = ["label_audio_clean", "label_text_match", "label_single_speaker", "label_speaker_suitable_tts"]


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_tsv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        return list(reader.fieldnames or []), list(reader)


def write_tsv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def label_rows(sheet: Path) -> tuple[list[str], list[dict[str, Any]]]:
    fieldnames, rows = read_tsv(sheet)
    out: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        for field in PASS_FIELDS:
            if field in fieldnames:
                item[field] = "pass"
        if "notes" in fieldnames:
            item["notes"] = "roundtrip_audit_pass"
        out.append(item)
    return fieldnames, out


def run(cmd: list[str]) -> dict[str, Any]:
    result = subprocess.run(cmd, cwd=ROOT.parent, text=True, capture_output=True, check=False)
    return {
        "command": cmd,
        "returncode": result.returncode,
        "stdout": result.stdout[-4000:],
        "stderr": result.stderr[-4000:],
    }


def apply_job(row: dict[str, Any], work: Path) -> dict[str, Any]:
    source_sheet = Path(row["review_sheet"])
    sheet_copy = work / row["name"] / "review_sheet.copy.tsv"
    sheet_copy.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source_sheet, sheet_copy)
    fields, labels = label_rows(source_sheet)
    export_path = work / row["name"] / Path(row["expected_export"]).name
    if export_path.suffix == ".jsonl":
        write_jsonl(export_path, labels)
    else:
        write_tsv(export_path, fields, labels)
    out_json = work / row["name"] / "apply_summary.json"
    result = run(
        [
            PY,
            str(ROOT / "scripts" / "apply_listening_labels_to_review_sheet.py"),
            "--review-sheet",
            str(sheet_copy),
            "--labels",
            str(export_path),
            "--out-json",
            str(out_json),
            "--write",
        ]
    )
    summary = read_json(out_json) if out_json.exists() else {}
    ok = (
        result["returncode"] == 0
        and summary.get("exported_rows_with_any_label") == row["low_risk_rows_required"]
        and summary.get("rows_to_update") == row["low_risk_rows_required"]
        and summary.get("missing_label_rows") == []
        and summary.get("duplicate_label_keys") == []
    )
    return {
        "name": row["name"],
        "source_sheet": str(source_sheet),
        "sheet_copy": str(sheet_copy),
        "synthetic_export": str(export_path),
        "expected_rows": row["low_risk_rows_required"],
        "returncode": result["returncode"],
        "exported_rows_with_any_label": summary.get("exported_rows_with_any_label"),
        "rows_to_update": summary.get("rows_to_update"),
        "missing_label_rows": summary.get("missing_label_rows", []),
        "duplicate_label_keys": summary.get("duplicate_label_keys", []),
        "updated_fields": summary.get("updated_fields", []),
        "status": "ok" if ok else "broken",
        "stdout_tail": result["stdout"],
        "stderr_tail": result["stderr"],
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
    parser.add_argument("--work-dir", type=Path, default=DEFAULT_WORK)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    handoff = read_json(args.handoff)
    if args.work_dir.exists():
        shutil.rmtree(args.work_dir)
    args.work_dir.mkdir(parents=True)
    rows = [apply_job(row, args.work_dir) for row in handoff["rows"]]
    broken = [row for row in rows if row["status"] != "ok"]
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ok" if not broken else "broken",
        "job_rows": len(rows),
        "ok_job_rows": sum(1 for row in rows if row["status"] == "ok"),
        "broken_job_rows": len(broken),
        "expected_label_rows": sum(row["expected_rows"] for row in rows),
        "rows_to_update": sum(int(row.get("rows_to_update") or 0) for row in rows),
        "missing_label_rows": sum(len(row["missing_label_rows"]) for row in rows),
        "duplicate_label_keys": sum(len(row["duplicate_label_keys"]) for row in rows),
        "jobs": rows,
        "counting_rule": "Synthetic pass labels are applied only to temp copies. This audit proves apply-key plumbing and counts 0 clean hours.",
        "source_artifacts": {"handoff": str(args.handoff)},
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Low-risk label apply roundtrip audit",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        *line_table(
            ["Metric", "Value"],
            [
                ["status", summary["status"]],
                ["jobs", summary["job_rows"]],
                ["ok jobs", summary["ok_job_rows"]],
                ["broken jobs", summary["broken_job_rows"]],
                ["expected label rows", summary["expected_label_rows"]],
                ["rows to update", summary["rows_to_update"]],
                ["missing label rows", summary["missing_label_rows"]],
                ["duplicate label keys", summary["duplicate_label_keys"]],
            ],
        ),
        "",
        *line_table(
            ["Pack", "Expected rows", "Rows to update", "Missing", "Duplicates", "Updated fields", "Status"],
            [
                [
                    row["name"],
                    row["expected_rows"],
                    row["rows_to_update"],
                    len(row["missing_label_rows"]),
                    len(row["duplicate_label_keys"]),
                    ",".join(row["updated_fields"]),
                    row["status"],
                ]
                for row in rows
            ],
        ),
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
