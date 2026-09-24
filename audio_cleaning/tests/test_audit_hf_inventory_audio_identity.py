from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_hf_inventory_audio_identity.py"
SPEC = importlib.util.spec_from_file_location("audit_hf_inventory_audio_identity", SCRIPT)
audit_script = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(audit_script)


class HfInventoryAudioIdentityTests(unittest.TestCase):
    def inventory(self, path: Path, repo: str, revision: str) -> Path:
        audio_files = [
            {
                "path": "audio/a.wav",
                "size": 100,
                "blob_id": "a",
                "lfs_sha256": "a" * 64,
            },
            {
                "path": "audio/b.wav",
                "size": 200,
                "blob_id": "b",
                "lfs_sha256": "b" * 64,
            },
        ]
        path.write_text(
            json.dumps(
                {
                    "status": "verified",
                    "repo_id": repo,
                    "resolved_revision": revision,
                    "payload_retrieval_status": "not_retrieved",
                    "credential_value_recorded": False,
                    "audio_file_count": 2,
                    "audio_files": audio_files,
                    "repository_bytes": 400,
                }
            ),
            encoding="utf-8",
        )
        return path

    def run_audit(self, root: Path):
        left = self.inventory(root / "left.json", "owner/left", "1" * 40)
        right = self.inventory(root / "right.json", "owner/right", "2" * 40)
        result = audit_script.audit(
            left,
            right,
            left_repo_id="owner/left",
            left_revision="1" * 40,
            right_repo_id="owner/right",
            right_revision="2" * 40,
            expected_audio_files=2,
            output=root / "output.json",
        )
        return result, left, right

    def test_exact_lfs_identity_closes_right_as_nonadditive(self):
        with tempfile.TemporaryDirectory() as temporary:
            result, _, _ = self.run_audit(Path(temporary))
        self.assertEqual(result["status"], "verified_exact_audio_lfs_identity")
        self.assertEqual(result["path_hash_size_match_count"], 2)
        self.assertEqual(result["audio_bytes"], 300)
        self.assertEqual(result["right_prior_disjoint_additive_hours"], 0.0)
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_changed_audio_hash_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _, left, right = self.run_audit(root)
            value = json.loads(right.read_text(encoding="utf-8"))
            value["audio_files"][0]["lfs_sha256"] = "c" * 64
            right.write_text(json.dumps(value), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "not exact path/hash/size"):
                audit_script.audit(
                    left,
                    right,
                    left_repo_id="owner/left",
                    left_revision="1" * 40,
                    right_repo_id="owner/right",
                    right_revision="2" * 40,
                    expected_audio_files=2,
                    output=root / "output.json",
                )

    def test_missing_lfs_hash_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            left = self.inventory(root / "left.json", "owner/left", "1" * 40)
            right = self.inventory(root / "right.json", "owner/right", "2" * 40)
            value = json.loads(right.read_text(encoding="utf-8"))
            value["audio_files"][1]["lfs_sha256"] = None
            right.write_text(json.dumps(value), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "lacks a valid LFS SHA-256"):
                audit_script.audit(
                    left,
                    right,
                    left_repo_id="owner/left",
                    left_revision="1" * 40,
                    right_repo_id="owner/right",
                    right_revision="2" * 40,
                    expected_audio_files=2,
                    output=root / "output.json",
                )

    def test_revision_change_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            left = self.inventory(root / "left.json", "owner/left", "1" * 40)
            right = self.inventory(root / "right.json", "owner/right", "2" * 40)
            with self.assertRaisesRegex(ValueError, "unexpected revision"):
                audit_script.audit(
                    left,
                    right,
                    left_repo_id="owner/left",
                    left_revision="1" * 40,
                    right_repo_id="owner/right",
                    right_revision="3" * 40,
                    expected_audio_files=2,
                    output=root / "output.json",
                )


if __name__ == "__main__":
    unittest.main()
