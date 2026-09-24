from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_external_action_queue.py"
SPEC = importlib.util.spec_from_file_location("audit_external_action_queue", SCRIPT)
auditor = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(auditor)


class ExternalActionQueueAuditorTests(unittest.TestCase):
    def write_case(self, root: Path) -> Path:
        config = root / "audio_cleaning/sources/nepali_tts_10000h_program_v1.json"
        config.parent.mkdir(parents=True)
        config.write_text("{}\n", encoding="utf-8")
        evidence = root / "evidence.txt"
        evidence.write_text("evidence\n", encoding="utf-8")
        queue = {
            "version": "test_v1",
            "program_config_sha256": hashlib.sha256(config.read_bytes()).hexdigest(),
            "open_action_count": 2,
            "counted_hours": 0.0,
            "counting_rule": "external actions count zero audio",
            "evidence": [
                {
                    "evidence_id": "evidence_v1",
                    "path": "evidence.txt",
                    "sha256": hashlib.sha256(evidence.read_bytes()).hexdigest(),
                }
            ],
            "actions": [
                {
                    "action_id": "approve_terms",
                    "priority": 1,
                    "owner_role": "legal_owner",
                    "action_class": "legal_review",
                    "status": "legal_review_not_started",
                    "blocking_scope": "pilot",
                    "required_action": "review terms",
                    "completion_evidence_fields": ["review_id"],
                    "unlocks": ["pilot contract"],
                    "dependencies": [],
                    "evidence_ids": ["evidence_v1"],
                    "counted_hours": 0.0,
                },
                {
                    "action_id": "contract_pilot",
                    "priority": 2,
                    "owner_role": "procurement_owner",
                    "action_class": "contracting",
                    "status": "not_contracted",
                    "blocking_scope": "pilot",
                    "required_action": "contract pilot",
                    "completion_evidence_fields": ["contract_id"],
                    "unlocks": ["pilot delivery"],
                    "dependencies": ["approve_terms"],
                    "evidence_ids": ["evidence_v1"],
                    "counted_hours": 0.0,
                },
            ],
        }
        path = root / "queue.json"
        path.write_text(json.dumps(queue, sort_keys=True) + "\n", encoding="utf-8")
        return path

    def test_valid_open_queue_passes_and_counts_zero(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            report = auditor.audit(self.write_case(root), root)
        self.assertTrue(report["ready_as_fail_closed_action_queue"])
        self.assertEqual(report["open_action_count"], 2)
        self.assertFalse(report["all_external_actions_complete"])
        self.assertEqual(report["final_accepted_hours"], 0.0)

    def test_hash_mismatch_and_nonzero_hours_fail(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            path = self.write_case(root)
            queue = json.loads(path.read_text(encoding="utf-8"))
            queue["evidence"][0]["sha256"] = "0" * 64
            queue["actions"][0]["counted_hours"] = 1.0
            path.write_text(json.dumps(queue), encoding="utf-8")
            report = auditor.audit(path, root)
        self.assertFalse(report["ready_as_fail_closed_action_queue"])
        self.assertEqual(report["issue_counts"]["evidence_sha256_mismatch"], 1)
        self.assertEqual(report["issue_counts"]["nonzero_action_counted_hours"], 1)

    def test_dependency_cycle_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            path = self.write_case(root)
            queue = json.loads(path.read_text(encoding="utf-8"))
            queue["actions"][0]["dependencies"] = ["contract_pilot"]
            path.write_text(json.dumps(queue), encoding="utf-8")
            report = auditor.audit(path, root)
        self.assertFalse(report["ready_as_fail_closed_action_queue"])
        self.assertEqual(report["issue_counts"]["dependency_cycle"], 1)

    def test_sensitive_material_key_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            path = self.write_case(root)
            queue = json.loads(path.read_text(encoding="utf-8"))
            queue["actions"][0]["access_token"] = "not-a-real-token"
            path.write_text(json.dumps(queue), encoding="utf-8")
            report = auditor.audit(path, root)
        self.assertFalse(report["ready_as_fail_closed_action_queue"])
        self.assertEqual(report["issue_counts"]["forbidden_sensitive_key"], 1)


if __name__ == "__main__":
    unittest.main()
