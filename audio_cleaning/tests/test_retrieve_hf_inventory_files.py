from __future__ import annotations

import hashlib
import importlib.util
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace


SCRIPT = Path(__file__).parents[1] / "scripts" / "retrieve_hf_inventory_files.py"
SPEC = importlib.util.spec_from_file_location("retrieve_hf_inventory_files", SCRIPT)
retriever = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(retriever)


def git_blob(data: bytes) -> str:
    return hashlib.sha1(f"blob {len(data)}\0".encode("ascii") + data).hexdigest()


class HfInventoryFileRetrievalTests(unittest.TestCase):
    def test_collection_and_file_verification(self):
        data = b"support"
        inventory = {
            "support_files": [
                {"path": "README.md", "size": len(data), "blob_id": git_blob(data)}
            ]
        }
        rows = retriever.collection_rows(inventory, "support_files")
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "README.md"
            path.write_bytes(data)
            result = retriever.verify_download(path, rows[0])
        self.assertEqual(result["status"], "verified")
        self.assertEqual(result["git_blob_sha1"], git_blob(data))
        self.assertEqual(result["inventory_git_blob_verification_mode"], "direct_git_blob")

    def test_lfs_download_verifies_pointer_blob_and_content_digest(self):
        data = b"resolved LFS content"
        lfs_sha256 = hashlib.sha256(data).hexdigest()
        pointer_blob = retriever.lfs_pointer_git_blob_sha1(lfs_sha256, len(data))
        expected = {
            "path": "data/train.parquet",
            "size": len(data),
            "blob_id": pointer_blob,
            "lfs_sha256": lfs_sha256,
        }
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "train.parquet"
            path.write_bytes(data)
            result = retriever.verify_download(path, expected)

        self.assertEqual(result["expected_git_blob_sha1"], pointer_blob)
        self.assertEqual(result["lfs_pointer_git_blob_sha1"], pointer_blob)
        self.assertEqual(result["expected_lfs_sha256"], lfs_sha256)
        self.assertEqual(
            result["inventory_git_blob_verification_mode"],
            "canonical_lfs_pointer_and_content_sha256",
        )

    def test_lfs_pointer_blob_mismatch_fails_closed(self):
        data = b"resolved LFS content"
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "train.parquet"
            path.write_bytes(data)
            with self.assertRaisesRegex(ValueError, "LFS pointer Git blob mismatch"):
                retriever.verify_download(
                    path,
                    {
                        "path": "data/train.parquet",
                        "size": len(data),
                        "blob_id": "0" * 40,
                        "lfs_sha256": hashlib.sha256(data).hexdigest(),
                    },
                )

    def test_lfs_content_digest_mismatch_fails_closed(self):
        data = b"resolved LFS content"
        wrong_sha256 = hashlib.sha256(b"different content").hexdigest()
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "train.parquet"
            path.write_bytes(data)
            with self.assertRaisesRegex(ValueError, "LFS SHA-256 mismatch"):
                retriever.verify_download(
                    path,
                    {
                        "path": "data/train.parquet",
                        "size": len(data),
                        "blob_id": retriever.lfs_pointer_git_blob_sha1(
                            wrong_sha256, len(data)
                        ),
                        "lfs_sha256": wrong_sha256,
                    },
                )

    def test_nested_collection_is_supported(self):
        inventory = {
            "collections": {
                "metadata": [{"path": "data/train.tsv", "size": 1, "blob_id": "b"}]
            }
        }
        self.assertEqual(
            retriever.collection_rows(inventory, "metadata")[0]["path"],
            "data/train.tsv",
        )

    def test_blocked_inventory_requires_exact_problem_allowlist(self):
        inventory = {
            "status": "blocked",
            "problems": ["readme_missing_or_duplicated"],
        }
        self.assertEqual(
            retriever.validate_inventory_status(
                inventory, ["readme_missing_or_duplicated"]
            ),
            ["readme_missing_or_duplicated"],
        )
        with self.assertRaisesRegex(ValueError, "unapproved problems"):
            retriever.validate_inventory_status(inventory, [])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            retriever.validate_inventory_status(
                inventory,
                ["readme_missing_or_duplicated", "readme_missing_or_duplicated"],
            )

    def test_verified_inventory_cannot_hide_problems(self):
        with self.assertRaisesRegex(ValueError, "unexpectedly contains problems"):
            retriever.validate_inventory_status(
                {"status": "verified", "problems": ["hidden"]}, []
            )

    def test_traversal_is_rejected(self):
        with self.assertRaises(ValueError):
            retriever.validate_source_path("../token")

    def test_exact_selection_and_byte_ceiling_are_fail_closed(self):
        rows = [
            {"path": "data/a.parquet", "size": 100, "blob_id": "a"},
            {"path": "data/b.parquet", "size": 200, "blob_id": "b"},
        ]
        selected = retriever.select_rows(rows, ["data/a.parquet"], 100)
        self.assertEqual([row["path"] for row in selected], ["data/a.parquet"])
        with self.assertRaisesRegex(ValueError, "exceeding"):
            retriever.select_rows(rows, ["data/b.parquet"], 199)
        with self.assertRaisesRegex(ValueError, "absent"):
            retriever.select_rows(rows, ["data/c.parquet"], 1000)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            retriever.select_rows(
                rows, ["data/a.parquet", "data/a.parquet"], 1000
            )

    def test_permanent_http_denial_is_not_retried(self):
        calls = []

        class Denied(Exception):
            response = SimpleNamespace(status_code=403)

        def operation():
            calls.append(1)
            raise Denied("denied")

        with self.assertRaises(Denied):
            retriever.retry_call(
                operation, 8, 1, 10, sleep_fn=lambda _: self.fail("slept")
            )
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
