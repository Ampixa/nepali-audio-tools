#!/usr/bin/env python3
"""Preview hour accounting for the ASR-assisted low-risk TTS queue."""

from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_PREFILL = CATALOG / "asr_assisted_machine_label_prefill_20260614.tsv"
DEFAULT_RISK_EXCLUDED_PACKAGE = CATALOG / "risk_excluded_low_risk_package_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "asr_assisted_hour_accounting_preview_20260614.json"
DEFAULT_OUT_MD = CATALOG / "asr_assisted_hour_accounting_preview_20260614.md"
DEFAULT_OUT_TSV = CATALOG / "asr_assisted_hour_accounting_preview_20260614.tsv"
DEFAULT_SHEETS = [
    CATALOG / "low_risk_focused_review_packs_20260614" / "tts_existing_random_low_risk_subset" / "review_sheet.snr_backfilled.tsv",
    CATALOG / "low_risk_backfill_review_packs_20260614" / "tts_low_risk_backfill" / "review_sheet.machine_audio_scored.tsv",
    CATALOG / "low_risk_focused_review_packs_20260614" / "indicvoices_existing_strict_low_risk_subset" / "review_sheet.tsv",
    CATALOG / "low_risk_backfill_review_packs_20260614" / "indicvoices_low_risk_backfill" / "review_sheet.tsv",
]
ACCEPTED_CLEAN_HOURS = 758.2035
TARGET_HOURS = 1000.0


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def pack_name(path: Path) -> str:
    return path.parent.name


def key(pack: str, row: dict[str, str], idx: int) -> tuple[str, str, str]:
    return (pack, str(row.get("id") or ""), str(idx))


def prefill_key(row: dict[str, str]) -> tuple[str, str, str]:
    return (str(row.get("pack") or ""), str(row.get("id") or ""), str(row.get("row_index") or ""))


def fnum(row: dict[str, str], *fields: str) -> float:
    for field in fields:
        value = str(row.get(field) or "").strip()
        if not value:
            continue
        match = re.search(r"-?\d+(?:\.\d+)?", value)
        if match:
            return float(match.group(0))
    return 0.0


def is_true(value: str) -> bool:
    return str(value).strip().lower() == "true"


def human_fields(row: dict[str, str]) -> list[str]:
    return [field for field in str(row.get("human_required_fields") or "").split(",") if field]


