from __future__ import annotations

import json
import unittest
from pathlib import Path


PLAN = (
    Path(__file__).resolve().parents[1]
    / "sources"
    / "nepali_tts_commissioned_collection_v1.json"
)


class NepaliTtsCommissionedCollectionTests(unittest.TestCase):
    def test_collection_math_clears_hours_and_depth_targets_without_counting(self):
        plan = json.loads(PLAN.read_text(encoding="utf-8"))
        cohorts = plan["cohorts"]
        self.assertEqual(sum(row["speaker_target"] for row in cohorts), 385)
        self.assertEqual(sum(row["female_speaker_target"] for row in cohorts), 193)
        self.assertEqual(sum(row["accepted_hours_total"] for row in cohorts), 10000.0)
        self.assertEqual(sum(row["gross_hours_total"] for row in cohorts), 12500.0)
        for row in cohorts:
            self.assertEqual(
                row["accepted_hours_total"],
                row["speaker_target"] * row["accepted_hours_per_speaker"],
            )
            self.assertEqual(
                row["gross_hours_total"],
                row["speaker_target"] * row["gross_hours_per_speaker"],
            )
        projection = plan["scorecard_projection"]
        targets = {
            "speakers_ge_10h": 60,
            "speakers_ge_20h": 25,
            "speakers_ge_50h": 15,
            "female_speakers_ge_10h": 20,
            "female_speakers_ge_20h": 10,
            "female_speakers_ge_50h": 5,
        }
        for key, target in targets.items():
            self.assertGreaterEqual(projection[key], target)
        self.assertEqual(plan["collection_status"], "planning_only_not_contracted")
        self.assertEqual(plan["counted_hours"], 0.0)
        self.assertEqual(
            plan["planning_assumptions"]["yield_evidence_status"],
            "unmeasured_planning_reserve_recalibrate_after_each_pilot",
        )

    def test_recording_and_rights_preflight_are_explicit(self):
        plan = json.loads(PLAN.read_text(encoding="utf-8"))
        recording = plan["recording_contract"]
        self.assertEqual(recording["minimum_sample_rate"], 48000)
        self.assertEqual(recording["minimum_bit_depth"], 24)
        self.assertEqual(recording["channels"], 1)
        self.assertGreaterEqual(len(plan["required_rights_and_safety_evidence"]), 10)
        self.assertEqual(plan["scale_phases"][1]["gross_hours_ceiling"], 20.0)
        self.assertEqual(plan["scale_phases"][2]["gross_hours_ceiling"], 400.0)
        self.assertEqual(plan["scale_phases"][3]["gross_hours_per_lot_ceiling"], 250.0)


if __name__ == "__main__":
    unittest.main()
