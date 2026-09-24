from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "audit_listening_review_capacity_plan.py"
)
SPEC = importlib.util.spec_from_file_location("audit_listening_review_capacity_plan", SCRIPT)
auditor = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(auditor)


class ListeningReviewCapacityPlanAuditorTests(unittest.TestCase):
    def write_inputs(self, root: Path, **overrides):
        program = root / "program.json"
        protocol = root / "protocol.json"
        plan = root / "plan.json"
        program.write_text(
            json.dumps(
                {
                    "targets": {"final_accepted_hours": 10},
                    "milestones_hours": [5, 10],
                }
            ),
            encoding="utf-8",
        )
        protocol.write_text(json.dumps({"version": "protocol-v1"}), encoding="utf-8")
        value = {
            "version": "capacity-v1",
            "program_config_sha256": auditor.sha256_file(program),
            "listening_protocol_version": "protocol-v1",
            "listening_protocol_sha256": auditor.sha256_file(protocol),
            "target_final_accepted_audio_hours": 10.0,
            "minimum_independent_passes": 1,
            "minimum_required_playback_hours": 10.0,
            "replay_reject_and_adjudication_reserve_hours": None,
            "capacity_scenarios": [
                {"reviewers": 2, "minimum_playback_hours_per_reviewer": 5.0}
            ],
            "stage_minimums": [
                {"stage": "pilot-20", "audio_hours": 20.0, "minimum_playback_hours": 20.0},
                {"stage": "pilot-400", "audio_hours": 400.0, "minimum_playback_hours": 400.0},
                {"stage": "milestone-5", "audio_hours": 5.0, "minimum_playback_hours": 5.0},
                {"stage": "milestone-10", "audio_hours": 10.0, "minimum_playback_hours": 10.0},
            ],
            "staffing_requirements": {
                "stable_pseudonymous_reviewer_ids": True,
                "nepali_comprehension_required": True,
                "full_clip_playback_at_normal_speed_required": True,
                "machine_prefill_permitted": False,
                "confidentiality_and_private_audio_access_controls_required": True,
                "timezone_aware_per_review_provenance_required": True,
                "independent_reviewer_assignment_required_for_multiple_passes": True,
            },
            "counted_audio_hours": 0.0,
            "counting_rule": "workload is not audio",
        }
        value.update(overrides)
        plan.write_text(json.dumps(value), encoding="utf-8")
        return plan, program, protocol

    def test_valid_capacity_plan_passes_and_counts_zero(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            report = auditor.audit(*self.write_inputs(Path(temp_dir)))
        self.assertTrue(report["ready_as_minimum_staffing_plan"])
        self.assertEqual(report["minimum_required_playback_hours"], 10.0)
        self.assertEqual(report["final_accepted_hours"], 0.0)

    def test_capacity_scenario_must_cover_minimum_playback(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            report = auditor.audit(
                *self.write_inputs(
                    Path(temp_dir),
                    capacity_scenarios=[
                        {"reviewers": 2, "minimum_playback_hours_per_reviewer": 4.0}
                    ],
                )
            )
        self.assertFalse(report["ready_as_minimum_staffing_plan"])
        self.assertEqual(report["issue_counts"]["capacity_scenario_hours_mismatch"], 1)

    def test_machine_prefill_must_remain_forbidden(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            plan, program, protocol = self.write_inputs(root)
            value = json.loads(plan.read_text(encoding="utf-8"))
            value["staffing_requirements"]["machine_prefill_permitted"] = True
            plan.write_text(json.dumps(value), encoding="utf-8")
            report = auditor.audit(plan, program, protocol)
        self.assertFalse(report["ready_as_minimum_staffing_plan"])
        self.assertEqual(report["issue_counts"]["machine_prefill_not_forbidden"], 1)


if __name__ == "__main__":
    unittest.main()
