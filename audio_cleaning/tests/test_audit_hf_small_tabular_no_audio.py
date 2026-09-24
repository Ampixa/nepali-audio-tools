from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_hf_small_tabular_no_audio.py"
SPEC = importlib.util.spec_from_file_location("audit_hf_small_tabular_no_audio", SCRIPT)
auditor = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(auditor)


class SmallTabularNoAudioAuditorTests(unittest.TestCase):
    def write_json(self, path: Path, value: dict) -> Path:
        path.write_text(json.dumps(value, sort_keys=True) + "\n", encoding="utf-8")
        return path

    def fixture(self, root: Path, file_format: str, reference_paths: list[str] | None = None) -> tuple:
        repo_id = "owner/table"
        revision = "a" * 40
        if file_format == "csv":
            source_path = "data/ratings.csv"
            payload = root / "ratings.csv"
            payload.write_text(
                "listener,system,sid,score\nA,one,s1,4\nB,two,s2,5\n",
                encoding="utf-8",
            )
            columns = ["listener", "system", "sid", "score"]
            artifact_class = "mos_ratings"
            reference_column = None
        else:
            source_path = "data/manifest.parquet"
            payload = root / "manifest.parquet"
            paths = reference_paths or ["audio/one.wav", "audio/two.wav"]
            pq.write_table(
                pa.table({"audio": paths, "text": ["one", "two"]}),
                payload,
            )
            columns = ["audio", "text"]
            artifact_class = "reference_audio_manifest"
            reference_column = "audio"
        payload_blob = auditor.git_blob_sha1(payload)
        inventory = self.write_json(
            root / "inventory.json",
            {
                "status": "verified",
                "problems": [],
                "repo_id": repo_id,
                "requested_revision": revision,
                "resolved_revision": revision,
                "license_tags": [],
                "audio_file_count": 0,
                "audio_files": [],
                "payload_retrieval_status": "not_retrieved",
                "repository_files": 2,
                "repository_bytes": payload.stat().st_size + 10,
                "files": [
                    {
                        "path": source_path,
                        "size": payload.stat().st_size,
                        "blob_id": payload_blob,
                        "lfs_sha256": None,
                    }
                ],
                "support_files": [],
            },
        )
        manifest = root / "manifest.jsonl"
        manifest.write_text(
            json.dumps(
                {
                    "status": "verified",
                    "source_path": source_path,
                    "repo_id": repo_id,
                    "revision": revision,
                    "credential_mode": "public_unauthenticated",
                    "credential_value_recorded": False,
                    "expected_git_blob_sha1": payload_blob,
                    "expected_lfs_sha256": None,
                    "inventory_git_blob_verification_mode": "direct_git_blob",
                    "local_path": str(payload),
                    "sha256": auditor.sha256_file(payload),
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
                "collection": "files",
                "credential_mode": "public_unauthenticated",
                "credential_value_recorded": False,
                "inventory_sha256": auditor.sha256_file(inventory),
                "manifest_sha256": auditor.sha256_file(manifest),
                "inventory_problems": [],
                "allowed_inventory_problems": [],
                "files": 1,
                "selected_source_paths": [source_path],
                "counted_hours": 0.0,
            },
        )
        return (
            inventory,
            manifest,
            summary,
            repo_id,
            revision,
            source_path,
            file_format,
            columns,
            2,
            artifact_class,
            [],
            reference_column,
        )

    def test_mos_csv_is_excluded_as_non_audio(self):
        with tempfile.TemporaryDirectory() as temporary:
            report = auditor.audit(*self.fixture(Path(temporary), "csv"))
        self.assertEqual(report["artifact_class"], "mos_ratings")
        self.assertEqual(report["mos_score_distribution"], {"4": 1, "5": 1})
        self.assertEqual(report["payload_embedded_audio_columns"], 0)
        self.assertEqual(report["counted_hours"], 0.0)

    def test_reference_only_parquet_is_excluded_as_non_audio(self):
        with tempfile.TemporaryDirectory() as temporary:
            report = auditor.audit(*self.fixture(Path(temporary), "parquet"))
        self.assertEqual(report["artifact_class"], "reference_audio_manifest")
        self.assertEqual(report["payload_reference_audio_paths"], 2)
        self.assertEqual(report["repository_audio_file_count"], 0)

    def test_unsafe_reference_path_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = self.fixture(Path(temporary), "parquet", ["../one.wav", "two.wav"])
            with self.assertRaisesRegex(ValueError, "unsafe audio reference path"):
                auditor.audit(*fixture)

    def test_inventory_audio_file_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = self.fixture(Path(temporary), "csv")
            inventory = fixture[0]
            value = json.loads(inventory.read_text(encoding="utf-8"))
            value["audio_file_count"] = 1
            value["audio_files"] = [{"path": "audio.wav"}]
            self.write_json(inventory, value)
            with self.assertRaisesRegex(ValueError, "standalone audio files"):
                auditor.audit(*fixture)


if __name__ == "__main__":
    unittest.main()
