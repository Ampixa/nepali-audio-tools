#!/usr/bin/env python3
"""Aggregate low-risk listening labels into a 1000h yield forecast."""

from __future__ import annotations

import argparse
import csv
import json
import math
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_MASTER_TTS = CATALOG / "tts_listening_master_queue_20260613.tsv"
DEFAULT_TTS_RISK = CATALOG / "k2_tts_audio_unique_prefinal_audio_quality_risk_rows_20260614.tsv"
DEFAULT_TTS_BACKFILL = CATALOG / "low_risk_backfill_review_packs_20260614" / "tts_low_risk_backfill" / "review_sheet.tsv"
DEFAULT_INDIC_STRICT = CATALOG / "k2_ai4bharat_indicvoices_r_strict_listening_review_pack_20260614" / "review_sheet.tsv"
DEFAULT_INDIC_RISK = CATALOG / "k2_ai4bharat_indicvoices_r_prefinal_audio_quality_risk_rows_20260614.tsv"
DEFAULT_INDIC_BACKFILL = CATALOG / "low_risk_backfill_review_packs_20260614" / "indicvoices_low_risk_backfill" / "review_sheet.tsv"
DEFAULT_ACCOUNTING_PREVIEW = CATALOG / "risk_exclusion_accounting_preview_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "risk_exclusion_label_yield_forecast_20260614.json"
DEFAULT_OUT_MD = CATALOG / "risk_exclusion_label_yield_forecast_20260614.md"

PASS_VALUES = {"1", "true", "yes", "y", "pass", "passes", "keep", "clean", "match", "single", "ok"}
FAIL_VALUES = {"0", "false", "no", "n", "fail", "fails", "reject", "bad", "dirty", "mismatch", "multi", "overlap"}
REVIEW_VALUES = {"review", "unsure", "maybe", "check", "needs_review"}


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def norm(value: Any) -> str:
    return str(value or "").strip().lower()


def label_state(value: Any) -> str:
    item = norm(value)
    if not item:
        return "unlabeled"
    if item in PASS_VALUES:
        return "pass"
    if item in FAIL_VALUES:
        return "fail"
    if item in REVIEW_VALUES:
        return "review"
    return "unknown"


def row_decision(row: dict[str, Any]) -> str:
    states = [
        label_state(row.get("label_audio_clean")),
        label_state(row.get("label_text_match")),
        label_state(row.get("label_single_speaker")),
    ]
    if "label_speaker_suitable_tts" in row:
        states.append(label_state(row.get("label_speaker_suitable_tts")))
    if any(state == "fail" for state in states):
        return "reject"
    if all(state == "pass" for state in states):
        return "keep"
    if any(state in {"review", "unknown"} for state in states):
        return "review"
    return "unlabeled"


def wilson(success: int, total: int, z: float = 1.96) -> tuple[float, float]:
    if total == 0:
        return 0.0, 0.0
    phat = success / total
    denom = 1 + z * z / total
    center = (phat + z * z / (2 * total)) / denom
    half = z * math.sqrt((phat * (1 - phat) + z * z / (4 * total)) / total) / denom
    return max(0.0, center - half), min(1.0, center + half)


def risk_ids(path: Path) -> set[str]:
    return {row["id"] for row in read_tsv(path)}


