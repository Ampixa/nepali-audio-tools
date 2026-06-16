#!/usr/bin/env python3
"""Write the focused reviewer handoff for the current low-risk 1000h path."""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_MASTER_TTS = CATALOG / "tts_listening_master_queue_20260613.tsv"
DEFAULT_TTS_RISK = CATALOG / "k2_tts_audio_unique_prefinal_audio_quality_risk_rows_20260614.tsv"
DEFAULT_TTS_MASTER_UI = CATALOG / "tts_listening_master_review_20260613.json"
DEFAULT_TTS_BACKFILL_UI = CATALOG / "low_risk_backfill_review_packs_20260614" / "tts_low_risk_backfill" / "review_ui_summary.json"
DEFAULT_INDIC_STRICT = CATALOG / "k2_ai4bharat_indicvoices_r_strict_listening_review_pack_20260614" / "review_sheet.tsv"
DEFAULT_INDIC_RISK = CATALOG / "k2_ai4bharat_indicvoices_r_prefinal_audio_quality_risk_rows_20260614.tsv"
DEFAULT_INDIC_STRICT_UI = CATALOG / "k2_ai4bharat_indicvoices_r_strict_listening_review_pack_20260614" / "review_ui_summary.json"
DEFAULT_INDIC_BACKFILL_UI = CATALOG / "low_risk_backfill_review_packs_20260614" / "indicvoices_low_risk_backfill" / "review_ui_summary.json"
DEFAULT_YIELD = CATALOG / "risk_exclusion_label_yield_forecast_20260614.json"
DEFAULT_FOCUSED = CATALOG / "low_risk_focused_review_packs_20260614" / "low_risk_focused_review_packs_summary.json"
DEFAULT_OUT_JSON = CATALOG / "low_risk_labeling_handoff_20260614.json"
DEFAULT_OUT_MD = CATALOG / "low_risk_labeling_handoff_20260614.md"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def risk_ids(path: Path) -> set[str]:
    return {row["id"] for row in read_tsv(path)}


def resolve(path: str) -> Path:
    p = Path(path)
    if p.is_absolute():
        return p
    return ROOT.parent / p


def export_path(ui: dict[str, Any], fallback: Path | None = None) -> Path:
    html = resolve(str(ui["html"]))
    filename = str(ui.get("export_filename") or "")
    if filename:
        return html.parent / filename
    if fallback is not None:
        return fallback
    return html.with_suffix(".labeled.tsv")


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


def exported_count(path: Path) -> int:
    if not path.exists():
        return 0
    if path.suffix == ".jsonl":
        count = 0
        with path.open("r", encoding="utf-8") as f:
            for line in f:
                if line.strip() and has_any_label(json.loads(line)):
                    count += 1
        return count
    return sum(1 for row in read_tsv(path) if has_any_label(row))


def labeled_count(rows: list[dict[str, str]]) -> int:
    return sum(1 for row in rows if has_any_label(row))


