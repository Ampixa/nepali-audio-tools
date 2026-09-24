from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "build_hf_authoritative_audit_registry.py"
SPEC = importlib.util.spec_from_file_location("build_hf_authoritative_audit_registry", SCRIPT)
registry_script = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(registry_script)


class HfAuthoritativeAuditRegistryTests(unittest.TestCase):
    def discovery(self, root: Path) -> Path:
        path = root / "discovery.jsonl"
        rows = [
            {
                "repo_id": "owner/one",
                "revision": "1" * 40,
                "repository_bytes": 100,
                "repository_files": 5,
                "declared_license": None,
                "rights_status": "unknown_do_not_train",
                "gated": "False",
                "private": False,
                "source_url": "https://example.test/one",
            },
            {
                "repo_id": "owner/two",
                "revision": "2" * 40,
                "repository_bytes": 200,
                "repository_files": 6,
                "declared_license": "cc-by-4.0",
                "rights_status": "license_declared_policy_review",
                "gated": "False",
                "private": False,
                "source_url": "https://example.test/two",
            },
        ]
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        return path

    def single_audit(self, root: Path) -> Path:
        path = root / "single.json"
        path.write_text(
            json.dumps(
                {
                    "status": "blocked_provenance",
                    "repo_id": "owner/one",
                    "revision": "1" * 40,
                    "repository_bytes": 100,
                    "repository_files": 5,
                    "counted_hours": 0.0,
                    "final_accepted_hours": 0.0,
                }
            ),
            encoding="utf-8",
        )
        return path

    def family_audit(self, root: Path) -> Path:
        path = root / "family.json"
        path.write_text(
            json.dumps(
                {
                    "status": "verified_family_provenance_blocked",
                    "counted_hours": 0.0,
                    "final_accepted_hours": 0.0,
                    "members": [
                        {
                            "repo_id": "owner/two",
                            "revision": "2" * 40,
                            "repository_bytes": 200,
                            "repository_files": 6,
                            "audit_sha256": "a" * 64,
                            "inventory_sha256": "b" * 64,
                            "source_card_sha256": "c" * 64,
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        return path

    def audit_manifest(self, root: Path, audits: list[Path]) -> Path:
        path = root / "audit_manifest.json"
        sources = [
            source
            for audit in audits
            for source in registry_script.expand_audit(audit)
        ]
        path.write_text(
            json.dumps(
                {
                    "status": registry_script.AUDIT_MANIFEST_STATUS,
                    "source_count": len(sources),
                    "audit_artifact_count": len(audits),
                    "audits": [
                        {
                            "path": str(audit.resolve()),
                            "sha256": registry_script.sha256_file(audit),
                        }
                        for audit in audits
                    ],
                    "sources": sources,
                }
            ),
            encoding="utf-8",
        )
        return path

    def test_single_and_family_audits_form_revision_bound_registry(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = registry_script.build_registry(
                [self.discovery(root)],
                [self.single_audit(root), self.family_audit(root)],
                2,
                root / "output.json",
            )
        self.assertEqual(result["status"], "verified_revision_bound_zero_hour_registry")
        self.assertEqual(result["source_count"], 2)
        self.assertEqual(result["cataloged_repository_bytes"], 300)
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_revision_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            audit = self.single_audit(root)
            value = json.loads(audit.read_text(encoding="utf-8"))
            value["revision"] = "3" * 40
            audit.write_text(json.dumps(value), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "revision does not match discovery"):
                registry_script.build_registry(
                    [self.discovery(root)],
                    [audit, self.family_audit(root)],
                    2,
                    root / "output.json",
                )

    def test_repository_file_count_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            audit = self.single_audit(root)
            value = json.loads(audit.read_text(encoding="utf-8"))
            value["repository_files"] = 4
            audit.write_text(json.dumps(value), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "files do not match discovery"):
                registry_script.build_registry(
                    [self.discovery(root)],
                    [audit, self.family_audit(root)],
                    2,
                    root / "output.json",
                )

    def test_duplicate_audited_repository_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            audit = self.single_audit(root)
            with self.assertRaisesRegex(ValueError, "duplicate audited repository"):
                registry_script.build_registry(
                    [self.discovery(root)],
                    [audit, audit],
                    2,
                    root / "output.json",
                )

    def test_nonzero_audit_hours_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            audit = self.single_audit(root)
            value = json.loads(audit.read_text(encoding="utf-8"))
            value["counted_hours"] = 1.0
            audit.write_text(json.dumps(value), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "counted_hours is not zero"):
                registry_script.build_registry(
                    [self.discovery(root)],
                    [audit, self.family_audit(root)],
                    2,
                    root / "output.json",
                )

    def test_generic_decision_status_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            audit = self.single_audit(root)
            value = json.loads(audit.read_text(encoding="utf-8"))
            value["status"] = "blocked"
            audit.write_text(json.dumps(value), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "status is not source-specific"):
                registry_script.build_registry(
                    [self.discovery(root)],
                    [audit],
                    1,
                    root / "output.json",
                )

    def test_hash_checked_audit_manifest_builds_registry(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            audits = [self.single_audit(root), self.family_audit(root)]
            manifest = self.audit_manifest(root, audits)
            result = registry_script.build_registry(
                [self.discovery(root)],
                [],
                2,
                root / "output.json",
                [manifest],
            )
        self.assertEqual(result["source_count"], 2)
        self.assertEqual(result["audit_manifest_sources"][0]["source_count"], 2)

    def test_audit_manifest_hash_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            audit = self.single_audit(root)
            manifest = self.audit_manifest(root, [audit])
            value = json.loads(manifest.read_text(encoding="utf-8"))
            value["audits"][0]["sha256"] = "0" * 64
            manifest.write_text(json.dumps(value), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                registry_script.build_registry(
                    [self.discovery(root)],
                    [],
                    1,
                    root / "output.json",
                    [manifest],
                )

    def test_audit_manifest_source_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            audits = [self.single_audit(root), self.family_audit(root)]
            manifest = self.audit_manifest(root, audits)
            value = json.loads(manifest.read_text(encoding="utf-8"))
            value["sources"][0]["decision_status"] = "blocked_other_reason"
            manifest.write_text(json.dumps(value), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "source does not match artifact"):
                registry_script.build_registry(
                    [self.discovery(root)],
                    [],
                    2,
                    root / "output.json",
                    [manifest],
                )


if __name__ == "__main__":
    unittest.main()
