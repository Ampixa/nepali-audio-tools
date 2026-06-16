#!/usr/bin/env python3
"""Build a final-acceptance queue from the TTS silver-pair rollup."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ROLLUP = ROOT / "catalog" / "tts_silver_pair_rollup_20260613.json"
DEFAULT_OUT_TSV = ROOT / "catalog" / "tts_final_acceptance_queue_20260613.tsv"
DEFAULT_OUT_JSON = ROOT / "catalog" / "tts_final_acceptance_queue_20260613.json"


def next_action(lane: dict[str, Any]) -> tuple[int, str]:
    blockers = set(lane.get("final_tts_base_blockers") or [])
    lane_name = lane.get("lane")
    if lane.get("final_tts_base_ready"):
        return 99, "ready_for_final_tts_base_handoff"
    if any(str(item).startswith("unlabeled_listening_rows=") for item in blockers):
        return 1, "fill listening labels, regenerate listening_label_summary.json, then rerun summarize_tts_silver_pairs.py"
    if "missing_listening_pack" in blockers and lane.get("counted"):
        if lane_name == "broader_batch2_after_active90":
            return 2, "build listening review pack and compact handoff using audio_cleaning/catalog/k2_broader_review_batch2_after_active90_20260612/listening_handoff_runbook_20260613.md"
        return 2, "build listening review pack and handoff for verified deduped silver rows"
    if "silver_pair_gates_not_passed" in blockers:
        return 3, "poll k2, wait for promotion/audit, run post-audit verifier and dedupe, then mirror summaries"
    if "missing_handoff_summary" in blockers:
        return 4, "register compact handoff and package or reference audio"
    return 8, f"inspect blockers for {lane_name}: {'|'.join(sorted(blockers))}"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rollup", type=Path, default=DEFAULT_ROLLUP)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    args = parser.parse_args()

    report = json.loads(args.rollup.read_text(encoding="utf-8"))
    rows = []
    for lane in report["lanes"]:
        priority, action = next_action(lane)
        rows.append(
            {
                "priority": priority,
                "lane": lane["lane"],
                "verified_silver_hours": lane.get("deduped_new_hours", 0.0),
                "verified_silver_rows": lane.get("deduped_new_rows", 0),
                "counted_silver": lane.get("counted", False),
                "gate_pass": lane.get("gate_pass", False),
                "listening_pack_status": lane.get("listening_pack_status"),
                "listening_labeled_rows": lane.get("listening_labeled_rows"),
                "listening_unlabeled_rows": lane.get("listening_unlabeled_rows"),
                "handoff_status": lane.get("handoff_status"),
                "final_tts_base_ready": lane.get("final_tts_base_ready", False),
                "blockers": "|".join(lane.get("final_tts_base_blockers") or []),
                "missing_artifacts": "|".join(lane.get("missing_artifacts") or []),
                "next_action": action,
            }
        )
    rows.sort(key=lambda row: (int(row["priority"]), -float(row["verified_silver_hours"]), row["lane"]))

    out = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_rollup": str(args.rollup),
        "verified_nonoverlap_tts_silver_hours": report["verified_nonoverlap_tts_silver_hours"],
        "verified_nonoverlap_tts_silver_rows": report["verified_nonoverlap_tts_silver_rows"],
        "ready_final_tts_base_hours": round(sum(float(row["verified_silver_hours"]) for row in rows if row["final_tts_base_ready"]), 6),
        "queue": rows,
    }

    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        fieldnames = [
            "priority",
            "lane",
            "verified_silver_hours",
            "verified_silver_rows",
            "counted_silver",
            "gate_pass",
            "listening_pack_status",
            "listening_labeled_rows",
            "listening_unlabeled_rows",
            "handoff_status",
            "final_tts_base_ready",
            "blockers",
            "missing_artifacts",
            "next_action",
        ]
        writer = csv.DictWriter(f, delimiter="\t", fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
