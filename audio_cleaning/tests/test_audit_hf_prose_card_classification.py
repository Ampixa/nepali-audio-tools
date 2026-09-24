from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_hf_prose_card_classification.py"
SPEC = importlib.util.spec_from_file_location("audit_hf_prose_card_classification", SCRIPT)
auditor = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(auditor)


class ProseCardClassificationAuditorTests(unittest.TestCase):
    def write_json(self, path: Path, value: dict) -> Path:
        path.write_text(json.dumps(value, sort_keys=True) + "\n", encoding="utf-8")
        return path

    def fixture(self, root: Path, text_only: bool = False) -> tuple:
        repo_id = "owner/source"
        revision = "a" * 40
        card = root / "README.md"
        card.write_text("# Source\nRequired lineage text.\n", encoding="utf-8")
        blob = auditor.git_blob_sha1(card)
        paths = [
            {"path": ".gitattributes", "size": 10, "blob_id": "b" * 40},
            {"path": "README.md", "size": card.stat().st_size, "blob_id": blob},
            {
                "path": "data.jsonl" if text_only else "data.parquet",
                "size": 100,
                "blob_id": "c" * 40,
            },
        ]
        inventory = self.write_json(
            root / "inventory.json",
            {
                "status": "verified",
                "problems": [],
                "repo_id": repo_id,
                "requested_revision": revision,
                "resolved_revision": revision,
                "credential_mode": "cached_token",
                "credential_value_recorded": False,
                "license_tags": [],
                "payload_retrieval_status": "not_retrieved",
                "files": paths,
                "audio_files": [],
                "audio_file_count": 0,
                "audio_bytes": 0,
                "support_files": [paths[1]],
                "repository_files": 3,
                "repository_bytes": sum(row["size"] for row in paths),
            },
        )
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
                "inventory_problems": [],
                "allowed_inventory_problems": [],
                "files": 1,
            },
        )
        return (
            inventory,
            manifest,
            summary,
            card,
            repo_id,
            revision,
            "text_only_sidecar" if text_only else "third_party_video_derived",
            "cached_token",
            [],
            [],
            0,
            ["required lineage"],
        )

    def test_rights_hold_is_zero_hour(self):
        with tempfile.TemporaryDirectory() as temporary:
            report = auditor.audit(*self.fixture(Path(temporary)))
        self.assertIn("rights", report["status"])
        self.assertEqual(report["counted_hours"], 0.0)

    def test_mixed_openslr_common_voice_derivative_is_nonadditive(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = list(self.fixture(Path(temporary)))
            fixture[6] = "mixed_openslr_common_voice_derivative"
            report = auditor.audit(*fixture)
        self.assertIn("nonadditive", report["status"])
        self.assertEqual(report["classification_basis"], "mixed OpenSLR43 and Mozilla Common Voice derivative")
        self.assertEqual(report["counted_hours"], 0.0)

    def test_third_party_media_compilation_requires_rights(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = list(self.fixture(Path(temporary)))
            fixture[6] = "third_party_media_compilation"
            report = auditor.audit(*fixture)
        self.assertEqual(
            report["status"],
            "blocked_original_recording_rights_and_source_identity_missing",
        )
        self.assertEqual(report["counted_hours"], 0.0)

    def test_text_only_sidecar_rejects_audio_bearing_payload_types(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture = self.fixture(root, text_only=True)
            report = auditor.audit(*fixture)
            self.assertIn("no_audio", report["status"])
            inventory = fixture[0]
            value = json.loads(inventory.read_text(encoding="utf-8"))
            value["files"][-1]["path"] = "data.parquet"
            self.write_json(inventory, value)
            summary = json.loads(fixture[2].read_text(encoding="utf-8"))
            summary["inventory_sha256"] = auditor.sha256_file(inventory)
            self.write_json(fixture[2], summary)
            with self.assertRaisesRegex(ValueError, "audio-bearing payload"):
                auditor.audit(*fixture)

    def test_missing_required_card_text_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = list(self.fixture(Path(temporary)))
            fixture[-1] = ["absent phrase"]
            with self.assertRaisesRegex(ValueError, "missing required text"):
                auditor.audit(*fixture)

    def test_credential_mismatch_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = list(self.fixture(Path(temporary)))
            fixture[7] = "public_unauthenticated"
            with self.assertRaisesRegex(ValueError, "credential contract"):
                auditor.audit(*fixture)

    def test_prefix_count_mismatch_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = self.fixture(Path(temporary))
            with self.assertRaisesRegex(ValueError, "path-prefix count mismatch"):
                auditor.audit(*fixture, expected_path_prefix_counts=[("data", 2)])


if __name__ == "__main__":
    unittest.main()
