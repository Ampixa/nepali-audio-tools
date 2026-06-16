#!/usr/bin/env python3
"""Build a stop/go ordered single-human review sheet and HTML page."""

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
DEFAULT_STAGED_REVIEW = CATALOG / "single_human_review_sequence_20260614" / "single_human_staged_review_sheet.tsv"
DEFAULT_STOP_GO_QUEUE = CATALOG / "single_human_stop_go_queue_20260614.tsv"
DEFAULT_STOP_GO_SUMMARY = CATALOG / "single_human_stop_go_queue_20260614.json"
DEFAULT_OUT_DIR = CATALOG / "single_human_stop_go_review_20260614"
DEFAULT_OUT_JSON = CATALOG / "single_human_stop_go_review_20260614.json"
DEFAULT_OUT_MD = CATALOG / "single_human_stop_go_review_20260614.md"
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


def key(row: dict[str, str]) -> tuple[str, str, str]:
    return (row.get("pack", ""), row.get("row_index", ""), row.get("id", ""))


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


def link_audio(source_path: str, out_dir: Path, queue_rank: str) -> str:
    source = Path(source_path)
    if not source.is_absolute():
        source = (ROOT.parent / source).resolve()
    else:
        source = source.resolve()
    audio_dir = out_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    link = audio_dir / f"{int(queue_rank):04d}_{source.name}"
    if source.exists():
        if link.exists() or link.is_symlink():
            link.unlink()
        try:
            link.hardlink_to(source)
        except OSError:
            shutil.copy2(source, link)
    return str(link)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--staged-review", type=Path, default=DEFAULT_STAGED_REVIEW)
    parser.add_argument("--stop-go-queue", type=Path, default=DEFAULT_STOP_GO_QUEUE)
    parser.add_argument("--stop-go-summary", type=Path, default=DEFAULT_STOP_GO_SUMMARY)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    staged_fields, staged_rows = read_tsv(args.staged_review)
    queue_fields, queue_rows = read_tsv(args.stop_go_queue)
    stop_go = read_json(args.stop_go_summary)
    staged_by_key = {key(row): row for row in staged_rows}

    review_rows: list[dict[str, str]] = []
    missing_staged_rows = []
    for queue_row in queue_rows:
        staged = staged_by_key.get(key(queue_row))
        if staged is None:
            missing_staged_rows.append(queue_row)
            continue
        row = dict(staged)
        queue_rank = queue_row["queue_rank"]
        row["master_review_id"] = f"{int(queue_rank):04d}:stop_go:{row['stage']}:{row['pack']}:{row['id']}"
        row["lane"] = queue_row["risk_bucket"]
        row["review_bucket"] = queue_row["risk_bucket"]
        row["queue_rank"] = queue_rank
        row["original_sequence_index"] = row.get("sequence_index", "")
        row["sequence_index"] = queue_rank
        row["risk_bucket"] = queue_row["risk_bucket"]
        row["hours_per_field"] = queue_row["hours_per_field"]
        row["cumulative_if_all_reviewed_keep_hours"] = queue_row["cumulative_if_all_reviewed_keep_hours"]
        row["cumulative_if_all_reviewed_reject_hours"] = queue_row["cumulative_if_all_reviewed_reject_hours"]
        row["success_if_keep_through_here"] = queue_row["success_if_keep_through_here"]
        row["fallback_if_reject_through_here"] = queue_row["fallback_if_reject_through_here"]
        row["secondary_noise_bucket"] = queue_row.get("secondary_noise_bucket", "")
        row["secondary_noise_flags"] = queue_row.get("secondary_noise_flags", "")
        row["secondary_noise_flag_count"] = queue_row.get("secondary_noise_flag_count", "")
        row["stop_go_exception_keep_needed_hours"] = str(stop_go["exception_keep_needed_after_machine_all_pass_hours"])
        row["stop_go_reject_budget_hours"] = str(stop_go["reject_budget_hours"])
        row["stop_go_machine_all_pass_hours"] = str(stop_go["machine_all_pass_represented_hours"])
        row["audio_file"] = link_audio(row.get("audio_file", ""), args.out_dir, queue_rank)
        row["local_audio_file"] = row["audio_file"]
        row["notes"] = row.get("notes", "")
        # Keep only actually open fields blank; preserve machine-prefilled pass fields.
        open_fields = set(human_fields(row))
        for field in LABEL_FIELDS:
            if field in row and field in open_fields:
                row[field] = ""
        review_rows.append(row)

    extra_fields = [
        "queue_rank",
        "original_sequence_index",
        "risk_bucket",
        "hours_per_field",
        "cumulative_if_all_reviewed_keep_hours",
        "cumulative_if_all_reviewed_reject_hours",
        "success_if_keep_through_here",
        "fallback_if_reject_through_here",
        "secondary_noise_bucket",
        "secondary_noise_flags",
        "secondary_noise_flag_count",
        "stop_go_exception_keep_needed_hours",
        "stop_go_reject_budget_hours",
        "stop_go_machine_all_pass_hours",
    ]
    review_fields = list(dict.fromkeys(staged_fields[:1] + extra_fields + staged_fields[1:]))
    review_tsv = args.out_dir / "single_human_stop_go_review_sheet.tsv"
    review_html = args.out_dir / "single_human_stop_go_review.html"
    review_ui_json = args.out_dir / "review_ui_summary.json"
    export_filename = "single_human_stop_go_review.labeled.tsv"
    expected_export = args.out_dir / export_filename

    write_tsv(review_tsv, review_fields, review_rows)
    completed = subprocess.run(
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
            "Single-Human Stop/Go Review",
            "--export-filename",
            export_filename,
        ],
        cwd=ROOT.parent,
        check=True,
        text=True,
        capture_output=True,
    )
    ui_summary = read_json(review_ui_json)
    open_field_decisions = sum(len(human_fields(row)) for row in review_rows)
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready" if ui_summary["status"] == "ready" and not missing_staged_rows else "needs_attention",
        "review_rows": len(review_rows),
        "open_field_decisions": open_field_decisions,
        "missing_staged_rows": len(missing_staged_rows),
        "review_tsv": str(review_tsv),
        "review_html": str(review_html),
        "review_ui_summary": str(review_ui_json),
        "expected_review_export": str(expected_export),
        "export_filename": export_filename,
        "ui_status": ui_summary["status"],
        "ui_missing_audio_files": ui_summary["missing_audio_files"],
        "machine_all_pass_represented_hours": stop_go["machine_all_pass_represented_hours"],
        "exception_keep_needed_after_machine_all_pass_hours": stop_go[
            "exception_keep_needed_after_machine_all_pass_hours"
        ],
        "success_stop_index_if_all_reviewed_keep": stop_go["success_stop_index_if_all_reviewed_keep"],
        "queue_review_fields_through_success_stop": stop_go["queue_review_fields_through_success_stop"],
        "fallback_trigger_index_if_all_reviewed_reject": stop_go["fallback_trigger_index_if_all_reviewed_reject"],
        "fallback_trigger_cumulative_reject_hours": stop_go["fallback_trigger_cumulative_reject_hours"],
        "review_ui_stdout": completed.stdout,
        "policy": "Stop/go UI is an alternate ordering of the same single-human exception rows. Export can be fed to the existing machine-prefill exception processor because pack,row_index,id are preserved.",
        "source_artifacts": {
            "staged_review": str(args.staged_review),
            "stop_go_queue": str(args.stop_go_queue),
            "stop_go_summary": str(args.stop_go_summary),
        },
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Single-human stop/go review UI",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        f"Status: **{summary['status']}**. Rows: **{summary['review_rows']}**. Open decisions: **{summary['open_field_decisions']}**. Missing staged rows: **{summary['missing_staged_rows']}**.",
        f"UI status: **{summary['ui_status']}**. Missing audio files: **{summary['ui_missing_audio_files']}**.",
        f"Machine all-pass represented hours: **{summary['machine_all_pass_represented_hours']}h**. Exception keep needed: **{summary['exception_keep_needed_after_machine_all_pass_hours']}h**.",
        f"Success checkpoint: row **{summary['success_stop_index_if_all_reviewed_keep']}** / **{summary['queue_review_fields_through_success_stop']}** fields. Fallback trigger: row **{summary['fallback_trigger_index_if_all_reviewed_reject']}** if rejects reach **{summary['fallback_trigger_cumulative_reject_hours']}h**.",
        "",
        "## Files",
        "",
        *line_table(
            ["Item", "Path"],
            [
                ["review HTML", summary["review_html"]],
                ["review TSV", summary["review_tsv"]],
                ["expected export", summary["expected_review_export"]],
            ],
        ),
        "",
        f"Policy: {summary['policy']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)
    print(review_html)


if __name__ == "__main__":
    main()
