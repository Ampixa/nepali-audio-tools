#!/usr/bin/env python3
"""Build a human exception review UI from machine label prefill proposals."""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
PY = sys.executable
DEFAULT_PREFILL = CATALOG / "machine_label_prefill_plan_20260614.tsv"
DEFAULT_OUT_DIR = CATALOG / "machine_prefill_low_risk_review_20260614"
DEFAULT_OUT_JSON = CATALOG / "machine_prefill_exception_review_20260614.json"
DEFAULT_OUT_MD = CATALOG / "machine_prefill_exception_review_20260614.md"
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


def run(cmd: list[str]) -> dict[str, Any]:
    completed = subprocess.run(cmd, cwd=ROOT.parent, check=True, text=True, capture_output=True)
    return {"returncode": completed.returncode, "stdout": completed.stdout, "stderr": completed.stderr}


def normalize_bool(value: str) -> bool:
    return str(value).strip().lower() in {"1", "true", "yes", "y"}


def human_fields(row: dict[str, str]) -> list[str]:
    value = str(row.get("human_required_fields") or "").strip()
    return [field for field in value.split(",") if field]


def present_fields(row: dict[str, str]) -> list[str]:
    fields = ["label_audio_clean", "label_text_match", "label_single_speaker"]
    if row.get("label_speaker_suitable_tts_reason") != "field_not_present":
        fields.append("label_speaker_suitable_tts")
    return fields


def link_audio(row: dict[str, str], *, out_dir: Path, index: int) -> str:
    source = Path(row.get("audio_file") or "").resolve()
    link_dir = out_dir / "audio"
    link_dir.mkdir(parents=True, exist_ok=True)
    link = link_dir / f"{index:04d}_{source.name}"
    if source.exists():
        if link.exists() or link.is_symlink():
            link.unlink()
        try:
            link.hardlink_to(source)
        except OSError:
            shutil.copy2(source, link)
    return str(link)


