#!/usr/bin/env python3
"""Write a consolidated board for automated background-noise holes."""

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
DEFAULT_BACKGROUND = CATALOG / "background_noise_automation_coverage_20260614.json"
DEFAULT_SECONDARY_TSV = CATALOG / "secondary_noise_proxy_audit_20260614.tsv"
DEFAULT_STOP_GO_REVIEW = CATALOG / "single_human_stop_go_review_20260614" / "single_human_stop_go_review_sheet.tsv"
DEFAULT_AUTOMATION = CATALOG / "audio_clean_automation_scorecard_20260615.json"
DEFAULT_NOISEREDUCE_ASR = CATALOG / "stop_go_noisereduce_asr_comparison_summary_20260614.json"
DEFAULT_STRONGER_DECISION = CATALOG / "stronger_noise_automation_decision_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "background_noise_holes_board_20260615.json"
DEFAULT_OUT_TSV = CATALOG / "background_noise_holes_board_20260615.tsv"
DEFAULT_OUT_MD = CATALOG / "background_noise_holes_board_20260615.md"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def h(value: Any) -> float:
    try:
        return round(float(value), 6)
    except (TypeError, ValueError):
        return 0.0


def key(row: dict[str, str]) -> tuple[str, str, str]:
    return (row.get("pack", ""), row.get("row_index", ""), row.get("id", ""))


