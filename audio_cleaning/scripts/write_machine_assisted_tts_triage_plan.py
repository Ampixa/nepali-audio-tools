#!/usr/bin/env python3
"""Write the machine-first triage plan for TTS-base acceptance."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_TTS_QC = CATALOG / "k2_tts_audio_unique_prefinal_audio_quality_20260614.json"
DEFAULT_INDIC_QC = CATALOG / "k2_ai4bharat_indicvoices_r_prefinal_audio_quality_20260614.json"
DEFAULT_RISK_PACKAGE = CATALOG / "risk_excluded_low_risk_package_20260614.json"
DEFAULT_REVIEW_PLAN = CATALOG / "single_human_low_risk_review_plan_20260614.json"
DEFAULT_FASTCONFORMER_PREFLIGHT = CATALOG / "fastconformer_low_risk_text_match_preflight_20260614.json"
DEFAULT_MACHINE_LABEL_PREFILL = CATALOG / "machine_label_prefill_plan_20260614.json"
DEFAULT_FASTCONFORMER_SPACE_SAMPLE = CATALOG / "fastconformer_space_text_match_sample_20260614.json"
DEFAULT_FASTCONFORMER_SPACE_FULL = CATALOG / "fastconformer_space_text_match_full_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "machine_assisted_tts_triage_plan_20260614.json"
DEFAULT_OUT_MD = CATALOG / "machine_assisted_tts_triage_plan_20260614.md"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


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
    parser.add_argument("--tts-qc", type=Path, default=DEFAULT_TTS_QC)
    parser.add_argument("--indic-qc", type=Path, default=DEFAULT_INDIC_QC)
    parser.add_argument("--risk-package", type=Path, default=DEFAULT_RISK_PACKAGE)
    parser.add_argument("--review-plan", type=Path, default=DEFAULT_REVIEW_PLAN)
    parser.add_argument("--fastconformer-preflight", type=Path, default=DEFAULT_FASTCONFORMER_PREFLIGHT)
    parser.add_argument("--machine-label-prefill", type=Path, default=DEFAULT_MACHINE_LABEL_PREFILL)
    parser.add_argument("--fastconformer-space-sample", type=Path, default=DEFAULT_FASTCONFORMER_SPACE_SAMPLE)
    parser.add_argument("--fastconformer-space-full", type=Path, default=DEFAULT_FASTCONFORMER_SPACE_FULL)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    tts_qc = read_json(args.tts_qc)
    indic_qc = read_json(args.indic_qc)
    risk_package = read_json(args.risk_package)
    review_plan = read_json(args.review_plan)
    fastconformer_preflight = read_json(args.fastconformer_preflight)
    machine_label_prefill = read_json(args.machine_label_prefill)
    fastconformer_space_sample = read_json(args.fastconformer_space_sample)
    fastconformer_space_full = read_json(args.fastconformer_space_full)
    fastconformer_space_best = fastconformer_space_full or fastconformer_space_sample

    checks = [
        {
            "gate": "existing_audio_decode_qc",
            "status": "already_run",
            "tool": "soundfile/numpy package audits",
            "rejects": "decode errors, duration mismatch, clipping, high silence, loud/quiet outliers",
            "human_effect": "exclude obvious bad audio before listening",
        },
        {
            "gate": "exact_pcm_dedupe",
            "status": "already_run",
            "tool": "sha256 PCM fingerprinting",
            "rejects": "exact duplicate audio across package lanes",
            "human_effect": "avoid reviewing duplicate audio",
        },
        {
            "gate": "speaker_metadata_separation",
            "status": "already_run_but_not_full_acceptance",
            "tool": "existing diarized-span/corpus-speaker metadata",
            "rejects": "known multi-speaker or unknown speaker rows when metadata proves it",
            "human_effect": "human only checks speaker uncertainty",
        },
        {
            "gate": "background_noise_music_speech",
            "status": "partially_run_needs_unified_accept_policy",
            "tool": "music_score, noise_score, speech_event_score, SNR proxy, VAD/speech ratio",
            "rejects": "music bed, strong background noise, low speech probability, low SNR",
            "human_effect": "humans review borderline audio only",
        },
        {
            "gate": "fastconformer_asr_text_match",
            "status": fastconformer_space_best.get("status")
            or fastconformer_preflight.get("status", "not_yet_run_for_low_risk_route"),
            "tool": "HF Space voidash/nepali-fastconformer-demo or local/k2 NeMo FastConformer",
            "rejects": "caption/transcript mismatch by CER/WER/token agreement",
            "human_effect": "humans review text-match failures and uncertain ASR cases only",
        },
        {
            "gate": "hf_ampixa_fastconformer_check",
            "status": "checked_public_hf_no_fastconformer_model_found",
            "tool": "Hugging Face API author=ampixa search=fastconformer",
            "rejects": "none",
            "human_effect": "use local/k2 FastConformer path unless a private model is supplied",
        },
    ]

    out = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "machine_first_plan_ready_not_yet_counting_hours",
        "accepted_clean_hours_now": 758.2035,
        "candidate_hours": risk_package.get("duration_hours", 0),
        "candidate_rows": risk_package.get("rows", 0),
        "already_excluded_machine_risk_hours": risk_package.get("excluded_risk_hours", 0),
        "single_human_rows_now": review_plan.get("total_rows", 640),
        "single_human_hours_now_at_90s_per_row": review_plan.get("estimated_total_hours_at_90s_per_row", 16.0),
        "machine_label_prefill": {
            "status": machine_label_prefill.get("status", "not_yet_run"),
            "rows": machine_label_prefill.get("rows", 0),
            "machine_all_pass_rows": machine_label_prefill.get("machine_all_pass_rows", 0),
            "human_required_rows": machine_label_prefill.get("human_required_rows", 0),
            "human_required_fields": machine_label_prefill.get("human_required_fields", 0),
            "field_pass_counts": machine_label_prefill.get("field_pass_counts", {}),
            "policy": machine_label_prefill.get("policy", ""),
        },
        "checks": checks,
        "fastconformer_space_text_match_sample": {
            "status": fastconformer_space_sample.get("status", "not_yet_run"),
            "eligible_text_match_rows": fastconformer_space_sample.get("eligible_text_match_rows", 0),
            "completed_rows": fastconformer_space_sample.get("completed_rows", 0),
            "elapsed_seconds": fastconformer_space_sample.get("elapsed_seconds", 0),
            "machine_pass_text_match": fastconformer_space_sample.get("machine_pass_text_match", 0),
            "uncertain_human_text_check": fastconformer_space_sample.get("uncertain_human_text_check", 0),
            "machine_fail_text_mismatch": fastconformer_space_sample.get("machine_fail_text_mismatch", 0),
            "out_jsonl": fastconformer_space_sample.get("out_jsonl", ""),
        },
        "fastconformer_space_text_match_full": {
            "status": fastconformer_space_full.get("status", "not_yet_run"),
            "eligible_text_match_rows": fastconformer_space_full.get("eligible_text_match_rows", 0),
            "completed_rows": fastconformer_space_full.get("completed_rows", 0),
            "elapsed_seconds": fastconformer_space_full.get("elapsed_seconds", 0),
            "machine_pass_text_match": fastconformer_space_full.get("machine_pass_text_match", 0),
            "uncertain_human_text_check": fastconformer_space_full.get("uncertain_human_text_check", 0),
            "machine_fail_text_mismatch": fastconformer_space_full.get("machine_fail_text_mismatch", 0),
            "out_jsonl": fastconformer_space_full.get("out_jsonl", ""),
        },
        "recommended_next_machine_job": {
            "name": "apply_fastconformer_text_match_policy",
            "where": "local artifacts; k2 local NeMo remains blocked until nemo is installed",
            "input": "fastconformer_space_text_match_full_20260614.jsonl",
            "output": "machine text-match proposals for exception export merge",
            "policy": "machine-pass rows can skip text-match listening if policy accepts CER<=0.08; fail rows need reject policy or audit; uncertain rows stay in human queue",
            "current_blocker": "policy decision on ASR-pass/fail handling; k2 local run still blocked by missing nemo",
            "sample_run_command": "set -a; source ~/.fmw; set +a; python3 audio_cleaning/scripts/run_fastconformer_space_text_match_sample.py --limit 5",
            "full_run_command": "set -a; source ~/.fmw; set +a; python3 audio_cleaning/scripts/run_fastconformer_space_text_match_sample.py --limit 482",
        },
        "counting_rule": "Machine gates can reduce review load and reject bad rows, but counted TTS-base hours still require an explicit acceptance policy, final package, and validation.",
        "source_artifacts": {
            "tts_qc": str(args.tts_qc),
            "indic_qc": str(args.indic_qc),
            "risk_package": str(args.risk_package),
            "single_human_review_plan": str(args.review_plan),
            "fastconformer_preflight": str(args.fastconformer_preflight),
            "machine_label_prefill": str(args.machine_label_prefill),
            "fastconformer_space_sample": str(args.fastconformer_space_sample),
            "fastconformer_space_full": str(args.fastconformer_space_full),
        },
    }
    args.out_json.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Machine-assisted TTS triage plan",
        "",
        f"Generated: {out['generated_at']}",
        "",
        f"Status: **{out['status']}**. Candidate pool: **{out['candidate_hours']}h / {out['candidate_rows']} rows**.",
        f"Machine-risk exclusion already removed **{out['already_excluded_machine_risk_hours']}h** before the current low-risk route.",
        f"Current human queue is **{out['single_human_rows_now']} rows**, about **{out['single_human_hours_now_at_90s_per_row']} hours** for one reviewer at 90s/row.",
        f"Machine label prefill is **{out['machine_label_prefill']['status']}**: **{out['machine_label_prefill']['machine_all_pass_rows']} / {out['machine_label_prefill']['rows']}** rows are all-pass proposals, **{out['machine_label_prefill']['human_required_rows']}** rows still need at least one human field, and **{out['machine_label_prefill']['human_required_fields']}** human field decisions remain under the proposal.",
        "",
        "## Machine Prefill Field Coverage",
        "",
        *line_table(
            ["Field", "Machine pass rows"],
            [
                [key, value]
                for key, value in sorted(out["machine_label_prefill"]["field_pass_counts"].items())
            ],
        ),
        "",
        "## FastConformer Space Sample",
        "",
        *line_table(
            ["Metric", "Value"],
            [[key, value] for key, value in out["fastconformer_space_text_match_sample"].items()],
        ),
        "",
        "## FastConformer Space Full Run",
        "",
        *line_table(
            ["Metric", "Value"],
            [[key, value] for key, value in out["fastconformer_space_text_match_full"].items()],
        ),
        "",
        "## Gates",
        "",
        *line_table(
            ["Gate", "Status", "Tool", "Rejects", "Human effect"],
            [[row["gate"], row["status"], row["tool"], row["rejects"], row["human_effect"]] for row in checks],
        ),
        "",
        "## Next Machine Job",
        "",
        *line_table(
            ["Field", "Value"],
            [[key, value] for key, value in out["recommended_next_machine_job"].items()],
        ),
        "",
        f"Counting rule: {out['counting_rule']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)


if __name__ == "__main__":
    main()
