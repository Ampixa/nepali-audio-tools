from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_hf_precomputed_feature_card.py"
SPEC = importlib.util.spec_from_file_location("audit_hf_precomputed_feature_card", SCRIPT)
auditor = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(auditor)


class PrecomputedFeatureCardAuditorTests(unittest.TestCase):
    def write_json(self, path: Path, value: dict) -> Path:
        path.write_text(json.dumps(value, sort_keys=True) + "\n", encoding="utf-8")
        return path

    def fixture(self, root: Path, feature_names: list[str] | None = None) -> tuple:
        repo_id = "owner/features"
        revision = "a" * 40
        names = feature_names or ["input_features", "labels"]
        feature_yaml = "".join(
            f"  - name: {name}\n    list: float32\n" for name in names
        )
        card = root / "README.md"
        card.write_text(
            "---\ndataset_info:\n  features:\n"
            + feature_yaml
            + "  splits:\n  - name: train\n    num_examples: 10\n---\n",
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
                "audio_file_count": 0,
                "audio_files": [],
                "repository_files": 2,
                "repository_bytes": 1000,
                "support_files": [
                    {"path": "README.md", "size": card.stat().st_size, "blob_id": card_blob}
                ],
            },
        )
        manifest = root / "retrieval.jsonl"
        manifest.write_text(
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
        return inventory, manifest, summary, card, repo_id, revision, names, 10

    def test_precomputed_features_are_excluded_as_non_audio(self):
        with tempfile.TemporaryDirectory() as temporary:
            report = auditor.audit(*self.fixture(Path(temporary)))
        self.assertEqual(
            report["status"],
            "verified_pinned_schema_precomputed_features_no_audio_nonadditive",
        )
        self.assertEqual(report["source_card_feature_names"], ["input_features", "labels"])
        self.assertEqual(report["standalone_audio_file_count"], 0)
        self.assertEqual(report["counted_hours"], 0.0)

    def test_representation_class_controls_audit_semantics(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = self.fixture(Path(temporary))
            report = auditor.audit(*fixture, artifact_class="codec_tokens")
        self.assertEqual(report["artifact_class"], "codec_tokens")
        self.assertEqual(
            report["audio_representation_status"],
            "encoded_codec_tokens_not_queryable_audio",
        )

    def test_audio_feature_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = self.fixture(Path(temporary), ["audio", "labels"])
            with self.assertRaisesRegex(ValueError, "cannot expect audio"):
                auditor.audit(*fixture)

    def test_inventory_with_audio_files_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = self.fixture(Path(temporary))
            inventory = fixture[0]
            value = json.loads(inventory.read_text(encoding="utf-8"))
            value["audio_file_count"] = 1
            value["audio_files"] = [{"path": "sample.wav"}]
            self.write_json(inventory, value)
            with self.assertRaisesRegex(ValueError, "standalone audio files"):
                auditor.audit(*fixture)

    def test_declared_row_mismatch_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = list(self.fixture(Path(temporary)))
            fixture[-1] = 11
            with self.assertRaisesRegex(ValueError, "row count mismatch"):
                auditor.audit(*fixture)

    def test_cached_credential_contract_is_explicit(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = self.fixture(Path(temporary))
            for path in (fixture[0], fixture[1], fixture[2]):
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
        with tempfile.TemporaryDirectory() as temporary:
            fixture = self.fixture(Path(temporary))
            with self.assertRaisesRegex(ValueError, "credential contract"):
                auditor.audit(*fixture, credential_mode="cached_token")


if __name__ == "__main__":
    unittest.main()
