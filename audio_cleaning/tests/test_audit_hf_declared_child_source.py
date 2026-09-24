import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_hf_declared_child_source.py"
SPEC = importlib.util.spec_from_file_location("audit_hf_declared_child_source", SCRIPT)
auditor = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(auditor)


class DeclaredChildSourceAuditTests(unittest.TestCase):
    @staticmethod
    def write_json(path: Path, value: dict) -> Path:
        path.write_text(json.dumps(value), encoding="utf-8")
        return path

    def inputs(self, root: Path):
        child = "owner/child"
        child_revision = "a" * 40
        parent = "owner/parent"
        parent_revision = "b" * 40
        card = root / "README.md"
        card.write_text(
            "Source: owner/parent\nTotal samples: 10\nApprox. audio: 0.5 hours\n",
            encoding="utf-8",
        )
        card_blob = auditor.git_blob_sha1(card)
        card_sha = auditor.sha256_file(card)
        inventory = self.write_json(
            root / "inventory.json",
            {
                "status": "verified",
                "repo_id": child,
                "requested_revision": child_revision,
                "resolved_revision": child_revision,
                "payload_retrieval_status": "not_retrieved",
                "license_tags": ["cc-by-4.0"],
                "repository_files": 4,
                "repository_bytes": 100,
                "support_files": [
                    {
                        "path": "README.md",
                        "size": card.stat().st_size,
                        "blob_id": card_blob,
                    }
                ],
            },
        )
        manifest = root / "manifest.jsonl"
        manifest.write_text(
            json.dumps(
                {
                    "source_path": "README.md",
                    "status": "verified",
                    "expected_git_blob_sha1": card_blob,
                    "sha256": card_sha,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        retrieval = self.write_json(
            root / "retrieval.json",
            {
                "status": "verified",
                "repo_id": child,
                "revision": child_revision,
                "credential_mode": "public_unauthenticated",
                "credential_value_recorded": False,
                "inventory_sha256": auditor.sha256_file(inventory),
                "manifest_sha256": auditor.sha256_file(manifest),
                "files": 1,
            },
        )
        parent_audit = self.write_json(
            root / "parent-audit.json",
            {
                "status": "blocked_original_recording_provenance_missing",
                "repo_id": parent,
                "revision": parent_revision,
                "original_recording_source_status": "absent",
                "original_recording_rights_status": "absent",
                "payload_retrieval_status": "not_retrieved",
                "candidate_audio_hours": 0.0,
                "counted_hours": 0.0,
                "final_accepted_hours": 0.0,
            },
        )
        registry = self.write_json(
            root / "registry.json",
            {
                "status": "verified_revision_bound_zero_hour_registry",
                "candidate_audio_hours": 0.0,
                "counted_hours": 0.0,
                "final_accepted_hours": 0.0,
                "sources": [
                    {
                        "repo_id": parent,
                        "revision": parent_revision,
                        "rights_status": "unknown_do_not_train",
                        "decision_status": "verified_family_provenance_blocked",
                        "member_audit_sha256": auditor.sha256_file(parent_audit),
                    }
                ],
            },
        )
        return {
            "inventory_path": inventory,
            "retrieval_manifest_path": manifest,
            "retrieval_summary_path": retrieval,
            "source_card_path": card,
            "parent_registry_path": registry,
            "parent_audit_path": parent_audit,
            "repo_id": child,
            "revision": child_revision,
            "parent_repo_id": parent,
            "declared_rows": 10,
            "declared_hours": 0.5,
            "expected_license": "cc-by-4.0",
            "required_card_text": ["Total samples: 10", "Approx. audio: 0.5 hours"],
        }

    def test_declared_child_remains_blocked_and_zero_hour(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            result = auditor.audit(**self.inputs(Path(temp_dir)))

        self.assertEqual(
            result["status"], "blocked_declared_child_of_rights_unresolved_parent"
        )
        self.assertEqual(result["declared_parent_repo_id"], "owner/parent")
        self.assertEqual(result["parent_rights_status"], "unknown_do_not_train")
        self.assertEqual(result["prior_disjoint_status"], "not_established")
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_child_card_must_name_parent(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            inputs = self.inputs(Path(temp_dir))
            card = inputs["source_card_path"]
            card.write_text(
                "Source: other/parent\nTotal samples: 10\nApprox. audio: 0.5 hours\n",
                encoding="utf-8",
            )
            card_blob = auditor.git_blob_sha1(card)
            inventory = json.loads(inputs["inventory_path"].read_text(encoding="utf-8"))
            inventory["support_files"][0]["blob_id"] = card_blob
            self.write_json(inputs["inventory_path"], inventory)
            manifest_row = {
                "source_path": "README.md",
                "status": "verified",
                "expected_git_blob_sha1": card_blob,
                "sha256": auditor.sha256_file(card),
            }
            inputs["retrieval_manifest_path"].write_text(
                json.dumps(manifest_row) + "\n", encoding="utf-8"
            )
            retrieval = json.loads(
                inputs["retrieval_summary_path"].read_text(encoding="utf-8")
            )
            retrieval["inventory_sha256"] = auditor.sha256_file(
                inputs["inventory_path"]
            )
            retrieval["manifest_sha256"] = auditor.sha256_file(
                inputs["retrieval_manifest_path"]
            )
            self.write_json(inputs["retrieval_summary_path"], retrieval)
            with self.assertRaisesRegex(ValueError, "does not name"):
                auditor.audit(**inputs)

    def test_parent_registry_must_bind_parent_audit(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            inputs = self.inputs(Path(temp_dir))
            registry = json.loads(
                inputs["parent_registry_path"].read_text(encoding="utf-8")
            )
            registry["sources"][0]["member_audit_sha256"] = "0" * 64
            self.write_json(inputs["parent_registry_path"], registry)
            with self.assertRaisesRegex(ValueError, "does not bind"):
                auditor.audit(**inputs)

    def test_parent_rights_must_remain_fail_closed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            inputs = self.inputs(Path(temp_dir))
            registry = json.loads(
                inputs["parent_registry_path"].read_text(encoding="utf-8")
            )
            registry["sources"][0]["rights_status"] = "redistributable"
            self.write_json(inputs["parent_registry_path"], registry)
            with self.assertRaisesRegex(ValueError, "rights state"):
                auditor.audit(**inputs)

    def test_parent_audit_nonzero_hours_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            inputs = self.inputs(Path(temp_dir))
            parent_audit = json.loads(
                inputs["parent_audit_path"].read_text(encoding="utf-8")
            )
            parent_audit["counted_hours"] = 1.0
            self.write_json(inputs["parent_audit_path"], parent_audit)
            registry = json.loads(
                inputs["parent_registry_path"].read_text(encoding="utf-8")
            )
            registry["sources"][0]["member_audit_sha256"] = auditor.sha256_file(
                inputs["parent_audit_path"]
            )
            self.write_json(inputs["parent_registry_path"], registry)
            with self.assertRaisesRegex(ValueError, "must remain zero-hour"):
                auditor.audit(**inputs)


if __name__ == "__main__":
    unittest.main()
