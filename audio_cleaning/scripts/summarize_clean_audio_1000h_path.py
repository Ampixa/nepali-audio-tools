#!/usr/bin/env python3
"""Summarize concrete paths from current evidence to 1000h clean audio."""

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
DEFAULT_TTS_ROLLUP = CATALOG / "tts_silver_pair_rollup_20260613.json"
DEFAULT_CANDIDATE_POOL = CATALOG / "tts_candidate_pool_rollup_20260613.json"
DEFAULT_LISTENING_MASTER = CATALOG / "tts_listening_master_queue_20260613.json"
DEFAULT_AUDIO_UNIQUE_MANIFESTS = CATALOG / "k2_tts_audio_unique_manifest_build_20260613.json"
DEFAULT_TTS_FINAL_ACCEPTANCE_GATE = CATALOG / "tts_final_acceptance_gate_audit_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "clean_audio_1000h_path_20260613.json"
DEFAULT_OUT_TSV = CATALOG / "clean_audio_1000h_path_20260613.tsv"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def ledger_item(rows: list[dict[str, str]], name: str) -> dict[str, str]:
    for row in rows:
        if row["ledger_item"] == name:
            return row
    raise KeyError(name)


def r6(value: float) -> float:
    return round(value, 6)


def scenario(name: str, hours: float, status: str, blocker: str, next_action: str) -> dict[str, Any]:
    target = 1000.0
    gap = max(0.0, target - hours)
    surplus = max(0.0, hours - target)
    return {
        "scenario": name,
        "projected_hours": r6(hours),
        "gap_to_1000h": r6(gap),
        "surplus_over_1000h": r6(surplus),
        "status": status,
        "blocker": blocker,
        "next_action": next_action,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    parser.add_argument("--tts-rollup", type=Path, default=DEFAULT_TTS_ROLLUP)
    parser.add_argument("--candidate-pool", type=Path, default=DEFAULT_CANDIDATE_POOL)
    parser.add_argument("--listening-master", type=Path, default=DEFAULT_LISTENING_MASTER)
    parser.add_argument("--audio-unique-manifests", type=Path, default=DEFAULT_AUDIO_UNIQUE_MANIFESTS)
    parser.add_argument("--tts-final-acceptance-gate", type=Path, default=DEFAULT_TTS_FINAL_ACCEPTANCE_GATE)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    ledger = read_tsv(args.ledger)
    tts = read_json(args.tts_rollup)
    candidate_pool = read_json(args.candidate_pool)
    listening_master = read_json(args.listening_master)
    audio_unique = read_json(args.audio_unique_manifests) if args.audio_unique_manifests.exists() else {}
    final_acceptance_gate = read_json(args.tts_final_acceptance_gate) if args.tts_final_acceptance_gate.exists() else {}

    accepted_asr = float(ledger_item(ledger, "hf_asr_accepted_base")["hours"])
    accepted_gap = float(ledger_item(ledger, "current_verified_asr_gap_to_1000")["hours"])
    verified_tts_silver = float(tts["verified_nonoverlap_tts_silver_hours"])
    audio_unique_tts_silver = float(audio_unique.get("output_hours") or verified_tts_silver)
    audio_unique_tts_rows = int(audio_unique.get("output_rows") or tts["verified_nonoverlap_tts_silver_rows"])
    duplicate_drop_hours = float(audio_unique.get("dropped_hours") or 0.0)
    duplicate_drop_rows = int(audio_unique.get("dropped_rows") or 0)
    final_tts_base_ready = float(candidate_pool["final_tts_base_ready_hours"])
    guarded_candidate = float(candidate_pool["guarded_estimated_candidate_hours"])
    active_gate_candidate = float(candidate_pool["active_gate_candidate_hours"])
    metadata_ready_candidate = float(candidate_pool["metadata_ready_candidate_hours"])
    master_rows = int(listening_master["master_review_rows"])
    master_unlabeled = int(listening_master["master_unlabeled_rows"])
    final_gate_sample_rows = int(final_acceptance_gate.get("sample_rows") or master_rows)
    final_gate_unlabeled_rows = int(final_acceptance_gate.get("unlabeled_rows") or master_unlabeled)
    final_gate_base_rows = int(final_acceptance_gate.get("base_sample_rows") or master_rows)
    final_gate_qc_rows = int(final_acceptance_gate.get("qc_risk_sample_rows") or 0)
    final_label_blocker = (
        f"{final_gate_unlabeled_rows}/{final_gate_sample_rows} final acceptance labels open "
        f"({final_gate_base_rows} base + {final_gate_qc_rows} QC-risk)"
    )

    asr_plus_final_tts = accepted_asr + final_tts_base_ready
    asr_plus_verified_silver_if_accepted = accepted_asr + verified_tts_silver
    asr_plus_audio_unique_silver_if_accepted = accepted_asr + audio_unique_tts_silver
    asr_plus_silver_plus_guarded = accepted_asr + verified_tts_silver + guarded_candidate
    asr_plus_audio_unique_silver_plus_guarded = accepted_asr + audio_unique_tts_silver + guarded_candidate
    gap_after_silver = max(0.0, 1000.0 - asr_plus_verified_silver_if_accepted)
    gap_after_audio_unique_silver = max(0.0, 1000.0 - asr_plus_audio_unique_silver_if_accepted)
    guarded_yield_needed_after_silver = gap_after_silver / guarded_candidate if guarded_candidate else None
    guarded_yield_needed_after_audio_unique_silver = (
        gap_after_audio_unique_silver / guarded_candidate if guarded_candidate else None
    )

    scenarios = [
        scenario(
            "accepted_asr_only",
            accepted_asr,
            "current_source_of_record",
            "none for current accepted base",
            "Need 241.7965h more accepted clean audio to hit 1000h.",
        ),
        scenario(
            "accepted_asr_plus_final_tts_base_ready",
            asr_plus_final_tts,
            "no_improvement_yet",
            "final_tts_base_ready_hours=0",
            "Fill listening labels and close handoff/audio packaging before any TTS silver becomes final base.",
        ),
        scenario(
            "accepted_asr_plus_verified_tts_silver_if_promoted",
            asr_plus_verified_silver_if_accepted,
            "possible_after_labels_packaging_and_acceptance_decision",
            f"{final_label_blocker}; exact duplicate drop plan must be applied before final packaging",
            "Use this manifest-total scenario only for traceability; prefer the audio-unique scenario for conservative planning.",
        ),
        scenario(
            "accepted_asr_plus_audio_unique_tts_silver_if_promoted",
            asr_plus_audio_unique_silver_if_accepted,
            "conservative_possible_after_labels_packaging_and_acceptance_decision",
            f"{final_label_blocker}; audio-unique manifests staged on k2",
            "Use the local review UI, sync labels to source sheets, package from the audio-unique manifests, then decide whether these TTS silver pairs may be promoted into the accepted clean base.",
        ),
        scenario(
            "accepted_asr_plus_verified_tts_silver_plus_guarded_candidate",
            asr_plus_silver_plus_guarded,
            "covers_1000h_if_guarded_candidate_passes_gates",
            "guarded candidate requires explicit ACK_LISTENING_REVIEW=1 approval and full audio/text/dedupe/listening/handoff gates",
            "This uses the manifest silver total for traceability; prefer the audio-unique guarded scenario for conservative planning.",
        ),
        scenario(
            "accepted_asr_plus_audio_unique_tts_silver_plus_guarded_candidate",
            asr_plus_audio_unique_silver_plus_guarded,
            "covers_1000h_if_guarded_candidate_passes_gates",
            "guarded candidate requires explicit ACK_LISTENING_REVIEW=1 approval and full audio/text/dedupe/listening/handoff gates",
            f"After the {r6(audio_unique_tts_silver)}h audio-unique silver is accepted, the guarded {r6(guarded_candidate)}h candidate needs about {round(guarded_yield_needed_after_audio_unique_silver * 100, 3) if guarded_yield_needed_after_audio_unique_silver is not None else 'n/a'}% realized yield to close the remaining {r6(gap_after_audio_unique_silver)}h gap.",
        ),
    ]

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "target_hours": 1000.0,
        "accepted_asr_hours": r6(accepted_asr),
        "accepted_asr_gap_hours": r6(accepted_gap),
        "verified_tts_silver_hours": r6(verified_tts_silver),
        "audio_unique_tts_silver_hours": r6(audio_unique_tts_silver),
        "audio_unique_tts_silver_rows": audio_unique_tts_rows,
        "exact_duplicate_drop_hours": r6(duplicate_drop_hours),
        "exact_duplicate_drop_rows": duplicate_drop_rows,
        "final_tts_base_ready_hours": r6(final_tts_base_ready),
        "guarded_candidate_hours": r6(guarded_candidate),
        "active_gate_candidate_hours": r6(active_gate_candidate),
        "metadata_ready_candidate_hours": r6(metadata_ready_candidate),
        "listening_master_rows": master_rows,
        "listening_master_unlabeled_rows": master_unlabeled,
        "final_acceptance_sample_rows": final_gate_sample_rows,
        "final_acceptance_unlabeled_rows": final_gate_unlabeled_rows,
        "final_acceptance_base_sample_rows": final_gate_base_rows,
        "final_acceptance_qc_risk_sample_rows": final_gate_qc_rows,
        "gap_after_verified_tts_silver_if_accepted_hours": r6(gap_after_silver),
        "gap_after_audio_unique_tts_silver_if_accepted_hours": r6(gap_after_audio_unique_silver),
        "guarded_candidate_yield_needed_after_silver": r6(guarded_yield_needed_after_silver) if guarded_yield_needed_after_silver is not None else None,
        "guarded_candidate_yield_needed_after_audio_unique_silver": r6(guarded_yield_needed_after_audio_unique_silver) if guarded_yield_needed_after_audio_unique_silver is not None else None,
        "scenarios": scenarios,
        "operational_order": [
            "Finish human listening labels for the 480-row master queue and 160-row supplemental QC-risk queue.",
            "Sync labels back to source review sheets and refresh reports.",
            "Close handoff/audio packaging for lanes that pass listening review.",
            "Decide whether accepted TTS silver should be promoted into ASR/clean-base accounting.",
            "If still short, explicitly approve or reject the guarded 114.5277h candidate run.",
        ],
        "counting_rule": "Do not count TTS silver as final TTS base or accepted ASR until labels, packaging, and acceptance decision pass. Do not count guarded estimates until the guarded k2 run passes full gates.",
    }

    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        fieldnames = ["scenario", "projected_hours", "gap_to_1000h", "surplus_over_1000h", "status", "blocker", "next_action"]
        writer = csv.DictWriter(f, delimiter="\t", fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(scenarios)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
