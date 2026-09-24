from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_hf_inventory_clone_family.py"
SPEC = importlib.util.spec_from_file_location("audit_hf_inventory_clone_family", SCRIPT)
auditor = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(auditor)


class InventoryCloneFamilyAuditorTests(unittest.TestCase):
    def write_json(self, path: Path, value: dict) -> Path:
        path.write_text(json.dumps(value, sort_keys=True) + "\n", encoding="utf-8")
        return path

    def member(self, root: Path, repo_id: str, digest: str = "a" * 64) -> tuple[Path, Path]:
        name = repo_id.replace("/", "_")
        revision = hashlib.sha1(repo_id.encode("utf-8")).hexdigest()
        inventory = self.write_json(
            root / f"{name}_inventory.json",
            {
                "status": "verified",
                "repo_id": repo_id,
                "requested_revision": revision,
                "resolved_revision": revision,
                "payload_retrieval_status": "not_retrieved",
                "repository_bytes": 110,
                "repository_files": 2,
                "files": [
                    {"path": "README.md", "size": 10, "lfs_sha256": None},
                    {"path": "data/train.parquet", "size": 100, "lfs_sha256": digest},
                ],
            },
        )
        member_audit = self.write_json(
            root / f"{name}_audit.json",
            {
                "status": auditor.MEMBER_STATUS,
                "repo_id": repo_id,
                "revision": revision,
                "repository_inventory_sha256": auditor.sha256_file(inventory),
                "payload_retrieval_status": "not_retrieved",
                "original_recording_source_status": "absent",
                "original_recording_rights_status": "absent",
                "candidate_audio_hours": 0.0,
                "prior_disjoint_additive_hours": 0.0,
                "counted_hours": 0.0,
                "final_accepted_hours": 0.0,
                "source_card_sha256": "b" * 64,
            },
        )
        return inventory, member_audit

    def test_exact_clone_is_verified_without_double_counting(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = self.member(root, "owner/first")
            second = self.member(root, "mirror/second")
            result = auditor.audit(
                [first[0], second[0]],
                [first[1], second[1]],
                ["owner/first", "mirror/second"],
                root / "output.json",
            )
        self.assertEqual(
            result["status"],
            "verified_exact_lfs_payload_clone_provenance_blocked",
        )
        self.assertEqual(result["payload_file_count_per_member"], 1)
        self.assertEqual(result["exact_unique_payload_bytes"], 100)
        self.assertEqual(result["summed_member_payload_bytes"], 200)
        self.assertEqual(result["duplicate_payload_bytes_if_summed"], 100)
        self.assertEqual(result["counted_hours"], 0.0)

    def test_different_payload_digest_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = self.member(root, "owner/first")
            second = self.member(root, "mirror/second", "c" * 64)
            with self.assertRaisesRegex(ValueError, "LFS payload signature differs"):
                auditor.audit(
                    [first[0], second[0]],
                    [first[1], second[1]],
                    ["owner/first", "mirror/second"],
                    root / "output.json",
                )

    def test_member_audit_must_bind_inventory(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = self.member(root, "owner/first")
            second = self.member(root, "mirror/second")
            value = json.loads(second[1].read_text(encoding="utf-8"))
            value["repository_inventory_sha256"] = "0" * 64
            self.write_json(second[1], value)
            with self.assertRaisesRegex(ValueError, "does not bind inventory"):
                auditor.audit(
                    [first[0], second[0]],
                    [first[1], second[1]],
                    ["owner/first", "mirror/second"],
                    root / "output.json",
                )


if __name__ == "__main__":
    unittest.main()
