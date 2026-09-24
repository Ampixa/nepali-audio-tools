from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = (
    Path(__file__).parents[1]
    / "scripts"
    / "audit_hf_underspecified_openslr_derivative_card.py"
)
SPEC = importlib.util.spec_from_file_location(
    "audit_hf_underspecified_openslr_derivative_card", SCRIPT
)
auditor = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(auditor)


class UnderspecifiedOpenSlrDerivativeCardAuditorTests(unittest.TestCase):
    def write_json(self, path: Path, value: dict) -> Path:
        path.write_text(json.dumps(value, sort_keys=True) + "\n", encoding="utf-8")
        return path

    def fixture(self, root: Path, body_suffix: str = "") -> tuple:
        repo_id = "owner/noisy"
        revision = "a" * 40
        card = root / "README.md"
        card.write_text(
            "---\ndataset_info:\n  features:\n"
            "  - name: audio\n    dtype: audio\n"
            "  - name: text\n    dtype: string\n"
            "  - name: duration\n    dtype: float64\n"
            "  splits:\n  - name: train\n    num_examples: 8\n"
            "  - name: val\n    num_examples: 2\n---\n"
            "Dataset contains 19.41 hours sourced from OpenSLR.\n"
            "40% of the samples were augmented with background noise: "
            "crowd, traffic, construction, and wind.\n"
            + body_suffix,
            encoding="utf-8",
        )
        card_sha = auditor.sha256_file(card)
        card_blob = auditor.git_blob_sha1(card)
        inventory = self.write_json(
            root / "inventory.json",
            {
                "status": "verified",
                "repo_id": repo_id,
                "requested_revision": revision,
                "resolved_revision": revision,
                "payload_retrieval_status": "not_retrieved",
                "license_tags": [],
                "audio_file_count": 0,
                "audio_files": [],
                "repository_files": 3,
                "repository_bytes": 1000,
                "support_files": [
                    {"path": "README.md", "size": card.stat().st_size, "blob_id": card_blob}
                ],
            },
        )
        manifest = root / "manifest.jsonl"
        manifest.write_text(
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
        summary = self.write_json(
            root / "summary.json",
            {
                "status": "verified",
                "repo_id": repo_id,
                "revision": revision,
                "credential_mode": "public_unauthenticated",
                "credential_value_recorded": False,
                "inventory_sha256": auditor.sha256_file(inventory),
                "manifest_sha256": auditor.sha256_file(manifest),
                "files": 1,
            },
        )
        return inventory, manifest, summary, card, repo_id, revision, 10, 19.41, 0.4

    def test_underspecified_derivative_is_blocked_at_zero_hours(self):
        with tempfile.TemporaryDirectory() as temporary:
            report = auditor.audit(*self.fixture(Path(temporary)))
        self.assertEqual(
            report["status"],
            "blocked_underspecified_openslr_derivative_lineage_and_rights",
        )
        self.assertEqual(report["upstream_release_identifier_status"], "absent")
        self.assertEqual(report["source_card_declared_augmented_fraction"], 0.4)
        self.assertEqual(report["counted_hours"], 0.0)

    def test_identified_openslr_release_requires_new_review(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = self.fixture(Path(temporary), "Source: https://openslr.org/54/\n")
            with self.assertRaisesRegex(ValueError, "identifies an OpenSLR release"):
                auditor.audit(*fixture)

    def test_new_license_evidence_requires_new_review(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = self.fixture(Path(temporary), "License: CC-BY-4.0\n")
            with self.assertRaisesRegex(ValueError, "license evidence"):
                auditor.audit(*fixture)

    def test_row_count_mismatch_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = list(self.fixture(Path(temporary)))
            fixture[-3] = 11
            with self.assertRaisesRegex(ValueError, "row count mismatch"):
                auditor.audit(*fixture)


if __name__ == "__main__":
    unittest.main()
