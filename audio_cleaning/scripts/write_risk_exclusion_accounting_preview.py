#!/usr/bin/env python3
"""Preview final accounting rows for the risk-excluded 1000h path."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_LEDGER = CATALOG / "clean_audio_1000h_ledger_20260612.tsv"
DEFAULT_PACKAGE = CATALOG / "risk_excluded_low_risk_package_20260614.json"
DEFAULT_PACKAGE_AUDIT = CATALOG / "risk_excluded_low_risk_package_audit_20260614.json"
DEFAULT_SPEAKER_AUDIT = CATALOG / "risk_excluded_low_risk_package_speaker_separation_audit_20260614.json"
DEFAULT_CHECKLIST = CATALOG / "risk_exclusion_acceptance_checklist_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "risk_exclusion_accounting_preview_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "risk_exclusion_accounting_preview_20260614.tsv"
DEFAULT_OUT_MD = CATALOG / "risk_exclusion_accounting_preview_20260614.md"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def write_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = ["ledger_item", "hours", "rows_or_videos", "status", "counting_rule", "evidence", "next_action"]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t", extrasaction="ignore")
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


def ledger_hours(rows: list[dict[str, str]], item: str) -> float:
    for row in rows:
        if row.get("ledger_item") == item:
            return float(row["hours"])
    raise KeyError(item)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    parser.add_argument("--package", type=Path, default=DEFAULT_PACKAGE)
    parser.add_argument("--package-audit", type=Path, default=DEFAULT_PACKAGE_AUDIT)
    parser.add_argument("--speaker-audit", type=Path, default=DEFAULT_SPEAKER_AUDIT)
    parser.add_argument("--checklist", type=Path, default=DEFAULT_CHECKLIST)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    ledger = read_tsv(args.ledger)
    package = read_json(args.package)
    package_audit = read_json(args.package_audit)
    speaker_audit = read_json(args.speaker_audit)
    checklist = read_json(args.checklist)
    checklist_items = {item["item"]: item for item in checklist["items"]}

    accepted_now = round(ledger_hours(ledger, "hf_asr_accepted_base"), 6)
    tts_hours = round(float(package["tts_low_risk_hours"]), 6)
    indic_hours = round(float(package["indicvoices_low_risk_hours"]), 6)
    package_hours = round(float(package["duration_hours"]), 6)
    projected_total = round(accepted_now + package_hours, 6)
    projected_surplus = round(projected_total - 1000.0, 6)

    package_ok = (
        package["status"] == "ok_risk_excluded_package_staged"
        and package_audit["status"] == "ok"
        and package_audit["manifest_rows"] == package["rows"]
        and package_audit["missing_audio_files"] == 0
        and package_audit["exact_pcm_duplicate_groups"] == 0
    )
    speaker_metadata_ok = (
        speaker_audit["status"] == "speaker_metadata_present_labels_open"
        and speaker_audit["speaker_id_rows"] == speaker_audit["rows"]
    )
    open_gates = {
        item: list(row["open_gates"])
        for item, row in checklist_items.items()
    }
    blocking_gates = sorted({gate for gates in open_gates.values() for gate in gates})
    ready_to_account = package_ok and speaker_metadata_ok and not blocking_gates

    ledger_rows = [
        {
            "ledger_item": "risk_exclusion_tts_low_risk_slice",
            "hours": tts_hours,
            "rows_or_videos": f"{package['tts_low_risk_rows']} rows",
            "status": "ready_to_count_after_gates" if ready_to_account else "candidate_not_counted_gates_open",
            "counting_rule": "Count only after low-risk labels, final acceptance accounting, package audit, and report validation pass.",
            "evidence": f"{args.package}; {args.package_audit}; {args.speaker_audit}",
            "next_action": "Add to accepted ledger only after risk_exclusion_tts_low_risk_slice has no open gates.",
        },
        {
            "ledger_item": "risk_exclusion_indicvoices_low_risk_slice",
            "hours": indic_hours,
            "rows_or_videos": f"{package['indicvoices_low_risk_rows']} rows",
            "status": "ready_to_count_after_gates" if ready_to_account else "candidate_not_counted_gates_open",
            "counting_rule": "Count only after strict/backfill labels, CC-BY-4.0 policy decision, final accounting, package audit, and report validation pass.",
            "evidence": f"{args.package}; {args.package_audit}; {args.speaker_audit}",
            "next_action": "Add to accepted ledger only after risk_exclusion_indicvoices_low_risk_slice has no open gates.",
        },
    ]

    preview = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_to_account" if ready_to_account else "blocked_gates_open",
        "accepted_clean_hours_now": accepted_now,
        "counted_clean_hours_added_now": 0.0,
        "preview_added_hours_if_all_gates_close": package_hours,
        "preview_total_hours_if_all_gates_close": projected_total,
        "preview_surplus_hours_if_all_gates_close": projected_surplus,
        "package_ok": package_ok,
        "speaker_metadata_ok": speaker_metadata_ok,
        "blocking_gates": blocking_gates,
        "open_gates_by_item": open_gates,
        "ledger_rows_template": ledger_rows,
        "out_tsv": str(args.out_tsv),
        "counting_rule": "Preview only. It writes no accepted-hours ledger and counts 0h until all gates close.",
        "source_artifacts": {
            "ledger": str(args.ledger),
            "package": str(args.package),
            "package_audit": str(args.package_audit),
            "speaker_audit": str(args.speaker_audit),
            "checklist": str(args.checklist),
        },
    }
    args.out_json.write_text(json.dumps(preview, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, ledger_rows)

    md = [
        "# Risk-exclusion accounting preview",
        "",
        f"Generated: {preview['generated_at']}",
        "",
        *line_table(
            ["Metric", "Value"],
            [
                ["status", preview["status"]],
                ["accepted clean hours now", preview["accepted_clean_hours_now"]],
                ["counted clean hours added now", preview["counted_clean_hours_added_now"]],
                ["preview added hours if all gates close", preview["preview_added_hours_if_all_gates_close"]],
                ["preview total if all gates close", preview["preview_total_hours_if_all_gates_close"]],
                ["preview surplus if all gates close", preview["preview_surplus_hours_if_all_gates_close"]],
                ["package ok", preview["package_ok"]],
                ["speaker metadata ok", preview["speaker_metadata_ok"]],
                ["blocking gates", ",".join(preview["blocking_gates"])],
            ],
        ),
        "",
        "## Ledger Row Template",
        "",
        *line_table(
            ["Ledger item", "Hours", "Rows", "Status", "Next action"],
            [
                [row["ledger_item"], row["hours"], row["rows_or_videos"], row["status"], row["next_action"]]
                for row in ledger_rows
            ],
        ),
        "",
        f"Counting rule: {preview['counting_rule']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_tsv)
    print(args.out_md)


if __name__ == "__main__":
    main()