def hours(seconds: float) -> float:
    return round(seconds / 3600.0, 6)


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
    parser.add_argument("--prefill", type=Path, default=DEFAULT_PREFILL)
    parser.add_argument("--risk-excluded-package", type=Path, default=DEFAULT_RISK_EXCLUDED_PACKAGE)
    parser.add_argument("--sheet", action="append", type=Path, default=[])
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    prefill_rows = read_tsv(args.prefill)
    risk_package = read_json(args.risk_excluded_package)
    prefill_by_key = {prefill_key(row): row for row in prefill_rows}
    source_by_key: dict[tuple[str, str, str], dict[str, str]] = {}
    sheets = args.sheet or DEFAULT_SHEETS
    for sheet in sheets:
        pack = pack_name(sheet)
        for idx, row in enumerate(read_tsv(sheet), start=1):
            source_by_key[key(pack, row, idx)] = row

    rows: list[dict[str, str]] = []
    missing_source_rows = 0
    for proposal in prefill_rows:
        src = source_by_key.get(prefill_key(proposal))
        if src is None:
            missing_source_rows += 1
            duration_sec = 0.0
        else:
            duration_sec = fnum(src, "duration_sec", "duration", "audio_duration")
        fields = human_fields(proposal)
        bucket = "machine_all_pass" if is_true(proposal.get("machine_all_pass", "")) else "human_exception"
        row = {
            "pack": proposal["pack"],
            "row_index": proposal["row_index"],
            "id": proposal["id"],
            "duration_sec": f"{duration_sec:.6f}",
            "duration_hours": f"{hours(duration_sec):.9f}",
            "represented_group": "indicvoices" if proposal["pack"].startswith("indicvoices") else "tts",
            "bucket": bucket,
            "human_required_fields": proposal.get("human_required_fields", ""),
            "human_required_field_count": proposal.get("human_required_field_count", "0"),
            "asr_bucket": proposal.get("asr_bucket", ""),
            "asr_cer": proposal.get("asr_cer", ""),
            "label_audio_clean": proposal.get("label_audio_clean", ""),
            "label_text_match": proposal.get("label_text_match", ""),
            "label_speaker_suitable_tts": proposal.get("label_speaker_suitable_tts", ""),
            "needs_audio_clean": str("label_audio_clean" in fields),
            "needs_text_match": str("label_text_match" in fields),
            "needs_speaker_suitable_tts": str("label_speaker_suitable_tts" in fields),
        }
        rows.append(row)

    pack_counts: dict[str, Counter[str]] = defaultdict(Counter)
    pack_seconds: dict[str, Counter[str]] = defaultdict(Counter)
    group_sample_seconds: Counter[str] = Counter()
    field_seconds: Counter[str] = Counter()
    asr_seconds: Counter[str] = Counter()
    total_seconds = 0.0
    machine_all_pass_seconds = 0.0
    human_exception_seconds = 0.0
    asr_fail_seconds = 0.0
    audio_exception_seconds = 0.0
    for row in rows:
        pack = row["pack"]
        group = row["represented_group"]
        duration_sec = float(row["duration_sec"])
        total_seconds += duration_sec
        group_sample_seconds[group] += duration_sec
        pack_counts[pack]["rows"] += 1
        pack_seconds[pack]["total"] += duration_sec
        pack_counts[pack][row["bucket"] + "_rows"] += 1
        pack_seconds[pack][row["bucket"]] += duration_sec
        if row["bucket"] == "machine_all_pass":
            machine_all_pass_seconds += duration_sec
        else:
            human_exception_seconds += duration_sec
        if row["asr_bucket"]:
            asr_seconds[row["asr_bucket"]] += duration_sec
        if row["asr_bucket"] == "machine_fail_text_mismatch":
            asr_fail_seconds += duration_sec
        if row["needs_audio_clean"] == "True":
            audio_exception_seconds += duration_sec
        for field in human_fields(row):
            field_seconds[field] += duration_sec

    represented_group_hours = {
        "tts": float(risk_package.get("tts_low_risk_hours") or 0.0),
        "indicvoices": float(risk_package.get("indicvoices_low_risk_hours") or 0.0),
    }
    represented_group_seconds = {group: value * 3600.0 for group, value in represented_group_hours.items()}
    group_scale = {
        group: (represented_group_seconds[group] / group_sample_seconds[group] if group_sample_seconds[group] else 0.0)
        for group in represented_group_seconds
    }
    represented_seconds_by_bucket: Counter[str] = Counter()
    represented_seconds_by_field: Counter[str] = Counter()
    represented_seconds_by_asr: Counter[str] = Counter()
    represented_seconds_by_pack: dict[str, Counter[str]] = defaultdict(Counter)
    represented_total_seconds = 0.0
    represented_asr_fail_seconds = 0.0
    for row in rows:
        group = row["represented_group"]
        represented_sec = float(row["duration_sec"]) * group_scale[group]
        row["represented_duration_hours"] = f"{hours(represented_sec):.9f}"
        represented_total_seconds += represented_sec
        represented_seconds_by_bucket[row["bucket"]] += represented_sec
        represented_seconds_by_pack[row["pack"]]["total"] += represented_sec
        represented_seconds_by_pack[row["pack"]][row["bucket"]] += represented_sec
        if row["asr_bucket"]:
            represented_seconds_by_asr[row["asr_bucket"]] += represented_sec
        if row["asr_bucket"] == "machine_fail_text_mismatch":
            represented_asr_fail_seconds += represented_sec
        for field in human_fields(row):
            represented_seconds_by_field[field] += represented_sec

    preview_total_if_all_keep = ACCEPTED_CLEAN_HOURS + hours(represented_total_seconds)
    preview_total_if_machine_all_pass_only = ACCEPTED_CLEAN_HOURS + hours(represented_seconds_by_bucket["machine_all_pass"])
    preview_total_if_asr_fail_rejected = ACCEPTED_CLEAN_HOURS + hours(represented_total_seconds - represented_asr_fail_seconds)
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "preview_only_not_counted",
        "accepted_clean_hours_now": ACCEPTED_CLEAN_HOURS,
        "target_hours": TARGET_HOURS,
        "rows": len(rows),
        "missing_source_rows": missing_source_rows,
        "sample_audio_hours_in_review_rows": hours(total_seconds),
        "represented_candidate_hours": hours(represented_total_seconds),
        "represented_tts_candidate_hours": represented_group_hours["tts"],
        "represented_indicvoices_candidate_hours": represented_group_hours["indicvoices"],
        "represented_hour_method": "Proportional estimate: source-sample duration within TTS/IndicVoices review rows is scaled to the staged low-risk package hours for that group.",
        "machine_all_pass_rows": sum(1 for row in rows if row["bucket"] == "machine_all_pass"),
        "machine_all_pass_sample_hours": hours(machine_all_pass_seconds),
        "machine_all_pass_represented_hours": hours(represented_seconds_by_bucket["machine_all_pass"]),
        "human_exception_rows": sum(1 for row in rows if row["bucket"] == "human_exception"),
        "human_exception_sample_hours": hours(human_exception_seconds),
        "human_exception_represented_hours": hours(represented_seconds_by_bucket["human_exception"]),
        "audio_clean_exception_sample_hours": hours(audio_exception_seconds),
        "audio_clean_exception_represented_hours": hours(represented_seconds_by_field["label_audio_clean"]),
        "asr_fail_rows": sum(1 for row in rows if row["asr_bucket"] == "machine_fail_text_mismatch"),
        "asr_fail_sample_hours": hours(asr_fail_seconds),
        "asr_fail_represented_hours": hours(represented_asr_fail_seconds),
        "preview_total_if_all_keep": round(preview_total_if_all_keep, 6),
        "surplus_if_all_keep": round(preview_total_if_all_keep - TARGET_HOURS, 6),
        "preview_total_if_machine_all_pass_only": round(preview_total_if_machine_all_pass_only, 6),
        "gap_if_machine_all_pass_only": round(TARGET_HOURS - preview_total_if_machine_all_pass_only, 6),
        "preview_total_if_asr_fail_rejected": round(preview_total_if_asr_fail_rejected, 6),
        "surplus_if_asr_fail_rejected": round(preview_total_if_asr_fail_rejected - TARGET_HOURS, 6),
        "field_hours": {field: hours(seconds) for field, seconds in sorted(field_seconds.items())},
        "field_represented_hours": {field: hours(seconds) for field, seconds in sorted(represented_seconds_by_field.items())},
        "asr_bucket_hours": {field: hours(seconds) for field, seconds in sorted(asr_seconds.items())},
        "asr_bucket_represented_hours": {field: hours(seconds) for field, seconds in sorted(represented_seconds_by_asr.items())},
        "packs": [
            {
                "pack": pack,
                "rows": pack_counts[pack]["rows"],
                "sample_hours": hours(pack_seconds[pack]["total"]),
                "represented_hours": hours(represented_seconds_by_pack[pack]["total"]),
                "machine_all_pass_rows": pack_counts[pack]["machine_all_pass_rows"],
                "machine_all_pass_sample_hours": hours(pack_seconds[pack]["machine_all_pass"]),
                "machine_all_pass_represented_hours": hours(represented_seconds_by_pack[pack]["machine_all_pass"]),
                "human_exception_rows": pack_counts[pack]["human_exception_rows"],
                "human_exception_sample_hours": hours(pack_seconds[pack]["human_exception"]),
                "human_exception_represented_hours": hours(represented_seconds_by_pack[pack]["human_exception"]),
            }
            for pack in sorted(pack_counts)
        ],
        "out_tsv": str(args.out_tsv),
        "policy": "Preview only. Machine-all-pass and ASR-fail/reject scenarios are not counted clean hours until policy, labels, packaging, and final gates pass.",
        "source_artifacts": {
            "prefill": str(args.prefill),
            "risk_excluded_package": str(args.risk_excluded_package),
            "sheets": [str(path) for path in sheets],
        },
    }

    fields = [
        "pack",
        "row_index",
        "id",
        "duration_sec",
        "duration_hours",
        "represented_group",
        "represented_duration_hours",
        "bucket",
        "human_required_fields",
        "human_required_field_count",
        "asr_bucket",
        "asr_cer",
        "label_audio_clean",
        "label_text_match",
        "label_speaker_suitable_tts",
        "needs_audio_clean",
        "needs_text_match",
        "needs_speaker_suitable_tts",
    ]
    args.out_tsv.parent.mkdir(parents=True, exist_ok=True)
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# ASR-assisted hour accounting preview",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        f"Status: **{summary['status']}**. Candidate review rows: **{summary['rows']}** / sample audio **{summary['sample_audio_hours_in_review_rows']}h**, representing **{summary['represented_candidate_hours']}h** staged candidate audio.",
        f"Machine all-pass: **{summary['machine_all_pass_rows']}** rows / estimated represented **{summary['machine_all_pass_represented_hours']}h**. Human exceptions: **{summary['human_exception_rows']}** rows / estimated represented **{summary['human_exception_represented_hours']}h**.",
        f"If all review rows keep: **{summary['preview_total_if_all_keep']}h** total, surplus **{summary['surplus_if_all_keep']}h**.",
        f"If ASR-fail rows are rejected: **{summary['preview_total_if_asr_fail_rejected']}h** total, surplus **{summary['surplus_if_asr_fail_rejected']}h**.",
        f"Represented-hour method: {summary['represented_hour_method']}",
        "",
        "## Packs",
        "",
        *line_table(
            ["Pack", "Rows", "Sample h", "Represented h", "All-pass rows", "All-pass represented h", "Exception rows", "Exception represented h"],
            [
                [
                    row["pack"],
                    row["rows"],
                    row["sample_hours"],
                    row["represented_hours"],
                    row["machine_all_pass_rows"],
                    row["machine_all_pass_represented_hours"],
                    row["human_exception_rows"],
                    row["human_exception_represented_hours"],
                ]
                for row in summary["packs"]
            ],
        ),
        "",
        "## Field-Hour Exposure",
        "",
        *line_table(["Field", "Hours"], [[field, value] for field, value in summary["field_hours"].items()]),
        "",
        "## Field-Hour Exposure, Represented Estimate",
        "",
        *line_table(["Field", "Represented hours"], [[field, value] for field, value in summary["field_represented_hours"].items()]),
        "",
        "## ASR Bucket Hours",
        "",
        *line_table(["ASR bucket", "Hours"], [[field, value] for field, value in summary["asr_bucket_hours"].items()]),
        "",
        "## ASR Bucket Hours, Represented Estimate",
        "",
        *line_table(["ASR bucket", "Represented hours"], [[field, value] for field, value in summary["asr_bucket_represented_hours"].items()]),
        "",
        f"Preview TSV: `{summary['out_tsv']}`",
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