def summarize(name: str, rows: list[dict[str, str]], candidate_hours: float) -> dict[str, Any]:
    decisions = Counter(row_decision(row) for row in rows)
    labeled = decisions["keep"] + decisions["reject"] + decisions["review"]
    keep_rate = decisions["keep"] / labeled if labeled else 0.0
    low, high = wilson(decisions["keep"], labeled) if labeled else (0.0, 0.0)
    complete = decisions["unlabeled"] == 0 and decisions["review"] == 0
    return {
        "name": name,
        "candidate_hours": round(candidate_hours, 6),
        "review_rows": len(rows),
        "labeled_rows": labeled,
        "unlabeled_rows": decisions["unlabeled"],
        "keep_rows": decisions["keep"],
        "reject_rows": decisions["reject"],
        "review_rows_needing_resolution": decisions["review"],
        "keep_rate_labeled_rows": round(keep_rate, 6),
        "keep_rate_labeled_rows_wilson95": [round(low, 6), round(high, 6)],
        "projected_keep_hours_from_labeled_rate": round(candidate_hours * keep_rate, 6),
        "projected_keep_hours_wilson95": [round(candidate_hours * low, 6), round(candidate_hours * high, 6)],
        "complete_for_accounting": complete,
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
    parser.add_argument("--master-tts", type=Path, default=DEFAULT_MASTER_TTS)
    parser.add_argument("--tts-risk", type=Path, default=DEFAULT_TTS_RISK)
    parser.add_argument("--tts-backfill", type=Path, default=DEFAULT_TTS_BACKFILL)
    parser.add_argument("--indic-strict", type=Path, default=DEFAULT_INDIC_STRICT)
    parser.add_argument("--indic-risk", type=Path, default=DEFAULT_INDIC_RISK)
    parser.add_argument("--indic-backfill", type=Path, default=DEFAULT_INDIC_BACKFILL)
    parser.add_argument("--accounting-preview", type=Path, default=DEFAULT_ACCOUNTING_PREVIEW)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    accounting = read_json(args.accounting_preview)
    ledger_rows = {row["ledger_item"]: row for row in accounting["ledger_rows_template"]}
    tts_candidate_hours = float(ledger_rows["risk_exclusion_tts_low_risk_slice"]["hours"])
    indic_candidate_hours = float(ledger_rows["risk_exclusion_indicvoices_low_risk_slice"]["hours"])
    accepted_now = float(accounting["accepted_clean_hours_now"])
    gap = round(1000.0 - accepted_now, 6)
    combined_hours = round(tts_candidate_hours + indic_candidate_hours, 6)
    aggregate_required_keep_rate = round(gap / combined_hours, 6)

    tts_risk_ids = risk_ids(args.tts_risk)
    indic_risk_ids = risk_ids(args.indic_risk)
    tts_base_low_risk = [row for row in read_tsv(args.master_tts) if row.get("id") not in tts_risk_ids]
    tts_backfill = read_tsv(args.tts_backfill)
    indic_strict_low_risk = [row for row in read_tsv(args.indic_strict) if row.get("id") not in indic_risk_ids]
    indic_backfill = read_tsv(args.indic_backfill)
    tts_rows = tts_base_low_risk + tts_backfill
    indic_rows = indic_strict_low_risk + indic_backfill

    groups = [
        summarize("risk_exclusion_tts_low_risk_slice", tts_rows, tts_candidate_hours),
        summarize("risk_exclusion_indicvoices_low_risk_slice", indic_rows, indic_candidate_hours),
    ]
    labeled_hours_projection = round(sum(row["projected_keep_hours_from_labeled_rate"] for row in groups), 6)
    projected_total_from_labeled = round(accepted_now + labeled_hours_projection, 6)
    all_complete = all(row["complete_for_accounting"] for row in groups)
    enough_by_labeled_rate = projected_total_from_labeled >= 1000.0
    status = "ready_yield_sufficient" if all_complete and enough_by_labeled_rate else "waiting_for_labels"

    out = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": status,
        "accepted_clean_hours_now": accepted_now,
        "gap_hours": gap,
        "combined_low_risk_candidate_hours": combined_hours,
        "aggregate_required_keep_rate": aggregate_required_keep_rate,
        "aggregate_required_keep_pct": round(100.0 * aggregate_required_keep_rate, 3),
        "preview_total_if_all_keep": accounting["preview_total_hours_if_all_gates_close"],
        "preview_surplus_if_all_keep": accounting["preview_surplus_hours_if_all_gates_close"],
        "projected_total_from_labeled_rate": projected_total_from_labeled,
        "all_groups_complete_for_accounting": all_complete,
        "enough_by_labeled_rate": enough_by_labeled_rate,
        "groups": groups,
        "counted_clean_hours_added_now": 0.0,
        "known_holes": [
            "No labels are currently complete, so yield cannot be inferred yet.",
            "The low-risk route has only about 6.4h surplus if every low-risk candidate is kept.",
            "Reject/review labels in either source can push the package below 1000h unless offset by other accepted data.",
            "This forecast uses sampled review decisions; final accounting still requires explicit acceptance gates.",
        ],
        "counting_rule": "Forecast only. Counted hours remain 0 until labels, policy, final accounting, and report validation pass.",
        "source_artifacts": {
            "master_tts": str(args.master_tts),
            "tts_risk": str(args.tts_risk),
            "tts_backfill": str(args.tts_backfill),
            "indic_strict": str(args.indic_strict),
            "indic_risk": str(args.indic_risk),
            "indic_backfill": str(args.indic_backfill),
            "accounting_preview": str(args.accounting_preview),
        },
    }
    args.out_json.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Risk-exclusion label yield forecast",
        "",
        f"Generated: {out['generated_at']}",
        "",
        *line_table(
            ["Metric", "Value"],
            [
                ["status", out["status"]],
                ["accepted clean hours now", out["accepted_clean_hours_now"]],
                ["gap hours", out["gap_hours"]],
                ["combined low-risk candidate hours", out["combined_low_risk_candidate_hours"]],
                ["aggregate required keep rate", f"{out['aggregate_required_keep_pct']}%"],
                ["preview total if all keep", out["preview_total_if_all_keep"]],
                ["projected total from labeled rate", out["projected_total_from_labeled_rate"]],
                ["counted clean hours added now", out["counted_clean_hours_added_now"]],
            ],
        ),
        "",
        "## Groups",
        "",
        *line_table(
            ["Group", "Hours", "Rows", "Labeled", "Unlabeled", "Keep", "Reject", "Review", "Keep rate", "Complete"],
            [
                [
                    row["name"],
                    row["candidate_hours"],
                    row["review_rows"],
                    row["labeled_rows"],
                    row["unlabeled_rows"],
                    row["keep_rows"],
                    row["reject_rows"],
                    row["review_rows_needing_resolution"],
                    row["keep_rate_labeled_rows"],
                    row["complete_for_accounting"],
                ]
                for row in groups
            ],
        ),
        "",
        "## Known Holes",
        "",
        *[f"- {hole}" for hole in out["known_holes"]],
        "",
        f"Counting rule: {out['counting_rule']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)


if __name__ == "__main__":
    main()
