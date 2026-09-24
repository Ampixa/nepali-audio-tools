from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = (
    Path(__file__).parents[1]
    / "scripts"
    / "audit_hf_discovery_drift_resolution.py"
)
SPEC = importlib.util.spec_from_file_location(
    "audit_hf_discovery_drift_resolution", SCRIPT
)
auditor = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(auditor)


class HfDiscoveryDriftResolutionTests(unittest.TestCase):
    def write_json(self, path: Path, value: dict) -> Path:
        path.write_text(json.dumps(value, sort_keys=True) + "\n", encoding="utf-8")
        return path

    def fixture(self, root: Path) -> tuple[Path, Path, Path]:
        discovery = root / "current.jsonl"
        discovery.write_text("{}\n", encoding="utf-8")
        discovery_binding = {
            "path": str(discovery.resolve()),
            "sha256": auditor.sha256_file(discovery),
        }
        changed = [
            {
                "repo_id": "owner/revised",
                "changes": {
                    "revision": {"before": "1" * 40, "after": "2" * 40},
                    "repository_bytes": {"before": 100, "after": 200},
                },
            },
            {
                "repo_id": "owner/gated",
                "changes": {"gated": {"before": "False", "after": "manual"}},
            },
        ]
        drift = self.write_json(
            root / "drift.json",
            {
                "status": "drift_detected_requires_authoritative_reaudit",
                "safe_next_action": "reaudit_changed_repositories_before_registry_refresh",
                "repository_set_unchanged": True,
                "new_repository_count": 0,
                "missing_repository_count": 0,
                "changed_repository_count": 2,
                "changed_repositories": changed,
                "current_source_count": 2,
                "inputs": {"current_discovery": discovery_binding},
                "candidate_audio_hours": 0.0,
                "counted_hours": 0.0,
                "final_accepted_hours": 0.0,
            },
        )
        coverage = self.write_json(
            root / "coverage.json",
            {
                "status": "verified_revision_bound_coverage_gap",
                "inputs": {"discovery": [discovery_binding]},
                "unclassified_source_count": 0,
                "candidate_audio_hours": 0.0,
                "counted_hours": 0.0,
                "final_accepted_hours": 0.0,
                "sources": [
                    {
                        "repo_id": "owner/revised",
                        "revision": "2" * 40,
                        "repository_bytes": 200,
                        "repository_files": 2,
                        "gated": "False",
                        "coverage_state": "triage_decision_not_registry",
                        "triage_decision": "exclude_no_audio",
                        "candidate_audio_hours": 0.0,
                        "counted_hours": 0.0,
                        "final_accepted_hours": 0.0,
                    },
                    {
                        "repo_id": "owner/gated",
                        "revision": "3" * 40,
                        "repository_bytes": 300,
                        "repository_files": 3,
                        "gated": "manual",
                        "coverage_state": "triage_decision_not_registry",
                        "triage_decision": "hold",
                        "candidate_audio_hours": 0.0,
                        "counted_hours": 0.0,
                        "final_accepted_hours": 0.0,
                    },
                ],
            },
        )
        reaudit = self.write_json(
            root / "reaudit.json",
            {
                "status": "verified_small_tabular_artifact_no_audio_excluded",
                "repo_id": "owner/revised",
                "revision": "2" * 40,
                "repository_bytes": 200,
                "repository_files": 2,
                "candidate_audio_hours": 0.0,
                "counted_hours": 0.0,
                "final_accepted_hours": 0.0,
            },
        )
        return drift, coverage, reaudit

    def test_revision_and_access_drift_are_resolved(self):
        with tempfile.TemporaryDirectory() as temporary:
            drift, coverage, reaudit = self.fixture(Path(temporary))
            result = auditor.build_resolution(
                drift,
                coverage,
                [reaudit],
            )
        self.assertEqual(
            result["status"], "verified_authoritative_hf_drift_resolved_zero_hour"
        )
        self.assertEqual(result["resolved_repository_count"], 2)
        self.assertEqual(result["exact_revision_reaudit_count"], 1)
        self.assertEqual(result["unchanged_revision_access_reclassification_count"], 1)
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_missing_revision_reaudit_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            drift, coverage, _ = self.fixture(Path(temporary))
            with self.assertRaisesRegex(ValueError, "re-audit is missing"):
                auditor.build_resolution(drift, coverage, [])

    def test_nonzero_reaudit_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            drift, coverage, reaudit = self.fixture(Path(temporary))
            value = json.loads(reaudit.read_text(encoding="utf-8"))
            value["counted_hours"] = 1.0
            self.write_json(reaudit, value)
            with self.assertRaisesRegex(ValueError, "counted_hours is not zero"):
                auditor.build_resolution(drift, coverage, [reaudit])

    def test_missing_zero_hour_field_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            drift, coverage, reaudit = self.fixture(Path(temporary))
            value = json.loads(reaudit.read_text(encoding="utf-8"))
            del value["final_accepted_hours"]
            self.write_json(reaudit, value)
            with self.assertRaisesRegex(ValueError, "final_accepted_hours is missing"):
                auditor.build_resolution(drift, coverage, [reaudit])

    def test_stale_coverage_discovery_binding_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            drift, coverage, reaudit = self.fixture(Path(temporary))
            value = json.loads(coverage.read_text(encoding="utf-8"))
            value["inputs"]["discovery"][0]["sha256"] = "0" * 64
            self.write_json(coverage, value)
            with self.assertRaisesRegex(ValueError, "not bound"):
                auditor.build_resolution(drift, coverage, [reaudit])

    def test_changed_repository_cannot_remain_unclassified(self):
        with tempfile.TemporaryDirectory() as temporary:
            drift, coverage, reaudit = self.fixture(Path(temporary))
            value = json.loads(coverage.read_text(encoding="utf-8"))
            value["sources"][0]["coverage_state"] = "unclassified_not_registry"
            self.write_json(coverage, value)
            with self.assertRaisesRegex(ValueError, "remains unclassified"):
                auditor.build_resolution(drift, coverage, [reaudit])


if __name__ == "__main__":
    unittest.main()
