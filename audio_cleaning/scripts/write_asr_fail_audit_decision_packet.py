#!/usr/bin/env python3
"""Write an ASR-fail audit packet for preserving the 1000h route."""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_ACCOUNTING_TSV = CATALOG / "asr_assisted_hour_accounting_preview_20260614.tsv"
DEFAULT_ACCOUNTING_JSON = CATALOG / "asr_assisted_hour_accounting_preview_20260614.json"
DEFAULT_EXCEPTION_SHEET = CATALOG / "asr_assisted_low_risk_review_20260614" / "human_exception_review_sheet.tsv"
DEFAULT_OUT_JSON = CATALOG / "asr_fail_audit_decision_packet_20260614.json"
DEFAULT_OUT_MD = CATALOG / "asr_fail_audit_decision_packet_20260614.md"
DEFAULT_OUT_TSV = CATALOG / "asr_fail_audit_decision_packet_20260614.tsv"
TARGET_HOURS = 1000.0


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def key(row: dict[str, str]) -> tuple[str, str, str]:
    return (row.get("pack", ""), row.get("row_index", ""), row.get("id", ""))


def num(row: dict[str, str], field: str) -> float:
    try:
        return float(row.get(field) or 0.0)
    except ValueError:
        return 0.0


def line_table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def priority(row: dict[str, str]) -> tuple[int, float, float]:
    cer = num(row, "asr_cer")
    needs_audio = row.get("needs_audio_clean") == "True"
    # Prefer likely salvageable text-only rows with lower CER, then larger represented impact.
    return (1 if needs_audio else 0, cer, -num(row, "represented_duration_hours"))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--accounting-tsv", type=Path, default=DEFAULT_ACCOUNTING_TSV)
    parser.add_argument("--accounting-json", type=Path, default=DEFAULT_ACCOUNTING_JSON)
    parser.add_argument("--exception-sheet", type=Path, default=DEFAULT_EXCEPTION_SHEET)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    accounting = read_json(args.accounting_json)
    rows = read_tsv(args.accounting_tsv)
    exception_by_key = {key(row): row for row in read_tsv(args.exception_sheet)}
    fail_rows = [row for row in rows if row.get("asr_bucket") == "machine_fail_text_mismatch"]
    fail_rows.sort(key=priority)

    all_keep_surplus = float(accounting["surplus_if_all_keep"])
    fail_represented_hours = float(accounting["asr_fail_represented_hours"])
    max_rejectable_fail_hours = max(0.0, all_keep_surplus)
    min_fail_keep_hours = max(0.0, fail_represented_hours - max_rejectable_fail_hours)
    min_fail_keep_rate = min_fail_keep_hours / fail_represented_hours if fail_represented_hours else 0.0

    cumulative_keep = 0.0
    keep_rows_needed = 0
    for row in fail_rows:
        if cumulative_keep >= min_fail_keep_hours:
            break
        cumulative_keep += num(row, "represented_duration_hours")
        keep_rows_needed += 1

    out_rows: list[dict[str, str]] = []
    counts_by_pack: dict[str, Counter[str]] = defaultdict(Counter)
    hours_by_pack: Counter[str] = Counter()
    for idx, row in enumerate(fail_rows, start=1):
        exception = exception_by_key.get(key(row), {})
        represented_hours = num(row, "represented_duration_hours")
        pack = row["pack"]
        counts_by_pack[pack]["rows"] += 1
        counts_by_pack[pack]["audio_clean_open"] += row.get("needs_audio_clean") == "True"
        counts_by_pack[pack]["text_only"] += row.get("needs_audio_clean") != "True"
        hours_by_pack[pack] += represented_hours
        audit_lane = "first_salvage_audit" if idx <= keep_rows_needed else "secondary_if_needed"
        out_rows.append(
            {
                "audit_priority": str(idx),
                "audit_lane": audit_lane,
                "pack": pack,
                "row_index": row["row_index"],
                "id": row["id"],
                "represented_duration_hours": f"{represented_hours:.9f}",
                "sample_duration_sec": row["duration_sec"],
                "asr_cer": row.get("asr_cer", ""),
                "human_required_fields": row.get("human_required_fields", ""),
                "needs_audio_clean": row.get("needs_audio_clean", ""),
                "needs_text_match": row.get("needs_text_match", ""),
                "audio_file": exception.get("audio_file", ""),
                "text": exception.get("text", ""),
                "asr_bucket": row.get("asr_bucket", ""),
            }
        )

    pack_summary = [
        {
            "pack": pack,
            "rows": counts["rows"],
            "represented_hours": round(hours_by_pack[pack], 6),
            "text_only_rows": counts["text_only"],
            "audio_clean_open_rows": counts["audio_clean_open"],
        }
        for pack, counts in sorted(counts_by_pack.items())
    ]
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_policy_packet",
        "fail_rows": len(fail_rows),
        "fail_represented_hours": round(fail_represented_hours, 6),
        "all_keep_surplus_hours": round(all_keep_surplus, 6),
        "max_rejectable_asr_fail_hours_without_shortfall": round(max_rejectable_fail_hours, 6),
        "minimum_asr_fail_hours_to_keep": round(min_fail_keep_hours, 6),
        "minimum_asr_fail_keep_rate_pct": round(min_fail_keep_rate * 100.0, 3),
        "first_audit_rows_needed_by_priority": keep_rows_needed,
        "first_audit_represented_hours": round(cumulative_keep, 6),
        "projected_total_if_all_asr_fail_rejected": accounting["preview_total_if_asr_fail_rejected"],
        "projected_shortfall_if_all_asr_fail_rejected": round(TARGET_HOURS - float(accounting["preview_total_if_asr_fail_rejected"]), 6),
        "pack_summary": pack_summary,
        "out_tsv": str(args.out_tsv),
        "policy": "Do not auto-reject ASR-fail rows. Audit enough ASR-fail represented hours to preserve the 1000h route, or trigger fallback hours.",
        "source_artifacts": {
            "accounting_tsv": str(args.accounting_tsv),
            "accounting_json": str(args.accounting_json),
            "exception_sheet": str(args.exception_sheet),
        },
    }

    fields = [
        "audit_priority",
        "audit_lane",
        "pack",
        "row_index",
        "id",
        "represented_duration_hours",
        "sample_duration_sec",
        "asr_cer",
        "human_required_fields",
        "needs_audio_clean",
        "needs_text_match",
        "audio_file",
        "text",
        "asr_bucket",
    ]
    args.out_tsv.parent.mkdir(parents=True, exist_ok=True)
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(out_rows)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# ASR-fail audit decision packet",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        f"Status: **{summary['status']}**. ASR-fail rows: **{summary['fail_rows']}**, represented hours: **{summary['fail_represented_hours']}h**.",
        f"All-keep surplus is only **{summary['all_keep_surplus_hours']}h**, so max rejectable ASR-fail hours without shortfall is **{summary['max_rejectable_asr_fail_hours_without_shortfall']}h**.",
        f"Minimum ASR-fail hours to keep: **{summary['minimum_asr_fail_hours_to_keep']}h** (**{summary['minimum_asr_fail_keep_rate_pct']}%** of ASR-fail represented hours).",
        f"Priority audit rows needed to cover that much represented ASR-fail audio: **{summary['first_audit_rows_needed_by_priority']}** rows.",
        "",
        "## Packs",
        "",
        *line_table(
            ["Pack", "Rows", "Represented h", "Text-only", "Audio-clean open"],
            [
                [
                    row["pack"],
                    row["rows"],
                    row["represented_hours"],
                    row["text_only_rows"],
                    row["audio_clean_open_rows"],
                ]
                for row in pack_summary
            ],
        ),
        "",
        "## First 20 Audit Rows",
        "",
        *line_table(
            ["Priority", "Pack", "Row", "ID", "Rep h", "CER", "Open fields"],
            [
                [
                    row["audit_priority"],
                    row["pack"],
                    row["row_index"],
                    row["id"],
                    row["represented_duration_hours"],
                    row["asr_cer"],
                    row["human_required_fields"],
                ]
                for row in out_rows[:20]
            ],
        ),
        "",
        f"Audit TSV: `{summary['out_tsv']}`",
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
