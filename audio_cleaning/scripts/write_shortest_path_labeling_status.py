#!/usr/bin/env python3
"""Write current status for the shortest-path listening-label workflow."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_RUNBOOK = CATALOG / "shortest_path_labeling_runbook_20260614.json"
DEFAULT_REVIEW_INDEX = CATALOG / "listening_review_pack_index_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "shortest_path_labeling_status_20260614.json"
DEFAULT_OUT_MD = CATALOG / "shortest_path_labeling_status_20260614.md"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def resolve(path: str) -> Path:
    p = Path(path)
    if p.is_absolute():
        return p
    return ROOT.parent / p


def line_table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def has_any_label(row: dict[str, Any]) -> bool:
    label_fields = [
        "label_audio_clean",
        "label_text_match",
        "label_single_speaker",
        "label_speaker_suitable_tts",
        "notes",
    ]
    return any(str(row.get(field) or "").strip() for field in label_fields)


def exported_rows(path: Path, export_format: str) -> tuple[int, int]:
    if not path.exists():
        return 0, 0
    rows = read_jsonl(path) if export_format == "JSONL" else read_tsv(path)
    return len(rows), sum(1 for row in rows if has_any_label(row))


def pack_state(pack: dict[str, Any], index_row: dict[str, Any]) -> dict[str, Any]:
    export_path = resolve(pack["expected_exported_labels"])
    exported_count, exported_with_labels = exported_rows(export_path, pack["export_format"])
    labeled_rows = int(index_row.get("labeled_rows", 0))
    unlabeled_rows = int(index_row.get("unlabeled_rows", pack["rows"]))
    label_summary = index_row.get("label_summary", "")
    label_summary_exists = bool(index_row.get("label_summary_exists"))
    if label_summary and label_summary != "six per-lane listening_label_summary.json files":
        label_summary_exists = resolve(label_summary).exists()

    if unlabeled_rows == 0:
        status = "labels_complete"
        next_action = "refresh reports and close policy/final acceptance gates"
    elif export_path.exists() and exported_with_labels > 0 and labeled_rows == 0:
        status = "export_ready_to_apply"
        next_action = "run dry-run apply command, then write command from runbook"
    elif export_path.exists() and exported_with_labels > labeled_rows:
        status = "export_has_newer_labels"
        next_action = "apply exported labels and regenerate label summary"
    elif labeled_rows > 0:
        status = "partially_labeled"
        next_action = "continue labeling remaining rows"
    else:
        status = "waiting_for_export"
        next_action = "open review HTML, label rows, export labels"

    return {
        "order": pack["order"],
        "group": pack["group"],
        "pack_kind": pack["pack_kind"],
        "rows": int(pack["rows"]),
        "labeled_rows": labeled_rows,
        "unlabeled_rows": unlabeled_rows,
        "review_html": pack["review_html"],
        "review_html_exists": resolve(pack["review_html"]).exists(),
        "review_sheet": pack["review_sheet"],
        "review_sheet_exists": resolve(pack["review_sheet"]).exists(),
        "expected_exported_labels": pack["expected_exported_labels"],
        "export_format": pack["export_format"],
        "exported_labels_exists": export_path.exists(),
        "exported_rows": exported_count,
        "exported_rows_with_any_label": exported_with_labels,
        "label_summary": label_summary,
        "label_summary_exists": label_summary_exists,
        "missing_audio_files": int(pack.get("missing_audio_files", 0)),
        "status": status,
        "next_action": next_action,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runbook", type=Path, default=DEFAULT_RUNBOOK)
    parser.add_argument("--review-index", type=Path, default=DEFAULT_REVIEW_INDEX)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    runbook = read_json(args.runbook)
    review_index = read_json(args.review_index)
    index_rows = {
        (row["group"], row["pack_kind"]): row
        for row in review_index["rows"]
        if row.get("active_gate")
    }

    rows = [
        pack_state(pack, index_rows[(pack["group"], pack["pack_kind"])])
        for pack in runbook["packs"]
    ]
    total_rows = sum(row["rows"] for row in rows)
    labeled_rows = sum(row["labeled_rows"] for row in rows)
    unlabeled_rows = sum(row["unlabeled_rows"] for row in rows)
    exported_files_present = sum(1 for row in rows if row["exported_labels_exists"])
    exported_rows_with_labels = sum(row["exported_rows_with_any_label"] for row in rows)
    missing_review_html = sum(0 if row["review_html_exists"] else 1 for row in rows)
    missing_review_sheets = sum(0 if row["review_sheet_exists"] else 1 for row in rows)
    statuses = sorted({row["status"] for row in rows})
    overall_status = "complete" if unlabeled_rows == 0 else "waiting_for_labels"

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "overall_status": overall_status,
        "shortest_path_groups": runbook["shortest_path_groups"],
        "shortest_path_hours": runbook["shortest_path_hours"],
        "total_rows": total_rows,
        "labeled_rows": labeled_rows,
        "unlabeled_rows": unlabeled_rows,
        "exported_files_present": exported_files_present,
        "exported_rows_with_any_label": exported_rows_with_labels,
        "missing_review_html_files": missing_review_html,
        "missing_review_sheet_files": missing_review_sheets,
        "statuses": statuses,
        "rows": rows,
        "source_artifacts": {
            "runbook": str(args.runbook),
            "review_index": str(args.review_index),
        },
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Shortest-path labeling status",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        "## Summary",
        "",
        *line_table(
            ["Metric", "Value"],
            [
                ["overall status", overall_status],
                ["groups", ", ".join(summary["shortest_path_groups"])],
                ["unlockable hours", summary["shortest_path_hours"]],
                ["rows", total_rows],
                ["labeled rows", labeled_rows],
                ["unlabeled rows", unlabeled_rows],
                ["exported files present", exported_files_present],
                ["exported rows with any label", exported_rows_with_labels],
                ["missing review HTML files", missing_review_html],
                ["missing review sheets", missing_review_sheets],
                ["pack statuses", ", ".join(statuses)],
            ],
        ),
        "",
        "## Packs",
        "",
        *line_table(
            ["Order", "Group", "Pack", "Rows", "Labeled", "Unlabeled", "Export exists", "Export labeled rows", "Status", "Next action"],
            [
                [
                    row["order"],
                    row["group"],
                    row["pack_kind"],
                    row["rows"],
                    row["labeled_rows"],
                    row["unlabeled_rows"],
                    row["exported_labels_exists"],
                    row["exported_rows_with_any_label"],
                    row["status"],
                    row["next_action"],
                ]
                for row in rows
            ],
        ),
        "",
        "Counting rule: This tracks label workflow status only. Hours still count 0 until labels, policy gates, final promotion, and acceptance pass.",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)


if __name__ == "__main__":
    main()
