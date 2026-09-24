from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_voidash_package_identity.py"
SPEC = importlib.util.spec_from_file_location("audit_voidash_package_identity", SCRIPT)
audit_script = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(audit_script)


def git_blob(data: bytes) -> str:
    return hashlib.sha1(f"blob {len(data)}\0".encode("ascii") + data).hexdigest()


class VoidashPackageIdentityTests(unittest.TestCase):
    def fixture(self, root: Path) -> tuple[Path, Path, Path]:
        card = root / "README.md"
        data = (
            b"# Nepali Speech Corpus - unified, queryable (v5)\n"
            b"Private. **1,781h** of Nepali speech.\n"
            b"- data/segments.parquet - 793,973 segments\n"
        )
        card.write_bytes(data)
        files = [
            {"path": ".gitattributes", "size": 1, "blob_id": "a", "lfs_sha256": None},
            {"path": "README.md", "size": len(data), "blob_id": git_blob(data), "lfs_sha256": None},
            {
                "path": "data/segments.parquet",
                "size": 10,
                "blob_id": "segments",
                "lfs_sha256": audit_script.V6_SEGMENTS_SHA256,
            },
            {
                "path": "data/speakers.parquet",
                "size": 10,
                "blob_id": "speakers",
                "lfs_sha256": audit_script.V6_SPEAKERS_SHA256,
            },
        ]
        counts = {"asr": 16, "clean_tts": 19, "new_crawl": 2, "sushant": 10}
        for family, count in counts.items():
            for index in range(count):
                files.append(
                    {
                        "path": f"audio/{family}/{family}_{index:05d}.parquet",
                        "size": 100,
                        "blob_id": f"{family}-{index}",
                        "lfs_sha256": "a" * 64,
                    }
                )
        inventory = root / "inventory.json"
        inventory.write_text(
            json.dumps(
                {
                    "status": "verified",
                    "repo_id": audit_script.EXPECTED_REPO,
                    "resolved_revision": audit_script.EXPECTED_REVISION,
                    "license_tags": [],
                    "expected_license": None,
                    "repository_files": 51,
                    "repository_bytes": sum(row["size"] for row in files),
                    "private": True,
                    "files": files,
                }
            )
        )
        retrieval = root / "retrieval.jsonl"
        retrieval.write_text(
            json.dumps(
                {
                    "source_path": "README.md",
                    "local_path": str(card.resolve()),
                    "status": "verified",
                    "sha256": hashlib.sha256(data).hexdigest(),
                }
            )
            + "\n"
        )
        return inventory, retrieval, card

    def test_exact_v6_hashes_close_package_as_nonadditive(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture = self.fixture(root)
            result = audit_script.audit(*fixture, root / "output.json")
        self.assertEqual(result["status"], "verified_nonadditive_v6_mirror")
        self.assertEqual(result["package_identity_status"], "exact_frozen_v6_index_hashes")
        self.assertEqual(result["source_card_status"], "stale_conflicts_with_exact_v6_index_hashes")
        self.assertEqual(result["prior_disjoint_additive_hours"], 0.0)
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_nonmatching_segment_hash_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture = self.fixture(root)
            inventory = json.loads(fixture[0].read_text())
            next(row for row in inventory["files"] if row["path"] == "data/segments.parquet")[
                "lfs_sha256"
            ] = "b" * 64
            fixture[0].write_text(json.dumps(inventory))
            with self.assertRaisesRegex(ValueError, "not exact frozen v6"):
                audit_script.audit(*fixture, root / "output.json")


if __name__ == "__main__":
    unittest.main()
