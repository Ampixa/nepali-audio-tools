#!/usr/bin/env python3
"""Audit sampling coverage for the TTS silver listening gate."""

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
DEFAULT_MASTER_JSON = CATALOG / "tts_listening_master_queue_20260613.json"
DEFAULT_MASTER_TSV = CATALOG / "tts_listening_master_queue_20260613.tsv"
DEFAULT_RISK = CATALOG / "tts_listening_review_risk_summary_20260613.json"
DEFAULT_FINAL_GATE = CATALOG / "tts_final_acceptance_gate_audit_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "tts_listening_sampling_coverage_audit_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "tts_listening_sampling_coverage_audit_20260614.tsv"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def r6(value: Any) -> float:
    return round(float(value), 6)


def pct(numerator: float, denominator: float) -> float:
    if denominator == 0:
        return 0.0
    return round((numerator / denominator) * 100.0, 6)


def label_decision(row: dict[str, str]) -> str:
    values = [row.get("label_audio_clean", ""), row.get("label_text_match", ""), row.get("label_single_speaker", "")]
    lowered = [value.strip().lower() for value in values]
    if all(value in {"pass", "keep", "yes", "y", "1", "true"} for value in lowered):
        return "keep"
    if any(value in {"fail", "reject", "no", "n", "0", "false"} for value in lowered):
        return "reject"
    if any(value in {"review", "unsure", "maybe"} for value in lowered):
        return "review"
    if any(value for value in lowered):
        return "unknown"
    return "unlabeled"


