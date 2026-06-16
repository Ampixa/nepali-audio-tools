#!/usr/bin/env python3
"""Write a no-duplicate single-human review sequence for low-risk TTS closure."""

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
DEFAULT_EXCEPTION_TSV = CATALOG / "asr_assisted_low_risk_review_20260614" / "human_exception_review_sheet.tsv"
DEFAULT_PRIORITY_TSV = CATALOG / "asr_fail_priority_audit_review_20260614" / "asr_fail_priority_audit_review_sheet.tsv"
DEFAULT_HOUR_TSV = CATALOG / "asr_assisted_hour_accounting_preview_20260614.tsv"
DEFAULT_AUDIO_COVERAGE_TSV = CATALOG / "background_noise_automation_coverage_20260614.tsv"
DEFAULT_OUT_DIR = CATALOG / "single_human_review_sequence_20260614"
DEFAULT_OUT_JSON = CATALOG / "single_human_review_sequence_20260614.json"
DEFAULT_OUT_MD = CATALOG / "single_human_review_sequence_20260614.md"
DEFAULT_OUT_TSV = CATALOG / "single_human_review_sequence_20260614.tsv"
LABEL_FIELDS = [
    "label_audio_clean",
    "label_text_match",
    "label_single_speaker",
    "label_speaker_suitable_tts",
]


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def write_tsv(path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def run(cmd: list[str]) -> dict[str, Any]:
    completed = subprocess.run(cmd, cwd=ROOT.parent, check=True, text=True, capture_output=True)
    return {"returncode": completed.returncode, "stdout": completed.stdout, "stderr": completed.stderr}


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


def key(row: dict[str, str]) -> tuple[str, str, str]:
    return (str(row.get("pack") or ""), str(row.get("row_index") or ""), str(row.get("id") or ""))


def fnum(row: dict[str, str], field: str) -> float:
    value = str(row.get(field) or "").strip()
    return float(value) if value else 0.0


def human_fields(row: dict[str, str]) -> list[str]:
    return [field for field in str(row.get("human_required_fields") or "").split(",") if field]


def hours(value: float) -> float:
    return round(value, 6)


def line_table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def stage_summary(rows: list[dict[str, str]]) -> dict[str, Any]:
    fields = Counter()
    packs = Counter()
    asr = Counter()
    audio = Counter()
    represented = 0.0
    for row in rows:
        represented += fnum(row, "represented_duration_hours")
        packs[row["pack"]] += 1
        if row.get("asr_bucket"):
            asr[row["asr_bucket"]] += 1
        if row.get("audio_bucket"):
            audio[row["audio_bucket"]] += 1
        for field in human_fields(row):
            fields[field] += 1
    return {
        "rows": len(rows),
        "represented_hours": hours(represented),
        "field_decisions": sum(fields.values()),
        "field_counts": dict(sorted(fields.items())),
        "pack_counts": dict(sorted(packs.items())),
        "asr_bucket_counts": dict(sorted(asr.items())),
        "audio_bucket_counts": dict(sorted(audio.items())),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--exception-tsv", type=Path, default=DEFAULT_EXCEPTION_TSV)
    parser.add_argument("--priority-tsv", type=Path, default=DEFAULT_PRIORITY_TSV)
    parser.add_argument("--hour-tsv", type=Path, default=DEFAULT_HOUR_TSV)
    parser.add_argument("--audio-coverage-tsv", type=Path, default=DEFAULT_AUDIO_COVERAGE_TSV)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    exception_rows = read_tsv(args.exception_tsv)
    priority_rows = read_tsv(args.priority_tsv)
    hour_by_key = {key(row): row for row in read_tsv(args.hour_tsv)}
    audio_by_key = {key(row): row for row in read_tsv(args.audio_coverage_tsv)}
    priority_keys = {key(row) for row in priority_rows}
    priority_order = {key(row): int(row.get("audit_priority") or index) for index, row in enumerate(priority_rows, start=1)}
    exception_by_key = {key(row): row for row in exception_rows}

    missing_priority_from_exception = sorted(priority_keys - set(exception_by_key))
    duplicate_keys = len(exception_rows) - len(exception_by_key)

    ordered_keys = sorted(priority_keys, key=lambda item: priority_order[item])
    ordered_keys.extend(key(row) for row in exception_rows if key(row) not in priority_keys)

    out_rows: list[dict[str, str]] = []
    review_rows: list[dict[str, str]] = []
    for sequence_index, item_key in enumerate(ordered_keys, start=1):
        row = dict(exception_by_key[item_key])
        hour = hour_by_key.get(item_key, {})
        audio = audio_by_key.get(item_key, {})
        stage = "stage_1_asr_fail_priority_salvage" if item_key in priority_keys else "stage_2_remaining_exception_queue"
        open_fields = set(human_fields(row))
        review_row = dict(row)
        review_row["master_review_id"] = f"{sequence_index:04d}:{stage}:{row['pack']}:{row['id']}"
        review_row["lane"] = stage
        review_row["review_bucket"] = stage
        review_row["sequence_index"] = str(sequence_index)
        review_row["stage"] = stage
        review_row["stage_priority"] = str(priority_order.get(item_key, ""))
        review_row["represented_duration_hours"] = hour.get("represented_duration_hours", "")
        review_row["duration_sec"] = hour.get("duration_sec") or row.get("duration_sec", "")
        review_row["audio_bucket"] = audio.get("audio_bucket", "")
        review_row["audio_reason"] = audio.get("audio_reason", "")
        review_row["audio_file"] = link_audio(row.get("audio_file", ""), args.out_dir, sequence_index)
        review_row["local_audio_file"] = review_row["audio_file"]
        for field in LABEL_FIELDS:
            if field in review_row:
                review_row[field] = "" if field in open_fields else review_row.get(field, "")
        review_rows.append(review_row)
        out_rows.append(
            {
                "sequence_index": str(sequence_index),
                "stage": stage,
                "stage_priority": str(priority_order.get(item_key, "")),
                "pack": row["pack"],
                "row_index": row["row_index"],
                "id": row["id"],
                "represented_duration_hours": hour.get("represented_duration_hours", ""),
                "duration_sec": hour.get("duration_sec") or row.get("duration_sec", ""),
                "human_required_fields": row.get("human_required_fields", ""),
                "human_required_field_count": row.get("human_required_field_count", ""),
                "asr_bucket": row.get("asr_bucket", ""),
                "asr_cer": row.get("asr_cer", ""),
                "audio_bucket": audio.get("audio_bucket", ""),
                "audio_reason": audio.get("audio_reason", ""),
                "audio_file": row.get("audio_file", ""),
                "text": row.get("text", ""),
            }
        )

    stage1_rows = [row for row in out_rows if row["stage"] == "stage_1_asr_fail_priority_salvage"]
    stage2_rows = [row for row in out_rows if row["stage"] == "stage_2_remaining_exception_queue"]
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready" if not missing_priority_from_exception and duplicate_keys == 0 else "needs_attention",
        "total_rows": len(out_rows),
        "total_field_decisions": sum(len(human_fields(row)) for row in out_rows),
        "total_represented_hours": hours(sum(fnum(row, "represented_duration_hours") for row in out_rows)),
        "priority_rows_are_subset_of_exception_queue": not missing_priority_from_exception,
        "missing_priority_from_exception_rows": len(missing_priority_from_exception),
        "duplicate_exception_keys": duplicate_keys,
        "stage_1": stage_summary(stage1_rows),
        "stage_2": stage_summary(stage2_rows),
        "out_tsv": str(args.out_tsv),
        "policy": "No-duplicate work sequence. Stage 1 rows are the ASR-fail salvage subset already present in the main ASR-assisted exception queue; do not label them twice.",
        "source_artifacts": {
            "exception_tsv": str(args.exception_tsv),
            "priority_tsv": str(args.priority_tsv),
            "hour_tsv": str(args.hour_tsv),
            "audio_coverage_tsv": str(args.audio_coverage_tsv),
        },
    }

    fields = [
        "sequence_index",
        "stage",
        "stage_priority",
        "pack",
        "row_index",
        "id",
        "represented_duration_hours",
        "duration_sec",
        "human_required_fields",
        "human_required_field_count",
        "asr_bucket",
        "asr_cer",
        "audio_bucket",
        "audio_reason",
        "audio_file",
        "text",
    ]
    args.out_tsv.parent.mkdir(parents=True, exist_ok=True)
    write_tsv(args.out_tsv, fields, out_rows)
    review_fields = list(
        dict.fromkeys(
            [
                "master_review_id",
                "lane",
                "review_bucket",
                "sequence_index",
                "stage",
                "stage_priority",
                "represented_duration_hours",
                "duration_sec",
                "channel",
                "title",
                "notes",
                "pack",
                "row_index",
                "id",
                "human_required_field_count",
                "human_required_fields",
                "label_audio_clean",
                "label_text_match",
                "label_single_speaker",
                "label_speaker_suitable_tts",
                "audio_bucket",
                "audio_reason",
                "audio_file",
                "local_audio_file",
                "text",
                "asr_bucket",
                "asr_cer",
                "asr_text",
            ]
        )
    )
    review_tsv = args.out_dir / "single_human_staged_review_sheet.tsv"
    review_html = args.out_dir / "single_human_staged_review.html"
    review_ui_json = args.out_dir / "single_human_staged_review_ui_summary.json"
    write_tsv(review_tsv, review_fields, review_rows)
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
            "Single-Human Staged TTS Review",
            "--export-filename",
            "single_human_staged_review.labeled.tsv",
        ]
    )
    ui_summary = json.loads(review_ui_json.read_text(encoding="utf-8"))
    if ui_summary.get("status") != "ready":
        summary["status"] = "needs_attention"
    summary["review_tsv"] = str(review_tsv)
    summary["review_html"] = str(review_html)
    summary["review_ui_status"] = ui_summary.get("status", "")
    summary["review_missing_audio_files"] = int(ui_summary.get("missing_audio_files", 0))
    summary["review_export_filename"] = ui_summary.get("export_filename", "")
    summary["expected_review_export"] = str(review_html.parent / str(ui_summary.get("export_filename", "")))
    summary["source_artifacts"]["review_ui"] = str(review_ui_json)
    summary["ui_builder_stdout"] = ui["stdout"]
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Single-human review sequence",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        f"Status: **{summary['status']}**. Total rows: **{summary['total_rows']}**. Total field decisions: **{summary['total_field_decisions']}**. Represented exception hours: **{summary['total_represented_hours']}h**.",
        "",
        "## Stages",
        "",
        *line_table(
            ["Stage", "Rows", "Fields", "Represented h", "Field counts"],
            [
                [
                    "1 ASR-fail priority salvage",
                    summary["stage_1"]["rows"],
                    summary["stage_1"]["field_decisions"],
                    summary["stage_1"]["represented_hours"],
                    json.dumps(summary["stage_1"]["field_counts"], ensure_ascii=False, sort_keys=True),
                ],
                [
                    "2 remaining exception queue",
                    summary["stage_2"]["rows"],
                    summary["stage_2"]["field_decisions"],
                    summary["stage_2"]["represented_hours"],
                    json.dumps(summary["stage_2"]["field_counts"], ensure_ascii=False, sort_keys=True),
                ],
            ],
        ),
        "",
        f"Priority subset is contained in exception queue: **{summary['priority_rows_are_subset_of_exception_queue']}**.",
        f"Duplicate exception keys: **{summary['duplicate_exception_keys']}**.",
        f"Sequence TSV: `{summary['out_tsv']}`",
        f"Review HTML: `{summary['review_html']}`",
        f"Expected review export: `{summary['expected_review_export']}`",
        "",
        f"Policy: {summary['policy']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)
    print(args.out_tsv)


if __name__ == "__main__":
    main()
