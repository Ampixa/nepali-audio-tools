import hashlib
import json
from pathlib import Path
import re
import unittest


REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = REPO_ROOT / "audio_cleaning" / "scripts"
SOURCES = REPO_ROOT / "audio_cleaning" / "sources"
WRAPPER = SCRIPTS / "capture_omac_receiver_rsync3_job_liveness.sh"
POLICY = SOURCES / "omac_receiver_rsync3_liveness_strict_audit_policy_v1.json"
DEPENDENT_CONTRACT = SOURCES / "omac_receiver_rsync3_dependent_chain_v1.json"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class CaptureOmacReceiverRsync3JobLivenessTests(unittest.TestCase):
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
            sha256(SCRIPTS / "capture_omac_job_liveness.sh"), wrapper_hash.group(1)
        )
        self.assertEqual(
            sha256(SCRIPTS / "capture_remote_job_liveness.py"), source_hash.group(1)
        )

    def test_controller_binding_matches_strict_policy(self) -> None:
        match = re.search(
            r"^export OMAC_CONTROLLER_NAME=([A-Za-z0-9_.-]+)$",
            self.source,
            re.MULTILINE,
        )
        self.assertIsNotNone(match)
        self.assertTrue(match.group(1).endswith(".json"))
        controller_id = match.group(1)[: -len(".json")]
        self.assertEqual(controller_id, self.policy["expected_controller_id"])

    def test_exact_five_unique_receiver_dependents_are_bound(self) -> None:
        match = re.search(
            r'^export OMAC_DEPENDENT_NAMES="([^"]+)"$', self.source, re.MULTILINE
        )
        self.assertIsNotNone(match)
        dependent_names = match.group(1).split()

        self.assertEqual(len(dependent_names), 5)
        self.assertEqual(len(set(dependent_names)), 5)
        self.assertTrue(all(name.endswith(".json") for name in dependent_names))
        self.assertTrue(
            all("receiver_rsync3_20260724T003330Z" in name for name in dependent_names)
        )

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


if __name__ == "__main__":
    unittest.main()
