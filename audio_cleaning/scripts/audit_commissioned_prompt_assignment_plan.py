#!/usr/bin/env python3
"""Reconcile prompt-tier assignment math with the commissioned collection plan."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDITOR_VERSION = "commissioned_prompt_assignment_plan_auditor_v1"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def is_sha256(value: Any) -> bool:
    text = str(value or "")
    return len(text) == 64 and all(char in "0123456789abcdef" for char in text)


def close(left: float, right: float, tolerance: float = 1e-9) -> bool:
    return math.isclose(left, right, rel_tol=0.0, abs_tol=tolerance)


def audit(
    assignment_path: Path,
    collection_path: Path,
    expected_collection_sha256: str,
) -> dict[str, Any]:
    actual_collection_sha256 = sha256_file(collection_path)
    if (
        not is_sha256(expected_collection_sha256)
        or expected_collection_sha256 != actual_collection_sha256
    ):
        raise ValueError(
            "collection plan SHA-256 mismatch: "
            f"expected {expected_collection_sha256}, got {actual_collection_sha256}"
        )
    assignment = json.loads(assignment_path.read_text(encoding="utf-8"))
    collection = json.loads(collection_path.read_text(encoding="utf-8"))
    if not isinstance(assignment, dict) or not isinstance(collection, dict):
        raise ValueError("assignment and collection plans must be JSON objects")

    issue_counts: Counter[str] = Counter()
    issue_samples: dict[str, list[dict[str, str]]] = defaultdict(list)

    def issue(code: str, item_id: str, detail: str) -> None:
        issue_counts[code] += 1
        if len(issue_samples[code]) < 10:
            issue_samples[code].append({"id": item_id, "detail": detail})

    collection_version = str(collection.get("version") or "").strip()
    if assignment.get("collection_plan_version") != collection_version:
        issue(
            "collection_version_mismatch",
            "<plan>",
            f"assignment={assignment.get('collection_plan_version')!r}, collection={collection_version!r}",
        )
    if assignment.get("collection_plan_sha256") != actual_collection_sha256:
        issue(
            "embedded_collection_sha256_mismatch",
            "<plan>",
            str(assignment.get("collection_plan_sha256")),
        )

    collection_cohorts: dict[str, dict[str, Any]] = {}
    for row in collection.get("cohorts", []):
        cohort = str(row.get("cohort") or "").strip()
        if not cohort or cohort in collection_cohorts:
            issue("invalid_or_duplicate_collection_cohort", cohort or "<empty>", repr(row))
            continue
        collection_cohorts[cohort] = row

    tier_ids: set[str] = set()
    tier_hours_by_cohort: Counter[str] = Counter()
    assigned_gross_hours = 0.0
    unique_gross_prompt_hours = 0.0
    tiers = assignment.get("prompt_tiers")
    if not isinstance(tiers, list) or not tiers:
        issue("missing_prompt_tiers", "<plan>", repr(tiers))
        tiers = []
    for index, row in enumerate(tiers, 1):
        if not isinstance(row, dict):
            issue("invalid_prompt_tier", f"tier:{index}", repr(row))
            continue
        tier_id = str(row.get("tier_id") or "").strip() or f"tier:{index}"
        if tier_id in tier_ids:
            issue("duplicate_prompt_tier", tier_id, "tier ID appears more than once")
        tier_ids.add(tier_id)
        try:
            tier_hours = float(row.get("gross_prompt_hours"))
        except (TypeError, ValueError):
            tier_hours = -1.0
        if not math.isfinite(tier_hours) or tier_hours <= 0:
            issue("invalid_tier_hours", tier_id, str(row.get("gross_prompt_hours")))
            tier_hours = 0.0
        if not str(row.get("assignment_policy") or "").strip():
            issue("empty_assignment_policy", tier_id, "assignment_policy is empty")
        cohorts = row.get("assigned_cohorts")
        if not isinstance(cohorts, list) or not cohorts:
            issue("invalid_assigned_cohorts", tier_id, repr(cohorts))
            continue
        cohort_names = list(map(str, cohorts))
        if len(cohort_names) != len(set(cohort_names)):
            issue("duplicate_tier_cohort", tier_id, repr(cohort_names))
        unknown = sorted(set(cohort_names) - set(collection_cohorts))
        if unknown:
            issue("unknown_tier_cohort", tier_id, str(unknown))
        unique_gross_prompt_hours += tier_hours
        for cohort in set(cohort_names) & set(collection_cohorts):
            tier_hours_by_cohort[cohort] += tier_hours
            assigned_gross_hours += (
                tier_hours * int(collection_cohorts[cohort].get("speaker_target") or 0)
            )

    for cohort, row in collection_cohorts.items():
        expected_per_speaker = float(row.get("gross_hours_per_speaker") or 0.0)
        actual_per_speaker = float(tier_hours_by_cohort[cohort])
        if not close(actual_per_speaker, expected_per_speaker):
            issue(
                "cohort_prompt_hours_mismatch",
                cohort,
                f"expected={expected_per_speaker}, actual={actual_per_speaker}",
            )
        expected_total = float(row.get("gross_hours_total") or 0.0)
        actual_total = actual_per_speaker * int(row.get("speaker_target") or 0)
        if not close(actual_total, expected_total):
            issue(
                "cohort_assigned_total_mismatch",
                cohort,
                f"expected={expected_total}, actual={actual_total}",
            )

    declared_unique = float(assignment.get("unique_gross_prompt_hours") or 0.0)
    if not close(unique_gross_prompt_hours, declared_unique):
        issue(
            "unique_prompt_hours_mismatch",
            "<plan>",
            f"declared={declared_unique}, calculated={unique_gross_prompt_hours}",
        )
    declared_assigned = float(assignment.get("assigned_gross_recording_hours") or 0.0)
    collection_assigned = float(collection.get("gross_recording_target_hours") or 0.0)
    for label, value in (
        ("assignment", declared_assigned),
        ("collection", collection_assigned),
    ):
        if not close(assigned_gross_hours, value):
            issue(
                "assigned_gross_hours_mismatch",
                label,
                f"declared={value}, calculated={assigned_gross_hours}",
            )

    pilot = assignment.get("pilot_binding")
    if not isinstance(pilot, dict):
        issue("missing_pilot_binding", "<plan>", repr(pilot))
    else:
        pilot_total = float(pilot.get("pilot_10_speakers_gross_hours") or 0.0)
        pilot_per_speaker = float(pilot.get("gross_hours_per_speaker") or 0.0)
        if not close(pilot_total, pilot_per_speaker * 10):
            issue(
                "pilot_hours_mismatch",
                "pilot_10_speakers",
                f"total={pilot_total}, per_speaker={pilot_per_speaker}",
            )
        if str(pilot.get("source_tier") or "") not in tier_ids:
            issue("unknown_pilot_source_tier", "pilot_10_speakers", str(pilot.get("source_tier")))

    split_policy = assignment.get("split_policy")
    if not isinstance(split_policy, dict):
        issue("missing_split_policy", "<plan>", repr(split_policy))
    else:
        if split_policy.get("group_isolation_unit") != "split_group_id":
            issue("invalid_split_isolation_unit", "<plan>", str(split_policy.get("group_isolation_unit")))
        for key in (
            "all_recordings_of_prompt_same_split",
            "benchmark_speaker_disjoint_required",
            "split_assignment_before_recording",
        ):
            if split_policy.get(key) is not True:
                issue("missing_split_safety_gate", "<plan>", key)

    if float(assignment.get("counted_hours") or 0.0) != 0.0:
        issue("nonzero_counted_hours", "<plan>", str(assignment.get("counted_hours")))
    for key in ("version", "recalibration_rule", "counting_rule"):
        if not str(assignment.get(key) or "").strip():
            issue("missing_plan_metadata", "<plan>", key)

    total_issues = sum(issue_counts.values())
    ready = bool(tiers) and bool(collection_cohorts) and total_issues == 0
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "passed" if ready else "failed",
        "auditor_version": AUDITOR_VERSION,
        "assignment_plan": str(assignment_path.resolve()),
        "assignment_plan_sha256": sha256_file(assignment_path),
        "collection_plan": str(collection_path.resolve()),
        "collection_plan_sha256": actual_collection_sha256,
        "prompt_tiers": len(tiers),
        "cohorts": len(collection_cohorts),
        "calculated_unique_gross_prompt_hours": unique_gross_prompt_hours,
        "calculated_assigned_gross_recording_hours": assigned_gross_hours,
        "candidate_audio_hours": 0.0,
        "final_accepted_hours": 0.0,
        "issue_count": total_issues,
        "issue_counts": dict(sorted(issue_counts.items())),
        "issue_samples": dict(sorted(issue_samples.items())),
        "ready_as_planning_contract": ready,
        "counting_rule": (
            "This audit reconciles prompt assignment math only. Prompt duration and assigned "
            "speaker-hours are planning quantities and count zero audio hours."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--assignment-plan", type=Path, required=True)
    parser.add_argument("--collection-plan", type=Path, required=True)
    parser.add_argument("--collection-plan-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = audit(
        args.assignment_plan,
        args.collection_plan,
        args.collection_plan_sha256,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report["ready_as_planning_contract"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
