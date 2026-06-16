#!/usr/bin/env python3
"""Build a policy-optional reduced stop/go review after text-match waiver."""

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
DEFAULT_REVIEW_SHEET = CATALOG / "single_human_stop_go_review_20260614" / "single_human_stop_go_review_sheet.tsv"
DEFAULT_POLICY_IMPACT = CATALOG / "caption_stability_policy_impact_20260614.json"
DEFAULT_OUT_DIR = CATALOG / "caption_policy_reduced_stop_go_review_20260614"
DEFAULT_OUT_JSON = CATALOG / "caption_policy_reduced_stop_go_review_20260614.json"
DEFAULT_OUT_MD = CATALOG / "caption_policy_reduced_stop_go_review_20260614.md"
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


def relink_audio(source_path: str, out_dir: Path, queue_rank: str) -> str:
    source = Path(source_path).resolve()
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
    parser.add_argument("--review-sheet", type=Path, default=DEFAULT_REVIEW_SHEET)
    parser.add_argument("--policy-impact", type=Path, default=DEFAULT_POLICY_IMPACT)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    fieldnames, rows = read_tsv(args.review_sheet)
    impact = read_json(args.policy_impact)
    reduced_rows: list[dict[str, str]] = []
    waived_seed_rows: list[dict[str, str]] = []
    missing_audio_files = []

    for source_row in rows:
        row = dict(source_row)
        original_fields = human_fields(row)
        remaining_fields = [field for field in original_fields if field != "label_text_match"]
        if not original_fields:
            continue
        if "label_text_match" in original_fields:
            row["label_text_match"] = "pass"

        if not remaining_fields:
            row["human_required_fields"] = "label_text_match"
            row["human_required_field_count"] = "1"
            row["caption_policy_disposition"] = "seeded_text_match_pass"
            waived_seed_rows.append(row)
            continue

        row["human_required_fields"] = ",".join(remaining_fields)
        row["human_required_field_count"] = str(len(remaining_fields))
        row["caption_policy_disposition"] = "review_audio_or_tts_speaker_only"
        row["caption_policy_original_required_fields"] = ",".join(original_fields)
        row["caption_policy_text_match_seeded"] = "true" if "label_text_match" in original_fields else "false"
        row["audio_file"] = relink_audio(row.get("audio_file", ""), args.out_dir, row.get("queue_rank", "0"))
        row["local_audio_file"] = row["audio_file"]
        if not Path(row["audio_file"]).exists():
            missing_audio_files.append(row["audio_file"])
        for field in LABEL_FIELDS:
            if field in remaining_fields:
                row[field] = ""
        reduced_rows.append(row)

    extra_fields = [
        "caption_policy_disposition",
        "caption_policy_original_required_fields",
        "caption_policy_text_match_seeded",
    ]
    out_fields = list(dict.fromkeys(fieldnames[:1] + extra_fields + fieldnames[1:]))
    review_tsv = args.out_dir / "caption_policy_reduced_stop_go_review_sheet.tsv"
    review_html = args.out_dir / "caption_policy_reduced_stop_go_review.html"
    review_ui_json = args.out_dir / "review_ui_summary.json"
    expected_reduced_export = args.out_dir / "caption_policy_reduced_stop_go_review.labeled.tsv"
    waived_seed_tsv = args.out_dir / "caption_policy_text_match_seed_rows.tsv"
    combined_export_target = args.out_dir / "caption_policy_combined_exception_export.tsv"

    write_tsv(review_tsv, out_fields, reduced_rows)
    write_tsv(waived_seed_tsv, out_fields, waived_seed_rows)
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
            "Caption-Policy Reduced Stop/Go Review",
            "--export-filename",
            expected_reduced_export.name,
        ],
        cwd=ROOT.parent,
        check=True,
        text=True,
        capture_output=True,
    )
    ui_summary = read_json(review_ui_json)
    remaining_field_decisions = sum(len(human_fields(row)) for row in reduced_rows)
    waived_hours = sum(float(row.get("represented_duration_hours") or 0.0) for row in waived_seed_rows)
    remaining_hours = sum(float(row.get("represented_duration_hours") or 0.0) for row in reduced_rows)
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "policy_optional_review_ready_not_applied",
        "policy_name": impact["policy_name"],
        "policy_impact_status": impact["status"],
        "source_rows": len(rows),
        "reduced_review_rows": len(reduced_rows),
        "remaining_field_decisions": remaining_field_decisions,
        "remaining_represented_hours": round(remaining_hours, 6),
        "waived_text_match_seed_rows": len(waived_seed_rows),
        "waived_text_match_seed_hours": round(waived_hours, 6),
        "keep_needed_after_caption_policy_hours": impact["exception_keep_needed_after_caption_policy_hours"],
        "success_stop_remaining_index_if_all_reviewed_keep": impact[
            "success_stop_remaining_index_if_all_reviewed_keep"
        ],
        "success_stop_original_queue_rank_if_all_reviewed_keep": impact[
            "success_stop_original_queue_rank_if_all_reviewed_keep"
        ],
        "success_stop_remaining_field_decisions": impact["success_stop_remaining_field_decisions"],
        "review_tsv": str(review_tsv),
        "review_html": str(review_html),
        "review_ui_summary": str(review_ui_json),
        "expected_reduced_export": str(expected_reduced_export),
        "waived_seed_tsv": str(waived_seed_tsv),
        "combined_exception_export_target": str(combined_export_target),
        "ui_status": ui_summary["status"],
        "ui_missing_audio_files": ui_summary["missing_audio_files"],
        "missing_audio_files": missing_audio_files[:20],
        "review_ui_stdout": completed.stdout,
        "policy": "Policy-optional reduced UI only. It assumes explicit acceptance of stable/source captions as text-match evidence; it does not count hours or replace the conservative stop/go export.",
        "next_action_after_reduced_export": "Combine the reduced human export with caption_policy_text_match_seed_rows.tsv into caption_policy_combined_exception_export.tsv before feeding the standard exception export processor.",
        "source_artifacts": {
            "review_sheet": str(args.review_sheet),
            "policy_impact": str(args.policy_impact),
        },
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md = [
        "# Caption-policy reduced stop/go review",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        (
            f"Status: **{summary['status']}**. This is policy-optional and counts **0h** until the caption policy is explicitly accepted."
        ),
        (
            f"Reduced human review: **{summary['reduced_review_rows']}** rows / **{summary['remaining_field_decisions']}** fields / **{summary['remaining_represented_hours']}h**."
        ),
        (
            f"Text-match seed rows: **{summary['waived_text_match_seed_rows']}** rows / **{summary['waived_text_match_seed_hours']}h**."
        ),
        (
            f"Keep needed after caption policy: **{summary['keep_needed_after_caption_policy_hours']}h**. "
            f"Success checkpoint if all remaining rows pass: reduced row **{summary['success_stop_remaining_index_if_all_reviewed_keep']}**, "
            f"original queue rank **{summary['success_stop_original_queue_rank_if_all_reviewed_keep']}**, "
            f"after **{summary['success_stop_remaining_field_decisions']}** fields."
        ),
        "",
        "## Files",
        "",
        *line_table(
            ["Item", "Path"],
            [
                ["review HTML", summary["review_html"]],
                ["review TSV", summary["review_tsv"]],
                ["expected reduced export", summary["expected_reduced_export"]],
                ["text-match seed TSV", summary["waived_seed_tsv"]],
                ["combined export target", summary["combined_exception_export_target"]],
            ],
        ),
        "",
        "## Policy",
        "",
        summary["policy"],
        summary["next_action_after_reduced_export"],
    ]
    args.out_md.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(args.out_json)
    print(args.out_md)
    print(review_html)


if __name__ == "__main__":
    main()
