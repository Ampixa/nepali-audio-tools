#!/usr/bin/env python3
"""Write a machine-QC low-risk triage view for the 1000h clean-audio path."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_BLOCKER_BOARD = CATALOG / "clean_audio_1000h_closure_blocker_board_20260614.json"
DEFAULT_TTS_AUDIO_QUALITY = CATALOG / "k2_tts_audio_unique_prefinal_audio_quality_20260614.json"
DEFAULT_TTS_FINAL_GATE = CATALOG / "tts_final_acceptance_gate_audit_20260614.json"
DEFAULT_INDIC_AUDIO_QUALITY = CATALOG / "k2_ai4bharat_indicvoices_r_prefinal_audio_quality_20260614.json"
DEFAULT_INDIC_READINESS = CATALOG / "ai4bharat_indicvoices_r_acceptance_readiness_20260614.json"
DEFAULT_INDIC_POLICY_PACKET = CATALOG / "ai4bharat_indicvoices_r_policy_decision_packet_20260614.json"
DEFAULT_LABEL_STATUS = CATALOG / "shortest_path_labeling_status_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "machine_low_risk_1000h_triage_20260614.json"
DEFAULT_OUT_MD = CATALOG / "machine_low_risk_1000h_triage_20260614.md"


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


def low_risk_summary(name: str, quality: dict[str, Any], counted_now: float, blockers: list[str]) -> dict[str, Any]:
    overall = quality["overall"]
    duration_hours = float(overall["duration_hours"])
    risk_hours = float(overall["risk_hours"])
    audited_rows = int(overall["audited_rows"])
    risk_rows = int(overall["risk_rows"])
    low_risk_hours = round(duration_hours - risk_hours, 6)
    low_risk_rows = audited_rows - risk_rows
    return {
        "source": name,
        "counted_now_hours": counted_now,
        "candidate_hours": duration_hours,
        "candidate_rows": audited_rows,
        "machine_risk_hours": risk_hours,
        "machine_risk_rows": risk_rows,
        "machine_low_risk_hours": low_risk_hours,
        "machine_low_risk_rows": low_risk_rows,
        "risk_row_pct": overall["risk_row_pct"],
        "machine_risk_flags": {
            "sample_rate_bad_rows": overall["sample_rate_bad_rows"],
            "channels_bad_rows": overall["channels_bad_rows"],
            "duration_delta_rows": overall["duration_delta_rows"],
            "very_quiet_rows": overall["very_quiet_rows"],
            "very_loud_rows": overall["very_loud_rows"],
            "clipping_risk_rows": overall["clipping_risk_rows"],
            "high_near_silence_rows": overall["high_near_silence_rows"],
            "too_short_rows": overall["too_short_rows"],
            "too_long_rows": overall["too_long_rows"],
        },
        "acceptance_blockers": blockers,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--blocker-board", type=Path, default=DEFAULT_BLOCKER_BOARD)
    parser.add_argument("--tts-audio-quality", type=Path, default=DEFAULT_TTS_AUDIO_QUALITY)
    parser.add_argument("--tts-final-gate", type=Path, default=DEFAULT_TTS_FINAL_GATE)
    parser.add_argument("--indic-audio-quality", type=Path, default=DEFAULT_INDIC_AUDIO_QUALITY)
    parser.add_argument("--indic-readiness", type=Path, default=DEFAULT_INDIC_READINESS)
    parser.add_argument("--indic-policy-packet", type=Path, default=DEFAULT_INDIC_POLICY_PACKET)
    parser.add_argument("--label-status", type=Path, default=DEFAULT_LABEL_STATUS)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    board = read_json(args.blocker_board)
    tts_quality = read_json(args.tts_audio_quality)
    tts_final_gate = read_json(args.tts_final_gate)
    indic_quality = read_json(args.indic_audio_quality)
    indic_readiness = read_json(args.indic_readiness)
    indic_policy_packet = read_json(args.indic_policy_packet)
    label_status = read_json(args.label_status)

    tts = low_risk_summary(
        "current_audio_unique_tts_silver",
        tts_quality,
        float(tts_final_gate["ready_final_tts_base_hours"]),
        ["human_listening_labels", "final_promotion_closure", "acceptance_decision"],
    )
    indic = low_risk_summary(
        "AI4Bharat_IndicVoices_R_Nepali",
        indic_quality,
        float(indic_readiness["counted_clean_hours"]),
        list(indic_readiness["blocking_gates"]),
    )

    accepted_clean_hours = float(board["accepted_clean_hours"])
    base_gap_hours = float(board["base_gap_hours"])
    combined_low_risk_hours = round(tts["machine_low_risk_hours"] + indic["machine_low_risk_hours"], 6)
    projected_with_low_risk_hours = round(accepted_clean_hours + combined_low_risk_hours, 6)
    projected_low_risk_surplus_hours = round(projected_with_low_risk_hours - 1000.0, 6)
    tts_low_risk_gap_after_acceptance = round(1000.0 - (accepted_clean_hours + tts["machine_low_risk_hours"]), 6)
    indic_low_risk_needed_after_tts_low_risk_pct = round(
        100.0 * max(tts_low_risk_gap_after_acceptance, 0.0) / indic["machine_low_risk_hours"],
        3,
    )

    triage = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "triage_only_not_acceptance",
        "accepted_clean_hours": accepted_clean_hours,
        "base_gap_hours": base_gap_hours,
        "counted_clean_hours_added": 0.0,
        "sources": [tts, indic],
        "combined_machine_low_risk_hours": combined_low_risk_hours,
        "projected_hours_if_machine_low_risk_accepted": projected_with_low_risk_hours,
        "projected_surplus_if_machine_low_risk_accepted": projected_low_risk_surplus_hours,
        "tts_low_risk_gap_after_acceptance_hours": tts_low_risk_gap_after_acceptance,
        "indic_low_risk_needed_after_tts_low_risk_pct": indic_low_risk_needed_after_tts_low_risk_pct,
        "shortest_path_label_status": {
            "total_rows": label_status["total_rows"],
            "labeled_rows": label_status["labeled_rows"],
            "unlabeled_rows": label_status["unlabeled_rows"],
        },
        "decision_implication": (
            "A strict policy that excludes machine-risk rows could still close 1000h using TTS low-risk "
            "plus IndicVoices low-risk hours, but this remains uncounted until listening labels, policy, "
            "final promotion, and acceptance accounting close."
        ),
        "open_holes": [
            "Machine low-risk means no flags from the current QC thresholds; it is not human-verified cleanliness.",
            "The existing acceptance rule still requires human listening labels and explicit final acceptance.",
            "IndicVoices remains blocked by license policy and machine-risk policy; the policy packet is not approval.",
            "Generated/stable captions do not prove acoustic quality, speaker consistency, or TTS suitability.",
            "Near-duplicate audio beyond exact PCM and broader speaker/session balance are not proven by this triage.",
        ],
        "counting_rule": (
            "This artifact does not add accepted hours. It only shows that the no-risk-flag slices are large enough "
            "to make a risk-exclusion acceptance strategy viable if the remaining gates pass."
        ),
        "source_artifacts": {
            "blocker_board": str(args.blocker_board),
            "tts_audio_quality": str(args.tts_audio_quality),
            "tts_final_gate": str(args.tts_final_gate),
            "indic_audio_quality": str(args.indic_audio_quality),
            "indic_readiness": str(args.indic_readiness),
            "indic_policy_packet": str(args.indic_policy_packet),
            "label_status": str(args.label_status),
        },
    }

    args.out_json.write_text(json.dumps(triage, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Machine low-risk 1000h triage",
        "",
        f"Generated: {triage['generated_at']}",
        "",
        "## Summary",
        "",
        *line_table(
            ["Metric", "Value"],
            [
                ["status", triage["status"]],
                ["accepted clean hours", accepted_clean_hours],
                ["base gap hours", base_gap_hours],
                ["counted clean hours added", triage["counted_clean_hours_added"]],
                ["combined machine low-risk hours", combined_low_risk_hours],
                ["projected hours if machine low-risk accepted", projected_with_low_risk_hours],
                ["projected surplus if machine low-risk accepted", projected_low_risk_surplus_hours],
                ["shortest-path labels", f"{label_status['labeled_rows']} / {label_status['total_rows']}"],
            ],
        ),
        "",
        "## Sources",
        "",
        *line_table(
            ["Source", "Candidate h", "Risk h", "Low-risk h", "Candidate rows", "Risk rows", "Low-risk rows", "Blockers"],
            [
                [
                    source["source"],
                    source["candidate_hours"],
                    source["machine_risk_hours"],
                    source["machine_low_risk_hours"],
                    source["candidate_rows"],
                    source["machine_risk_rows"],
                    source["machine_low_risk_rows"],
                    ",".join(source["acceptance_blockers"]),
                ]
                for source in triage["sources"]
            ],
        ),
        "",
        "## Decision Implication",
        "",
        triage["decision_implication"],
        "",
        f"If TTS low-risk hours were accepted first, the remaining gap would be {tts_low_risk_gap_after_acceptance}h. That would require {indic_low_risk_needed_after_tts_low_risk_pct}% of the IndicVoices low-risk slice.",
        "",
        "## Open Holes",
        "",
        *[f"- {hole}" for hole in triage["open_holes"]],
        "",
        f"Counting rule: {triage['counting_rule']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)


if __name__ == "__main__":
    main()
