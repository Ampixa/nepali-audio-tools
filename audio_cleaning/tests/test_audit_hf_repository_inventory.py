from __future__ import annotations

import importlib.util
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_hf_repository_inventory.py"
SPEC = importlib.util.spec_from_file_location("audit_hf_repository_inventory", SCRIPT)
audit_script = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(audit_script)


class HfRepositoryInventoryTests(unittest.TestCase):
    def info(self, *, sha: str = "rev") -> SimpleNamespace:
        return SimpleNamespace(
            sha=sha,
            last_modified=datetime(2026, 7, 15, tzinfo=timezone.utc),
            private=False,
            gated="auto",
            tags=["license:cc-by-4.0"],
            siblings=[
                SimpleNamespace(
                    rfilename="README.md",
                    size=10,
                    blob_id="readme",
                    lfs=None,
                ),
                SimpleNamespace(
                    rfilename="sample.wav",
                    size=100,
                    blob_id="wav",
                    lfs={"sha256": "a" * 64},
                ),
            ],
        )

    def test_verified_inventory_separates_audio_and_support(self):
        result = audit_script.audit_inventory(
            self.info(), "owner/repo", "rev", "cc-by-4.0", 2, 1, "cached_token", 1
        )
        self.assertEqual(result["status"], "verified")
        self.assertEqual(result["audio_file_count"], 1)
        self.assertEqual(result["audio_bytes"], 100)
        self.assertEqual(result["support_files"][0]["path"], "README.md")
        self.assertEqual(result["payload_retrieval_status"], "not_retrieved")
        self.assertFalse(result["credential_value_recorded"])
        self.assertEqual(result["counted_hours"], 0.0)

    def test_mismatch_blocks_inventory(self):
        result = audit_script.audit_inventory(
            self.info(sha="other"),
            "owner/repo",
            "rev",
            "cc-by-4.0",
            3,
            2,
            "cached_token",
            1,
        )
        self.assertEqual(result["status"], "blocked")
        self.assertIn("resolved_revision_mismatch", result["problems"])
        self.assertIn("repository_file_count_mismatch", result["problems"])
        self.assertIn("audio_file_count_mismatch", result["problems"])

    def test_expected_missing_license_is_verified_but_noncounting(self):
        info = self.info()
        info.tags = []
        result = audit_script.audit_inventory(
            info, "owner/repo", "rev", None, 2, 1, "cached_token", 1
        )
        self.assertEqual(result["status"], "verified")
        self.assertEqual(result["license_expectation"], "missing")
        self.assertEqual(result["license_tags"], [])
        self.assertEqual(result["counted_hours"], 0.0)


if __name__ == "__main__":
    unittest.main()
