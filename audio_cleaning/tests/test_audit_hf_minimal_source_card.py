from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_hf_minimal_source_card.py"
SPEC = importlib.util.spec_from_file_location("audit_hf_minimal_source_card", SCRIPT)
auditor = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(auditor)


class MinimalSourceCardAuditorTests(unittest.TestCase):
    def write_json(self, path: Path, value: dict) -> Path:
        path.write_text(json.dumps(value, sort_keys=True) + "\n", encoding="utf-8")
        return path

    def fixture(self, root: Path) -> tuple:
        repo_id = "owner/minimal"
        revision = "b" * 40
        card = root / "README.md"
        card.write_text(
            "---\ndataset_info:\n  splits:\n  - name: train\n    num_examples: 10\n---\n",
            encoding="utf-8",
        )
        card_sha = hashlib.sha256(card.read_bytes()).hexdigest()
        card_blob = auditor.git_blob_sha1(card)
        inventory = self.write_json(
            root / "inventory.json",
            {
                "status": "verified",
                "repo_id": repo_id,
                "requested_revision": revision,
                "resolved_revision": revision,
                "payload_retrieval_status": "not_retrieved",
                "credential_mode": "public_unauthenticated",
                "credential_value_recorded": False,
                "license_tags": [],
                "repository_files": 2,
                "repository_bytes": 1000,
                "support_files": [
                    {
                        "path": "README.md",
                        "size": card.stat().st_size,
                        "blob_id": card_blob,
                    }
                ],
            },
        )
        retrieval_manifest = root / "retrieval.jsonl"
        retrieval_manifest.write_text(
            json.dumps(
                {
                    "source_path": "README.md",
                    "status": "verified",
                    "sha256": card_sha,
                    "expected_git_blob_sha1": card_blob,
                    "credential_mode": "public_unauthenticated",
                    "credential_value_recorded": False,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        retrieval_summary = self.write_json(
            root / "retrieval_summary.json",
            {
                "status": "verified",
                "repo_id": repo_id,
                "revision": revision,
                "credential_mode": "public_unauthenticated",
                "credential_value_recorded": False,
                "inventory_sha256": hashlib.sha256(inventory.read_bytes()).hexdigest(),
                "manifest_sha256": hashlib.sha256(
                    retrieval_manifest.read_bytes()
                ).hexdigest(),
                "files": 1,
            },
        )
        return inventory, retrieval_manifest, retrieval_summary, card, repo_id, revision, 10

    def test_minimal_card_is_blocked_without_inferring_upstream(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            report = auditor.audit(*self.fixture(Path(temp_dir)))
        self.assertEqual(report["status"], "blocked_original_recording_provenance_missing")
        self.assertEqual(report["source_card_declared_rows"], 10)
        self.assertEqual(report["upstream_overlap_status"], "unknown_not_inferred_from_row_count")
        self.assertEqual(report["counted_hours"], 0.0)

    def test_nonempty_body_fails_minimal_card_contract(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            fixture = self.fixture(Path(temp_dir))
            fixture[3].write_text(fixture[3].read_text(encoding="utf-8") + "source\n")
            with self.assertRaisesRegex(ValueError, "byte size|Git blob|SHA-256"):
                auditor.audit(*fixture)

    def test_declared_row_mismatch_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            fixture = list(self.fixture(Path(temp_dir)))
            fixture[-1] = 11
            with self.assertRaisesRegex(ValueError, "row count mismatch"):
                auditor.audit(*fixture)

    def test_license_tag_fails_minimal_card_contract(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            fixture = self.fixture(Path(temp_dir))
            inventory = fixture[0]
            value = json.loads(inventory.read_text(encoding="utf-8"))
            value["license_tags"] = ["cc-by-4.0"]
            inventory.write_text(json.dumps(value), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "license tags"):
                auditor.audit(*fixture)

    def test_cached_credential_contract_is_explicit(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            fixture = self.fixture(Path(temp_dir))
            for path in (fixture[0], fixture[1], fixture[2]):
                if path.suffix == ".jsonl":
                    value = json.loads(path.read_text(encoding="utf-8"))
                    value["credential_mode"] = "cached_token"
                    path.write_text(json.dumps(value) + "\n", encoding="utf-8")
                else:
                    value = json.loads(path.read_text(encoding="utf-8"))
                    value["credential_mode"] = "cached_token"
                    path.write_text(json.dumps(value) + "\n", encoding="utf-8")
            summary = json.loads(fixture[2].read_text(encoding="utf-8"))
            summary["inventory_sha256"] = auditor.sha256_file(fixture[0])
            summary["manifest_sha256"] = auditor.sha256_file(fixture[1])
            fixture[2].write_text(json.dumps(summary) + "\n", encoding="utf-8")
            report = auditor.audit(*fixture, credential_mode="cached_token")
        self.assertEqual(report["credential_mode"], "cached_token")

    def test_credential_mode_mismatch_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            fixture = self.fixture(Path(temp_dir))
            with self.assertRaisesRegex(ValueError, "credential contract"):
                auditor.audit(*fixture, credential_mode="cached_token")


if __name__ == "__main__":
    unittest.main()
