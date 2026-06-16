#!/usr/bin/env python3
"""Summarize IndicVoices-R Nepali readiness for clean/TTS-base acceptance."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_RUNBOOK = CATALOG / "ai4bharat_indicvoices_r_gap_closure_runbook_20260613.json"
DEFAULT_FILTERED_AUDIT = CATALOG / "k2_ai4bharat_indicvoices_r_filtered_manifest_audit_20260614.json"
DEFAULT_LISTENING_LABELS = (
    CATALOG / "k2_ai4bharat_indicvoices_r_strict_listening_review_pack_20260614" / "listening_label_summary.json"
)
DEFAULT_LISTENING_PACK = (
    CATALOG / "k2_ai4bharat_indicvoices_r_strict_listening_review_pack_20260614" / "review_pack_summary.json"
)
DEFAULT_INTERNAL_TEXT_UNIQUE = CATALOG / "k2_ai4bharat_indicvoices_r_internal_text_unique_manifest_20260614.json"
DEFAULT_STRICT_LISTENING_ALIGNMENT = CATALOG / "k2_ai4bharat_indicvoices_r_strict_listening_alignment_20260614.json"
DEFAULT_PREFINAL_PACKAGE_AUDIT = CATALOG / "k2_ai4bharat_indicvoices_r_prefinal_package_audit_20260614.json"
DEFAULT_PREFINAL_AUDIO_QUALITY = CATALOG / "k2_ai4bharat_indicvoices_r_prefinal_audio_quality_20260614.json"
DEFAULT_QC_RISK_PACK = CATALOG / "k2_ai4bharat_indicvoices_r_qc_risk_listening_pack_20260614" / "review_pack_summary.json"
DEFAULT_QC_RISK_LABELS = CATALOG / "k2_ai4bharat_indicvoices_r_qc_risk_listening_pack_20260614" / "listening_label_summary.json"
DEFAULT_LICENSE_ATTRIBUTION = CATALOG / "ai4bharat_indicvoices_r_license_attribution_20260614.json"
DEFAULT_GAP_QUEUE = CATALOG / "clean_audio_gap_closure_queue_20260613.json"
DEFAULT_OUT_JSON = CATALOG / "ai4bharat_indicvoices_r_acceptance_readiness_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "ai4bharat_indicvoices_r_acceptance_readiness_20260614.tsv"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def r6(value: Any) -> float:
    return round(float(value), 6)


def status(closed: bool, blocked: bool = False) -> str:
    if closed:
        return "closed"
    if blocked:
        return "blocking"
    return "open"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runbook", type=Path, default=DEFAULT_RUNBOOK)
    parser.add_argument("--filtered-audit", type=Path, default=DEFAULT_FILTERED_AUDIT)
    parser.add_argument("--listening-labels", type=Path, default=DEFAULT_LISTENING_LABELS)
    parser.add_argument("--listening-pack", type=Path, default=DEFAULT_LISTENING_PACK)
    parser.add_argument("--internal-text-unique", type=Path, default=DEFAULT_INTERNAL_TEXT_UNIQUE)
    parser.add_argument("--strict-listening-alignment", type=Path, default=DEFAULT_STRICT_LISTENING_ALIGNMENT)
    parser.add_argument("--prefinal-package-audit", type=Path, default=DEFAULT_PREFINAL_PACKAGE_AUDIT)
    parser.add_argument("--prefinal-audio-quality", type=Path, default=DEFAULT_PREFINAL_AUDIO_QUALITY)
    parser.add_argument("--qc-risk-pack", type=Path, default=DEFAULT_QC_RISK_PACK)
    parser.add_argument("--qc-risk-labels", type=Path, default=DEFAULT_QC_RISK_LABELS)
    parser.add_argument("--license-attribution", type=Path, default=DEFAULT_LICENSE_ATTRIBUTION)
    parser.add_argument("--gap-queue", type=Path, default=DEFAULT_GAP_QUEUE)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    runbook = read_json(args.runbook)
    filtered = read_json(args.filtered_audit)
    labels = read_json(args.listening_labels)
    pack = read_json(args.listening_pack)
    internal_unique = read_json(args.internal_text_unique) if args.internal_text_unique.exists() else {}
    strict_alignment = read_json(args.strict_listening_alignment) if args.strict_listening_alignment.exists() else {}
    prefinal_audit = read_json(args.prefinal_package_audit) if args.prefinal_package_audit.exists() else {}
    prefinal_audio_quality = read_json(args.prefinal_audio_quality) if args.prefinal_audio_quality.exists() else {}
    qc_risk_pack = read_json(args.qc_risk_pack) if args.qc_risk_pack.exists() else {}
    qc_risk_labels = read_json(args.qc_risk_labels) if args.qc_risk_labels.exists() else {}
    license_attribution = read_json(args.license_attribution) if args.license_attribution.exists() else {}
    queue = read_json(args.gap_queue)

    queue_row = next(
        row for row in queue["rows"] if row["item"] == "AI4Bharat_IndicVoices_R_Nepali"
    )
    gap_after_silver = r6(queue["gap_after_audio_unique_tts_silver_if_accepted_hours"])
    candidate_hours = r6(internal_unique.get("output_hours", filtered["duration_hours"]))
    candidate_rows = internal_unique.get("output_rows", filtered.get("rows"))
    required_yield_pct = round((gap_after_silver / candidate_hours) * 100, 3)

    license_policy_closed = False
    access_closed = runbook.get("audio_access_probe_status") == "ok" and runbook.get("gated") == "auto"
    materialization_closed = (
        runbook.get("k2_full_materialization_status") == "full_audio_materialized"
        and runbook.get("k2_full_materialization_rows") == 42576
        and float(runbook.get("k2_full_materialization_duration_delta_seconds", 1)) == 0.0
    )
    pcm_closed = (
        runbook.get("k2_exact_pcm_dedupe_status") == "ok_no_exact_pcm_overlap"
        and runbook.get("k2_exact_pcm_dedupe_reference_overlap_rows") == 0
        and runbook.get("k2_exact_pcm_dedupe_internal_duplicate_groups") == 0
    )
    text_overlap_closed = (
        runbook.get("k2_text_overlap_drop_plan_status") == "ready"
        and filtered.get("status") == "ok_filtered_manifest_verified"
        and filtered.get("dropped_ids_present") == 0
        and filtered.get("exact_text_overlap_rows") == 0
    )
    audio_package_candidate_closed = (
        filtered.get("status") == "ok_filtered_manifest_verified"
        and filtered.get("missing_audio_files") == 0
        and filtered.get("rows") == 42567
        and r6(filtered.get("duration_hours")) == 104.309242
    )
    listening_pack_closed = (
        pack.get("status") == "ready_for_human_review"
        and pack.get("sample_rows") == 160
        and pack.get("missing_audio_files") == 0
        and strict_alignment.get("status") == "aligned"
        and strict_alignment.get("stale_review_rows") == 0
        and strict_alignment.get("missing_local_audio_rows") == 0
    )
    listening_labels_closed = labels.get("review_rows") == 160 and labels.get("unlabeled_rows") == 0
    final_packaging_closed = (
        prefinal_audit.get("status") == "ok"
        and prefinal_audit.get("manifest_rows") == candidate_rows
        and round(float(prefinal_audit.get("duration_hours") or 0.0), 6) == candidate_hours
        and prefinal_audit.get("missing_audio_files") == 0
        and prefinal_audit.get("exact_pcm_duplicate_groups") == 0
        and prefinal_audit.get("absolute_audio_path_rows") == 0
    )
    audio_quality_overall = prefinal_audio_quality.get("overall") or {}
    machine_audio_quality_closed = (
        (
            prefinal_audio_quality.get("status") == "ok_no_machine_audio_risk"
            or (
                prefinal_audio_quality.get("status") == "risk_rows_found"
                and qc_risk_pack.get("status") == "ready_for_human_review"
                and qc_risk_labels.get("review_rows") == qc_risk_pack.get("sample_rows")
                and qc_risk_labels.get("unlabeled_rows") == 0
                and qc_risk_labels.get("labeled_rows") == qc_risk_labels.get("review_rows")
            )
        )
        and audio_quality_overall.get("manifest_rows") == candidate_rows
        and audio_quality_overall.get("audited_rows") == candidate_rows
        and audio_quality_overall.get("missing_audio_files") == 0
        and audio_quality_overall.get("decode_error_rows") == 0
    )
    internal_text_policy_closed = (
        internal_unique.get("status") == "ok_internal_text_unique"
        and internal_unique.get("internal_duplicate_text_surplus_rows_after") == 0
        and internal_unique.get("missing_audio_files") == 0
    )

    gates = [
        {
            "gate": "license_policy",
            "state": status(license_policy_closed, blocked=True),
            "evidence": (
                f"HF license tag={runbook.get('license_tags')}; gated={runbook.get('gated')}; "
                f"attribution_status={license_attribution.get('status', 'missing')}; "
                f"notice={license_attribution.get('notice_path', 'missing')}"
            ),
            "hole": (
                "Attribution/provenance may be prepared, but an explicit decision is still needed that "
                "CC-BY-4.0 attribution terms fit the target TTS training/release policy."
            ),
        },
        {
            "gate": "hf_access_probe",
            "state": status(access_closed),
            "evidence": f"audio_access_probe_status={runbook.get('audio_access_probe_status')}; duration_delta={runbook.get('audio_access_probe_duration_delta_seconds')}",
            "hole": "One-row probe proves access/decode only; cleanliness is handled by later gates.",
        },
        {
            "gate": "full_audio_materialization",
            "state": status(materialization_closed),
            "evidence": f"rows={runbook.get('k2_full_materialization_rows')}; hours={runbook.get('k2_full_materialization_hours')}; duration_delta_seconds={runbook.get('k2_full_materialization_duration_delta_seconds')}",
            "hole": "",
        },
        {
            "gate": "exact_pcm_dedupe",
            "state": status(pcm_closed),
            "evidence": f"indic_rows={runbook.get('k2_exact_pcm_dedupe_indic_rows')}; unique_pcm={runbook.get('k2_exact_pcm_dedupe_unique_pcm_sha256')}; reference_overlap_rows={runbook.get('k2_exact_pcm_dedupe_reference_overlap_rows')}",
            "hole": "Exact PCM only; near-duplicate audio and speaker/session similarity are not proven closed.",
        },
        {
            "gate": "accepted_text_overlap",
            "state": status(text_overlap_closed),
            "evidence": f"dropped_rows={runbook.get('k2_text_overlap_drop_rows')}; filtered_exact_text_overlap_rows={filtered.get('exact_text_overlap_rows')}",
            "hole": "",
        },
        {
            "gate": "internal_repeated_text_policy",
            "state": status(internal_text_policy_closed, blocked=not internal_text_policy_closed),
            "evidence": f"before_groups={filtered.get('internal_duplicate_text_groups')}; before_surplus_rows={filtered.get('internal_duplicate_text_surplus_rows')}; after_surplus_rows={internal_unique.get('internal_duplicate_text_surplus_rows_after', 'missing')}; strict_output_hours={internal_unique.get('output_hours', 'missing')}",
            "hole": "" if internal_text_policy_closed else "Documented but not dropped; decide whether repeated prompts are acceptable for TTS-base diversity.",
        },
        {
            "gate": "filtered_candidate_audio_package",
            "state": status(audio_package_candidate_closed),
            "evidence": f"rows={filtered.get('rows')}; hours={filtered.get('duration_hours')}; missing_audio={filtered.get('missing_audio_files')}",
            "hole": "This is candidate packaging, not final promoted training package.",
        },
        {
            "gate": "machine_audio_quality",
            "state": status(machine_audio_quality_closed, blocked=True),
            "evidence": (
                f"status={prefinal_audio_quality.get('status', 'missing')}; "
                f"audited_rows={audio_quality_overall.get('audited_rows', 'missing')}; "
                f"risk_rows={audio_quality_overall.get('risk_rows', 'missing')}; "
                f"risk_hours={audio_quality_overall.get('risk_hours', 'missing')}; "
                f"missing_audio={audio_quality_overall.get('missing_audio_files', 'missing')}; "
                f"decode_errors={audio_quality_overall.get('decode_error_rows', 'missing')}; "
                f"qc_risk_pack_status={qc_risk_pack.get('status', 'missing')}; "
                f"qc_risk_unlabeled={qc_risk_labels.get('unlabeled_rows', 'missing')}/{qc_risk_labels.get('review_rows', 'missing')}"
            ),
            "hole": "Machine QC found acoustic-risk rows; acceptance needs risk-focused listening labels/policy instead of relying on duration and captions alone.",
        },
        {
            "gate": "listening_pack",
            "state": status(listening_pack_closed),
            "evidence": f"sample_rows={pack.get('sample_rows')}; sample_hours={pack.get('sample_hours')}; missing_audio={pack.get('missing_audio_files')}; strict_alignment={strict_alignment.get('status', 'missing')}; stale_rows={strict_alignment.get('stale_review_rows', 'missing')}",
            "hole": "",
        },
        {
            "gate": "human_listening_labels",
            "state": status(listening_labels_closed, blocked=True),
            "evidence": f"labeled={labels.get('labeled_rows')}; unlabeled={labels.get('unlabeled_rows')}; review_rows={labels.get('review_rows')}",
            "hole": "No sample rows are labeled yet; cannot infer clean TTS-base acceptance from generated captions alone.",
        },
        {
            "gate": "final_promotion_packaging",
            "state": status(final_packaging_closed, blocked=True),
            "evidence": f"prefinal_package_audit_status={prefinal_audit.get('status', 'missing')}; rows={prefinal_audit.get('manifest_rows', 'missing')}; hours={prefinal_audit.get('duration_hours', 'missing')}; missing_audio={prefinal_audit.get('missing_audio_files', 'missing')}; exact_pcm_duplicate_groups={prefinal_audit.get('exact_pcm_duplicate_groups', 'missing')}",
            "hole": "" if final_packaging_closed else "Requires explicit acceptance decision and final portable package after labels/policy pass.",
        },
    ]

    blocking_gates = [gate["gate"] for gate in gates if gate["state"] == "blocking"]
    open_gates = [gate["gate"] for gate in gates if gate["state"] == "open"]
    closed_gates = [gate["gate"] for gate in gates if gate["state"] == "closed"]

    out = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": "AI4Bharat_IndicVoices_R_Nepali",
        "repo_id": runbook.get("repo_id"),
        "status": "blocked_before_acceptance" if blocking_gates else "ready_for_final_acceptance",
        "counted_clean_hours": 0.0,
        "candidate_hours": candidate_hours,
        "candidate_rows": candidate_rows,
        "filtered_candidate_hours_before_internal_text_drop": r6(filtered["duration_hours"]),
        "filtered_candidate_rows_before_internal_text_drop": filtered.get("rows"),
        "internal_text_unique_dropped_rows": internal_unique.get("dropped_rows", 0),
        "internal_text_unique_dropped_hours": internal_unique.get("dropped_hours", 0.0),
        "gap_after_audio_unique_tts_silver_if_accepted_hours": gap_after_silver,
        "required_yield_after_audio_unique_silver_pct": required_yield_pct,
        "can_close_gap_after_audio_unique_silver": bool(queue_row["can_close_remaining_gap_after_audio_unique_silver"]),
        "closed_gate_count": len(closed_gates),
        "blocking_gate_count": len(blocking_gates),
        "open_gate_count": len(open_gates),
        "closed_gates": closed_gates,
        "blocking_gates": blocking_gates,
        "open_gates": open_gates,
        "gates": gates,
        "known_holes": [gate["hole"] for gate in gates if gate["hole"]],
        "counting_rule": (
            "IndicVoices-R remains 0 counted clean/TTS-base hours until the remaining blocking gates "
            "are closed. Candidate hours use the stricter internal-text-unique manifest when available."
        ),
        "source_artifacts": {
            "runbook": str(args.runbook),
            "filtered_audit": str(args.filtered_audit),
            "internal_text_unique": str(args.internal_text_unique),
            "strict_listening_alignment": str(args.strict_listening_alignment),
            "prefinal_package_audit": str(args.prefinal_package_audit),
            "prefinal_audio_quality": str(args.prefinal_audio_quality),
            "qc_risk_pack": str(args.qc_risk_pack),
            "qc_risk_labels": str(args.qc_risk_labels),
            "license_attribution": str(args.license_attribution),
            "listening_labels": str(args.listening_labels),
            "listening_pack": str(args.listening_pack),
            "gap_queue": str(args.gap_queue),
        },
    }

    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["gate", "state", "evidence", "hole"], delimiter="\t")
        writer.writeheader()
        writer.writerows(gates)

    print(
        f"wrote {args.out_json} status={out['status']} "
        f"candidate_hours={candidate_hours} blocking_gates={len(blocking_gates)}"
    )


if __name__ == "__main__":
    main()
