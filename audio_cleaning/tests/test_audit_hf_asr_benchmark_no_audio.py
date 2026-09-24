from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_hf_asr_benchmark_no_audio.py"
SPEC = importlib.util.spec_from_file_location("audit_hf_asr_benchmark_no_audio", SCRIPT)
auditor = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(auditor)


class AsrBenchmarkNoAudioAuditTests(unittest.TestCase):
    def test_card_requires_explicit_no_audio_declaration(self):
        card = "\n".join(text for text in auditor.REQUIRED_CARD_TEXT if "Audio" not in text)
        with self.assertRaisesRegex(ValueError, "missing required declarations"):
            auditor.validate_card_text(card)

    def test_expected_layout_has_six_models_and_three_test_sets(self):
        paths = auditor.expected_payload_paths()
        self.assertEqual(len(paths), 18)
        self.assertIn("data/whisper_turbo-openslr.parquet", paths)

    def test_parquet_schema_and_identity_are_verified(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "whisper_turbo-openslr.parquet"
            pq.write_table(
                pa.table(
                    {
                        "utterance_id": pa.array(["openslr-0"], type=pa.large_string()),
                        "reference": pa.array(["ref"], type=pa.large_string()),
                        "hypothesis": pa.array(["hyp"], type=pa.large_string()),
                        "wer": pa.array([0.1], type=pa.float64()),
                        "cer": pa.array([0.05], type=pa.float64()),
                        "model": pa.array(["whisper_turbo"], type=pa.large_string()),
                        "test_set": pa.array(["openslr"], type=pa.large_string()),
                    }
                ),
                path,
            )
            rows = auditor.inspect_parquet(path, "whisper_turbo", "openslr")
        self.assertEqual(rows, 1)

    def test_audio_column_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "benchmark.parquet"
            pq.write_table(
                pa.table(
                    {
                        "utterance_id": pa.array(["id"], type=pa.large_string()),
                        "reference": pa.array(["ref"], type=pa.large_string()),
                        "hypothesis": pa.array(["hyp"], type=pa.large_string()),
                        "wer": [0.1],
                        "cer": [0.1],
                        "model": pa.array(["whisper_turbo"], type=pa.large_string()),
                        "test_set": pa.array(["openslr"], type=pa.large_string()),
                        "audio": [b"not allowed"],
                    }
                ),
                path,
            )
            with self.assertRaisesRegex(ValueError, "unexpected benchmark schema"):
                auditor.inspect_parquet(path, "whisper_turbo", "openslr")

    def test_manifest_requires_dual_lfs_verification(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "payload.parquet"
            path.write_bytes(b"payload")
            digest = auditor.sha256_file(path)
            expected = {
                "path": "data/payload.parquet",
                "size": path.stat().st_size,
                "blob_id": "a" * 40,
                "lfs_sha256": digest,
            }
            row = {
                "status": "verified",
                "repo_id": "owner/repo",
                "revision": "b" * 40,
                "source_path": expected["path"],
                "credential_mode": "public_unauthenticated",
                "credential_value_recorded": False,
                "expected_git_blob_sha1": expected["blob_id"],
                "expected_lfs_sha256": digest,
                "lfs_pointer_git_blob_sha1": expected["blob_id"],
                "inventory_git_blob_verification_mode": "direct_git_blob",
                "local_path": str(path),
                "sha256": digest,
            }
            with self.assertRaisesRegex(ValueError, "LFS verification mode"):
                auditor.validate_manifest_row(row, expected, "owner/repo", "b" * 40)


if __name__ == "__main__":
    unittest.main()
