#!/usr/bin/env python3
"""Consolidate human export and policy gates that block clean-hour counting."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CURRENT_SNAPSHOT = ROOT / "catalog" / "clean_audio_current_snapshot_20260614.json"
DEFAULT_SINGLE_HUMAN_PROGRESS = ROOT / "catalog" / "single_human_stop_go_progress_20260614.json"
DEFAULT_SINGLE_HUMAN_EXPORT_PROCESS = ROOT / "catalog" / "single_human_stop_go_review_export_process_20260614.json"
DEFAULT_SINGLE_HUMAN_STAGED_EXPORT_PROCESS = ROOT / "catalog" / "single_human_staged_review_export_process_20260614.json"
DEFAULT_CAPTION_POLICY_PACKET = ROOT / "catalog" / "caption_stability_policy_decision_packet_20260614.json"
DEFAULT_CAPTION_REDUCED_COMBINE = ROOT / "catalog" / "caption_policy_reduced_export_combine_20260614.json"
DEFAULT_MACHINE_POLICY_PACKET = ROOT / "catalog" / "machine_acceptance_policy_packet_20260614.json"
DEFAULT_INDICVOICES_POLICY_PACKET = ROOT / "catalog" / "ai4bharat_indicvoices_r_policy_decision_packet_20260614.json"
DEFAULT_HF_MACHINE_CLEAN_PROVENANCE = ROOT / "catalog" / "hf_machine_clean_provenance_matrix_20260614.json"
DEFAULT_YOUTUBE_PODCAST_SOURCE_LEDGER = ROOT / "catalog" / "youtube_podcast_source_ledger_20260614.json"
DEFAULT_FALLBACK_READINESS = ROOT / "catalog" / "clean_audio_fallback_readiness_board_20260614.json"
DEFAULT_OUT_JSON = ROOT / "catalog" / "policy_export_gate_board_20260615.json"
DEFAULT_OUT_TSV = ROOT / "catalog" / "policy_export_gate_board_20260615.tsv"
DEFAULT_OUT_MD = ROOT / "catalog" / "policy_export_gate_board_20260615.md"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def round6(value: Any) -> float:
    try:
        return round(float(value), 6)
    except (TypeError, ValueError):
        return 0.0


def path_exists(path_value: str | None) -> bool:
    return bool(path_value) and Path(path_value).expanduser().exists()


def decision_record_path(template_value: str | None) -> str:
    if not template_value:
        return ""
    return template_value.replace("_TEMPLATE", "")


def decision_record_closed(template_value: str | None, explicit_closed: bool | None) -> tuple[str, bool]:
    record = decision_record_path(template_value)
    if explicit_closed:
        return record, True
    if not record or not Path(record).exists():
        return record, False
    if record.endswith(".json"):
        data = read_json(Path(record))
        return record, bool(data.get("decision") and data.get("policy_owner_name"))
    text = Path(record).read_text(encoding="utf-8")
    return record, ("decision:" in text.lower() and "policy_owner" in text.lower() and "_TEMPLATE" not in record)


def add_row(
    rows: list[dict[str, Any]],
    *,
    gate: str,
    status: str,
    first_blocker: str,
    candidate_hours: float,
    counted_hours: float = 0.0,
    real_export: str = "",
    real_export_exists: bool = False,
    decision_record: str = "",
    decision_closed: bool = False,
    synthetic_present: bool = False,
    next_action: str = "",
    evidence: str = "",
) -> None:
    rows.append(
        {
            "gate": gate,
            "status": status,
            "first_blocker": first_blocker,
            "candidate_hours": round6(candidate_hours),
            "counted_hours": round6(counted_hours),
            "real_export": real_export,
            "real_export_exists": bool(real_export_exists),
            "decision_record": decision_record,
            "decision_closed": bool(decision_closed),
            "synthetic_or_preview_present": bool(synthetic_present),
            "synthetic_counted": False,
            "next_action": next_action,
            "evidence": evidence,
        }
    )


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
    parser.add_argument("--current-snapshot", type=Path, default=DEFAULT_CURRENT_SNAPSHOT)
    parser.add_argument("--single-human-progress", type=Path, default=DEFAULT_SINGLE_HUMAN_PROGRESS)
    parser.add_argument("--single-human-export-process", type=Path, default=DEFAULT_SINGLE_HUMAN_EXPORT_PROCESS)
    parser.add_argument("--single-human-staged-export-process", type=Path, default=DEFAULT_SINGLE_HUMAN_STAGED_EXPORT_PROCESS)
    parser.add_argument("--caption-policy-packet", type=Path, default=DEFAULT_CAPTION_POLICY_PACKET)
    parser.add_argument("--caption-reduced-combine", type=Path, default=DEFAULT_CAPTION_REDUCED_COMBINE)
    parser.add_argument("--machine-policy-packet", type=Path, default=DEFAULT_MACHINE_POLICY_PACKET)
    parser.add_argument("--indicvoices-policy-packet", type=Path, default=DEFAULT_INDICVOICES_POLICY_PACKET)
    parser.add_argument("--hf-machine-clean-provenance", type=Path, default=DEFAULT_HF_MACHINE_CLEAN_PROVENANCE)
    parser.add_argument("--youtube-podcast-source-ledger", type=Path, default=DEFAULT_YOUTUBE_PODCAST_SOURCE_LEDGER)
    parser.add_argument("--fallback-readiness", type=Path, default=DEFAULT_FALLBACK_READINESS)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    current = read_json(args.current_snapshot)
    progress = read_json(args.single_human_progress)
    export_process = read_json(args.single_human_export_process)
    staged_export_process = read_json(args.single_human_staged_export_process)
    caption_packet = read_json(args.caption_policy_packet)
    caption_combine = read_json(args.caption_reduced_combine)
    machine_packet = read_json(args.machine_policy_packet)
    indic_packet = read_json(args.indicvoices_policy_packet)
    hf_provenance = read_json(args.hf_machine_clean_provenance)
    youtube_ledger = read_json(args.youtube_podcast_source_ledger)
    fallback = read_json(args.fallback_readiness)

    expected_real_exports = {
        str(progress.get("exception_export", "")),
        str(export_process.get("exception_export", "")),
        str(staged_export_process.get("exception_export", "")),
        str(caption_combine.get("reduced_export", "")),
        str(machine_packet.get("expected_audit_export", "")),
    }
    expected_real_exports = {p for p in expected_real_exports if p}
    all_labeled = {str(path) for path in (ROOT / "catalog").rglob("*.labeled.tsv")}
    synthetic_labeled = sorted(path for path in all_labeled if path not in expected_real_exports)

    rows: list[dict[str, Any]] = []
    single_export = str(progress.get("exception_export") or export_process.get("exception_export") or "")
    add_row(
        rows,
        gate="single_human_stop_go_export",
        status=str(progress.get("status") or export_process.get("status") or ""),
        first_blocker="human_export",
        candidate_hours=progress.get("base_gap_hours", fallback.get("post_export_undecided_hours", 0)),
        real_export=single_export,
        real_export_exists=path_exists(single_export) or bool(progress.get("exception_export_exists")),
        synthetic_present=bool(synthetic_labeled),
        next_action=str(progress.get("next_action") or export_process.get("next_action") or ""),
        evidence=f"machine_all_pass={progress.get('machine_all_pass_represented_hours', 0)}h; exceptions={progress.get('untouched_exception_represented_hours', 0)}h",
    )

    machine_record, machine_closed = decision_record_closed(
        machine_packet.get("decision_record_template"),
        bool(machine_packet.get("policy_decision_closed")),
    )
    machine_export = str(machine_packet.get("expected_audit_export", ""))
    add_row(
        rows,
        gate="machine_acceptance_policy",
        status=str(machine_packet.get("status", "")),
        first_blocker="policy_decision",
        candidate_hours=machine_packet.get("machine_proposed_keep_represented_hours", 0),
        real_export=machine_export,
        real_export_exists=path_exists(machine_export),
        decision_record=machine_record,
        decision_closed=machine_closed,
        next_action="Fill decision record and audit export before accepting machine-proposed keep rows.",
        evidence=f"audit_sample={machine_packet.get('audit_sample_rows', 0)} rows; missing_audio={machine_packet.get('audit_missing_audio_files', 0)}",
    )

    caption_record, caption_closed = decision_record_closed(
        caption_packet.get("decision_record_template"),
        bool(caption_packet.get("policy_decision_closed")),
    )
    caption_export = str(caption_combine.get("reduced_export", ""))
    add_row(
        rows,
        gate="caption_stability_policy",
        status=str(caption_packet.get("status") or caption_combine.get("status") or ""),
        first_blocker="policy_decision",
        candidate_hours=caption_packet.get("text_only_represented_hours_waivable_if_policy_accepted", 0),
        real_export=caption_export,
        real_export_exists=path_exists(caption_export) or bool(caption_packet.get("real_reduced_export_exists")),
        decision_record=caption_record,
        decision_closed=caption_closed,
        synthetic_present=bool(caption_packet.get("mechanical_roundtrip_process_missing_fields") == 0),
        next_action=str(caption_combine.get("next_action") or caption_packet.get("recommended_current_action") or ""),
        evidence=f"waivable_text_only={caption_packet.get('text_only_rows_waivable_if_policy_accepted', 0)} rows; reduced_review={caption_packet.get('reduced_review_rows_if_policy_accepted', 0)} rows",
    )

    indic_record, indic_closed = decision_record_closed(
        indic_packet.get("decision_record_template"),
        bool(indic_packet.get("policy_decision_closed")),
    )
    add_row(
        rows,
        gate="indicvoices_license_policy",
        status=str(indic_packet.get("status", "")),
        first_blocker="policy_decision",
        candidate_hours=indic_packet.get("candidate_hours", 0),
        decision_record=indic_record,
        decision_closed=indic_closed,
        next_action=str(indic_packet.get("recommended_current_action", "")),
        evidence=f"license={indic_packet.get('license_spdx', '')}; rows={indic_packet.get('candidate_rows', 0)}",
    )

    add_row(
        rows,
        gate="hf_machine_clean_provenance",
        status=str(hf_provenance.get("status", "")),
        first_blocker="source_license_evidence",
        candidate_hours=hf_provenance.get("selected_hours", 0),
        next_action="Collect upstream source/license proof before treating HF machine-clean rows as countable TTS-base data.",
        evidence=f"missing_license={hf_provenance.get('missing_license_selected_hours', 0)}h; upstream_incomplete={hf_provenance.get('upstream_source_incomplete_selected_hours', 0)}h; evidence_present={hf_provenance.get('source_license_evidence_present_selected_hours', 0)}h",
    )

    add_row(
        rows,
        gate="guarded_youtube_approval",
        status=str(youtube_ledger.get("guarded_candidate_status", "")),
        first_blocker="guarded_approval",
        candidate_hours=youtube_ledger.get("guarded_candidate_estimated_clean_hours", 0),
        next_action="Launch guarded YouTube only after explicit approval; generated/stable captions are transcript evidence, not audio-clean acceptance.",
        evidence=f"videos={youtube_ledger.get('guarded_candidate_selected_videos', 0)}; source_hours={youtube_ledger.get('guarded_candidate_source_hours', 0)}",
    )

    real_exports_present = sum(1 for row in rows if row["real_export"] and row["real_export_exists"])
    policy_decisions_closed = sum(1 for row in rows if row["decision_record"] and row["decision_closed"])
    open_gates = [row["gate"] for row in rows if row["counted_hours"] == 0 and row["first_blocker"]]
    board = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "waiting_for_real_exports_and_policy_decisions",
        "accepted_clean_hours_now": round6(current.get("accepted_clean_hours_now", 758.2035)),
        "final_tts_base_ready_hours": round6(current.get("final_tts_base_ready_hours", 0.0)),
        "real_exports_present": real_exports_present,
        "expected_real_exports": len(expected_real_exports),
        "policy_decisions_closed": policy_decisions_closed,
        "policy_decisions_expected": sum(1 for row in rows if row["decision_record"]),
        "synthetic_exports_present": len(synthetic_labeled),
        "synthetic_exports_counted": 0,
        "open_gate_count": len(open_gates),
        "open_gates": open_gates,
        "rows": rows,
        "counting_rule": (
            "Synthetic roundtrip exports and generated captions do not count. Only expected real exports, "
            "filled policy records, final accounting, packaging, and validation can move final TTS-base hours."
        ),
        "known_holes": [
            "A present .labeled.tsv is not enough unless it is the canonical expected export for the gate.",
            "Generated/stable captions help transcript evidence but do not prove background-noise cleanliness.",
            "HF machine-clean rows are blocked until upstream source/license evidence is explicit.",
            "Guarded YouTube download/requeue remains unlaunched without approval.",
        ],
        "source_artifacts": {
            "current_snapshot": str(args.current_snapshot),
            "single_human_progress": str(args.single_human_progress),
            "single_human_export_process": str(args.single_human_export_process),
            "single_human_staged_export_process": str(args.single_human_staged_export_process),
            "caption_policy_packet": str(args.caption_policy_packet),
            "caption_reduced_combine": str(args.caption_reduced_combine),
            "machine_policy_packet": str(args.machine_policy_packet),
            "indicvoices_policy_packet": str(args.indicvoices_policy_packet),
            "hf_machine_clean_provenance": str(args.hf_machine_clean_provenance),
            "youtube_podcast_source_ledger": str(args.youtube_podcast_source_ledger),
            "fallback_readiness": str(args.fallback_readiness),
        },
        "out_tsv": str(args.out_tsv),
        "out_md": str(args.out_md),
    }

    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(board, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        fieldnames = [
            "gate",
            "status",
            "first_blocker",
            "candidate_hours",
            "counted_hours",
            "real_export_exists",
            "decision_closed",
            "synthetic_or_preview_present",
            "synthetic_counted",
            "next_action",
        ]
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)

    md = [
        "# Policy/export gate board",
        "",
        f"Status: **{board['status']}**",
        "",
        f"Accepted clean hours now: **{board['accepted_clean_hours_now']}h**",
        f"Final TTS-base-ready hours: **{board['final_tts_base_ready_hours']}h**",
        f"Real exports present: **{board['real_exports_present']} / {board['expected_real_exports']}**",
        f"Policy decisions closed: **{board['policy_decisions_closed']} / {board['policy_decisions_expected']}**",
        f"Synthetic exports present: **{board['synthetic_exports_present']}**, counted: **0**",
        "",
        *line_table(
            ["Gate", "Status", "Blocker", "Candidate h", "Real export", "Decision", "Counted h"],
            [
                [
                    row["gate"],
                    row["status"],
                    row["first_blocker"],
                    row["candidate_hours"],
                    row["real_export_exists"],
                    row["decision_closed"],
                    row["counted_hours"],
                ]
                for row in rows
            ],
        ),
        "",
        f"Counting rule: {board['counting_rule']}",
    ]
    args.out_md.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(json.dumps({"out_json": str(args.out_json), "status": board["status"], "open_gate_count": board["open_gate_count"]}, indent=2))


if __name__ == "__main__":
    main()
