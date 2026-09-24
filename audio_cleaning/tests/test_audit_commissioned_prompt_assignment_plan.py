from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "audit_commissioned_prompt_assignment_plan.py"
)
SPEC = importlib.util.spec_from_file_location(
    "audit_commissioned_prompt_assignment_plan", SCRIPT
)
auditor = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(auditor)


class PromptAssignmentPlanAuditorTests(unittest.TestCase):
    def write_collection(self, root: Path) -> Path:
        path = root / "collection.json"
        value = {
            "version": "collection-v1",
            "gross_recording_target_hours": 40.0,
            "cohorts": [
                {
                    "cohort": "anchor",
                    "speaker_target": 2,
                    "gross_hours_per_speaker": 15.0,
                    "gross_hours_total": 30.0,
                },
                {
                    "cohort": "standard",
                    "speaker_target": 2,
                    "gross_hours_per_speaker": 5.0,
                    "gross_hours_total": 10.0,
                },
            ],
        }
        path.write_text(json.dumps(value, sort_keys=True) + "\n", encoding="utf-8")
        return path

    def write_assignment(self, root: Path, collection: Path, **overrides) -> Path:
        value = {
            "version": "assignment-v1",
            "collection_plan_version": "collection-v1",
            "collection_plan_sha256": auditor.sha256_file(collection),
            "unique_gross_prompt_hours": 15.0,
            "assigned_gross_recording_hours": 40.0,
            "counted_hours": 0.0,
            "prompt_tiers": [
                {
                    "tier_id": "base",
                    "gross_prompt_hours": 5.0,
                    "assigned_cohorts": ["anchor", "standard"],
                    "assignment_policy": "all speakers",
                },
                {
                    "tier_id": "anchor-extension",
                    "gross_prompt_hours": 10.0,
                    "assigned_cohorts": ["anchor"],
                    "assignment_policy": "anchors only",
                },
            ],
            "pilot_binding": {
                "pilot_10_speakers_gross_hours": 20.0,
                "gross_hours_per_speaker": 2.0,
                "source_tier": "base",
            },
            "split_policy": {
                "group_isolation_unit": "split_group_id",
                "all_recordings_of_prompt_same_split": True,
                "benchmark_speaker_disjoint_required": True,
                "split_assignment_before_recording": True,
            },
            "recalibration_rule": "after each pilot",
            "counting_rule": "planning only",
        }
        value.update(overrides)
        path = root / "assignment.json"
        path.write_text(json.dumps(value, sort_keys=True) + "\n", encoding="utf-8")
        return path

    def test_valid_assignment_reconciles_and_counts_zero(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            collection = self.write_collection(root)
            assignment = self.write_assignment(root, collection)
            report = auditor.audit(
                assignment, collection, auditor.sha256_file(collection)
            )
        self.assertTrue(report["ready_as_planning_contract"])
        self.assertEqual(report["calculated_assigned_gross_recording_hours"], 40.0)
        self.assertEqual(report["final_accepted_hours"], 0.0)

    def test_cohort_hour_mismatch_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            collection = self.write_collection(root)
            assignment = self.write_assignment(
                root,
                collection,
                unique_gross_prompt_hours=14.0,
                assigned_gross_recording_hours=38.0,
                prompt_tiers=[
                    {
                        "tier_id": "base",
                        "gross_prompt_hours": 4.0,
                        "assigned_cohorts": ["anchor", "standard"],
                        "assignment_policy": "all speakers",
                    },
                    {
                        "tier_id": "anchor-extension",
                        "gross_prompt_hours": 10.0,
                        "assigned_cohorts": ["anchor"],
                        "assignment_policy": "anchors only",
                    },
                ],
            )
            report = auditor.audit(
                assignment, collection, auditor.sha256_file(collection)
            )
        self.assertFalse(report["ready_as_planning_contract"])
        self.assertGreater(report["issue_counts"]["cohort_prompt_hours_mismatch"], 0)

    def test_split_safety_gate_is_required(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            collection = self.write_collection(root)
            assignment = self.write_assignment(
                root,
                collection,
                split_policy={
                    "group_isolation_unit": "prompt_id",
                    "all_recordings_of_prompt_same_split": False,
                    "benchmark_speaker_disjoint_required": True,
                    "split_assignment_before_recording": True,
                },
            )
            report = auditor.audit(
                assignment, collection, auditor.sha256_file(collection)
            )
        self.assertFalse(report["ready_as_planning_contract"])
        self.assertEqual(report["issue_counts"]["invalid_split_isolation_unit"], 1)
        self.assertEqual(report["issue_counts"]["missing_split_safety_gate"], 1)


if __name__ == "__main__":
    unittest.main()
