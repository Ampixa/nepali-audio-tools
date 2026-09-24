from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "build_hf_audit_coverage_gap.py"
SPEC = importlib.util.spec_from_file_location("build_hf_audit_coverage_gap", SCRIPT)
coverage_script = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(coverage_script)


class HfAuditCoverageGapTests(unittest.TestCase):
    def write_inputs(self, root: Path) -> dict[str, Path]:
        discovery = root / "discovery.jsonl"
        discovery_rows = [
            {
                "repo_id": "owner/audited",
                "revision": "1" * 40,
                "repository_bytes": 100,
                "repository_files": 5,
                "declared_license": None,
                "rights_status": "unknown_do_not_train",
                "gated": "False",
                "private": False,
            },
            {
                "repo_id": "owner/triaged",
                "revision": "2" * 40,
                "repository_bytes": 200,
                "repository_files": 6,
                "declared_license": "mit",
                "rights_status": "license_declared_policy_review",
                "gated": "False",
                "private": False,
            },
            {
                "repo_id": "owner/policy",
                "revision": "3" * 40,
                "repository_bytes": 300,
                "repository_files": 7,
                "declared_license": None,
                "rights_status": "unknown_do_not_train",
                "gated": "False",
                "private": False,
            },
            {
                "repo_id": "owner/gap",
                "revision": "4" * 40,
                "repository_bytes": 400,
                "repository_files": 8,
                "declared_license": "cc-by-4.0",
                "rights_status": "license_declared_policy_review",
                "gated": "False",
                "private": False,
            },
        ]
        discovery.write_text(
            "".join(json.dumps(row) + "\n" for row in discovery_rows), encoding="utf-8"
        )

        registry = root / "registry.json"
        registry.write_text(
            json.dumps(
                {
                    "status": "verified_revision_bound_zero_hour_registry",
                    "source_count": 1,
                    "candidate_audio_hours": 0.0,
                    "counted_hours": 0.0,
                    "final_accepted_hours": 0.0,
                    "sources": [
                        {
                            "repo_id": "owner/audited",
                            "revision": "1" * 40,
                            "repository_bytes": 100,
                            "repository_files": 5,
                            "decision_status": "blocked",
                            "decision_artifact_sha256": "a" * 64,
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )

        triage = root / "triage.json"
        triage.write_text(
            json.dumps(
                {
                    "decisions": [
                        {
                            "repo_id": "owner/triaged",
                            "revision": "2" * 40,
                            "decision": "hold",
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )

        policy = root / "policy.json"
        policy.write_text(
            json.dumps(
                {
                    "sources": {
                        "policy_source": {
                            "source_url": (
                                "https://huggingface.co/datasets/owner/policy/tree/" + "3" * 40
                            ),
                            "rights_status": "unknown_do_not_train",
                            "license": None,
                        }
                    }
                }
            ),
            encoding="utf-8",
        )
        return {
            "discovery": discovery,
            "registry": registry,
            "triage": triage,
            "policy": policy,
        }

    def build(self, root: Path, inputs: dict[str, Path]):
        return coverage_script.build_report(
            [inputs["discovery"]],
            inputs["registry"],
            inputs["triage"],
            inputs["policy"],
            4,
            root / "output.json",
        )

    def test_states_and_unclassified_queue_are_reconciled(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = self.build(root, self.write_inputs(root))
        self.assertEqual(
            result["coverage_counts"],
            {
                "authoritative_registry": 1,
                "policy_governed_not_registry": 1,
                "triage_decision_not_registry": 1,
                "unclassified_not_registry": 1,
            },
        )
        self.assertEqual(result["unclassified_source_count"], 1)
        self.assertEqual(result["unclassified_queue"][0]["repo_id"], "owner/gap")
        self.assertEqual(result["unclassified_queue"][0]["audit_priority_tier"], 1)
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_registry_inventory_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            registry = json.loads(inputs["registry"].read_text(encoding="utf-8"))
            registry["sources"][0]["repository_files"] = 4
            inputs["registry"].write_text(json.dumps(registry), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "registry repository_files"):
                self.build(root, inputs)

    def test_zero_unclassified_queue_retains_typed_zero_count(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            triage = json.loads(inputs["triage"].read_text(encoding="utf-8"))
            triage["decisions"].append(
                {
                    "repo_id": "owner/gap",
                    "revision": "4" * 40,
                    "decision": "hold",
                }
            )
            inputs["triage"].write_text(json.dumps(triage), encoding="utf-8")
            result = self.build(root, inputs)
        self.assertEqual(result["coverage_counts"]["unclassified_not_registry"], 0)
        self.assertEqual(result["unclassified_source_count"], 0)
        self.assertEqual(result["unclassified_repository_bytes"], 0)
        self.assertEqual(result["unclassified_queue"], [])

    def test_triage_revision_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            triage = json.loads(inputs["triage"].read_text(encoding="utf-8"))
            triage["decisions"][0]["revision"] = "5" * 40
            inputs["triage"].write_text(json.dumps(triage), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "triage revision"):
                self.build(root, inputs)

    def test_expected_discovery_count_is_enforced(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            with self.assertRaisesRegex(ValueError, "discovery count mismatch"):
                coverage_script.build_report(
                    [inputs["discovery"]],
                    inputs["registry"],
                    inputs["triage"],
                    inputs["policy"],
                    5,
                    root / "output.json",
                )


if __name__ == "__main__":
    unittest.main()
