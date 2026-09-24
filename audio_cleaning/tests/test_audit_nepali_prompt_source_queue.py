from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "audit_nepali_prompt_source_queue.py"
)
SPEC = importlib.util.spec_from_file_location("audit_nepali_prompt_source_queue", SCRIPT)
auditor = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(auditor)


class PromptSourceQueueAuditorTests(unittest.TestCase):
    def write_case(self, root: Path, *, expected_hash: str | None = None, hours=0.0):
        evidence = root / "evidence.txt"
        evidence.write_text("evidence\n", encoding="utf-8")
        actual_hash = hashlib.sha256(evidence.read_bytes()).hexdigest()
        queue = {
            "version": "test-v1",
            "counted_hours": 0.0,
            "counting_rule": "zero until final acceptance",
            "evidence": [
                {
                    "evidence_id": "evidence-1",
                    "path": "evidence.txt",
                    "sha256": expected_hash or actual_hash,
                    "source_url": "https://example.invalid/evidence",
                    "kind": "test",
                }
            ],
            "sources": [
                {
                    "source_id": "source-1",
                    "source_type": "owned",
                    "queue_status": "permission_required",
                    "rights_status": "permission_required",
                    "eligible_prompt_hours": hours,
                    "evidence_ids": ["evidence-1"],
                    "decision_basis": "not yet licensed",
                    "next_action": "obtain permission",
                }
            ],
        }
        path = root / "queue.json"
        path.write_text(json.dumps(queue, sort_keys=True) + "\n", encoding="utf-8")
        return path

    def test_valid_fail_closed_queue_passes_and_counts_zero(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            report = auditor.audit(self.write_case(root), root)
        self.assertTrue(report["ready_as_fail_closed_lead_queue"])
        self.assertEqual(report["verified_evidence_rows"], 1)
        self.assertEqual(report["final_accepted_hours"], 0.0)

    def test_evidence_hash_mismatch_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            report = auditor.audit(self.write_case(root, expected_hash="0" * 64), root)
        self.assertFalse(report["ready_as_fail_closed_lead_queue"])
        self.assertEqual(report["issue_counts"]["evidence_sha256_mismatch"], 1)
        self.assertEqual(report["issue_counts"]["unresolved_source_evidence"], 1)

    def test_nonzero_prompt_opportunity_fails_this_lead_queue(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            report = auditor.audit(self.write_case(root, hours=1.0), root)
        self.assertFalse(report["ready_as_fail_closed_lead_queue"])
        self.assertEqual(report["issue_counts"]["nonzero_eligible_prompt_hours"], 1)


if __name__ == "__main__":
    unittest.main()
