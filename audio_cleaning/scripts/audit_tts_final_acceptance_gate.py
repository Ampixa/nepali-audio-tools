#!/usr/bin/env python3
"""Audit whether staged TTS silver can be counted as final TTS base."""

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
DEFAULT_ROLLUP = CATALOG / "tts_silver_pair_rollup_20260613.json"
DEFAULT_PREFINAL_AUDIT = CATALOG / "k2_tts_audio_unique_prefinal_package_audit_20260614.json"
DEFAULT_HANDOFF_PACKAGING = CATALOG / "tts_silver_handoff_packaging_audit_20260613.json"
DEFAULT_QC_RISK_PACK = CATALOG / "tts_qc_risk_listening_pack_20260614" / "review_pack_summary.json"
DEFAULT_QC_RISK_LABELS = CATALOG / "tts_qc_risk_listening_pack_20260614" / "listening_label_summary.json"
DEFAULT_OUT_JSON = CATALOG / "tts_final_acceptance_gate_audit_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "tts_final_acceptance_gate_audit_20260614.tsv"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def write_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = [
        "lane",
        "silver_hours",
        "silver_rows",
        "eligible_audio_unique_hours",
        "eligible_audio_unique_rows",
        "sample_rows",
        "labeled_rows",
        "unlabeled_rows",
        "keep_rows",
        "reject_rows",
        "review_rows",
        "unknown_rows",
        "prefinal_training_package_ready",
        "final_packaging_closed",
        "ready_final_tts_base",
        "blockers",
    ]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows([{field: row.get(field, "") for field in fields} for row in rows])


