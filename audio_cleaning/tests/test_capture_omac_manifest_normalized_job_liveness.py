import hashlib
import json
from pathlib import Path
import re
import unittest


REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = REPO_ROOT / "audio_cleaning" / "scripts"
SOURCES = REPO_ROOT / "audio_cleaning" / "sources"
WRAPPER = SCRIPTS / "capture_omac_manifest_normalized_job_liveness.sh"
POLICY = SOURCES / "omac_manifest_normalized_liveness_strict_audit_policy_v1.json"
DEPENDENT_CONTRACT = SOURCES / "omac_manifest_normalized_dependent_chain_v1.json"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class CaptureOmacManifestNormalizedJobLivenessTests(unittest.TestCase):
    def setUp(self) -> None:
        self.source = WRAPPER.read_text(encoding="ascii")
        self.policy = json.loads(POLICY.read_text(encoding="ascii"))

    def test_base_capture_source_hashes_resolve(self) -> None:
        wrapper_hash = re.search(
            r"^EXPECTED_WRAPPER_SHA256=([0-9a-f]{64})$", self.source, re.MULTILINE
        )
        source_hash = re.search(
            r"^EXPECTED_SOURCE_SHA256=([0-9a-f]{64})$", self.source, re.MULTILINE
        )
        self.assertIsNotNone(wrapper_hash)
        self.assertIsNotNone(source_hash)
        self.assertEqual(
            sha256(SCRIPTS / "capture_omac_job_liveness.sh"),
            wrapper_hash.group(1),
        )
        self.assertEqual(
            sha256(SCRIPTS / "capture_remote_job_liveness.py"),
            source_hash.group(1),
        )

    def test_controller_and_five_dependents_match_policy(self) -> None:
        controller = re.search(
            r"^export OMAC_CONTROLLER_NAME=([A-Za-z0-9_.-]+)$",
            self.source,
            re.MULTILINE,
        )
        dependents = re.search(
            r'^export OMAC_DEPENDENT_NAMES="([^"]+)"$',
            self.source,
            re.MULTILINE,
        )
        self.assertIsNotNone(controller)
        self.assertIsNotNone(dependents)
        self.assertEqual(
            controller.group(1).removesuffix(".json"),
            self.policy["expected_controller_id"],
        )
        names = dependents.group(1).split()
        self.assertEqual(len(names), 5)
        self.assertEqual(len(set(names)), 5)
        self.assertTrue(
            all("manifest_normalized_20260724T020820Z" in name for name in names)
        )

    def test_manifest_normalization_contract_is_exact_and_zero_hour(self) -> None:
        normalization = self.policy["manifest_normalization"]
        self.assertEqual(normalization["comment_lines_excluded"], 5)
        self.assertEqual(normalization["blank_lines_excluded"], 0)
        self.assertEqual(normalization["data_lines"], 81)
        self.assertTrue(normalization["missing_data_paths_remain_fatal"])
        self.assertEqual(self.policy["candidate_audio_hours"], 0.0)
        self.assertEqual(self.policy["counted_hours"], 0.0)
        self.assertEqual(self.policy["final_accepted_hours"], 0.0)

    def test_named_chain_auditor_and_contract_hashes_resolve(self) -> None:
        point_auditor = self.policy["auditors"]["same_worker_point_liveness"]
        self.assertEqual(
            point_auditor["filename"], "audit_remote_named_job_liveness.py"
        )
        self.assertEqual(
            sha256(SCRIPTS / point_auditor["filename"]),
            point_auditor["sha256"],
        )
        self.assertEqual(
            sha256(SCRIPTS / point_auditor["base_auditor_filename"]),
            point_auditor["base_auditor_sha256"],
        )
        contract_pin = self.policy["dependent_chain_contract"]
        self.assertEqual(DEPENDENT_CONTRACT.name, contract_pin["filename"])
        self.assertEqual(sha256(DEPENDENT_CONTRACT), contract_pin["sha256"])
        contract = json.loads(DEPENDENT_CONTRACT.read_text(encoding="ascii"))
        self.assertEqual(
            contract["contract_version"], contract_pin["contract_version"]
        )
        self.assertEqual(
            len(contract["dependents"]), contract_pin["dependent_job_count"]
        )

    def test_snapshot_bundle_and_capture_runner_hashes_resolve(self) -> None:
        bundle = self.policy["auditors"]["post_rollover_snapshot_bundle"]
        self.assertEqual(
            sha256(SCRIPTS / bundle["filename"]), bundle["sha256"]
        )
        self.assertEqual(
            sha256(REPO_ROOT / "audio_cleaning" / "tests" / bundle["test_filename"]),
            bundle["test_sha256"],
        )
        runner = self.policy["post_rollover_capture_runner"]
        self.assertEqual(
            sha256(SCRIPTS / runner["filename"]), runner["sha256"]
        )
        self.assertEqual(
            sha256(REPO_ROOT / "audio_cleaning" / "tests" / runner["test_filename"]),
            runner["test_sha256"],
        )
        self.assertEqual(
            sha256(SCRIPTS / runner["snapshot_materializer_filename"]),
            runner["snapshot_materializer_sha256"],
        )
        self.assertEqual(
            sha256(
                REPO_ROOT
                / "audio_cleaning"
                / "tests"
                / runner["snapshot_materializer_test_filename"]
            ),
            runner["snapshot_materializer_test_sha256"],
        )


if __name__ == "__main__":
    unittest.main()
