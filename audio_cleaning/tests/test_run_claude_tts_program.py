from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "run_claude_tts_program.py"
)
SPEC = importlib.util.spec_from_file_location("run_claude_tts_program", SCRIPT)
driver = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(driver)


class ClaudeTtsProgramDriverTests(unittest.TestCase):
    def test_prompt_prioritizes_additive_data_and_remote_compute(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            prompt = driver.render_prompt(
                root,
                root / "state",
                root / "run",
                7,
                {
                    "path": str(root / "local-preflight.json"),
                    "sha256": "c" * 64,
                },
                {
                    "path": str(root / "preflight.txt"),
                    "sha256": "a" * 64,
                },
                None,
            )
        normalized = " ".join(prompt.split())
        self.assertIn("cycle 7", normalized)
        self.assertIn("newly retrieved, prior-disjoint audio", normalized)
        self.assertIn("Transfer observability", normalized)
        self.assertIn("do not by themselves count", normalized)
        self.assertIn("local Mac is orchestration-only", normalized)
        self.assertIn("`omac` is the primary worker", normalized)

    def test_local_capacity_fails_closed_on_low_swap(self):
        safe, reasons = driver.assess_local_capacity(
            memory_free_percent=35.0,
            swap_total_mib=11264.0,
            swap_free_mib=782.0,
            minimum_memory_free_percent=20.0,
            minimum_swap_free_mib=2048.0,
        )
        self.assertFalse(safe)
        self.assertIn("free swap", reasons[0])

        safe, reasons = driver.assess_local_capacity(
            memory_free_percent=75.0,
            swap_total_mib=8192.0,
            swap_free_mib=8191.0,
            minimum_memory_free_percent=20.0,
            minimum_swap_free_mib=2048.0,
        )
        self.assertTrue(safe)
        self.assertEqual(reasons, [])

    def test_positive_delta_requires_metric_evidence(self):
        report = self.report()
        report["metrics"]["new_retrieved_hours_this_cycle"] = 1.25
        with self.assertRaisesRegex(ValueError, "requires metric evidence"):
            driver.validate_report(report)

        report["metric_evidence"]["retrieved_hours"] = {
            "path": "/evidence/retrieval.json",
            "sha256": "b" * 64,
            "field": "retrieved_hours",
        }
        driver.validate_report(report)
        self.assertTrue(driver.has_data_progress(report))

    def test_extracts_structured_output_envelope(self):
        report = self.report()
        extracted = driver.extract_structured_report(
            {"type": "result", "structured_output": report}
        )
        self.assertEqual(extracted["cycle_status"], "completed")
        self.assertFalse(driver.has_data_progress(extracted))

    def test_command_limits_bash_to_allowlisted_patterns(self):
        command = driver.build_claude_command(
            "claude",
            Path("/repo"),
            Path("/catalog"),
            "opus",
            "max",
            5.0,
        )
        self.assertIn("--permission-mode", command)
        self.assertIn("dontAsk", command)
        self.assertIn("--safe-mode", command)
        self.assertIn("Bash(ssh omac *)", command)
        self.assertNotIn("Bash", driver.ALLOWED_TOOLS)
        self.assertIn("--json-schema", command)
        schema = json.loads(command[command.index("--json-schema") + 1])
        self.assertEqual(schema["type"], "object")

    @staticmethod
    def report() -> dict:
        return {
            "cycle_status": "completed",
            "milestone": "test",
            "summary": "test cycle",
            "metrics": {
                "gross_opportunity_hours": None,
                "retrieved_hours": 0.0,
                "new_retrieved_hours_this_cycle": 0.0,
                "machine_gated_candidate_hours": 0.0,
                "new_machine_gated_hours_this_cycle": 0.0,
                "human_reviewed_candidate_hours": 0.0,
                "new_human_reviewed_hours_this_cycle": 0.0,
                "final_accepted_hours": 0.0,
                "new_final_accepted_hours_this_cycle": 0.0,
            },
            "metric_evidence": {
                "retrieved_hours": None,
                "machine_gated_candidate_hours": None,
                "human_reviewed_candidate_hours": None,
                "final_accepted_hours": None,
            },
            "artifacts": [],
            "remote_jobs": [],
            "blockers": [],
            "next_action": "continue",
        }


if __name__ == "__main__":
    unittest.main()
