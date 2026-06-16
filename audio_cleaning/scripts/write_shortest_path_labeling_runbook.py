#!/usr/bin/env python3
"""Write an actionable labeling runbook for the shortest 1000h path."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_REVIEW_INDEX = CATALOG / "listening_review_pack_index_20260614.json"
DEFAULT_FORECAST = CATALOG / "labeling_throughput_forecast_20260614.json"
DEFAULT_LOW_RISK_BACKFILL = CATALOG / "low_risk_backfill_review_packs_20260614" / "low_risk_backfill_summary.json"
DEFAULT_OUT_JSON = CATALOG / "shortest_path_labeling_runbook_20260614.json"
DEFAULT_OUT_MD = CATALOG / "shortest_path_labeling_runbook_20260614.md"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def line_table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def exported_label_path(row: dict[str, Any]) -> str:
    pack_dir = Path(row["pack_dir"])
    if row["group"] == "current_audio_unique_tts_silver" and row["pack_kind"] == "base_random_master":
        return str(CATALOG / "tts_listening_master_queue_20260613.labeled.tsv")
    if row["group"] == "AI4Bharat_IndicVoices_R_Nepali" and row["pack_kind"] == "strict_random":
        return str(pack_dir / "indicvoices_review_labels.jsonl")
    if row["group"] == "current_audio_unique_tts_silver" and row["pack_kind"] == "supplemental_qc_risk":
        return str(pack_dir / "tts_qc_risk_listening_pack_20260614.labeled.tsv")
    if row["group"] == "AI4Bharat_IndicVoices_R_Nepali" and row["pack_kind"] == "supplemental_qc_risk":
        return str(pack_dir / "k2_ai4bharat_indicvoices_r_qc_risk_listening_pack_20260614.labeled.tsv")
    return str(pack_dir / "review_labels.tsv")


def command_block(row: dict[str, Any], exported: str) -> list[str]:
    review_sheet = row["review_sheet"]
    label_summary = str(Path(row["pack_dir"]) / "listening_label_summary.json")
    total_hours = summary_projection_hours(row)
    if row["group"] == "current_audio_unique_tts_silver" and row["pack_kind"] == "base_random_master":
        return [
            f"python3 audio_cleaning/scripts/sync_tts_master_labels_to_source_sheets.py --master {exported}",
            f"python3 audio_cleaning/scripts/sync_tts_master_labels_to_source_sheets.py --master {exported} --write",
        ]
    return [
        (
            "python3 audio_cleaning/scripts/apply_listening_labels_to_review_sheet.py "
            f"--review-sheet {review_sheet} --labels {exported}"
        ),
        (
            "python3 audio_cleaning/scripts/apply_listening_labels_to_review_sheet.py "
            f"--review-sheet {review_sheet} --labels {exported} --write"
        ),
        (
            "python3 audio_cleaning/scripts/summarize_tts_listening_labels.py "
            f"--review-sheet {review_sheet} --total-hours {total_hours} --out-json {label_summary}"
        ),
    ]


def export_format(row: dict[str, Any]) -> str:
    if row["group"] == "AI4Bharat_IndicVoices_R_Nepali" and row["pack_kind"] == "strict_random":
        return "JSONL"
    return "TSV"


def summary_projection_hours(row: dict[str, Any]) -> float:
    if row["group"] == "current_audio_unique_tts_silver" and row["pack_kind"] == "supplemental_qc_risk":
        return 20.771058
    if row["group"] == "AI4Bharat_IndicVoices_R_Nepali" and row["pack_kind"] == "supplemental_qc_risk":
        return 25.15145
    return float(row["unlockable_hours"])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--review-index", type=Path, default=DEFAULT_REVIEW_INDEX)
    parser.add_argument("--forecast", type=Path, default=DEFAULT_FORECAST)
    parser.add_argument("--low-risk-backfill", type=Path, default=DEFAULT_LOW_RISK_BACKFILL)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    review_index = read_json(args.review_index)
    forecast = read_json(args.forecast)
    low_risk_backfill = read_json(args.low_risk_backfill) if args.low_risk_backfill.exists() else {}
    shortest_groups = review_index["shortest_path_groups"]
    group_order = {group: index for index, group in enumerate(shortest_groups)}
    pack_order = {
        "base_random_master": 0,
        "supplemental_qc_risk": 1,
        "strict_random": 0,
    }
    packs = [
        row
        for row in review_index["rows"]
        if row["active_gate"] and row["group"] in set(shortest_groups)
    ]
    packs.sort(key=lambda row: (group_order[row["group"]], pack_order.get(row["pack_kind"], 9)))

    action_packs = []
    for index, row in enumerate(packs, start=1):
        exported = exported_label_path(row)
        action_packs.append(
            {
                "order": index,
                "group": row["group"],
                "pack_kind": row["pack_kind"],
                "rows": row["unlabeled_rows"],
                "unlockable_hours": row["unlockable_hours"],
                "review_html": row["review_html"],
                "review_sheet": row["review_sheet"],
                "export_format": export_format(row),
                "expected_exported_labels": exported,
                "summary_projection_hours": summary_projection_hours(row),
                "missing_audio_files": row["missing_audio_files"],
                "commands_after_export": command_block(row, exported),
                "blockers": row["blocker_class"],
            }
        )

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "shortest_path_groups": shortest_groups,
        "shortest_path_rows": forecast["shortest_path_unlabeled_rows"],
        "shortest_path_hours": forecast["shortest_path_unlockable_hours"],
        "equal_yield_required_pct": forecast["equal_yield_required_pct"],
        "approx_keep_labels_needed_at_equal_yield": forecast["approx_keep_labels_needed_at_equal_yield"],
        "silver_full_then_indicvoices_required_pct": forecast["silver_full_then_indicvoices_required_pct"],
        "silver_full_then_indicvoices_approx_labels": forecast["silver_full_then_indicvoices_approx_labels"],
        "risk_exclusion_backfill": {
            "status": low_risk_backfill.get("status", ""),
            "total_rows": low_risk_backfill.get("total_backfill_rows", 0),
            "unlabeled_rows": low_risk_backfill.get("unlabeled_rows", 0),
            "tts_rows": low_risk_backfill.get("tts_backfill_rows", 0),
            "indicvoices_rows": low_risk_backfill.get("indic_backfill_rows", 0),
            "packs": low_risk_backfill.get("packs", {}),
        },
        "packs": action_packs,
        "acceptance_labels": [
            "label_audio_clean",
            "label_text_match",
            "label_single_speaker",
            "label_speaker_suitable_tts where present",
        ],
        "acceptance_rule": "Keep only if every present acceptance label is pass-like. Any fail-like label rejects the row. Review/unknown labels block final acceptance.",
        "available_label_apply_dry_run_command": "python3 audio_cleaning/scripts/apply_available_shortest_path_labels.py",
        "available_label_apply_write_command": "python3 audio_cleaning/scripts/apply_available_shortest_path_labels.py --write --refresh",
        "low_risk_shard_safe_process_command": "python3 audio_cleaning/scripts/process_low_risk_label_exports.py --write",
        "post_labeling_final_command": "python3 audio_cleaning/scripts/refresh_clean_audio_reports.py",
        "counting_rule": "This runbook makes labels actionable only. Hours still count 0 until labels, policy gates, final promotion, and acceptance pass.",
        "source_artifacts": {
            "review_index": str(args.review_index),
            "forecast": str(args.forecast),
            "low_risk_backfill": str(args.low_risk_backfill),
        },
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Shortest-path labeling runbook",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        "## Target",
        "",
        *line_table(
            ["Metric", "Value"],
            [
                ["groups", ", ".join(shortest_groups)],
                ["label rows", summary["shortest_path_rows"]],
                ["unlockable hours", summary["shortest_path_hours"]],
                ["equal-yield required keep rate", f"{summary['equal_yield_required_pct']}%"],
                ["approx keep labels at equal yield", summary["approx_keep_labels_needed_at_equal_yield"]],
                ["if silver fully accepted, IndicVoices keep rate", f"{summary['silver_full_then_indicvoices_required_pct']}%"],
                ["if silver fully accepted, IndicVoices keep labels", summary["silver_full_then_indicvoices_approx_labels"]],
            ],
        ),
        "",
        "## Pack Order",
        "",
        *line_table(
            ["Order", "Group", "Pack", "Rows", "Unlock h", "Summary h", "Export", "Missing audio", "Review HTML"],
            [
                [
                    row["order"],
                    row["group"],
                    row["pack_kind"],
                    row["rows"],
                    row["unlockable_hours"],
                    row["summary_projection_hours"],
                    row["export_format"],
                    row["missing_audio_files"],
                    row["review_html"],
                ]
                for row in action_packs
            ],
        ),
        "",
        "## Label Rule",
        "",
        f"{summary['acceptance_rule']} Generated captions are stable artifacts, but still need text-match checking for TTS-base quality.",
        "",
        "## One-Command Apply",
        "",
        "After exporting any reviewer label files, use the guarded batch apply command. It skips missing exports, applies only present exports, and refreshes status/report artifacts in write mode.",
        "For the current low-risk parallel shard route, use the stricter safe processor after all ten shard exports exist; it refuses partial shard sets before applying labels.",
        "",
        "Low-risk shard safe processor:",
        "",
        "```bash",
        summary["low_risk_shard_safe_process_command"],
        "```",
        "",
        "Dry-run:",
        "",
        "```bash",
        summary["available_label_apply_dry_run_command"],
        "```",
        "",
        "Write and refresh:",
        "",
        "```bash",
        summary["available_label_apply_write_command"],
        "```",
        "",
        "## Risk-Exclusion Backfill",
        "",
        f"If machine-risk rows are excluded instead of accepted, review the focused low-risk backfill packs as the alternate path. Backfill status is `{summary['risk_exclusion_backfill']['status']}` with **{summary['risk_exclusion_backfill']['total_rows']}** rows: **{summary['risk_exclusion_backfill']['tts_rows']}** TTS and **{summary['risk_exclusion_backfill']['indicvoices_rows']}** IndicVoices. These labels do not count hours by themselves.",
        "",
        *line_table(
            ["Pack", "Rows", "Review HTML", "Review sheet"],
            [
                [
                    name,
                    pack.get("sample_rows", ""),
                    pack.get("review_html", ""),
                    pack.get("review_sheet", ""),
                ]
                for name, pack in summary["risk_exclusion_backfill"]["packs"].items()
            ],
        ),
        "",
        "## Commands After Export",
        "",
    ]
    for row in action_packs:
        md.extend(
            [
                f"### {row['order']}. {row['group']} / {row['pack_kind']}",
                "",
                f"- Review HTML: `{row['review_html']}`",
                f"- Review sheet: `{row['review_sheet']}`",
                f"- Expected exported labels: `{row['expected_exported_labels']}`",
                f"- Export format: `{row['export_format']}`",
                "",
                "```bash",
                *row["commands_after_export"],
                "```",
                "",
            ]
        )
    md.extend(
        [
            "## Final Refresh",
            "",
            "```bash",
            summary["post_labeling_final_command"],
            "```",
            "",
            f"Counting rule: {summary['counting_rule']}",
            "",
        ]
    )
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)


if __name__ == "__main__":
    main()
