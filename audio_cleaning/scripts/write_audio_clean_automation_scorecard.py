#!/usr/bin/env python3
"""Summarize automated audio-clean evidence and its holes."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_BACKGROUND = CATALOG / "background_noise_automation_coverage_20260614.json"
DEFAULT_SECONDARY = CATALOG / "secondary_noise_proxy_audit_20260614.json"
DEFAULT_STRONGER_DECISION = CATALOG / "stronger_noise_automation_decision_20260614.json"
DEFAULT_STRONGER_PROBE = CATALOG / "stop_go_stronger_noise_probe_20260614.json"
DEFAULT_NOISEREDUCE_SUMMARY = CATALOG / "stop_go_noisereduce_probe_summary_20260614.json"
DEFAULT_NOISEREDUCE_ASR = CATALOG / "stop_go_noisereduce_asr_comparison_summary_20260614.json"
DEFAULT_DEEPFILTER = CATALOG / "deepfilter_noise_probe_allflagged_20260615.json"
DEFAULT_DEEPFILTER_ASR = CATALOG / "deepfilter_asr_comparison_allflagged_summary_20260615.json"
DEFAULT_AUDIO_EVIDENCE = CATALOG / "low_risk_machine_audio_evidence_20260614.json"
DEFAULT_ASR_PREFILL = CATALOG / "asr_assisted_machine_label_prefill_20260614.json"
DEFAULT_FASTCONFORMER_FULL = CATALOG / "fastconformer_space_text_match_full_20260614.json"
DEFAULT_MACHINE_FRONTIER = CATALOG / "machine_acceptance_frontier_20260614.json"
DEFAULT_POLICY_BOARD = CATALOG / "policy_export_gate_board_20260615.json"
DEFAULT_OUT_JSON = CATALOG / "audio_clean_automation_scorecard_20260615.json"
DEFAULT_OUT_TSV = CATALOG / "audio_clean_automation_scorecard_20260615.tsv"
DEFAULT_OUT_MD = CATALOG / "audio_clean_automation_scorecard_20260615.md"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def h(value: Any) -> float:
    try:
        return round(float(value), 6)
    except (TypeError, ValueError):
        return 0.0


def line_table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def add_row(
    rows: list[dict[str, Any]],
    *,
    tool: str,
    role: str,
    status: str,
    scope_hours: float,
    machine_pass_hours: float = 0.0,
    risk_or_exception_hours: float = 0.0,
    candidate_hours: float = 0.0,
    counted_hours: float = 0.0,
    acceptance_power: str,
    main_hole: str,
    evidence: str,
) -> None:
    rows.append(
        {
            "tool": tool,
            "role": role,
            "status": status,
            "scope_hours": h(scope_hours),
            "machine_pass_hours": h(machine_pass_hours),
            "risk_or_exception_hours": h(risk_or_exception_hours),
            "candidate_hours": h(candidate_hours),
            "counted_hours": h(counted_hours),
            "acceptance_power": acceptance_power,
            "main_hole": main_hole,
            "evidence": evidence,
        }
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--background", type=Path, default=DEFAULT_BACKGROUND)
    parser.add_argument("--secondary", type=Path, default=DEFAULT_SECONDARY)
    parser.add_argument("--stronger-decision", type=Path, default=DEFAULT_STRONGER_DECISION)
    parser.add_argument("--stronger-probe", type=Path, default=DEFAULT_STRONGER_PROBE)
    parser.add_argument("--noisereduce-summary", type=Path, default=DEFAULT_NOISEREDUCE_SUMMARY)
    parser.add_argument("--noisereduce-asr", type=Path, default=DEFAULT_NOISEREDUCE_ASR)
    parser.add_argument("--deepfilter", type=Path, default=DEFAULT_DEEPFILTER)
    parser.add_argument("--deepfilter-asr", type=Path, default=DEFAULT_DEEPFILTER_ASR)
    parser.add_argument("--audio-evidence", type=Path, default=DEFAULT_AUDIO_EVIDENCE)
    parser.add_argument("--asr-prefill", type=Path, default=DEFAULT_ASR_PREFILL)
    parser.add_argument("--fastconformer-full", type=Path, default=DEFAULT_FASTCONFORMER_FULL)
    parser.add_argument("--machine-frontier", type=Path, default=DEFAULT_MACHINE_FRONTIER)
    parser.add_argument("--policy-board", type=Path, default=DEFAULT_POLICY_BOARD)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    background = read_json(args.background)
    secondary = read_json(args.secondary)
    stronger_decision = read_json(args.stronger_decision)
    stronger_probe = read_json(args.stronger_probe)
    noisereduce = read_json(args.noisereduce_summary)
    noisereduce_asr = read_json(args.noisereduce_asr)
    deepfilter = read_json(args.deepfilter)
    deepfilter_asr = read_json(args.deepfilter_asr)
    audio_evidence = read_json(args.audio_evidence)
    asr_prefill = read_json(args.asr_prefill)
    fastconformer = read_json(args.fastconformer_full)
    frontier = read_json(args.machine_frontier)
    policy_board = read_json(args.policy_board)

    rows: list[dict[str, Any]] = []
    add_row(
        rows,
        tool="basic_audio_metrics_and_ast_events",
        role="primary background-noise/music/speech/level routing",
        status=str(background.get("status", "")),
        scope_hours=background.get("represented_candidate_hours", 0),
        machine_pass_hours=background.get("machine_audio_clean_pass_represented_hours", 0),
        risk_or_exception_hours=background.get("human_audio_clean_exception_represented_hours", 0),
        acceptance_power="prefill_audio_clean_pass_only",
        main_hole="Subtle room tone, music beds, overlap, perceptual distortion, and source/license policy still require review or stronger evidence.",
        evidence=str(args.background),
    )
    add_row(
        rows,
        tool="secondary_noise_proxy",
        role="extra background-noise flags over stop/go route",
        status=str(secondary.get("status", "")),
        scope_hours=secondary.get("represented_candidate_hours", 0),
        risk_or_exception_hours=secondary.get("secondary_proxy_flagged_represented_hours", 0),
        acceptance_power="risk_route_only",
        main_hole="Can flag likely steady noise/rumble/level/clipping issues but cannot accept clean TTS-base rows.",
        evidence=str(args.secondary),
    )
    add_row(
        rows,
        tool="spectral_subtraction_probe",
        role="stronger no-human routing for secondary-flagged stop/go rows",
        status=str(stronger_probe.get("status", stronger_decision.get("status", ""))),
        scope_hours=stronger_probe.get("represented_hours", stronger_decision.get("current_secondary_proxy_flagged_hours", 0)),
        candidate_hours=stronger_probe.get("promising_hours", 0),
        risk_or_exception_hours=stronger_probe.get("raw_preferred_hours", 0),
        acceptance_power="enhancement_routing_only",
        main_hole="In-memory probe does not save accepted audio and does not prove enhanced audio is artifact-free.",
        evidence=str(args.stronger_probe),
    )
    add_row(
        rows,
        tool="k2_noisereduce_probe",
        role="actual k2 noisereduce before/after diagnostic",
        status=str(noisereduce.get("status", "")),
        scope_hours=noisereduce.get("represented_hours", 0),
        candidate_hours=noisereduce.get("candidate_hours", 0),
        risk_or_exception_hours=noisereduce.get("artifact_risk_hours", 0),
        acceptance_power="diagnostic_enhancement_only",
        main_hole="Most promising rows still preferred raw or had artifact risk; noisereduce output is not final TTS-base data.",
        evidence=str(args.noisereduce_summary),
    )
    add_row(
        rows,
        tool="deepfilter_noise_probe",
        role="local DeepFilterNet raw-vs-enhanced diagnostic on all secondary-flagged stop/go rows",
        status=str(deepfilter.get("status", "")),
        scope_hours=deepfilter.get("represented_hours", 0),
        candidate_hours=deepfilter.get("candidate_hours", 0),
        risk_or_exception_hours=deepfilter.get("no_clear_gain_hours", 0),
        acceptance_power="diagnostic_enhancement_only",
        main_hole="DeepFilter improved some noise floors, but outputs still need ASR/text, artifact, and speaker checks before promotion.",
        evidence=str(args.deepfilter),
    )
    add_row(
        rows,
        tool="fastconformer_raw_vs_noisereduce",
        role="ASR text stability comparison for enhanced candidates",
        status=str(noisereduce_asr.get("status", "")),
        scope_hours=noisereduce_asr.get("represented_hours", 0),
        machine_pass_hours=noisereduce_asr.get("enhanced_asr_better_hours", 0),
        risk_or_exception_hours=noisereduce_asr.get("raw_asr_better_hours", 0),
        candidate_hours=noisereduce_asr.get("asr_tie_hours", 0),
        acceptance_power="text_match_routing_only",
        main_hole="ASR agreement is not background-noise proof and cannot approve speaker suitability or enhancement artifacts.",
        evidence=str(args.noisereduce_asr),
    )
    add_row(
        rows,
        tool="fastconformer_raw_vs_deepfilter",
        role="ASR text stability comparison for DeepFilter candidates",
        status=str(deepfilter_asr.get("status", "")),
        scope_hours=deepfilter_asr.get("represented_hours", 0),
        machine_pass_hours=deepfilter_asr.get("enhanced_asr_better_hours", 0),
        risk_or_exception_hours=deepfilter_asr.get("raw_asr_better_hours", 0),
        candidate_hours=deepfilter_asr.get("asr_tie_hours", 0),
        acceptance_power="text_stability_routing_only",
        main_hole="ASR tie means transcript stability was preserved, not that DeepFilter audio is artifact-free or speaker-suitable.",
        evidence=str(args.deepfilter_asr),
    )
    add_row(
        rows,
        tool="fastconformer_space_text_match",
        role="caption/transcript match triage",
        status=str(fastconformer.get("status", "")),
        scope_hours=frontier.get("candidate_hours", 0),
        machine_pass_hours=frontier.get("machine_proposed_keep_represented_hours", 0),
        risk_or_exception_hours=frontier.get("human_exception_represented_hours", 0),
        acceptance_power="text_match_prefill_only",
        main_hole="The public HF match is the voidash Nepali FastConformer model/Space; no public ampixa FastConformer match was found in the latest manual HF check. ASR is not audio-clean acceptance.",
        evidence=str(args.fastconformer_full),
    )
    add_row(
        rows,
        tool="machine_acceptance_frontier",
        role="combines audio-clean, text-match, single-speaker, and TTS suitability proposals",
        status=str(frontier.get("status", "")),
        scope_hours=frontier.get("candidate_hours", 0),
        machine_pass_hours=frontier.get("machine_proposed_keep_represented_hours", 0),
        risk_or_exception_hours=frontier.get("human_exception_represented_hours", 0),
        candidate_hours=frontier.get("machine_proposed_keep_represented_hours", 0),
        acceptance_power="policy_audit_required_before_counting",
        main_hole="Machine all-pass rows still need policy decision, audit export, and final packaging before counting.",
        evidence=str(args.machine_frontier),
    )

    machine_pass_hours = h(background.get("machine_audio_clean_pass_represented_hours", 0))
    audio_exception_hours = h(background.get("human_audio_clean_exception_represented_hours", 0))
    secondary_flagged_hours = h(secondary.get("secondary_proxy_flagged_represented_hours", 0))
    noisereduce_candidate_hours = h(noisereduce.get("candidate_hours", 0))
    deepfilter_candidate_hours = h(deepfilter.get("candidate_hours", 0))
    deepfilter_asr_tie_hours = h(deepfilter_asr.get("asr_tie_hours", 0))
    enhanced_asr_better_hours = h(noisereduce_asr.get("enhanced_asr_better_hours", 0))
    machine_keep_hours = h(frontier.get("machine_proposed_keep_represented_hours", 0))
    final_ready_hours = h(policy_board.get("final_tts_base_ready_hours", 0))
    countable_now = 0.0

    scorecard = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_audio_clean_automation_scorecard_not_acceptance",
        "represented_candidate_hours": h(background.get("represented_candidate_hours", frontier.get("candidate_hours", 0))),
        "machine_audio_clean_pass_hours": machine_pass_hours,
        "audio_clean_exception_hours": audio_exception_hours,
        "secondary_proxy_flagged_hours": secondary_flagged_hours,
        "machine_proposed_keep_hours": machine_keep_hours,
        "noisereduce_candidate_hours": noisereduce_candidate_hours,
        "deepfilter_candidate_hours": deepfilter_candidate_hours,
        "deepfilter_asr_tie_hours": deepfilter_asr_tie_hours,
        "enhanced_asr_better_hours": enhanced_asr_better_hours,
        "final_tts_base_ready_hours": final_ready_hours,
        "automation_countable_clean_hours_now": countable_now,
        "rows": rows,
        "tool_count": len(rows),
        "strongest_nonhuman_claim": (
            f"{machine_pass_hours}h have automated audio-clean pass evidence; "
            f"{machine_keep_hours}h are machine-proposed all-pass keep candidates."
        ),
        "what_labels_mean_here": (
            "Labels are stop/go acceptance fields for TTS-base use: audio clean, transcript/text match, single speaker, "
            "and speaker suitable for TTS. They are not ASR training labels."
        ),
        "counting_rule": (
            "Automation may prefill or route review, but it counts 0 final TTS-base hours until policy/audit exports, "
            "human or approved machine acceptance, packaging, and validation close."
        ),
        "known_holes": [
            "Background-noise classifiers and thresholds can miss quiet room tone, music beds, speaker overlap, and denoising artifacts.",
            "FastConformer validates transcript stability only; it does not prove clean audio.",
            "Generated/stable captions remain transcript evidence, not source/license or audio-clean acceptance.",
            "The 71.264778h machine-proposed keep pool is blocked by policy decision and audit export.",
            "Noisereduce found only 6.312507h diagnostic candidates and just 0.928516h where enhanced ASR was better.",
            f"DeepFilter found {deepfilter_candidate_hours}h diagnostic candidates across all secondary-flagged rows, but they still need ASR/artifact checks.",
            f"FastConformer raw-vs-DeepFilter found {deepfilter_asr_tie_hours}h of ASR ties, preserving text stability but not proving audio acceptance.",
        ],
        "source_artifacts": {
            "background": str(args.background),
            "secondary": str(args.secondary),
            "stronger_decision": str(args.stronger_decision),
            "stronger_probe": str(args.stronger_probe),
            "noisereduce_summary": str(args.noisereduce_summary),
            "noisereduce_asr": str(args.noisereduce_asr),
            "deepfilter": str(args.deepfilter),
            "deepfilter_asr": str(args.deepfilter_asr),
            "audio_evidence": str(args.audio_evidence),
            "asr_prefill": str(args.asr_prefill),
            "fastconformer_full": str(args.fastconformer_full),
            "machine_frontier": str(args.machine_frontier),
            "policy_board": str(args.policy_board),
        },
        "out_tsv": str(args.out_tsv),
        "out_md": str(args.out_md),
    }

    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(scorecard, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        fieldnames = [
            "tool",
            "role",
            "status",
            "scope_hours",
            "machine_pass_hours",
            "risk_or_exception_hours",
            "candidate_hours",
            "counted_hours",
            "acceptance_power",
            "main_hole",
            "evidence",
        ]
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)

    md = [
        "# Audio-clean automation scorecard",
        "",
        f"Status: **{scorecard['status']}**",
        "",
        f"Represented candidate hours: **{scorecard['represented_candidate_hours']}h**",
        f"Automated audio-clean pass evidence: **{scorecard['machine_audio_clean_pass_hours']}h**",
        f"Machine-proposed all-pass keep candidates: **{scorecard['machine_proposed_keep_hours']}h**",
        f"Countable final TTS-base hours from automation now: **{scorecard['automation_countable_clean_hours_now']}h**",
        "",
        f"Labels here: {scorecard['what_labels_mean_here']}",
        "",
        *line_table(
            ["Tool", "Role", "Scope h", "Pass h", "Risk h", "Candidate h", "Acceptance power"],
            [
                [
                    row["tool"],
                    row["role"],
                    row["scope_hours"],
                    row["machine_pass_hours"],
                    row["risk_or_exception_hours"],
                    row["candidate_hours"],
                    row["acceptance_power"],
                ]
                for row in rows
            ],
        ),
        "",
        f"Counting rule: {scorecard['counting_rule']}",
    ]
    args.out_md.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(json.dumps({"out_json": str(args.out_json), "status": scorecard["status"], "tool_count": len(rows)}, indent=2))


if __name__ == "__main__":
    main()