def write_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = [
        "lane",
        "population_rows",
        "population_hours",
        "sample_rows",
        "sample_duration_hours",
        "sample_fraction_rows_pct",
        "sample_fraction_hours_pct",
        "labeled_rows",
        "unlabeled_rows",
        "keep_rows",
        "reject_rows",
        "review_rows",
        "unknown_rows",
        "flagged_rows",
        "high_music_rows",
        "high_noise_rows",
        "low_speech_rows",
        "missing_snr_rows",
        "low_snr_rows",
        "short_segment_rows",
        "near_or_at_peak_rows",
        "status",
    ]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows([{field: row.get(field, "") for field in fields} for row in rows])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--master-json", type=Path, default=DEFAULT_MASTER_JSON)
    parser.add_argument("--master-tsv", type=Path, default=DEFAULT_MASTER_TSV)
    parser.add_argument("--risk", type=Path, default=DEFAULT_RISK)
    parser.add_argument("--final-gate", type=Path, default=DEFAULT_FINAL_GATE)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    master = read_json(args.master_json)
    master_rows = read_tsv(args.master_tsv)
    risk = read_json(args.risk)
    final_gate = read_json(args.final_gate)

    final_by_lane = {row["lane"]: row for row in final_gate.get("rows", [])}
    risk_by_lane = {row["lane"]: row for row in risk.get("lanes", [])}

    tsv_by_lane: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in master_rows:
        tsv_by_lane[row["lane"]].append(row)

    lane_rows: list[dict[str, Any]] = []
    overall_decisions = Counter()
    for lane in master.get("lanes", []):
        lane_name = lane["lane"]
        samples = tsv_by_lane.get(lane_name, [])
        decisions = Counter(label_decision(row) for row in samples)
        overall_decisions.update(decisions)
        sample_seconds = sum(float(row.get("duration_sec") or 0.0) for row in samples)
        final_lane = final_by_lane.get(lane_name, {})
        risk_lane = risk_by_lane.get(lane_name, {})
        population_rows = int(final_lane.get("eligible_audio_unique_rows") or lane.get("verified_silver_rows") or 0)
        population_hours = r6(final_lane.get("eligible_audio_unique_hours") or lane.get("verified_silver_hours") or 0.0)
        sample_duration_hours = r6(sample_seconds / 3600.0)
        status = "open_unlabeled" if decisions.get("unlabeled", 0) else "labeled_pending_acceptance"
        if decisions.get("reject", 0) or decisions.get("review", 0) or decisions.get("unknown", 0):
            status = "labeled_blocked"
        lane_rows.append(
            {
                "lane": lane_name,
                "population_rows": population_rows,
                "population_hours": population_hours,
                "sample_rows": len(samples),
                "sample_duration_hours": sample_duration_hours,
                "sample_fraction_rows_pct": pct(len(samples), population_rows),
                "sample_fraction_hours_pct": pct(sample_duration_hours, population_hours),
                "labeled_rows": len(samples) - decisions.get("unlabeled", 0),
                "unlabeled_rows": decisions.get("unlabeled", 0),
                "keep_rows": decisions.get("keep", 0),
                "reject_rows": decisions.get("reject", 0),
                "review_rows": decisions.get("review", 0),
                "unknown_rows": decisions.get("unknown", 0),
                "flagged_rows": int(risk_lane.get("flagged_rows") or 0),
                "high_music_rows": int(risk_lane.get("high_music_rows") or 0),
                "high_noise_rows": int(risk_lane.get("high_noise_rows") or 0),
                "low_speech_rows": int(risk_lane.get("low_speech_rows") or 0),
                "missing_snr_rows": int(risk_lane.get("missing_snr_rows") or 0),
                "low_snr_rows": int(risk_lane.get("low_snr_rows") or 0),
                "short_segment_rows": int(risk_lane.get("short_segment_rows") or 0),
                "near_or_at_peak_rows": int(risk_lane.get("near_or_at_peak_rows") or 0),
                "status": status,
            }
        )

    sample_duration_hours_total = r6(sum(row["sample_duration_hours"] for row in lane_rows))
    status = "open_unlabeled" if overall_decisions.get("unlabeled", 0) else "labeled_pending_acceptance"
    if overall_decisions.get("reject", 0) or overall_decisions.get("review", 0) or overall_decisions.get("unknown", 0):
        status = "labeled_blocked"
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_master_json": str(args.master_json),
        "source_master_tsv": str(args.master_tsv),
        "source_risk": str(args.risk),
        "source_final_gate": str(args.final_gate),
        "status": status,
        "lane_count": len(lane_rows),
        "population_rows": sum(row["population_rows"] for row in lane_rows),
        "population_hours": r6(sum(row["population_hours"] for row in lane_rows)),
        "sample_rows": sum(row["sample_rows"] for row in lane_rows),
        "sample_duration_hours": sample_duration_hours_total,
        "sample_fraction_rows_pct": pct(sum(row["sample_rows"] for row in lane_rows), sum(row["population_rows"] for row in lane_rows)),
        "sample_fraction_hours_pct": pct(sample_duration_hours_total, sum(row["population_hours"] for row in lane_rows)),
        "labeled_rows": sum(row["labeled_rows"] for row in lane_rows),
        "unlabeled_rows": sum(row["unlabeled_rows"] for row in lane_rows),
        "decision_counts": dict(overall_decisions),
        "flagged_rows": sum(row["flagged_rows"] for row in lane_rows),
        "min_lane_sample_fraction_rows_pct": min(row["sample_fraction_rows_pct"] for row in lane_rows),
        "max_lane_sample_fraction_rows_pct": max(row["sample_fraction_rows_pct"] for row in lane_rows),
        "min_lane_sample_fraction_hours_pct": min(row["sample_fraction_hours_pct"] for row in lane_rows),
        "max_lane_sample_fraction_hours_pct": max(row["sample_fraction_hours_pct"] for row in lane_rows),
        "rows": lane_rows,
        "out_tsv": str(args.out_tsv),
        "counted_clean_hours": 0.0,
        "verification_rule": "The 480-row listening queue is a human acceptance gate and risk estimator over the audio-unique TTS silver population. It does not prove every row is clean.",
        "known_holes": [
            "All sample rows are currently unlabeled, so no TTS silver hours can be promoted.",
            "Sampling can miss rare systematic transcript/audio errors outside the reviewed rows.",
            "Generated captions can remain stable, but final TTS-base still needs human checks for audio cleanliness, text match, and single-speaker suitability.",
            "Risk flags prioritize review order; they are not automatic reject or keep labels.",
            "Final handoff packaging closure is still separate from listening coverage.",
        ],
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, lane_rows)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
