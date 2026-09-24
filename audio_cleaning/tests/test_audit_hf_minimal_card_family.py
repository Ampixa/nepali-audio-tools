from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_hf_minimal_card_family.py"
SPEC = importlib.util.spec_from_file_location("audit_hf_minimal_card_family", SCRIPT)
audit_script = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(audit_script)


class HfMinimalCardFamilyTests(unittest.TestCase):
    def member(self, root: Path, repo_id: str, rows: int) -> Path:
        path = root / f"{repo_id.rsplit('/', 1)[-1]}.json"
        path.write_text(
            json.dumps(
                {
                    "repo_id": repo_id,
                    "revision": "a" * 40,
                    "status": audit_script.EXPECTED_STATUS,
                    "source_card_body_nonwhitespace_bytes": 0,
                    "payload_retrieval_status": "not_retrieved",
                    "original_recording_source_status": "absent",
                    "original_recording_rights_status": "absent",
                    "candidate_audio_hours": 0.0,
                    "prior_disjoint_additive_hours": 0.0,
                    "counted_hours": 0.0,
                    "final_accepted_hours": 0.0,
                    "repository_bytes": 100,
                    "repository_files": 5,
                    "source_card_declared_rows": rows,
                    "repository_inventory_sha256": "b" * 64,
                    "source_card_sha256": "c" * 64,
                }
            ),
            encoding="utf-8",
        )
        return path

    def test_complete_family_aggregates_zero_hour_members(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            paths = [
                self.member(root, "owner/part-0", 10),
                self.member(root, "owner/part-1", 11),
            ]
            result = audit_script.audit(
                paths,
                ["owner/part-0", "owner/part-1"],
                root / "output.json",
            )
        self.assertEqual(result["status"], "verified_family_provenance_blocked")
        self.assertEqual(result["member_count"], 2)
        self.assertEqual(result["declared_rows"], 21)
        self.assertEqual(result["repository_bytes"], 200)
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_missing_expected_member_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            paths = [
                self.member(root, "owner/part-0", 10),
                self.member(root, "owner/part-2", 12),
            ]
            with self.assertRaisesRegex(ValueError, "family repository set mismatch"):
                audit_script.audit(
                    paths,
                    ["owner/part-0", "owner/part-1"],
                    root / "output.json",
                )

    def test_nonzero_member_hours_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = self.member(root, "owner/part-0", 10)
            second = self.member(root, "owner/part-1", 11)
            value = json.loads(second.read_text(encoding="utf-8"))
            value["candidate_audio_hours"] = 1.0
            second.write_text(json.dumps(value), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "candidate_audio_hours is not zero"):
                audit_script.audit(
                    [first, second],
                    ["owner/part-0", "owner/part-1"],
                    root / "output.json",
                )


if __name__ == "__main__":
    unittest.main()
