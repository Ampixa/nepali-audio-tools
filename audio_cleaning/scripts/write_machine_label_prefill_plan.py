#!/usr/bin/env python3
"""Write proposed machine label prefill for the low-risk review rows."""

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
DEFAULT_OUT_JSON = CATALOG / "machine_label_prefill_plan_20260614.json"
DEFAULT_OUT_MD = CATALOG / "machine_label_prefill_plan_20260614.md"
DEFAULT_OUT_TSV = CATALOG / "machine_label_prefill_plan_20260614.tsv"
DEFAULT_SHEETS = [
    CATALOG / "low_risk_focused_review_packs_20260614" / "tts_existing_random_low_risk_subset" / "review_sheet.snr_backfilled.tsv",
    CATALOG / "low_risk_backfill_review_packs_20260614" / "tts_low_risk_backfill" / "review_sheet.machine_audio_scored.tsv",
    CATALOG / "low_risk_focused_review_packs_20260614" / "indicvoices_existing_strict_low_risk_subset" / "review_sheet.tsv",
    CATALOG / "low_risk_backfill_review_packs_20260614" / "indicvoices_low_risk_backfill" / "review_sheet.tsv",
]
LABEL_FIELDS = [
    "label_audio_clean",
    "label_text_match",
    "label_single_speaker",
    "label_speaker_suitable_tts",
]


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def fnum(row: dict[str, str], field: str) -> float | None:
    value = str(row.get(field) or "").strip()
    if not value:
        return None
    match = re.search(r"-?\d+(?:\.\d+)?", value)
    if not match:
        return None
    return float(match.group(0))


def pass_audio_clean(row: dict[str, str], pack: str) -> tuple[str, str]:
    if pack.startswith("indicvoices"):
        snr = fnum(row, "snr")
        duration = fnum(row, "duration")
        if snr is not None and snr >= 30.0 and duration is not None and 1.0 <= duration <= 15.0:
            return "pass", "indicvoices_snr_ge_30_duration_1_15"
        return "review", "indicvoices_audio_metrics_uncertain"

    music = fnum(row, "music_score")
    noise = fnum(row, "noise_score")
    speech = fnum(row, "speech_event_score")
    peak = fnum(row, "peak_dbfs")
    rms = fnum(row, "rms_dbfs")
    if all(value is not None for value in [music, noise, speech, peak, rms]):
        if music <= 0.03 and noise <= 0.03 and speech >= 0.65 and -38.0 <= rms <= -8.0 and peak <= -0.5:
            return "pass", "youtube_low_music_noise_speech_rms_peak"
        return "review", "youtube_audio_metrics_borderline"
    return "review", "youtube_missing_audio_event_metrics"


def pass_single_speaker(row: dict[str, str], pack: str) -> tuple[str, str]:
    speaker_id = str(row.get("speaker_id") or "").strip()
    if not speaker_id:
        return "review", "missing_speaker_id"
    if pack.startswith("indicvoices"):
        return "pass", "indicvoices_single_speaker_metadata"
    return "pass", "diarized_single_speaker_low_risk_pack"


def pass_text_match(row: dict[str, str], pack: str) -> tuple[str, str]:
    if pack.startswith("indicvoices"):
        cer = fnum(row, "cer")
        if cer is not None and cer <= 0.05:
            return "pass", "indicvoices_metadata_cer_le_0_05"
        return "review", "indicvoices_cer_uncertain"
    return "review", "needs_fastconformer_or_human_text_match"


def pass_tts_suitable(row: dict[str, str], pack: str) -> tuple[str, str]:
    if not pack.startswith("indicvoices"):
        return "", "field_not_present"
    snr = fnum(row, "snr")
    duration = fnum(row, "duration")
    if snr is not None and snr >= 30.0 and duration is not None and 1.0 <= duration <= 15.0:
        return "pass", "snr_duration_voice_suitability_proxy"
    return "review", "speaker_suitability_uncertain"


def pack_name(path: Path) -> str:
    return path.parent.name