def to_review_row(row: dict[str, str], *, exceptions_only: bool, out_dir: Path, index: int) -> dict[str, str]:
    out = dict(row)
    out["master_review_id"] = f"{row['pack']}:{row['id'] or row['row_index']}"
    out["lane"] = row["pack"]
    out["review_bucket"] = "machine_prefill_exception" if human_fields(row) else "machine_all_pass_proposal"
    out["audio_file"] = link_audio(row, out_dir=out_dir, index=index)
    out["local_audio_file"] = out["audio_file"]
    out["duration_sec"] = out.get("duration_sec", "")
    out["channel"] = out.get("pack", "")
    out["title"] = out.get("id", "")
    out["notes"] = ""
    for field in present_fields(row):
        if field in human_fields(row) and exceptions_only:
            out[field] = ""
        elif row.get(field) == "pass":
            out[field] = "pass"
        elif field in human_fields(row):
            out[field] = ""
        else:
            out[field] = row.get(field, "")
    return out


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
    parser.add_argument("--prefill", type=Path, default=DEFAULT_PREFILL)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    parser.add_argument("--audit-sample-rows", type=int, default=32)
    args = parser.parse_args()

    fieldnames, rows = read_tsv(args.prefill)
    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    extra_fields = [
        "master_review_id",
        "lane",
        "review_bucket",
        "duration_sec",
        "channel",
        "title",
        "notes",
    ]
    label_fields = [field for field in LABEL_FIELDS if field in fieldnames]
    output_fields = list(dict.fromkeys(extra_fields + fieldnames + label_fields))

    complete_rows = [
        to_review_row(row, exceptions_only=False, out_dir=out_dir, index=index)
        for index, row in enumerate(rows, start=1)
    ]
    exception_rows = [
        to_review_row(row, exceptions_only=True, out_dir=out_dir, index=index)
        for index, row in enumerate(rows, start=1)
        if human_fields(row)
    ]
    all_pass_rows = [
        to_review_row(row, exceptions_only=False, out_dir=out_dir, index=index)
        for index, row in enumerate(rows, start=1)
        if normalize_bool(row.get("machine_all_pass", ""))
    ]
    audit_rows = all_pass_rows[: args.audit_sample_rows]

    complete_tsv = out_dir / "machine_prefilled_complete_review_sheet.tsv"
    exception_tsv = out_dir / "human_exception_review_sheet.tsv"
    audit_tsv = out_dir / "machine_all_pass_audit_sample.tsv"
    exception_html = out_dir / "human_exception_review.html"
    exception_ui_json = out_dir / "human_exception_review_ui_summary.json"
    audit_html = out_dir / "machine_all_pass_audit_sample.html"
    audit_ui_json = out_dir / "machine_all_pass_audit_sample_ui_summary.json"

    write_tsv(complete_tsv, output_fields, complete_rows)
    write_tsv(exception_tsv, output_fields, exception_rows)
    write_tsv(audit_tsv, output_fields, audit_rows)

    exception_ui = run(
        [
            PY,
            str(ROOT / "scripts" / "build_tts_listening_review_ui.py"),
            "--master",
            str(exception_tsv),
            "--out-html",
            str(exception_html),
            "--out-json",
            str(exception_ui_json),
            "--title",
            "Machine-prefill Low-Risk Exceptions",
            "--export-filename",
            "machine_prefill_low_risk_exceptions.labeled.tsv",
        ]
    )
    audit_ui = run(
        [
            PY,
            str(ROOT / "scripts" / "build_tts_listening_review_ui.py"),
            "--master",
            str(audit_tsv),
            "--out-html",
            str(audit_html),
            "--out-json",
            str(audit_ui_json),
            "--title",
            "Machine All-Pass Audit Sample",
            "--export-filename",
            "machine_all_pass_audit_sample.labeled.tsv",
        ]
    )

    by_pack: dict[str, Counter[str]] = defaultdict(Counter)
    for row in rows:
        by_pack[row["pack"]]["rows"] += 1
        by_pack[row["pack"]]["machine_all_pass"] += normalize_bool(row.get("machine_all_pass", ""))
        by_pack[row["pack"]]["human_required_rows"] += bool(human_fields(row))
        by_pack[row["pack"]]["human_required_fields"] += int(row.get("human_required_field_count") or 0)

    exception_ui_summary = json.loads(exception_ui_json.read_text(encoding="utf-8"))
    audit_ui_summary = json.loads(audit_ui_json.read_text(encoding="utf-8"))
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready" if exception_ui_summary.get("status") == "ready" and audit_ui_summary.get("status") == "ready" else "blocked",
        "policy": "Proposal-only exception review. Do not apply machine-prefilled labels to clean-hour accounting without explicit acceptance policy.",
        "source_prefill": str(args.prefill),
        "rows": len(rows),
        "machine_prefilled_complete_rows": len(complete_rows),
        "human_exception_rows": len(exception_rows),
        "machine_all_pass_rows": len(all_pass_rows),
        "audit_sample_rows": len(audit_rows),
        "human_required_fields": sum(int(row.get("human_required_field_count") or 0) for row in rows),
        "exception_ui_status": exception_ui_summary.get("status"),
        "exception_missing_audio_files": exception_ui_summary.get("missing_audio_files", 0),
        "audit_ui_status": audit_ui_summary.get("status"),
        "audit_missing_audio_files": audit_ui_summary.get("missing_audio_files", 0),
        "complete_tsv": str(complete_tsv),
        "exception_tsv": str(exception_tsv),
        "exception_html": str(exception_html),
        "audit_tsv": str(audit_tsv),
        "audit_html": str(audit_html),
        "exception_export_filename": exception_ui_summary.get("export_filename", ""),
        "audit_export_filename": audit_ui_summary.get("export_filename", ""),
        "packs": [
            {
                "pack": pack,
                "rows": counts["rows"],
                "machine_all_pass_rows": counts["machine_all_pass"],
                "human_exception_rows": counts["human_required_rows"],
                "human_required_fields": counts["human_required_fields"],
            }
            for pack, counts in sorted(by_pack.items())
        ],
        "source_artifacts": {
            "prefill": str(args.prefill),
            "exception_ui": str(exception_ui_json),
            "audit_ui": str(audit_ui_json),
        },
        "ui_builder_stdout": {
            "exception": exception_ui["stdout"],
            "audit": audit_ui["stdout"],
        },
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Machine-prefill exception review",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        f"Status: **{summary['status']}**. Human exception rows: **{summary['human_exception_rows']}**. Machine all-pass rows: **{summary['machine_all_pass_rows']}**. Human field decisions remaining: **{summary['human_required_fields']}**.",
        f"Policy: {summary['policy']}",
        "",
        "## Files",
        "",
        *line_table(
            ["Item", "Path"],
            [
                ["exception review HTML", summary["exception_html"]],
                ["exception review TSV", summary["exception_tsv"]],
                ["complete machine-prefilled TSV", summary["complete_tsv"]],
                ["all-pass audit sample HTML", summary["audit_html"]],
                ["all-pass audit sample TSV", summary["audit_tsv"]],
            ],
        ),
        "",
        "## Packs",
        "",
        *line_table(
            ["Pack", "Rows", "Machine all-pass", "Human exception rows", "Human fields"],
            [
                [
                    row["pack"],
                    row["rows"],
                    row["machine_all_pass_rows"],
                    row["human_exception_rows"],
                    row["human_required_fields"],
                ]
                for row in summary["packs"]
            ],
        ),
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)
    if summary["status"] != "ready":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