def line_table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def pack(
    *,
    order: int,
    name: str,
    group: str,
    rows: list[dict[str, str]],
    low_risk_ids: set[str],
    review_sheet: Path,
    review_html: Path,
    export: Path,
    instruction: str,
) -> dict[str, Any]:
    ids = {row["id"] for row in rows}
    low_risk_rows = [row for row in rows if row["id"] in low_risk_ids]
    label_rows = labeled_count(low_risk_rows)
    export_labels = exported_count(export)
    status = "labels_complete" if label_rows == len(low_risk_rows) else "waiting_for_export"
    if export.exists() and export_labels > label_rows:
        status = "export_ready_to_apply"
    return {
        "order": order,
        "name": name,
        "group": group,
        "review_sheet": str(review_sheet),
        "review_html": str(review_html),
        "expected_export": str(export),
        "review_sheet_rows": len(rows),
        "low_risk_rows_required": len(low_risk_rows),
        "non_low_risk_rows_in_sheet": len(rows) - len(low_risk_rows),
        "labeled_low_risk_rows": label_rows,
        "unlabeled_low_risk_rows": len(low_risk_rows) - label_rows,
        "export_exists": export.exists(),
        "exported_rows_with_any_label": export_labels,
        "missing_review_html": not review_html.exists(),
        "missing_review_sheet": not review_sheet.exists(),
        "missing_expected_low_risk_ids": len(low_risk_ids - ids),
        "status": status,
        "review_instruction": instruction,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--master-tts", type=Path, default=DEFAULT_MASTER_TTS)
    parser.add_argument("--tts-risk", type=Path, default=DEFAULT_TTS_RISK)
    parser.add_argument("--tts-master-ui", type=Path, default=DEFAULT_TTS_MASTER_UI)
    parser.add_argument("--tts-backfill-ui", type=Path, default=DEFAULT_TTS_BACKFILL_UI)
    parser.add_argument("--indic-strict", type=Path, default=DEFAULT_INDIC_STRICT)
    parser.add_argument("--indic-risk", type=Path, default=DEFAULT_INDIC_RISK)
    parser.add_argument("--indic-strict-ui", type=Path, default=DEFAULT_INDIC_STRICT_UI)
    parser.add_argument("--indic-backfill-ui", type=Path, default=DEFAULT_INDIC_BACKFILL_UI)
    parser.add_argument("--yield-forecast", type=Path, default=DEFAULT_YIELD)
    parser.add_argument("--focused-review-packs", type=Path, default=DEFAULT_FOCUSED)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    tts_rows = read_tsv(args.master_tts)
    tts_risk = risk_ids(args.tts_risk)
    tts_low_risk_ids = {row["id"] for row in tts_rows if row["id"] not in tts_risk}
    indic_rows = read_tsv(args.indic_strict)
    indic_risk = risk_ids(args.indic_risk)
    indic_low_risk_ids = {row["id"] for row in indic_rows if row["id"] not in indic_risk}
    tts_backfill_ui = read_json(args.tts_backfill_ui)
    indic_backfill_ui = read_json(args.indic_backfill_ui)
    tts_backfill_sheet = resolve(tts_backfill_ui["master"])
    indic_backfill_sheet = resolve(indic_backfill_ui["master"])
    tts_backfill_rows = read_tsv(tts_backfill_sheet)
    indic_backfill_rows = read_tsv(indic_backfill_sheet)
    yield_forecast = read_json(args.yield_forecast)
    focused = read_json(args.focused_review_packs)
    focused_packs = focused["packs"]
    tts_focused = focused_packs["tts_existing_random_low_risk_subset"]
    indic_focused = focused_packs["indicvoices_existing_strict_low_risk_subset"]
    tts_focused_sheet = Path(tts_focused["review_sheet"])
    indic_focused_sheet = Path(indic_focused["review_sheet"])
    tts_focused_rows = read_tsv(tts_focused_sheet)
    indic_focused_rows = read_tsv(indic_focused_sheet)

    rows = [
        pack(
            order=1,
            name="tts_existing_random_low_risk_subset",
            group="risk_exclusion_tts_low_risk_slice",
            rows=tts_focused_rows,
            low_risk_ids={row["id"] for row in tts_focused_rows},
            review_sheet=tts_focused_sheet,
            review_html=Path(tts_focused["review_html"]),
            export=Path(tts_focused["expected_export"]),
            instruction="Label all 406 rows in this focused TTS low-risk-only pack. The 74 machine-risk rows from the original master sheet are intentionally excluded from the fastest accounting path.",
        ),
        pack(
            order=2,
            name="tts_low_risk_backfill",
            group="risk_exclusion_tts_low_risk_slice",
            rows=tts_backfill_rows,
            low_risk_ids={row["id"] for row in tts_backfill_rows},
            review_sheet=tts_backfill_sheet,
            review_html=resolve(tts_backfill_ui["html"]),
            export=export_path(tts_backfill_ui),
            instruction="Label all 74 rows; these replace the machine-risk rows excluded from the TTS low-risk acceptance path.",
        ),
        pack(
            order=3,
            name="indicvoices_existing_strict_low_risk_subset",
            group="risk_exclusion_indicvoices_low_risk_slice",
            rows=indic_focused_rows,
            low_risk_ids={row["id"] for row in indic_focused_rows},
            review_sheet=indic_focused_sheet,
            review_html=Path(indic_focused["review_html"]),
            export=Path(indic_focused["expected_export"]),
            instruction="Label all 130 rows in this focused IndicVoices low-risk-only pack. The 30 machine-risk rows from the original strict sheet are intentionally excluded from the fastest accounting path.",
        ),
        pack(
            order=4,
            name="indicvoices_low_risk_backfill",
            group="risk_exclusion_indicvoices_low_risk_slice",
            rows=indic_backfill_rows,
            low_risk_ids={row["id"] for row in indic_backfill_rows},
            review_sheet=indic_backfill_sheet,
            review_html=resolve(indic_backfill_ui["html"]),
            export=export_path(indic_backfill_ui),
            instruction="Label all 30 rows; these replace the machine-risk rows excluded from the IndicVoices low-risk acceptance path.",
        ),
    ]
    total_required = sum(row["low_risk_rows_required"] for row in rows)
    total_labeled = sum(row["labeled_low_risk_rows"] for row in rows)
    total_unlabeled = sum(row["unlabeled_low_risk_rows"] for row in rows)
    status_counts = Counter(row["status"] for row in rows)
    status = "labels_complete" if total_unlabeled == 0 else "waiting_for_exports"

    out = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": status,
        "accepted_clean_hours_now": yield_forecast["accepted_clean_hours_now"],
        "candidate_hours": yield_forecast["combined_low_risk_candidate_hours"],
        "required_keep_pct": yield_forecast["aggregate_required_keep_pct"],
        "preview_total_if_all_keep": yield_forecast["preview_total_if_all_keep"],
        "preview_surplus_if_all_keep": yield_forecast["preview_surplus_if_all_keep"],
        "required_low_risk_label_rows": total_required,
        "labeled_low_risk_rows": total_labeled,
        "unlabeled_low_risk_rows": total_unlabeled,
        "exported_files_present": sum(1 for row in rows if row["export_exists"]),
        "missing_review_html_files": sum(1 for row in rows if row["missing_review_html"]),
        "missing_review_sheet_files": sum(1 for row in rows if row["missing_review_sheet"]),
        "status_counts": dict(status_counts),
        "rows": rows,
        "excluded_from_fastest_path": [
            {
                "name": "tts_qc_risk_listening_pack",
                "reason": "machine-risk rows are excluded from the current low-risk package; review later if low-risk yield misses 1000h or for broader acceptance evidence",
            },
            {
                "name": "indicvoices_qc_risk_listening_pack",
                "reason": "machine-risk rows are excluded from the current low-risk package; review later if low-risk yield misses 1000h or for broader acceptance evidence",
            },
        ],
        "counting_rule": "Reviewer handoff only. Hours remain 0 until labels are exported/applied and policy/final accounting gates pass.",
        "source_artifacts": {
            "yield_forecast": str(args.yield_forecast),
            "master_tts": str(args.master_tts),
            "indic_strict": str(args.indic_strict),
            "tts_backfill_ui": str(args.tts_backfill_ui),
            "indic_backfill_ui": str(args.indic_backfill_ui),
            "focused_review_packs": str(args.focused_review_packs),
        },
    }
    args.out_json.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Low-risk labeling handoff",
        "",
        f"Generated: {out['generated_at']}",
        "",
        "## Summary",
        "",
        *line_table(
            ["Metric", "Value"],
            [
                ["status", out["status"]],
                ["candidate hours", out["candidate_hours"]],
                ["required keep rate", f"{out['required_keep_pct']}%"],
                ["preview total if all keep", out["preview_total_if_all_keep"]],
                ["preview surplus if all keep", out["preview_surplus_if_all_keep"]],
                ["required low-risk label rows", out["required_low_risk_label_rows"]],
                ["labeled low-risk rows", out["labeled_low_risk_rows"]],
                ["unlabeled low-risk rows", out["unlabeled_low_risk_rows"]],
                ["exported files present", out["exported_files_present"]],
                ["missing review HTML files", out["missing_review_html_files"]],
            ],
        ),
        "",
        "## Review Order",
        "",
        *line_table(
            ["Order", "Pack", "Sheet rows", "Required low-risk rows", "Non-low-risk rows", "Labeled", "Export exists", "Status", "Review HTML", "Expected export"],
            [
                [
                    row["order"],
                    row["name"],
                    row["review_sheet_rows"],
                    row["low_risk_rows_required"],
                    row["non_low_risk_rows_in_sheet"],
                    row["labeled_low_risk_rows"],
                    row["export_exists"],
                    row["status"],
                    row["review_html"],
                    row["expected_export"],
                ]
                for row in rows
            ],
        ),
        "",
        "## Reviewer Notes",
        "",
        *(f"- {row['name']}: {row['review_instruction']}" for row in rows),
        "",
        "## Not First For Fastest Path",
        "",
        *(f"- {row['name']}: {row['reason']}" for row in out["excluded_from_fastest_path"]),
        "",
        f"Counting rule: {out['counting_rule']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)


if __name__ == "__main__":
    main()