def decision_counts(summary: dict[str, Any]) -> Counter:
    return Counter(summary.get("decision_counts") or {})


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rollup", type=Path, default=DEFAULT_ROLLUP)
    parser.add_argument("--prefinal-audit", type=Path, default=DEFAULT_PREFINAL_AUDIT)
    parser.add_argument("--handoff-packaging", type=Path, default=DEFAULT_HANDOFF_PACKAGING)
    parser.add_argument("--qc-risk-pack", type=Path, default=DEFAULT_QC_RISK_PACK)
    parser.add_argument("--qc-risk-labels", type=Path, default=DEFAULT_QC_RISK_LABELS)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    rollup = read_json(args.rollup)
    prefinal_audit = read_json(args.prefinal_audit)
    packaging = read_json(args.handoff_packaging)
    qc_risk_pack = read_json(args.qc_risk_pack) if args.qc_risk_pack.exists() else {}
    qc_risk_labels = read_json(args.qc_risk_labels) if args.qc_risk_labels.exists() else {}
    packaging_by_lane = {row["lane"]: row for row in packaging.get("rows", [])}
    package_by_lane = {row["lane"]: row for row in prefinal_audit.get("rows", [])}

    rows: list[dict[str, Any]] = []
    overall_decisions = Counter()
    for lane in rollup.get("lanes", []):
        if not lane.get("counted"):
            continue
        label_path = Path(str(lane.get("listening_label_summary") or ""))
        labels = read_json(label_path) if label_path.exists() else {}
        counts = decision_counts(labels)
        overall_decisions.update(counts)
        handoff = packaging_by_lane.get(lane["lane"], {})
        package_lane = package_by_lane.get(lane["lane"], {})
        blockers: list[str] = []
        if not lane.get("gate_pass"):
            blockers.append("silver_pair_gates_not_passed")
        if prefinal_audit.get("status") != "ok":
            blockers.append(f"prefinal_package_audit_status={prefinal_audit.get('status')}")
        if int(prefinal_audit.get("absolute_audio_path_rows") or 0) != 0:
            blockers.append(f"prefinal_absolute_audio_path_rows={prefinal_audit.get('absolute_audio_path_rows')}")
        if int(prefinal_audit.get("missing_audio_files") or 0) != 0:
            blockers.append(f"prefinal_missing_audio_files={prefinal_audit.get('missing_audio_files')}")
        if int(prefinal_audit.get("exact_pcm_duplicate_groups") or 0) != 0:
            blockers.append(f"prefinal_exact_pcm_duplicate_groups={prefinal_audit.get('exact_pcm_duplicate_groups')}")
        prefinal_training_package_ready = (
            package_lane.get("status") == "ok"
            and bool(package_lane.get("manifest_exists"))
            and bool(package_lane.get("expected_match"))
            and int(package_lane.get("absolute_audio_path_rows") or 0) == 0
            and int(package_lane.get("missing_audio_files") or 0) == 0
            and int(package_lane.get("exact_pcm_duplicate_groups") or 0) == 0
        )
        if not prefinal_training_package_ready:
            blockers.append(f"prefinal_training_package_status={package_lane.get('status', 'missing')}")
        if not labels:
            blockers.append("missing_listening_label_summary")
        elif int(labels.get("unlabeled_rows") or 0) != 0:
            blockers.append(f"unlabeled_listening_rows={labels.get('unlabeled_rows')}")
        if counts.get("reject", 0):
            blockers.append(f"rejected_listening_rows={counts.get('reject')}")
        if counts.get("review", 0):
            blockers.append(f"review_listening_rows={counts.get('review')}")
        if counts.get("unknown", 0):
            blockers.append(f"unknown_listening_rows={counts.get('unknown')}")
        if labels and int(labels.get("labeled_rows") or 0) != int(labels.get("review_rows") or 0):
            blockers.append(f"labeled_rows={labels.get('labeled_rows')}_review_rows={labels.get('review_rows')}")
        if not handoff.get("final_packaging_closed"):
            blockers.append("final_packaging_not_closed")

        rows.append(
            {
                "lane": lane["lane"],
                "silver_hours": float(lane.get("deduped_new_hours") or 0.0),
                "silver_rows": int(lane.get("deduped_new_rows") or 0),
                "eligible_audio_unique_hours": float(package_lane.get("duration_hours") or 0.0),
                "eligible_audio_unique_rows": int(package_lane.get("manifest_rows") or 0),
                "sample_rows": int(labels.get("review_rows") or lane.get("listening_sample_rows") or 0),
                "labeled_rows": int(labels.get("labeled_rows") or 0),
                "unlabeled_rows": int(labels.get("unlabeled_rows") or 0),
                "keep_rows": int(counts.get("keep", 0)),
                "reject_rows": int(counts.get("reject", 0)),
                "review_rows": int(counts.get("review", 0)),
                "unknown_rows": int(counts.get("unknown", 0)),
                "prefinal_training_package_ready": prefinal_training_package_ready,
                "final_packaging_closed": bool(handoff.get("final_packaging_closed")),
                "ready_final_tts_base": not blockers,
                "blockers": "|".join(blockers),
                "listening_label_summary": str(label_path),
            }
        )

    ready_hours = round(sum(row["eligible_audio_unique_hours"] for row in rows if row["ready_final_tts_base"]), 6)
    qc_counts = decision_counts(qc_risk_labels)
    overall_decisions.update(qc_counts)
    supplemental_blockers: list[str] = []
    if not qc_risk_pack:
        supplemental_blockers.append("missing_qc_risk_review_pack")
    elif qc_risk_pack.get("status") != "ready_for_human_review":
        supplemental_blockers.append(f"qc_risk_pack_status={qc_risk_pack.get('status')}")
    elif int(qc_risk_pack.get("missing_audio_files") or 0) != 0:
        supplemental_blockers.append(f"qc_risk_missing_audio_files={qc_risk_pack.get('missing_audio_files')}")
    if not qc_risk_labels:
        supplemental_blockers.append("missing_qc_risk_label_summary")
    else:
        if int(qc_risk_labels.get("review_rows") or 0) != int(qc_risk_pack.get("sample_rows") or 0):
            supplemental_blockers.append(
                f"qc_risk_review_rows={qc_risk_labels.get('review_rows')}_sample_rows={qc_risk_pack.get('sample_rows')}"
            )
        if int(qc_risk_labels.get("unlabeled_rows") or 0) != 0:
            supplemental_blockers.append(f"qc_risk_unlabeled_rows={qc_risk_labels.get('unlabeled_rows')}")
        if qc_counts.get("reject", 0):
            supplemental_blockers.append(f"qc_risk_rejected_rows={qc_counts.get('reject')}")
        if qc_counts.get("review", 0):
            supplemental_blockers.append(f"qc_risk_review_rows={qc_counts.get('review')}")
        if qc_counts.get("unknown", 0):
            supplemental_blockers.append(f"qc_risk_unknown_rows={qc_counts.get('unknown')}")
        if int(qc_risk_labels.get("labeled_rows") or 0) != int(qc_risk_labels.get("review_rows") or 0):
            supplemental_blockers.append(
                f"qc_risk_labeled_rows={qc_risk_labels.get('labeled_rows')}_review_rows={qc_risk_labels.get('review_rows')}"
            )
    if supplemental_blockers:
        ready_hours = 0.0

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_rollup": str(args.rollup),
        "source_prefinal_audit": str(args.prefinal_audit),
        "source_handoff_packaging": str(args.handoff_packaging),
        "source_qc_risk_pack": str(args.qc_risk_pack),
        "source_qc_risk_labels": str(args.qc_risk_labels),
        "status": "open_blocked" if ready_hours == 0 else "ready_partial_or_full",
        "lane_count": len(rows),
        "silver_hours": round(sum(row["silver_hours"] for row in rows), 6),
        "silver_rows": sum(row["silver_rows"] for row in rows),
        "eligible_audio_unique_hours": round(sum(row["eligible_audio_unique_hours"] for row in rows), 6),
        "eligible_audio_unique_rows": sum(row["eligible_audio_unique_rows"] for row in rows),
        "exact_duplicate_surplus_hours_excluded": round(
            sum(row["silver_hours"] for row in rows) - sum(row["eligible_audio_unique_hours"] for row in rows),
            6,
        ),
        "exact_duplicate_surplus_rows_excluded": sum(row["silver_rows"] for row in rows)
        - sum(row["eligible_audio_unique_rows"] for row in rows),
        "base_sample_rows": sum(row["sample_rows"] for row in rows),
        "base_labeled_rows": sum(row["labeled_rows"] for row in rows),
        "base_unlabeled_rows": sum(row["unlabeled_rows"] for row in rows),
        "qc_risk_sample_rows": int(qc_risk_labels.get("review_rows") or qc_risk_pack.get("sample_rows") or 0),
        "qc_risk_labeled_rows": int(qc_risk_labels.get("labeled_rows") or 0),
        "qc_risk_unlabeled_rows": int(qc_risk_labels.get("unlabeled_rows") or qc_risk_pack.get("unlabeled_rows") or 0),
        "sample_rows": sum(row["sample_rows"] for row in rows) + int(qc_risk_labels.get("review_rows") or qc_risk_pack.get("sample_rows") or 0),
        "labeled_rows": sum(row["labeled_rows"] for row in rows) + int(qc_risk_labels.get("labeled_rows") or 0),
        "unlabeled_rows": sum(row["unlabeled_rows"] for row in rows) + int(qc_risk_labels.get("unlabeled_rows") or qc_risk_pack.get("unlabeled_rows") or 0),
        "decision_counts": dict(overall_decisions),
        "supplemental_review_blockers": supplemental_blockers,
        "qc_risk_review_pack_status": qc_risk_pack.get("status"),
        "qc_risk_review_pack_rows": qc_risk_pack.get("sample_rows"),
        "qc_risk_review_pack_hours": qc_risk_pack.get("sample_hours"),
        "qc_risk_review_pack_missing_audio_files": qc_risk_pack.get("missing_audio_files"),
        "qc_risk_review_label_summary": str(args.qc_risk_labels),
        "prefinal_package_audit_status": prefinal_audit.get("status"),
        "prefinal_package_rows": prefinal_audit.get("manifest_rows"),
        "prefinal_package_hours": prefinal_audit.get("duration_hours"),
        "prefinal_package_absolute_audio_path_rows": prefinal_audit.get("absolute_audio_path_rows"),
        "prefinal_package_missing_audio_files": prefinal_audit.get("missing_audio_files"),
        "prefinal_package_exact_pcm_duplicate_groups": prefinal_audit.get("exact_pcm_duplicate_groups"),
        "prefinal_training_package_ready_lanes": sum(1 for row in rows if row["prefinal_training_package_ready"]),
        "prefinal_training_package_ready_hours": round(
            sum(row["eligible_audio_unique_hours"] for row in rows if row["prefinal_training_package_ready"]),
            6,
        ),
        "prefinal_training_package_ready_rows": sum(
            row["eligible_audio_unique_rows"] for row in rows if row["prefinal_training_package_ready"]
        ),
        "final_packaging_closed_lanes": sum(1 for row in rows if row["final_packaging_closed"]),
        "ready_final_tts_base_hours": ready_hours,
        "ready_final_tts_base_rows": sum(row["eligible_audio_unique_rows"] for row in rows if row["ready_final_tts_base"]),
        "rows": rows,
        "out_tsv": str(args.out_tsv),
        "counted_clean_hours": 0.0,
        "acceptance_rule": "Final TTS base requires passed silver gates, ok prefinal package audit, all base and supplemental QC-risk listening rows labeled keep, no reject/review/unknown/unlabeled review rows, and explicit final handoff packaging closure. Promotable hours/rows are taken from the audited audio-unique prefinal package, not the pre-dedup silver manifest total. This audit does not infer acceptance from generated captions alone.",
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, rows)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
