from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_hf_missing_or_empty_source_card.py"
SPEC = importlib.util.spec_from_file_location("audit_hf_missing_or_empty_source_card", SCRIPT)
auditor = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(auditor)


class MissingOrEmptySourceCardAuditorTests(unittest.TestCase):
    def write_json(self, path: Path, value: dict) -> Path:
        path.write_text(json.dumps(value, sort_keys=True) + "\n", encoding="utf-8")
        return path

    def inventory(self, root: Path, card_state: str) -> tuple[Path, str, str]:
        repo_id = "owner/source"
        revision = "a" * 40
        support_files = []
        problems = ["readme_missing_or_duplicated"]
        if card_state == "empty":
            card = root / "README.md"
            card.write_bytes(b"")
            support_files = [
                {"path": "README.md", "size": 0, "blob_id": auditor.git_blob_sha1(card)}
            ]
            problems = ["file_metadata_incomplete"]
        path = self.write_json(
            root / "inventory.json",
            {
                "status": "blocked",
                "problems": problems,
                "repo_id": repo_id,
                "requested_revision": revision,
                "resolved_revision": revision,
                "credential_mode": "cached_token",
                "credential_value_recorded": False,
                "license_tags": [],
                "audio_file_count": 0,
                "audio_files": [],
                "payload_retrieval_status": "not_retrieved",
                "repository_files": 2,
                "repository_bytes": 100,
                "support_files": support_files,
            },
        )
        return path, repo_id, revision

    def empty_retrieval(self, root: Path, inventory: Path, repo_id: str, revision: str):
        card = root / "README.md"
        blob = auditor.git_blob_sha1(card)
        manifest = root / "manifest.jsonl"
        manifest.write_text(
            json.dumps(
                {
                    "source_path": "README.md",
                    "status": "verified",
                    "sha256": auditor.sha256_file(card),
                    "expected_git_blob_sha1": blob,
                    "credential_mode": "cached_token",
                    "credential_value_recorded": False,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        summary = self.write_json(
            root / "summary.json",
            {
                "status": "verified",
                "repo_id": repo_id,
                "revision": revision,
                "credential_mode": "cached_token",
                "credential_value_recorded": False,
                "inventory_sha256": auditor.sha256_file(inventory),
                "manifest_sha256": auditor.sha256_file(manifest),
                "inventory_problems": ["file_metadata_incomplete"],
                "allowed_inventory_problems": ["file_metadata_incomplete"],
                "selected_source_paths": ["README.md"],
                "files": 1,
            },
        )
        return manifest, summary, card

    def test_missing_card_is_held_at_zero_hours(self):
        with tempfile.TemporaryDirectory() as temporary:
            inventory, repo_id, revision = self.inventory(Path(temporary), "missing")
            report = auditor.audit(
                inventory,
                repo_id,
                revision,
                "missing",
                "cached_token",
                ["readme_missing_or_duplicated"],
            )
        self.assertEqual(report["source_card_state"], "missing")
        self.assertEqual(report["counted_hours"], 0.0)

    def test_empty_card_retrieval_is_bound(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inventory, repo_id, revision = self.inventory(root, "empty")
            retrieval = self.empty_retrieval(root, inventory, repo_id, revision)
            report = auditor.audit(
                inventory,
                repo_id,
                revision,
                "empty",
                "cached_token",
                ["file_metadata_incomplete"],
                *retrieval,
            )
        self.assertEqual(report["source_card_state"], "empty")
        self.assertIsNotNone(report["source_card_evidence"])

    def test_unexpected_inventory_problem_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            inventory, repo_id, revision = self.inventory(Path(temporary), "missing")
            with self.assertRaisesRegex(ValueError, "problems mismatch"):
                auditor.audit(
                    inventory,
                    repo_id,
                    revision,
                    "missing",
                    "cached_token",
                    ["different_problem"],
                )

    def test_missing_card_rejects_retrieval_inputs(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inventory, repo_id, revision = self.inventory(root, "missing")
            dummy = root / "dummy"
            dummy.write_text("x", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "cannot accept retrieval"):
                auditor.audit(
                    inventory,
                    repo_id,
                    revision,
                    "missing",
                    "cached_token",
                    ["readme_missing_or_duplicated"],
                    dummy,
                )


if __name__ == "__main__":
    unittest.main()
