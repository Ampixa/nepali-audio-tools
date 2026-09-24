from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_hf_declared_derivative_card.py"
SPEC = importlib.util.spec_from_file_location("audit_hf_declared_derivative_card", SCRIPT)
auditor = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(auditor)


class DeclaredDerivativeCardAuditorTests(unittest.TestCase):
    def write_json(self, path: Path, value: dict) -> Path:
        path.write_text(json.dumps(value, sort_keys=True) + "\n", encoding="utf-8")
        return path

    def fixture(self, root: Path) -> tuple:
        repo_id = "owner/derivative"
        revision = "a" * 40
        card = root / "README.md"
        card.write_text("canonical source\n100 rows\n16 kHz\n", encoding="utf-8")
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
        canonical = self.write_json(
            root / "canonical.json",
            {
                "rows": [
                    {
                        "manifest_rows": 100,
                        "duration_hours": 1.25,
                    }
                ]
            },
        )
        overlap = self.write_json(
            root / "overlap.json",
            {
                "status": "complete",
                "source_rows": 100,
                "source_overlap_rows": 100,
                "source_nonoverlap_rows": 0,
            },
        )
        return (
            inventory,
            retrieval_manifest,
            retrieval_summary,
            card,
            canonical,
            overlap,
            repo_id,
            revision,
            "canonical",
            100,
            16000,
            ["canonical source", "100 rows", "16 kHz"],
        )

    def test_fully_overlapped_declared_derivative_counts_zero(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            report = auditor.audit(*self.fixture(Path(temp_dir)))
        self.assertEqual(report["status"], "verified_derivative_nonadditive")
        self.assertEqual(report["canonical_prior_disjoint_rows"], 0)
        self.assertEqual(report["prior_disjoint_additive_hours"], 0.0)
        self.assertEqual(report["payload_identity_status"], "not_compared_and_not_required_for_fail_closed_exclusion")

    def test_partial_overlap_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            fixture = list(self.fixture(Path(temp_dir)))
            overlap = fixture[5]
            value = json.loads(overlap.read_text(encoding="utf-8"))
            value["source_overlap_rows"] = 99
            overlap.write_text(json.dumps(value), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "not fully overlapped"):
                auditor.audit(*fixture)

    def test_card_hash_mismatch_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            fixture = self.fixture(Path(temp_dir))
            fixture[3].write_text("changed\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "byte size|Git blob|SHA-256"):
                auditor.audit(*fixture)

    def test_missing_derivative_declaration_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            fixture = list(self.fixture(Path(temp_dir)))
            fixture[-1] = ["not in card"]
            with self.assertRaisesRegex(ValueError, "missing required declarations"):
                auditor.audit(*fixture)

    def test_existing_v6_source_queue_can_close_additive_opportunity(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            fixture = list(self.fixture(root))
            fixture[5] = None
            queue = self.write_json(
                root / "queue.json",
                {
                    "counted_additive_hours": 0.0,
                    "sources": [
                        {
                            "source_id": "canonical",
                            "queue_status": "existing_v6_nonadditive",
                            "candidate_hours": 1.25,
                            "prior_disjoint_additive_hours": 0.0,
                        }
                    ],
                },
            )
            report = auditor.audit(
                *fixture,
                canonical_source_queue_path=queue,
                canonical_queue_source_id="canonical",
            )
        self.assertEqual(
            report["canonical_prior_evidence_status"],
            "canonical_source_present_in_frozen_v6",
        )
        self.assertEqual(report["prior_disjoint_additive_hours"], 0.0)

    def test_expansion_arithmetic_must_match(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            fixture = self.fixture(Path(temp_dir))
            with self.assertRaisesRegex(ValueError, "expansion factor"):
                auditor.audit(
                    *fixture,
                    expected_derivative_rows=150,
                    expected_source_expansion_factor=2,
                )


if __name__ == "__main__":
    unittest.main()
