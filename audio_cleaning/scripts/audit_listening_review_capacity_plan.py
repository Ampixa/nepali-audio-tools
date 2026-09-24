#!/usr/bin/env python3
"""Audit the minimum human listening workload for the 10,000-hour program."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDITOR_VERSION = "listening_review_capacity_plan_auditor_v1"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def close(left: float, right: float) -> bool:
    return math.isclose(left, right, rel_tol=0.0, abs_tol=1e-9)


def audit(plan_path: Path, program_path: Path, protocol_path: Path) -> dict[str, Any]:
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    program = json.loads(program_path.read_text(encoding="utf-8"))
    protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
    if not all(isinstance(value, dict) for value in (plan, program, protocol)):
        raise ValueError("plan, program, and protocol must be JSON objects")

    issue_counts: Counter[str] = Counter()
    issue_samples: dict[str, list[dict[str, str]]] = defaultdict(list)

    def issue(code: str, item_id: str, detail: str) -> None:
        issue_counts[code] += 1
        if len(issue_samples[code]) < 10:
            issue_samples[code].append({"id": item_id, "detail": detail})

    program_sha256 = sha256_file(program_path)
    protocol_sha256 = sha256_file(protocol_path)
    if plan.get("program_config_sha256") != program_sha256:
        issue("program_config_sha256_mismatch", "<plan>", str(plan.get("program_config_sha256")))
    if plan.get("listening_protocol_sha256") != protocol_sha256:
        issue("listening_protocol_sha256_mismatch", "<plan>", str(plan.get("listening_protocol_sha256")))
    if plan.get("listening_protocol_version") != protocol.get("version"):
        issue(
            "listening_protocol_version_mismatch",
            "<plan>",
            f"plan={plan.get('listening_protocol_version')!r}, protocol={protocol.get('version')!r}",
        )

    target_hours = float((program.get("targets") or {}).get("final_accepted_hours") or 0.0)
    declared_target = float(plan.get("target_final_accepted_audio_hours") or 0.0)
    if not close(declared_target, target_hours):
        issue("target_audio_hours_mismatch", "<plan>", f"plan={declared_target}, program={target_hours}")
    try:
        minimum_passes = int(plan.get("minimum_independent_passes"))
    except (TypeError, ValueError):
        minimum_passes = 0
    if minimum_passes <= 0:
        issue("invalid_minimum_passes", "<plan>", str(plan.get("minimum_independent_passes")))
    calculated_playback = target_hours * minimum_passes
    declared_playback = float(plan.get("minimum_required_playback_hours") or 0.0)
    if not close(declared_playback, calculated_playback):
        issue(
            "minimum_playback_hours_mismatch",
            "<plan>",
            f"declared={declared_playback}, calculated={calculated_playback}",
        )

    scenarios = plan.get("capacity_scenarios")
    if not isinstance(scenarios, list) or not scenarios:
        issue("missing_capacity_scenarios", "<plan>", repr(scenarios))
        scenarios = []
    reviewer_counts: set[int] = set()
    for index, row in enumerate(scenarios, 1):
        item_id = f"scenario:{index}"
        if not isinstance(row, dict):
            issue("invalid_capacity_scenario", item_id, repr(row))
            continue
        try:
            reviewers = int(row.get("reviewers"))
            hours_per_reviewer = float(row.get("minimum_playback_hours_per_reviewer"))
        except (TypeError, ValueError):
            issue("invalid_capacity_scenario", item_id, repr(row))
            continue
        if reviewers <= 0 or hours_per_reviewer <= 0:
            issue("invalid_capacity_scenario", item_id, repr(row))
        if reviewers in reviewer_counts:
            issue("duplicate_reviewer_scenario", item_id, str(reviewers))
        reviewer_counts.add(reviewers)
        if not close(reviewers * hours_per_reviewer, calculated_playback):
            issue(
                "capacity_scenario_hours_mismatch",
                item_id,
                f"reviewers={reviewers}, per_reviewer={hours_per_reviewer}",
            )

    expected_stages = {20.0, 400.0, *map(float, program.get("milestones_hours") or [])}
    stages = plan.get("stage_minimums")
    if not isinstance(stages, list):
        issue("missing_stage_minimums", "<plan>", repr(stages))
        stages = []
    stage_hours: set[float] = set()
    for index, row in enumerate(stages, 1):
        item_id = str(row.get("stage") or f"stage:{index}") if isinstance(row, dict) else f"stage:{index}"
        if not isinstance(row, dict):
            issue("invalid_stage_minimum", item_id, repr(row))
            continue
        try:
            audio_hours = float(row.get("audio_hours"))
            playback_hours = float(row.get("minimum_playback_hours"))
        except (TypeError, ValueError):
            issue("invalid_stage_minimum", item_id, repr(row))
            continue
        stage_hours.add(audio_hours)
        if not close(playback_hours, audio_hours * minimum_passes):
            issue(
                "stage_playback_hours_mismatch",
                item_id,
                f"audio={audio_hours}, playback={playback_hours}",
            )
    missing_stages = sorted(expected_stages - stage_hours)
    if missing_stages:
        issue("missing_required_stages", "<plan>", str(missing_stages))

    staffing = plan.get("staffing_requirements")
    required_staffing_keys = {
        "stable_pseudonymous_reviewer_ids",
        "nepali_comprehension_required",
        "full_clip_playback_at_normal_speed_required",
        "machine_prefill_permitted",
        "confidentiality_and_private_audio_access_controls_required",
        "timezone_aware_per_review_provenance_required",
        "independent_reviewer_assignment_required_for_multiple_passes",
    }
    if not isinstance(staffing, dict):
        issue("missing_staffing_requirements", "<plan>", repr(staffing))
    else:
        for key in required_staffing_keys - {"machine_prefill_permitted"}:
            if staffing.get(key) is not True:
                issue("missing_staffing_safety_gate", "<plan>", key)
        if staffing.get("machine_prefill_permitted") is not False:
            issue("machine_prefill_not_forbidden", "<plan>", repr(staffing.get("machine_prefill_permitted")))
    if plan.get("replay_reject_and_adjudication_reserve_hours") is not None:
        issue(
            "unsupported_workload_reserve",
            "<plan>",
            str(plan.get("replay_reject_and_adjudication_reserve_hours")),
        )
    if float(plan.get("counted_audio_hours") or 0.0) != 0.0:
        issue("nonzero_counted_audio_hours", "<plan>", str(plan.get("counted_audio_hours")))
    for key in ("version", "counting_rule"):
        if not str(plan.get(key) or "").strip():
            issue("missing_plan_metadata", "<plan>", key)

    total_issues = sum(issue_counts.values())
    ready = total_issues == 0
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "passed" if ready else "failed",
        "auditor_version": AUDITOR_VERSION,
        "plan": str(plan_path.resolve()),
        "plan_sha256": sha256_file(plan_path),
        "program_config": str(program_path.resolve()),
        "program_config_sha256": program_sha256,
        "listening_protocol": str(protocol_path.resolve()),
        "listening_protocol_sha256": protocol_sha256,
        "target_final_accepted_audio_hours": target_hours,
        "minimum_independent_passes": minimum_passes,
        "minimum_required_playback_hours": calculated_playback,
        "capacity_scenarios": len(scenarios),
        "stage_minimums": len(stages),
        "unestimated_reserve_hours": True,
        "candidate_audio_hours": 0.0,
        "final_accepted_hours": 0.0,
        "issue_count": total_issues,
        "issue_counts": dict(sorted(issue_counts.items())),
        "issue_samples": dict(sorted(issue_samples.items())),
        "ready_as_minimum_staffing_plan": ready,
        "counting_rule": (
            "Playback hours are a lower bound on human work, not corpus audio. No workload "
            "or review completion counts audio before final acceptance."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--program-config", type=Path, required=True)
    parser.add_argument("--listening-protocol", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = audit(args.plan, args.program_config, args.listening_protocol)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report["ready_as_minimum_staffing_plan"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
