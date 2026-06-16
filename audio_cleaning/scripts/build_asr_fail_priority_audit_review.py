#!/usr/bin/env python3
"""Build a focused review UI for priority ASR-fail rows."""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import subprocess
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
PY = sys.executable
DEFAULT_PACKET_JSON = CATALOG / "asr_fail_audit_decision_packet_20260614.json"
DEFAULT_PACKET_TSV = CATALOG / "asr_fail_audit_decision_packet_20260614.tsv"
DEFAULT_OUT_DIR = CATALOG / "asr_fail_priority_audit_review_20260614"
DEFAULT_OUT_JSON = CATALOG / "asr_fail_priority_audit_review_20260614.json"
DEFAULT_OUT_MD = CATALOG / "asr_fail_priority_audit_review_20260614.md"
LABEL_FIELDS = [
    "label_audio_clean",
    "label_text_match",
    "label_single_speaker",
]


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def write_tsv(path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def line_table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def link_audio(source_path: str, out_dir: Path, index: int) -> str:
    source = Path(source_path)
    if not source.is_absolute():
        source = ROOT.parent / source
    source = source.resolve()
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


def run(cmd: list[str]) -> dict[str, Any]:
    completed = subprocess.run(cmd, cwd=ROOT.parent, check=True, text=True, capture_output=True)
    return {"returncode": completed.returncode, "stdout": completed.stdout, "stderr": completed.stderr}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--packet-json", type=Path, default=DEFAULT_PACKET_JSON)
    parser.add_argument("--packet-tsv", type=Path, default=DEFAULT_PACKET_TSV)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    packet = read_json(args.packet_json)
    packet_rows = read_tsv(args.packet_tsv)
    priority_limit = int(packet["first_audit_rows_needed_by_priority"])
    selected = packet_rows[:priority_limit]
    args.out_dir.mkdir(parents=True, exist_ok=True)

    rows: list[dict[str, str]] = []
    represented_hours = 0.0
    label_counter: Counter[str] = Counter()
    for index, row in enumerate(selected, start=1):
        represented_hours += float(row["represented_duration_hours"])
        human_fields = [field for field in row["human_required_fields"].split(",") if field]
        for field in human_fields:
            label_counter[field] += 1
        out = {
            "master_review_id": f"asr_fail_priority:{row['pack']}:{row['id']}",
            "lane": row["pack"],
            "review_bucket": row["audit_lane"],
            "audit_priority": row["audit_priority"],
            "audit_lane": row["audit_lane"],
            "pack": row["pack"],
            "row_index": row["row_index"],
            "id": row["id"],
            "duration_sec": row["sample_duration_sec"],
            "represented_duration_hours": row["represented_duration_hours"],
            "channel": row["pack"],
            "title": row["id"],
            "audio_file": link_audio(row["audio_file"], args.out_dir, index),
            "local_audio_file": "",
            "text": row["text"],
            "asr_bucket": row["asr_bucket"],
            "asr_cer": row["asr_cer"],
            "human_required_fields": row["human_required_fields"],
            "label_audio_clean": "" if "label_audio_clean" in human_fields else "pass",
            "label_text_match": "",
            "label_single_speaker": "pass",
            "notes": "",
        }
        out["local_audio_file"] = out["audio_file"]
        rows.append(out)

    fields = [
        "master_review_id",
        "lane",
        "review_bucket",
        "audit_priority",
        "audit_lane",
        "pack",
        "row_index",
        "id",
        "duration_sec",
        "represented_duration_hours",
        "channel",
        "title",
        "audio_file",
        "local_audio_file",
        "text",
        "asr_bucket",
        "asr_cer",
        "human_required_fields",
        "label_audio_clean",
        "label_text_match",
        "label_single_speaker",
        "notes",
    ]
    review_tsv = args.out_dir / "asr_fail_priority_audit_review_sheet.tsv"
    review_html = args.out_dir / "asr_fail_priority_audit_review.html"
    review_ui_json = args.out_dir / "asr_fail_priority_audit_review_ui_summary.json"
    write_tsv(review_tsv, fields, rows)
    ui = run(
        [
            PY,
            str(ROOT / "scripts" / "build_tts_listening_review_ui.py"),
            "--master",
            str(review_tsv),
            "--out-html",
            str(review_html),
            "--out-json",
            str(review_ui_json),
            "--title",
            "ASR-Fail Priority Audit",
            "--export-filename",
            "asr_fail_priority_audit.labeled.tsv",
        ]
    )
    ui_summary = read_json(review_ui_json)
    missing_audio = int(ui_summary.get("missing_audio_files", 0))
    status = "ready" if ui_summary.get("status") == "ready" and missing_audio == 0 else "blocked"
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": status,
        "packet_status": packet["status"],
        "review_rows": len(rows),
        "represented_hours": round(represented_hours, 6),
        "target_minimum_keep_hours": packet["minimum_asr_fail_hours_to_keep"],
        "represented_hours_margin": round(represented_hours - float(packet["minimum_asr_fail_hours_to_keep"]), 6),
        "field_counts": dict(label_counter),
        "missing_audio_files": missing_audio,
        "review_tsv": str(review_tsv),
        "review_html": str(review_html),
        "export_filename": ui_summary.get("export_filename", ""),
        "expected_export": str(review_html.parent / str(ui_summary.get("export_filename", ""))),
        "source_artifacts": {
            "packet_json": str(args.packet_json),
            "packet_tsv": str(args.packet_tsv),
            "ui_summary": str(review_ui_json),
        },
        "policy": "Focused audit for ASR-fail salvage. Labels here are not counted until merged through the main exception export/accounting path.",
        "ui_builder_stdout": ui["stdout"],
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md = [
        "# ASR-fail priority audit review",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        f"Status: **{summary['status']}**. Review rows: **{summary['review_rows']}**. Represented hours: **{summary['represented_hours']}h**. Margin over minimum keep target: **{summary['represented_hours_margin']}h**.",
        "",
        "## Field Counts",
        "",
        *line_table(["Field", "Rows"], [[field, count] for field, count in sorted(label_counter.items())]),
        "",
        "## Files",
        "",
        *line_table(
            ["Item", "Path"],
            [
                ["review HTML", summary["review_html"]],
                ["review TSV", summary["review_tsv"]],
                ["expected export", summary["expected_export"]],
            ],
        ),
        "",
        f"Policy: {summary['policy']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)
    print(review_tsv)
    print(review_html)


if __name__ == "__main__":
    main()