def flags(row: dict[str, str]) -> list[str]:
    return [flag for flag in (row.get("secondary_noise_flags") or "").split(",") if flag]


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
    parser.add_argument("--background", type=Path, default=DEFAULT_BACKGROUND)
    parser.add_argument("--secondary-tsv", type=Path, default=DEFAULT_SECONDARY_TSV)
    parser.add_argument("--stop-go-review", type=Path, default=DEFAULT_STOP_GO_REVIEW)
    parser.add_argument("--automation", type=Path, default=DEFAULT_AUTOMATION)
    parser.add_argument("--noisereduce-asr", type=Path, default=DEFAULT_NOISEREDUCE_ASR)
    parser.add_argument("--stronger-decision", type=Path, default=DEFAULT_STRONGER_DECISION)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    background = read_json(args.background)
    automation = read_json(args.automation)
    noisereduce_asr = read_json(args.noisereduce_asr)
    stronger_decision = read_json(args.stronger_decision)
    secondary_rows = read_tsv(args.secondary_tsv)
    stop_go_rows = read_tsv(args.stop_go_review)
    stop_go_keys = {key(row) for row in stop_go_rows}

    all_flag_counts: Counter[str] = Counter()
    all_flag_hours: Counter[str] = Counter()
    stop_flag_counts: Counter[str] = Counter()
    stop_flag_hours: Counter[str] = Counter()
    bucket_hours: Counter[str] = Counter()
    stop_bucket_hours: Counter[str] = Counter()
    stop_review_flagged_rows: list[dict[str, Any]] = []
    full_route_flagged_hours = 0.0
    stop_review_audio_exception_hours = 0.0
    stop_review_machine_pass_flagged_hours = 0.0
    stop_review_flagged_hours = 0.0

    for row in secondary_rows:
        represented_hours = h(row.get("represented_duration_hours"))
        row_flags = flags(row)
        bucket = row.get("secondary_noise_bucket", "")
        audio_bucket = row.get("audio_bucket", "")
        bucket_hours[bucket] += represented_hours
        if row_flags:
            full_route_flagged_hours += represented_hours
        for flag in row_flags:
            all_flag_counts[flag] += 1
            all_flag_hours[flag] += represented_hours

        if key(row) not in stop_go_keys:
            continue
        stop_bucket_hours[bucket] += represented_hours
        if not row_flags:
            continue
        stop_review_flagged_hours += represented_hours
        if audio_bucket == "human_audio_clean_exception":
            stop_review_audio_exception_hours += represented_hours
        if audio_bucket == "machine_audio_clean_pass":
            stop_review_machine_pass_flagged_hours += represented_hours
        for flag in row_flags:
            stop_flag_counts[flag] += 1
            stop_flag_hours[flag] += represented_hours
        stop_review_flagged_rows.append(
            {
                "pack": row.get("pack", ""),
                "row_index": row.get("row_index", ""),
                "id": row.get("id", ""),
                "represented_duration_hours": represented_hours,
                "audio_bucket": audio_bucket,
                "secondary_noise_flags": ",".join(row_flags),
                "rms_dbfs": row.get("rms_dbfs", ""),
                "noise_floor_dbfs_p10": row.get("noise_floor_dbfs_p10", ""),
                "low_band_ratio": row.get("low_band_ratio", ""),
                "high_band_ratio": row.get("high_band_ratio", ""),
                "spectral_flatness": row.get("spectral_flatness", ""),
                "audio_file": row.get("audio_file", ""),
            }
        )

    stop_review_flagged_rows.sort(
        key=lambda row: (
            0 if row["audio_bucket"] == "human_audio_clean_exception" else 1,
            -float(row["represented_duration_hours"]),
            row["id"],
        )
    )

    measured_tools = [
        {
            "tool": "basic_audio_metrics_and_ast_events",
            "status": "measured",
            "acceptance_power": "prefill_or_route_only",
            "evidence_hours": h(background.get("machine_audio_clean_pass_represented_hours", 0)),
            "hole": "Can miss quiet room tone, low music beds, overlap, and perceptual artifacts.",
        },
        {
            "tool": "secondary_noise_proxy",
            "status": "measured",
            "acceptance_power": "risk_route_only",
            "evidence_hours": h(full_route_flagged_hours),
            "hole": "Flags likely acoustic risk but does not prove reject or accept.",
        },
        {
            "tool": "k2_noisereduce_fastconformer_comparison",
            "status": noisereduce_asr.get("status", ""),
            "acceptance_power": "enhancement_text_stability_only",
            "evidence_hours": h(noisereduce_asr.get("enhanced_asr_better_hours", 0)),
            "hole": "ASR can improve while audio still has artifacts or speaker damage.",
        },
        {
            "tool": "FastConformer transcript agreement",
            "status": "measured_for_text_not_audio",
            "acceptance_power": "text_match_only",
            "evidence_hours": h(automation.get("machine_proposed_keep_hours", 0)),
            "hole": "Stable captions/transcripts do not prove waveform cleanliness.",
        },
    ]
    proposed_tools = [
        {
            "tool": "DeepFilterNet3 residual comparison",
            "status": "script_present_runtime_not_scored",
            "target": "secondary_proxy_flagged stop/go rows",
            "reason": "Independent denoise/residual check for steady noise and artifact risk.",
        },
        {
            "tool": "Demucs/vocal-stem comparison",
            "status": "plan_present_runtime_not_scored",
            "target": "music-bed or high-low-band rows",
            "reason": "Separates speech-vocal candidate but has high TTS artifact risk.",
        },
        {
            "tool": "perceptual MOS/background-noise model",
            "status": "not_scored",
            "target": "all machine-pass and exception rows",
            "reason": "Adds a separate perceptual signal after calibration against labeled samples.",
        },
        {
            "tool": "overlap/speaker-change detector",
            "status": "not_scored",
            "target": "single-speaker and TTS-suitable fields",
            "reason": "Audio-clean metrics do not catch all overlap or unstable speaker timbre.",
        },
    ]

    tsv_rows = []
    for flag, count in sorted(stop_flag_counts.items()):
        tsv_rows.append(
            {
                "scope": "stop_go_review",
                "item": flag,
                "rows": count,
                "represented_hours": h(stop_flag_hours[flag]),
                "counted_clean_hours": 0.0,
                "note": "Flagged rows stay routed for review or stronger automation.",
            }
        )
    for flag, count in sorted(all_flag_counts.items()):
        tsv_rows.append(
            {
                "scope": "full_candidate_route",
                "item": flag,
                "rows": count,
                "represented_hours": h(all_flag_hours[flag]),
                "counted_clean_hours": 0.0,
                "note": "Full route flag exposure; not acceptance accounting.",
            }
        )

    board = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_background_noise_holes_board_not_acceptance",
        "represented_candidate_hours": h(background.get("represented_candidate_hours", 0)),
        "machine_audio_clean_pass_hours": h(background.get("machine_audio_clean_pass_represented_hours", 0)),
        "human_audio_clean_exception_hours": h(background.get("human_audio_clean_exception_represented_hours", 0)),
        "full_route_secondary_flagged_hours": h(full_route_flagged_hours),
        "stop_go_review_rows": len(stop_go_rows),
        "stop_go_secondary_flagged_rows": len(stop_review_flagged_rows),
        "stop_go_secondary_flagged_hours": h(stop_review_flagged_hours),
        "stop_go_audio_exception_flagged_hours": h(stop_review_audio_exception_hours),
        "stop_go_machine_pass_but_flagged_hours": h(stop_review_machine_pass_flagged_hours),
        "enhanced_asr_better_hours": h(noisereduce_asr.get("enhanced_asr_better_hours", 0)),
        "current_counted_clean_hours": 0.0,
        "measured_tools": measured_tools,
        "proposed_tools": proposed_tools,
        "full_route_flag_counts": dict(sorted(all_flag_counts.items())),
        "full_route_flag_hours": {flag: h(value) for flag, value in sorted(all_flag_hours.items())},
        "stop_go_flag_counts": dict(sorted(stop_flag_counts.items())),
        "stop_go_flag_hours": {flag: h(value) for flag, value in sorted(stop_flag_hours.items())},
        "priority_rows": stop_review_flagged_rows[:50],
        "all_priority_rows": stop_review_flagged_rows,
        "known_holes": [
            "Automation currently measures audio-clean proxies, not final TTS-base suitability.",
            "FastConformer and generated/stable captions are transcript evidence only.",
            "Secondary proxy flags are useful precisely because primary pass thresholds can miss acoustic risk.",
            "Denoised or separated audio must beat raw on ASR/text, audio metrics, and artifact checks before any promotion.",
            "No current automated tool alone proves single-speaker stable timbre for TTS.",
        ],
        "counting_rule": "This board counts 0 clean hours. It ranks non-human evidence and holes for review or future model scoring.",
        "source_artifacts": {
            "background": str(args.background),
            "secondary_tsv": str(args.secondary_tsv),
            "stop_go_review": str(args.stop_go_review),
            "automation": str(args.automation),
            "noisereduce_asr": str(args.noisereduce_asr),
            "stronger_decision": str(args.stronger_decision),
        },
        "out_tsv": str(args.out_tsv),
        "out_md": str(args.out_md),
    }

    args.out_json.write_text(json.dumps(board, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        fields = ["scope", "item", "rows", "represented_hours", "counted_clean_hours", "note"]
        writer = csv.DictWriter(f, fields, delimiter="\t")
        writer.writeheader()
        writer.writerows(tsv_rows)

    md = [
        "# Background-noise holes board",
        "",
        f"Status: **{board['status']}**",
        "",
        f"Represented route: **{board['represented_candidate_hours']}h**. Machine audio-clean pass: **{board['machine_audio_clean_pass_hours']}h**. Human audio-clean exceptions: **{board['human_audio_clean_exception_hours']}h**.",
        f"Stop/go review noise exposure: **{board['stop_go_secondary_flagged_rows']}** rows / **{board['stop_go_secondary_flagged_hours']}h** flagged; **{board['stop_go_audio_exception_flagged_hours']}h** are already audio-clean exceptions and **{board['stop_go_machine_pass_but_flagged_hours']}h** machine-pass rows still have secondary flags.",
        f"Enhanced-ASR-better noisereduce exposure: **{board['enhanced_asr_better_hours']}h**. Counted clean hours from this board: **{board['current_counted_clean_hours']}h**.",
        "",
        "## Measured Tools",
        "",
        *line_table(
            ["Tool", "Status", "Power", "Evidence h", "Hole"],
            [
                [row["tool"], row["status"], row["acceptance_power"], row["evidence_hours"], row["hole"]]
                for row in measured_tools
            ],
        ),
        "",
        "## Stop/Go Flag Exposure",
        "",
        *line_table(
            ["Flag", "Rows", "Represented h"],
            [[flag, stop_flag_counts[flag], h(stop_flag_hours[flag])] for flag in sorted(stop_flag_counts)],
        ),
        "",
        "## Proposed Next Tools",
        "",
        *line_table(
            ["Tool", "Status", "Target", "Reason"],
            [[row["tool"], row["status"], row["target"], row["reason"]] for row in proposed_tools],
        ),
        "",
        "## Known Holes",
        "",
        *[f"- {hole}" for hole in board["known_holes"]],
        "",
        f"Counting rule: {board['counting_rule']}",
    ]
    args.out_md.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(json.dumps({"out_json": str(args.out_json), "status": board["status"]}, indent=2))


if __name__ == "__main__":
    main()
