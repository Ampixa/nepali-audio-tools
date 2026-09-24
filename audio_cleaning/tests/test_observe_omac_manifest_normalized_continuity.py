import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = (
    REPO_ROOT
    / "audio_cleaning"
    / "scripts"
    / "observe_omac_manifest_normalized_continuity.sh"
)


class ObserveOmacManifestNormalizedContinuityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.source = SCRIPT.read_text(encoding="ascii")

    def test_exact_chain_and_manifest_contract_are_pinned(self) -> None:
        self.assertIn(
            "k2_to_omac_controller_manifest_normalized_20260724T020820Z",
            self.source,
        )
        dependent_default = re.search(
            r'^EXPECTED_DEPENDENT_IDS=\$\{EXPECTED_DEPENDENT_IDS:-"([^"]+)"\}$',
            self.source,
            re.MULTILINE,
        )
        self.assertIsNotNone(dependent_default)
        dependent_ids = dependent_default.group(1).split()
        self.assertEqual(len(dependent_ids), 5)
        self.assertEqual(len(set(dependent_ids)), 5)
        self.assertTrue(
            all("manifest_normalized_20260724T020820Z" in value for value in dependent_ids)
        )
        self.assertIn(
            "212b5d4218abc42fa52d944c0de51941c15a703df52d0d8debf3b357678c2a77",
            self.source,
        )
        self.assertIn(
            "6ef01adcc456d7dc27867986d94224560d23d31e97aca8d4242c4d327b4e03d1",
            self.source,
        )

    def test_observer_requires_two_samples_and_remains_zero_hour(self) -> None:
        self.assertIn('validate_and_capture "$SAMPLE_1"', self.source)
        self.assertIn('validate_and_capture "$SAMPLE_2"', self.source)
        self.assertIn("$1 == 1 && index($0, script)", self.source)
        self.assertIn(
            '"verified_serialized_manifest_normalized_chain_continuity"',
            self.source,
        )
        self.assertIn("missing_data_paths_remain_fatal: true", self.source)
        self.assertIn("final_accepted_hours: 0.0", self.source)
        self.assertIn("parallel_transfer_observed: false", self.source)

    def test_validate_only_writes_complete_zero_hour_state(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            env = os.environ.copy()
            env.update(
                {
                    "NEPALI_TTS_ROOT": str(root),
                    "OMAC_HOSTNAME": "omac-test",
                    "OBSERVATION_JOB_ID": "test_continuity_observer",
                    "OBSERVATION_VALIDATE_ONLY": "1",
                }
            )
            result = subprocess.run(
                ["sh", str(SCRIPT)],
                check=False,
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            state_path = root / "jobs" / "test_continuity_observer.json"
            state = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(state["status"], "complete")
            self.assertEqual(state["phase"], "validated_only")
            self.assertEqual(state["final_accepted_hours"], 0.0)
            self.assertFalse((root / "jobs" / ".test_continuity_observer.lock").exists())

    def test_non_omac_host_is_rejected_before_creating_state(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            env = os.environ.copy()
            env.update(
                {
                    "NEPALI_TTS_ROOT": str(root),
                    "OMAC_HOSTNAME": "unsafe-host",
                    "OBSERVATION_JOB_ID": "test_continuity_observer",
                    "OBSERVATION_VALIDATE_ONLY": "1",
                }
            )
            result = subprocess.run(
                ["sh", str(SCRIPT)],
                check=False,
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(result.returncode, 2)
            self.assertIn("restricted to OMAC", result.stderr)
            self.assertFalse((root / "jobs").exists())


if __name__ == "__main__":
    unittest.main()
