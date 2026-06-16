#!/usr/bin/env python3
"""Write status for the low-risk backfill review workflow."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_BACKFILL = CATALOG / "low_risk_backfill_review_packs_20260614" / "low_risk_backfill_summary.json"
DEFAULT_OUT_JSON = CATALOG / "low_risk_backfill_review_packs_20260614" / "low_risk_backfill_labeling_status.json"
DEFAULT_OUT_MD = CATALOG / "low_risk_backfill_review_packs_20260614" / "low_risk_backfill_labeling_status.md"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def has_any_label(row: dict[str, Any]) -> bool:
    return any(
        str(row.get(field) or "").strip()
        for field in [
            "label_audio_clean",
            "label_text_match",
            "label_single_speaker",
            "label_speaker_suitable_tts",
            "notes",
        ]
    )


def line_table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def expected_export(pack_name: str, pack: dict[str, Any]) -> Path:
    filename = (
        "tts_low_risk_backfill_20260614.labeled.tsv"
        if pack_name == "tts_low_risk_backfill"
        else "indicvoices_low_risk_backfill_20260614.labeled.tsv"
    )
    return Path(pack["pack_dir"]) / filename


def pack_status(pack_name: str, pack: dict[str, Any]) -> dict[str, Any]:
    label_summary = read_json(Path(pack["listening_label_summary"]))
    review_html = Path(pack["review_html"])
    review_sheet = Path(pack["review_sheet"])
    export_path = expected_export(pack_name, pack)
    exported_rows = read_tsv(export_path) if export_path.exists() else []
    exported_rows_with_labels = sum(1 for row in exported_rows if has_any_label(row))
    labeled_rows = int(label_summary["labeled_rows"])
    unlabeled_rows = int(label_summary["unlabeled_rows"])
    if unlabeled_rows == 0:
        status = "labels_complete"
        next_action = "refresh reports and evaluate risk-exclusion acceptance gates"
    elif export_path.exists() and exported_rows_with_labels > labeled_rows:
        status = "export_ready_to_apply"
        next_action = "apply exported labels to review sheet, summarize labels, then refresh reports"
    else:
        status = "waiting_for_export"
        next_action = "open review HTML, label rows, export TSV"
    return {
        "pack": pack_name,
        "rows": int(pack["sample_rows"]),
        "labeled_rows": labeled_rows,
        "unlabeled_rows": unlabeled_rows,
        "review_html": str(review_html),
        "review_html_exists": review_html.exists(),
        "review_sheet": str(review_sheet),
        "review_sheet_exists": review_sheet.exists(),
        "expected_exported_labels": str(export_path),
        "exported_labels_exists": export_path.exists(),
        "exported_rows": len(exported_rows),
        "exported_rows_with_any_label": exported_rows_with_labels,
        "missing_audio_files": int(pack["missing_audio_files"]),
        "label_summary": pack["listening_label_summary"],
        "status": status,
        "next_action": next_action,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--backfill", type=Path, default=DEFAULT_BACKFILL)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    backfill = read_json(args.backfill)
    rows = [pack_status(name, pack) for name, pack in backfill["packs"].items()]
    total_rows = sum(row["rows"] for row in rows)
    labeled_rows = sum(row["labeled_rows"] for row in rows)
    unlabeled_rows = sum(row["unlabeled_rows"] for row in rows)
    exported_files_present = sum(1 for row in rows if row["exported_labels_exists"])
    missing_audio = sum(row["missing_audio_files"] for row in rows)
    statuses = sorted({row["status"] for row in rows})
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "overall_status": "complete" if unlabeled_rows == 0 else "waiting_for_labels",
        "total_rows": total_rows,
        "labeled_rows": labeled_rows,
        "unlabeled_rows": unlabeled_rows,
        "exported_files_present": exported_files_present,
        "missing_audio_files": missing_audio,
        "statuses": statuses,
        "rows": rows,
        "counted_clean_hours": 0.0,
        "counting_rule": "Backfill labels support risk-exclusion acceptance only. This status counts 0 clean hours.",
        "source_artifacts": {"backfill": str(args.backfill)},
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Low-risk backfill labeling status",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        "## Summary",
        "",
        *line_table(
            ["Metric", "Value"],
            [
                ["overall status", summary["overall_status"]],
                ["rows", total_rows],
                ["labeled rows", labeled_rows],
                ["unlabeled rows", unlabeled_rows],
                ["exported files present", exported_files_present],
                ["missing audio files", missing_audio],
                ["pack statuses", ",".join(statuses)],
            ],
        ),
        "",
        "## Packs",
        "",
        *line_table(
            ["Pack", "Rows", "Labeled", "Unlabeled", "Export exists", "Status", "Next action"],
            [
                [
                    row["pack"],
                    row["rows"],
                    row["labeled_rows"],
                    row["unlabeled_rows"],
                    row["exported_labels_exists"],
                    row["status"],
                    row["next_action"],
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


if __name__ == "__main__":
    main()
