from __future__ import annotations

import hashlib
import importlib.util
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "retrieve_hf_metadata_files.py"
SPEC = importlib.util.spec_from_file_location("retrieve_hf_metadata_files", SCRIPT)
retriever = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(retriever)


class HfMetadataRetrievalTests(unittest.TestCase):
    def test_verified_file_matches_size_and_git_blob(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "train.tsv"
            path.write_bytes(b"id\ttext\n1\thello\n")
            expected_blob = hashlib.sha1(
                f"blob {path.stat().st_size}\0".encode("ascii") + path.read_bytes()
            ).hexdigest()
            row = retriever.verify_download(
                path,
                {"path": "data/ne_np/train.tsv", "size": path.stat().st_size, "blob_id": expected_blob},
            )
        self.assertEqual(row["status"], "verified")
        self.assertEqual(row["git_blob_sha1"], expected_blob)

    def test_blob_mismatch_fails_closed(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "train.tsv"
            path.write_bytes(b"content")
            with self.assertRaisesRegex(ValueError, "Git blob mismatch"):
                retriever.verify_download(
                    path,
                    {"path": "data/ne_np/train.tsv", "size": 7, "blob_id": "0" * 40},
                )

    def test_metadata_path_rejects_traversal_and_audio(self):
        with self.assertRaises(ValueError):
            retriever.validate_metadata_path("../token.tsv")
        with self.assertRaises(ValueError):
            retriever.validate_metadata_path("data/ne_np/audio/train.tar.gz")


if __name__ == "__main__":
    unittest.main()
