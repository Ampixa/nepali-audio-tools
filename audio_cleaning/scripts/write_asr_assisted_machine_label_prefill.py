#!/usr/bin/env python3
"""Write ASR-assisted machine label proposals from FastConformer text-match results."""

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
DEFAULT_PREFILL = CATALOG / "machine_label_prefill_plan_20260614.tsv"
DEFAULT_ASR = CATALOG / "fastconformer_space_text_match_full_20260614.jsonl"
DEFAULT_OUT_JSON = CATALOG / "asr_assisted_machine_label_prefill_20260614.json"
DEFAULT_OUT_MD = CATALOG / "asr_assisted_machine_label_prefill_20260614.md"
DEFAULT_OUT_TSV = CATALOG / "asr_assisted_machine_label_prefill_20260614.tsv"
LABEL_FIELDS = [
    "label_audio_clean",
    "label_text_match",
    "label_single_speaker",
    "label_speaker_suitable_tts",
]


def read_tsv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        return list(reader.fieldnames or []), list(reader)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def key(row: dict[str, Any]) -> tuple[str, str, str]:
    return (str(row.get("pack") or ""), str(row.get("row_index") or ""), str(row.get("id") or ""))


def present_fields(row: dict[str, str]) -> list[str]:
    fields = ["label_audio_clean", "label_text_match", "label_single_speaker"]
    if row.get("label_speaker_suitable_tts_reason") != "field_not_present":
        fields.append("label_speaker_suitable_tts")
    return fields


def recompute(row: dict[str, str]) -> None:
    fields = present_fields(row)
    human_fields = [field for field in fields if row.get(field) != "pass"]
    row["present_label_fields"] = ",".join(fields)
    row["machine_pass_fields"] = str(sum(row.get(field) == "pass" for field in fields))
    row["human_required_fields"] = ",".join(human_fields)
    row["human_required_field_count"] = str(len(human_fields))
    row["machine_all_pass"] = str(len(human_fields) == 0)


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
    parser.add_argument("--asr-jsonl", type=Path, default=DEFAULT_ASR)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    fieldnames, base_rows = read_tsv(args.prefill)
    asr_rows = read_jsonl(args.asr_jsonl)
    asr_by_key = {key(row): row for row in asr_rows}

    rows: list[dict[str, str]] = []
    asr_bucket_counts = Counter(str(row.get("bucket") or "") for row in asr_rows)
    applied_asr_pass = 0
    flagged_asr_fail = 0
    asr_uncertain = 0
    matched_asr_rows = 0
    for base in base_rows:
        row = dict(base)
        asr = asr_by_key.get(key(row))
        row["asr_bucket"] = ""
        row["asr_cer"] = ""
        row["asr_text"] = ""
        if asr:
            matched_asr_rows += 1
            bucket = str(asr.get("bucket") or "")
            row["asr_bucket"] = bucket
            row["asr_cer"] = str(asr.get("cer", ""))
            row["asr_text"] = str(asr.get("asr_text") or "")
            if bucket == "machine_pass_text_match" and row.get("label_text_match") != "pass":
                row["label_text_match"] = "pass"
                row["label_text_match_reason"] = f"fastconformer_space_cer_le_0_08:{row['asr_cer']}"
                applied_asr_pass += 1
            elif bucket == "machine_fail_text_mismatch":
                row["label_text_match_reason"] = f"fastconformer_space_cer_gt_0_20_policy_needed:{row['asr_cer']}"
                flagged_asr_fail += 1
            elif bucket == "uncertain_human_text_check":
                row["label_text_match_reason"] = f"fastconformer_space_uncertain_human_check:{row['asr_cer']}"
                asr_uncertain += 1
        recompute(row)
        rows.append(row)

    by_pack: dict[str, Counter[str]] = defaultdict(Counter)
    for row in rows:
        by_pack[row["pack"]]["rows"] += 1
        by_pack[row["pack"]]["machine_all_pass"] += row["machine_all_pass"] == "True"
        by_pack[row["pack"]]["human_required_rows"] += row["machine_all_pass"] != "True"
        by_pack[row["pack"]]["human_required_fields"] += int(row["human_required_field_count"])
        by_pack[row["pack"]]["asr_pass_applied"] += row.get("asr_bucket") == "machine_pass_text_match"
        by_pack[row["pack"]]["asr_fail_flagged"] += row.get("asr_bucket") == "machine_fail_text_mismatch"
        by_pack[row["pack"]]["asr_uncertain"] += row.get("asr_bucket") == "uncertain_human_text_check"

    field_counts = {field: sum(1 for row in rows if row.get(field) == "pass") for field in LABEL_FIELDS}
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "proposal_only_not_applied",
        "rows": len(rows),
        "matched_asr_rows": matched_asr_rows,
        "asr_bucket_counts": dict(asr_bucket_counts),
        "asr_text_match_pass_applied": applied_asr_pass,
        "asr_text_match_fail_flagged": flagged_asr_fail,
        "asr_text_match_uncertain": asr_uncertain,
        "machine_all_pass_rows": sum(row["machine_all_pass"] == "True" for row in rows),
        "human_required_rows": sum(row["machine_all_pass"] != "True" for row in rows),
        "human_required_fields": sum(int(row["human_required_field_count"]) for row in rows),
        "field_pass_counts": field_counts,
        "packs": [
            {
                "pack": pack,
                "rows": counts["rows"],
                "machine_all_pass_rows": counts["machine_all_pass"],
                "human_required_rows": counts["human_required_rows"],
                "human_required_fields": counts["human_required_fields"],
                "asr_pass_applied": counts["asr_pass_applied"],
                "asr_fail_flagged": counts["asr_fail_flagged"],
                "asr_uncertain": counts["asr_uncertain"],
            }
            for pack, counts in sorted(by_pack.items())
        ],
        "out_tsv": str(args.out_tsv),
        "policy": "Proposal only. ASR pass applies only to label_text_match when CER<=0.08. ASR fail rows are flagged, not auto-rejected.",
        "source_artifacts": {
            "prefill": str(args.prefill),
            "asr_jsonl": str(args.asr_jsonl),
        },
    }

    fields = list(dict.fromkeys(fieldnames + ["asr_bucket", "asr_cer", "asr_text"]))
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# ASR-assisted machine label prefill",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        f"Status: **{summary['status']}**. Rows: **{summary['rows']}**. ASR matched rows: **{summary['matched_asr_rows']}**.",
        f"ASR text-match pass applied: **{summary['asr_text_match_pass_applied']}**. ASR fail flagged: **{summary['asr_text_match_fail_flagged']}**. ASR uncertain: **{summary['asr_text_match_uncertain']}**.",
        f"Machine all-pass proposals: **{summary['machine_all_pass_rows']}**. Human-required rows: **{summary['human_required_rows']}**. Human-required fields: **{summary['human_required_fields']}**.",
        "",
        "## Field Pass Counts",
        "",
        *line_table(["Field", "Machine pass rows"], [[k, v] for k, v in field_counts.items()]),
        "",
        "## Packs",
        "",
        *line_table(
            ["Pack", "Rows", "All-pass", "Human rows", "Human fields", "ASR pass", "ASR fail", "ASR uncertain"],
            [
                [
                    row["pack"],
                    row["rows"],
                    row["machine_all_pass_rows"],
                    row["human_required_rows"],
                    row["human_required_fields"],
                    row["asr_pass_applied"],
                    row["asr_fail_flagged"],
                    row["asr_uncertain"],
                ]
                for row in summary["packs"]
            ],
        ),
        "",
        f"Proposal TSV: `{summary['out_tsv']}`",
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
