from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = (
    Path(__file__).parents[1]
    / "scripts"
    / "audit_hf_discovery_revision_drift.py"
)
SPEC = importlib.util.spec_from_file_location(
    "audit_hf_discovery_revision_drift", SCRIPT
)
drift_audit = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(drift_audit)


class HfDiscoveryRevisionDriftTests(unittest.TestCase):
    def write_json(self, path: Path, value: dict) -> Path:
        path.write_text(json.dumps(value), encoding="utf-8")
        return path

    def write_jsonl(self, path: Path, rows: list[dict]) -> Path:
        path.write_text(
            "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8"
        )
        return path

    def inputs(self, root: Path) -> dict[str, Path]:
        rows = [
            {
                "repo_id": "owner/one",
                "revision": "1" * 40,
                "repository_bytes": 100,
                "repository_files": 2,
                "declared_license": None,
                "rights_status": "unknown_do_not_train",
                "gated": "False",
                "private": False,
                "source_url": "https://huggingface.co/datasets/owner/one",
                "counted_hours": 0.0,
            },
            {
                "repo_id": "owner/two",
                "revision": "2" * 40,
                "repository_bytes": 200,
                "repository_files": 3,
                "declared_license": "mit",
                "rights_status": "license_declared_policy_review",
                "gated": "auto",
                "private": False,
                "source_url": "https://huggingface.co/datasets/owner/two",
                "counted_hours": 0.0,
            },
        ]
        baseline = self.write_jsonl(root / "baseline.jsonl", rows)
        current = self.write_jsonl(root / "current.jsonl", rows)
        summary = self.write_json(
            root / "current.summary.json",
            {
                "status": "complete",
                "errors": [],
                "sources": 2,
                "output": str(current.resolve()),
                "queries": ["Nepali speech", "Nepali TTS"],
                "per_query": 20,
                "counted_hours": 0.0,
            },
        )
        coverage = self.write_json(
            root / "coverage.json",
            {
                "status": "verified_revision_bound_coverage_gap",
                "candidate_audio_hours": 0.0,
                "counted_hours": 0.0,
                "final_accepted_hours": 0.0,
                "unclassified_source_count": 0,
                "inputs": {
                    "discovery": [
                        {
                            "path": str(baseline.resolve()),
                            "sha256": drift_audit.sha256_file(baseline),
                        }
                    ]
                },
                "sources": [
                    {**rows[0], "coverage_state": "authoritative_registry"},
                    {**rows[1], "coverage_state": "policy_governed_not_registry"},
                ],
            },
        )
        return {
            "baseline": baseline,
            "current": current,
            "summary": summary,
            "coverage": coverage,
        }

    def build(self, paths: dict[str, Path]):
        return drift_audit.build_audit(
            paths["baseline"],
            paths["current"],
            paths["summary"],
            paths["coverage"],
        )

    def test_no_drift_is_verified_and_zero_hour(self):
        with tempfile.TemporaryDirectory() as temporary:
            result = self.build(self.inputs(Path(temporary)))
        self.assertEqual(
            result["status"],
            "verified_no_repository_revision_inventory_or_rights_drift",
        )
        self.assertEqual(result["current_source_count"], 2)
        self.assertEqual(result["current_repository_ids"], ["owner/one", "owner/two"])
        self.assertEqual(result["authoritative_coverage_source_count"], 2)
        self.assertTrue(result["authoritative_coverage_complete"])
        self.assertEqual(result["changed_repository_count"], 0)
        self.assertEqual(result["baseline_coverage_counts"]["authoritative_registry"], 1)
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_revision_and_inventory_drift_are_reported(self):
        with tempfile.TemporaryDirectory() as temporary:
            paths = self.inputs(Path(temporary))
            rows = [
                json.loads(line)
                for line in paths["current"].read_text(encoding="utf-8").splitlines()
            ]
            rows[0]["revision"] = "3" * 40
            rows[0]["repository_bytes"] = 101
            self.write_jsonl(paths["current"], rows)
            result = self.build(paths)
        self.assertEqual(
            result["status"], "drift_detected_requires_authoritative_reaudit"
        )
        self.assertEqual(result["revision_drift_count"], 1)
        self.assertEqual(result["inventory_drift_count"], 1)
        self.assertEqual(result["changed_repository_count"], 1)

    def test_repository_set_drift_is_reported(self):
        with tempfile.TemporaryDirectory() as temporary:
            paths = self.inputs(Path(temporary))
            first = paths["current"].read_text(encoding="utf-8").splitlines()[0]
            paths["current"].write_text(first + "\n", encoding="utf-8")
            summary = json.loads(paths["summary"].read_text(encoding="utf-8"))
            summary["sources"] = 1
            self.write_json(paths["summary"], summary)
            result = self.build(paths)
        self.assertFalse(result["repository_set_unchanged"])
        self.assertEqual(result["missing_repository_count"], 1)

    def test_unbound_baseline_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            paths = self.inputs(Path(temporary))
            coverage = json.loads(paths["coverage"].read_text(encoding="utf-8"))
            coverage["inputs"]["discovery"][0]["sha256"] = "0" * 64
            self.write_json(paths["coverage"], coverage)
            with self.assertRaisesRegex(ValueError, "not hash-bound"):
                self.build(paths)

    def test_refresh_with_errors_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            paths = self.inputs(Path(temporary))
            summary = json.loads(paths["summary"].read_text(encoding="utf-8"))
            summary["status"] = "complete_with_errors"
            summary["errors"] = ["HTTP 503"]
            self.write_json(paths["summary"], summary)
            with self.assertRaisesRegex(ValueError, "not complete and error-free"):
                self.build(paths)

    def test_duplicate_current_repository_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            paths = self.inputs(Path(temporary))
            first = paths["current"].read_text(encoding="utf-8").splitlines()[0]
            with paths["current"].open("a", encoding="utf-8") as destination:
                destination.write(first + "\n")
            with self.assertRaisesRegex(ValueError, "duplicate repository"):
                self.build(paths)

    def test_numeric_private_flag_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            paths = self.inputs(Path(temporary))
            rows = [
                json.loads(line)
                for line in paths["current"].read_text(encoding="utf-8").splitlines()
            ]
            rows[0]["private"] = 0
            self.write_jsonl(paths["current"], rows)
            with self.assertRaisesRegex(ValueError, "private flag is not boolean"):
                self.build(paths)


if __name__ == "__main__":
    unittest.main()
