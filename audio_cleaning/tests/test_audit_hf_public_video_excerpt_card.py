from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_hf_public_video_excerpt_card.py"
SPEC = importlib.util.spec_from_file_location("audit_hf_public_video_excerpt_card", SCRIPT)
auditor = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(auditor)


class PublicVideoExcerptCardAuditTests(unittest.TestCase):
    @staticmethod
    def write_json(path: Path, value: dict) -> Path:
        path.write_text(json.dumps(value), encoding="utf-8")
        return path

    def inputs(self, root: Path) -> dict:
        repo_id = "owner/repo"
        revision = "a" * 40
        discovery = root / "discovery.jsonl"
        discovery.write_text(
            json.dumps(
                {
                    "repo_id": repo_id,
                    "revision": revision,
                    "declared_license": "cc-by-nc-4.0",
                    "repository_files": 10,
                    "repository_bytes": 1000,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        card = root / "README.md"
        card.write_text(
            "---\nlicense: cc-by-nc-4.0\n---\n"
            "Total clips | 20,805\n"
            "Total duration | 58.42 hours\n"
            "Source channels | 20 YouTube channels, 161 videos\n"
            "publicly available STEM and CS lecture videos on YouTube\n"
            "Per-clip video_id, start_ms, and end_ms are included.\n"
            "in the spirit of research fair use\n"
            "Users are responsible for verifying compliance with the terms of service "
            "of the original channels\n",
            encoding="utf-8",
        )
        inventory = self.write_json(
            root / "inventory.json",
            {
                "status": "verified",
                "repo_id": repo_id,
                "requested_revision": revision,
                "resolved_revision": revision,
                "payload_retrieval_status": "not_retrieved",
                "license_tags": ["cc-by-nc-4.0"],
                "repository_files": 10,
                "repository_bytes": 1000,
                "support_files": [
                    {
                        "path": "README.md",
                        "size": card.stat().st_size,
                        "blob_id": auditor.git_blob_sha1(card),
                    }
                ],
            },
        )
        retrieval = self.write_json(
            root / "retrieval.json",
            {
                "status": "verified_revision_bound_retrieval",
                "repo_id": repo_id,
                "revision": revision,
                "source_path": "README.md",
                "credential_mode": "public_unauthenticated",
                "credential_value_recorded": False,
                "bytes": card.stat().st_size,
                "sha256": auditor.sha256_file(card),
                "response_headers": {"x_repo_commit": revision},
            },
        )
        return {
            "discovery_path": discovery,
            "inventory_path": inventory,
            "retrieval_summary_path": retrieval,
            "source_card_path": card,
            "repo_id": repo_id,
            "revision": revision,
            "expected_license": "cc-by-nc-4.0",
            "declared_rows": 20805,
            "declared_hours": 58.42,
            "declared_channels": 20,
            "declared_videos": 161,
            "required_card_text": [
                "publicly available STEM and CS lecture videos on YouTube",
                "research fair use",
                "Users are responsible for verifying compliance",
            ],
            "output": root / "audit.json",
        }

    @staticmethod
    def refresh_card_binding(inputs: dict) -> None:
        card = inputs["source_card_path"]
        inventory = json.loads(inputs["inventory_path"].read_text(encoding="utf-8"))
        inventory["support_files"][0]["size"] = card.stat().st_size
        inventory["support_files"][0]["blob_id"] = auditor.git_blob_sha1(card)
        inputs["inventory_path"].write_text(json.dumps(inventory), encoding="utf-8")
        retrieval = json.loads(
            inputs["retrieval_summary_path"].read_text(encoding="utf-8")
        )
        retrieval["bytes"] = card.stat().st_size
        retrieval["sha256"] = auditor.sha256_file(card)
        inputs["retrieval_summary_path"].write_text(
            json.dumps(retrieval), encoding="utf-8"
        )

    def test_public_video_excerpts_remain_blocked_and_zero_hour(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            result = auditor.audit(**self.inputs(Path(temp_dir)))

        self.assertEqual(
            result["status"], "blocked_third_party_recording_rights_not_established"
        )
        self.assertEqual(result["source_card_declared_hours"], 58.42)
        self.assertEqual(result["channel_owner_permission_status"], "absent_from_card")
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_response_commit_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            inputs = self.inputs(Path(temp_dir))
            retrieval = json.loads(
                inputs["retrieval_summary_path"].read_text(encoding="utf-8")
            )
            retrieval["response_headers"]["x_repo_commit"] = "b" * 40
            self.write_json(inputs["retrieval_summary_path"], retrieval)
            with self.assertRaisesRegex(ValueError, "does not confirm"):
                auditor.audit(**inputs)

    def test_required_provenance_claim_is_enforced(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            inputs = self.inputs(Path(temp_dir))
            card = inputs["source_card_path"]
            card.write_text(
                card.read_text(encoding="utf-8").replace("research fair use", "research use"),
                encoding="utf-8",
            )
            self.refresh_card_binding(inputs)
            with self.assertRaisesRegex(ValueError, "missing required declarations"):
                auditor.audit(**inputs)

    def test_new_rights_evidence_requires_a_different_audit(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            inputs = self.inputs(Path(temp_dir))
            card = inputs["source_card_path"]
            card.write_text(
                card.read_text(encoding="utf-8") + "Written permission from each owner.\n",
                encoding="utf-8",
            )
            self.refresh_card_binding(inputs)
            with self.assertRaisesRegex(ValueError, "requiring a different audit"):
                auditor.audit(**inputs)

    def test_discovery_license_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            inputs = self.inputs(Path(temp_dir))
            row = json.loads(inputs["discovery_path"].read_text(encoding="utf-8"))
            row["declared_license"] = "cc-by-4.0"
            inputs["discovery_path"].write_text(json.dumps(row) + "\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "license mismatch"):
                auditor.audit(**inputs)

    def test_inventory_blob_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            inputs = self.inputs(Path(temp_dir))
            inventory = json.loads(inputs["inventory_path"].read_text(encoding="utf-8"))
            inventory["support_files"][0]["blob_id"] = "0" * 40
            self.write_json(inputs["inventory_path"], inventory)
            with self.assertRaisesRegex(ValueError, "inventory binding"):
                auditor.audit(**inputs)


if __name__ == "__main__":
    unittest.main()