def proposed_for_row(row: dict[str, str], pack: str) -> dict[str, str]:
    audio, audio_reason = pass_audio_clean(row, pack)
    text, text_reason = pass_text_match(row, pack)
    speaker, speaker_reason = pass_single_speaker(row, pack)
    suitable, suitable_reason = pass_tts_suitable(row, pack)
    present_fields = ["label_audio_clean", "label_text_match", "label_single_speaker"]
    if "label_speaker_suitable_tts" in row:
        present_fields.append("label_speaker_suitable_tts")
    proposals = {
        "label_audio_clean": audio,
        "label_text_match": text,
        "label_single_speaker": speaker,
        "label_speaker_suitable_tts": suitable,
    }
    reasons = {
        "label_audio_clean_reason": audio_reason,
        "label_text_match_reason": text_reason,
        "label_single_speaker_reason": speaker_reason,
        "label_speaker_suitable_tts_reason": suitable_reason,
    }
    human_fields = [field for field in present_fields if proposals[field] != "pass"]
    return {
        **proposals,
        **reasons,
        "present_label_fields": ",".join(present_fields),
        "machine_pass_fields": str(sum(proposals[field] == "pass" for field in present_fields)),
        "human_required_fields": ",".join(human_fields),
        "human_required_field_count": str(len(human_fields)),
        "machine_all_pass": str(len(human_fields) == 0),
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
    parser.add_argument("--sheet", action="append", type=Path, default=[])
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    sheets = args.sheet or DEFAULT_SHEETS
    rows: list[dict[str, str]] = []
    for sheet in sheets:
        pack = pack_name(sheet)
        for idx, row in enumerate(read_tsv(sheet), start=1):
            proposals = proposed_for_row(row, pack)
            rows.append(
                {
                    "pack": pack,
                    "row_index": str(idx),
                    "id": row.get("id") or row.get("source_row_id") or row.get("review_index") or "",
                    "audio_file": row.get("audio_file") or row.get("local_audio_file") or "",
                    "text": row.get("text") or "",
                    **proposals,
                }
            )

    by_pack: dict[str, Counter[str]] = defaultdict(Counter)
    for row in rows:
        by_pack[row["pack"]]["rows"] += 1
        by_pack[row["pack"]]["machine_all_pass"] += row["machine_all_pass"] == "True"
        by_pack[row["pack"]]["human_required_rows"] += row["machine_all_pass"] != "True"
        by_pack[row["pack"]]["human_required_fields"] += int(row["human_required_field_count"])

    field_counts = {
        field: sum(1 for row in rows if row.get(field) == "pass")
        for field in LABEL_FIELDS
    }
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "proposal_only_not_applied",
        "rows": len(rows),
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
            }
            for pack, counts in sorted(by_pack.items())
        ],
        "out_tsv": str(args.out_tsv),
        "policy": "Do not auto-apply. Use this as a machine proposal. Final acceptance requires explicit policy approval or human audit.",
        "source_artifacts": {"sheets": [str(path) for path in sheets]},
    }

    fields = [
        "pack",
        "row_index",
        "id",
        "machine_all_pass",
        "human_required_field_count",
        "human_required_fields",
        "label_audio_clean",
        "label_audio_clean_reason",
        "label_text_match",
        "label_text_match_reason",
        "label_single_speaker",
        "label_single_speaker_reason",
        "label_speaker_suitable_tts",
        "label_speaker_suitable_tts_reason",
        "audio_file",
        "text",
    ]
    args.out_tsv.parent.mkdir(parents=True, exist_ok=True)
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Machine label prefill plan",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        f"Status: **{summary['status']}**. Rows: **{summary['rows']}**. Machine all-pass proposals: **{summary['machine_all_pass_rows']}**. Rows still needing human fields: **{summary['human_required_rows']}**.",
        f"Total remaining human field decisions under this proposal: **{summary['human_required_fields']}**.",
        "",
        "## Field Pass Counts",
        "",
        *line_table(["Field", "Machine pass rows"], [[k, v] for k, v in field_counts.items()]),
        "",
        "## Packs",
        "",
        *line_table(
            ["Pack", "Rows", "Machine all-pass", "Human-required rows", "Human-required fields"],
            [
                [
                    row["pack"],
                    row["rows"],
                    row["machine_all_pass_rows"],
                    row["human_required_rows"],
                    row["human_required_fields"],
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
